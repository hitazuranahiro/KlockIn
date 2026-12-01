"""Refresh the default mail-template permission display labels."""

from django.db import migrations


def update_default_labels(apps, schema_editor, previous, replacement):
    permissions = apps.get_model("auth", "Permission").objects.using(
        schema_editor.connection.alias
    )
    default_template_permissions = permissions.filter(
        content_type__app_label="base",
        content_type__model="horillamailtemplate",
    )
    for action in ("add", "change", "delete", "export", "view"):
        default_template_permissions.filter(
            codename=f"{action}_horillamailtemplate",
            name=f"Can {action} {previous}",
        ).update(name=f"Can {action} {replacement}")


def forwards(apps, schema_editor):
    update_default_labels(apps, schema_editor, "horilla mail template", "mail template")


def backwards(apps, schema_editor):
    update_default_labels(apps, schema_editor, "mail template", "horilla mail template")


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("base", "0025_klockin_postgres_names"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="horillamailtemplate",
            options={
                "verbose_name": "mail template",
                "verbose_name_plural": "mail templates",
            },
        ),
        migrations.RunPython(forwards, backwards),
    ]
