import io
import os
import tempfile
import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone as tz

from . import gateway, operations
from .models import (
    AIDraft,
    Announcement,
    Assignment,
    Batch,
    Consent,
    Delivery,
    Enquiry,
    Exam,
    ExamResult,
    Holiday,
    Institute,
    Installment,
    Lesson,
    Member,
    Payment,
    Question,
    ScheduleSlot,
    Student,
    Submission,
)


class CoreCoachingFeatureTests(TestCase):
    def setUp(self):
        self.org = Institute.objects.create(name="Apex")
        self.owner = User.objects.create_user("owner", password="StrongPassword123!")
        self.owner_m = Member.objects.create(org=self.org, user=self.owner, role="Owner")
        self.batch = Batch.objects.create(org=self.org, name="JEE", schedule="8 AM")
        self.student = Student.objects.create(
            batch=self.batch, name="Aarav", phone="9876543210", fee=10000
        )

        self.other_org = Institute.objects.create(name="Other")
        self.other_user = User.objects.create_user("other", password="StrongPassword123!")
        Member.objects.create(org=self.other_org, user=self.other_user, role="Owner")
        self.other_batch = Batch.objects.create(org=self.other_org, name="NEET", schedule="9 AM")
        self.other_student = Student.objects.create(
            batch=self.other_batch, name="Outsider", phone="9123456789", fee=5000
        )

        self.client.force_login(self.owner)

    def _student_user(self):
        u = User.objects.create_user("stud1", password="StrongPassword123!")
        Member.objects.create(org=self.org, user=u, role="Student", child=self.student)
        return u

    def _teacher_user(self):
        u = User.objects.create_user("teach1", password="StrongPassword123!")
        m = Member.objects.create(org=self.org, user=u, role="Teacher")
        self.batch.teacher = m
        self.batch.save()
        return u, m

    def test_student_edit_discount_archive_restore_and_installments(self):
        res = self.client.post(
            f"/student/{self.student.pk}/edit/",
            dict(
                op="save",
                batch=self.batch.pk,
                name="Aarav Sharma",
                phone="9876543211",
                parent_name="Rajesh",
                fee=10000,
                discount=2000,
            ),
        )
        self.assertRedirects(res, f"/student/{self.student.pk}/")
        self.student.refresh_from_db()
        self.assertEqual(self.student.net_fee(), 8000)
        self.assertEqual(gateway.balance(self.student), 8000)

        p = Payment.objects.create(
            student=self.student, amount=5000, method="UPI", token=uuid.uuid4(), by=self.owner
        )
        self.assertTrue(p.invoice_no.startswith(f"INV-{self.org.pk}-"))

        # Cannot reduce net fee below collected payment
        bad = self.client.post(
            f"/student/{self.student.pk}/edit/",
            dict(
                op="save",
                batch=self.batch.pk,
                name="Aarav Sharma",
                phone="9876543211",
                fee=4000,
                discount=0,
            ),
        )
        self.assertContains(bad, "cannot be less than already collected")

        # Installment schedule + detail page
        self.client.post(
            f"/student/{self.student.pk}/",
            dict(op="add_installment", title="Term 1", amount=4000, due_date="2026-12-01"),
        )
        self.assertEqual(Installment.objects.count(), 1)
        detail = self.client.get(f"/student/{self.student.pk}/")
        self.assertContains(detail, "Term 1")
        self.assertContains(detail, "Paid")

        # Archive keeps receipt, cannot hard-delete
        self.client.post(f"/student/{self.student.pk}/edit/", dict(op="archive"))
        self.student.refresh_from_db()
        self.assertTrue(self.student.archived)
        active_page = self.client.get("/app/Students/")
        self.assertContains(active_page, "No students found.")
        self.assertContains(self.client.get("/app/Students/?archived=1"), "Aarav Sharma")
        self.assertNotContains(self.client.get("/app/Students/"), "Aarav Sharma")
        self.client.post(f"/student/{self.student.pk}/edit/", dict(op="delete"))
        self.assertTrue(Student.objects.filter(pk=self.student.pk).exists())
        self.client.post(f"/student/{self.student.pk}/edit/", dict(op="restore"))
        self.student.refresh_from_db()
        self.assertFalse(self.student.archived)

    def test_payment_void_defaulters_monthly_and_csv_safe(self):
        self.student.name = "=SUM(A1)"
        self.student.save()
        p = Payment.objects.create(
            student=self.student, amount=3000, method="Cash", token=uuid.uuid4(), by=self.owner
        )
        self.assertEqual(gateway.balance(self.student), 7000)

        # CSV export neutralizes leading '='
        csv_res = self.client.get("/export/")
        self.assertContains(csv_res, "'=SUM(A1)")
        self.assertContains(csv_res, p.invoice_no)

        # Void receipt restores balance and shows VOIDED badge
        self.client.post(f"/receipt/{p.pk}/void/", dict(reason="Duplicate cash entry"))
        p.refresh_from_db()
        self.assertTrue(p.voided)
        self.assertEqual(gateway.balance(self.student), 10000)
        self.assertContains(self.client.get(f"/receipt/{p.pk}/"), "VOIDED")
        self.assertContains(self.client.get("/app/Fees/?due=1"), "SUM(A1)")

    def test_batch_edit_delete_timetable_and_holidays(self):
        _, tm = self._teacher_user()
        self.client.post(
            f"/batch/{self.batch.pk}/edit/",
            dict(name="JEE Main", schedule="7-9 AM", teacher=tm.pk),
        )
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.name, "JEE Main")

        # Cannot delete batch with students
        self.client.post(f"/batch/{self.batch.pk}/edit/", dict(op="delete"))
        self.assertTrue(Batch.objects.filter(pk=self.batch.pk).exists())

        # Empty batch can be deleted
        empty = Batch.objects.create(org=self.org, name="Temp", schedule="1 PM")
        self.client.post(f"/batch/{empty.pk}/edit/", dict(op="delete"))
        self.assertFalse(Batch.objects.filter(pk=empty.pk).exists())

        # Timetable conflict detection
        self.client.post(
            "/schedule/save/",
            dict(batch=self.batch.pk, day=0, start_time="08:00", end_time="09:00", room="101"),
        )
        warn = self.client.post(
            "/schedule/save/",
            dict(batch=self.batch.pk, day=0, start_time="08:30", end_time="09:30", room="101"),
            follow=True,
        )
        self.assertEqual(ScheduleSlot.objects.count(), 2)
        self.assertContains(warn, "overlaps")

        # Holiday banner on attendance
        today = tz.localdate().isoformat()
        self.client.post("/holiday/save/", dict(day=today, title="Diwali Break"))
        self.assertEqual(Holiday.objects.count(), 1)
        self.assertContains(self.client.get("/app/Attendance/"), "Diwali Break")

    def test_account_disable_and_password_reset_scoped(self):
        tu, tm = self._teacher_user()
        self.client.post(f"/account/{tm.pk}/", dict(op="toggle"))
        tu.refresh_from_db()
        self.assertFalse(tu.is_active)
        self.client.post(f"/account/{tm.pk}/", dict(op="toggle"))
        tu.refresh_from_db()
        self.assertTrue(tu.is_active)

        self.client.post(
            f"/account/{tm.pk}/",
            dict(
                new_password1="BrandNewPass99!",
                new_password2="BrandNewPass99!",
            ),
        )
        tu.refresh_from_db()
        self.assertTrue(tu.check_password("BrandNewPass99!"))

        # Cannot manage other tenant's member
        other_m = Member.objects.get(user=self.other_user)
        self.assertEqual(self.client.get(f"/account/{other_m.pk}/").status_code, 404)

    def test_classroom_uploads_notices_assignments_and_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            with override_settings(MEDIA_ROOT=tmp):
                good_pdf = SimpleUploadedFile("notes.pdf", b"%PDF-1.4\nhello", content_type="application/pdf")
                self.client.post(
                    "/app/Classroom/",
                    dict(
                        batch=self.batch.pk,
                        title="Kinematics PDF",
                        notes="Read chapter 1",
                        link="https://example.com/lecture",
                        attachment=good_pdf,
                    ),
                )
                lesson = Lesson.objects.get()
                dl = self.client.get(f"/file/lesson/{lesson.pk}/")
                self.assertEqual(dl.status_code, 200)
                self.assertEqual(dl["X-Content-Type-Options"], "nosniff")
                dl.close()

                # Spoofed PDF rejected
                bad_pdf = SimpleUploadedFile("fake.pdf", b"not-a-pdf", content_type="application/pdf")
                self.client.post(
                    "/app/Classroom/",
                    dict(batch=self.batch.pk, title="Bad", notes="x", attachment=bad_pdf),
                )
                self.assertEqual(Lesson.objects.count(), 1)

                # Cross-tenant download denied
                self.client.force_login(self.other_user)
                self.assertEqual(self.client.get(f"/file/lesson/{lesson.pk}/").status_code, 404)

                # Notice + Assignment + Student submission + Staff grading
                self.client.force_login(self.owner)
                self.client.post(
                    "/app/Classroom/",
                    dict(op="announcement", title="Test Friday", body="Revise Ch 1", pinned="on"),
                )
                self.assertEqual(Announcement.objects.count(), 1)
                self.assertContains(self.client.get("/"), "Test Friday")

                due = (tz.localdate() + timedelta(days=3)).isoformat()
                self.client.post(
                    "/app/Classroom/",
                    dict(
                        op="assignment",
                        batch=self.batch.pk,
                        title="DPP 1",
                        instructions="Solve Q1-Q10",
                        due_date=due,
                    ),
                )
                asg = Assignment.objects.get()
                su = self._student_user()
                self.client.force_login(su)
                self.client.post(f"/assignment/{asg.pk}/", dict(note="Solved all 10"))
                sub = Submission.objects.get()
                self.client.force_login(self.owner)
                self.client.post(
                    f"/assignment/{asg.pk}/",
                    dict(op="grade", sid=sub.pk, grade="9/10", feedback="Great work"),
                )
                sub.refresh_from_db()
                self.assertEqual(sub.grade, "9/10")

    def test_exams_marks_ranking_online_test_and_print_cards(self):
        q = Question.objects.create(
            batch=self.batch, topic="Optics", prompt="Mirror law?", a="i=r", b="i>r", c="i<r", d="0", key="A"
        )
        # Offline exam + marks + print cards
        self.client.post(
            "/app/Exams/",
            dict(
                batch=self.batch.pk,
                title="Midterm Physics",
                subject="Physics",
                kind="Offline",
                exam_date=date.today().isoformat(),
                total_marks=100,
                duration_minutes=60,
                published="on",
            ),
        )
        offline = Exam.objects.get()
        self.client.post(
            f"/exam/{offline.pk}/",
            {"op": "save_marks", f"m_{self.student.pk}": "84", f"r_{self.student.pk}": "Topper"},
        )
        self.assertEqual(ExamResult.objects.get().marks, Decimal("84.00"))
        self.assertContains(self.client.get(f"/student/{self.student.pk}/report/"), "Midterm Physics")
        self.assertContains(self.client.get(f"/student/{self.student.pk}/id-card/"), "STUDENT ID CARD")

        # Online timed test
        online = Exam.objects.create(
            org=self.org,
            batch=self.batch,
            title="Optics Quiz",
            kind="Online",
            exam_date=date.today(),
            total_marks=10,
            duration_minutes=15,
            published=True,
        )
        online.questions.add(q)
        su = self._student_user()
        self.client.force_login(su)
        self.assertContains(self.client.get(f"/exam/{online.pk}/"), "data-countdown")
        self.client.post(f"/exam/{online.pk}/", {f"q_{q.pk}": "A"})
        res = ExamResult.objects.get(exam=online, student=self.student)
        self.assertEqual(res.marks, Decimal("10.00"))

    def test_enquiries_convert_and_csv_bulk_import(self):
        self.client.post(
            "/app/Enquiries/",
            dict(
                name="Diya Verma",
                phone="9988776655",
                parent_name="Suresh",
                interested_batch=self.batch.pk,
                source="Walk-in",
                status="Follow-up",
            ),
        )
        enq = Enquiry.objects.get()
        self.assertContains(self.client.get("/app/Enquiries/?status=Follow-up"), "Diya Verma")
        self.client.post(
            f"/enquiry/{enq.pk}/convert/",
            dict(batch=self.batch.pk, name="Diya Verma", phone="9988776655", fee=12000, discount=0),
        )
        enq.refresh_from_db()
        self.assertEqual(enq.status, "Converted")
        self.assertIsNotNone(enq.converted_student_id)

        # CSV template & import (1 good row, 1 invalid mobile skipped)
        tpl = self.client.get("/students/template/")
        self.assertEqual(tpl.status_code, 200)
        csv_bytes = (
            "batch,name,phone,fee,discount,parent_name,school_class\n"
            "JEE,Rohan,9111222333,9000,500,Father,11th\n"
            "JEE,BadPhone,12345,9000,0,Father,11th\n"
        ).encode("utf-8")
        upload = SimpleUploadedFile("students.csv", csv_bytes, content_type="text/csv")
        res = self.client.post("/students/import/", {"file": upload}, follow=True)
        self.assertContains(res, "Imported 1 student(s), skipped 1.")
        self.assertTrue(Student.objects.filter(name="Rohan", discount=500).exists())

    @override_settings(GEMINI_API_KEY="")
    @patch.dict(os.environ, {"OPENAI_API_KEY": "", "GEMINI_API_KEY": ""})
    def test_ai_drafts_import_mcqs_and_student_doubt_solver(self):
        notes = (
            "Electric current measures the flow of charge. "
            "Voltage is measured in volts. "
            "Resistance is measured in ohms. "
            "Power is measured in watts. "
            "Conductors allow electric charges to move."
        )
        self.client.post(
            "/app/AI%20Studio/",
            dict(
                task="Draft 5 MCQs with answers",
                language="English",
                batch=self.batch.pk,
                topic=notes,
            ),
        )
        draft = AIDraft.objects.get()
        self.client.post(
            f"/ai-draft/{draft.pk}/action/",
            dict(op="import_mcqs", batch=self.batch.pk, topic="Electricity"),
        )
        self.assertGreaterEqual(Question.objects.filter(topic="Electricity").count(), 3)

        # Student sees AI Studio doubt solver only, not staff drafts
        su = self._student_user()
        self.client.force_login(su)
        st_page = self.client.get("/app/AI%20Studio/")
        self.assertEqual(st_page.status_code, 200)
        self.assertNotContains(st_page, "Saved AI history")
        self.assertEqual(
            self.client.post(f"/ai-draft/{draft.pk}/action/", dict(op="delete")).status_code,
            404,
        )

    @patch("requests.post")
    def test_bulk_fee_reminders_and_absent_alert(self, send):
        send.return_value.status_code = 201
        send.return_value.json.return_value = {"sid": "SM999"}
        no_consent = Student.objects.create(
            batch=self.batch, name="NoConsent", phone="9000000009", fee=5000
        )
        Consent.objects.create(
            student=self.student,
            channel="SMS",
            allowed=True,
            actor=self.owner,
            phone=self.student.phone,
        )
        with patch.dict(
            os.environ,
            {
                "TWILIO_ACCOUNT_SID": "AC" + "b" * 32,
                "TWILIO_AUTH_TOKEN": "tok",
                "TWILIO_SMS_FROM": "+15551234",
                "TWILIO_SMS_BODY": "Fee reminder",
            },
        ):
            sent, skipped = operations.bulk_fee_notify(
                self.owner_m, Student.objects.filter(batch=self.batch), "SMS"
            )
            self.assertEqual((sent, skipped), (1, 1))
            # Absent alert is tracked separately under kind="absent"
            self.client.post(
                "/billing/action/",
                dict(
                    op="absent_alert",
                    student=self.student.pk,
                    channel="SMS",
                    day=tz.localdate().isoformat(),
                    agree="yes",
                ),
            )
            self.assertTrue(Delivery.objects.filter(student=self.student, kind="absent").exists())
            self.assertFalse(Delivery.objects.filter(student=no_consent).exists())

    def test_sprint2_edit_views_defaulters_csv_overdue_and_independent_pagination(self):
        # Edit Announcement
        ann = Announcement.objects.create(
            org=self.org, batch=self.batch, title="Old Notice", body="Old", by=self.owner
        )
        self.client.post(
            f"/announcement/{ann.pk}/edit/",
            dict(op="save", batch=self.batch.pk, title="Updated Notice", body="New body"),
        )
        ann.refresh_from_db()
        self.assertEqual(ann.title, "Updated Notice")

        # Edit Assignment
        asg = Assignment.objects.create(
            batch=self.batch,
            title="Old HW",
            instructions="Do Q1",
            due_date=date.today() + timedelta(days=2),
            by=self.owner,
        )
        self.client.post(
            f"/assignment/{asg.pk}/edit/",
            dict(
                op="save",
                batch=self.batch.pk,
                title="Updated HW",
                instructions="Do Q1-Q5",
                due_date=(date.today() + timedelta(days=4)).isoformat(),
            ),
        )
        asg.refresh_from_db()
        self.assertEqual(asg.title, "Updated HW")

        # Edit Exam
        exam = Exam.objects.create(
            org=self.org,
            batch=self.batch,
            title="Old Test",
            kind="Offline",
            exam_date=date.today(),
            total_marks=50,
            duration_minutes=30,
        )
        self.client.post(
            f"/exam/{exam.pk}/edit/",
            dict(
                op="save",
                batch=self.batch.pk,
                title="Updated Test",
                kind="Offline",
                exam_date=date.today().isoformat(),
                total_marks=100,
                duration_minutes=60,
                published="on",
            ),
        )
        exam.refresh_from_db()
        self.assertEqual((exam.title, exam.total_marks), ("Updated Test", 100))

        # Edit Enquiry
        enq = Enquiry.objects.create(
            org=self.org, name="Karan", phone="9988001122", status="New", by=self.owner
        )
        self.client.post(
            f"/enquiry/{enq.pk}/edit/",
            dict(
                op="save",
                name="Karan Mehta",
                phone="9988001122",
                status="Follow-up",
                notes="Call tomorrow",
            ),
        )
        enq.refresh_from_db()
        self.assertEqual((enq.name, enq.status), ("Karan Mehta", "Follow-up"))

        # Overdue installment panel on /app/Fees/ + Defaulters CSV export (formula-safe)
        self.student.name = "=BAD"
        self.student.save()
        Installment.objects.create(
            student=self.student,
            title="June Fee",
            amount=4000,
            due_date=date.today() - timedelta(days=10),
        )
        fees_page = self.client.get("/app/Fees/")
        self.assertContains(fees_page, "Overdue installments")
        self.assertContains(fees_page, "June Fee")

        d_csv = self.client.get("/export/defaulters/")
        self.assertEqual(d_csv.status_code, 200)
        self.assertContains(d_csv, "'=BAD")
        self.assertContains(d_csv, ",1,4000")

        # Cross-tenant checks
        self.client.force_login(self.other_user)
        for url in [
            f"/announcement/{ann.pk}/edit/",
            f"/assignment/{asg.pk}/edit/",
            f"/exam/{exam.pk}/edit/",
            f"/enquiry/{enq.pk}/edit/",
        ]:
            self.assertEqual(self.client.get(url).status_code, 404)

        # Teacher cannot export defaulters
        tu, _ = self._teacher_user()
        self.client.force_login(tu)
        self.assertEqual(self.client.get("/export/defaulters/").status_code, 404)

        # Independent pay_page on Fees
        self.client.force_login(self.owner)
        Payment.objects.bulk_create(
            [
                Payment(
                    student=self.student,
                    amount=10,
                    method="Cash",
                    token=uuid.uuid4(),
                    invoice_no=f"INV-T-{i:04d}",
                    by=self.owner,
                )
                for i in range(26)
            ]
        )
        fp = self.client.get("/app/Fees/?pay_page=2")
        self.assertContains(fp, "pay_page=1")

    @override_settings(GEMINI_API_KEY="")
    @patch.dict(os.environ, {"OPENAI_API_KEY": "", "GEMINI_API_KEY": ""})
    @patch("requests.post")
    def test_sprint3_notice_scoping_doubt_history_instant_mcq_and_bulk_absent(self, send):
        # 1. Teacher notice scoping
        other_batch = Batch.objects.create(org=self.org, name="NEET-Only", schedule="4 PM")
        Announcement.objects.create(
            org=self.org, batch=other_batch, title="Secret NEET Notice", body="X", by=self.owner
        )
        Announcement.objects.create(
            org=self.org, batch=None, title="All Batch Notice", body="Y", by=self.owner
        )
        tu, _ = self._teacher_user()
        self.client.force_login(tu)
        cl = self.client.get("/app/Classroom/")
        self.assertContains(cl, "All Batch Notice")
        self.assertNotContains(cl, "Secret NEET Notice")

        # 2. Instant MCQ import button inside freshly generated card
        gen = self.client.post(
            "/app/AI%20Studio/",
            dict(
                task="Draft 5 MCQs with answers",
                language="English",
                batch=self.batch.pk,
                topic=(
                    "Electric current flows through wires. Voltage drives charge across circuits. "
                    "Resistance opposes electric flow. Power equals voltage times current."
                ),
            ),
        )
        self.assertContains(gen, "Add MCQs to Practice")

        # 3. Student doubt history saved & isolated from staff drafts
        su = self._student_user()
        self.client.force_login(su)
        self.client.post(
            "/app/AI%20Studio/",
            dict(task="Explain a doubt", language="Hindi", topic="What is Ohm's law?"),
        )
        hist = self.client.get("/app/AI%20Studio/")
        self.assertContains(hist, "Your recent doubts")
        self.assertContains(hist, "What is Ohm")
        self.assertNotContains(hist, "Draft 5 MCQs")

        # 4. Bulk absent alerts + delivery log on Billing
        from .models import Attendance

        send.return_value.status_code = 201
        send.return_value.json.return_value = {"sid": "SMABS1"}
        today = tz.localdate()
        Attendance.objects.create(student=self.student, day=today, present=False)
        Consent.objects.create(
            student=self.student,
            channel="SMS",
            allowed=True,
            actor=self.owner,
            phone=self.student.phone,
        )
        self.client.force_login(self.owner)
        with patch.dict(
            os.environ,
            {
                "TWILIO_ACCOUNT_SID": "AC" + "c" * 32,
                "TWILIO_AUTH_TOKEN": "tok",
                "TWILIO_SMS_FROM": "+15551234",
                "TWILIO_SMS_BODY": "Reminder",
            },
        ):
            res = self.client.post(
                "/billing/action/",
                dict(
                    op="bulk_absent_alert",
                    batch=self.batch.pk,
                    day=today.isoformat(),
                    channel="SMS",
                    agree="yes",
                ),
                follow=True,
            )
            self.assertContains(res, "1 sent, 0 skipped")
        self.assertContains(self.client.get("/app/Billing/"), "Recent reminder deliveries")
