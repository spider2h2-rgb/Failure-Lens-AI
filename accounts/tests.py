from io import BytesIO, StringIO

from django.conf import settings
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from audit.models import AuditLog

from .models import ActiveSession, User
from .services import DEMO_ACCOUNTS


PASSWORD = "Example-Current-Password-591"
NEW_PASSWORD = "Example-New-Password-723"


class AuthenticationTests(TestCase):
    def test_registration_grants_user_and_sets_authenticated_header(self):
        payload = {
            "full_name": "Taylor Quinn", "username": "taylor", "email": "TAYLOR@example.test",
            "password1": PASSWORD, "password2": PASSWORD, "terms": "on", "role": "admin",
        }
        response = self.client.post(reverse("accounts:register"), payload, follow=True)
        self.assertContains(response, "User Dashboard")
        account = User.objects.get()
        self.assertEqual((account.role, account.email, account.display_name), ("user", "taylor@example.test", "Taylor Quinn"))
        self.assertTrue(account.check_password(PASSWORD))
        self.assertEqual(ActiveSession.objects.filter(user=account).count(), 1)
        public_page = self.client.get(reverse("core:home"))
        self.assertContains(public_page, 'aria-label="Logout"')
        self.assertNotContains(public_page, 'aria-label="Login"')
        self.assertContains(self.client.get(reverse("dashboard:user")), "User Dashboard")
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("accounts:logout")), "/")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertFalse(ActiveSession.objects.filter(user=account).exists())

    def test_registration_validates_terms_and_password(self):
        response = self.client.post("/accounts/register/", {
            "full_name": "Test Account", "username": "tester", "email": "tester@example.test",
            "password1": PASSWORD, "password2": "Different",
        })
        self.assertContains(response, "This field is required")
        self.assertFalse(User.objects.exists())

    @override_settings(ENABLE_DEMO_ACCOUNTS=True)
    def test_demos_are_idempotent_and_use_real_authentication(self):
        for _ in range(2):
            call_command("seed_demo_accounts", stdout=StringIO())
        self.assertEqual(User.objects.count(), 2)
        self.assertContains(self.client.get("/accounts/login/"), "Login as Admin")
        for role, (_, email, password) in DEMO_ACCOUNTS.items():
            with self.subTest(role=role):
                browser = Client()
                response = browser.post("/accounts/login/", {"demo": role}, follow=True)
                self.assertContains(response, f"{role.label} Dashboard")
                account = User.objects.get(email=email)
                self.assertTrue(account.check_password(password))
                for page in ("login", "register"):
                    self.assertRedirects(browser.get(f"/accounts/{page}/"), f"/dashboard/{role}/")
                self.assertTrue(AuditLog.objects.filter(actor=account, event="authentication.succeeded").exists())
        with override_settings(ENABLE_DEMO_ACCOUNTS=False):
            self.assertNotContains(self.client.get("/accounts/login/"), DEMO_ACCOUNTS["admin"][1])
            self.assertEqual(self.client.post("/accounts/login/", {"demo": "admin"}).status_code, 404)
            response = self.client.post("/accounts/login/", {
                "identifier": DEMO_ACCOUNTS["admin"][1], "password": DEMO_ACCOUNTS["admin"][2],
            })
            self.assertContains(response, "Enter a valid email or username and password")
            with self.assertRaises(CommandError):
                call_command("seed_demo_accounts", stdout=StringIO())

    def test_username_email_rate_limit_remember_and_safe_landing(self):
        user = User.objects.create_user("test-user", "test@example.test", PASSWORD)
        response = self.client.post("/accounts/login/?next=https://example.test/", {
            "identifier": "TEST-USER", "password": PASSWORD, "remember": "on",
        })
        self.assertRedirects(response, "/dashboard/user/")
        self.assertGreater(int(response.cookies["sessionid"]["max-age"]), 0)
        self.assertEqual(self.client.session["_auth_user_id"], str(user.pk))
        other = Client()
        for _ in range(8):
            self.assertEqual(other.post("/accounts/login/", {"identifier": user.email, "password": "wrong"}).status_code, 200)
        self.assertEqual(other.post("/accounts/login/", {
            "identifier": user.email.upper(), "password": PASSWORD,
        }).status_code, 429)
        unremembered = Client().post("/accounts/login/", {"identifier": user.email, "password": PASSWORD}, REMOTE_ADDR="127.0.0.2")
        self.assertFalse(unremembered.cookies["sessionid"]["max-age"])

    def test_profile_permissions_upload_and_password_change(self):
        account = User.objects.create_user("profile", "profile@example.test", PASSWORD)
        self.client.post("/accounts/login/", {"identifier": account.email, "password": PASSWORD})
        self.assertContains(self.client.get("/accounts/settings/"), "Current")
        data = {"full_name": "Updated Name", "username": "updated", "email": account.email, "role": "admin"}
        image_bytes = BytesIO()
        Image.new("RGB", (32, 32)).save(image_bytes, "PNG")
        memory_storage = {**settings.STORAGES, "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
        with override_settings(STORAGES=memory_storage):
            invalid = self.client.post("/accounts/profile/", {
                **data, "avatar": SimpleUploadedFile("bad.jpg", b"not an image", content_type="image/jpeg"),
            })
            self.assertContains(invalid, "Choose a valid image")
            denied_email = self.client.post("/accounts/profile/", {**data, "email": "changed@example.test"})
            self.assertContains(denied_email, "Enter your current password")
            response = self.client.post("/accounts/profile/", {
                **data, "avatar": SimpleUploadedFile("avatar.png", image_bytes.getvalue(), content_type="image/png"),
            })
            self.assertRedirects(response, "/accounts/profile/")
            avatar_response = self.client.get("/accounts/profile/avatar/")
            self.assertEqual(avatar_response["Content-Type"], "image/jpeg")
            avatar_response.close()
            self.assertEqual(Client().get("/accounts/profile/avatar/").status_code, 302)
        account.refresh_from_db()
        self.assertEqual((account.role, account.display_name), ("user", "Updated Name"))
        self.assertRedirects(self.client.post("/accounts/settings/", {"theme": "light"}), "/accounts/settings/")
        self.assertContains(self.client.get("/dashboard/user/"), 'data-theme-preference="light"')
        incorrect = self.client.post("/accounts/password/change/", {
            "old_password": "wrong", "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD,
        })
        self.assertContains(incorrect, "incorrectly")
        self.assertRedirects(self.client.post("/accounts/password/change/", {
            "old_password": PASSWORD, "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD,
        }), "/accounts/profile/")
        account.refresh_from_db()
        self.assertTrue(account.check_password(NEW_PASSWORD))
        self.assertContains(self.client.get("/accounts/profile/"), "User Dashboard")

    @override_settings(MAILERS={"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}})
    def test_password_reset_roundtrip(self):
        account = User.objects.create_user("reset", "reset@example.test", PASSWORD)
        self.assertRedirects(self.client.post("/accounts/password/reset/", {"email": account.email}), "/accounts/password/reset/done/")
        self.assertEqual(len(mail.outbox), 1)
        url = next(line for line in mail.outbox[0].body.splitlines() if line.startswith("http"))
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertRedirects(self.client.post(response["Location"], {
            "new_password1": NEW_PASSWORD, "new_password2": NEW_PASSWORD,
        }), "/accounts/password/reset/complete/")
        account.refresh_from_db()
        self.assertTrue(account.check_password(NEW_PASSWORD))
