from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import User
from core.models import ContactMessage
from devices.models import DeviceRegistration
from notifications.models import Notification

PASSWORD = "Dashboard-test-password-302"


class RoleAndOwnershipTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("administrator", "admin@example.test", PASSWORD, role=User.Role.ADMIN)
        self.user = User.objects.create_user("analyst", "user@example.test", PASSWORD)
        self.other = User.objects.create_user("another", "other@example.test", PASSWORD)

    def test_manual_url_and_access_mutations_are_protected(self):
        route = reverse("dashboard:users")
        self.assertRedirects(self.client.get(route), f"/accounts/login/?next={route}")
        self.client.force_login(self.user)
        self.assertContains(self.client.get(route), "Access denied", status_code=403)
        self.assertEqual(self.client.post(reverse("dashboard:account_access", args=[self.user.pk]), {
            "role": "admin", "is_active": "yes",
        }).status_code, 403)
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, "user")

    def test_admin_search_filter_pagination_and_guard(self):
        self.client.force_login(self.admin)
        User.objects.bulk_create(User(username=f"test-{i}", email=f"test-{i}@example.test") for i in range(14))
        response = self.client.get("/dashboard/admin/users/?q=test-&role=user&status=active&page=2")
        self.assertContains(response, "Page 2 of 2")
        self.assertNotContains(response, self.admin.email)
        route = reverse("dashboard:account_access", args=[self.admin.pk])
        result = self.client.post(route, {"role": "user", "is_active": "no"}, follow=True)
        self.assertContains(result, "At least one active administrator is required.")
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_platform_admin)
        route = reverse("dashboard:account_access", args=[self.user.pk])
        browser = Client()
        browser.post("/accounts/login/", {"identifier": self.user.email, "password": PASSWORD})
        self.client.post(route, {"role": "user", "is_active": "no"})
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.client.post(route, {"role": "admin", "is_active": "yes"})
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_platform_admin)
        self.assertRedirects(browser.get("/dashboard/"), "/accounts/login/?next=/dashboard/")
        ContactMessage.objects.create(name="Visitor", email="a@example.test", subject="Example issue", message="Sample")
        self.assertContains(self.client.get(reverse("dashboard:contacts")), "Example issue")

    def test_device_registrations_are_private_even_from_platform_admins(self):
        item = DeviceRegistration.objects.create(owner=self.other, label="Private Host")
        url = reverse("dashboard:device", args=[item.pk])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        response = self.client.post(reverse("dashboard:connect_device"), {
            "label": "My Workstation", "platform": "Windows", "owner": self.other.pk,
        })
        device = DeviceRegistration.objects.get(label="My Workstation")
        self.assertEqual(device.owner, self.user)
        self.assertRedirects(response, reverse("dashboard:device", args=[device.pk]))
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertNotContains(self.client.get("/dashboard/admin/devices/"), item.label)

    def test_notification_actions_only_affect_visible_records(self):
        mine = Notification.objects.create(recipient=self.user, title="My message")
        theirs = Notification.objects.create(recipient=self.other, title="Private message")
        self.client.force_login(self.user)
        page = self.client.get(reverse("notifications:index"))
        self.assertContains(page, mine.title)
        self.assertNotContains(page, theirs.title)
        self.assertEqual(self.client.post(reverse("notifications:read", args=[theirs.pk])).status_code, 404)
        self.assertRedirects(self.client.post(reverse("notifications:read", args=[mine.pk])), "/notifications/")
        mine.refresh_from_db()
        self.assertIsNotNone(mine.read_at)
        self.assertRedirects(self.client.post(reverse("notifications:read_all")), "/notifications/")
        theirs.refresh_from_db()
        self.assertIsNone(theirs.read_at)

    def test_all_role_navigation_links_resolve(self):
        from .navigation import ADMIN_SECTIONS, USER_SECTIONS

        for user, root, groups in (
            (self.admin, "admin", ADMIN_SECTIONS), (self.user, "user", USER_SECTIONS),
        ):
            self.client.force_login(user)
            for _, items in groups:
                for slug, label, _ in items:
                    with self.subTest(role=root, page=label):
                        path = f"/dashboard/{root}/{slug}/" if slug else f"/dashboard/{root}/"
                        response = self.client.get(path)
                        self.assertContains(response, f"{root.title()} Dashboard")
                        self.assertNotContains(response, "Not Configured")

    def test_phase4_dashboard_views_and_role_guards(self):
        DeviceRegistration.objects.create(owner=self.user, label="User Workstation")
        for url in ("/dashboard/user/system-health/", "/dashboard/user/reports/", "/dashboard/user/recommendations/", "/dashboard/user/actions/"):
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(url).status_code, 403)
            self.client.force_login(self.user)
            self.assertEqual(self.client.get(url).status_code, 200)
        for url in ("/dashboard/admin/logs/", "/dashboard/admin/decision-engine/", "/dashboard/admin/performance/"):
            self.client.force_login(self.user)
            self.assertEqual(self.client.get(url).status_code, 403)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(url).status_code, 200)
