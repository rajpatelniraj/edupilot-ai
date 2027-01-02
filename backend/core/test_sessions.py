from datetime import timedelta

from django.contrib.auth.models import User
from django.contrib.sessions.models import Session
from django.test import Client, TestCase
from django.utils import timezone as tz

from . import sessions
from .models import Institute, Member, UserSession


class ActiveSessionsTests(TestCase):
    def setUp(self):
        self.org = Institute.objects.create(name="Session Academy")
        self.user_a = User.objects.create_user("sess_a", password="StrongPassword123!")
        self.user_b = User.objects.create_user("sess_b", password="StrongPassword123!")
        Member.objects.create(org=self.org, user=self.user_a, role="Owner")
        Member.objects.create(org=self.org, user=self.user_b, role="Teacher")

    def _login_client(self, username, ua):
        c = Client()
        res = c.post(
            "/login/",
            {"username": username, "password": "StrongPassword123!"},
            HTTP_USER_AGENT=ua,
        )
        self.assertEqual(res.status_code, 302)
        return c

    def test_parse_device_variants(self):
        self.assertEqual(
            sessions.parse_device(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
            ),
            "Chrome on Windows",
        )
        self.assertEqual(
            sessions.parse_device(
                "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile Safari/604.1"
            ),
            "Safari on iPhone",
        )
        self.assertEqual(
            sessions.parse_device("Mozilla/5.0 (Android 14; Mobile; rv:121.0) Gecko/121.0 Firefox/121.0"),
            "Firefox on Android",
        )

    def test_login_tracks_sessions_and_hides_raw_keys(self):
        c1 = self._login_client(
            "sess_a",
            "Mozilla/5.0 (Windows NT 10.0) Chrome/125.0 Safari/537.36",
        )
        c2 = self._login_client(
            "sess_a",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile Safari/604.1",
        )
        self.assertEqual(UserSession.objects.filter(user=self.user_a).count(), 2)

        page = c1.get("/sessions/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Chrome on Windows")
        self.assertContains(page, "Safari on iPhone")
        self.assertContains(page, "This Device")
        for row in UserSession.objects.filter(user=self.user_a):
            self.assertNotContains(page, row.session_key)

        # Normal logout removes the tracked session immediately
        c2.post("/logout/")
        self.assertEqual(UserSession.objects.filter(user=self.user_a).count(), 1)

    def test_cross_user_revoke_blocked_and_single_revoke_works(self):
        c1 = self._login_client("sess_a", "Mozilla/5.0 (Windows NT 10.0) Chrome/125.0")
        c2 = self._login_client("sess_a", "Mozilla/5.0 (Android 14) Chrome/125.0")
        cb = self._login_client("sess_b", "Mozilla/5.0 (Macintosh) Safari/17.0")

        c2_row = UserSession.objects.get(session_key=c2.session.session_key)

        # User B cannot revoke User A's session
        self.assertEqual(cb.post(f"/sessions/{c2_row.pk}/revoke/").status_code, 404)
        self.assertTrue(UserSession.objects.filter(pk=c2_row.pk).exists())

        # GET rejected (POST only)
        self.assertEqual(c1.get(f"/sessions/{c2_row.pk}/revoke/").status_code, 405)

        # User A revokes device 2; device 2 is immediately logged out
        res = c1.post(f"/sessions/{c2_row.pk}/revoke/")
        self.assertRedirects(res, "/sessions/")
        self.assertFalse(Session.objects.filter(session_key=c2_row.session_key).exists())
        self.assertEqual(c2.get("/app/Overview/").status_code, 302)
        self.assertEqual(c1.get("/app/Overview/").status_code, 200)

    def test_logout_other_devices_and_logout_all_devices(self):
        c1 = self._login_client("sess_a", "Mozilla/5.0 (Windows NT 10.0) Chrome/125.0")
        c2 = self._login_client("sess_a", "Mozilla/5.0 (iPhone) Safari/17.0")
        c3 = self._login_client("sess_a", "Mozilla/5.0 (Linux) Firefox/122.0")

        # Keep current device signed in, revoke others
        other_res = c1.post("/sessions/logout-all/", {"keep_current": "1"})
        self.assertRedirects(other_res, "/sessions/")
        self.assertEqual(UserSession.objects.filter(user=self.user_a).count(), 1)
        self.assertEqual(c1.get("/app/Overview/").status_code, 200)
        self.assertEqual(c2.get("/app/Overview/").status_code, 302)
        self.assertEqual(c3.get("/app/Overview/").status_code, 302)

        # Logout ALL devices including current device
        all_res = c1.post("/sessions/logout-all/", {"keep_current": "0"})
        self.assertRedirects(all_res, "/login/")
        self.assertEqual(UserSession.objects.filter(user=self.user_a).count(), 0)
        self.assertEqual(c1.get("/app/Overview/").status_code, 302)

    def test_expired_sessions_pruned_on_view_and_admin_excludes_key(self):
        c1 = self._login_client("sess_a", "Mozilla/5.0 (Windows NT 10.0) Chrome/125.0")
        c2 = self._login_client("sess_a", "Mozilla/5.0 (Linux) Firefox/122.0")
        Session.objects.filter(session_key=c2.session.session_key).update(
            expire_date=tz.now() - timedelta(minutes=5)
        )
        page = c1.get("/sessions/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(UserSession.objects.filter(user=self.user_a).count(), 1)
        self.assertNotContains(page, "Firefox on Linux")

        from django.contrib import admin

        self.assertIn("session_key", admin.site._registry[UserSession].exclude)
