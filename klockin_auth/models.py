from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _

from klockin.model_fields import ManyToManyWithColumns


class HorillaUser(AbstractUser):
    is_new_employee = models.BooleanField(default=False)
    groups = ManyToManyWithColumns(
        "auth.Group",
        verbose_name=_("groups"),
        blank=True,
        help_text=_(
            "The groups this user belongs to. A user will get all permissions "
            "granted to each of their groups."
        ),
        related_name="user_set",
        related_query_name="user",
        through_columns={"horillauser": "klockinuser_id"},
    )
    user_permissions = ManyToManyWithColumns(
        "auth.Permission",
        verbose_name=_("user permissions"),
        blank=True,
        help_text=_("Specific permissions for this user."),
        related_name="user_set",
        related_query_name="user",
        through_columns={"horillauser": "klockinuser_id"},
    )

    class Meta:
        db_table = "klockin_auth_klockinuser"
        swappable = "AUTH_USER_MODEL"
        verbose_name = _("User")
        verbose_name_plural = _("Users")


class LegacyUser(models.Model):
    id = models.BigAutoField(primary_key=True)
    username = models.CharField(max_length=150)
    password = models.CharField(max_length=128)
    first_name = models.CharField(max_length=150, blank=True)
    last_name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    is_staff = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_superuser = models.BooleanField(default=False)
    last_login = models.DateTimeField(blank=True, null=True)
    date_joined = models.DateTimeField(blank=True, null=True)

    class Meta:
        db_table = "auth_user"
        managed = False


class AuthUserGroups(models.Model):
    user = models.ForeignKey(LegacyUser, db_column="user_id", on_delete=models.CASCADE)
    group_id = models.IntegerField(db_column="group_id")

    class Meta:
        db_table = "auth_user_groups"
        managed = False


class AuthUserUserPermissions(models.Model):
    user = models.ForeignKey(LegacyUser, db_column="user_id", on_delete=models.CASCADE)
    permission_id = models.IntegerField(db_column="permission_id")

    class Meta:
        db_table = "auth_user_user_permissions"
        managed = False


class DocumentExportPreference(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="document_export_preference"
    )
    preferences = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "klockin_auth_documentexportpreference"
