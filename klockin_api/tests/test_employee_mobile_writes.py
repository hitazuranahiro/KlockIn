import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils.timezone import localdate
from rest_framework.test import APIClient

from klockin.testkit import make_company, make_employee, make_user
from klockin.testkit.factories import make_attendance
from payroll.models.models import Reimbursement


class EmployeeMobileWriteTests(TestCase):
    path = "/api/v1/payroll/reimbusement/"

    def setUp(self):
        self.user = make_user("receipt-test")
        self.employee = make_employee(
            company=make_company("Receipt QA"),
            email=self.user.email,
            user=self.user,
        )
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        self.claim = {
            "employee_id": self.employee.pk,
            "title": "Local travel",
            "amount": "24.99",
            "allowance_on": localdate().isoformat(),
            "type": "reimbursement",
        }

    def test_missing_receipt_returns_field_error(self):
        response = self.api.post(self.path, self.claim, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("attachment", response.data)
        self.assertFalse(Reimbursement.objects.filter(title="Local travel").exists())

    def test_multipart_receipt_stays_visible_in_employee_history(self):
        with tempfile.TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            response = self.api.post(
                self.path,
                {
                    **self.claim,
                    "attachment": SimpleUploadedFile(
                        "receipt.txt", b"Fictional QA receipt", content_type="text/plain"
                    ),
                },
                format="multipart",
            )
            self.assertEqual(response.status_code, 200, response.data)
            saved = Reimbursement.objects.get(pk=response.data["id"])
            self.assertTrue(saved.is_active)
            self.assertTrue(saved.attachment)
            self.assertEqual(saved.employee_id, self.employee)
            results = self.api.get(self.path)
            self.assertEqual(results.status_code, 200)
            self.assertIn(saved.pk, {item["id"] for item in results.data["results"]})

    def test_legacy_attendance_without_a_shift_accepts_own_correction(self):
        workday = localdate() - timedelta(days=1)
        entry = make_attendance(employee=self.employee, attendance_date=workday)
        self.assertIsNone(entry.shift_id)
        response = self.api.put(
            f"/api/v1/attendance/attendance-request/{entry.pk}",
            {
                "employee_id": self.employee.pk,
                "attendance_date": workday.isoformat(),
                "attendance_clock_in_date": workday.isoformat(),
                "attendance_clock_in": "09:15",
                "attendance_clock_out_date": workday.isoformat(),
                "attendance_clock_out": "18:00",
                "attendance_worked_hour": "08:45",
                "minimum_hour": "08:00",
                "request_description": "Correct my recorded start time",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        entry.refresh_from_db()
        self.assertTrue(entry.is_validate_request)
        self.assertEqual(entry.attendance_clock_in.strftime("%H:%M"), "09:00")
