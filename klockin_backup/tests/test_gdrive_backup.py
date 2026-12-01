from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from klockin.testkit import make_company, make_employee, make_user
from klockin_backup.forms import GdriveBackupSetupForm
from klockin_backup.models import GoogleDriveBackup
from klockin_backup.scheduler import next_backup_time, run_due_gdrive_backup

CREDENTIALS = b'{"web":{"client_id":"synthetic-client","client_secret":"synthetic-secret"}}'


def uploaded_credentials(content=CREDENTIALS):
    return SimpleUploadedFile("fixture.json", content, content_type="application/json")


class GoogleDriveScheduleTests(TestCase):
    def test_rejects_invalid_intervals_and_daily_times(self):
        schedules = (
            ({"interval": True, "seconds": 0}, "seconds"),
            ({"fixed": True, "hour": 24, "minute": 60}, "hour"),
            ({"fixed": True, "hour": 8, "minute": 60}, "minute"),
            ({"interval": True, "seconds": 30, "fixed": True, "hour": 8}, "__all__"),
            ({}, "__all__"),
        )
        for schedule, field in schedules:
            with self.subTest(schedule=schedule):
                form = GdriveBackupSetupForm(
                    data={"gdrive_folder_id": "fixture", "backup_db": True, **schedule},
                    files={"oauth_credentials_file": uploaded_credentials()},
                )
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)

    def test_rejects_an_invalid_credentials_upload(self):
        form = GdriveBackupSetupForm(
            data={"gdrive_folder_id": "fixture", "backup_db": True, "interval": True, "seconds": 15},
            files={"oauth_credentials_file": uploaded_credentials(b'{"web": []}')},
        )
        self.assertFalse(form.is_valid())
        self.assertIn("oauth_credentials_file", form.errors)

    def test_schedule_advances_from_the_current_time(self):
        now = datetime(2026, 12, 1, 8, 0, tzinfo=ZoneInfo("Asia/Manila"))
        with self.settings(TIME_ZONE="Asia/Manila"):
            self.assertEqual(
                next_backup_time(GoogleDriveBackup(interval=True, seconds=15), now),
                now + timedelta(seconds=15),
            )
            self.assertEqual(
                next_backup_time(GoogleDriveBackup(fixed=True, hour=8, minute=30), now),
                now.replace(minute=30),
            )
            self.assertEqual(
                next_backup_time(GoogleDriveBackup(fixed=True, hour=8), now),
                now + timedelta(days=1),
            )

    def test_due_backup_runs_once_and_reuses_existing_provider_pipeline(self):
        now = timezone.now()
        backup = GoogleDriveBackup.objects.create(
            interval=True, seconds=30, next_run_at=now, active=True,
            backup_db=True, backup_media=True, gdrive_folder_id="fixture-folder",
            refresh_token="fixture-refresh-token", oauth_credentials_file="fixture.json",
        )

        def dump_fixture(**kwargs):
            kwargs["output_file"].write_bytes(b"db fixture")

        def zip_fixture(*args):
            args[1].write_bytes(b"media fixture")

        artifacts = []

        def upload_fixture(path, credentials, folder):
            artifacts.append((Path(path).name, path.read_bytes(), credentials, folder))

        with (
            patch("klockin_backup.scheduler.timezone.now", return_value=now),
            patch("klockin_backup.scheduler.authenticate", return_value="fixture-auth"),
            patch("klockin_backup.scheduler.dump_postgres_db", side_effect=dump_fixture),
            patch("klockin_backup.scheduler.zip_folder", side_effect=zip_fixture),
            patch("klockin_backup.scheduler.zip_uploaded_files", side_effect=zip_fixture),
            patch("klockin_backup.scheduler.upload_file", side_effect=upload_fixture),
        ):
            run_due_gdrive_backup()
            run_due_gdrive_backup()
        self.assertEqual(
            artifacts,
            [
                ("backupdb.dump", b"db fixture", "fixture-auth", "fixture-folder"),
                ("media.zip", b"media fixture", "fixture-auth", "fixture-folder"),
            ],
        )
        backup.refresh_from_db()
        self.assertEqual(backup.next_run_at, now + timedelta(seconds=30))

    def test_initial_schedule_after_upgrade_and_invalid_or_paused_config(self):
        now = timezone.now()
        backup = GoogleDriveBackup.objects.create(
            active=True, interval=True, seconds=10, backup_db=True,
            refresh_token="fixture-ref", oauth_credentials_file="fixture.json",
        )
        with (
            patch("klockin_backup.scheduler.timezone.now", return_value=now),
            patch("klockin_backup.scheduler.google_drive_backup") as run,
        ):
            run_due_gdrive_backup()
            backup.refresh_from_db()
            self.assertEqual(backup.next_run_at, now + timedelta(seconds=10))
            GoogleDriveBackup.objects.filter(pk=backup.pk).update(active=False, next_run_at=now)
            run_due_gdrive_backup()
            GoogleDriveBackup.objects.filter(pk=backup.pk).update(active=True, seconds=0)
            run_due_gdrive_backup()
            run.assert_not_called()
        backup.refresh_from_db()
        self.assertFalse(backup.active)
        self.assertIsNone(backup.next_run_at)


@skipUnless(connection.vendor == "postgresql", "Google Drive backups require PostgreSQL")
class GoogleDriveAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user("drive-backup-admin", is_superuser=True)
        make_employee(company=make_company("Backup QA"), user=cls.admin, email=cls.admin.email)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_admin_creates_edits_starts_pauses_and_removes_settings(self):
        url = reverse("gdrive")
        switch = reverse("gdrive_start_stop")
        remove = reverse("gdrive_delete")
        values = {"gdrive_folder_id": "fixture-folder", "backup_db": True, "interval": True, "seconds": 15}
        with TemporaryDirectory() as media_root, self.settings(MEDIA_ROOT=media_root):
            self.assertContains(self.client.get(url), "Google Drive Backup")
            self.assertRedirects(
                self.client.post(
                    url,
                    {
                        **values,
                        "oauth_credentials_file": uploaded_credentials(),
                        "refresh_token": "fixture-refresh",
                    },
                ),
                url,
                fetch_redirect_response=False,
            )
            saved = GoogleDriveBackup.objects.get()
            with saved.oauth_credentials_file.open("rb") as stream:
                self.assertEqual(stream.read(), CREDENTIALS)
            self.assertFalse(saved.active)
            self.assertNotContains(self.client.get(url), "fixture-refresh")

            self.assertEqual(self.client.get(switch).status_code, 405)
            self.assertEqual(self.client.get(remove).status_code, 405)
            self.assertEqual(self.client.post(switch, {"action": "start"}).status_code, 302)
            saved.refresh_from_db()
            self.assertTrue(saved.active)
            due = saved.next_run_at
            self.assertIsNotNone(due)
            self.assertEqual(self.client.post(switch, {"action": "start"}).status_code, 302)
            saved.refresh_from_db()
            self.assertEqual(saved.next_run_at, due)

            self.assertEqual(self.client.post(switch, {"action": "stop"}).status_code, 302)
            saved.refresh_from_db()
            self.assertFalse(saved.active)
            self.assertIsNone(saved.next_run_at)
            self.assertEqual(self.client.post(switch, {"action": "start"}).status_code, 302)
            self.assertEqual(self.client.post(url, {**values, "seconds": 20}).status_code, 302)
            saved.refresh_from_db()
            self.assertEqual(saved.seconds, 20)
            self.assertEqual(saved.refresh_token, "fixture-refresh")
            self.assertTrue(saved.oauth_credentials_file)
            self.assertFalse(saved.active)
            self.assertIsNone(saved.next_run_at)
            self.assertEqual(self.client.post(remove).status_code, 302)
            self.assertFalse(GoogleDriveBackup.objects.exists())
