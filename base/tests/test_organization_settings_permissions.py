from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from base.models import Department, JobPosition, JobRole
from klockin.testkit import make_company, make_employee, make_user


class OrganizationSettingsPermissionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Organization settings")
        cls.department = Department.objects.create(department="Operations")
        cls.department.company_id.add(cls.company)
        cls.position = JobPosition.objects.create(
            department_id=cls.department, job_position="Analyst"
        )
        cls.position.company_id.add(cls.company)
        cls.role = JobRole.objects.create(
            job_position_id=cls.position, job_role="Primary"
        )
        cls.role.company_id.add(cls.company)

    def test_each_form_requires_the_permission_for_the_requested_action(self):
        cases = [
            ("company", self.company, "company-create-form", "company-update-form"),
            (
                "department",
                self.department,
                "settings-department-creation",
                "settings-department-update",
            ),
            (
                "jobposition",
                self.position,
                "job-position-create-form",
                "job-position-update-form",
            ),
            ("jobrole", self.role, "create-job-role", "update-job-role"),
        ]
        for slug, instance, create, edit in cases:
            for position in ("view", "add", "change"):
                with self.subTest(setting=slug, permission=position):
                    user = make_user(f"{slug}-{position}")
                    make_employee(
                        company=self.company,
                        user=user,
                        email=f"{user.username}@example.test",
                    )
                    self.client.force_login(user)
                    user.user_permissions.add(
                        *Permission.objects.filter(
                            content_type__app_label="base",
                            codename__in=[f"view_{slug}", f"{position}_{slug}"],
                        )
                    )
                    for action, name, kwargs in (
                        ("add", create, {}),
                        ("change", edit, {"pk": instance.pk}),
                    ):
                        response = self.client.get(
                            reverse(name, kwargs=kwargs), HTTP_HX_REQUEST="true"
                        )
                        self.assertEqual(response.status_code, 200)
                        if position == action:
                            self.assertTemplateNotUsed(response, "decorator_404.html")
                            self.assertContains(response, "<form")
                        else:
                            self.assertTemplateUsed(response, "decorator_404.html")
