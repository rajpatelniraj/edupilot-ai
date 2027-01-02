import hmac
import json
import os
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase

from . import gateway as g
from . import operations as ops
from .models import Batch, Checkout, Delivery, Institute, Member, Payment, Student


class Billing(TestCase):
    def setUp(self):
        self.o = Institute.objects.create(name="School")
        self.u = User.objects.create_user("principal")
        self.m = Member.objects.create(org=self.o, user=self.u, role="Owner")
        self.s = Student.objects.create(
            batch=Batch.objects.create(org=self.o, name="B"),
            name="S",
            fee=700,
            phone="9000000000",
        )
        self.client.force_login(self.u)

    def post(self, op, **kwargs):
        return self.client.post("/billing/action/", dict(op=op, **kwargs))

    def test_view(self):
        self.assertContains(self.client.get("/app/Billing/"), "Course fees")
        self.assertEqual(self.client.get("/health/").status_code, 200)

    def test_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.u)
        self.assertEqual(
            c.post(
                "/billing/action/", dict(op="subscribe", plan="Basic", agree="yes")
            ).status_code,
            403,
        )

    def test_cross_tenant(self):
        other = Institute.objects.create(name="Other")
        stranger = Student.objects.create(
            batch=Batch.objects.create(org=other, name="C"), fee=100
        )
        for op in ("pay", "send", "allow", "revoke"):
            self.assertEqual(self.post(op, student=stranger.pk).status_code, 404)

    def test_guardian_access(self):
        self.m.role = "Parent"
        self.m.child = self.s
        self.m.save()
        self.assertNotContains(self.client.get("/app/Billing/"), "Fee reminders")
        self.assertEqual(self.post("subscribe").status_code, 404)
        self.assertEqual(self.post("send").status_code, 404)

    def test_capacity(self):
        Student.objects.bulk_create(
            [Student(batch=self.s.batch, name=str(i), fee=1) for i in range(29)]
        )
        self.assertContains(
            self.client.post(
                "/app/Students/",
                {
                    "name": "extra",
                    "phone": "9000000001",
                    "fee": 90,
                    "batch": self.s.batch.pk,
                },
            ),
            "Student limit reached",
        )

    def test_local_notes(self):
        self.assertIn(
            "Answers",
            ops.local_study(
                "Electric current flows through conductors.", "Draft", "English"
            ),
        )
        self.assertIn("7.", ops.local_study("Maths", "Create", "Hindi"))

    def test_no_simulation(self):
        self.assertEqual(self.post("simulate", checkout=1).status_code, 404)

    @patch("core.gateway.api")
    def test_events(self, api):
        scope = str(self.o.pk)
        with patch.dict(
            os.environ,
            {"RZP_" + scope + "_" + k: "test" for k in ["KEY", "SECRET", "WEBHOOK"]},
        ):
            api.return_value = {"id": "plink_123", "short_url": "https://rzp.io/test"}
            c = g.start(self.m, self.s)
            event = json.dumps(
                {
                    "event": "payment_link.paid",
                    "payload": {"payment_link": {"entity": {"id": c.remote}}},
                }
            ).encode()
            url = "/hooks/razorpay/" + scope + "/"

            def send(sig):
                return self.client.post(
                    url,
                    event,
                    content_type="application/json",
                    HTTP_X_RAZORPAY_SIGNATURE=sig,
                ).status_code

            self.assertEqual(send("0" * 64), 403)
            sig = hmac.digest(b"test", event, "sha256").hex()
            api.return_value = {
                "id": c.remote,
                "reference_id": c.reference.hex,
                "amount": 70000,
                "currency": "INR",
                "amount_paid": 5,
                "status": "paid",
            }
            self.assertEqual(send(sig), 503)
            self.assertFalse(Payment.objects.exists())
            api.return_value["amount_paid"] = 70000
            self.assertEqual(send(sig), 204)
            self.assertEqual(send(sig), 204)
            self.assertEqual(Payment.objects.get().method, "Razorpay")

    @patch("core.gateway.api")
    def test_live_sub_mock(self, api):
        with patch.dict(
            os.environ,
            {
                "RZP_PLATFORM_KEY": "k",
                "RZP_PLATFORM_SECRET": "s",
                "RZP_PLATFORM_WEBHOOK": "w",
                "RZP_PLAN_BASIC": "plan_abc",
            },
        ):
            api.side_effect = [
                {
                    "period": "monthly",
                    "interval": 1,
                    "item": {"amount": 49900, "currency": "INR"},
                },
                {"id": "sub_123", "short_url": "https://rzp.io/xyz"},
                {
                    "id": "sub_123",
                    "quantity": 1,
                    "plan_id": "plan_abc",
                    "current_end": int(g.now().timestamp()) + 300,
                    "status": "active",
                },
            ]
            c = g.start(self.m, plan="Basic")
            g.sync(c.pk)
            self.assertEqual(g.capacity(self.o), 100)

    @patch("requests.post")
    def test_whatsapp_mock(self, send):
        with patch.dict(
            os.environ,
            {
                "TWILIO_ACCOUNT_SID": "AC" + "a" * 32,
                "TWILIO_AUTH_TOKEN": "t",
                "TWILIO_WHATSAPP_FROM": "whatsapp:+123",
                "TWILIO_WHATSAPP_CONTENT_SID": "HX123",
            },
        ):
            send.return_value.status_code = 201
            send.return_value.json.return_value = {"sid": "SM123"}
            data = dict(
                student=self.s.pk, channel="WhatsApp", agree="yes", token=uuid.uuid4()
            )
            self.post("allow", **data)
            self.post("send", **data)
            self.assertEqual(Delivery.objects.get().state, "accepted")
            self.assertEqual(
                send.call_args.kwargs["data"]["To"], "whatsapp:+91" + self.s.phone
            )

    def test_empty_workspace_no_sample_access(self):
        self.assertEqual(self.client.post("/demo/start/").status_code, 404)
        self.assertNotContains(self.client.get("/app/Billing/"), "Simulate")

    @patch.dict(os.environ, {}, clear=True)
    @patch("requests.request")
    def test_provider_disabled(self, call):
        self.post("pay", student=self.s.pk)
        self.assertFalse(Checkout.objects.exists())
        call.assert_not_called()

    @patch.dict(
        os.environ,
        {
            "RZP_PLATFORM_KEY": "rzp_test_key",
            "RZP_PLATFORM_SECRET": "sec",
            "RZP_PLATFORM_WEBHOOK": "wh",
        },
    )
    @patch("requests.request")
    def test_remove_unpaid_checkout_and_protect_active_or_paid(self, call):
        call.return_value.status_code = 200
        call.return_value.json.return_value = {"status": "cancelled"}

        unpaid = Checkout.objects.create(
            org=self.o,
            actor=self.u,
            plan="Basic",
            plan_id="plan_abc",
            amount=499,
            status="created",
            remote="sub_test123",
            url="https://rzp.io/rzp/test",
            reference=uuid.uuid4(),
        )
        paid = Checkout.objects.create(
            org=self.o,
            actor=self.u,
            plan="Basic",
            plan_id="plan_abc",
            amount=499,
            status="active",
            remote="sub_active123",
            reference=uuid.uuid4(),
        )

        # Billing page shows Remove only for unpaid checkout
        page = self.client.get("/app/Billing/")
        self.assertContains(page, "remove_checkout")

        # Cannot remove active/paid checkout
        self.post("remove_checkout", checkout=paid.pk)
        self.assertTrue(Checkout.objects.filter(pk=paid.pk).exists())

        # Can remove unpaid checkout (cancels remote Razorpay sub first)
        self.post("remove_checkout", checkout=unpaid.pk)
        self.assertFalse(Checkout.objects.filter(pk=unpaid.pk).exists())
        call.assert_called_once()
        self.assertIn("subscriptions/sub_test123/cancel", call.call_args.args[1])

        # Non-owner blocked (404)
        other_user = User.objects.create_user("bill_parent", password="StrongPassword123!")
        Member.objects.create(org=self.o, user=other_user, role="Parent", child=self.s)
        cp = Client()
        cp.force_login(other_user)
        rem = Checkout.objects.create(
            org=self.o,
            actor=self.u,
            plan="Basic",
            amount=499,
            status="cancelled",
            reference=uuid.uuid4(),
        )
        self.assertEqual(
            cp.post("/billing/action/", {"op": "remove_checkout", "checkout": rem.pk}).status_code,
            404,
        )
        self.assertTrue(Checkout.objects.filter(pk=rem.pk).exists())
        self.post("remove_checkout", checkout=rem.pk)
        self.assertFalse(Checkout.objects.filter(pk=rem.pk).exists())
