"""Pure-stdlib OOXML (.xlsx) workbook generator, scoped exports for 8 modules,
and shared Attendance visual graph analytics.
"""

import io
import re
import zipfile
from datetime import timedelta
from decimal import Decimal
from xml.sax.saxutils import escape

from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import Http404, HttpResponse
from django.utils import timezone as tz

from . import gateway
from .common import get_scope, safe_csv_cell, total_paid
from .models import (
    Announcement,
    Assignment,
    Attendance,
    Batch,
    Checkout,
    Enquiry,
    Holiday,
    Installment,
    Lesson,
    Payment,
    ScheduleSlot,
    Student,
)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
XML_BAD_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
SHEET_BAD_CHARS = re.compile(r"[:\\/?*\[\]]")


def _clean_text(value):
    s = "" if value is None else str(value)
    s = XML_BAD_CHARS.sub("", s)
    return safe_csv_cell(s)


def _clean_sheet_name(name, fallback, used):
    cleaned = SHEET_BAD_CHARS.sub(" ", (name or fallback)).strip()[:31] or fallback
    candidate = cleaned
    idx = 2
    while candidate.lower() in used:
        suffix = f" {idx}"
        candidate = cleaned[: 31 - len(suffix)] + suffix
        idx += 1
    used.add(candidate.lower())
    return candidate


def _col_letter(index):
    """Convert 1-based column index to Excel column letter (1->A, 27->AA)."""
    out = ""
    n = index
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _cell_xml(col_idx, row_idx, value, style_idx=0):
    ref = f"{_col_letter(col_idx)}{row_idx}"
    if value is None:
        return f'<c r="{ref}" s="{style_idx}" t="inlineStr"><is><t></t></is></c>'
    if isinstance(value, bool):
        text = "Yes" if value else "No"
        return f'<c r="{ref}" s="{style_idx}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        num = float(value) if isinstance(value, Decimal) else value
        if isinstance(num, float) and (num != num or num in (float("inf"), float("-inf"))):
            return f'<c r="{ref}" s="{style_idx}" t="inlineStr"><is><t></t></is></c>'
        return f'<c r="{ref}" s="{style_idx}" t="n"><v>{num}</v></c>'
    text = escape(_clean_text(value))
    return f'<c r="{ref}" s="{style_idx}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _build_sheet_xml(headers, rows):
    col_count = max(len(headers), max((len(r) for r in rows), default=0), 1)
    widths = [max(len(str(h)), 10) for h in headers] + [12] * max(0, col_count - len(headers))
    for row in rows[:200]:
        for i, val in enumerate(row[:col_count]):
            if val is not None:
                widths[i] = max(widths[i], len(str(val)))
    cols_xml = "".join(
        f'<col min="{i}" max="{i}" width="{min(max(w + 3, 10), 48)}" customWidth="1"/>'
        for i, w in enumerate(widths, start=1)
    )
    last_col = _col_letter(col_count)
    last_row = max(len(rows) + 1, 1)

    header_cells = "".join(
        _cell_xml(c, 1, h, style_idx=1) for c, h in enumerate(headers, start=1)
    )
    data_xml = [f'<row r="1" ht="22" customHeight="1">{header_cells}</row>']
    for r_idx, row in enumerate(rows, start=2):
        style_idx = 2 if r_idx % 2 == 1 else 0
        cells = "".join(
            _cell_xml(c, r_idx, val, style_idx=style_idx)
            for c, val in enumerate(row, start=1)
        )
        data_xml.append(f'<row r="{r_idx}">{cells}</row>')

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<dimension ref="A1:{last_col}{last_row}"/>'
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
        f"<cols>{cols_xml}</cols>"
        f"<sheetData>{''.join(data_xml)}</sheetData>"
        f'<autoFilter ref="A1:{last_col}{last_row}"/>'
        "</worksheet>"
    )


def build_xlsx(sheets):
    """Build a valid styled multi-sheet .xlsx workbook purely in stdlib Python.

    `sheets` is a list of `(sheet_name, headers_list, rows_list)` tuples.
    """
    used_names = set()
    normalized = []
    for idx, (name, headers, rows) in enumerate(sheets, start=1):
        safe_name = _clean_sheet_name(name, f"Sheet{idx}", used_names)
        normalized.append((safe_name, list(headers), list(rows)))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        overrides = "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(normalized) + 1)
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            f"{overrides}</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        sheet_tags = "".join(
            f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
            for i, (name, _h, _r) in enumerate(normalized, start=1)
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{sheet_tags}</sheets></workbook>",
        )
        wb_rels = "".join(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(normalized) + 1)
        )
        wb_rels += (
            f'<Relationship Id="rId{len(normalized) + 1}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
            'Target="styles.xml"/>'
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{wb_rels}</Relationships>",
        )
        # Styles: 0=default, 1=emerald header (white bold), 2=zebra tint row
        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="2">'
            '<font><sz val="10"/><name val="Calibri"/><color rgb="FF132823"/></font>'
            '<font><b/><sz val="10"/><name val="Calibri"/><color rgb="FFFFFFFF"/></font>'
            "</fonts>"
            '<fills count="4">'
            '<fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FF14664F"/></patternFill></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FFF2F6F3"/></patternFill></fill>'
            "</fills>"
            '<borders count="2">'
            "<border><left/><right/><top/><bottom/><diagonal/></border>"
            '<border><left style="thin"><color rgb="FFDCE5DF"/></left>'
            '<right style="thin"><color rgb="FFDCE5DF"/></right>'
            '<top style="thin"><color rgb="FFDCE5DF"/></top>'
            '<bottom style="thin"><color rgb="FFDCE5DF"/></bottom><diagonal/></border>'
            "</borders>"
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="3">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/>'
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center"/></xf>'
            '<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1"/>'
            "</cellXfs>"
            "</styleSheet>",
        )
        for i, (_name, headers, rows) in enumerate(normalized, start=1):
            zf.writestr(f"xl/worksheets/sheet{i}.xml", _build_sheet_xml(headers, rows))
    return buf.getvalue()


def xlsx_response(filename, sheets):
    payload = build_xlsx(sheets)
    res = HttpResponse(payload, content_type=XLSX_MIME)
    res["Content-Disposition"] = f'attachment; filename="{filename}"'
    return res


def build_attendance_analytics(attendance_qs, students_qs, day, today, batch=None):
    """Build selected-day split, 7-day stacked bars, and 30-day per-student breakdown."""
    scoped_students = students_qs.select_related("batch")
    scoped_att = attendance_qs
    if batch is not None:
        scoped_students = scoped_students.filter(batch=batch)
        scoped_att = scoped_att.filter(student__batch=batch)

    student_list = list(scoped_students.order_by("name"))
    total_students = len(student_list)

    day_marks = dict(scoped_att.filter(day=day).values_list("student_id", "present"))
    present_today = sum(1 for s in student_list if day_marks.get(s.pk) is True)
    absent_today = sum(1 for s in student_list if day_marks.get(s.pk) is False)
    unmarked_today = max(0, total_students - present_today - absent_today)
    denom = max(total_students, 1)
    day_summary = {
        "day": day,
        "batch": batch,
        "total": total_students,
        "present": present_today,
        "absent": absent_today,
        "unmarked": unmarked_today,
        "present_pct": round(100 * present_today / denom),
        "absent_pct": round(100 * absent_today / denom),
        "unmarked_pct": max(
            0, 100 - round(100 * present_today / denom) - round(100 * absent_today / denom)
        )
        if total_students
        else 100,
    }

    # 7-day Present vs Absent daily chart ending on `today`
    daily_bars = []
    start_7 = today - timedelta(days=6)
    counts_7 = {}
    for sid, dt, present in scoped_att.filter(
        day__gte=start_7, day__lte=today
    ).values_list("student_id", "day", "present"):
        p, a = counts_7.get(dt, (0, 0))
        counts_7[dt] = (p + (1 if present else 0), a + (0 if present else 1))
    max_total_7 = max((p + a for p, a in counts_7.values()), default=0)
    for i in reversed(range(7)):
        dt = today - timedelta(days=i)
        p, a = counts_7.get(dt, (0, 0))
        tot = p + a
        scale = max(max_total_7, 1)
        daily_bars.append(
            {
                "day": dt,
                "present": p,
                "absent": a,
                "total": tot,
                "present_h": round(100 * p / scale) if tot else 0,
                "absent_h": round(100 * a / scale) if tot else 0,
                "rate": round(100 * p / tot) if tot else None,
            }
        )

    # 30-day per-student Present vs Absent breakdown
    start_30 = today - timedelta(days=29)
    per_student = {}
    for sid, present in scoped_att.filter(
        day__gte=start_30, day__lte=today
    ).values_list("student_id", "present"):
        p, a = per_student.get(sid, (0, 0))
        per_student[sid] = (p + (1 if present else 0), a + (0 if present else 1))

    student_bars = []
    for s in student_list:
        p, a = per_student.get(s.pk, (0, 0))
        tot = p + a
        rate = round(100 * p / tot) if tot else None
        mark = day_marks.get(s.pk)
        status = "Present" if mark is True else ("Absent" if mark is False else "Not Marked")
        student_bars.append(
            {
                "id": s.pk,
                "name": s.name,
                "batch": s.batch.name,
                "present": p,
                "absent": a,
                "total": tot,
                "present_pct": round(100 * p / tot) if tot else 0,
                "absent_pct": round(100 * a / tot) if tot else 0,
                "rate": rate,
                "today_status": status,
                "today_mark": mark,
            }
        )
    # Show absent/lowest attendance students first for quick action
    student_bars.sort(
        key=lambda row: (
            0 if row["today_mark"] is False else (1 if row["today_mark"] is None else 2),
            row["rate"] if row["rate"] is not None else 101,
            row["name"].lower(),
        )
    )
    return {
        "day_summary": day_summary,
        "daily_bars": daily_bars,
        "student_bars": student_bars,
    }


def _students_with_balance(students_qs):
    rows = list(students_qs.select_related("batch"))
    # Exclude voided receipts accurately via DB aggregation
    paid_map = dict(
        Payment.objects.filter(student__in=students_qs, voided=False)
        .values("student_id")
        .annotate(total=Sum("amount"))
        .values_list("student_id", "total")
    )
    for s in rows:
        s.paid_amt = paid_map.get(s.pk, 0) or 0
        s.net_amt = s.net_fee()
        s.due_amt = max(0, s.net_amt - s.paid_amt)
    return rows


@login_required
def export_excel(r, module):
    mod = (module or "").strip().lower()
    scope = get_scope(r, include_archived=(mod == "students" and r.GET.get("archived") == "1"))
    if scope is None:
        return HttpResponse("Forbidden", status=403)
    if isinstance(scope, HttpResponse):
        return scope
    org = scope["org"]
    owner = scope["owner"]
    staff = scope["staff"]
    batches = scope["batches"]
    students = scope["students"]
    payments = scope["payments"]
    attendance = scope["attendance"]
    today = tz.localdate()
    stamp = today.strftime("%Y-%m-%d")

    if mod == "overview":
        if not staff:
            raise Http404
        paid = total_paid(payments)
        stu_rows = _students_with_balance(students)
        due = sum(s.due_amt for s in stu_rows)
        att_today = attendance.filter(day=today)
        summary_rows = [
            ["Institute", org.name],
            ["Plan", org.plan],
            ["Report Date", str(today)],
            ["Active Students", len(stu_rows)],
            ["Active Batches", batches.count()],
            ["Present Today", att_today.filter(present=True).count()],
            ["Absent Today", att_today.filter(present=False).count()],
            ["Total Marked Today", att_today.count()],
        ]
        if owner:
            summary_rows.extend(
                [
                    ["Fees Collected (INR)", paid],
                    ["Outstanding Balance (INR)", due],
                    ["Open Enquiries", Enquiry.objects.filter(org=org, status__in=["New", "Follow-up"]).count()],
                ]
            )
        sheets = [
            ("Overview Summary", ["Metric", "Value"], summary_rows),
            (
                "Students",
                ["ID", "Name", "Batch", "Mobile", "Net Fee (INR)", "Paid (INR)", "Balance (INR)"],
                [[s.pk, s.name, s.batch.name, s.phone, s.net_amt, s.paid_amt, s.due_amt] for s in stu_rows],
            ),
            (
                "Recent Attendance",
                ["Date", "Student", "Batch", "Status"],
                [
                    [str(a.day), a.student.name, a.student.batch.name, "Present" if a.present else "Absent"]
                    for a in attendance.select_related("student__batch").order_by("-day", "student__name")[:200]
                ],
            ),
        ]
        if owner:
            sheets.append(
                (
                    "Payments",
                    ["Invoice", "Date", "Student", "Batch", "Method", "Amount (INR)", "Status"],
                    [
                        [
                            p.invoice_no or p.pk,
                            p.created.strftime("%Y-%m-%d %H:%M"),
                            p.student.name,
                            p.student.batch.name,
                            p.method,
                            p.amount,
                            "Voided" if p.voided else "Active",
                        ]
                        for p in payments.select_related("student__batch")[:200]
                    ],
                )
            )
        return xlsx_response(f"edupilot-overview-{stamp}.xlsx", sheets)

    if mod == "students":
        if not staff:
            raise Http404
        qs = students if (r.GET.get("archived") != "1" or owner) else students.filter(archived=False)
        if r.GET.get("q"):
            qs = qs.filter(name__icontains=r.GET["q"])
        rows = _students_with_balance(qs)
        sheet_rows = [
            [
                s.pk,
                s.name,
                s.batch.name,
                s.phone,
                s.alt_phone,
                s.parent_name,
                s.school_class,
                s.address,
                s.fee,
                s.discount,
                s.net_amt,
                s.paid_amt,
                s.due_amt,
                "Archived" if s.archived else "Active",
            ]
            for s in rows
        ]
        return xlsx_response(
            f"edupilot-students-{stamp}.xlsx",
            [
                (
                    "Students",
                    [
                        "ID", "Name", "Batch", "Mobile", "Alt Mobile", "Parent",
                        "Class", "Address", "Course Fee", "Discount", "Net Fee",
                        "Paid", "Balance Due", "Status",
                    ],
                    sheet_rows,
                )
            ],
        )

    if mod == "batches":
        if not staff:
            raise Http404
        batch_rows = []
        for b in batches.select_related("teacher__user"):
            active_n = Student.objects.filter(batch=b, archived=False).count()
            arch_n = Student.objects.filter(batch=b, archived=True).count()
            batch_rows.append(
                [b.pk, b.name, b.schedule, str(b.teacher) if b.teacher else "Unassigned", active_n, arch_n]
            )
        slots = ScheduleSlot.objects.filter(org=org, batch__in=batches).select_related("batch")
        slot_rows = [
            [sl.batch.name, sl.get_day_display(), sl.start_time.strftime("%H:%M"), sl.end_time.strftime("%H:%M"), sl.room]
            for sl in slots
        ]
        hol_rows = [[str(h.day), h.title] for h in Holiday.objects.filter(org=org).order_by("day")]
        return xlsx_response(
            f"edupilot-batches-{stamp}.xlsx",
            [
                ("Batches", ["ID", "Batch Name", "Schedule", "Teacher", "Active Students", "Archived Students"], batch_rows),
                ("Timetable", ["Batch", "Day", "Start", "End", "Room"], slot_rows),
                ("Holidays", ["Date", "Holiday Title"], hol_rows),
            ],
        )

    if mod == "enquiries":
        if not owner:
            raise Http404
        qs = Enquiry.objects.filter(org=org).select_related("interested_batch", "converted_student")
        if r.GET.get("status"):
            qs = qs.filter(status=r.GET["status"])
        enq_rows = [
            [
                e.pk,
                e.name,
                e.phone,
                e.parent_name,
                e.source,
                e.interested_batch.name if e.interested_batch else "",
                e.status,
                str(e.follow_up_date) if e.follow_up_date else "",
                e.notes,
                e.converted_student.name if e.converted_student else "",
                e.created.strftime("%Y-%m-%d %H:%M"),
            ]
            for e in qs
        ]
        return xlsx_response(
            f"edupilot-enquiries-{stamp}.xlsx",
            [
                (
                    "Enquiries",
                    [
                        "ID", "Name", "Mobile", "Parent", "Source", "Interested Batch",
                        "Status", "Follow-Up Date", "Notes", "Converted Student", "Created",
                    ],
                    enq_rows,
                )
            ],
        )

    if mod == "attendance":
        selected_batch = None
        if r.GET.get("batch", "").isdigit():
            selected_batch = batches.filter(pk=r.GET["batch"]).first()
        day = today
        if r.GET.get("day"):
            try:
                from datetime import date

                day = min(date.fromisoformat(r.GET["day"]), today)
            except ValueError:
                day = today
        analytics = build_attendance_analytics(
            attendance, students, day=day, today=today, batch=selected_batch
        )
        summary_rows = [
            [
                row["id"],
                row["name"],
                row["batch"],
                row["present"],
                row["absent"],
                row["total"],
                row["rate"] if row["rate"] is not None else "",
                row["today_status"],
            ]
            for row in analytics["student_bars"]
        ]
        log_qs = attendance.select_related("student__batch").order_by("-day", "student__name")
        if selected_batch:
            log_qs = log_qs.filter(student__batch=selected_batch)
        log_rows = [
            [str(a.day), a.student.name, a.student.batch.name, "Present" if a.present else "Absent"]
            for a in log_qs[:1000]
        ]
        return xlsx_response(
            f"edupilot-attendance-{stamp}.xlsx",
            [
                (
                    "Student Summary (30d)",
                    ["Student ID", "Student", "Batch", "Present Days", "Absent Days", "Total Marked", "Attendance %", f"Status ({day})"],
                    summary_rows,
                ),
                ("Daily Log", ["Date", "Student", "Batch", "Status"], log_rows),
            ],
        )

    if mod == "fees":
        if not owner:
            raise Http404
        pay_rows = [
            [
                p.invoice_no or p.pk,
                p.created.strftime("%Y-%m-%d %H:%M"),
                p.student.name,
                p.student.batch.name,
                p.method,
                p.amount,
                "Voided" if p.voided else "Active",
                p.by.username,
            ]
            for p in payments.select_related("student__batch", "by")
        ]
        stu_rows = _students_with_balance(students)
        defaulter_rows = [
            [s.pk, s.name, s.batch.name, s.phone, s.net_amt, s.paid_amt, s.due_amt]
            for s in sorted(stu_rows, key=lambda x: -x.due_amt)
            if s.due_amt > 0
        ]
        inst_rows = []
        paid_map = {s.pk: s.paid_amt for s in stu_rows}
        rem_map = dict(paid_map)
        for inst in (
            Installment.objects.filter(student__in=students)
            .select_related("student__batch")
            .order_by("due_date", "pk")
        ):
            rem = rem_map.get(inst.student_id, 0)
            if rem >= inst.amount:
                status = "Paid"
                rem_map[inst.student_id] = rem - inst.amount
            else:
                status = "Overdue" if inst.due_date < today else "Pending"
                rem_map[inst.student_id] = 0
            inst_rows.append(
                [inst.student.name, inst.student.batch.name, inst.title, inst.amount, str(inst.due_date), status]
            )
        return xlsx_response(
            f"edupilot-fees-{stamp}.xlsx",
            [
                ("Payments", ["Invoice", "Date", "Student", "Batch", "Method", "Amount (INR)", "Status", "Recorded By"], pay_rows),
                ("Defaulters", ["ID", "Student", "Batch", "Mobile", "Net Fee (INR)", "Paid (INR)", "Due (INR)"], defaulter_rows),
                ("Installments", ["Student", "Batch", "Title", "Amount (INR)", "Due Date", "Status"], inst_rows),
            ],
        )

    if mod == "billing":
        if not owner:
            raise Http404
        seat_limit = gateway.capacity(org)
        stu_rows = _students_with_balance(students)
        active_n = len(stu_rows)
        paid = total_paid(payments)
        due = sum(s.due_amt for s in stu_rows)
        summary_rows = [
            ["Institute", org.name],
            ["Institute ID", org.pk],
            ["Plan", org.plan],
            ["Active Students", active_n],
            ["Seat Limit", seat_limit],
            ["Remaining Seats", max(0, seat_limit - active_n)],
            ["Total Fees Collected (INR)", paid],
            ["Total Outstanding (INR)", due],
            ["Report Date", str(today)],
        ]
        checkout_rows = [
            [
                c.pk,
                "Plan" if c.plan else "Fee",
                c.student.name if c.student else "",
                c.plan,
                c.amount,
                c.status,
                c.created.strftime("%Y-%m-%d %H:%M"),
                c.until.strftime("%Y-%m-%d %H:%M") if c.until else "",
            ]
            for c in Checkout.objects.filter(org=org).select_related("student").order_by("-pk")
        ]
        bal_rows = [
            [s.pk, s.name, s.batch.name, s.net_amt, s.paid_amt, s.due_amt]
            for s in sorted(stu_rows, key=lambda x: -x.due_amt)
        ]
        return xlsx_response(
            f"edupilot-billing-{stamp}.xlsx",
            [
                ("Plan & Capacity", ["Metric", "Value"], summary_rows),
                ("Checkouts", ["ID", "Kind", "Student", "Plan", "Amount (INR)", "Status", "Created", "Valid Until"], checkout_rows),
                ("Student Balances", ["ID", "Student", "Batch", "Net Fee (INR)", "Paid (INR)", "Due (INR)"], bal_rows),
            ],
        )

    if mod == "classroom":
        lesson_rows = [
            [l.pk, l.batch.name, l.title, l.link, "Yes" if l.attachment else "No", l.notes]
            for l in Lesson.objects.filter(batch__in=batches).select_related("batch")
        ]
        from django.db.models import Q

        notice_qs = Announcement.objects.filter(org=org).select_related("batch", "by")
        if not owner:
            notice_qs = notice_qs.filter(Q(batch__isnull=True) | Q(batch__in=batches))
        notice_rows = [
            [
                n.pk,
                n.batch.name if n.batch else "All batches",
                n.title,
                n.body,
                "Yes" if n.pinned else "No",
                n.by.username,
                n.created.strftime("%Y-%m-%d %H:%M"),
            ]
            for n in notice_qs
        ]
        asg_rows = [
            [
                a.pk,
                a.batch.name,
                a.title,
                str(a.due_date),
                a.instructions,
                a.submissions.count(),
            ]
            for a in Assignment.objects.filter(batch__in=batches).select_related("batch")
        ]
        return xlsx_response(
            f"edupilot-classroom-{stamp}.xlsx",
            [
                ("Lessons", ["ID", "Batch", "Title", "Link", "Has Attachment", "Notes"], lesson_rows),
                ("Notices", ["ID", "Batch", "Title", "Body", "Pinned", "Posted By", "Created"], notice_rows),
                ("Assignments", ["ID", "Batch", "Title", "Due Date", "Instructions", "Submissions"], asg_rows),
            ],
        )

    raise Http404
