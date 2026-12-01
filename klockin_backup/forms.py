import json
from pathlib import Path

from django import forms
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.utils.translation import gettext_lazy as _

from base.forms import ModelForm

from .models import GoogleDriveBackup, LocalBackup


class LocalBackupSetupForm(ModelForm):
    backup_db = forms.BooleanField(
        required=False, help_text=_("Enable to backup database to server.")
    )
    backup_media = forms.BooleanField(
        required=False, help_text=_("Enable to backup all media files to server.")
    )
    interval = forms.BooleanField(
        required=False,
        help_text=_("Enable to automate the backup in a period of seconds."),
    )
    fixed = forms.BooleanField(
        required=False, help_text=_("Enable to automate the backup in a fixed time.")
    )

    class Meta:
        model = LocalBackup
        exclude = ["active"]

    def as_p(self):
        """
        Render the form fields as HTML table rows with Bootstrap styling.
        """
        context = {"form": self}
        table_html = render_to_string("common_form.html", context)
        return table_html

    def clean(self):
        cleaned_data = super().clean()
        backup_db = cleaned_data.get("backup_db")
        backup_media = cleaned_data.get("backup_media")
        interval = cleaned_data.get("interval")
        fixed = cleaned_data.get("fixed")
        seconds = cleaned_data.get("seconds")
        hour = cleaned_data.get("hour")
        minute = cleaned_data.get("minute")
        backup_path = cleaned_data.get("backup_path")
        path = Path(backup_path)
        if not path.exists():
            raise ValidationError({"backup_path": _("The directory does not exist.")})
        if backup_db == False and backup_media == False:
            raise forms.ValidationError(_("Please select any backup option."))
        if interval == False and fixed == False:
            raise forms.ValidationError(_("Please select any backup automate option."))
        if interval == True and seconds == None:
            raise ValidationError({"seconds": _("This field is required.")})
        if fixed == True and hour == None:
            raise ValidationError({"hour": _("This field is required.")})
        if seconds:
            if seconds < 0:
                raise ValidationError(
                    {"seconds": _("Negative value is not accepatable.")}
                )
        if hour:
            if hour < 0 or hour > 24:
                raise ValidationError({"hour": _("Enter a hour between 0 to 24.")})
        if minute:
            if minute < 0 or minute > 60:
                raise ValidationError({"minute": _("Enter a minute between 0 to 60.")})
        return cleaned_data


class GdriveBackupSetupForm(ModelForm):
    verbose_name = _("Google Drive Backup")
    backup_db = forms.BooleanField(required=False, label=_("Back up database"))
    backup_media = forms.BooleanField(required=False, label=_("Back up media"))
    interval = forms.BooleanField(required=False, label=_("Repeat at an interval"))
    fixed = forms.BooleanField(required=False, label=_("Run at a daily time"))
    access_token = forms.CharField(
        required=False,
        widget=forms.PasswordInput,
        help_text=_("Leave blank to keep the saved access token."),
    )
    refresh_token = forms.CharField(
        required=False,
        widget=forms.PasswordInput,
        help_text=_("Leave blank to keep the saved refresh token."),
    )

    class Meta:
        model = GoogleDriveBackup
        exclude = ["active", "next_run_at"]
        widgets = {"oauth_credentials_file": forms.FileInput}
        help_texts = {
            "oauth_credentials_file": _(
                "Upload a Google web application OAuth JSON file. Leave blank to keep the saved file."
            )
        }

    def as_p(self):
        return render_to_string("common_form.html", {"form": self})

    def clean(self):
        values = super().clean()
        self._validate_credentials(values)
        if not (values.get("backup_db") or values.get("backup_media")):
            self.add_error(None, _("Select database, media, or both."))

        interval, fixed = values.get("interval"), values.get("fixed")
        if bool(interval) == bool(fixed):
            self.add_error(None, _("Choose either an interval or a daily time."))
        elif interval:
            if (values.get("seconds") or 0) <= 0:
                self.add_error("seconds", _("Enter a positive interval in seconds."))
        else:
            hour, minute = values.get("hour"), values.get("minute")
            if hour is None or not 0 <= hour <= 23:
                self.add_error("hour", _("Enter an hour from 0 to 23."))
            if minute is not None and not 0 <= minute <= 59:
                self.add_error("minute", _("Enter a minute from 0 to 59."))
            elif minute is None:
                values["minute"] = 0
        return values

    def _validate_credentials(self, values):
        uploaded = self.files.get(self.add_prefix("oauth_credentials_file"))
        if uploaded is None:
            if not self.instance.oauth_credentials_file:
                self.add_error(
                    "oauth_credentials_file",
                    _("Upload an OAuth credentials JSON file."),
                )
        else:
            try:
                config = json.load(uploaded)["web"]
                if not all(
                    isinstance(config.get(key), str) and config[key].strip()
                    for key in ("client_id", "client_secret")
                ):
                    raise ValueError
            except (AttributeError, KeyError, TypeError, ValueError):
                self.add_error(
                    "oauth_credentials_file",
                    _("Upload a Google web application OAuth client JSON file."),
                )
            finally:
                uploaded.seek(0)
        for field in ("access_token", "refresh_token"):
            if not values.get(field):
                values[field] = getattr(self.instance, field)
