import json
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.core import mail
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from base.backends import DefaultHorillaMailBackend
from base.models import DynamicEmailConfiguration
from employee.threading import InvitationMailSendThread
from klockin.testkit.factories import make_company, make_employee, make_user


class InvitationDeliveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Invitation branch")
        cls.hr = make_user("invite-hr")
        cls.target = make_employee(
            company=cls.company, email="invited-employee@example.test"
        )
        cls.second = make_employee(
            company=cls.company, email="second-invited@example.test"
        )
        cls.other_hr = make_user("other-invite-hr")
        change = Permission.objects.get(
            content_type__app_label="employee", codename="change_employee"
        )
        for actor in (cls.hr, cls.other_hr):
            actor.user_permissions.add(change)
            make_employee(company=cls.company, email=actor.email, user=actor)

    @override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", WHITE_LABELLING=True
    )
    def test_svg_logo_falls_back_to_png_for_invitation_and_password_reset(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><path d="M0 0h1v1H0z"/></svg>'
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            self.company.icon.save("brand.svg", ContentFile(svg))
            self.client.force_login(self.hr)
            invitation = self.client.post(
                reverse("employee-send-invitation", args=[self.target.pk]),
                headers={"HX-Request": "true"},
            )
            self.assertEqual(invitation.status_code, 200)
            public = Client()
            requested = public.post(
                reverse("forgot-password"), {"email": self.target.email}
            )
            self.assertRedirects(requested, reverse("reset-send-success"))
            self.assertEqual(len(mail.outbox), 2)
            for out in mail.outbox:
                self.assertEqual(out.to, [self.target.email])
                self.assertEqual(out.attachments[0].get_content_type(), "image/png")
                self.assertEqual(out.attachments[0]["Content-ID"], "<company_logo>")

            token_path = re.search(
                r"http://testserver(/accounts/reset/[^/\s]+/[^/\s]+/)", mail.outbox[1].body
            ).group(1)
            ready = public.get(token_path)
            self.assertEqual(ready.status_code, 302)
            password = "December!Raven734"
            changed = public.post(
                ready.url, {"new_password1": password, "new_password2": password}
            )
            self.assertRedirects(changed, "/", fetch_redirect_response=False)
            user = self.target.employee_user_id
            user.refresh_from_db()
            self.assertTrue(user.check_password(password))

    @override_settings(EMAIL_BACKEND="base.backends.ConfiguredEmailBackend")
    def test_bulk_result_reports_each_send_and_keeps_originating_company(self):
        primary = make_company("Primary mail company")
        DynamicEmailConfiguration.objects.create(
            company_id=primary, is_primary=True, from_email="primary@example.test",
            display_name="Primary", host="primary.example.test", port=25,
        )
        DynamicEmailConfiguration.objects.create(
            company_id=self.company, is_primary=False, from_email="branch@example.test",
            display_name="Branch", host="branch.example.test", port=25,
        )
        self.client.force_login(self.hr)
        seen = {}

        def send_mail(form, subject, template, context, sender, recipient, **kwargs):
            seen[recipient] = sender
            return int(recipient == self.target.email)

        with (
            patch.object(InvitationMailSendThread, "start", InvitationMailSendThread.run),
            patch("employee.threading.close_old_connections"),
            patch("employee.views.ConfiguredEmailBackend", DefaultHorillaMailBackend),
            patch("employee.methods.methods.ConfiguredEmailBackend", DefaultHorillaMailBackend),
            patch("base.forms.PassWordResetForm.send_mail", autospec=True, side_effect=send_mail),
        ):
            accepted = self.client.post(
                reverse("employee-bulk-send-invitation"),
                {"ids": json.dumps([self.target.pk, self.second.pk, 999999])},
            )
        self.assertEqual(accepted.status_code, 202)
        self.assertEqual(
            seen, {self.target.email: "Branch <branch@example.test>",
                   self.second.email: "Branch <branch@example.test>"},
        )
        status_url = accepted.json()["status_url"]
        result = self.client.get(status_url)
        self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(result.json()["unavailable"], 1)
        self.assertCountEqual(
            result.json()["results"],
            [{"name": self.target.get_full_name(), "status": "sent"},
             {"name": self.second.get_full_name(), "status": "failed"}],
        )
        self.client.force_login(self.other_hr)
        self.assertEqual(self.client.get(status_url).status_code, 404)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_bulk_worker_renders_and_sends_a_real_invitation_to_local_outbox(self):
        self.client.force_login(self.hr)
        with (
            patch.object(InvitationMailSendThread, "start", InvitationMailSendThread.run),
            patch("employee.threading.close_old_connections"),
        ):
            accepted = self.client.post(
                reverse("employee-bulk-send-invitation"),
                {"ids": json.dumps([self.target.pk])},
            )
        self.assertEqual(accepted.status_code, 202)
        result = self.client.get(accepted.json()["status_url"]).json()
        self.assertEqual(result["results"][0]["status"], "sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.target.email])
        self.assertIn("http://testserver/accounts/reset/", mail.outbox[0].body)

    @override_settings(EMAIL_BACKEND="base.backends.ConfiguredEmailBackend")
    def test_missing_configuration_and_invalid_selection_do_not_return_success(self):
        self.client.force_login(self.hr)
        url = reverse("employee-bulk-send-invitation")
        invalid = self.client.post(url, {"ids": "not JSON"})
        self.assertEqual(invalid.status_code, 400)
        unavailable = self.client.post(url, {"ids": json.dumps([self.target.pk])})
        self.assertEqual(unavailable.status_code, 400)
        self.assertIn("not configured", unavailable.json()["message"])
