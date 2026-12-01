from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from klockin.testkit import make_company, make_employee, make_user
from leave.models import AvailableLeave, LeaveType
from payroll.models.models import Allowance, Reimbursement
from pms.models import BonusPoint


class EmployeeReimbursementFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Employee reimbursement workflow")
        cls.user = make_user("employee-reimbursement-flow")
        cls.employee = make_employee(company=company, email=cls.user.email, user=cls.user)
        cls.admin = make_user("encashment-approver", is_superuser=True)
        make_employee(company=company, email=cls.admin.email, user=cls.admin)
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

    def test_admin_reverses_leave_encashment_without_a_duplicate_refund(self):
        balance = AvailableLeave.objects.get(employee_id=self.employee)
        balance.carryforward_days = 2
        balance.save()
        claim = Reimbursement.objects.create(
            title="Leave encashment",
            employee_id=self.employee,
            type="leave_encashment",
            allowance_on=timezone.localdate(),
            leave_type_id=self.leave_type,
            ad_to_encash=2,
            cfd_to_encash=1,
        )
        self.client.force_login(self.admin)
        decision = reverse("approve-reimbursements")
        self.client.get(decision, {"ids": claim.pk, "status": "approved"})
        claim.refresh_from_db()
        balance.refresh_from_db()
        self.assertEqual((claim.status, claim.amount), ("approved", 3))
        self.assertEqual((balance.available_days, balance.carryforward_days), (8, 1))
        allowance = claim.allowance_id_id

        for _repeat in range(2):
            self.client.get(decision, {"ids": claim.pk, "status": "canceled"})
        claim.refresh_from_db()
        balance.refresh_from_db()
        self.assertEqual((claim.status, claim.allowance_id_id), ("rejected", None))
        self.assertFalse(Allowance.objects.filter(pk=allowance).exists())
        self.assertEqual((balance.available_days, balance.carryforward_days), (10, 2))

    def test_admin_reverses_bonus_encashment_and_removes_its_payout(self):
        claim = Reimbursement.objects.create(
            title="Bonus encashment",
            employee_id=self.employee,
            type="bonus_encashment",
            allowance_on=timezone.localdate(),
            bonus_to_encash=4,
        )
        self.client.force_login(self.admin)
        decision = reverse("approve-reimbursements")
        self.client.get(decision, {"ids": claim.pk, "status": "approved"})
        claim.refresh_from_db()
        allowance = claim.allowance_id_id
        self.assertEqual((claim.status, claim.amount), ("approved", 4))
        self.assertEqual(BonusPoint.objects.get(employee_id=self.employee).points, 8)

        for _repeat in range(2):
            self.client.get(decision, {"ids": claim.pk, "status": "canceled"})
        claim.refresh_from_db()
        self.assertEqual((claim.status, claim.allowance_id_id), ("rejected", None))
        self.assertFalse(Allowance.objects.filter(pk=allowance).exists())
        self.assertEqual(BonusPoint.objects.get(employee_id=self.employee).points, 12)
