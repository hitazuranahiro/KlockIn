"""Use the ticket or comment URL when uploading helpdesk attachments."""

from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from helpdesk.models import Attachment, Comment, Ticket, TicketType
from klockin.testkit import make_company, make_employee, make_user


class HelpdeskAttachmentTests(TestCase):
    prefix = "/api/v1/helpdesk"

    @classmethod
    def setUpTestData(cls):
        company = make_company("Helpdesk Attachments")
        outside_company = make_company("Other Helpdesk Company", hq=False)
        actors = [
            ("owner", company),
            ("assignee", company),
            ("colleague", company),
            ("outside", outside_company),
        ]
        cls.users = {}
        employees = {}
        for role, employer in actors:
            user = make_user(f"attachment-{role}", email=f"{role}@example.test")
            employees[role] = make_employee(company=employer, email=user.email, user=user)
            cls.users[role] = user

        ticket_type = TicketType.objects.create(
            title="Support QA", type="complaint", prefix="SUP"
        )
        cls.ticket = Ticket.objects.create(
            title="Helpdesk attachment",
            employee_id=employees["owner"],
            ticket_type=ticket_type,
            description="Fictional support issue",
            assigning_type="individual",
            raised_on=str(employees["assignee"].pk),
        )
        cls.ticket.assigned_to.add(employees["assignee"])
        cls.comment = Comment.objects.create(
            comment="Fictional support comment",
            employee_id=employees["assignee"],
            ticket=cls.ticket,
        )
        cls.other_ticket = Ticket.objects.create(
            title="Other helpdesk ticket",
            employee_id=employees["owner"],
            ticket_type=ticket_type,
            description="Separate fictional support issue",
            assigning_type="individual",
            raised_on=str(employees["assignee"].pk),
        )

    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        settings = self.settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.ticket_url = f"{self.prefix}/ticket/{self.ticket.pk}/attachment/"
        self.comment_url = f"{self.prefix}/comment/{self.comment.pk}/attachment/"

    def client_for(self, role):
        client = APIClient()
        token = AccessToken.for_user(self.users[role])
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return client

    @staticmethod
    def upload():
        return SimpleUploadedFile(
            "support.txt", b"Fictional local support evidence", content_type="text/plain"
        )

    def detail_url(self, attachment):
        return f"{self.prefix}/attachment/{attachment.pk}/"

    def test_ticket_owner_can_upload_with_only_the_url_parent(self):
        client = self.client_for("owner")
        response = client.post(
            self.ticket_url,
            {"file": self.upload(), "description": "Ticket evidence"},
            format="multipart",
        )

        self.assertEqual(response.status_code, 201, response.data)
        attachment = Attachment.objects.get(pk=response.data["id"])
        self.assertEqual(attachment.ticket, self.ticket)
        self.assertIsNone(attachment.comment)
        self.assertEqual(response.data["description"], "Ticket evidence")
        self.assertEqual(response.data["format"], "file")
        with attachment.file.open("rb") as uploaded:
            self.assertEqual(uploaded.read(), b"Fictional local support evidence")
        fetched = client.get(self.ticket_url)
        self.assertEqual(fetched.status_code, 200, fetched.data)
        self.assertEqual(
            [file["id"] for file in fetched.data["results"]], [attachment.pk]
        )
        self.assertEqual(client.get(self.detail_url(attachment)).status_code, 200)

    def test_assignee_can_upload_a_comment_file_and_old_parent_fields_are_ignored(self):
        assignee = self.client_for("assignee")
        response = assignee.post(
            self.comment_url,
            {
                "file": self.upload(),
                "description": "Comment evidence",
                "ticket": self.other_ticket.pk,
                "ticket_id": self.other_ticket.pk,
                "comment": self.comment.pk,
                "comment_id": self.comment.pk,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201, response.data)
        attachment = Attachment.objects.get(pk=response.data["id"])
        self.assertEqual(
            (attachment.ticket, attachment.comment), (self.ticket, self.comment)
        )
        owner = self.client_for("owner")
        for path in (self.ticket_url, self.comment_url):
            fetched = owner.get(path)
            self.assertEqual(fetched.status_code, 200, fetched.data)
            self.assertEqual(
                [file["id"] for file in fetched.data["results"]], [attachment.pk]
            )
        self.assertEqual(owner.get(self.detail_url(attachment)).status_code, 200)
        self.assertEqual(assignee.get(self.detail_url(attachment)).status_code, 200)

    def test_other_employees_cannot_manage_or_read_these_attachments(self):
        attachment = Attachment.objects.create(comment=self.comment, file=self.upload())
        for role, expected in (("colleague", 403), ("outside", 404)):
            client = self.client_for(role)
            for path in (self.ticket_url, self.comment_url):
                self.assertEqual(client.get(path).status_code, expected)
                refused = client.post(
                    path, {"file": self.upload()}, format="multipart"
                )
                self.assertEqual(refused.status_code, expected)
            self.assertEqual(client.get(self.detail_url(attachment)).status_code, expected)
        self.assertEqual(
            list(self.comment.comment_attachment.values_list("pk", flat=True)),
            [attachment.pk],
        )
        self.assertFalse(self.ticket.ticket_attachment.exists())
        owner = self.client_for("owner")
        self.assertEqual(owner.get(self.detail_url(attachment)).status_code, 200)

    def test_upload_needs_a_file(self):
        response = self.client_for("owner").post(
            self.ticket_url, {"description": "No file"}, format="multipart"
        )

        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("file", response.data)
        self.assertFalse(self.ticket.ticket_attachment.exists())
