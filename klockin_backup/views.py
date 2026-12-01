from django.contrib import messages
from django.db import connection, transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_http_methods, require_POST

from klockin.decorators import login_required, permission_required

from .forms import GdriveBackupSetupForm
from .models import GoogleDriveBackup
from .scheduler import backup_is_configured, next_backup_time


# @login_required
# @permission_required("horilla_backup.add_localbackup")
# def local_setup(request):
#     """
#     function used to setup local backup.

#     Parameters:
#     request (HttpRequest): The HTTP request object.

#     Returns:
#     GET : return local backup setup template
#     POST : return settings
#     """
#     form = LocalBackupSetupForm()
#     show = False
#     active = False
#     if LocalBackup.objects.exists():
#         form = LocalBackupSetupForm(instance=LocalBackup.objects.first())
#         show = True
#         active = LocalBackup.objects.first().active
#     if request.method == "POST":
#         form = LocalBackupSetupForm(request.POST, request.FILES)
#         if form.is_valid():
#             form.save()
#             stop_backup_job()
#             messages.success(request, _("Local backup automation setup updated."))
#             return redirect("local")
#     return render(request, "backup/local_setup_form.html", {"form": form, "show":show, "active":active})


# @login_required
# @permission_required("horilla_backup.change_localbackup")
# def local_Backup_stop_or_start(request):
#     """
#     function used to stop or start local backup.

#     Parameters:
#     request (HttpRequest): The HTTP request object.

#     Returns:
#     GET : return local backup setup template
#     POST : return settings
#     """
#     if LocalBackup.objects.exists():
#         local_backup = LocalBackup.objects.first()
#         if local_backup.active == True:
#             local_backup.active = False
#             stop_backup_job()
#             message = "Local Backup Automation Stopped Successfully."
#         else:
#             local_backup.active = True
#             start_backup_job()
#             message = "Local Backup Automation Started Successfully."
#         local_backup.save()
#         messages.success(request, _(message))
#     return redirect("local")


# @login_required
# @permission_required("horilla_backup.delete_localbackup")
# def local_Backup_delete(request):
#     """
#     function used to delete local backup.

#     Parameters:
#     request (HttpRequest): The HTTP request object.

#     Returns:
#     GET : return local backup setup template
#     POST : return settings
#     """
#     if LocalBackup.objects.exists():
#         local_backup = LocalBackup.objects.first()
#         local_backup.delete()
#         stop_backup_job()
#         messages.success(request, _("Local Backup Automation Removed Successfully."))
#     return redirect("local")


@login_required
@permission_required("horilla_backup.add_googledrivebackup")
@require_http_methods(["GET", "POST"])
def gdrive_setup(request):
    if connection.vendor != "postgresql":
        return render(request, "backup/404.html")

    config = GoogleDriveBackup.objects.first()
    if request.method == "POST" and config and not request.user.has_perm(
        "horilla_backup.change_googledrivebackup"
    ):
        return HttpResponseForbidden()
    form = GdriveBackupSetupForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        instance=config,
    )
    if request.method == "POST" and form.is_valid():
        backup = form.save(commit=False)
        backup.active = False
        backup.next_run_at = None
        backup.save()
        messages.success(request, _("Google Drive backup settings saved."))
        return redirect("gdrive")
    return render(
        request,
        "backup/gdrive_setup_form.html",
        {"form": form, "show": config is not None, "active": config and config.active},
    )


@login_required
@permission_required("horilla_backup.change_googledrivebackup")
@require_POST
def gdrive_Backup_stop_or_start(request):
    action = request.POST.get("action")
    if action not in ("start", "stop"):
        return HttpResponseBadRequest()
    with transaction.atomic():
        config = GoogleDriveBackup.objects.select_for_update().first()
        if config is None:
            return redirect("gdrive")
        active = action == "start"
        if config.active == active:
            return redirect("gdrive")
        next_run = next_backup_time(config, timezone.now()) if active else None
        if active and not (next_run and backup_is_configured(config)):
            messages.error(
                request,
                _("Save a valid schedule and Google Drive credentials before starting."),
            )
            return redirect("gdrive")
        GoogleDriveBackup.objects.filter(pk=config.pk).update(
            active=active, next_run_at=next_run
        )
    messages.success(
        request,
        _("Google Drive backup is scheduled.") if active else _("Google Drive backup is paused."),
    )
    return redirect("gdrive")


@login_required
@permission_required("horilla_backup.delete_googledrivebackup")
@require_POST
def gdrive_Backup_delete(request):
    config = GoogleDriveBackup.objects.first()
    if config is not None:
        config.delete()
        messages.success(request, _("Google Drive backup settings removed."))
    return redirect("gdrive")
