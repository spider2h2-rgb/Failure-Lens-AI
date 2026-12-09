from django.test import TestCase, override_settings
from django.urls import reverse

from .content import PUBLIC_PAGES
from .models import ContactMessage


class PublicWebsiteTests(TestCase):
    def test_public_navigation_and_legal_pages(self):
        for name, label in (*PUBLIC_PAGES, ("privacy", "Privacy Policy"), ("terms", "Terms of Use")):
            with self.subTest(page=label):
                response = self.client.get(reverse(f"core:{name}"))
                self.assertContains(response, "FailureLens")
                self.assertContains(response, "Register")
        self.assertContains(self.client.get("/"), "Educational demo")

    def test_contact_validation_and_persistence(self):
        url = reverse("core:contact")
        response = self.client.post(url, {"name": "Test", "email": "not-an-email"})
        self.assertContains(response, "Enter a valid email address")
        self.assertFalse(ContactMessage.objects.exists())
        payload = {"name": "Test", "email": "visitor@example.test", "subject": "Question", "message": "Test message"}
        self.assertRedirects(self.client.post(url, payload), url)
        self.assertEqual(ContactMessage.objects.get().message, "Test message")
        self.assertEqual(self.client.post(url, {**payload, "website": "spam"}).status_code, 200)
        self.assertEqual(ContactMessage.objects.count(), 1)

    @override_settings(DEBUG=False)
    def test_custom_errors_and_csrf(self):
        self.assertContains(self.client.get("/missing/"), "Page not found", status_code=404)
        self.assertContains(self.client.get("/", headers={"host": "invalid.example"}), "Bad request", status_code=400)
        self.client.handler.enforce_csrf_checks = True
        self.assertContains(self.client.post("/contact/", {}), "verification failed", status_code=403)
        from .views import server_error

        self.assertContains(server_error(None), "Something went wrong", status_code=500)
