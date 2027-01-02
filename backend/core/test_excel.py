import io
import zipfile
from datetime import timedelta
from xml.etree import ElementTree as ET

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.utils import timezone as tz

from .excel_export import XLSX_MIME
from .models import (
    Announcement,
    Assignment,
    Attendance,
    Batch,
    Enquiry,
    Holiday,
    Institute,
    Lesson,
    Member,
    Payment,
    ScheduleSlot,
    Student,
)


def _read_xlsx_sheets(content):
    """Parse an .xlsx response body strictly as a valid OOXML ZIP and return {sheet_name: text}."""
    with zipfile.ZipFile(io.BytesIO(content), "r") as zf:
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "xl/workbook.xml" in names
        assert "xl/styles.xml" in names
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        ET.fromstring(zf.read("xl/styles.xml"))
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        out = {}
        for idx, sh in enumerate(wb.findall(".//m:sheet", ns), start=1):
            raw = zf.read(f"xl/worksheets/sheet{idx}.xml")
            ET.fromstring(raw)  # Must be well-formed XML
            out[sh.attrib["name"]] = raw.decode("utf-8")
        return out


class ExcelExportAndAttendanceGraphTests(TestCase):
    def setUp(self):
        today = tz.localdate()
        self.org = Institute.objects.create(name="Excel Academy")
        self.owner = User.objects.create_user("xl_owner", password="StrongPassword123!")
        self.teacher = User.objects.create_user("xl_teacher", password="StrongPassword123!")
        self.student_u = User.objects.create_user("xl_student", password="StrongPassword123!")
        Member.objects.create(org=self.org, user=self.owner, role="Owner")
        self.t_m = Member.objects.create(org=self.org, user=self.teacher, role="Teacher")
        self.batch = Batch.objects.create(
            org=self.org, name="Maths Batch A", schedule="9 AM", teacher=self.t_m
        )
        self.stu = Student.objects.create(
            batch=self.batch, name="=SUM(1,2) Aarav", phone="9876543210", fee=10000, discount=1000
        )
        Member.objects.create(org=self.org, user=self.student_u, role="Student", child=self.stu)
        Payment.objects.create(
            student=self.stu, amount=4000, method="UPI", by=self.owner,
            token="22222222-2222-2222-2222-222222222222",
        )
        Attendance.objects.create(student=self.stu, day=today, present=True)
        Attendance.objects.create(
            student=self.stu, day=today - timedelta(days=1), present=False
        )
        ScheduleSlot.objects.create(
            org=self.org, batch=self.batch, day=0, start_time="09:00", end_time="10:30", room="R1"
        )
        Holiday.objects.create(org=self.org, day=today + timedelta(days=10), title="Test Holiday")
        Enquiry.objects.create(
            org=self.org, name="Lead Ravi", phone="9988776655", interested_batch=self.batch, by=self.owner
        )
        Lesson.objects.create(batch=self.batch, title="Algebra Notes", notes="Quadratic formulas")
        Announcement.objects.create(org=self.org, batch=self.batch, title="Exam Notice", body="Bring pen", by=self.owner)
        Assignment.objects.create(
            batch=self.batch, title="HW 1", instructions="Solve Q1-5", due_date=today + timedelta(days=3), by=self.owner
        )

        # Other institute data that must NEVER leak
        other_org = Institute.objects.create(name="Secret Other Org")
        other_batch = Batch.objects.create(org=other_org, name="Other Batch", schedule="5 PM")
        Student.objects.create(batch=other_batch, name="SECRET_STUDENT_999", phone="9111111111", fee=5000)

        self.c_owner = Client()
        self.c_owner.force_login(self.owner)
        self.c_teacher = Client()
        self.c_teacher.force_login(self.teacher)
        self.c_student = Client()
        self.c_student.force_login(self.student_u)

    def test_all_8_excel_exports_valid_sanitized_and_isolated(self):
        expected = {
            "overview": ("Overview Summary", "Excel Academy"),
            "students": ("Students", "'=SUM(1,2) Aarav"),
            "batches": ("Batches", "Maths Batch A"),
            "enquiries": ("Enquiries", "Lead Ravi"),
            "attendance": ("Student Summary (30d)", "50"),
            "fees": ("Payments", "UPI"),
            "billing": ("Plan &amp; Capacity".replace("&amp;", "&"), "Trial"),
            "classroom": ("Lessons", "Algebra Notes"),
        }
        for mod, (sheet_key, expected_text) in expected.items():
            res = self.c_owner.get(f"/export/excel/{mod}/")
            self.assertEqual(res.status_code, 200, mod)
            self.assertEqual(res["Content-Type"], XLSX_MIME)
            self.assertIn(f"edupilot-{mod}-", res["Content-Disposition"])
            sheets = _read_xlsx_sheets(res.content)
            self.assertIn(sheet_key, sheets, mod)
            joined = "\n".join(sheets.values())
            self.assertIn(expected_text, joined, mod)
            self.assertNotIn("SECRET_STUDENT_999", joined, mod)
            self.assertNotIn("Secret Other Org", joined, mod)

    def test_excel_role_permissions(self):
        for owner_only in ("enquiries", "fees", "billing"):
            self.assertEqual(self.c_teacher.get(f"/export/excel/{owner_only}/").status_code, 404)
            self.assertEqual(self.c_student.get(f"/export/excel/{owner_only}/").status_code, 404)
        for staff_only in ("overview", "students", "batches"):
            self.assertEqual(self.c_teacher.get(f"/export/excel/{staff_only}/").status_code, 200)
            self.assertEqual(self.c_student.get(f"/export/excel/{staff_only}/").status_code, 404)
        # Student can export own attendance & classroom
        self.assertEqual(self.c_student.get("/export/excel/attendance/").status_code, 200)
        self.assertEqual(self.c_student.get("/export/excel/classroom/").status_code, 200)
        self.assertEqual(self.c_owner.get("/export/excel/unknown/").status_code, 404)

    def test_attendance_page_renders_graphs_and_all_pages_show_export_button(self):
        att = self.c_owner.get("/app/Attendance/")
        self.assertEqual(att.status_code, 200)
        self.assertContains(att, "Attendance Graph")
        self.assertContains(att, "7-Day Present vs Absent")
        self.assertContains(att, "Student-Wise Attendance (Last 30 Days)")
        self.assertContains(att, "1P · 1A · 50%")
        self.assertContains(att, "/export/excel/attendance/")

        for page_path, export_path in [
            ("/app/Overview/", "/export/excel/overview/"),
            ("/app/Students/", "/export/excel/students/"),
            ("/app/Batches/", "/export/excel/batches/"),
            ("/app/Enquiries/", "/export/excel/enquiries/"),
            ("/app/Fees/", "/export/excel/fees/"),
            ("/app/Billing/", "/export/excel/billing/"),
            ("/app/Classroom/", "/export/excel/classroom/"),
        ]:
            res = self.c_owner.get(page_path)
            self.assertEqual(res.status_code, 200, page_path)
            self.assertContains(res, export_path)
