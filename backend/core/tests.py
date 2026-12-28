import os
import uuid
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import Client, TestCase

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

    @patch.dict(os.environ, {"OPENAI_API_KEY": ""})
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
