from unittest.mock import patch

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from oauthlib.oauth2 import InvalidGrantError

from klockin.testkit.factories import make_company, make_employee, make_user
from klockin_meet.models import GoogleCloudCredential


class GoogleMeetCallbackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Meet callback fixtures")
        cls.user = make_user("meet-callback-admin", is_superuser=True)
        make_employee(company=cls.company, email=cls.user.email, user=cls.user)

    def setUp(self):
        self.client.force_login(self.user)

    def authorize(self, **query):
        session = self.client.session
        session.update({
            "oauth_state": "fixture-state",
            "oauth_code_verifier": "fixture-code-verifier",
            "gmeet_oauth_credential_id": query.pop("credential_id", 999999),
        })
        session.save()
        return self.client.get(
            reverse("auth-callback"), {"state": "fixture-state", **query}
        )

    def assert_returned(self, response, message):
        self.assertRedirects(response, reverse("gmeet-view"), fetch_redirect_response=False)
        self.assertIn(message, [str(item) for item in get_messages(response.wsgi_request)])
        for key in ("oauth_state", "oauth_code_verifier", "gmeet_oauth_credential_id"):
            self.assertNotIn(key, self.client.session)

    @patch("klockin_meet.views._google_meet_flow")
    def test_user_denial_and_missing_config_return_without_provider_request(self, flow):
        declined = self.authorize(error="access_denied")
        self.assert_returned(declined, "Google Meet connection was canceled.")
        missing = self.authorize(code="fixture-test-code")
        self.assert_returned(missing, "Google Meet setup changed. Start the connection again.")
        flow.assert_not_called()

    @patch("klockin_meet.views._google_meet_flow")
    @patch("klockin_meet.views.GoogleCredential.from_google_credentials")
    def test_exchange_error_returns_to_meet_without_saving_credentials(self, save, flow):
        credential = GoogleCloudCredential.objects.create(
            company_id=self.company, client_id="fixture-id", client_secret="fixture-only",
            redirect_uris="https://example.test/meet/auth-callback/",
        )
        flow.return_value.fetch_token.side_effect = InvalidGrantError()
        failed = self.authorize(code="fixture-test-code", credential_id=credential.pk)
        self.assert_returned(failed, "Google Meet could not connect. Start the connection again.")
        self.assertEqual(flow.return_value.code_verifier, "fixture-code-verifier")
        save.assert_not_called()

    @patch("klockin_meet.views._google_meet_flow")
    @patch("klockin_meet.views.GoogleCredential.from_google_credentials")
    def test_start_binds_company_credential_and_successful_callback_saves(self, save, flow):
        credential = GoogleCloudCredential.objects.create(
            company_id=self.company, client_id="fixture-id", client_secret="fixture-only",
            redirect_uris="https://example.test/meet/auth-callback/",
        )
        flow.return_value.authorization_url.return_value = (
            "https://google.example.test/consent", "fixture-state"
        )
        flow.return_value.code_verifier = "fixture-code-verifier"
        started = self.client.get(reverse("authenticate-gmeet"))
        self.assertRedirects(
            started, "https://google.example.test/consent", fetch_redirect_response=False
        )
        self.assertEqual(self.client.session["gmeet_oauth_credential_id"], credential.pk)
        signed_in = self.client.get(
            reverse("auth-callback"), {"state": "fixture-state", "code": "fixture-test-code"}
        )
        self.assert_returned(signed_in, "Successfully authenticated with Google credentials.")
        self.assertEqual(flow.return_value.code_verifier, "fixture-code-verifier")
        self.assertEqual(save.call_args.args[0].employee_user_id_id, self.user.pk)
        self.assertIs(save.call_args.args[1], flow.return_value.credentials)
