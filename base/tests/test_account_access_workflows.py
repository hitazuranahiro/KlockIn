"""Account access through the web login, recovery, and setup routes."""

from urllib.parse import parse_qs, urlencode, urlsplit

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from base.models import Company, Department, JobPosition
from employee.models import Employee
from klockin.testkit import make_company, make_employee, make_user
from klockin_auth.models import HorillaUser

ORIGINAL_PASSWORD = "overcast-fir-mountain-87"
PERSONAL_PASSWORD = "wooden-drum-winter-54"
HX = {"hx-request": "true"}


class WebAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = make_company("Portal QA")
        cls.user = make_user("portal.qa", password=ORIGINAL_PASSWORD)
        make_employee(
            company=cls.company,
            email="portal.qa@example.test",
            user=cls.user,
        )

    def _login(self, password, url=None, **options):
        return self.client.post(
            url or reverse("login"),
            {"username": self.user.username, "password": password},
            **options,
        )

    def test_password_retry_keeps_deep_link_and_query_values(self):
        destination = "/timekeeping/?month=11&status=open&status=closed"
        login = reverse("login") + "?" + urlencode({"next": destination})
        first = self.client.get(destination)
        self.assertEqual(first.status_code, 302)
        redirected = urlsplit(first["Location"])
        self.assertEqual(redirected.path.rstrip("/"), reverse("login").rstrip("/"))
        self.assertEqual(parse_qs(redirected.query)["next"], [destination])

        failed = self._login("incorrect-password", login)
        self.assertRedirects(failed, login, fetch_redirect_response=False)
        form = self.client.get(failed["Location"])
        self.assertContains(form, self.user.username)
        self.assertContains(form, "Check your username and password")

        success = self._login(ORIGINAL_PASSWORD, login)
        self.assertRedirects(success, destination, fetch_redirect_response=False)

    def test_temporary_password_opens_standalone_setup_then_keeps_session(self):
        self.user.is_new_employee = True
        self.user.save(update_fields=["is_new_employee"])
        login = reverse("login") + "?" + urlencode({"next": "/timekeeping/"})

        response = self._login(ORIGINAL_PASSWORD, login, follow=True)
        self.assertTemplateUsed(response, "klockin/first_password.html")
        self.assertContains(response, "Temporary password")
        self.assertNotContains(response, 'id="ohMainContent"')
        self.assertEqual(self.client.get(reverse("forgot-password")).status_code, 200)

        url = response.redirect_chain[-1][0]
        self.assertEqual(urlsplit(url).path, reverse("change-password"))
        self.assertEqual(parse_qs(urlsplit(url).query)["next"], ["/timekeeping/"])
        invalid = self.client.post(
            url,
            {
                "old_password": ORIGINAL_PASSWORD,
                "new_password": "1234",
                "confirm_password": "1234",
            },
        )
        self.assertContains(invalid, "too short")
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_new_employee)

        success = self.client.post(
            url,
            {
                "old_password": ORIGINAL_PASSWORD,
                "new_password": PERSONAL_PASSWORD,
                "confirm_password": PERSONAL_PASSWORD,
            },
        )
        self.assertRedirects(success, "/timekeeping/", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_new_employee)
        self.assertTrue(self.user.check_password(PERSONAL_PASSWORD))
        self.assertFalse(self.user.check_password(ORIGINAL_PASSWORD))
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_regular_password_change_works_for_htmx_and_keeps_session(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("change-password"),
            {
                "old_password": ORIGINAL_PASSWORD,
                "new_password": PERSONAL_PASSWORD,
                "confirm_password": PERSONAL_PASSWORD,
            },
            headers=HX,
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], "/")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PERSONAL_PASSWORD))

    def test_username_change_validates_identity_and_keeps_session(self):
        self.client.force_login(self.user)
        url = reverse("change-username")
        data = {
            "old_username": self.user.username,
            "username": "invalid username",
            "password": ORIGINAL_PASSWORD,
        }
        response = self.client.post(url, data, headers=HX)
        self.assertContains(response, "Enter a valid username")
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "portal.qa")

        data["username"] = "  renamed.qa  "
        response = self.client.post(url, data, headers=HX)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["HX-Redirect"], "/")
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "renamed.qa")
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.user.pk)

    def test_unlinked_existing_session_returns_to_login(self):
        unlinked = make_user("unlinked.session", password=ORIGINAL_PASSWORD)
        self.client.force_login(unlinked)
        response = self.client.get("/", follow=True)
        self.assertContains(response, "This account needs a linked employee profile.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_sign_out_clears_the_authenticated_session(self):
        self._login(ORIGINAL_PASSWORD)
        self.client.get(reverse("logout"))
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(
            self.client.get("/"),
            reverse("login") + "?next=%2F",
            fetch_redirect_response=False,
        )


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class PasswordRecoveryWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = make_company("Password Recovery QA")
        cls.user = make_user("recover.qa", password=ORIGINAL_PASSWORD)
        make_employee(
            company=company,
            email="recover.qa@example.test",
            user=cls.user,
        )

    def test_forgot_password_works_without_disclosing_account_status(self):
        self.user.is_new_employee = True
        self.user.save(update_fields=["is_new_employee"])
        forgot = reverse("forgot-password")
        recover = self.client.post(forgot, {"email": self.user.username}, follow=True)
        self.assertContains(recover, "Check your inbox")
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ["recover.qa@example.test"])
        unknown = self.client.post(forgot, {"email": "unknown.qa"}, follow=True)
        self.assertEqual(unknown.content, recover.content)
        self.assertEqual(len(mail.outbox), 1)

        link = next(
            word for word in email.body.split() if "/accounts/reset/" in word
        )
        confirm = self.client.get(urlsplit(link).path, follow=True)
        self.assertContains(confirm, "Choose a new password")
        save = self.client.post(
            confirm.redirect_chain[-1][0],
            {
                "new_password1": PERSONAL_PASSWORD,
                "new_password2": PERSONAL_PASSWORD,
            },
        )
        self.assertEqual(save.status_code, 302)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_new_employee)
        self.assertTrue(self.user.check_password(PERSONAL_PASSWORD))

    def test_inactive_or_unlinked_accounts_can_request_recovery_safely(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        orphan = make_user("unlinked.qa", password=ORIGINAL_PASSWORD)
        for name in (self.user.username, orphan.username):
            with self.subTest(username=name):
                response = self.client.post(
                    reverse("forgot-password"), {"email": name}, follow=True
                )
                self.assertContains(response, "Check your inbox")
        self.assertEqual(len(mail.outbox), 0)


@override_settings(DB_INIT_PASSWORD="fictional-setup-test-password")
class FreshSetupWorkflowTests(TestCase):
    def test_admin_validation_resume_and_company_link(self):
        setup = reverse("initialize-database")
        admin = reverse("initialize-database-user")
        self.client.post(setup, {"password": "fictional-setup-test-password"})
        signup = {
            "username": "first.admin",
            "password": ORIGINAL_PASSWORD,
            "confirm_password": ORIGINAL_PASSWORD,
            "firstname": "First",
            "lastname": "Admin",
            "badge_id": "QA-001",
            "email": "first.admin@example.test",
            "phone": "invalid-phone",
        }
        invalid = self.client.post(admin, signup, headers=HX)
        self.assertContains(invalid, "Enter a valid phone number")
        self.assertContains(invalid, "first.admin")
        self.assertFalse(HorillaUser.objects.exists())
        self.assertFalse(Employee._base_manager.exists())

        signup["phone"] = "+63 912 345 6789"
        created = self.client.post(admin, signup, headers=HX)
        self.assertContains(created, "Add your company")
        user = HorillaUser.objects.get(username="first.admin")
        self.assertTrue(user.is_active)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.check_password(ORIGINAL_PASSWORD))
        self.assertTrue(user.employee_get.is_active)
        self.assertEqual(user.employee_get.badge_id, "QA-001")

        self.client.logout()
        self.assertRedirects(
            self.client.get(setup), reverse("login"), fetch_redirect_response=False
        )
        signed_in = self.client.post(
            reverse("login"), {"username": user.username, "password": ORIGINAL_PASSWORD}
        )
        self.assertRedirects(signed_in, setup, fetch_redirect_response=False)
        resumed = self.client.get(setup)
        self.assertContains(resumed, "Add your company")

        company = reverse("initialize-database-company")
        response = self.client.post(
            company,
            {
                "company": "Fresh QA Workspace",
                "address": "1 Fictional Lane",
                "country": "Philippines",
                "state": "Metro Manila",
                "city": "Manila",
                "zip": "1000",
                "hq": "on",
            },
            headers=HX,
        )
        self.assertContains(response, "Set up departments")
        company = Company.objects.get(company="Fresh QA Workspace")
        work_info = Employee._base_manager.get(pk=user.employee_get.pk).employee_work_info
        self.assertEqual(work_info.company_id, company)
        self.assertContains(self.client.get(setup), "Set up departments")

        response = self.client.post(
            reverse("initialize-database-department"),
            {"company_id": [company.pk], "department": "Operations"},
            headers=HX,
        )
        self.assertContains(response, "Operations")
        department = Department._base_manager.get(
            company_id=company, department="Operations"
        )
        self.assertContains(self.client.get(setup), "Add job positions")
        response = self.client.post(
            reverse("initialize-database-job-position"),
            {
                "company_id": [company.pk],
                "department_id": [department.pk],
                "job_position": "Administrator",
                "headcount": 0,
            },
            headers=HX,
        )
        self.assertContains(response, "Finish setup")
        self.assertTrue(
            JobPosition._base_manager.filter(
                department_id=department, job_position="Administrator"
            ).exists()
        )
        self.assertRedirects(
            self.client.get(setup), "/", fetch_redirect_response=False
        )
