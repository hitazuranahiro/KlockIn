import json
from datetime import date

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from klockin.testkit import make_company, make_employee, make_user
from klockin.testkit.factories import make_payslip


class PayslipSelectionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Payroll selection")
        cls.user = make_user("payslip-selection", email="payslip-selection@example.test")
        employee = make_employee(company=company, email=cls.user.email, user=cls.user)
        colleague = make_employee(
            company=company, email="selection-colleague@example.test"
        )
        period = {"start_date": date(2026, 4, 1), "end_date": date(2026, 4, 30)}
        cls.own = make_payslip(employee=employee, **period)
        cls.colleague = make_payslip(employee=colleague, **period)

    def select(self, route, **filters):
        response = self.client.get(
            reverse(route),
            {"page": "all", "filter": json.dumps(filters)},
            headers={"HX-Request": "true"},
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_employee_filtered_selection_matches_own_unfiltered_selection(self):
        self.client.force_login(self.user)
        expected = {"payslip_ids": [str(self.own.pk)], "total_count": 1}
        self.assertEqual(self.select("payslip-select"), expected)
        self.assertEqual(self.select("payslip-select-filter", status="paid"), expected)
        self.assertEqual(
            self.select("payslip-select-filter", status="draft"),
            {"payslip_ids": [], "total_count": 0},
        )

    def test_payroll_viewer_can_select_matching_payslips_across_employees(self):
        self.user.user_permissions.add(
            Permission.objects.get(content_type__app_label="payroll", codename="view_payslip")
        )
        self.client.force_login(self.user)
        result = self.select("payslip-select-filter", status="paid")
        self.assertCountEqual(
            result["payslip_ids"], [str(self.own.pk), str(self.colleague.pk)]
        )
        self.assertEqual(result["total_count"], 2)
