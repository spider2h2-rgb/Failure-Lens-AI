from datetime import timedelta
from uuid import uuid4

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from collector.schema import UNITS, VERSION
from core.models import ContactMessage
from devices.credentials import issue
from devices.models import DeviceRegistration
from monitoring.models import TelemetryReading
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


class UserDashboardOverhaulTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user("admin_op", "admin_op@example.test", PASSWORD, role=User.Role.ADMIN)
        self.user = User.objects.create_user("mon_user", "mon_user@example.test", PASSWORD)
        self.other = User.objects.create_user("other_user", "other_user@example.test", PASSWORD)

    def _add_reading(self, device, *, observed_at, metrics):
        return TelemetryReading.objects.create(
            device=device,
            stream_id=uuid4(),
            sequence=TelemetryReading.objects.filter(device=device).count() + 1,
            observed_at=observed_at,
            schema_version=VERSION,
            metrics=metrics,
            available=sorted(metrics),
            units={key: UNITS[key] for key in metrics if key in UNITS},
        )

    def test_no_device_shows_connect_device_primary_and_model_readiness(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:user"))
        self.assertContains(response, "Connect device")
        self.assertContains(response, "Model readiness")
        self.assertNotContains(response, "Latest intelligence")
        self.assertNotContains(response, "Gpu temp c")
        self.assertNotContains(response, "data-monitoring")

    def test_registered_device_with_no_sample_hides_metric_grid(self):
        device = DeviceRegistration(owner=self.user, label="hm")
        issue(device)
        device.save()
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:user"))
        html = response.content.decode("utf-8")
        self.assertIn("hm", html)
        self.assertIn("Offline", html)
        self.assertIn("No telemetry received yet. Start the collector on hm.", html)
        self.assertIn(reverse("dashboard:device", args=[device.pk]), html)
        self.assertIn('data-telemetry-body hidden', html)
        self.assertNotContains(response, ">Apply<")

    def test_stale_telemetry_remains_visible_with_timestamp_and_stale_label(self):
        old_time = timezone.now() - timedelta(minutes=10)
        device = DeviceRegistration(
            owner=self.user,
            label="hm",
            last_seen_at=old_time,
            reported_online=True,
        )
        issue(device)
        device.save()
        self._add_reading(
            device,
            observed_at=old_time,
            metrics={"cpu_pct": 33.5, "ram_pct": 61.2, "cpu_temp_c": 57.0},
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:user"))
        html = response.content.decode("utf-8")
        self.assertIn("Stale", html)
        self.assertIn(old_time.isoformat(), html)
        self.assertIn("33.50%", html)
        self.assertIn("61.20%", html)
        self.assertIn("57 °C", html)
        self.assertNotIn('id="trend-cpu"', html)

    def test_live_single_and_timeseries_telemetry_and_missing_sensor(self):
        now = timezone.now()
        device = DeviceRegistration(
            owner=self.user,
            label="hm",
            last_seen_at=now,
            reported_online=True,
        )
        issue(device)
        device.save()
        # Single reading without temperature sensors -> no invented trend, "Unavailable" for missing sensors.
        self._add_reading(
            device,
            observed_at=now,
            metrics={"cpu_pct": 28.4, "ram_pct": 49.0, "gpu_pct": 12.0},
        )
        self.client.force_login(self.user)
        single = self.client.get(reverse("dashboard:user"))
        single_html = single.content.decode("utf-8")
        self.assertIn("Online", single_html)
        self.assertIn("Live", single_html)
        self.assertIn("28.40%", single_html)
        self.assertIn("Current reading only", single_html)
        self.assertIn("GPU temperature", single_html)
        self.assertNotIn("Gpu temp c", single_html)
        self.assertIn("Unavailable", single_html)
        self.assertNotIn("0 °C", single_html)
        self.assertNotIn('id="trend-cpu"', single_html)

        # Second reading with temperatures spaced 10s earlier creates real time-series trends.
        self._add_reading(
            device,
            observed_at=now - timedelta(seconds=10),
            metrics={"cpu_pct": 21.0, "ram_pct": 47.0, "cpu_temp_c": 52.0},
        )
        TelemetryReading.objects.filter(device=device, observed_at=now).update(
            metrics={"cpu_pct": 28.4, "ram_pct": 49.0, "cpu_temp_c": 55.0, "gpu_pct": 12.0, "gpu_temp_c": 48.0}
        )
        multi = self.client.get(reverse("dashboard:user")).content.decode("utf-8")
        self.assertIn('id="trend-cpu"', multi)
        self.assertIn('id="trend-ram"', multi)
        self.assertIn('id="trend-temp"', multi)
        self.assertIn("48 °C", multi)

    def test_device_switching_and_ownership_isolation(self):
        now = timezone.now()
        d1 = DeviceRegistration.objects.create(owner=self.user, label="alpha", last_seen_at=now, reported_online=True)
        d2 = DeviceRegistration.objects.create(owner=self.user, label="beta")
        foreign = DeviceRegistration.objects.create(owner=self.other, label="secret-host")
        self._add_reading(d1, observed_at=now, metrics={"cpu_pct": 19.0})
        self.client.force_login(self.user)
        switched = self.client.get(reverse("dashboard:user"), {"device": str(d2.pk)}).content.decode("utf-8")
        self.assertIn("No telemetry received yet. Start the collector on beta.", switched)
        self.assertEqual(
            self.client.get(reverse("dashboard:user"), {"device": str(foreign.pk)}).status_code,
            404,
        )

    def test_navigation_avatar_menu_bell_and_monitoring_routes(self):
        DeviceRegistration.objects.create(owner=self.user, label="hm")
        n1 = Notification.objects.create(recipient=self.user, title="High memory", body="RAM reached 89%.")
        Notification.objects.create(recipient=self.user, title="Agent finished", read_at=timezone.now())

        self.client.force_login(self.user)
        user_page = self.client.get(reverse("dashboard:user"))
        user_html = user_page.content.decode("utf-8")
        # Sidebar Account & Operations Notifications removed for User Dashboard
        sidebar = user_html.split('<aside class="sidebar"', 1)[1].split("</aside>", 1)[0]
        self.assertNotIn("<h2>Account</h2>", sidebar)
        self.assertNotIn("/dashboard/user/notifications/", sidebar)
        self.assertIn("Incident History", sidebar)
        self.assertIn('class="nav-group"', sidebar)
        for sublink in ("/dashboard/user/monitoring/", "/dashboard/user/cpu/", "/dashboard/user/memory/",
                        "/dashboard/user/gpu/", "/dashboard/user/disk/", "/dashboard/user/network/"):
            self.assertIn(sublink, sidebar)
            self.assertEqual(self.client.get(sublink).status_code, 200)
        # Old direct notification route remains accessible
        self.assertEqual(self.client.get("/dashboard/user/notifications/").status_code, 200)

        # Header bell shows unread count, dropdown items, and View all notifications
        self.assertIn("1 unread", user_html)
        self.assertIn("High memory", user_html)
        self.assertIn("View all notifications", user_html)
        self.assertIn(reverse("notifications:index"), user_html)

        # Marking read updates bell unread count cleanly without duplicate store
        self.client.post(reverse("notifications:read", args=[n1.pk]))
        after_read = self.client.get(reverse("dashboard:user")).content.decode("utf-8")
        self.assertIn("All read", after_read)

        # Avatar menu links (Profile, Settings, Logout) all work
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:settings")).status_code, 200)
        self.assertRedirects(self.client.post(reverse("accounts:logout")), "/")

        # Admin sidebar remains untouched
        self.client.force_login(self.admin)
        admin_html = self.client.get(reverse("dashboard:admin")).content.decode("utf-8")
        admin_sidebar = admin_html.split('<aside class="sidebar"', 1)[1].split("</aside>", 1)[0]
        self.assertIn("<h2>Account</h2>", admin_sidebar)
