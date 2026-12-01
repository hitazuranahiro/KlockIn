from pathlib import Path
from tempfile import TemporaryDirectory

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from klockin.scheduling import register_job

from .gdrive import authenticate, upload_file
from .models import GoogleDriveBackup
from .pgdump import dump_postgres_db
from .zip import zip_folder, zip_uploaded_files


# def backup_database():
#     folder_path = DBBACKUP_STORAGE_OPTIONS['location']
#     local_backup = LocalBackup.objects.first()
#     if folder_path and local_backup:
#         DBBACKUP_STORAGE_OPTIONS['location'] = local_backup.backup_path
#         folder_path = DBBACKUP_STORAGE_OPTIONS['location']
#         if local_backup.backup_db:
#             call_command('dbbackup')
#         if local_backup.backup_media:
#             call_command("mediabackup")
#         files = sorted(os.listdir(folder_path), key=lambda x: os.path.getctime(os.path.join(folder_path, x)))

#         # Remove all files except the last two
#         if len(files) > 2:
#             for file_name in files[:-2]:
#                 file_path = os.path.join(folder_path, file_name)
#                 if os.path.isfile(file_path):
#                     try:
#                         os.remove(file_path)
#                     except:
#                         pass


# def start_backup_job():
#     """
#     Start the backup job based on the LocalBackup configuration.
#     """
#     # Check if any LocalBackup object exists
#     if LocalBackup.objects.exists():
#         local_backup = LocalBackup.objects.first()

#             # Remove existing job if it exists
#         try:
#             scheduler.remove_job('backup_job')
#         except:
#             pass

#         # Add new job based on LocalBackup configuration
#         if local_backup.interval:
#             scheduler.add_job(backup_database, 'interval', seconds=local_backup.seconds, id='backup_job')
#         else:
#             scheduler.add_job(backup_database, trigger='cron', hour=local_backup.hour, minute=local_backup.minute, id='backup_job')
#         # Start the scheduler if it's not already running
#         if not scheduler.running:
#             scheduler.start()
#     else:
#         stop_backup_job()


# def stop_backup_job():
#     """
#     Stop the backup job if it exists.
#     """
#     try:
#         scheduler.remove_job('backup_job')
#     except:
#         pass


# def restart_backup_job():
#     """
#     Restart the backup job by stopping it and starting it again.
#     """
#     stop_backup_job()
#     start_backup_job()


def backup_is_configured(backup):
    return bool(
        backup.oauth_credentials_file
        and (backup.access_token or backup.refresh_token)
        and (backup.backup_db or backup.backup_media)
    )


def next_backup_time(backup, now):
    if bool(backup.interval) == bool(backup.fixed):
        return None
    if backup.interval and backup.seconds and backup.seconds > 0:
        trigger = IntervalTrigger(seconds=backup.seconds, start_date=now)
        return trigger.get_next_fire_time(now, now)
    if backup.fixed and backup.hour is not None and 0 <= backup.hour <= 23:
        minute = backup.minute or 0
        if 0 <= minute <= 59:
            trigger = CronTrigger(
                hour=backup.hour, minute=minute, timezone=settings.TIME_ZONE
            )
            return trigger.get_next_fire_time(now, now)
    return None


def google_drive_backup(google_drive):
    credentials = authenticate(google_drive)
    folder_id = google_drive.gdrive_folder_id
    with TemporaryDirectory(prefix="klockin-drive-backup-") as directory:
        if google_drive.backup_db:
            db = settings.DATABASES["default"]
            output_file = Path(directory) / "backupdb.dump"
            dump_postgres_db(
                db_name=db["NAME"],
                username=db["USER"],
                output_file=output_file,
                password=db["PASSWORD"],
                host=db.get("HOST") or "localhost",
                port=db.get("PORT") or 5432,
            )
            upload_file(output_file, credentials, folder_id)
        if google_drive.backup_media:
            output_file = Path(directory) / "media.zip"
            if hasattr(default_storage, "iter_upload_names"):
                zip_uploaded_files(default_storage, output_file)
            else:
                zip_folder(settings.MEDIA_ROOT, output_file)
            upload_file(output_file, credentials, folder_id)


def run_due_gdrive_backup():
    """Claim the due backup before making the external call in the worker."""
    now = timezone.now()
    with transaction.atomic():
        config = GoogleDriveBackup.objects.select_for_update().filter(active=True).first()
        if config is None or (config.next_run_at and config.next_run_at > now):
            return
        next_run = (
            next_backup_time(config, now) if backup_is_configured(config) else None
        )
        changes = {"next_run_at": next_run}
        if next_run is None:
            changes["active"] = False
        GoogleDriveBackup.objects.filter(pk=config.pk).update(**changes)
        if config.next_run_at is None or next_run is None:
            return
    google_drive_backup(config)


register_job(
    run_due_gdrive_backup, "interval", job_id="google_drive_backup_poll", seconds=1
)
