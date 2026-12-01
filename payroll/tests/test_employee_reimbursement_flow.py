from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from klockin.testkit import make_company, make_employee, make_user
from leave.models import AvailableLeave, LeaveType
from payroll.models.models import Reimbursement
from pms.models import BonusPoint


class EmployeeReimbursementFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Employee reimbursement workflow")
        cls.user = make_user("employee-reimbursement-flow")
        cls.employee = make_employee(company=company, email=cls.user.email, user=cls.user)
        cls.leave_type = LeaveType.objects.create(
            name="Annual", company_id=company, total_days=10, is_encashable=True
        )
        AvailableLeave.objects.create(
            employee_id=cls.employee, leave_type_id=cls.leave_type, available_days=10
        )
        BonusPoint.objects.update_or_create(employee_id=cls.employee, defaults={"points": 12})

    def setUp(self):
        self.client.force_login(self.user)
        self.fields = {
            "title": "Fictional request",
            "allowance_on": timezone.localdate(),
            "description": "Fictional employee data",
        }

    def test_employee_cannot_request_more_bonus_than_their_balance(self):
        url = reverse("reimbursement-create") + "?type=bonus_encashment"
        invalid = self.client.post(
            url, {**self.fields, "bonus_to_encash": 13}, HTTP_HX_REQUEST="true"
        )
        self.assertContains(invalid, "Not enough bonus points to redeem")
        self.assertFalse(Reimbursement.objects.filter(employee_id=self.employee).exists())

        self.client.post(
            url, {**self.fields, "bonus_to_encash": 6}, HTTP_HX_REQUEST="true"
        )
        reimbursement = Reimbursement.objects.get(employee_id=self.employee)
        self.assertEqual(reimbursement.bonus_to_encash, 6)
        self.assertEqual(reimbursement.status, "requested")

        edit = self.client.post(
            reverse("reimbursement-update", kwargs={"pk": reimbursement.pk}),
            {**self.fields, "bonus_to_encash": 13},
            HTTP_HX_REQUEST="true",
        )
        self.assertContains(edit, "Not enough bonus points to redeem")
        reimbursement.refresh_from_db()
        self.assertEqual(reimbursement.bonus_to_encash, 6)

    def test_employee_cannot_request_more_leave_than_their_balance(self):
        url = reverse("reimbursement-create") + "?type=leave_encashment"
        data = {**self.fields, "leave_type_id": self.leave_type.pk, "cfd_to_encash": 0}
        invalid = self.client.post(
            url, {**data, "ad_to_encash": 11}, HTTP_HX_REQUEST="true"
        )
        self.assertContains(invalid, "Not enough available days to redeem")
        self.assertFalse(Reimbursement.objects.filter(employee_id=self.employee).exists())

        self.client.post(
            url, {**data, "ad_to_encash": 2}, HTTP_HX_REQUEST="true"
        )
        reimbursement = Reimbursement.objects.get(employee_id=self.employee)
        self.assertEqual(reimbursement.ad_to_encash, 2)
        self.assertEqual(reimbursement.status, "requested")

    def test_employee_can_edit_a_reimbursement_without_reuploading_receipt(self):
        url = reverse("reimbursement-create") + "?type=reimbursement"
        data = {**self.fields, "amount": "245.67"}

        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            receipt = SimpleUploadedFile("receipt.pdf", b"%PDF-1.4\n", "application/pdf")
            self.client.post(
                url, {**data, "attachment": receipt}, HTTP_HX_REQUEST="true"
            )
            reimbursement = Reimbursement.objects.get(employee_id=self.employee)
            original_attachment = reimbursement.attachment.name

            self.client.post(
                reverse("reimbursement-update", kwargs={"pk": reimbursement.pk}),
                {**data, "description": "Updated reimbursement note"},
                HTTP_HX_REQUEST="true",
            )
            reimbursement.refresh_from_db()
            self.assertEqual(reimbursement.description, "Updated reimbursement note")
            self.assertEqual(reimbursement.attachment.name, original_attachment)
            self.assertTrue(original_attachment)
