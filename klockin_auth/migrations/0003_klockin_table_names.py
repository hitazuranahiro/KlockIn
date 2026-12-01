from django.db import migrations

from klockin.model_fields import ManyToManyWithColumns


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("horilla_auth", "0002_documentexportpreference"),
    ]

    operations = [
        migrations.AlterModelTable(
            name="documentexportpreference",
            table="klockin_auth_documentexportpreference",
        ),
        migrations.AlterModelTable(
            name="horillauser",
            table="klockin_auth_klockinuser",
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    "ALTER TABLE klockin_auth_klockinuser_groups "
                    "RENAME COLUMN horillauser_id TO klockinuser_id",
                    "ALTER TABLE klockin_auth_klockinuser_groups "
                    "RENAME COLUMN klockinuser_id TO horillauser_id",
                ),
                migrations.RunSQL(
                    "ALTER TABLE klockin_auth_klockinuser_user_permissions "
                    "RENAME COLUMN horillauser_id TO klockinuser_id",
                    "ALTER TABLE klockin_auth_klockinuser_user_permissions "
                    "RENAME COLUMN klockinuser_id TO horillauser_id",
                ),
            ],
            state_operations=[
                migrations.AlterField(
                    model_name="horillauser",
                    name="groups",
                    field=ManyToManyWithColumns(
                        to="auth.group",
                        blank=True,
                        verbose_name="groups",
                        help_text=(
                            "The groups this user belongs to. A user will get all "
                            "permissions granted to each of their groups."
                        ),
                        related_name="user_set",
                        related_query_name="user",
                        through_columns={"horillauser": "klockinuser_id"},
                    ),
                ),
                migrations.AlterField(
                    model_name="horillauser",
                    name="user_permissions",
                    field=ManyToManyWithColumns(
                        to="auth.permission",
                        blank=True,
                        verbose_name="user permissions",
                        help_text="Specific permissions for this user.",
                        related_name="user_set",
                        related_query_name="user",
                        through_columns={"horillauser": "klockinuser_id"},
                    ),
                ),
            ],
        ),
    ]
