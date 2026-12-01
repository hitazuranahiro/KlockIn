from django.db import migrations

from klockin.model_fields import ManyToManyWithColumns


class Migration(migrations.Migration):
    dependencies = [
        ("base", "0024_klockin_table_names"),
        ("horilla_automations", "0004_alter_mailautomation_is_active"),
    ]

    operations = [
        migrations.AlterModelTable(
            name="mailautomation",
            table="klockin_automations_mailautomation",
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    "ALTER TABLE klockin_automations_mailautomation_template_attachments "
                    "RENAME COLUMN horillamailtemplate_id TO klockinmailtemplate_id",
                    "ALTER TABLE klockin_automations_mailautomation_template_attachments "
                    "RENAME COLUMN klockinmailtemplate_id TO horillamailtemplate_id",
                ),
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="mailautomation",
                    name="template_attachments",
                    field=ManyToManyWithColumns(
                        to="base.horillamailtemplate",
                        blank=True,
                        related_name="template_attachment",
                        verbose_name="Template Attachments",
                        through_columns={"horillamailtemplate": "klockinmailtemplate_id"},
                    ),
                ),
            ],
        ),
    ]
