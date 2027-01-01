"""Seed one local showcase institute ('EduPilot Demo Academy') covering every feature.

Never runs in production (PRODUCTION=1) and never modifies existing institutes.
Usage:
    python backend/manage.py seed_example
"""

import struct
import uuid
import zlib
from datetime import date, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone as tz

from core import operations
from core.models import (
    AIDraft,
    Announcement,
    Answer,
    Assignment,
    Attendance,
    Batch,
    Consent,
    Delivery,
    Enquiry,
    Event,
    Exam,
    ExamResult,
    Holiday,
    Installment,
    Institute,
    Lesson,
    Member,
    Payment,
    Question,
    ScheduleSlot,
    Student,
    Submission,
)


def _tiny_pdf(title_text):
    safe = title_text.encode("latin-1", "replace").replace(b"(", b"").replace(b")", b"")
    body = (
        b"BT /F1 16 Tf 50 740 Td (" + safe + b") Tj "
        b"0 -28 Td /F1 11 Tf (EduPilot AI sample downloadable PDF attachment.) Tj ET"
    )
    objs = [
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n",
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n",
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>endobj\n",
        b"4 0 obj<< /Length " + str(len(body)).encode() + b" >>stream\n" + body + b"\nendstream endobj\n",
        b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(
        f"trailer<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


def _tiny_png(r=20, g=102, b=79, size=128):
    def chunk(ctype, data):
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + ctype + data + struct.pack("!I", crc)

    raw = bytearray()
    for y in range(size):
        raw.append(0)
        for x in range(size):
            # Subtle diagonal mint-to-emerald gradient with soft center diamond badge
            t = (x + y) / (2 * size)
            dx, dy = abs(x - size / 2), abs(y - size / 2)
            if dx + dy < size * 0.24:
                raw.extend((201, 250, 137))
            else:
                raw.extend((int(r + t * 28), int(g + t * 44), int(b + t * 25)))
    ihdr = struct.pack("!IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


class Command(BaseCommand):
    help = "Create one local example institute showcasing every EduPilot AI feature."

    def handle(self, *args, **options):
        if settings.PROD:
            raise CommandError("seed_example is disabled when PRODUCTION=1.")

        org_name = "EduPilot Demo Academy"
        if Institute.objects.filter(name=org_name).exists():
            self.stdout.write(
                self.style.WARNING(f"'{org_name}' already exists — skipping duplicate seed.")
            )
            return

        demo_pw = "DemoPass@123"
        today = tz.localdate()

        with transaction.atomic():
            org = Institute.objects.create(name=org_name, plan="Trial", enabled=True)

            owner = User.objects.create_user(
                "demo_owner", email="demo.owner@edupilot.local", password=demo_pw
            )
            Member.objects.create(org=org, user=owner, role="Owner", email_verified=True)

            teacher_u = User.objects.create_user(
                "demo_teacher", email="demo.teacher@edupilot.local", password=demo_pw
            )
            teacher_m = Member.objects.create(org=org, user=teacher_u, role="Teacher")

            inactive_u = User.objects.create_user(
                "demo_inactive", password=demo_pw, is_active=False
            )
            Member.objects.create(org=org, user=inactive_u, role="Teacher")

            # Batches
            b_jee = Batch.objects.create(
                org=org,
                name="JEE Physics & Maths",
                schedule="Mon-Sat, 08:00-10:00 AM",
                teacher=teacher_m,
            )
            b_neet = Batch.objects.create(
                org=org,
                name="NEET Biology",
                schedule="Mon-Sat, 04:00-06:00 PM",
                teacher=None,
            )

            # Weekly Timetable Slots
            ScheduleSlot.objects.create(
                org=org, batch=b_jee, day=0, start_time=time(8, 0), end_time=time(10, 0), room="101"
            )
            ScheduleSlot.objects.create(
                org=org, batch=b_jee, day=2, start_time=time(8, 0), end_time=time(10, 0), room="101"
            )
            ScheduleSlot.objects.create(
                org=org, batch=b_jee, day=4, start_time=time(8, 0), end_time=time(10, 0), room="101"
            )
            ScheduleSlot.objects.create(
                org=org, batch=b_neet, day=1, start_time=time(16, 0), end_time=time(18, 0), room="102"
            )

            # Holidays
            Holiday.objects.create(org=org, day=today - timedelta(days=10), title="Foundation Day Break")
            Holiday.objects.create(org=org, day=today + timedelta(days=14), title="Mid-Term Prep Holiday")

            # Students (3 active + 1 archived)
            aditi = Student.objects.create(
                batch=b_jee,
                name="Aditi Sharma",
                phone="9876501001",
                parent_name="Rajesh Sharma",
                alt_phone="9876501099",
                school_class="Class 12 · DPS",
                address="Civil Lines, Jaipur",
                fee=25000,
                discount=3000,
            )
            aditi.photo.save("aditi-avatar.png", ContentFile(_tiny_png()), save=True)
            kabir = Student.objects.create(
                batch=b_jee,
                name="Kabir Verma",
                phone="9876501002",
                parent_name="Vikram Verma",
                school_class="Class 11 · KV",
                address="Vaishali Nagar, Jaipur",
                fee=20000,
            )
            meera = Student.objects.create(
                batch=b_neet,
                name="Meera Patel",
                phone="9876501003",
                parent_name="Suresh Patel",
                school_class="Class 12 · St. Xavier",
                fee=24000,
            )
            rohan_arch = Student.objects.create(
                batch=b_jee,
                name="Rohan Das",
                phone="9876501004",
                parent_name="Anil Das",
                school_class="Class 12",
                fee=18000,
                archived=True,
            )

            # Backdate admission so 7-day attendance bars show full history
            Student.objects.filter(pk__in=[aditi.pk, kabir.pk, meera.pk, rohan_arch.pk]).update(
                admitted=today - timedelta(days=30)
            )

            # Student & Parent logins linked to Aditi Sharma
            student_u = User.objects.create_user(
                "demo_student", email="demo.student@edupilot.local", password=demo_pw
            )
            Member.objects.create(org=org, user=student_u, role="Student", child=aditi)

            parent_u = User.objects.create_user(
                "demo_parent", email="demo.parent@edupilot.local", password=demo_pw
            )
            Member.objects.create(org=org, user=parent_u, role="Parent", child=aditi)

            # Installments (Paid, Upcoming, AND Overdue!)
            Installment.objects.create(
                student=aditi, title="Term 1 Tuition", amount=10000, due_date=today - timedelta(days=20)
            )
            Installment.objects.create(
                student=aditi, title="Term 2 Tuition", amount=12000, due_date=today + timedelta(days=15)
            )
            Installment.objects.create(
                student=kabir, title="Admission Deposit", amount=6000, due_date=today - timedelta(days=25)
            )
            Installment.objects.create(
                student=kabir, title="Quarter 2 Fee", amount=7000, due_date=today - timedelta(days=12)
            )

            # Payments (UPI, Cash, Bank, + 1 Voided receipt for audit showcase)
            Payment.objects.create(
                student=aditi, amount=10000, method="UPI", token=uuid.uuid4(), by=owner
            )
            Payment.objects.create(
                student=kabir, amount=6000, method="Cash", token=uuid.uuid4(), by=owner
            )
            Payment.objects.create(
                student=meera, amount=14000, method="Bank", token=uuid.uuid4(), by=owner
            )
            Payment.objects.create(
                student=meera,
                amount=2000,
                method="Cash",
                token=uuid.uuid4(),
                by=owner,
                voided=True,
                void_reason="Duplicate cash entry corrected",
                voided_by=owner,
                voided_at=tz.now(),
            )

            # 7-day Attendance History (Kabir marked Absent today!)
            for i in range(7):
                day = today - timedelta(days=i)
                Attendance.objects.create(student=aditi, day=day, present=True)
                Attendance.objects.create(
                    student=kabir, day=day, present=(False if i in (0, 3) else True)
                )
                Attendance.objects.create(
                    student=meera, day=day, present=(False if i == 4 else True)
                )

            # Classroom: Notices (All Batches + NEET-only to verify Teacher isolation)
            Announcement.objects.create(
                org=org,
                batch=None,
                title="Monthly Mock Test This Friday",
                body="All students must carry their Student ID Card and report 15 minutes early.",
                pinned=True,
                by=owner,
            )
            Announcement.objects.create(
                org=org,
                batch=b_neet,
                title="Biology Lab Coat Required",
                body="Bring your lab coat for Saturday's microscopy practical.",
                pinned=False,
                by=owner,
            )

            # Classroom: PDF Lesson + Video Link
            lesson_pdf = Lesson.objects.create(
                batch=b_jee,
                title="Electrostatics — Gauss Law & Flux",
                notes="Key summary:\n1. Electric flux equals integral of E·dA.\n2. Total flux through a closed surface is q_enclosed / ε₀.\n3. Review symmetry cases before Friday's test.",
                link="https://www.khanacademy.org/science/physics",
            )
            lesson_pdf.attachment.save(
                "gauss-law-notes.pdf",
                ContentFile(_tiny_pdf("Electrostatics - Gauss Law Notes")),
                save=True,
            )
            Lesson.objects.create(
                batch=b_neet,
                title="Cell Division — Mitosis Stages",
                notes="Prophase, Metaphase, Anaphase, Telophase — focus on spindle attachment and chromosome count.",
            )

            # Homework Assignment + Graded Student Submission
            hw = Assignment.objects.create(
                batch=b_jee,
                title="DPP #1: Ohm's Law & Circuits",
                instructions="Solve questions 1 to 10 neatly in your notebook and upload a PDF/image or summary note.",
                due_date=today + timedelta(days=4),
                by=teacher_m.user,
            )
            hw.attachment.save(
                "dpp-1-circuits.pdf",
                ContentFile(_tiny_pdf("DPP 1 - Ohm Law and Circuits")),
                save=True,
            )
            Submission.objects.create(
                assignment=hw,
                student=aditi,
                note="Solved all 10 problems; Q8 doubt checked after class.",
                grade="9/10",
                feedback="Clean derivations. Great speed!",
            )

            # Practice MCQs + Answers (for Topic Accuracy table)
            q1 = Question.objects.create(
                batch=b_jee,
                topic="Current Electricity",
                prompt="A 12 V battery is connected across a 4 Ω resistor. What current flows?",
                a="2 A",
                b="3 A",
                c="4 A",
                d="6 A",
                key="B",
            )
            q2 = Question.objects.create(
                batch=b_jee,
                topic="Current Electricity",
                prompt="What is the SI unit of electrical resistance?",
                a="Volt",
                b="Watt",
                c="Ohm",
                d="Ampere",
                key="C",
            )
            q3 = Question.objects.create(
                batch=b_jee,
                topic="Calculus",
                prompt="What is the derivative of x² with respect to x?",
                a="x",
                b="2x",
                c="x²",
                d="2",
                key="B",
            )
            Question.objects.create(
                batch=b_jee,
                topic="Calculus",
                prompt="What is the integral of 2x dx?",
                a="x² + C",
                b="2x² + C",
                c="x + C",
                d="2 + C",
                key="A",
            )
            Answer.objects.create(student=aditi, question=q1, choice="B")  # correct
            Answer.objects.create(student=aditi, question=q2, choice="C")  # correct
            Answer.objects.create(student=aditi, question=q3, choice="A")  # wrong (shows weakness!)

            # Exams: 1 Offline with Marks & Ranking + 1 Timed Online MCQ Exam
            offline_exam = Exam.objects.create(
                org=org,
                batch=b_jee,
                title="Mid-Term Physics Exam",
                kind="Offline",
                subject="Physics",
                exam_date=today - timedelta(days=5),
                total_marks=100,
                duration_minutes=60,
                published=True,
            )
            ExamResult.objects.create(
                exam=offline_exam, student=aditi, marks=Decimal("91.00"), remarks="Rank #1 — Excellent"
            )
            ExamResult.objects.create(
                exam=offline_exam, student=kabir, marks=Decimal("78.00"), remarks="Good effort"
            )

            online_exam = Exam.objects.create(
                org=org,
                batch=b_jee,
                title="Quick Current Electricity Quiz",
                kind="Online",
                subject="Physics",
                exam_date=today,
                total_marks=20,
                duration_minutes=15,
                published=True,
            )
            online_exam.questions.add(q1, q2)

            # Enquiries / Admissions CRM
            Enquiry.objects.create(
                org=org,
                name="Ananya Gupta",
                phone="9876502001",
                parent_name="Manoj Gupta",
                interested_batch=b_jee,
                source="Walk-in",
                status="New",
                follow_up_date=today + timedelta(days=2),
                notes="Interested in morning JEE batch.",
                by=owner,
            )
            Enquiry.objects.create(
                org=org,
                name="Vikash Yadav",
                phone="9876502002",
                parent_name="Harish Yadav",
                interested_batch=b_neet,
                source="Phone call",
                status="Follow-up",
                follow_up_date=today + timedelta(days=1),
                notes="Requested fee installment brochure.",
                by=owner,
            )
            Enquiry.objects.create(
                org=org,
                name="Aditi Sharma",
                phone="9876501001",
                parent_name="Rajesh Sharma",
                interested_batch=b_jee,
                source="Referral",
                status="Converted",
                converted_student=aditi,
                by=owner,
            )

            # AI Studio Saved Drafts (Staff English MCQs + Staff Hindi Plan + Student Doubt)
            mcq_notes = (
                "Electric current measures the flow of charge. "
                "Voltage is measured in volts. "
                "Resistance is measured in ohms. "
                "Power is measured in watts. "
                "Conductors allow electric charges to move."
            )
            AIDraft.objects.create(
                org=org,
                batch=b_jee,
                by=teacher_u,
                task="Draft 5 MCQs with answers",
                language="English",
                source_text=mcq_notes,
                output=operations.local_study(mcq_notes, "Draft 5 MCQs with answers", "English"),
                status="done",
            )
            AIDraft.objects.create(
                org=org,
                batch=b_jee,
                by=owner,
                task="Create a 7-day study plan",
                language="Hindi",
                source_text="विद्युत धारा, ओम का नियम और विद्युत शक्ति दोहराएँ।",
                output=operations.local_study(
                    "विद्युत धारा, ओम का नियम और विद्युत शक्ति दोहराएँ।",
                    "Create a 7-day study plan",
                    "Hindi",
                ),
                status="done",
            )
            AIDraft.objects.create(
                org=org,
                batch=b_jee,
                by=student_u,
                task="Explain a doubt",
                language="Hindi",
                source_text="ओम का नियम क्या होता है?",
                output=operations.local_study(
                    "ओम का नियम क्या होता है?", "Explain a doubt", "Hindi"
                ),
                status="done",
            )

            # Consent Logs & Sample Reminder Delivery History (local display only, no API calls)
            Consent.objects.create(
                student=aditi, channel="SMS", allowed=True, actor=owner, phone=aditi.phone
            )
            Consent.objects.create(
                student=kabir, channel="WhatsApp", allowed=True, actor=owner, phone=kabir.phone
            )
            Consent.objects.create(
                student=meera, channel="SMS", allowed=False, actor=owner, phone=meera.phone
            )
            Delivery.objects.create(
                student=aditi,
                channel="SMS",
                kind="fee",
                actor=owner,
                remote="SMDEMO001",
                state="delivered",
                token=uuid.uuid4(),
            )
            Delivery.objects.create(
                student=kabir,
                channel="WhatsApp",
                kind="absent",
                actor=owner,
                remote="SMDEMO002",
                state="sent",
                token=uuid.uuid4(),
            )
            Delivery.objects.create(
                student=kabir,
                channel="SMS",
                kind="fee",
                actor=owner,
                remote="SMDEMO003",
                state="failed",
                token=uuid.uuid4(),
            )

            # Activity Audit Log Events
            for label in [
                "Manual receipt #1 (UPI ₹10,000)",
                "Receipt voided (duplicate cash corrected)",
                "PDF notes uploaded • Electrostatics",
                "Mid-Term Physics marks published",
                "SMS fee reminder • delivered",
                "Enquiry converted → Aditi Sharma",
            ]:
                Event.objects.create(org=org, actor=owner, label=label)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded '{org_name}' (ID #{org.pk}) with sample data across every feature! Password: {demo_pw}"
            )
        )
