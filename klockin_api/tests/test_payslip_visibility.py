from datetime import date

from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from klockin.testkit import make_company, make_employee, make_user
from klockin.testkit.factories import make_payslip
from payroll.models.models import Payslip


class PayslipVisibilityTests(TestCase):
    list_url = "/api/v1/payroll/payslip/"

    @classmethod
    def setUpTestData(cls):
        company = make_company("Payslip visibility")
        cls.owner = make_user("payslip-visibility-owner")
        owner_profile = make_employee(
            company=company, user=cls.owner, email=cls.owner.email
        )
        colleague = make_employee(
            company=company, email="payslip-visibility-peer@example.test"
        )
        cls.payroll_user = make_user("payslip-visibility-payroll")
        make_employee(
            company=company, user=cls.payroll_user, email=cls.payroll_user.email
        )
        view_permission = Permission.objects.get(
            content_type__app_label="payroll", codename="view_payslip"
        )
        cls.payroll_user.user_permissions.add(view_permission)

        cls.own_slips = {
            status: make_payslip(
                employee=owner_profile,
                start_date=date(2026, month, 1),
                end_date=date(2026, month, 15),
                status=status,
            )
            for month, status in enumerate(
                ("draft", "review_ongoing", "confirmed", "paid", None), start=1
            )
        }
        cls.colleague_slip = make_payslip(
            employee=colleague,
            start_date=date(2026, 4, 1),
            end_date=date(2026, 4, 15),
            status="paid",
        )

    @staticmethod
    def api_for(user):
        api = APIClient()
        token = RefreshToken.for_user(user).access_token
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return api

    @staticmethod
    def pdf_url(payslip_id):
        return f"/api/v1/payroll/payslip-download/{payslip_id}"

    def test_employee_list_filters_and_groups_only_released_payslips(self):
        api = self.api_for(self.owner)
        response = api.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 2)
        self.assertCountEqual(
            [row["id"] for row in response.data["results"]],
            [self.own_slips["confirmed"].pk, self.own_slips["paid"].pk],
        )
        filtered = api.get(self.list_url, {"status": "draft"})
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.data["results"], [])
        grouped = api.get(self.list_url, {"groupby_field": "status"})
        self.assertEqual(grouped.status_code, 200)
        self.assertCountEqual(
            [(row["name"], row["count"]) for row in grouped.data["results"]],
            [("confirmed", 1), ("paid", 1)],
        )

    def test_employee_cannot_open_hidden_payslip_details_or_documents(self):
        api = self.api_for(self.owner)
        for payslip in (
            self.own_slips["draft"],
            self.own_slips["review_ongoing"],
            self.own_slips[None],
            self.colleague_slip,
        ):
            with self.subTest(status=payslip.status, employee=payslip.employee_id_id):
                detail = api.get(f"{self.list_url}{payslip.pk}")
                self.assertEqual(detail.status_code, 403)
                self.assertNotIn("net_pay", detail.data)
                for options in ({}, {"preview": "1"}, {"download": "1"}):
                    document = api.get(self.pdf_url(payslip.pk), options)
                    self.assertEqual(document.status_code, 403)
                    self.assertFalse(document.content.startswith(b"%PDF-"))

        self.assertEqual(api.get(f"{self.list_url}0").status_code, 404)
        self.assertEqual(api.get(self.pdf_url(0), {"download": "1"}).status_code, 404)

    def test_employee_can_view_and_download_released_payslips(self):
        api = self.api_for(self.owner)
        for payslip_status in ("confirmed", "paid"):
            payslip = self.own_slips[payslip_status]
            with self.subTest(status=payslip_status):
                detail = api.get(f"{self.list_url}{payslip.pk}")
                self.assertEqual(detail.status_code, 200)
                self.assertEqual(detail.data["status"], payslip_status)

        preview = api.get(self.pdf_url(self.own_slips["confirmed"].pk))
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview["Content-Type"].startswith("text/html"))
        download = api.get(self.pdf_url(self.own_slips["paid"].pk), {"download": "1"})
        self.assertEqual(download.status_code, 200)
        self.assertTrue(download.content.startswith(b"%PDF-"))
        self.assertTrue(download["Content-Disposition"].startswith("attachment;"))

    def test_payroll_permission_retains_draft_and_in_review_access(self):
        api = self.api_for(self.payroll_user)
        response = api.get(self.list_url)
        self.assertEqual(response.status_code, 200)
        expected_ids = [payslip.pk for payslip in self.own_slips.values()]
        expected_ids.append(self.colleague_slip.pk)
        self.assertCountEqual(
            [row["id"] for row in response.data["results"]], expected_ids
        )
        for payslip_status in ("draft", "review_ongoing"):
            payslip = self.own_slips[payslip_status]
            with self.subTest(status=payslip_status):
                detail = api.get(f"{self.list_url}{payslip.pk}")
                self.assertEqual(detail.status_code, 200)
                self.assertEqual(detail.data["status"], payslip_status)
                self.assertEqual(api.get(self.pdf_url(payslip.pk)).status_code, 200)

    def test_employee_access_follows_approval_and_reversal(self):
        api = self.api_for(self.owner)
        payslip = self.own_slips["draft"]
        url = f"{self.list_url}{payslip.pk}"
        for payslip_status, expected in (
            ("draft", 403), ("confirmed", 200), ("review_ongoing", 403)
        ):
            with self.subTest(status=payslip_status):
                Payslip.objects.filter(pk=payslip.pk).update(status=payslip_status)
                self.assertEqual(api.get(url).status_code, expected)
