"""Student 360 profile/ledger, classroom homework/notices, exams/marks, and safe file downloads."""

import csv
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone as tz
from django.views.decorators.http import require_POST

from . import gateway
from .common import get_scope, paginate, safe_csv_cell, total_paid
from .forms import (
    AnnouncementForm,
    AssignmentForm,
    ExamForm,
    InstallmentForm,
    LessonForm,
    QuestionForm,
    SubmissionForm,
)
from .models import (
    Announcement,
    Answer,
    Assignment,
    Attendance,
    Event,
    Exam,
    ExamResult,
    Installment,
    Lesson,
    Payment,
    Question,
    Student,
    Submission,
)
from .uploads import serve_protected_file


def _ctx_guard(r, include_archived=False):
    ctx = get_scope(r, include_archived=include_archived)
    if ctx is None:
        return redirect("/admin/"), True
    if isinstance(ctx, HttpResponse):
        return ctx, True
    return ctx, False


def _ranked_results(exam):
    results = list(
        exam.results.select_related("student", "student__batch").order_by(
            "-marks", "student__name"
        )
    )
    rank = 0
    last = None
    for idx, res in enumerate(results, 1):
        if res.marks is not None:
            if res.marks != last:
                rank = idx
                last = res.marks
            res.rank = rank
            res.percent = (
                round(float(res.marks) * 100 / exam.total_marks, 1)
                if exam.total_marks
                else 0
            )
        else:
            res.rank = None
            res.percent = None
    return results


@login_required
def student_detail(r, pk):
    ctx, stop = _ctx_guard(r, include_archived=True)
    if stop:
        return ctx
    if not ctx["owner"] and not ctx["staff"] and ctx["m"].child_id != pk:
        raise Http404
    student = get_object_or_404(ctx["students"], pk=pk)
    org = ctx["org"]
    owner = ctx["owner"]
    inst_form = InstallmentForm(r.POST if r.method == "POST" and owner else None)
    if r.method == "POST" and owner:
        op = r.POST.get("op", "add_installment")
        if op == "del_installment":
            inst = get_object_or_404(
                Installment, pk=r.POST.get("iid"), student=student
            )
            inst.delete()
            messages.success(r, "Installment removed")
            return redirect("student_detail", pk=student.pk)
        if inst_form.is_valid():
            inst = inst_form.save(commit=False)
            inst.student = student
            inst.save()
            Event.objects.create(
                org=org, actor=r.user, label=f"Installment added • student #{student.pk}"
            )
            messages.success(r, "Installment scheduled")
            return redirect("student_detail", pk=student.pk)
    payments = Payment.objects.filter(student=student).order_by("-pk")
    paid = total_paid(payments)
    net_fee = student.net_fee()
    due = max(0, net_fee - paid)
    att = Attendance.objects.filter(student=student).order_by("-day")
    att_total = att.count()
    att_present = att.filter(present=True).count()
    installments = list(student.installments.all())
    # Allocate cumulative paid across installments in due-date order.
    remaining = paid
    for inst in installments:
        if remaining >= inst.amount:
            inst.status = "Paid"
            remaining -= inst.amount
        elif remaining > 0:
            inst.status = f"Partial (₹{remaining} paid)"
            remaining = 0
        else:
            inst.status = "Overdue" if inst.due_date < ctx["today"] else "Upcoming"
    results = list(
        ExamResult.objects.filter(student=student, exam__published=True)
        .select_related("exam")
        .order_by("-exam__exam_date", "-pk")
    )
    for res in results:
        res.percent = (
            round(float(res.marks) * 100 / res.exam.total_marks, 1)
            if res.marks is not None and res.exam.total_marks
            else None
        )
    ctx.update(
        page="Students" if ctx["staff"] else "Overview",
        student=student,
        student_payments=payments,
        paid=paid,
        net_fee=net_fee,
        due=due,
        installments=installments,
        inst_form=inst_form if owner else None,
        att_total=att_total,
        att_present=att_present,
        att_pct=round(att_present * 100 / att_total) if att_total else None,
        recent_att=att[:20],
        results=results,
    )
    return render(r, "student_detail.html", ctx)


@login_required
def student_print(r, pk, kind):
    ctx, stop = _ctx_guard(r, include_archived=True)
    if stop:
        return ctx
    student = get_object_or_404(ctx["students"], pk=pk)
    att = Attendance.objects.filter(student=student)
    att_total = att.count()
    att_present = att.filter(present=True).count()
    results = []
    topic_scores = []
    if kind == "report":
        for res in (
            ExamResult.objects.filter(student=student, exam__published=True)
            .select_related("exam")
            .order_by("exam__exam_date", "pk")
        ):
            ranked = _ranked_results(res.exam)
            match = next((x for x in ranked if x.student_id == student.pk), res)
            results.append(match)
        scores = {}
        for ans in Answer.objects.filter(student=student).select_related("question"):
            line = scores.setdefault(ans.question.topic, [0, 0])
            line[0] += int(ans.choice == ans.question.key)
            line[1] += 1
        topic_scores = sorted(
            [(t, g, n, round(100 * g / n)) for t, (g, n) in scores.items()],
            key=lambda x: x[3],
        )
    ctx.update(
        kind=kind,
        page="ID Card" if kind == "id-card" else "Report Card",
        student=student,
        att_total=att_total,
        att_present=att_present,
        att_pct=round(att_present * 100 / att_total) if att_total else None,
        results=results,
        topic_scores=topic_scores,
    )
    return render(r, "print_card.html", ctx)


@login_required
@require_POST
def void_payment(r, pk):
    ctx, stop = _ctx_guard(r, include_archived=True)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    reason = (r.POST.get("reason") or "").strip()[:160]
    if not reason:
        messages.error(r, "Enter a reason before voiding a receipt.")
        return redirect("receipt", pk=pk)
    with transaction.atomic():
        p = get_object_or_404(
            Payment.objects.select_for_update(),
            pk=pk,
            student__batch__org=ctx["org"],
        )
        if p.voided:
            messages.info(r, "Receipt is already voided.")
            return redirect("receipt", pk=pk)
        p.voided = True
        p.void_reason = reason
        p.voided_by = r.user
        p.voided_at = tz.now()
        p.save()
        Event.objects.create(
            org=ctx["org"], actor=r.user, label=f"Receipt #{p.pk} voided"
        )
    messages.warning(r, f"Receipt #{p.pk} marked as voided.")
    return redirect("receipt", pk=pk)


@login_required
def edit_lesson(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["staff"]:
        raise Http404
    lesson = get_object_or_404(Lesson, pk=pk, batch__in=ctx["batches"])
    if r.method == "POST" and r.POST.get("op") == "delete":
        lesson.delete()
        Event.objects.create(org=ctx["org"], actor=r.user, label=f"Lesson #{pk} deleted")
        messages.success(r, "Lesson deleted")
        return redirect("/app/Classroom/")
    form = LessonForm(r.POST or None, r.FILES or None, instance=lesson)
    form.fields["batch"].queryset = ctx["batches"]
    if r.method == "POST" and form.is_valid():
        form.save()
        messages.success(r, "Lesson updated")
        return redirect("/app/Classroom/")
    ctx.update(page="Classroom", form=form, heading=f"Edit lesson: {lesson.title}", back="/app/Classroom/", can_delete=True)
    return render(r, "manage_form.html", ctx)


@login_required
def edit_question(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["staff"]:
        raise Http404
    q = get_object_or_404(Question, pk=pk, batch__in=ctx["batches"])
    if r.method == "POST" and r.POST.get("op") == "delete":
        q.delete()
        Event.objects.create(org=ctx["org"], actor=r.user, label=f"Question #{pk} deleted")
        messages.success(r, "Question deleted")
        return redirect("/app/Practice/")
    form = QuestionForm(r.POST or None, instance=q)
    form.fields["batch"].queryset = ctx["batches"]
    if r.method == "POST" and form.is_valid():
        form.save()
        messages.success(r, "Question updated")
        return redirect("/app/Practice/")
    ctx.update(page="Practice", form=form, heading=f"Edit question #{q.pk}", back="/app/Practice/", can_delete=True)
    return render(r, "manage_form.html", ctx)


@login_required
def edit_announcement(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["staff"]:
        raise Http404
    qs = Announcement.objects.filter(org=ctx["org"])
    if not ctx["owner"]:
        qs = qs.filter(batch__in=ctx["batches"])
    ann = get_object_or_404(qs, pk=pk)
    if r.method == "POST" and r.POST.get("op") == "delete":
        ann.delete()
        messages.success(r, "Announcement removed")
        return redirect("/app/Classroom/")
    form = AnnouncementForm(r.POST or None, instance=ann)
    form.fields["batch"].queryset = ctx["batches"]
    if r.method == "POST" and form.is_valid():
        form.save()
        messages.success(r, "Notice updated")
        return redirect("/app/Classroom/")
    ctx.update(
        page="Classroom",
        form=form,
        heading=f"Edit notice: {ann.title}",
        back="/app/Classroom/",
        can_delete=True,
    )
    return render(r, "manage_form.html", ctx)


@login_required
def edit_assignment(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["staff"]:
        raise Http404
    asg = get_object_or_404(Assignment, pk=pk, batch__in=ctx["batches"])
    if r.method == "POST" and r.POST.get("op") == "delete":
        asg.delete()
        messages.success(r, "Assignment deleted")
        return redirect("/app/Classroom/")
    form = AssignmentForm(r.POST or None, r.FILES or None, instance=asg)
    form.fields["batch"].queryset = ctx["batches"]
    if r.method == "POST" and form.is_valid():
        form.save()
        messages.success(r, "Homework updated")
        return redirect("assignment_detail", pk=asg.pk)
    ctx.update(
        page="Classroom",
        form=form,
        heading=f"Edit homework: {asg.title}",
        back=f"/assignment/{asg.pk}/",
        can_delete=True,
    )
    return render(r, "manage_form.html", ctx)


@login_required
def edit_exam(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["staff"]:
        raise Http404
    exam = get_object_or_404(Exam, pk=pk, org=ctx["org"], batch__in=ctx["batches"])
    if r.method == "POST" and r.POST.get("op") == "delete":
        exam.delete()
        messages.success(r, "Exam deleted")
        return redirect("/app/Exams/")
    form = ExamForm(r.POST or None, instance=exam)
    form.fields["batch"].queryset = ctx["batches"]
    form.fields["questions"].queryset = Question.objects.filter(
        batch__in=ctx["batches"]
    ).order_by("-pk")
    if r.method == "POST" and form.is_valid():
        form.save()
        messages.success(r, "Exam updated")
        return redirect("exam_detail", pk=exam.pk)
    ctx.update(
        page="Exams",
        form=form,
        heading=f"Edit exam: {exam.title}",
        back=f"/exam/{exam.pk}/",
        can_delete=True,
    )
    return render(r, "manage_form.html", ctx)


@login_required
def export_defaulters(r):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["owner"]:
        raise Http404
    today = ctx["today"]
    rows = (
        ctx["students"]
        .annotate(
            collected=Sum(
                "payment__amount", filter=Q(payment__voided=False), default=0
            )
        )
        .prefetch_related("installments")
    )
    defaulters = []
    for s in rows:
        due = max(0, s.net_fee() - s.collected)
        if due <= 0:
            continue
        remaining = s.collected
        overdue_count = overdue_amt = 0
        for inst in s.installments.all():
            if remaining >= inst.amount:
                remaining -= inst.amount
            else:
                short = inst.amount - remaining
                remaining = 0
                if inst.due_date < today:
                    overdue_count += 1
                    overdue_amt += short
        defaulters.append((s, due, overdue_count, overdue_amt))
    defaulters.sort(key=lambda x: (-x[3], -x[1]))
    res = HttpResponse(
        content_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=defaulters.csv"},
    )
    w = csv.writer(res)
    w.writerow(
        [
            "Student ID",
            "Name",
            "Batch",
            "Phone",
            "Parent",
            "Net Fee",
            "Paid",
            "Due",
            "Overdue Installments",
            "Overdue Amount",
        ]
    )
    for s, due, oc, oa in defaulters:
        w.writerow(
            [
                s.pk,
                safe_csv_cell(s.name),
                safe_csv_cell(s.batch.name),
                safe_csv_cell(s.phone),
                safe_csv_cell(s.parent_name),
                s.net_fee(),
                s.collected,
                due,
                oc,
                oa,
            ]
        )
    return res


@login_required
@require_POST
def delete_announcement(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    if not ctx["staff"]:
        raise Http404
    qs = Announcement.objects.filter(org=ctx["org"])
    if not ctx["owner"]:
        qs = qs.filter(batch__in=ctx["batches"])
    get_object_or_404(qs, pk=pk).delete()
    messages.success(r, "Announcement removed")
    return redirect("/app/Classroom/")


@login_required
def assignment_detail(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    a = get_object_or_404(Assignment, pk=pk, batch__in=ctx["batches"])
    sub_form = None
    existing = None
    if ctx["m"].role == "Student":
        existing = Submission.objects.filter(assignment=a, student=ctx["m"].child).first()
        sub_form = SubmissionForm(r.POST or None, r.FILES or None, instance=existing)
        if r.method == "POST" and sub_form.is_valid():
            sub = sub_form.save(commit=False)
            sub.assignment = a
            sub.student = ctx["m"].child
            sub.save()
            messages.success(r, "Homework submitted")
            return redirect("assignment_detail", pk=a.pk)
    elif ctx["staff"] and r.method == "POST":
        if r.POST.get("op") == "delete":
            a.delete()
            messages.success(r, "Assignment deleted")
            return redirect("/app/Classroom/")
        if r.POST.get("op") == "grade":
            sub = get_object_or_404(Submission, pk=r.POST.get("sid"), assignment=a)
            sub.grade = (r.POST.get("grade") or "").strip()[:20]
            sub.feedback = (r.POST.get("feedback") or "").strip()[:300]
            sub.save()
            messages.success(r, f"Graded {sub.student.name}")
            return redirect("assignment_detail", pk=a.pk)
    submissions = (
        a.submissions.select_related("student").order_by("-submitted_at")
        if ctx["staff"]
        else Submission.objects.filter(assignment=a, student=ctx["m"].child)
    )
    ctx.update(
        page="Classroom",
        assignment=a,
        sub_form=sub_form,
        existing=existing,
        submissions=submissions,
    )
    return render(r, "assignment.html", ctx)


@login_required
def exams_page(r):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    qs = Exam.objects.filter(org=ctx["org"], batch__in=ctx["batches"]).select_related("batch")
    if not ctx["staff"]:
        qs = qs.filter(published=True)
    form = None
    if ctx["staff"]:
        form = ExamForm(r.POST if r.method == "POST" else None)
        form.fields["batch"].queryset = ctx["batches"]
        form.fields["questions"].queryset = Question.objects.filter(
            batch__in=ctx["batches"]
        ).order_by("-pk")
        if r.method == "POST" and form.is_valid():
            exam = form.save(commit=False)
            exam.org = ctx["org"]
            exam.save()
            form.save_m2m()
            Event.objects.create(
                org=ctx["org"], actor=r.user, label=f"Exam created • #{exam.pk}"
            )
            messages.success(r, "Exam created")
            return redirect("/app/Exams/")
    exam_page, exam_qs = paginate(r, qs, per_page=20)
    exams = list(exam_page)
    if not ctx["staff"]:
        my_results = {
            x.exam_id: x
            for x in ExamResult.objects.filter(student=ctx["m"].child, exam__in=exams)
        }
        for e in exams:
            e.my_result = my_results.get(e.pk)
    ctx.update(page="Exams", exams=exam_page, form=form, page_obj=exam_page, page_qs=exam_qs)
    return render(r, "exams.html", ctx)


@login_required
def exam_detail(r, pk):
    ctx, stop = _ctx_guard(r)
    if stop:
        return ctx
    qs = Exam.objects.filter(org=ctx["org"], batch__in=ctx["batches"]).select_related("batch")
    if not ctx["staff"]:
        qs = qs.filter(published=True)
    exam = get_object_or_404(qs, pk=pk)
    roster = list(ctx["students"].filter(batch=exam.batch))
    if ctx["staff"] and r.method == "POST":
        op = r.POST.get("op", "save_marks")
        if op == "delete":
            exam.delete()
            messages.success(r, "Exam deleted")
            return redirect("/app/Exams/")
        if op == "save_marks":
            with transaction.atomic():
                for s in roster:
                    raw = (r.POST.get(f"m_{s.pk}") or "").strip()
                    remarks = (r.POST.get(f"r_{s.pk}") or "").strip()[:200]
                    if raw == "":
                        continue
                    try:
                        val = Decimal(raw)
                    except InvalidOperation:
                        messages.error(r, f"Invalid marks for {s.name}.")
                        return redirect("exam_detail", pk=exam.pk)
                    if val < 0 or val > exam.total_marks:
                        messages.error(
                            r,
                            f"Marks for {s.name} must be between 0 and {exam.total_marks}.",
                        )
                        return redirect("exam_detail", pk=exam.pk)
                    ExamResult.objects.update_or_create(
                        exam=exam,
                        student=s,
                        defaults={"marks": val, "remarks": remarks, "submitted_at": tz.now()},
                    )
            messages.success(r, "Marks saved")
            return redirect("exam_detail", pk=exam.pk)

    # Online timed exam flow for Students
    attempt = None
    time_left = None
    expired = False
    exam_questions = list(exam.questions.all())
    if ctx["m"].role == "Student" and exam.kind == "Online" and exam_questions:
        attempt, _ = ExamResult.objects.get_or_create(
            exam=exam,
            student=ctx["m"].child,
            defaults={"started_at": tz.now()},
        )
        if not attempt.started_at:
            attempt.started_at = tz.now()
            attempt.save(update_fields=["started_at"])
        deadline = attempt.started_at + timedelta(minutes=exam.duration_minutes)
        remaining = int((deadline - tz.now()).total_seconds())
        time_left = max(0, remaining)
        expired = remaining <= 0 and not attempt.submitted_at
        if r.method == "POST" and not attempt.submitted_at:
            correct = 0
            with transaction.atomic():
                for q in exam_questions:
                    choice = r.POST.get(f"q_{q.pk}")
                    if choice in ("A", "B", "C", "D"):
                        ans, _ = Answer.objects.get_or_create(
                            student=ctx["m"].child,
                            question=q,
                            defaults={"choice": choice},
                        )
                        if ans.choice == q.key:
                            correct += 1
                    else:
                        existing_ans = Answer.objects.filter(
                            student=ctx["m"].child, question=q
                        ).first()
                        if existing_ans and existing_ans.choice == q.key:
                            correct += 1
                score = (
                    Decimal(correct) * Decimal(exam.total_marks) / Decimal(len(exam_questions))
                ).quantize(Decimal("0.01"))
                attempt.marks = score
                attempt.submitted_at = tz.now()
                attempt.remarks = f"{correct}/{len(exam_questions)} correct"
                attempt.save()
            messages.success(r, "Online test submitted")
            return redirect("exam_detail", pk=exam.pk)

    ranked = _ranked_results(exam) if ctx["staff"] else []
    existing_map = {x.student_id: x for x in exam.results.all()}
    for s in roster:
        s.res = existing_map.get(s.pk)
    my_result = (
        existing_map.get(ctx["m"].child_id) if not ctx["staff"] else None
    )
    if my_result and my_result.marks is not None and exam.total_marks:
        my_result.percent = round(float(my_result.marks) * 100 / exam.total_marks, 1)
    ctx.update(
        page="Exams",
        exam=exam,
        roster=roster,
        ranked=ranked,
        exam_questions=exam_questions,
        attempt=attempt,
        my_result=my_result,
        time_left=time_left,
        expired=expired,
    )
    return render(r, "exam_detail.html", ctx)


@login_required
def protected_file(r, kind, pk):
    ctx, stop = _ctx_guard(r, include_archived=True)
    if stop:
        return ctx
    if kind == "lesson":
        obj = get_object_or_404(Lesson, pk=pk, batch__in=ctx["batches"])
        return serve_protected_file(obj.attachment, as_attachment=True)
    if kind == "assignment":
        obj = get_object_or_404(Assignment, pk=pk, batch__in=ctx["batches"])
        return serve_protected_file(obj.attachment, as_attachment=True)
    if kind == "submission":
        obj = get_object_or_404(Submission, pk=pk, assignment__batch__in=ctx["batches"])
        if not ctx["staff"] and obj.student_id != ctx["m"].child_id:
            raise Http404
        return serve_protected_file(obj.attachment, as_attachment=True)
    if kind == "photo":
        obj = get_object_or_404(ctx["students"], pk=pk)
        return serve_protected_file(obj.photo, as_attachment=False)
    raise Http404
