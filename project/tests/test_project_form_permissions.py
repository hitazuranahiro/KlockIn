from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from klockin.testkit import make_company, make_employee, make_user
from project.models import Project


class ProjectFormPermissionTests(TestCase):
    def setUp(self):
        self.company = make_company("Project roles")
        self.project = Project.objects.create(
            title="Project role fixture",
            description="Project permission checks",
            company_id=self.company,
            start_date=timezone.localdate(),
        )

    def role(self, name, action=None):
        user = make_user(name)
        employee = make_employee(
            company=self.company, user=user, email=f"{name}@example.test"
        )
        permissions = ["view_project"]
        if action:
            permissions.append(f"{action}_project")
        user.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="project", codename__in=permissions
            )
        )
        self.client.force_login(user)
        return employee

    def check_form(self, route, *, allowed, **kwargs):
        response = self.client.get(
            reverse(route, kwargs=kwargs), HTTP_HX_REQUEST="true"
        )
        self.assertEqual(response.status_code, 200)
        if allowed:
            self.assertTemplateUsed(response, "cbv/projects/project_form.html")
        else:
            self.assertTemplateUsed(response, "decorator_404.html")

    def test_read_only_role_can_open_list_with_create_and_edit_unavailable(self):
        self.role("project-reader")
        self.assertEqual(self.client.get(reverse("project-view")).status_code, 200)
        self.check_form("create-project", allowed=False)
        self.check_form("update-project", pk=self.project.pk, allowed=False)

    def test_add_role_can_create_and_change_role_can_edit(self):
        self.role("project-creator", "add")
        self.check_form("create-project", allowed=True)
        self.check_form("update-project", pk=self.project.pk, allowed=False)

        self.role("project-editor", "change")
        self.check_form("create-project", allowed=False)
        self.check_form("update-project", pk=self.project.pk, allowed=True)

    def test_project_manager_can_edit_their_project(self):
        employee = self.role("project-manager")
        self.project.managers.add(employee)
        self.check_form("update-project", pk=self.project.pk, allowed=True)
        self.check_form("create-project", allowed=False)
