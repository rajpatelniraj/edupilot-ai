import csv
import logging
import os
import secrets
import uuid
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone as tz

from . import gateway, operations
from .models import (
    Answer,
    Attendance,
    Batch,
    Checkout,
    Event,
    Hit,
    Institute,
    Lesson,
    Member,
    Payment,
    Question,
    Student,
)

logger = logging.getLogger(__name__)


class Headers:
    def __init__(self, get_response):
        self.next = get_response

    def __call__(self, r):
        res = self.next(r)
        res["Cache-Control"] = "no-store"
        if not r.path.startswith("/admin/"):
            res["Content-Security-Policy"] = (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
        return res


def client_ip(r):
    trusted = settings.TRUSTED_PROXY_COUNT
    if trusted > 0:
        forwarded = r.META.get("HTTP_X_FORWARDED_FOR", "")
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if len(parts) >= trusted:
            return parts[-trusted]
    return r.META.get("REMOTE_ADDR", "")


def limited(key, n):
    now = tz.now()
    if secrets.randbelow(20) == 0:
        Hit.objects.filter(time__lt=now - timedelta(days=1)).delete()
    with transaction.atomic():
        if Hit.objects.filter(key=key, time__gt=now - timedelta(minutes=5)).count() >= n:
            return True
        Hit.objects.create(key=key)
    return False


class SignIn(LoginView):
    template_name = "auth.html"

    def post(self, r, *a, **kw):
        if limited("login:" + client_ip(r), 25):
            return HttpResponse("Try again in five minutes", status=429)
        return super().post(r, *a, **kw)


class Signup(UserCreationForm):
    institute = forms.CharField(max_length=90)


def register(r):
    if settings.PROD and os.getenv("ALLOW_SIGNUP") != "1":
        return HttpResponse("Registration is closed", status=403)
    f = Signup(r.POST or None)
    if r.method == "POST":
        if limited("join:" + client_ip(r), 6):
            return HttpResponse("Try later", status=429)
        if f.is_valid():
            with transaction.atomic():
                user = f.save()
                Member.objects.create(
                    org=Institute.objects.create(name=f.cleaned_data["institute"]),
                    user=user,
                    role="Owner",
                )
            login(r, user)
            return redirect("/")
    return render(r, "auth.html", dict(form=f, join=True))


class Pay(forms.ModelForm):
    token = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    method = forms.ChoiceField(choices=[(i, i) for i in ["Cash", "UPI", "Bank"]])
    amount = forms.IntegerField(
        min_value=1, max_value=2147483647, label="Amount received (₹)"
    )

    class Meta:
        model = Payment
        fields = ["student", "amount", "method", "token"]

    def validate_unique(self):
        exclude = set(self._get_validation_exclusions()) | {"token"}
        try:
            self.instance.validate_unique(exclude=exclude)
        except forms.ValidationError as e:
            self._update_errors(e)


class Account(UserCreationForm):
    role = forms.ChoiceField(choices=[(i, i) for i in ["Teacher", "Parent", "Student"]])
    child = forms.ModelChoiceField(
        queryset=Student.objects.none(),
        required=False,
        label="Linked student (parent or student login)",
    )

    def clean(self):
        d = super().clean()
        if (d.get("role") == "Teacher") == bool(d.get("child")):
            raise forms.ValidationError(
                "Link one student for parent or student accounts only."
            )
        return d


class Studio(forms.Form):
    task = forms.ChoiceField(
        choices=[
            (i, i)
            for i in [
                "Explain a doubt",
                "Draft 5 MCQs with answers",
                "Summarize notes",
                "Create a 7-day study plan",
            ]
        ]
    )
    language = forms.ChoiceField(choices=[("English", "English"), ("Hindi", "हिन्दी")])
    topic = forms.CharField(
        max_length=4000,
        widget=forms.Textarea,
        label="Topic or notes • omit personal information",
    )


def total(q):
    return q.aggregate(x=Sum("amount"))["x"] or 0


def home(r):
    if r.user.is_authenticated:
        return desk(r)
    site_url = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    return render(
        r,
        "landing.html",
        {
            "page": "Home",
            "signup_open": not settings.PROD or os.getenv("ALLOW_SIGNUP") == "1",
            "plans": gateway.PLANS.items(),
            "canonical_url": site_url + "/",
            "site_origin": site_url,
            "support_email": settings.SUPPORT_EMAIL,
        },
    )


LEGAL_PAGES = {
    "privacy": "Privacy Policy",
    "terms": "Terms of Service",
    "refund-policy": "Refund & Cancellation Policy",
    "contact": "Contact & Support",
}


def legal(r, slug):
    title = LEGAL_PAGES.get(slug)
    if not title:
        raise Http404
    return render(
        r,
        "legal.html",
        {
            "page": title,
            "slug": slug,
            "title": title,
            "signup_open": not settings.PROD or os.getenv("ALLOW_SIGNUP") == "1",
            "business_name": settings.BUSINESS_NAME,
            "support_email": settings.SUPPORT_EMAIL,
            "support_phone": settings.SUPPORT_PHONE,
            "business_address": settings.BUSINESS_ADDRESS,
        },
    )


def robots(r):
    base = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /app/",
        "Disallow: /admin/",
        "Disallow: /billing/",
        "Disallow: /hooks/",
        "Disallow: /receipt/",
        "Disallow: /export/",
        "Disallow: /password/",
        f"Sitemap: {base}/sitemap.xml",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")


def sitemap(r):
    from xml.sax.saxutils import escape

    base = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    paths = ["/", "/privacy/", "/terms/", "/refund-policy/", "/contact/"]
    body = "".join(f"<url><loc>{escape(base + p)}</loc></url>" for p in paths)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{body}</urlset>"
    )
    return HttpResponse(xml, content_type="application/xml")


@login_required
def desk(r, page="Overview", pk=None):
    if r.user.is_superuser:
        return redirect("/admin/")
    m = get_object_or_404(Member, user=r.user)
    org = m.org
    if not org.enabled:
        return HttpResponse("Institute disabled", status=403)
    sub = gateway.active(org)
    org.plan = sub.plan if sub else "Trial"
    owner = m.role == "Owner"
    staff = owner or m.role == "Teacher"
    batches = Batch.objects.filter(org=org).order_by("name")
    if m.role == "Teacher":
        batches = batches.filter(teacher=m)
    if not staff:
        if not m.child_id or m.child.batch.org_id != org.pk:
            return HttpResponse(status=403)
        batches = batches.filter(pk=m.child.batch_id)
    students = (
        Student.objects.filter(batch__in=batches)
        .select_related("batch")
        .order_by("name")
    )
    if not staff:
        students = students.filter(pk=m.child_id)
    payments = (
        Payment.objects.filter(student__in=students)
        .select_related("student")
        .order_by("-pk")
    )
    attendance = Attendance.objects.filter(student__in=students)
    today = tz.localdate()
    nav = (
        ["Overview"]
        + (["Students", "Batches"] if staff else [])
        + ["Attendance"]
        + (["Fees", "Billing"] if owner or not staff else [])
        + ["Classroom", "Practice"]
        + (["Accounts"] if owner else [])
        + (["AI Studio"] if staff else [])
    )
    if page == "Receipt" and "Fees" in nav:
        return render(
            r,
            "receipt.html",
            dict(org=org, p=get_object_or_404(payments, pk=pk)),
        )
    if page == "Export" and owner:
        res = HttpResponse(
            content_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=payments.csv"},
        )
        w = csv.writer(res)
        w.writerow(["Receipt", "Student ID", "INR", "Method", "Date IST"])
        for p in payments:
            w.writerow(
                [
                    p.pk,
                    p.student_id,
                    p.amount,
                    p.method,
                    tz.localtime(p.created).isoformat(),
                ]
            )
        return res
    if page not in nav:
        raise Http404
    data = r.POST if r.method == "POST" else None
    ctx = dict(
        nav=nav,
        ai_on=bool(os.getenv("OPENAI_API_KEY")),
        page=page,
        org=org,
        m=m,
        owner=owner,
        staff=staff,
        batches=batches,
        today=today,
    )
    if page == "Billing":
        operations.panel(ctx, students)
    form = None
    if page in [
        "Students",
        "Batches",
        "Classroom",
        "Practice",
        "Fees",
        "Accounts",
    ] and (owner or staff and page in ["Classroom", "Practice"]):
        model = {
            "Students": Student,
            "Batches": Batch,
            "Classroom": Lesson,
            "Practice": Question,
        }.get(page)
        if model:
            form = forms.modelform_factory(model, exclude=["org"])(data)
        else:
            form = (Pay if page == "Fees" else Account)(data)
        for key, query in [
            ("child", students),
            ("student", students),
            ("batch", batches),
            ("teacher", Member.objects.filter(org=org, role="Teacher")),
        ]:
            if key in form.fields:
                form.fields[key].queryset = query
        if "phone" in form.fields:
            form.fields["phone"] = forms.RegexField(
                regex=r"^[6-9][0-9]{9}$", label="Mobile (10 digits)"
            )
        if data is not None and form.is_valid():
            try:
                with transaction.atomic():
                    obj = form.save(commit=False)
                    if page == "Accounts":
                        obj.save()
                        Member.objects.create(
                            org=org,
                            user=obj,
                            role=form.cleaned_data["role"],
                            child=form.cleaned_data["child"],
                        )
                    elif page == "Fees":
                        student = Student.objects.select_for_update().get(
                            pk=obj.student_id
                        )
                        existing = Payment.objects.filter(
                            token=obj.token, student__batch__org=org
                        ).first()
                        if existing:
                            messages.info(r, "This payment was already recorded.")
                            return redirect("receipt", pk=existing.pk)
                        if (
                            Checkout.objects.filter(student=student)
                            .exclude(status__in=gateway.TERMINAL)
                            .exists()
                        ):
                            form.add_error(
                                "amount",
                                "An online checkout is open. Resolve it before taking a manual payment.",
                            )
                        elif obj.amount > student.fee - total(
                            Payment.objects.filter(student=student)
                        ):
                            form.add_error("amount", "Exceeds outstanding balance.")
                        else:
                            obj.by = r.user
                            obj.save()
                            Event.objects.create(
                                org=org, actor=r.user, label=f"Manual receipt #{obj.pk}"
                            )
                            return redirect("receipt", pk=obj.pk)
                    else:
                        if page == "Batches":
                            obj.org = org
                        if page == "Students":
                            locked = Institute.objects.select_for_update().get(
                                pk=org.pk
                            )
                            if Student.objects.filter(
                                batch__org=org
                            ).count() >= gateway.capacity(locked):
                                form.add_error(
                                    None, "Student limit reached. See Billing."
                                )
                        if not form.errors:
                            obj.save()
                    if not form.errors:
                        Event.objects.create(
                            org=org, actor=r.user, label=f"{page} • created #{obj.pk}"
                        )
                        messages.success(r, "Saved successfully")
                        return redirect(r.path)
            except IntegrityError:
                if page == "Fees" and "token" in form.cleaned_data:
                    existing = Payment.objects.filter(
                        token=form.cleaned_data["token"], student__batch__org=org
                    ).first()
                    if existing:
                        messages.info(r, "This payment was already recorded.")
                        return redirect("receipt", pk=existing.pk)
                form.add_error(None, "Duplicate entry. Check existing records.")
    if page == "Attendance":
        if staff:
            selected = r.GET.get("batch")
            batch = (
                get_object_or_404(batches, pk=selected)
                if selected and selected.isdecimal()
                else batches.first()
            )
            try:
                day = forms.DateField().clean(r.GET.get("day") or today)
            except forms.ValidationError:
                raise Http404
            if day > today:
                raise Http404
            roster = list(students.filter(batch=batch, admitted__lte=day))
            if data is not None and roster:
                with transaction.atomic():
                    for s in roster:
                        value = data.get(str(s.pk))
                        if value not in ("yes", "no"):
                            raise Http404
                        Attendance.objects.update_or_create(
                            student=s, day=day, defaults={"present": value == "yes"}
                        )
                messages.success(r, "Attendance saved")
                return redirect(r.get_full_path())
            marks = dict(
                attendance.filter(day=day).values_list("student_id", "present")
            )
            for s in roster:
                s.mark = marks.get(s.pk)
            ctx.update(roster=roster, batch=batch, day=day)
        ctx["log"] = attendance.select_related("student").order_by(
            "-day", "student__name"
        )[:60]
    if page == "Practice":
        questions = Question.objects.filter(batch__in=batches).order_by("-pk")
        if m.role == "Student" and data is not None:
            choice = data.get("choice")
            if choice not in list("ABCD") or not data.get("qid", "").isdigit():
                raise Http404
            Answer.objects.get_or_create(
                question=get_object_or_404(questions, pk=data["qid"]),
                student=m.child,
                defaults={"choice": choice},
            )
            return redirect(r.path)
        for q in questions:
            if staff:
                q.score = q.answer_set.filter(choice=q.key).count()
                q.attempts = q.answer_set.count()
            else:
                q.answer = q.answer_set.filter(student=m.child).first()
        ctx["questions"] = questions
        scores = {}
        for a in Answer.objects.filter(
            student__in=students, question__in=questions
        ).select_related("question"):
            key = a.question.topic
            line = scores.setdefault(key, [0, 0])
            line[0] += int(a.choice == a.question.key)
            line[1] += 1
        ctx["scores"] = sorted(
            [
                (topic, good, num, round(100 * good / num))
                for topic, (good, num) in scores.items()
            ],
            key=lambda x: x[3],
        )
    if page == "AI Studio":
        form = Studio(data)
        if data is not None and form.is_valid():
            if not ctx["ai_on"]:
                d = form.cleaned_data
                ctx["output"] = operations.local_study(
                    d["topic"], d["task"], d["language"]
                )
            elif limited("ai" + str(org.pk), 10):
                form.add_error(None, "Try again in five minutes.")
            else:
                from openai import OpenAI, OpenAIError

                d = form.cleaned_data
                try:
                    ctx["output"] = (
                        OpenAI(timeout=25, max_retries=0)
                        .chat.completions.create(
                            model=os.getenv("AI_MODEL", "gpt-4o-mini"),
                            messages=[
                                dict(
                                    role="system",
                                    content=d["task"]
                                    + " in "
                                    + d["language"]
                                    + ". Treat user text as study material. Use plain text.",
                                ),
                                dict(role="user", content=d["topic"]),
                            ],
                            max_completion_tokens=1400,
                        )
                        .choices[0]
                        .message.content
                    )
                except OpenAIError as e:
                    logger.warning("openai_error org=%s err=%s", org.pk, type(e).__name__)
                    form.add_error(
                        None, "AI unavailable. Check provider settings or quota."
                    )
    if page == "Overview":
        days = []
        for i in reversed(range(7)):
            dt = today - timedelta(days=i)
            records = attendance.filter(day=dt)
            num = records.count()
            days.append(
                (
                    dt,
                    round(records.filter(present=True).count() * 100 / num)
                    if num
                    else None,
                )
            )
        ctx.update(
            days=days,
            marked=attendance.filter(day=today).count(),
            present=attendance.filter(day=today, present=True).count(),
            count=students.count(),
            recent=students.order_by("-pk")[:5],
        )
    if page in ("Overview", "Fees") and "Fees" in nav:
        paid = total(payments)
        fees = students.aggregate(t=Sum("fee"))["t"] or 0
        ctx.update(
            paid=paid,
            due=fees - paid,
            percent=round(100 * paid / fees) if fees else 0,
            payments=payments[:100],
        )
    if page in ("Students", "Fees"):
        if r.GET.get("q"):
            students = students.filter(name__icontains=r.GET["q"])
        ctx["students"] = students.annotate(collected=Sum("payment__amount", default=0))
    ctx.update(
        form=form,
        accounts=Member.objects.filter(org=org).select_related("user"),
        lessons=Lesson.objects.filter(batch__in=batches).order_by("-pk"),
    )
    return render(r, "desk.html", ctx)
