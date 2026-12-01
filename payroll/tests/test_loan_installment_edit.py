"""Editing an installment reports through the page's own toast and re-spreads the balance."""

from datetime import date
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from klockin.testkit import make_company, make_employee, make_user
from payroll.models.models import LoanAccount, Payslip


class EditInstallmentAmountTests(TestCase):
    def setUp(self):
        user = make_user("loanadmin", is_superuser=True)
        company = make_company("Loan Co")
        make_employee(company=company, email="loanadmin@test.horilla", user=user)
        self.client.force_login(user)
        self.employee = make_employee(company=company, email="borrower@test.horilla")
        self.loan = LoanAccount.objects.create(
            employee_id=self.employee,
            title="Loan",
            loan_amount=12000,
            provided_date=date(2026, 4, 1),
            installments=4,
            installment_start_date=date(2026, 5, 1),
            type="loan",
        )

    def _edit(self, amount):
        first = self.loan.deduction_ids.order_by("one_time_date").first()
        url = f"{reverse('edit-installment-amount')}?loan_id={self.loan.pk}&ded_id={first.pk}"
        return self.client.post(url, {"amount": amount}, HTTP_HX_REQUEST="true")

    def test_the_response_asks_the_page_to_show_its_message(self):
        self.assertEqual(self._edit("1000").headers.get("HX-Trigger"), "showMessages")

    def test_the_edited_amount_is_saved_and_the_balance_is_spread_over_the_rest(self):
        """The money the borrower still owes must keep adding up to the loan."""
        self._edit("1000")
        amounts = list(
            self.loan.deduction_ids.order_by("one_time_date").values_list(
                "amount", flat=True
            )
        )
        self.assertEqual(amounts[0], 1000)
        self.assertEqual(amounts[1:], [3666.67, 3666.67, 3666.66])
        self.assertEqual(sum(Decimal(str(amount)) for amount in amounts), Decimal("12000"))
        self.loan.refresh_from_db()
        self.assertEqual(self.loan.installments, 4)

    def test_invalid_amounts_leave_the_schedule_untouched(self):
        for amount in ("-100", "not a number", "1.001", "Infinity", ""):
            with self.subTest(amount=amount):
                response = self._edit(amount)
                self.assertEqual(response.headers.get("HX-Trigger"), "showMessages")
                self.assertEqual(list(self.loan.deduction_ids.values_list("amount", flat=True)), [3000] * 4)

    def test_editing_an_earlier_pending_amount_preserves_later_recorded_installment(self):
        last = self.loan.deduction_ids.order_by("one_time_date").last()
        payslip = Payslip.objects.create(
            employee_id=self.employee,
            start_date=date(2026, 8, 1),
            end_date=date(2026, 8, 31),
            status="paid",
            pay_head_data={},
        )
        payslip.installment_ids.add(last)

        self._edit("1000")
        last.refresh_from_db()
        self.assertEqual(last.amount, 3000)
        self.assertTrue(payslip.installment_ids.filter(pk=last.pk).exists())
        amounts = list(self.loan.deduction_ids.order_by("one_time_date").values_list("amount", flat=True))
        self.assertEqual(amounts, [1000, 4000, 4000, 3000])

        self._edit("12000")
        self.assertEqual(
            list(self.loan.deduction_ids.order_by("one_time_date").values_list("amount", flat=True)),
            [9000, 3000],
        )
        self.assertTrue(payslip.installment_ids.filter(pk=last.pk).exists())
