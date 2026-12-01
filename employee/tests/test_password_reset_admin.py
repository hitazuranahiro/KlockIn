from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Group, Permission
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from base.models import CompanyGroupAssignment
from employee.models import Employee
from klockin.testkit.factories import make_company, make_employee, make_user


class EmployeePasswordResetAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Credential admin fixtures")
        cls.hr = make_user("reset-hr")
        cls.hr.user_permissions.add(Permission.objects.get(
            content_type__app_label="employee", codename="change_employee",
        ))
        make_employee(company=company, email="reset-hr@example.test", user=cls.hr)
        cls.target = make_employee(company=company, email="reset-target@example.test")
        privileged_user = make_user("reset-superuser", is_superuser=True)
        cls.privileged_employee = make_employee(
            company=company, email="reset-admin@example.test", user=privileged_user,
        )

    def test_individual_reset_requires_post_and_csrf_and_logs_the_actor(self):
        url = reverse("employee-reset-password-admin", args=[self.target.pk])
        password = self.target.employee_user_id.password
        self.client.force_login(self.hr)
        self.assertEqual(self.client.get(url).status_code, 405)
        enforcing = Client(enforce_csrf_checks=True)
        enforcing.force_login(self.hr)
        self.assertEqual(enforcing.post(url).status_code, 403)
        self.target.employee_user_id.refresh_from_db()
        self.assertEqual(self.target.employee_user_id.password, password)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.target.employee_user_id.refresh_from_db()
        self.assertNotEqual(self.target.employee_user_id.password, password)
        log = LogEntry.objects.get(user=self.hr, object_id=self.target.employee_user_id.pk)
        self.assertEqual(log.get_change_message(), "Reset employee password.")

    def test_non_superuser_cannot_reset_privileged_accounts(self):
        self.client.force_login(self.hr)
        admin_url = reverse("employee-reset-password-admin", args=[self.privileged_employee.pk])
        self.assertEqual(self.client.post(admin_url).status_code, 403)
        self.assertFalse(LogEntry.objects.filter(user=self.hr).exists())

    def test_admin_can_set_temporary_password_without_redisplaying_it(self):
        self.client.force_login(self.hr)
        url = reverse("employee-set-sign-in-password", args=[self.target.pk])
        self.assertContains(self.client.get(url), self.target.employee_user_id.username)
        password = "December!Copper349"
        invalid = self.client.post(url, {"new_password1": password})
        self.assertFormError(invalid.context["form"], "new_password2", "This field is required.")
        self.assertNotContains(invalid, password)
        response = self.client.post(url, {"new_password1": password, "new_password2": password})
        self.assertRedirects(response, url)
        self.assertIn("no-store", response["Cache-Control"])
        user = self.target.employee_user_id
        user.refresh_from_db()
        self.assertTrue(user.check_password(password))
        self.assertTrue(user.is_new_employee)
        self.assertNotIn(password, LogEntry.objects.get(user=self.hr).change_message)

    def test_generated_temporary_password_is_shown_once(self):
        self.client.force_login(self.hr)
        url = reverse("employee-set-sign-in-password", args=[self.target.pk])
        response = self.client.post(url, {"password_action": "generate"})
        self.assertIn("no-store", response["Cache-Control"])
        password = response.context["generated_password"]
        self.assertContains(response, "generated-password")
        user = self.target.employee_user_id
        user.refresh_from_db()
        self.assertTrue(user.check_password(password))
        self.assertNotContains(self.client.get(url), password)

    def test_setting_password_repairs_an_active_employee_without_a_login(self):
        old_user_id = self.target.employee_user_id_id
        Employee._base_manager.filter(pk=self.target.pk).update(employee_user_id=None)
        self.client.force_login(self.hr)
        url = reverse("employee-set-sign-in-password", args=[self.target.pk])
        self.assertContains(self.client.get(url), "will create a sign-in account")
        self.target.refresh_from_db()
        self.assertIsNone(self.target.employee_user_id_id)

        password = "December!Copper349"
        response = self.client.post(url, {"new_password1": password, "new_password2": password})
        self.assertRedirects(response, url)
        self.target.refresh_from_db()
        self.assertNotEqual(self.target.employee_user_id_id, old_user_id)
        self.assertTrue(self.target.employee_user_id.is_new_employee)
        self.assertTrue(self.target.employee_user_id.check_password(password))
        self.assertContains(self.client.get(url), self.target.employee_user_id.username)

    def test_saving_active_employee_with_work_info_persists_missing_login_link(self):
        old_user_id = self.target.employee_user_id_id
        Employee._base_manager.filter(pk=self.target.pk).update(employee_user_id=None)
        self.target.refresh_from_db()
        self.target.save()
        self.target.refresh_from_db()
        self.assertIsNotNone(self.target.employee_user_id_id)
        self.assertNotEqual(self.target.employee_user_id_id, old_user_id)


class EmployeeCreationPasswordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Employee provisioning fixtures")
        cls.creator = make_user("employee-creator")
        cls.creator.user_permissions.add(Permission.objects.get(
            content_type__app_label="employee", codename="add_employee",
        ))
        make_employee(company=cls.company, email="add-only@example.test", user=cls.creator)

    def setUp(self):
        self.client.force_login(self.creator)
        self.create_url = reverse("employee-create-personal-info")
        self.data = {
            "employee_first_name": "Test",
            "employee_last_name": "Account",
            "badge_id": "TEST010",
            "email": "new-employee@example.test",
            "gender": "other",
            "phone": "09999999999",
        }

    @patch("employee.views.send_employee_invitation")
    def test_add_only_role_sets_password_and_can_see_actual_username(self, invite):
        form_response = self.client.get(reverse("employee-view-new"))
        self.assertContains(form_response, 'name="company"')
        self.assertContains(form_response, 'name="new_password1"')
        self.assertContains(form_response, 'name="new_password2"')
        make_user(self.data["email"])
        password = "December!Copper349"
        response = self.client.post(self.create_url, {
            **self.data, "new_password1": password, "new_password2": password,
        }, follow=True)
        employee = Employee.objects.get(email=self.data["email"])
        user = employee.employee_user_id
        self.assertEqual(employee.get_company(), self.company)
        self.assertNotEqual(user.username, employee.email)
        self.assertContains(response, user.username)
        self.assertNotContains(response, password)
        self.assertTrue(user.check_password(password))
        self.assertTrue(user.is_new_employee)
        invite.assert_not_called()

    @patch("employee.views.send_employee_invitation", return_value=False)
    def test_invitation_failure_preserves_employee_and_explains_next_step(self, invite):
        response = self.client.post(self.create_url, self.data, follow=True)
        employee = Employee.objects.get(email=self.data["email"])
        invite.assert_called_once()
        self.assertFalse(employee.employee_user_id.has_usable_password())
        self.assertContains(response, "Invitation not sent")
        self.assertContains(response, employee.employee_user_id.username)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_new_account_can_receive_invitation_without_an_existing_password(self):
        response = self.client.post(self.create_url, self.data, follow=True)
        employee = Employee.objects.get(email=self.data["email"])
        self.assertFalse(employee.employee_user_id.has_usable_password())
        self.assertContains(response, "Password setup invitation sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [employee.email])
        self.assertIn("http://testserver/accounts/reset/", mail.outbox[0].body)

    @patch("employee.views.send_employee_invitation", return_value=False)
    def test_from_all_companies_selected_company_is_assigned_at_creation(self, invite):
        branch = make_company("Provisioning branch", hq=False)
        group = Group.objects.create(name="Employee provisioning HR")
        group.permissions.set(self.creator.user_permissions.all())
        for company in (self.company, branch):
            CompanyGroupAssignment.objects.create(user=self.creator, group=group, company=company)
        session = self.client.session
        session["selected_company"] = "all"
        session.save()
        self.client.post(self.create_url, {**self.data, "company": branch.pk})
        employee = Employee.objects.get(email=self.data["email"])
        self.assertEqual(employee.get_company(), branch)
        invite.assert_called_once()

    @patch("employee.views.send_employee_invitation")
    def test_cannot_assign_an_employee_to_a_company_outside_scope(self, invite):
        branch = make_company("Outside provisioning scope", hq=False)
        response = self.client.post(self.create_url, {**self.data, "company": branch.pk})
        self.assertIn("company", response.context["form"].errors)
        self.assertFalse(Employee.objects.entire().filter(email=self.data["email"]).exists())
        invite.assert_not_called()

    @patch("employee.views.send_employee_invitation")
    def test_invalid_email_and_incomplete_password_return_field_errors(self, invite):
        response = self.client.post(self.create_url, {
            **self.data, "email": "not-an-email", "new_password1": "December!Copper349",
        })
        self.assertIn("email", response.context["form"].errors)
        self.assertIn("new_password2", response.context["password_form"].errors)
        self.assertFalse(Employee.objects.filter(badge_id=self.data["badge_id"]).exists())
        invite.assert_not_called()
