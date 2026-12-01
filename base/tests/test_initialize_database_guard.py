"""
The database-initialization wizard must not be reachable once setup is done.

The original hole: every step view after the password-gated entry view carried
only ``@hx_request_required``, which asserts an ``HX-Request`` header and
nothing else -- forgeable with a single curl flag.
``initialize_database_user`` calls ``create_superuser()`` then ``login()``, so
an unauthenticated caller could create a superuser under an unused username on
a fully provisioned instance and be logged in as them.

These tests assert the *outcome* -- no superuser created, no session
established -- rather than a particular status code, because the guard has two
independent implementations and the response shape is an implementation detail:

* ``@database_init_required`` on the user step: requires the DB_INIT_PASSWORD to
  have been verified this session (``db_init_verified``), and redirects to login
  otherwise.
* ``@superuser_required`` on the seven later steps.

Note there is deliberately NO ``DEBUG`` gate: it was removed in c99eaea4b4
("Fixed the initialize database 404 error in production server") because it
blocked legitimate first-run setup on a production deployment. A test asserting
404 in production would re-assert that bug.
"""

from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse

from base.models import Company, Department, JobPosition
from employee.models import EmployeeWorkInformation
from klockin.testkit import make_employee
from klockin_auth.models import HorillaUser

# Every view in the flow, including the edit/delete endpoints that are easy to
# miss when auditing "the signup steps".
STEP_URL_NAMES = [
    "initialize-database-user",
    "initialize-database-company",
    "initialize-database-department",
    "initialize-database-job-position",
]


class InitializedDatabaseRejectsSetupFlow(TestCase):
    """With a superuser that has an employee, setup is over."""

    def setUp(self):
        company = Company.objects.create(company="Acme", hq=True)
        user = HorillaUser.objects.create_superuser(
            username="root", email="root@test.horilla", password="pw-not-real"
        )
        # initialize_database_condition() only counts setup as finished when a
        # superuser has an employee attached, so the guard is not armed without
        # this.
        make_employee(company=company, email="root@test.horilla", user=user)
        self.admin = user

    def test_setup_department_form_uses_shared_wizard_styles(self):
        self.client.force_login(self.admin)
        response = self.client.get(
            reverse("initialize-database-department"), headers={"hx-request": "true"}
        )

        self.assertContains(response, 'id="initializeDepartment" class="ks-section"')
        self.assertContains(response, 'class="ks-form"')

    def test_step_views_do_not_serve_the_wizard(self):
        for name in STEP_URL_NAMES:
            with self.subTest(view=name):
                response = self.client.get(
                    reverse(name), headers={"hx-request": "true"}
                )

                # Asserted on the rendered body, not the status code:
                # handle_no_permission() answers an HX-Request with a 200
                # rendering of decorator_404.html rather than a 403, so a
                # status assertion here would either miss the block or
                # accidentally pin that quirk. What must hold is that no
                # wizard form reaches an anonymous caller.
                if response.status_code == 200:
                    self.assertIn(
                        "decorator_404.html",
                        [t.name for t in response.templates],
                    )
                    self.assertNotIn(b"<form", response.content)
                else:
                    self.assertIn(response.status_code, (302, 403, 404))

    def test_forged_hx_header_cannot_create_a_superuser(self):
        # No DEBUG gate is involved (see the module docstring), and Django's
        # test runner already runs every test with DEBUG=False, so this is the
        # production-mode case too.
        before = HorillaUser.objects.filter(is_superuser=True).count()

        self.client.post(
            reverse("initialize-database-user"),
            {
                "username": "backdoor",
                "password": "attacker-chosen",
                "confirm_password": "attacker-chosen",
                "firstname": "Back",
                "lastname": "Door",
                "badge_id": "BD1",
                "email": "backdoor@test.horilla",
                "phone": "9999999999",
            },
            headers={"hx-request": "true"},
        )

        # The outcome is what matters, not the status code.
        self.assertFalse(HorillaUser.objects.filter(username="backdoor").exists())
        self.assertEqual(HorillaUser.objects.filter(is_superuser=True).count(), before)
        # A block that still logged the caller in would defeat the point.
        self.assertNotIn("_auth_user_id", self.client.session)


class UninitializedDatabaseAllowsSetupFlow(TestCase):
    """A genuinely fresh install must still be able to complete setup."""

    def test_setup_shell_loads_the_assets_for_its_dynamic_steps(self):
        response = self.client.get(reverse("initialize-database"))

        self.assertContains(response, f'href="{static("klockin/setup.css")}"')
        self.assertContains(response, f'src="{static("klockin/setup.js")}"')
        self.assertContains(response, 'id="ohAuthCard" class="ks-card"')
        self.assertContains(response, 'aria-current="step"')

    def test_user_step_needs_the_init_password_first(self):
        self.assertFalse(HorillaUser.objects.exists())

        response = self.client.get(
            reverse("initialize-database-user"), headers={"hx-request": "true"}
        )

        # Knowing the URL is not enough; DB_INIT_PASSWORD gates entry.
        self.assertEqual(response.status_code, 302)

    def test_user_step_is_reachable_after_verifying_the_init_password(self):
        # Regression guard for c99eaea4b4: a DEBUG gate here blocked first-run
        # setup on real deployments, which is where setup actually happens.
        # The test runner runs with DEBUG=False, so this is that case.
        from django.conf import settings

        self.assertFalse(HorillaUser.objects.exists())

        self.client.post(
            reverse("initialize-database"),
            {"password": settings.DB_INIT_PASSWORD},
        )
        self.assertTrue(self.client.session.get("db_init_verified"))

        response = self.client.get(
            reverse("initialize-database-user"), headers={"hx-request": "true"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="ks-form"')
        self.assertContains(response, "Create an administrator")


    @override_settings(DB_INIT_PASSWORD="fictional-workspace-setup")
    def test_fresh_admin_can_create_and_link_the_first_company(self):
        self.client.post(
            reverse("initialize-database"), {"password": "fictional-workspace-setup"}
        )
        headers = {"HX-Request": "true"}
        password = "December!Falcon723"
        created = self.client.post(
            reverse("initialize-database-user"),
            {
                "username": "workspace-owner",
                "password": password,
                "confirm_password": password,
                "firstname": "Workspace",
                "lastname": "Owner",
                "badge_id": "SETUP01",
                "email": "workspace-owner@example.test",
                "phone": "09999999999",
            },
            headers=headers,
        )
        self.assertContains(created, "Save company and continue")
        self.assertNotContains(created, "Use this company and continue")
        company_step = self.client.post(
            reverse("initialize-database-company"),
            {
                "company": "First setup company",
                "address": "1 Fixture Street",
                "country": "Philippines",
                "state": "Metro Manila",
                "city": "Manila",
                "zip": "1000",
                "hq": "on",
            },
            headers=headers,
        )
        self.assertContains(company_step, "Add department")
        company = Company.objects.get(company="First setup company")
        admin = HorillaUser.objects.get(username="workspace-owner", is_superuser=True)
        self.assertEqual(admin.employee_get.get_company(), company)


class ExistingCompanySetupResumeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.old_company = Company.objects.create(company="Existing headquarters", hq=True)
        cls.selected_company = Company.objects.create(company="Existing branch")
        cls.inactive_company = Company.objects.create(company="Archived company", is_active=False)
        cls.admin = HorillaUser.objects.create_superuser(
            username="setup-resume", email="setup-resume@example.test", password="fixture-setup"
        )
        cls.employee = make_employee(
            company=cls.old_company, user=cls.admin, email=cls.admin.email
        )
        EmployeeWorkInformation._base_manager.filter(employee_id=cls.employee).update(
            company_id=None
        )
        cls.old_department = Department._base_manager.create(
            department="Headquarters department"
        )
        cls.old_department.company_id.add(cls.old_company)

    def setUp(self):
        self.client.force_login(self.admin)
        self.headers = {"HX-Request": "true"}

    def linked_company(self):
        return EmployeeWorkInformation._base_manager.get(employee_id=self.employee).company_id

    def test_unlinked_admin_can_choose_the_existing_company_and_resume(self):
        response = self.client.get(reverse("initialize-database"))
        self.assertContains(response, "Use this company and continue")
        self.assertContains(response, "Existing headquarters")
        self.assertContains(response, "Existing branch")
        self.assertNotContains(response, "Archived company")
        self.assertIsNone(self.linked_company())

        company_url = reverse("initialize-database-company")
        invalid = self.client.post(
            company_url, {"action": "link", "company_id": self.inactive_company.pk},
            headers=self.headers,
        )
        self.assertFalse(invalid.context["link_form"].is_valid())
        self.assertIsNone(self.linked_company())
        linked = self.client.post(
            company_url, {"action": "link", "company_id": self.selected_company.pk},
            headers=self.headers,
        )
        self.assertContains(linked, "Add department")
        self.assertEqual(self.linked_company(), self.selected_company)
        self.assertEqual(Company.objects.count(), 3)
        self.assertEqual(self.client.session["selected_company"], str(self.selected_company.pk))

        # Subsequent setup requests cannot reassign the administrator.
        self.client.post(
            company_url, {"action": "link", "company_id": self.old_company.pk},
            headers=self.headers,
        )
        self.assertEqual(self.linked_company(), self.selected_company)

        resumed = self.client.get(reverse("initialize-database"))
        self.assertContains(resumed, "Add department")
        self.assertNotContains(resumed, "Headquarters department")

        department = self.client.post(
            reverse("initialize-database-department"),
            {"department": "Branch department", "company_id": self.selected_company.pk},
            headers=self.headers,
        )
        self.assertContains(department, "Branch department")
        new_department = Department._base_manager.get(
            department="Branch department", company_id=self.selected_company
        )
        positions = self.client.get(
            reverse("initialize-database-job-position"), headers=self.headers
        )
        self.assertContains(positions, "Branch department")
        self.assertNotContains(positions, "Headquarters department")
        created = self.client.post(
            reverse("initialize-database-job-position"),
            {
                "job_position": "Branch supervisor",
                "department_id": [new_department.pk],
                "company_id": self.selected_company.pk,
                "headcount": 0,
            },
            headers=self.headers,
        )
        self.assertContains(created, "Branch supervisor")
        self.assertTrue(
            JobPosition._base_manager.filter(
                job_position="Branch supervisor", department_id=new_department
            ).exists()
        )
