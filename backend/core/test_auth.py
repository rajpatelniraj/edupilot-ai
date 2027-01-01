import base64
import json
import re
import time
from datetime import timedelta
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone as tz

from . import auth_extras
from .models import Batch, EmailOTP, Institute, Member, Student


def _fake_id_token(claims):
    header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"{header}.{payload}.sig"


class AuthExtrasTests(TestCase):
    def setUp(self):
        self.org = Institute.objects.create(name="Auth Academy")
        self.user = User.objects.create_user(
            "otp_owner", email="owner@auth.test", password="StrongPassword123!"
        )
        self.member = Member.objects.create(org=self.org, user=self.user, role="Owner")
        self.batch = Batch.objects.create(org=self.org, name="B1", schedule="8 AM")
        Student.objects.create(batch=self.batch, name="S1", phone="9876543210", fee=1000)
        self.anon = Client()

    def test_email_otp_full_login_hashed_single_use_and_verifies_email(self):
        res = self.anon.post("/login/otp/", {"email": "owner@auth.test"})
        self.assertRedirects(res, "/login/otp/verify/")
        self.assertEqual(len(mail.outbox), 1)
        m = re.search(r"code is:\s*(\d{6})", mail.outbox[0].body)
        self.assertIsNotNone(m)
        code = m.group(1)

        otp = EmailOTP.objects.get()
        self.assertNotEqual(otp.code_hash, code)
        self.assertNotIn(code, otp.code_hash)

        old_session = self.anon.session.session_key
        ok = self.anon.post(
            "/login/otp/verify/", {"email": "owner@auth.test", "code": code}
        )
        self.assertRedirects(ok, "/")
        self.member.refresh_from_db()
        self.assertTrue(self.member.email_verified)
        self.assertNotEqual(self.anon.session.session_key, old_session)

        # Single-use: reusing the same code fails
        otp.refresh_from_db()
        self.assertTrue(otp.used)
        self.anon.logout()
        reuse = self.anon.post(
            "/login/otp/verify/", {"email": "owner@auth.test", "code": code}
        )
        self.assertEqual(reuse.status_code, 200)
        self.assertContains(reuse, "invalid or expired")

    def test_email_otp_lockout_after_5_wrong_attempts_and_expiry(self):
        self.anon.post("/login/otp/", {"email": "owner@auth.test"})
        code = re.search(r"code is:\s*(\d{6})", mail.outbox[0].body).group(1)
        wrong = "000000" if code != "000000" else "999999"
        for _ in range(5):
            self.anon.post(
                "/login/otp/verify/", {"email": "owner@auth.test", "code": wrong}
            )
        # Even the correct code is now rejected
        blocked = self.anon.post(
            "/login/otp/verify/", {"email": "owner@auth.test", "code": code}
        )
        self.assertContains(blocked, "invalid or expired")

        # Expired code rejected
        mail.outbox.clear()
        self.anon.post("/login/otp/", {"email": "owner@auth.test"})
        code2 = re.search(r"code is:\s*(\d{6})", mail.outbox[0].body).group(1)
        EmailOTP.objects.filter(used=False).update(
            expires_at=tz.now() - timedelta(minutes=1)
        )
        exp = self.anon.post(
            "/login/otp/verify/", {"email": "owner@auth.test", "code": code2}
        )
        self.assertContains(exp, "invalid or expired")

    def test_email_otp_no_enumeration_and_ambiguous_email_blocked(self):
        # Unknown email gives same redirect and sends zero emails
        res = self.anon.post("/login/otp/", {"email": "nobody@auth.test"})
        self.assertRedirects(res, "/login/otp/verify/")
        self.assertEqual(len(mail.outbox), 0)

        # Duplicate email across two accounts sends zero emails
        User.objects.create_user("dup_user", email="owner@auth.test", password="StrongPassword123!")
        self.anon.post("/login/otp/", {"email": "owner@auth.test"})
        self.assertEqual(len(mail.outbox), 0)

    def test_google_disabled_shows_friendly_message(self):
        with override_settings(GOOGLE_CLIENT_ID="", GOOGLE_CLIENT_SECRET=""):
            r = self.anon.get("/auth/google/", follow=True)
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "not configured yet")

    @override_settings(
        GOOGLE_CLIENT_ID="test-client.apps.googleusercontent.com",
        GOOGLE_CLIENT_SECRET="test-secret",
        SITE_URL="https://app.example.com",
    )
    @patch("core.auth_extras.requests.post")
    def test_google_oauth_pkce_state_nonce_link_login_and_unlink(self, post):
        start = self.anon.get("/auth/google/")
        self.assertEqual(start.status_code, 302)
        parsed = urlparse(start["Location"])
        qs = parse_qs(parsed.query)
        self.assertEqual(parsed.hostname, "accounts.google.com")
        self.assertEqual(qs["code_challenge_method"][0], "S256")
        saved = self.anon.session[auth_extras.GOOGLE_SESSION_KEY]
        self.assertEqual(qs["state"][0], saved["state"])
        self.assertEqual(qs["nonce"][0], saved["nonce"])

        # Mismatched state rejected
        bad = self.anon.get("/auth/google/callback/?state=wrong&code=abc", follow=True)
        self.assertContains(bad, "expired or invalid")

        # Restart and complete valid callback
        start2 = self.anon.get("/auth/google/")
        saved2 = self.anon.session[auth_extras.GOOGLE_SESSION_KEY]
        mock_res = MagicMock()
        mock_res.status_code = 200
        mock_res.json.return_value = {
            "id_token": _fake_id_token(
                {
                    "iss": "https://accounts.google.com",
                    "aud": "test-client.apps.googleusercontent.com",
                    "exp": int(time.time()) + 300,
                    "nonce": saved2["nonce"],
                    "sub": "google-sub-12345",
                    "email": "owner@auth.test",
                    "email_verified": True,
                }
            )
        }
        post.return_value = mock_res
        cb = self.anon.get(
            f"/auth/google/callback/?state={saved2['state']}&code=goodcode"
        )
        self.assertRedirects(cb, "/")
        self.member.refresh_from_db()
        self.assertEqual(self.member.google_sub, "google-sub-12345")
        self.assertTrue(self.member.email_verified)

        # Unlink clears google_sub
        self.anon.post("/auth/google/unlink/")
        self.member.refresh_from_db()
        self.assertIsNone(self.member.google_sub)

        # Superuser cannot log in via Google OAuth
        self.anon.logout()
        User.objects.create_superuser("superg", email="super@auth.test", password="StrongPassword123!")
        self.anon.get("/auth/google/")
        saved3 = self.anon.session[auth_extras.GOOGLE_SESSION_KEY]
        mock_res.json.return_value = {
            "id_token": _fake_id_token(
                {
                    "iss": "https://accounts.google.com",
                    "aud": "test-client.apps.googleusercontent.com",
                    "exp": int(time.time()) + 300,
                    "nonce": saved3["nonce"],
                    "sub": "google-sub-super",
                    "email": "super@auth.test",
                    "email_verified": True,
                }
            )
        }
        denied = self.anon.get(
            f"/auth/google/callback/?state={saved3['state']}&code=goodcode", follow=True
        )
        self.assertContains(denied, "No EduPilot AI account is linked")

    def test_signup_requires_unique_email_and_sends_verification_otp(self):
        # Blank email rejected on /join/
        blank = self.anon.post(
            "/join/",
            {
                "username": "newcoach1",
                "email": "",
                "password1": "SafeCoachPass#99",
                "password2": "SafeCoachPass#99",
                "institute": "No Email Institute",
            },
        )
        self.assertEqual(blank.status_code, 200)
        self.assertContains(blank, "This field is required")
        self.assertFalse(User.objects.filter(username="newcoach1").exists())

        # Duplicate email rejected (case-insensitive)
        dup = self.anon.post(
            "/join/",
            {
                "username": "newcoach2",
                "email": "OWNER@AUTH.TEST",
                "password1": "SafeCoachPass#99",
                "password2": "SafeCoachPass#99",
                "institute": "Dup Email Institute",
            },
        )
        self.assertEqual(dup.status_code, 200)
        self.assertContains(dup, "already exists")
        self.assertFalse(User.objects.filter(username="newcoach2").exists())

        # Valid signup creates unverified institute owner, sends hashed verify OTP, redirects to verify screen
        ok = self.anon.post(
            "/join/",
            {
                "username": "newcoach3",
                "email": "FreshOwner@Academy.TEST",
                "password1": "SafeCoachPass#99",
                "password2": "SafeCoachPass#99",
                "institute": "Fresh Academy",
            },
        )
        self.assertRedirects(ok, "/verify-email/otp/")
        user = User.objects.get(username="newcoach3")
        self.assertEqual(user.email, "freshowner@academy.test")
        member = Member.objects.get(user=user)
        self.assertFalse(member.email_verified)
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"code is:\s*(\d{6})", mail.outbox[0].body).group(1)
        otp = EmailOTP.objects.get(user=user, purpose="verify")
        self.assertNotEqual(otp.code_hash, code)

        # Wrong code fails; resend invalidates old code and sends new code
        wrong = "000000" if code != "000000" else "999999"
        bad = self.anon.post("/verify-email/otp/", {"code": wrong})
        self.assertEqual(bad.status_code, 200)
        self.assertContains(bad, "Incorrect code")

        mail.outbox.clear()
        resent = self.anon.post("/verify-email/otp/resend/")
        self.assertRedirects(resent, "/verify-email/otp/")
        self.assertEqual(len(mail.outbox), 1)
        new_code = re.search(r"code is:\s*(\d{6})", mail.outbox[0].body).group(1)
        otp.refresh_from_db()
        self.assertTrue(otp.used)

        # Verify with latest code marks email verified and redirects to dashboard
        verified = self.anon.post("/verify-email/otp/", {"code": new_code})
        self.assertRedirects(verified, "/")
        member.refresh_from_db()
        self.assertTrue(member.email_verified)
