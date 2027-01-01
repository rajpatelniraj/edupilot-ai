"""Full CRUD for Students/Batches/Accounts, Enquiries CRM, Timetable, Holidays, CSV Import, and AI Drafts."""

import csv
import io
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import gateway, operations
from .common import get_scope, paginate, safe_csv_cell, total_paid
from .forms import (
    PHONE_RE,
    BatchForm,
    CsvImportForm,
    EnquiryForm,
    HolidayForm,
    ScheduleSlotForm,
    StudentForm,
)
from .models import (
    AIDraft,
    Batch,
    Enquiry,
    Event,
    Holiday,
    Institute,
    Member,
    Payment,
    Question,
    ScheduleSlot,
    Student,
)


def _ctx_guard(r, include_archived=False):
    ctx = get_scope(r, include_archived=include_archived)
    if ctx is None:
        return redirect("/admin/"), True
    if isinstance(ctx, HttpResponse):
        return ctx, True
    return ctx, False


@login_required
def edit_student(r, pk):
    ctx, stop = _ctx_guard(r, include_archived=True)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    student = get_object_or_404(ctx["students"], pk=pk)
    if r.method == "POST":
        op = r.POST.get("op", "save")
        if op == "archive":
            student.archived = True
            student.save(update_fields=["archived"])
            Event.objects.create(
                org=ctx["org"], actor=r.user, label=f"Student #{student.pk} archived"
            )
            messages.success(r, f"{student.name} archived. Receipts preserved.")
            return redirect("/app/Students/")
        if op == "restore":
            with transaction.atomic():
                locked = Institute.objects.select_for_update().get(pk=ctx["org"].pk)
                active_count = Student.objects.filter(
                    batch__org=ctx["org"], archived=False
                ).count()
                if active_count >= gateway.capacity(locked):
                    messages.error(r, "Student limit reached. Upgrade plan before restoring.")
                    return redirect("student_detail", pk=student.pk)
                student.archived = False
                student.save(update_fields=["archived"])
            messages.success(r, f"{student.name} restored.")
            return redirect("student_detail", pk=student.pk)
        if op == "delete":
            try:
                student.delete()
                messages.success(r, "Student deleted.")
                return redirect("/app/Students/")
            except ProtectedError:
                messages.error(
                    r, "Cannot delete a student with payment history. Archive instead."
                )
                return redirect("student_detail", pk=student.pk)
    form = StudentForm(r.POST or None, r.FILES or None, instance=student)
    form.fields["batch"].queryset = ctx["batches"]
    if r.method == "POST" and form.is_valid():
        paid = total_paid(Payment.objects.filter(student=student))
        updated_net = max(
            0, form.cleaned_data["fee"] - (form.cleaned_data.get("discount") or 0)
        )
        if updated_net < paid:
            form.add_error(
                "fee",
                f"Net fee (₹{updated_net}) cannot be less than already collected (₹{paid}).",
            )
        else:
            form.save()
            Event.objects.create(
                org=ctx["org"], actor=r.user, label=f"Student #{student.pk} updated"
            )
            messages.success(r, "Student updated")
            return redirect("student_detail", pk=student.pk)
    ctx.update(
        page="Students",
        form=form,
        heading=f"Edit student: {student.name}",
        back=f"/student/{student.pk}/",
        can_delete=True,
    )
    return render(r, "manage_form.html", ctx)


@login_required
def edit_batch(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    batch = get_object_or_404(ctx["batches"], pk=pk)
    if r.method == "POST" and r.POST.get("op") == "delete":
        try:
            batch.delete()
            Event.objects.create(org=ctx["org"], actor=r.user, label=f"Batch #{pk} deleted")
            messages.success(r, "Batch deleted")
            return redirect("/app/Batches/")
        except ProtectedError:
            messages.error(
                r, "Move or archive students before deleting this batch."
            )
            return redirect("edit_batch", pk=pk)
    form = BatchForm(r.POST or None, instance=batch)
    form.fields["teacher"].queryset = Member.objects.filter(
        org=ctx["org"], role="Teacher"
    )
    if r.method == "POST" and form.is_valid():
        try:
            form.save()
            messages.success(r, "Batch updated")
            return redirect("/app/Batches/")
        except IntegrityError:
            form.add_error("name", "A batch with this name already exists.")
    ctx.update(
        page="Batches",
        form=form,
        heading=f"Edit batch: {batch.name}",
        back="/app/Batches/",
        can_delete=True,
    )
    return render(r, "manage_form.html", ctx)


@login_required
def manage_account(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    member = get_object_or_404(
        Member.objects.select_related("user"), org=ctx["org"], pk=pk
    )
    if member.user.is_superuser:
        raise Http404
    if r.method == "POST" and r.POST.get("op") == "toggle":
        if member.user_id == r.user.pk:
            messages.error(r, "You cannot disable your own Owner account.")
            return redirect("/app/Accounts/")
        member.user.is_active = not member.user.is_active
        member.user.save(update_fields=["is_active"])
        state = "enabled" if member.user.is_active else "disabled"
        Event.objects.create(
            org=ctx["org"],
            actor=r.user,
            label=f"Account {member.user.username} {state}",
        )
        messages.success(r, f"Account {state}")
        return redirect("/app/Accounts/")
    form = SetPasswordForm(member.user, r.POST or None)
    if r.method == "POST" and form.is_valid():
        form.save()
        Event.objects.create(
            org=ctx["org"],
            actor=r.user,
            label=f"Password reset • {member.user.username}",
        )
        messages.success(r, f"Password updated for {member.user.username}")
        return redirect("/app/Accounts/")
    ctx.update(
        page="Accounts",
        form=form,
        heading=f"Reset password: {member.user.username}",
        back="/app/Accounts/",
        can_delete=False,
    )
    return render(r, "manage_form.html", ctx)


@login_required
@require_POST
def add_schedule_slot(r):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    if r.POST.get("op") == "delete":
        get_object_or_404(ScheduleSlot, pk=r.POST.get("sid"), org=ctx["org"]).delete()
        messages.success(r, "Timetable slot removed")
        return redirect("/app/Batches/")
    form = ScheduleSlotForm(r.POST)
    form.fields["batch"].queryset = ctx["batches"]
    if form.is_valid():
        slot = form.save(commit=False)
        slot.org = ctx["org"]
        conflicts = ScheduleSlot.objects.filter(
            org=ctx["org"],
            day=slot.day,
            start_time__lt=slot.end_time,
            end_time__gt=slot.start_time,
        )
        room_conflict = bool(slot.room) and conflicts.filter(room__iexact=slot.room).exists()
        teacher_conflict = bool(slot.batch.teacher_id) and conflicts.filter(
            batch__teacher_id=slot.batch.teacher_id
        ).exists()
        slot.save()
        if room_conflict or teacher_conflict:
            messages.warning(r, "Slot saved, but overlaps an existing room or teacher slot.")
        else:
            messages.success(r, "Timetable slot added")
    else:
        messages.error(r, "Check timetable day and time range.")
    return redirect("/app/Batches/")


@login_required
@require_POST
def manage_holiday(r):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    if r.POST.get("op") == "delete":
        get_object_or_404(Holiday, pk=r.POST.get("hid"), org=ctx["org"]).delete()
        messages.success(r, "Holiday removed")
        return redirect("/app/Attendance/")
    form = HolidayForm(r.POST)
    if form.is_valid():
        try:
            h = form.save(commit=False)
            h.org = ctx["org"]
            h.save()
            messages.success(r, "Holiday saved")
        except IntegrityError:
            messages.error(r, "A holiday is already added for that date.")
    else:
        messages.error(r, "Enter a valid holiday date and title.")
    return redirect("/app/Attendance/")


@login_required
def enquiries_page(r):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    form = EnquiryForm(r.POST if r.method == "POST" and r.POST.get("op") != "status" else None)
    form.fields["interested_batch"].queryset = ctx["batches"]
    if r.method == "POST":
        op = r.POST.get("op", "create")
        if op == "status":
            e = get_object_or_404(Enquiry, pk=r.POST.get("eid"), org=ctx["org"])
            st = r.POST.get("status")
            if st in ("New", "Follow-up", "Converted", "Closed"):
                e.status = st
                e.save(update_fields=["status"])
                messages.success(r, "Enquiry status updated")
            return redirect("/app/Enquiries/")
        if op == "delete":
            get_object_or_404(Enquiry, pk=r.POST.get("eid"), org=ctx["org"]).delete()
            messages.success(r, "Enquiry deleted")
            return redirect("/app/Enquiries/")
        if form.is_valid():
            e = form.save(commit=False)
            e.org = ctx["org"]
            e.by = r.user
            e.save()
            Event.objects.create(org=ctx["org"], actor=r.user, label=f"Enquiry #{e.pk} added")
            messages.success(r, "Enquiry saved")
            return redirect("/app/Enquiries/")
    qs = Enquiry.objects.filter(org=ctx["org"]).select_related(
        "interested_batch", "converted_student"
    )
    status_filter = r.GET.get("status", "")
    if status_filter in ("New", "Follow-up", "Converted", "Closed"):
        qs = qs.filter(status=status_filter)
    enq_page, enq_qs = paginate(r, qs, per_page=25)
    ctx.update(
        page="Enquiries",
        form=form,
        enquiries=enq_page,
        page_obj=enq_page,
        page_qs=enq_qs,
        status_filter=status_filter,
        statuses=["New", "Follow-up", "Converted", "Closed"],
    )
    return render(r, "enquiries.html", ctx)


@login_required
def edit_enquiry(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    e = get_object_or_404(Enquiry, pk=pk, org=ctx["org"])
    if r.method == "POST" and r.POST.get("op") == "delete":
        e.delete()
        messages.success(r, "Enquiry deleted")
        return redirect("/app/Enquiries/")
    form = EnquiryForm(r.POST or None, instance=e)
    form.fields["interested_batch"].queryset = ctx["batches"]
    if r.method == "POST" and form.is_valid():
        form.save()
        messages.success(r, "Enquiry updated")
        return redirect("/app/Enquiries/")
    ctx.update(
        page="Enquiries",
        form=form,
        heading=f"Edit enquiry: {e.name}",
        back="/app/Enquiries/",
        can_delete=True,
    )
    return render(r, "manage_form.html", ctx)


@login_required
def convert_enquiry(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    e = get_object_or_404(Enquiry, pk=pk, org=ctx["org"])
    if e.converted_student_id:
        return redirect("student_detail", pk=e.converted_student_id)
    initial = dict(
        name=e.name,
        phone=e.phone,
        parent_name=e.parent_name,
        batch=e.interested_batch_id,
    )
    form = StudentForm(r.POST or None, r.FILES or None, initial=initial)
    form.fields["batch"].queryset = ctx["batches"]
    if r.method == "POST" and form.is_valid():
        with transaction.atomic():
            locked = Institute.objects.select_for_update().get(pk=ctx["org"].pk)
            if (
                Student.objects.filter(batch__org=ctx["org"], archived=False).count()
                >= gateway.capacity(locked)
            ):
                form.add_error(None, "Student limit reached. See Billing.")
            else:
                s = form.save()
                e.converted_student = s
                e.status = "Converted"
                e.save(update_fields=["converted_student", "status"])
                Event.objects.create(
                    org=ctx["org"],
                    actor=r.user,
                    label=f"Enquiry #{e.pk} converted → student #{s.pk}",
                )
                messages.success(r, f"{s.name} admitted from enquiry.")
                return redirect("student_detail", pk=s.pk)
    ctx.update(
        page="Enquiries",
        form=form,
        heading=f"Convert enquiry to student: {e.name}",
        back="/app/Enquiries/",
        can_delete=False,
    )
    return render(r, "manage_form.html", ctx)


@login_required
def csv_template(r):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    res = HttpResponse(
        content_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=students_template.csv"},
    )
    w = csv.writer(res)
    w.writerow(["batch", "name", "phone", "fee", "discount", "parent_name", "school_class"])
    first_batch = ctx["batches"].first()
    w.writerow(
        [
            safe_csv_cell(first_batch.name if first_batch else "Morning Batch"),
            "Sample Learner",
            "9876543210",
            "15000",
            "0",
            "Parent Name",
            "Class 12",
        ]
    )
    return res


@login_required
@require_POST
def import_students(r):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    form = CsvImportForm(r.POST, r.FILES)
    if not form.is_valid():
        messages.error(r, "Upload a valid .csv file (max 1 MB).")
        return redirect("/app/Students/")
    raw = form.cleaned_data["file"].read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        messages.error(r, "CSV must be UTF-8 encoded.")
        return redirect("/app/Students/")
    reader = csv.DictReader(io.StringIO(text))
    batch_map = {b.name.strip().lower(): b for b in ctx["batches"]}
    imported = skipped = 0
    errors = []
    with transaction.atomic():
        locked = Institute.objects.select_for_update().get(pk=ctx["org"].pk)
        limit = gateway.capacity(locked)
        count = Student.objects.filter(batch__org=ctx["org"], archived=False).count()
        for idx, row in enumerate(reader, 2):
            if idx > 502:
                errors.append("Stopped at 500 rows max.")
                break
            bname = (row.get("batch") or "").strip().lower()
            name = (row.get("name") or "").strip()[:70]
            phone = (row.get("phone") or "").strip()
            fee_raw = (row.get("fee") or "").strip()
            disc_raw = (row.get("discount") or "0").strip() or "0"
            if count >= limit:
                errors.append(f"Row {idx}: Seat limit ({limit}) reached.")
                skipped += 1
                continue
            batch = batch_map.get(bname)
            if not batch or not name or not re.fullmatch(PHONE_RE, phone):
                errors.append(f"Row {idx}: Invalid batch, name, or 10-digit mobile.")
                skipped += 1
                continue
            if not fee_raw.isdigit() or not disc_raw.isdigit():
                errors.append(f"Row {idx}: Fee and discount must be whole numbers.")
                skipped += 1
                continue
            fee = int(fee_raw)
            disc = int(disc_raw)
            if disc > fee:
                errors.append(f"Row {idx}: Discount exceeds fee.")
                skipped += 1
                continue
            Student.objects.create(
                batch=batch,
                name=name,
                phone=phone,
                fee=fee,
                discount=disc,
                parent_name=(row.get("parent_name") or "").strip()[:70],
                school_class=(row.get("school_class") or "").strip()[:60],
            )
            imported += 1
            count += 1
    Event.objects.create(
        org=ctx["org"], actor=r.user, label=f"CSV import • {imported} added, {skipped} skipped"
    )
    msg = f"Imported {imported} student(s), skipped {skipped}."
    if errors:
        msg += " " + " ".join(errors[:3])
    messages.info(r, msg)
    return redirect("/app/Students/")


@login_required
@require_POST
def ai_draft_action(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["staff"]:
        raise Http404
    draft = get_object_or_404(AIDraft, pk=pk, org=ctx["org"])
    if not ctx["owner"] and draft.batch_id and draft.batch not in ctx["batches"]:
        raise Http404
    op = r.POST.get("op", "")
    if op == "delete":
        draft.delete()
        messages.success(r, "AI draft deleted")
        return redirect("/app/AI%20Studio/")
    if op == "import_mcqs":
        batch_id = r.POST.get("batch", "")
        topic = (r.POST.get("topic") or "AI Practice").strip()[:70]
        if not batch_id.isdecimal():
            messages.error(r, "Choose a batch for imported questions.")
            return redirect("/app/AI%20Studio/")
        batch = get_object_or_404(ctx["batches"], pk=int(batch_id))
        items = operations.parse_mcqs(draft.output)
        if not items:
            messages.error(r, "No structured MCQs found in this draft to import.")
            return redirect("/app/AI%20Studio/")
        Question.objects.bulk_create(
            [Question(batch=batch, topic=topic, **it) for it in items]
        )
        Event.objects.create(
            org=ctx["org"],
            actor=r.user,
            label=f"Imported {len(items)} AI MCQs → {batch.name}",
        )
        messages.success(r, f"Added {len(items)} MCQ(s) to Practice ({batch.name}).")
        return redirect("/app/Practice/")
    raise Http404
