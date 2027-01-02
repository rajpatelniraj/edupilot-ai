import os
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings

from .models import (
    Answer,
    Attendance,
    Batch,
    Institute,
    Member,
    Payment,
    Question,
    Student,
)


class CampusTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Institute.objects.create(name="North")
        cls.users = {}
        for name in ["North", "South"]:
            org = cls.org if name == "North" else Institute.objects.create(name=name)
            u = User.objects.create_user(name)
            Member.objects.create(org=org, user=u, role="Owner")
            batch = Batch.objects.create(org=org, name=name)
            student = Student.objects.create(
                batch=batch, name=name + "Learner", fee=500, phone="9876543210"
            )
            cls.users[name] = (u, batch, student)
        cls.u, cls.b, cls.s = cls.users["North"]
        cls.other, cls.foreign, cls.stranger = cls.users["South"]

    def setUp(self):
        self.client.force_login(self.u)

    def role(self, role):
        u = User.objects.create_user(role)
        m = Member.objects.create(
            user=u, role=role, org=self.org, child=None if role == "Teacher" else self.s
        )
        self.client.force_login(u)
        return m

    def pay(self, student, amount, token=None):
        return self.client.post(
            "/app/Fees/",
            dict(
                student=student.pk,
                amount=amount,
                method="Cash",
                token=token or uuid.uuid4(),
            ),
        )

    def test_pages(self):
        for p in [
            "Overview",
            "Fees",
            "Classroom",
            "Practice",
            "Accounts",
            "Attendance",
            "Students",
            "Batches",
            "AI Studio",
        ]:
            res = self.client.get("/app/" + p + "/")
            self.assertEqual(res.status_code, 200)
            self.assertNotContains(res, "SouthLearner")
        self.assertEqual(
            self.client.get("/app/Overview/").context["nav"],
            [
                "Overview",
                "Batches",
                "Students",
                "Attendance",
                "Fees",
                "Billing",
                "Enquiries",
                "Classroom",
                "Practice",
                "Exams",
                "Accounts",
                "AI Studio",
            ],
        )

    def test_missing_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.u)
        self.assertEqual(c.post("/app/Fees/", {}).status_code, 403)

    def test_cross_tenant(self):
        self.pay(self.stranger, 100)
        self.assertFalse(Payment.objects.exists())
        self.client.post(
            "/app/Students/",
            dict(name="Other", phone="9999999999", fee=90, batch=self.foreign.pk),
        )
        self.assertEqual(Student.objects.count(), 2)
        self.assertEqual(
            self.client.get(
                "/app/Attendance/?batch=" + str(self.foreign.pk)
            ).status_code,
            404,
        )

    def test_receipt(self):
        token = uuid.uuid4()
        res = self.pay(self.s, 300, token)
        self.assertRedirects(
            res, f"/receipt/{Payment.objects.get().pk}/", fetch_redirect_response=False
        )
        self.assertContains(self.client.get(res.url), "₹300")
        self.pay(self.s, 300, token)
        self.pay(self.s, 201)
        self.pay(self.s, -20)
        self.assertEqual(Payment.objects.count(), 1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(res.url).status_code, 404)

    def test_teacher(self):
        t = self.role("Teacher")
        self.assertNotContains(self.client.get("/app/Students/"), "NorthLearner")
        self.b.teacher = t
        self.b.save()
        self.assertContains(self.client.get("/app/Students/"), "NorthLearner")
        for url in ["/app/Fees/", "/export/", "/app/Accounts/"]:
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_roll(self):
        for value in ["yes", "no"]:
            self.client.post("/app/Attendance/", {str(self.s.pk): value})
        self.assertFalse(Attendance.objects.get().present)

    def test_parent(self):
        Student.objects.create(batch=self.b, name="OtherChild", fee=10)
        self.role("Parent")
        self.assertNotContains(self.client.get("/app/Fees/"), "OtherChild")
        self.pay(self.s, 20)
        self.assertFalse(Payment.objects.exists())

    def test_quiz(self):
        self.role("Student")
        q = Question.objects.create(batch=self.b, prompt="2+2", key="A", a="4")
        for answer in ["A", "B"]:
            self.client.post("/app/Practice/", dict(qid=q.pk, choice=answer))
        self.assertEqual(Answer.objects.get().choice, "A")
        self.assertContains(self.client.get("/app/Practice/"), "Correct answer A")

    def test_disabled(self):
        self.org.enabled = False
        self.org.save()
        self.assertEqual(self.client.get("/").status_code, 403)

    def test_landing_page_public_and_authenticated(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "Attendance trend")
        self.assertContains(res, 'href="/?landing=1"')
        # Clicking EduPilot AI logo shows landing page while keeping session active
        landing_auth = self.client.get("/?landing=1")
        self.assertEqual(landing_auth.status_code, 200)
        self.assertContains(landing_auth, "Built for Indian coaching institutes")
        # Clicking Sign in while authenticated redirects right back into dashboard
        back = self.client.get("/login/")
        self.assertRedirects(back, "/")
        anon = Client()
        landing = anon.get("/")
        self.assertEqual(landing.status_code, 200)
        self.assertContains(landing, "Built for Indian coaching institutes")
        self.assertContains(landing, "Professional")
        self.assertContains(landing, "/join/")
        self.assertContains(landing, "og-cover.jpg")
        self.assertContains(landing, "tour/overview.png")
        self.assertContains(landing, "lp-lang-toggle")
        with patch.dict(os.environ, {"ALLOW_SIGNUP": "0"}):
            with self.settings(PROD=True):
                closed = anon.get("/")
                self.assertEqual(closed.status_code, 200)
                self.assertNotContains(closed, "/join/")

    def test_payment_method_razorpay_model_valid_manual_blocked(self):
        p = Payment(
            student=self.s,
            amount=100,
            method="Razorpay",
            token=uuid.uuid4(),
            by=self.u,
        )
        p.full_clean()
        res = self.client.post(
            "/app/Fees/",
            dict(
                student=self.s.pk,
                amount=100,
                method="Razorpay",
                token=uuid.uuid4(),
            ),
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(Payment.objects.exists())

    def test_duplicate_payment_redirects_idempotently(self):
        token = uuid.uuid4()
        first = self.pay(self.s, 150, token)
        second = self.pay(self.s, 150, token)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertRedirects(
            second, first.url, fetch_redirect_response=False
        )

    def test_legal_and_seo_pages(self):
        anon = Client()
        with self.settings(
            SUPPORT_EMAIL="help@example.com",
            SUPPORT_PHONE="+91 90000 00000",
            BUSINESS_ADDRESS="Jaipur, India",
            SITE_URL="https://edupilot.example",
        ):
            for path, text in [
                ("/privacy/", "Privacy Policy"),
                ("/terms/", "Terms of Service"),
                ("/refund-policy/", "Refund &amp; Cancellation Policy"),
                ("/contact/", "help@example.com"),
            ]:
                r = anon.get(path)
                self.assertEqual(r.status_code, 200)
                self.assertContains(r, text)
            robots = anon.get("/robots.txt")
            self.assertEqual(robots.status_code, 200)
            self.assertIn("text/plain", robots["Content-Type"])
            self.assertContains(robots, "https://edupilot.example/sitemap.xml")
            sitemap = anon.get("/sitemap.xml")
            self.assertEqual(sitemap.status_code, 200)
            self.assertIn("application/xml", sitemap["Content-Type"])
            self.assertContains(sitemap, "https://edupilot.example/refund-policy/")

    def test_client_ip_proxy_handling(self):
        from django.test import RequestFactory
        from .views import client_ip

        rf = RequestFactory()
        req = rf.get(
            "/",
            REMOTE_ADDR="10.0.0.1",
            HTTP_X_FORWARDED_FOR="203.0.113.9, 198.51.100.2",
        )
        with self.settings(TRUSTED_PROXY_COUNT=0):
            self.assertEqual(client_ip(req), "10.0.0.1")
        with self.settings(TRUSTED_PROXY_COUNT=1):
            self.assertEqual(client_ip(req), "198.51.100.2")
        with self.settings(TRUSTED_PROXY_COUNT=2):
            self.assertEqual(client_ip(req), "203.0.113.9")

    def test_all_models_registered_in_admin(self):
        from django.contrib import admin
        from . import models as m

        for model in [
            m.Institute,
            m.Member,
            m.Batch,
            m.Student,
            m.Payment,
            m.Attendance,
            m.Lesson,
            m.Question,
            m.Answer,
            m.Hit,
            m.Checkout,
            m.Event,
        ]:
            self.assertIn(model, admin.site._registry)

    def test_styled_success_alert(self):
        res = self.client.post(
            "/app/Batches/",
            dict(name="Physics Evening", schedule="5-6 PM", teacher=""),
            follow=True,
        )
        self.assertContains(res, "alert-success")
        self.assertContains(res, "Saved successfully")

    @override_settings(GEMINI_API_KEY="")
    @patch.dict(os.environ, {"OPENAI_API_KEY": "", "GEMINI_API_KEY": ""})
    def test_ai_off(self):
        self.assertContains(
            self.client.post(
                "/app/AI Studio/",
                dict(task="Explain a doubt", topic="test", language="English"),
            ),
            "AI is off",
        )

    @patch.dict(os.environ, {"OPENAI_API_KEY": "fake"})
    @patch("openai.OpenAI")
    def test_ai_mock(self, provider):
        provider.return_value.chat.completions.create.return_value.choices[
            0
        ].message.content = "Draft result"
        self.assertContains(
            self.client.post(
                "/app/AI Studio/",
                dict(task="Explain a doubt", topic="test", language="English"),
            ),
            "Draft result",
        )

    def test_login_username_or_email_and_no_verified_email_drawer(self):
        self.u.email = "OwnerLogin@Example.com"
        self.u.set_password("StrongPassword123!")
        self.u.save()
        anon = Client()

        page = anon.get("/login/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Username or Email")
        self.assertNotContains(page, "Sign In With Verified Email")

        # Login with username
        res_u = anon.post("/login/", {"username": self.u.username, "password": "StrongPassword123!"})
        self.assertEqual(res_u.status_code, 302)
        anon.logout()

        # Login with email (case-insensitive)
        res_e = anon.post("/login/", {"username": "ownerlogin@example.com", "password": "StrongPassword123!"})
        self.assertEqual(res_e.status_code, 302)
        anon.logout()

        # Wrong password gives neutral error
        res_bad = anon.post("/login/", {"username": "ownerlogin@example.com", "password": "WrongPassword!"})
        self.assertEqual(res_bad.status_code, 200)
        self.assertContains(res_bad, "correct username or email and password")

        # Ambiguous email is not auto-resolved
        User.objects.create_user("dup_user", email="ownerlogin@example.com", password="StrongPassword123!")
        res_amb = anon.post("/login/", {"username": "ownerlogin@example.com", "password": "StrongPassword123!"})
        self.assertEqual(res_amb.status_code, 200)
        self.assertContains(res_amb, "correct username or email and password")
