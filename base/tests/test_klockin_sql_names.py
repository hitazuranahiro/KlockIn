from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.db import connection
from django.test import TestCase

from klockin_automations.models import MailAutomation
from klockin.testkit import make_user


class KlockinSQLNameTests(TestCase):
    def test_implicit_joins_preserve_auth_relationships(self):
        user = make_user("sql-name-test")
        group = Group.objects.create(name="SQL names test group")
        permission = Permission.objects.get(
            content_type__app_label="horilla_tour",
            codename="view_tour",
        )
        user.groups.add(group)
        user.groups.add(group)
        user.user_permissions.add(permission)
        user.user_permissions.add(permission)

        self.assertEqual(list(user.groups.values_list("pk", flat=True)), [group.pk])
        self.assertEqual(
            list(user.user_permissions.values_list("pk", flat=True)), [permission.pk]
        )
        self.assertTrue(
            all(
                getattr(user, name).through._meta.auto_created is get_user_model()
                for name in ("groups", "user_permissions")
            )
        )
        attachments = MailAutomation._meta.get_field("template_attachments")
        self.assertEqual(attachments.m2m_reverse_name(), "klockinmailtemplate_id")

    def test_mail_template_permissions_use_clean_display_names(self):
        rows = Permission.objects.filter(
            content_type__app_label="base",
            content_type__model="horillamailtemplate",
            codename__in=[
                f"{action}_horillamailtemplate"
                for action in ("add", "change", "delete", "view")
            ],
        )
        self.assertEqual(
            dict(rows.values_list("codename", "name")),
            {
                f"{action}_horillamailtemplate": f"Can {action} mail template"
                for action in ("add", "change", "delete", "view")
            },
        )

    def test_postgres_schema_names_are_branded(self):
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL catalog check")

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT relation.relname
                FROM pg_class relation
                JOIN pg_namespace namespace ON namespace.oid = relation.relnamespace
                WHERE namespace.nspname = current_schema()
                  AND relation.relname ILIKE %s
                UNION ALL
                SELECT constraint_row.conname
                FROM pg_constraint constraint_row
                JOIN pg_namespace namespace ON namespace.oid = constraint_row.connamespace
                WHERE namespace.nspname = current_schema()
                  AND constraint_row.conname ILIKE %s
                UNION ALL
                SELECT column_row.attname
                FROM pg_attribute column_row
                JOIN pg_class relation ON relation.oid = column_row.attrelid
                JOIN pg_namespace namespace ON namespace.oid = relation.relnamespace
                WHERE namespace.nspname = current_schema()
                  AND relation.relkind IN ('r', 'p')
                  AND NOT column_row.attisdropped
                  AND column_row.attname ILIKE %s
                """,
                ["%horilla%"] * 3,
            )
            self.assertEqual(cursor.fetchall(), [])
