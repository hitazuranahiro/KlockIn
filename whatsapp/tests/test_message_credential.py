import json
from unittest.mock import patch

import requests
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from base.models import IntegrationApps
from klockin.testkit.factories import make_company, make_employee, make_user
from whatsapp.models import WhatsappCredientials


class WhatsAppTestMessageCredentialTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("WhatsApp test fixtures")
        cls.user = make_user("whatsapp-fixture-admin", is_superuser=True)
        make_employee(company=cls.company, email=cls.user.email, user=cls.user)
        IntegrationApps.objects.create(app_label="whatsapp", company=cls.company, is_enabled=True)
        for name in ("first", "selected"):
            credential = WhatsappCredientials.objects.create(
                meta_token=f"fixture-{name}-only",
                meta_business_id=f"fixture-{name}-business",
                meta_phone_number_id=f"fixture-{name}-phone",
                meta_phone_number=f"fixture-{name}",
                meta_webhook_token=f"fixture-{name}-webhook",
            )
            credential.company_id.add(cls.company)
            setattr(cls, name, credential)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse("send-test-message", args=[self.selected.pk])

    @patch("whatsapp.utils.requests.post")
    def test_non_employee_number_uses_selected_credential(self, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"messages": [{"id": "fixture-message"}]}
        self.assertEqual(self.selected.get_test_message_url(), self.url)
        self.assertContains(self.client.get(self.url), self.url)
        response = self.client.post(self.url, {"number": "+63 (917) 000-0123"})
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "WhatsApp accepted the test message.",
            [str(item) for item in get_messages(response.wsgi_request)],
        )
        self.assertTrue(post.call_args.args[0].endswith("/fixture-selected-phone/messages"))
        self.assertEqual(post.call_args.kwargs["json"]["to"], "639170000123")
        json.dumps(post.call_args.kwargs["json"])

    @patch("whatsapp.utils.requests.post")
    def test_provider_rejection_and_transport_failure_show_inline_error(self, post):
        for rejected in ("response", "timeout"):
            with self.subTest(rejected=rejected):
                post.return_value.status_code = 400
                post.return_value.json.return_value = {"error": {"message": "fixture private detail"}}
                post.side_effect = requests.Timeout("fixture private detail") if rejected == "timeout" else None
                response = self.client.post(self.url, {"number": "+63 (917) 000-0123"})
                self.assertContains(response, "WhatsApp could not confirm the test message.")
                self.assertContains(response, "+63 (917) 000-0123")
                self.assertNotContains(response, "fixture private detail")

    @patch("whatsapp.utils.requests.post")
    def test_invalid_number_and_missing_credential_never_contact_provider(self, post):
        response = self.client.post(self.url, {"number": "invalid"})
        self.assertContains(response, "Enter a phone number with its country code.")
        missing = reverse("send-test-message", args=[999999])
        self.assertEqual(self.client.post(missing, {"number": "639170000123"}).status_code, 404)
        post.assert_not_called()
