from unittest.mock import patch

import requests
from django.contrib.messages import ERROR, SUCCESS, get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.urls import reverse

from klockin.testkit.factories import make_company, make_employee, make_user
from recruitment.models import LinkedInAccount, Recruitment
from recruitment.views.linkedin import post_recruitment_in_linkedin


class LinkedInFeedbackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("LinkedIn test fixtures")
        cls.admin = make_user("linkedin-fixture-admin", is_superuser=True)
        make_employee(company=company, email=cls.admin.email, user=cls.admin)
        cls.account = LinkedInAccount.objects.create(
            company_id=company, username="fixture-account", email="fixture@example.test",
            api_token="fixture-only", sub_id="fixture-id",
        )
        cls.recruitment = Recruitment.objects.create(
            title="Fixture role", description="<p>Local test</p>",
            company_id=company, publish_in_linkedin=True, linkedin_account_id=cls.account,
        )

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = reverse("val-linkedin", args=[self.account.pk])

    @patch("recruitment.views.linkedin.requests.get")
    def test_connection_success_and_failure_have_correct_message_categories(self, get):
        for code, expected in ((200, SUCCESS), (401, ERROR)):
            get.return_value.status_code = code
            response = self.client.get(self.url)
            feedback = list(get_messages(response.wsgi_request))
            self.assertEqual(feedback[-1].level, expected)
        get.side_effect = requests.Timeout("fixture private detail")
        response = self.client.get(self.url)
        feedback = list(get_messages(response.wsgi_request))
        self.assertEqual(feedback[-1].level, ERROR)
        self.assertIn("LinkedIn did not respond", str(feedback[-1]))

    @patch("recruitment.models.requests.get", side_effect=requests.Timeout)
    def test_account_save_validation_handles_transport_error(self, get):
        with self.assertRaisesMessage(ValidationError, "LinkedIn did not respond"):
            self.account.clean()

    def publish(self, **kwargs):
        request = RequestFactory().get("/")
        request.session = {}
        request._messages = FallbackStorage(request)
        result = post_recruitment_in_linkedin(request, self.recruitment, self.account, **kwargs)
        return result, [str(item) for item in get_messages(request)]

    @patch("recruitment.views.linkedin.requests.post")
    def test_publish_feedback_and_local_record_state_follow_provider_outcome(self, post):
        post.return_value.status_code = 401
        result, feedback = self.publish()
        self.assertFalse(result)
        self.assertIn("LinkedIn rejected publishing.", feedback[-1])
        self.recruitment.refresh_from_db()
        self.assertFalse(self.recruitment.publish_in_linkedin)
        self.assertIsNone(self.recruitment.linkedin_account_id_id)
        self.assertIsNone(self.recruitment.linkedin_post_id)

        self.recruitment.publish_in_linkedin = True
        self.recruitment.linkedin_account_id = self.account
        self.recruitment.save(update_fields=["publish_in_linkedin", "linkedin_account_id"])
        post.return_value.status_code = 201
        post.return_value.json.return_value = {"id": "fixture-post"}
        result, feedback = self.publish()
        self.assertTrue(result)
        self.assertIn("Recruitment published to LinkedIn.", feedback)
        self.recruitment.refresh_from_db()
        self.assertEqual(self.recruitment.linkedin_post_id, "fixture-post")
        self.assertEqual(self.recruitment.linkedin_account_id_id, self.account.pk)

    @patch("recruitment.views.linkedin.requests.post")
    @patch("recruitment.views.linkedin.requests.delete", side_effect=requests.Timeout)
    def test_uncertain_removal_retains_original_post_and_prevents_reposting(self, delete, post):
        self.recruitment.linkedin_post_id = "fixture-existing-post"
        self.recruitment.save(update_fields=["linkedin_post_id"])
        result, feedback = self.publish(previous_account=self.account)
        self.assertFalse(result)
        self.assertIn("LinkedIn could not confirm removal", feedback[-1])
        self.recruitment.refresh_from_db()
        self.assertEqual(self.recruitment.linkedin_post_id, "fixture-existing-post")
        post.assert_not_called()
