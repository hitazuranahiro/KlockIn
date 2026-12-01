from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from klockin.testkit import make_company, make_employee, make_user
from leave.models import AvailableLeave, LeaveRequest, LeaveType


class MyLeaveRequestFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Employee leave workflow")
        cls.user = make_user("employee-leave-flow")
        cls.employee = make_employee(company=company, email=cls.user.email, user=cls.user)
        cls.medical = LeaveType.objects.create(
            name="Medical", company_id=company, total_days=6, require_attachment="yes"
        )
        cls.automatic = LeaveType.objects.create(
            name="Auto approved", company_id=company, total_days=6, require_approval="no"
        )
        for leave_type in (cls.medical, cls.automatic):
            AvailableLeave.objects.create(
                employee_id=cls.employee, leave_type_id=leave_type, available_days=6
            )

    def setUp(self):
        self.client.force_login(self.user)
        day = timezone.localdate() + timedelta(days=4)
        self.fields = {
            "description": "Fictional leave request",
            "start_date": day,
            "start_date_breakdown": "full_day",
            "end_date": day,
            "end_date_breakdown": "full_day",
        }

    def test_balance_card_auto_approval_debits_the_actual_requested_days(self):
        url = reverse("user-request", kwargs={"leave": self.automatic.pk})

        response = self.client.post(url, self.fields, HTTP_HX_REQUEST="true")

        self.assertContains(response, "userRequestReload")
        entry = LeaveRequest.objects.get(employee_id=self.employee)
        self.assertEqual(entry.leave_type_id, self.automatic)
        self.assertEqual(entry.status, "approved")
        self.assertEqual(entry.requested_days, 1)
        self.assertEqual(entry.approved_available_days, 1)
        balance = AvailableLeave.objects.get(
            employee_id=self.employee, leave_type_id=self.automatic
        )
        self.assertEqual(balance.available_days, 5)

    @patch("leave.cbv.my_leave_request.LeaveMailSendThread.start")
    def test_creation_and_edit_preserve_required_receipt(self, _mail):
        url = reverse("leave-request-create")
        data = {**self.fields, "leave_type_id": self.medical.pk}
        response = self.client.post(url, data, HTTP_HX_REQUEST="true")
        self.assertContains(response, "An attachment is required")
        self.assertFalse(LeaveRequest.objects.filter(employee_id=self.employee).exists())

        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            upload = SimpleUploadedFile("medical.pdf", b"%PDF-1.4\n", "application/pdf")
            response = self.client.post(
                url, {**data, "attachment": upload}, HTTP_HX_REQUEST="true"
            )
            self.assertContains(response, "userRequestReload")
            entry = LeaveRequest.objects.get(employee_id=self.employee)
            receipt = entry.attachment.name
            self.assertTrue(receipt)

            response = self.client.post(
                reverse("user-request-update", kwargs={"pk": entry.pk}),
                {**data, "description": "Updated fixture note"},
                HTTP_HX_REQUEST="true",
            )
            self.assertContains(response, "userRequestReload")
            entry.refresh_from_db()
            self.assertEqual(entry.attachment.name, receipt)
            self.assertEqual(entry.description, "Updated fixture note")
