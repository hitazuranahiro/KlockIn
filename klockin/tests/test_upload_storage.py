from io import BytesIO
from unittest.mock import patch

from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import SimpleTestCase, override_settings

from klockin.upload_storage import UPLOAD_NAME_ATTEMPTS


@override_settings(
    MEDIA_URL="/media/",
    KLOCKIN_S3_ENDPOINT_URL="https://storage.example.test",
    KLOCKIN_S3_BUCKET="klockin-test",
    KLOCKIN_S3_REGION="auto",
    KLOCKIN_S3_ACCESS_KEY_ID="test",
    KLOCKIN_S3_SECRET_ACCESS_KEY="test",
    STORAGES={
        "default": {"BACKEND": "klockin.upload_storage.PrivateUploadStorage"},
    },
)
class PrivateUploadStorageTests(SimpleTestCase):
    def test_default_storage_round_trip_uses_private_object_and_application_url(self):
        name = "employee/documents/My Contract.pdf"
        key = "uploads/" + name
        data = b"%PDF test document"
        location = {"Bucket": "klockin-test", "Key": key}
        client = default_storage.connection.meta.client
        with Stubber(client) as stub:
            stub.add_client_error("head_object", "404", http_status_code=404, expected_params=location)
            stub.add_response("put_object", {}, {
                **location,
                "ContentLength": len(data),
                "IfNoneMatch": "*",
                "ContentType": "application/pdf",
                "Body": ANY,
            })
            stub.add_response("get_object", {
                "Body": StreamingBody(BytesIO(data), len(data)),
                "ContentLength": len(data),
            }, location)
            self.assertEqual(default_storage.save(name, ContentFile(data)), name)
            self.assertEqual(default_storage.url(name), "/media/employee/documents/My%20Contract.pdf")
            with default_storage.open(name, "rb") as source:
                self.assertEqual(source.read(), data)
            stub.assert_no_pending_responses()

    def test_internal_filenames_cannot_be_read_or_linked(self):
        for name in (".generated_secret_key", "x/../profile.png", "x//profile.png", "x\\profile.png"):
            with self.subTest(name=name):
                with self.assertRaises(SuspiciousFileOperation):
                    default_storage.url(name)
                with self.assertRaises(SuspiciousFileOperation):
                    default_storage.open(name, "rb")

    def test_conditional_collision_uses_another_name_without_overwriting(self):
        original = b"%PDF existing document"
        uploaded = b"%PDF new document"
        requested_name = "employee/documents/contract.pdf"
        alternative_name = "employee/documents/contract_retry.pdf"
        first = {"Bucket": "klockin-test", "Key": f"uploads/{requested_name}"}
        second = {"Bucket": "klockin-test", "Key": f"uploads/{alternative_name}"}
        parameters = {
            "ContentLength": len(uploaded),
            "IfNoneMatch": "*",
            "ContentType": "application/pdf",
            "Body": ANY,
        }
        with (
            patch.object(default_storage, "get_alternative_name", return_value="contract_retry.pdf"),
            Stubber(default_storage.connection.meta.client) as stub,
        ):
            stub.add_client_error("head_object", "404", http_status_code=404, expected_params=first)
            stub.add_client_error("put_object", "PreconditionFailed", http_status_code=412, expected_params={**first, **parameters})
            stub.add_client_error("head_object", "404", http_status_code=404, expected_params=second)
            stub.add_response("put_object", {}, {**second, **parameters})
            for location, data in ((first, original), (second, uploaded)):
                stub.add_response("get_object", {
                    "Body": StreamingBody(BytesIO(data), len(data)), "ContentLength": len(data)
                }, location)

            self.assertEqual(default_storage.save(requested_name, ContentFile(uploaded)), alternative_name)
            for name, data in ((requested_name, original), (alternative_name, uploaded)):
                with default_storage.open(name, "rb") as source:
                    self.assertEqual(source.read(), data)
            stub.assert_no_pending_responses()

    def test_retry_is_bounded_and_rewinds_the_upload_each_time(self):
        data = b"payload"
        received = []

        def collide(name, source, size):
            received.append((name, size, source.read()))
            raise FileExistsError

        with (
            patch.object(default_storage, "exists", return_value=False),
            patch.object(default_storage, "write_if_absent", side_effect=collide),
        ):
            with self.assertRaises(FileExistsError):
                default_storage.save("notes.txt", ContentFile(data), max_length=25)
        self.assertEqual(len({name for name, _, _ in received}), UPLOAD_NAME_ATTEMPTS)
        self.assertTrue(all(len(name) <= 25 and size == len(data) and body == data for name, size, body in received))

    def test_conditional_conflict_retries_same_key_with_original_bytes(self):
        data = b"payload"
        received = []

        def write(**parameters):
            received.append((parameters["Key"], parameters["IfNoneMatch"], parameters["Body"].read()))
            if len(received) == 1:
                raise ClientError({"Error": {"Code": "ConditionalRequestConflict"}}, "PutObject")

        source = BytesIO(b"prefix" + data)
        source.seek(len(b"prefix"))
        with patch.object(default_storage.connection.meta.client, "put_object", side_effect=write):
            default_storage.write_if_absent("notes.txt", source, len(data))

        self.assertEqual(received, [("uploads/notes.txt", "*", data)] * 2)

    def test_absent_key_does_not_mask_provider_failure(self):
        location = {"Bucket": "klockin-test", "Key": "uploads/missing.png"}
        with Stubber(default_storage.connection.meta.client) as stub:
            stub.add_client_error("get_object", "NoSuchKey", http_status_code=404, expected_params=location)
            stub.add_client_error("get_object", "AccessDenied", http_status_code=403, expected_params=location)
            with self.assertRaises(FileNotFoundError):
                default_storage.open("missing.png", "rb")
            with self.assertRaises(OSError) as unavailable:
                default_storage.open("missing.png", "rb")
            self.assertNotIsInstance(unavailable.exception, FileNotFoundError)
