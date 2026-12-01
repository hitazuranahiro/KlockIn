from datetime import timedelta
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from klockin.testkit import make_company, make_employee, make_user
from klockin_documents.forms import DocumentForm
from klockin_documents.models import Document, DocumentRequest


class EmployeeDocumentUploadTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Document Self Service")
        cls.user = make_user("document-employee")
        cls.employee = make_employee(
            company=cls.company, email=cls.user.email, user=cls.user
        )
        cls.request = DocumentRequest.objects.create(title="Training document", format="txt")
        cls.request.employee_id.add(cls.employee)
        cls.document = Document.objects.get(
            document_request_id=cls.request, employee_id=cls.employee
        )

    def setUp(self):
        self.client.force_login(self.user)
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(MEDIA_ROOT=directory))

    def upload(self, name="replacement.txt"):
        return SimpleUploadedFile(name, b"Training confirmation", content_type="text/plain")

    def test_personal_document_without_expiry_does_not_need_reminder(self):
        form = DocumentForm(
            {"title": "Training confirmation", "employee_id": self.employee.pk},
            {"document": self.upload()},
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.save().expiry_date)

    def test_expiring_document_requires_a_non_negative_reminder(self):
        expiry_date = (timezone.localdate() + timedelta(days=5)).isoformat()
        for reminder in ("", "-1"):
            with self.subTest(reminder=reminder):
                form = DocumentForm(
                    {
                        "title": "Training confirmation",
                        "employee_id": self.employee.pk,
                        "expiry_date": expiry_date,
                        "notify_before": reminder,
                    },
                    {"document": self.upload()},
                )
                self.assertFalse(form.is_valid())
                self.assertIn("notify_before", form.errors)

    def test_employee_can_replace_a_rejected_document_and_requeue_review(self):
        self.document.document = "older-document.txt"
        self.document.status = "rejected"
        self.document.reject_reason = "Wrong version"
        self.document.save()
        link = reverse("file-upload", args=[self.document.pk])

        page = self.client.get(link, HTTP_HX_REQUEST="true")
        self.assertContains(page, 'name="document"')
        self.assertNotContains(page, 'name="status"')

        missing_file = self.client.post(link, HTTP_HX_REQUEST="true")
        self.assertContains(missing_file, "Choose a file to upload")
        self.document.refresh_from_db()
        self.assertEqual(self.document.status, "rejected")
        self.assertEqual(self.document.document.name, "older-document.txt")

        response = self.client.post(
            link, {"document": self.upload()}, HTTP_HX_REQUEST="true"
        )
        self.assertEqual(response.status_code, 200)
        self.document.refresh_from_db()
        with self.document.document.open("rb") as attachment:
            self.assertEqual(attachment.read(), b"Training confirmation")
        self.assertEqual(self.document.status, "requested")
        self.assertIsNone(self.document.reject_reason)
        self.assertFalse(self.document.can_submit_file)
