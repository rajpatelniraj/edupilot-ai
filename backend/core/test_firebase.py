import base64
import datetime
import json
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID
from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from .models import Institute, Member, UserSession

TEST_PROJECT = "edupilot-test-proj"
TEST_KID = "test-kid-1"
FB_SETTINGS = {
    "FIREBASE_PROJECT_ID": TEST_PROJECT,
    "FIREBASE_API_KEY": "AIzaTestFakeKey",
    "FIREBASE_AUTH_DOMAIN": f"{TEST_PROJECT}.firebaseapp.com",
    "FIREBASE_APP_ID": "1:12345:web:abcde",
}


def _make_rsa_cert():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "firebase-test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    return key, pem


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign_token(key, claims, kid=TEST_KID, alg="RS256"):
    header = _b64(json.dumps({"alg": alg, "kid": kid, "typ": "JWT"}).encode())
    payload = _b64(json.dumps(claims).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64(sig)}"


class FirebaseAuthTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.priv_key, cls.cert_pem = _make_rsa_cert()
        cls.other_key, _ = _make_rsa_cert()
        cls.certs = {TEST_KID: cls.cert_pem}

    def setUp(self):
        self.org = Institute.objects.create(name="Firebase Academy")
        self.user = User.objects.create_user(
            "fb_owner", email="owner@fb.test", password="StrongPassword123!"
        )
        self.member = Member.objects.create(org=self.org, user=self.user, role="Owner")
        self.client = Client()
        self.csrf_client = Client(enforce_csrf_checks=True)

    def _claims(self, **overrides):
        now = int(time.time())
        base = {
            "iss": f"https://securetoken.google.com/{TEST_PROJECT}",
            "aud": TEST_PROJECT,
            "sub": "fb-uid-001",
            "email": "owner@fb.test",
            "email_verified": True,
            "iat": now - 10,
            "auth_time": now - 10,
            "exp": now + 3600,
        }
        base.update(overrides)
        return base

    def test_disabled_firebase_returns_503_and_keeps_strict_csp(self):
        with override_settings(FIREBASE_PROJECT_ID="", FIREBASE_API_KEY="", FIREBASE_AUTH_DOMAIN="", FIREBASE_APP_ID=""):
            page = self.client.get("/login/")
            self.assertEqual(page.status_code, 200)
            self.assertNotIn("gstatic.com", page["Content-Security-Policy"])
            self.assertNotContains(page, "firebase_auth.js")

            res = self.client.post(
                "/auth/firebase/verify/",
                data=json.dumps({"id_token": "abc"}),
                content_type="application/json",
            )
            self.assertEqual(res.status_code, 503)

    @override_settings(**FB_SETTINGS)
    def test_enabled_firebase_widens_csp_only_on_auth_pages(self):
        login_page = self.client.get("/login/")
        self.assertEqual(login_page.status_code, 200)
        self.assertIn("https://www.gstatic.com", login_page["Content-Security-Policy"])
        self.assertEqual(
            login_page["Cross-Origin-Opener-Policy"], "same-origin-allow-popups"
        )
        self.assertContains(login_page, "firebase_auth.js")

        landing = self.client.get("/")
        self.assertNotIn("gstatic.com", landing["Content-Security-Policy"])
        self.assertEqual(landing["Cross-Origin-Opener-Policy"], "same-origin")

    @override_settings(**FB_SETTINGS)
    def test_valid_rs256_token_links_login_tracks_session_and_unlinks(self):
        from unittest.mock import patch

        token = _sign_token(self.priv_key, self._claims())
        with patch("core.firebase_auth._fetch_google_certs", return_value=self.certs):
            res = self.client.post(
                "/auth/firebase/verify/",
                data=json.dumps({"id_token": token}),
                content_type="application/json",
                HTTP_USER_AGENT="Mozilla/5.0 (Windows NT 10.0) Chrome/125.0",
            )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json(), {"ok": True, "redirect": "/"})
        self.member.refresh_from_db()
        self.assertEqual(self.member.firebase_uid, "fb-uid-001")
        self.assertTrue(self.member.email_verified)
        self.assertTrue(UserSession.objects.filter(user=self.user).exists())

        # Unlink clears firebase_uid
        unlink = self.client.post("/auth/firebase/unlink/")
        self.assertRedirects(unlink, "/password/")
        self.member.refresh_from_db()
        self.assertIsNone(self.member.firebase_uid)

    @override_settings(**FB_SETTINGS)
    def test_rejects_tampered_expired_wrong_aud_unverified_and_security_cases(self):
        from unittest.mock import patch

        bad_tokens = [
            _sign_token(self.other_key, self._claims()),  # wrong key signature
            _sign_token(self.priv_key, self._claims(aud="wrong-project")),
            _sign_token(self.priv_key, self._claims(iss="https://evil.example")),
            _sign_token(self.priv_key, self._claims(exp=int(time.time()) - 300)),
            _sign_token(self.priv_key, self._claims(email_verified=False)),
        ]
        with patch("core.firebase_auth._fetch_google_certs", return_value=self.certs):
            for tok in bad_tokens:
                res = self.client.post(
                    "/auth/firebase/verify/",
                    data=json.dumps({"id_token": tok}),
                    content_type="application/json",
                )
                self.assertEqual(res.status_code, 401)

            # Unknown email never creates orgs
            unk = _sign_token(self.priv_key, self._claims(sub="fb-new", email="stranger@fb.test"))
            self.assertEqual(
                self.client.post(
                    "/auth/firebase/verify/",
                    data=json.dumps({"id_token": unk}),
                    content_type="application/json",
                ).status_code,
                404,
            )

            # Superuser cannot log in via Firebase
            User.objects.create_superuser("fb_super", email="super@fb.test", password="StrongPassword123!")
            sup = _sign_token(self.priv_key, self._claims(sub="fb-sup", email="super@fb.test"))
            self.assertEqual(
                self.client.post(
                    "/auth/firebase/verify/",
                    data=json.dumps({"id_token": sup}),
                    content_type="application/json",
                ).status_code,
                404,
            )

            # Duplicate email blocked with 409
            dup_u = User.objects.create_user("fb_dup", email="owner@fb.test", password="StrongPassword123!")
            Member.objects.create(org=self.org, user=dup_u, role="Teacher")
            ok_tok = _sign_token(self.priv_key, self._claims())
            self.assertEqual(
                self.client.post(
                    "/auth/firebase/verify/",
                    data=json.dumps({"id_token": ok_tok}),
                    content_type="application/json",
                ).status_code,
                409,
            )

        # GET rejected & CSRF enforced
        self.assertEqual(self.client.get("/auth/firebase/verify/").status_code, 405)
        self.assertEqual(
            self.csrf_client.post(
                "/auth/firebase/verify/",
                data=json.dumps({"id_token": "x"}),
                content_type="application/json",
            ).status_code,
            403,
        )
