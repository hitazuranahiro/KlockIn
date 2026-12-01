from datetime import date

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from klockin.testkit import make_company, make_employee, make_user
from klockin.testkit.factories import make_payslip


class PayslipReleaseVisibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Payroll release")
        cls.user = make_user("release-employee", email="release-employee@example.test")
        cls.employee = make_employee(company=company, email=cls.user.email, user=cls.user)
        cls.peer = make_employee(company=company, email="release-peer@example.test")
        cls.viewer = make_user("release-reviewer", email="release-reviewer@example.test")
        make_employee(company=company, email=cls.viewer.email, user=cls.viewer)
        cls.viewer.user_permissions.add(
            Permission.objects.get(content_type__app_label="payroll", codename="view_payslip")
        )

        cls.slips = {}
        for month, status in enumerate(("draft", "review_ongoing", "confirmed", "paid"), 1):
            cls.slips[status] = make_payslip(
                employee=cls.employee,
                start_date=date(2026, month, 1),
                end_date=date(2026, month, 27),
                status=status,
            )
        cls.peer_slip = make_payslip(
            employee=cls.peer, start_date=date(2026, 3, 1), end_date=date(2026, 3, 27)
        )

    def select_all(self, url, **filters):
        response = self.client.get(
            url, {"select_all": "true", **filters}, headers={"HX-Request": "true"}
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_employee_list_and_profile_tab_only_select_own_released_slips(self):
        self.client.force_login(self.user)
        expected = [self.slips[status].pk for status in ("confirmed", "paid")]
        list_url = reverse("payslip-list")
        profile_url = reverse("individual-payslip-tab-list", args=[self.employee.pk])
        for url in (list_url, profile_url):
            with self.subTest(url=url):
                self.assertCountEqual(self.select_all(url), expected)
                self.assertEqual(
                    self.select_all(url, status="draft", filter_applied="1"), []
                )
        self.assertEqual(
            self.select_all(reverse("individual-payslip-tab-list", args=[self.peer.pk])), []
        )

        legacy = self.client.get(reverse("filter-payslip"), headers={"HX-Request": "true"})
        self.assertEqual(legacy.status_code, 200)
        self.assertCountEqual([slip.pk for slip in legacy.context["payslips"]], expected)

    def test_unreleased_documents_are_unavailable_even_with_an_existing_link(self):
        self.client.force_login(self.user)
        for status in ("draft", "review_ongoing"):
            with self.subTest(status=status):
                slip = self.slips[status]
                detail_url = reverse("view-created-payslip", args=[slip.pk])
                preview_url = reverse("view-payslip-pdf", args=[slip.pk])
                document_url = reverse("payslip-pdf", args=[slip.pk])
                self.assertEqual(self.client.get(detail_url).status_code, 404)
                for url, options in (
                    (preview_url, {}),
                    (preview_url, {"preview": "1"}),
                    (document_url, {"download": "1"}),
                    (document_url, {"configure": "1"}),
                ):
                    response = self.client.get(url, options)
                    self.assertRedirects(
                        response, reverse("payslip-batch-tabs"), fetch_redirect_response=False
                    )

    def test_approval_releases_a_document_and_reversal_hides_that_link_again(self):
        self.client.force_login(self.user)
        slip = self.slips["review_ongoing"]
        url = reverse("view-payslip-pdf", args=[slip.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        slip.status = "confirmed"
        slip.save(update_fields=["status"])
        released = self.client.get(url)
        self.assertContains(released, "Payslip")
        self.assertIn("no-store", released.headers["Cache-Control"])
        slip.status = "review_ongoing"
        slip.save(update_fields=["status"])
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_payroll_view_permission_retains_review_access_to_drafts(self):
        self.client.force_login(self.viewer)
        self.assertCountEqual(
            self.select_all(reverse("payslip-list")),
            [self.peer_slip.pk, *(slip.pk for slip in self.slips.values())],
        )
        url = reverse("view-payslip-pdf", args=[self.slips["draft"].pk])
        self.assertContains(self.client.get(url), "Payslip")
