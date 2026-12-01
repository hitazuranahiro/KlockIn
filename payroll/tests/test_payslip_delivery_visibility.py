from datetime import date
from unittest.mock import Mock, patch

from django.contrib.auth.models import Permission
from django.http import HttpResponse
from django.test import RequestFactory, TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from klockin.testkit.factories import make_company, make_employee, make_payslip, make_user
from payroll.models.models import Contract, Payslip
from payroll.tests.factories_payroll import make_active_contract
from payroll.threadings.mail import MailSendThread


class PayslipDeliveryVisibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Payslip delivery")
        cls.admin = make_user(
            "payslip-mail-admin", email="payslip-mail-admin@example.test", is_superuser=True
        )
        cls.sender = make_employee(company=cls.company, email=cls.admin.email, user=cls.admin)
        cls.first_recipient = make_employee(company=cls.company, email="first@example.test")
        cls.second_recipient = make_employee(company=cls.company, email="second@example.test")
        states = (
            ("confirmed", cls.first_recipient),
            ("paid", cls.second_recipient),
            ("draft", cls.first_recipient),
            ("review_ongoing", cls.second_recipient),
        )
        for month, (status, employee) in enumerate(states, 1):
            setattr(
                cls,
                status,
                make_payslip(
                    employee=employee,
                    start_date=date(2026, month, 1),
                    end_date=date(2026, month, 28),
                    status=status,
                ),
            )

    def setUp(self):
        self.client.force_login(self.admin)
        self.api = APIClient()
        self.api.force_authenticate(user=self.admin)

    def web_send(self, *payslips):
        return self.client.get(
            reverse("send-slip"),
            {"id": [payslip.pk for payslip in payslips]},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )

    def api_send(self, *payslips):
        return self.api.post(
            "/api/v1/payroll/payslip-send-mail/",
            {"id": [payslip.pk for payslip in payslips]},
            format="json",
        )

    def test_mail_action_without_a_selection_returns_to_the_payslip_page(self):
        response = self.client.get(reverse("send-slip"))
        self.assertRedirects(response, reverse("view-payslip"))

    @patch("payroll.views.component_views.MailSendThread")
    @patch("klockin_api.api_views.payroll.views.MailSendThread")
    def test_web_and_api_reject_entire_selection_with_unreleased_payslip(
        self, api_worker, web_worker
    ):
        for send in (self.web_send, self.api_send):
            for unreleased in (self.draft, self.review_ongoing):
                with self.subTest(send=send.__name__, status=unreleased.status):
                    response = send(self.confirmed, unreleased)
                    self.assertEqual(response.status_code, 400)
        web_worker.assert_not_called()
        api_worker.assert_not_called()

    @patch("payroll.views.component_views.ConfiguredEmailBackend")
    @patch("klockin_api.api_views.payroll.views.ConfiguredEmailBackend")
    @patch("payroll.views.component_views.MailSendThread")
    @patch("klockin_api.api_views.payroll.views.MailSendThread")
    def test_web_and_api_accept_confirmed_and_paid(
        self, api_worker, web_worker, api_backend, web_backend
    ):
        api_backend.return_value.dynamic_username_with_display_name = "Payroll"
        web_backend.return_value.dynamic_from_email_with_display_name = "Payroll"
        expected_ids = sorted([self.confirmed.pk, self.paid.pk])
        self.assertEqual(self.web_send(self.confirmed, self.paid).status_code, 200)
        self.assertEqual(self.api_send(self.confirmed, self.paid).status_code, 200)
        for worker in (web_worker, api_worker):
            self.assertEqual(worker.call_args.args[1], expected_ids)
            worker.return_value.start.assert_called_once()

    def test_worker_rechecks_approval_and_marks_only_successful_recipient(self):
        request = RequestFactory().get("/")
        request.user = self.admin
        self.draft.status = "confirmed"
        self.draft.save(update_fields=["status"])
        worker = MailSendThread(request, [self.confirmed.pk, self.paid.pk, self.draft.pk])
        self.draft.status = "review_ongoing"
        self.draft.save(update_fields=["status"])
        delivered_to = []

        def success_for_first_recipient(*args, **kwargs):
            self.assertEqual(len(kwargs["attachments"]), 1)
            recipient = args[3][0]
            delivered_to.append(recipient)
            email = Mock()
            email.send.return_value = int(recipient == self.first_recipient.email)
            return email

        with (
            patch(
                "payroll.threadings.mail.payslip_pdf",
                side_effect=lambda *args: HttpResponse(b"%PDF-", content_type="application/pdf"),
            ) as render_pdf,
            patch("payroll.threadings.mail.render_to_string", return_value=""),
            patch("payroll.threadings.mail.ConfiguredEmailBackend"),
            patch("payroll.threadings.mail.EmailMessage", side_effect=success_for_first_recipient),
        ):
            worker.run()

        self.assertCountEqual(delivered_to, [self.first_recipient.email, self.second_recipient.email])
        self.assertCountEqual(
            [call.args[1] for call in render_pdf.call_args_list],
            [self.confirmed.pk, self.paid.pk],
        )
        self.confirmed.refresh_from_db()
        self.paid.refresh_from_db()
        self.draft.refresh_from_db()
        self.assertTrue(self.confirmed.sent_to_employee)
        self.assertFalse(self.paid.sent_to_employee)
        self.assertFalse(self.draft.sent_to_employee)

    def test_add_only_can_create_a_draft_without_notifying_employee(self):
        creator = make_user("payslip-drafter", email="drafter@example.test")
        make_employee(company=self.company, email=creator.email, user=creator)
        creator.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="payroll", codename="add_payslip"
            )
        )
        self.client.force_login(creator)
        Contract.objects.filter(employee_id=self.first_recipient).delete()
        make_active_contract(self.first_recipient)
        start, end = date(2026, 5, 1), date(2026, 5, 31)
        form = {
            "employee_id": self.first_recipient.pk,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
        calculation = {
            "start_date": start,
            "end_date": end,
            "contract_wage": 30000,
            "basic_pay": 30000,
            "gross_pay": 30000,
            "total_deductions": 1000,
            "net_pay": 29000,
            "json_data": "{}",
            "installments": [],
        }
        create_url = reverse("create-payslip")
        with (
            patch("payroll.views.component_views.payroll_calculation", return_value=calculation) as calculate,
            patch("payroll.views.component_views.notify.send") as notify,
        ):
            for status in ("confirmed", "paid"):
                response = self.client.post(
                    f"{create_url}?status={status}", form, headers={"HX-Request": "true"}
                )
                self.assertEqual(response.status_code, 403)
            calculate.assert_not_called()
            response = self.client.post(
                create_url, form, headers={"HX-Request": "true"}
            )
            self.assertEqual(response.status_code, 200)
            notify.assert_not_called()

        self.assertEqual(
            Payslip.objects.get(employee_id=self.first_recipient, start_date=start).status,
            "draft",
        )
