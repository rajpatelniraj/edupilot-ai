import os
import re
import uuid
from unittest.mock import MagicMock, patch

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from . import crypto, gateway, operations
from .models import (
    AIDraft,
    Batch,
    Delivery,
    GatewayConfig,
    Institute,
    Member,
    Question,
    Student,
)


class ProductionBlockerTests(TestCase):
    def setUp(self):
        self.org = Institute.objects.create(name="ProdInst")
        self.owner = User.objects.create_user(
            "p_owner", email="owner@example.com", password="StrongPassword123!"
        )
        self.owner_m = Member.objects.create(org=self.org, user=self.owner, role="Owner")
        self.batch = Batch.objects.create(org=self.org, name="Batch A", schedule="8 AM")
        self.student = Student.objects.create(
            batch=self.batch, name="Student One", phone="9876543210", fee=5000
        )

        self.other_org = Institute.objects.create(name="OtherInst")
        self.other_user = User.objects.create_user("o_owner", password="StrongPassword123!")
        Member.objects.create(org=self.other_org, user=self.other_user, role="Owner")

        self.client.force_login(self.owner)

    def test_encrypted_gateway_config_lifecycle(self):
        key = Fernet.generate_key().decode()
        with override_settings(ENCRYPTION_KEY=key):
            self.client.post(
                "/billing/action/",
                dict(
                    op="save_gateway",
                    key_id="rzp_test_AbCdEf1234",
                    key_secret="super-secret-value",
                    webhook_secret="hook-secret-value",
                ),
            )
            cfg = GatewayConfig.objects.get(org=self.org)
            self.assertNotIn("super-secret-value", cfg.key_secret_enc)
            self.assertNotIn("hook-secret-value", cfg.webhook_secret_enc)
            self.assertEqual(
                gateway.config(self.org.pk),
                ("rzp_test_AbCdEf1234", "super-secret-value", "hook-secret-value"),
            )
            # Updating key_id with blank secrets keeps existing encrypted secrets
            self.client.post(
                "/billing/action/",
                dict(
                    op="save_gateway",
                    key_id="rzp_test_ZyXwVu9876",
                    key_secret="",
                    webhook_secret="",
                ),
            )
            self.assertEqual(
                gateway.config(self.org.pk),
                ("rzp_test_ZyXwVu9876", "super-secret-value", "hook-secret-value"),
            )
            # Secrets never appear in rendered HTML
            billing = self.client.get("/app/Billing/")
            self.assertNotContains(billing, "super-secret-value")
            self.assertNotContains(billing, "hook-secret-value")
            # Remove works
            self.client.post("/billing/action/", dict(op="remove_gateway"))
            self.assertFalse(GatewayConfig.objects.filter(org=self.org).exists())

        with override_settings(PROD=True, ENCRYPTION_KEY=""):
            with patch.dict(os.environ, {"ENCRYPTION_KEY": ""}):
                with self.assertRaises(crypto.CryptoError):
                    crypto.encrypt_secret("x")

    def test_twilio_delivery_status_webhook_and_monotonic_state(self):
        d = Delivery.objects.create(
            student=self.student,
            channel="SMS",
            kind="fee",
            actor=self.owner,
            remote="SMTEST123",
            state="accepted",
            token=uuid.uuid4(),
        )
        anon = Client()
        with patch.dict(os.environ, {"TWILIO_AUTH_TOKEN": "tw-secret"}):
            with override_settings(SITE_URL="https://app.example.com"):
                # Missing/bad sig rejected
                self.assertEqual(
                    anon.post("/hooks/twilio/", {"MessageSid": "SMTEST123", "MessageStatus": "sent"}).status_code,
                    403,
                )

                def send(status):
                    params = {"MessageSid": "SMTEST123", "MessageStatus": status}
                    sig = operations.twilio_signature(
                        "tw-secret", "https://app.example.com/hooks/twilio/", params
                    )
                    return anon.post("/hooks/twilio/", params, HTTP_X_TWILIO_SIGNATURE=sig)

                self.assertEqual(send("sent").status_code, 204)
                d.refresh_from_db()
                self.assertEqual(d.state, "sent")
                self.assertEqual(send("delivered").status_code, 204)
                d.refresh_from_db()
                self.assertEqual(d.state, "delivered")
                # Out-of-order stale status must not downgrade delivered
                self.assertEqual(send("sent").status_code, 204)
                d.refresh_from_db()
                self.assertEqual(d.state, "delivered")

    def test_password_reset_and_email_verification(self):
        anon = Client()
        self.assertEqual(anon.get("/password/reset/").status_code, 200)
        res = anon.post("/password/reset/", {"email": "owner@example.com"})
        self.assertRedirects(res, "/password/reset/done/")
        self.assertEqual(len(mail.outbox), 1)
        m = re.search(r"/reset/[^/]+/[^/]+/", mail.outbox[0].body)
        self.assertIsNotNone(m)
        confirm_page = anon.get(m.group(0), follow=True)
        self.assertEqual(confirm_page.status_code, 200)
        done = anon.post(
            confirm_page.request["PATH_INFO"],
            {"new_password1": "ResetStrong99!", "new_password2": "ResetStrong99!"},
        )
        self.assertRedirects(done, "/reset/done/")
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password("ResetStrong99!"))

        mail.outbox.clear()
        self.client.force_login(self.owner)
        self.client.post("/verify-email/send/", {"email": "owner@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        vm = re.search(r"/verify-email/([^/\s]+)/", mail.outbox[0].body)
        self.assertIsNotNone(vm)
        self.client.get(f"/verify-email/{vm.group(1)}/")
        self.owner_m.refresh_from_db()
        self.assertTrue(self.owner_m.email_verified)
        self.assertEqual(self.client.get("/verify-email/bad-token/").status_code, 400)

    def test_pagination_students_and_practice_annotations(self):
        Student.objects.bulk_create(
            [
                Student(batch=self.batch, name=f"Learner {i:02d}", phone="9000000001", fee=1000)
                for i in range(29)
            ]
        )
        p1 = self.client.get("/app/Students/")
        self.assertContains(p1, "Page 1 of 2")
        p2 = self.client.get("/app/Students/?page=2")
        self.assertContains(p2, "Page 2 of 2")

        Question.objects.create(
            batch=self.batch, topic="Chem", prompt="H2O?", a="Water", b="Air", c="Salt", d="Oil", key="A"
        )
        pr = self.client.get("/app/Practice/")
        self.assertEqual(pr.status_code, 200)
        self.assertContains(pr, "0 of 0 correct")

    @patch.dict(os.environ, {"OPENAI_API_KEY": "fake"})
    @patch("openai.OpenAI")
    def test_async_ai_worker_queue_and_status_endpoint(self, provider):
        provider.return_value.chat.completions.create.return_value.choices[
            0
        ].message.content = "Worker drafted answer"
        with override_settings(AI_ASYNC=True):
            res = self.client.post(
                "/app/AI%20Studio/",
                dict(task="Explain a doubt", language="English", topic="What is Ohm law?"),
            )
            self.assertContains(res, "data-poll-draft")
        draft = AIDraft.objects.get()
        self.assertEqual(draft.status, "queued")
        st_before = self.client.get(f"/ai-draft/{draft.pk}/status/").json()
        self.assertEqual(st_before["status"], "queued")

        # Cross-tenant poll blocked
        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(f"/ai-draft/{draft.pk}/status/").status_code, 404)

        call_command("run_ai_worker", "--once")
        self.client.force_login(self.owner)
        st_after = self.client.get(f"/ai-draft/{draft.pk}/status/").json()
        self.assertEqual(st_after["status"], "done")
        self.assertEqual(st_after["output"], "Worker drafted answer")

    def test_redis_rate_limit_atomic_and_db_fallback(self):
        from .common import limited

        cache.clear()
        with override_settings(REDIS_URL="redis://redis:6379/0"):
            self.assertFalse(limited("rl-unit-key", 2))
            self.assertFalse(limited("rl-unit-key", 2))
            self.assertTrue(limited("rl-unit-key", 2))

            # If Redis errors, limited() must safely fall back to DB Hit table
            with patch("core.common.cache.add", side_effect=RuntimeError("redis down")):
                self.assertFalse(limited("rl-fallback-key", 1))
                self.assertTrue(limited("rl-fallback-key", 1))

    @patch.dict(os.environ, {"OPENAI_API_KEY": "", "GEMINI_API_KEY": "gem-studio-fake"})
    @patch("core.ai_client.requests.post")
    def test_ai_studio_and_worker_use_gemini(self, post):
        mock_res = MagicMock()
        mock_res.status_code = 200
        mock_res.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Gemini drafted study notes"}]}}]
        }
        post.return_value = mock_res
        res = self.client.post(
            "/app/AI%20Studio/",
            dict(task="Summarize notes", language="English", topic="Ohm law states V = I R."),
        )
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Submitted text goes to Gemini.")
        self.assertContains(res, "Gemini drafted study notes")
        self.assertEqual(post.call_args.kwargs["headers"]["x-goog-api-key"], "gem-studio-fake")
