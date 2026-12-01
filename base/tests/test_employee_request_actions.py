from datetime import timedelta

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from base.models import EmployeeShift, ShiftRequest, WorkType, WorkTypeRequest
from klockin.testkit import make_company, make_employee, make_user


class EmployeeRequestActionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Employee requests workflow")
        cls.user = make_user("employee-request-actions")
        cls.employee = make_employee(company=cls.company, email=cls.user.email, user=cls.user)
        cls.peer_user = make_user("employee-request-colleague")
        cls.colleague = make_employee(
            company=cls.company, email=cls.peer_user.email, user=cls.peer_user
        )
        cls.shift = EmployeeShift.objects.create(employee_shift="QA Morning Shift")
        cls.shift.company_id.add(cls.company)
        cls.work_type = WorkType.objects.create(work_type="QA Remote Work")
        cls.work_type.company_id.add(cls.company)

    def setUp(self):
        self.client.force_login(self.user)
        self.day = timezone.localdate() + timedelta(days=4)

    def test_available_response_returns_to_requests_and_updates_the_status(self):
        request = ShiftRequest.objects.create(
            employee_id=self.colleague,
            shift_id=self.shift,
            previous_shift_id=self.shift,
            reallocate_to=self.employee,
            requested_date=self.day,
            requested_till=self.day,
        )
        path = reverse("requests-view") + "?tab=shift-inbox"
        response = self.client.get(
            reverse("shift-allocation-request-approve", kwargs={"id": request.pk}),
            HTTP_REFERER=path,
        )
        self.assertRedirects(response, path, fetch_redirect_response=False)
        request.refresh_from_db()
        self.assertTrue(request.reallocate_approved)
        self.assertFalse(request.reallocate_canceled)

    def test_combined_requests_refreshes_its_list_after_employee_deletes_a_request(self):
        shift = ShiftRequest.objects.create(
            employee_id=self.employee, shift_id=self.shift, requested_date=self.day
        )
        work_type = WorkTypeRequest.objects.create(
            employee_id=self.employee,
            work_type_id=self.work_type,
            requested_date=self.day,
        )
        actions = (
            ("shift-request-delete", {"id": shift.pk}, "list-shift-request", shift),
            ("work-type-request-delete", {"obj_id": work_type.pk}, "work-list-view", work_type),
        )
        for action, url_kwargs, list_name, instance in actions:
            with self.subTest(action=action):
                listing = self.client.get(reverse(list_name), HTTP_HX_REQUEST="true")
                self.assertContains(listing, 'hx-target="#listContainer"')
                response = self.client.post(
                    reverse(action, kwargs=url_kwargs),
                    HTTP_HX_REQUEST="true",
                    HTTP_HX_TARGET="listContainer",
                    HTTP_HX_CURRENT_URL=f"http://testserver{reverse('requests-view')}",
                )
                self.assertRedirects(
                    response, reverse(list_name), fetch_redirect_response=False
                )
                self.assertFalse(type(instance).objects.filter(pk=instance.pk).exists())


    def test_row_deletion_respects_ownership_permission_and_pending_status(self):
        for model, name, id_kwarg, related, permission in (
            (
                ShiftRequest,
                "shift-request-delete",
                "id",
                {"shift_id": self.shift},
                "delete_shiftrequest",
            ),
            (
                WorkTypeRequest,
                "work-type-request-delete",
                "obj_id",
                {"work_type_id": self.work_type},
                "delete_worktyperequest",
            ),
        ):
            with self.subTest(model=model.__name__):
                own_approved = model.objects.create(
                    employee_id=self.employee, approved=True, **related
                )
                peer_pending = model.objects.create(employee_id=self.colleague, **related)
                owner_options = {
                    "HTTP_HX_REQUEST": "true",
                    "HTTP_HX_TARGET": "listContainer",
                    "HTTP_HX_CURRENT_URL": f"http://testserver{reverse('requests-view')}",
                }
                own_url = reverse(name, kwargs={id_kwarg: own_approved.pk})
                peer_url = reverse(name, kwargs={id_kwarg: peer_pending.pk})
                self.assertEqual(self.client.post(own_url, **owner_options).status_code, 403)
                self.assertEqual(self.client.post(peer_url, **owner_options).status_code, 403)
                self.assertTrue(model.objects.filter(pk=own_approved.pk).exists())
                self.assertTrue(model.objects.filter(pk=peer_pending.pk).exists())

                self.user.user_permissions.add(Permission.objects.get(codename=permission))
                self.assertEqual(self.client.post(peer_url, **owner_options).status_code, 302)
                self.assertFalse(model.objects.filter(pk=peer_pending.pk).exists())
                self.user.user_permissions.clear()

    def test_reporting_manager_can_delete_their_pending_direct_report_requests(self):
        work_info = self.colleague.employee_work_info
        work_info.reporting_manager_id = self.employee
        work_info.save(update_fields=["reporting_manager_id"])
        for model, name, id_kwarg, related in (
            (ShiftRequest, "shift-request-delete", "id", {"shift_id": self.shift}),
            (
                WorkTypeRequest,
                "work-type-request-delete",
                "obj_id",
                {"work_type_id": self.work_type},
            ),
        ):
            with self.subTest(model=model.__name__):
                pending = model.objects.create(employee_id=self.colleague, **related)
                response = self.client.post(
                    reverse(name, kwargs={id_kwarg: pending.pk}),
                    HTTP_HX_REQUEST="true",
                    HTTP_HX_TARGET="listContainer",
                    HTTP_HX_CURRENT_URL=f"http://testserver{reverse('requests-view')}",
                )
                self.assertEqual(response.status_code, 302)
                self.assertFalse(model.objects.filter(pk=pending.pk).exists())
