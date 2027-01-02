import csv
import logging
import os
from datetime import timedelta

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.core.mail import send_mail
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Prefetch, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import Http404, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone as tz
from django.views.decorators.http import require_POST

from . import ai_client, gateway, operations, seo
from .common import client_ip, get_scope, limited, paginate, safe_csv_cell, total_paid
from .forms import (
    Account,
    AnnouncementForm,
    AssignmentForm,
    BatchForm,
    CsvImportForm,
    HolidayForm,
    LessonForm,
    Pay,
    QuestionForm,
    ScheduleSlotForm,
    StudentForm,
    Studio,
)
from .models import (
    AIDraft,
    Announcement,
    Answer,
    Assignment,
    Attendance,
    Batch,
    Checkout,
    Event,
    Holiday,
    Institute,
    Lesson,
    Member,
    Payment,
    Question,
    ScheduleSlot,
    Student,
)

logger = logging.getLogger(__name__)


class Headers:
    def __init__(self, get_response):
        self.next = get_response

    def __call__(self, r):
        res = self.next(r)
        res["Cache-Control"] = "no-store"
        if r.path.startswith(seo.NOINDEX_PREFIXES):
            res["X-Robots-Tag"] = "noindex, nofollow"
        if not r.path.startswith("/admin/"):
            from .firebase_auth import firebase_enabled

            if firebase_enabled() and r.path in ("/login/", "/password/"):
                res["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
                res["Content-Security-Policy"] = (
                    "default-src 'self'; "
                    "script-src 'self' https://www.gstatic.com https://apis.google.com; "
                    "connect-src 'self' https://identitytoolkit.googleapis.com https://securetoken.googleapis.com https://www.googleapis.com https://*.firebaseio.com; "
                    "frame-src 'self' https://*.firebaseapp.com https://accounts.google.com; "
                    "style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data: https://lh3.googleusercontent.com; "
                    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
                )
            else:
                res["Content-Security-Policy"] = (
                    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
                )
        return res


class EmailOrUsernameAuthForm(AuthenticationForm):
    username = forms.CharField(
        label="Username or Email",
        max_length=254,
        widget=forms.TextInput(
            attrs={"autofocus": True, "autocomplete": "username", "placeholder": "Enter username or email"}
        ),
    )
    error_messages = {
        "invalid_login": (
            "Please enter a correct username or email and password. "
            "Note that both fields may be case-sensitive."
        ),
        "inactive": "This account is inactive.",
    }

    def clean(self):
        identifier = (self.cleaned_data.get("username") or "").strip()
        if "@" in identifier and not User.objects.filter(username=identifier).exists():
            matches = list(User.objects.filter(email__iexact=identifier)[:2])
            if len(matches) == 1:
                self.cleaned_data["username"] = matches[0].username
        return super().clean()


class SignIn(LoginView):
    template_name = "auth.html"
    authentication_form = EmailOrUsernameAuthForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        from .auth_extras import google_enabled
        from .firebase_auth import firebase_enabled, firebase_web_config

        ctx = super().get_context_data(**kwargs)
        ctx["google_on"] = google_enabled()
        ctx["firebase_on"] = firebase_enabled()
        ctx["firebase_cfg"] = firebase_web_config()
        ctx["csrf_token_value"] = get_token(self.request)
        site_url = settings.SITE_URL or self.request.build_absolute_uri("/")[:-1]
        ctx["canonical_url"] = site_url + "/login/"
        return ctx

    def post(self, r, *a, **kw):
        if limited("login:" + client_ip(r), 25):
            return HttpResponse("Try again in five minutes", status=429)
        return super().post(r, *a, **kw)


class Signup(UserCreationForm):
    email = forms.EmailField(
        required=True,
        label="Email Address",
    )
    institute = forms.CharField(max_length=90, label="Institute Name")

    class Meta(UserCreationForm.Meta):
        fields = ("username", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.help_text = ""

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                "An account with this email already exists. Sign in or use another email."
            )
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
        return user


EMAIL_SIGNER = TimestampSigner(salt="edupilot-email-verify")


@login_required
@require_POST
def send_email_verification(r):
    m = get_object_or_404(Member, user=r.user, org__enabled=True)
    email = (r.POST.get("email") or r.user.email or "").strip()
    if email:
        try:
            forms.EmailField().clean(email)
        except forms.ValidationError:
            messages.error(r, "Enter a valid email address.")
            return redirect("/password/")
        if email != r.user.email:
            r.user.email = email
            r.user.save(update_fields=["email"])
            m.email_verified = False
            m.save(update_fields=["email_verified"])
    if not r.user.email:
        messages.error(r, "Add an email address first.")
        return redirect("/password/")
    if limited(f"verify:{r.user.pk}", 5):
        messages.error(r, "Too many verification emails. Try later.")
        return redirect("/password/")
    token = EMAIL_SIGNER.sign(f"{r.user.pk}:{r.user.email}")
    base = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    link = f"{base}/verify-email/{token}/"
    send_mail(
        "Verify your EduPilot AI email",
        f"Open this link within 24 hours to verify your email:\n{link}",
        settings.DEFAULT_FROM_EMAIL,
        [r.user.email],
        fail_silently=False,
    )
    messages.success(r, "Verification link sent to your email.")
    return redirect("/password/")


def verify_email(r, token):
    try:
        payload = EMAIL_SIGNER.unsign(token, max_age=86400)
        uid_str, expected_email = payload.split(":", 1)
        m = Member.objects.select_related("user").get(user_id=int(uid_str))
    except (BadSignature, SignatureExpired, ValueError, Member.DoesNotExist):
        return HttpResponse("Invalid or expired verification link.", status=400)
    if m.user.email != expected_email:
        return HttpResponse("Email address changed. Request a new link.", status=400)
    m.email_verified = True
    m.save(update_fields=["email_verified"])
    if r.user.is_authenticated:
        messages.success(r, "Email verified successfully.")
        return redirect("/")
    return HttpResponse("Email verified. You can sign in now.")


@login_required
def ai_draft_status(r, pk):
    scope = get_scope(r)
    if scope is None or isinstance(scope, HttpResponse):
        return JsonResponse({"error": "Forbidden"}, status=403)
    draft = get_object_or_404(AIDraft, pk=pk, org=scope["org"])
    if not scope["owner"] and draft.by_id != r.user.pk:
        raise Http404
    return JsonResponse(
        {
            "id": draft.pk,
            "status": draft.status,
            "output": draft.output,
            "error": draft.error,
        }
    )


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
            from .auth_extras import issue_email_otp

            try:
                issue_email_otp(user, user.email, purpose="verify")
                messages.success(
                    r,
                    f"Institute created! Enter the 6-digit OTP sent to {user.email} to verify your email.",
                )
            except Exception:
                logger.exception("signup_verify_otp_failed user=%s", user.pk)
                messages.warning(
                    r,
                    "Institute created, but we could not send the OTP right now. Click Resend Code below.",
                )
            return redirect("verify_email_otp")
    site_url = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    return render(
        r, "auth.html", dict(form=f, join=True, canonical_url=site_url + "/join/")
    )


def home(r):
    if r.user.is_authenticated and r.GET.get("landing") != "1":
        return desk(r)
    from django.templatetags.static import static

    from .assistant import active_provider

    site_url = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    provider = active_provider()
    provider_labels = {
        "openai": "RAG · GPT",
        "gemini": "RAG · Gemini",
        "rag-local": "RAG · Local",
    }
    logo_url = site_url + static("icon.svg")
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
            "csrf_token_value": get_token(r),
            "assistant_mode": provider,
            "assistant_mode_label": provider_labels[provider],
            "og_width": seo.OG_IMAGE_WIDTH,
            "og_height": seo.OG_IMAGE_HEIGHT,
            "json_ld": seo.build_landing_json_ld(
                site_url, settings.BUSINESS_NAME, settings.SUPPORT_EMAIL, logo_url
            ),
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
    site_url = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    return render(
        r,
        "legal.html",
        {
            "page": title,
            "slug": slug,
            "title": title,
            "meta_description": seo.LEGAL_DESCRIPTIONS.get(slug, ""),
            "canonical_url": f"{site_url}/{slug}/",
            "site_origin": site_url,
            "signup_open": not settings.PROD or os.getenv("ALLOW_SIGNUP") == "1",
            "business_name": settings.BUSINESS_NAME,
            "support_email": settings.SUPPORT_EMAIL,
            "support_phone": settings.SUPPORT_PHONE,
            "business_address": settings.BUSINESS_ADDRESS,
        },
    )


def robots(r):
    base = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    lines = ["User-agent: *", "Allow: /"]
    for prefix in seo.NOINDEX_PREFIXES:
        lines.append(f"Disallow: {prefix}")
    lines.append(f"Sitemap: {base}/sitemap.xml")
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")


def sitemap(r):
    from xml.sax.saxutils import escape

    base = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    today_iso = tz.localdate().isoformat()
    entries = [("/", "weekly", "1.0")]
    if not settings.PROD or os.getenv("ALLOW_SIGNUP") == "1":
        entries.append(("/join/", "monthly", "0.8"))
    entries.extend(
        [
            ("/login/", "monthly", "0.6"),
            ("/privacy/", "yearly", "0.4"),
            ("/terms/", "yearly", "0.4"),
            ("/refund-policy/", "yearly", "0.4"),
            ("/contact/", "monthly", "0.5"),
        ]
    )
    body = "".join(
        f"<url><loc>{escape(base + p)}</loc><lastmod>{today_iso}</lastmod>"
        f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>"
        for p, freq, prio in entries
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{body}</urlset>"
    )
    return HttpResponse(xml, content_type="application/xml")


def _announcements_for(org, batches, owner):
    qs = Announcement.objects.filter(org=org).select_related("batch")
    if not owner:
        qs = qs.filter(Q(batch__isnull=True) | Q(batch__in=batches))
    return qs


@login_required
def desk(r, page="Overview", pk=None):
    show_archived = page == "Students" and r.GET.get("archived") == "1"
    scope = get_scope(r, include_archived=show_archived)
    if scope is None:
        return redirect("/admin/")
    if isinstance(scope, HttpResponse):
        return scope

    m = scope["m"]
    org = scope["org"]
    owner = scope["owner"]
    staff = scope["staff"]
    batches = scope["batches"]
    students = scope["students"]
    payments = scope["payments"]
    attendance = scope["attendance"]
    today = scope["today"]
    nav = scope["nav"]

    if page == "Receipt" and "Fees" in nav:
        all_student_payments = Payment.objects.filter(
            student__batch__in=batches
        ).select_related("student", "student__batch", "voided_by")
        if not staff:
            all_student_payments = all_student_payments.filter(student_id=m.child_id)
        return render(
            r,
            "receipt.html",
            dict(org=org, p=get_object_or_404(all_student_payments, pk=pk), owner=owner),
        )
    if page == "Export" and owner:
        res = HttpResponse(
            content_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=payments.csv"},
        )
        w = csv.writer(res)
        w.writerow(["Invoice", "Receipt", "Student ID", "Student", "INR", "Method", "Status", "Date IST"])
        all_p = Payment.objects.filter(student__batch__org=org).select_related("student").order_by("-pk")
        for p in all_p:
            w.writerow(
                [
                    safe_csv_cell(p.invoice_no or f"#{p.pk}"),
                    p.pk,
                    p.student_id,
                    safe_csv_cell(p.student.name),
                    p.amount,
                    p.method,
                    "VOIDED" if p.voided else "PAID",
                    tz.localtime(p.created).isoformat(),
                ]
            )
        return res
    if page not in nav:
        raise Http404

    data = r.POST if r.method == "POST" else None
    files = r.FILES if r.method == "POST" else None
    ctx = dict(
        nav=nav,
        ai_on=ai_client.ai_configured(),
        ai_provider=ai_client.ai_provider_label(),
        page=page,
        org=org,
        m=m,
        owner=owner,
        staff=staff,
        batches=batches,
        today=today,
        show_archived=show_archived,
    )
    if page == "Billing":
        operations.panel(ctx, students)
        ord_page, ord_qs = paginate(r, ctx["orders_qs"], per_page=20, param="ord_page")
        ctx.update(orders=ord_page, ord_page_obj=ord_page, ord_page_qs=ord_qs)

    form = None
    if page == "Classroom" and staff and r.method == "POST":
        op = r.POST.get("op", "lesson")
        if op == "announcement":
            af = AnnouncementForm(data)
            af.fields["batch"].queryset = batches
            if af.is_valid():
                ann = af.save(commit=False)
                ann.org = org
                ann.by = r.user
                ann.save()
                messages.success(r, "Notice posted")
                return redirect("/app/Classroom/")
            ctx["ann_form"] = af
            data = None
        elif op == "assignment":
            asf = AssignmentForm(data, files)
            asf.fields["batch"].queryset = batches
            if asf.is_valid():
                asg = asf.save(commit=False)
                asg.by = r.user
                asg.save()
                messages.success(r, "Homework published")
                return redirect("/app/Classroom/")
            ctx["asg_form"] = asf
            data = None

    if page in [
        "Students",
        "Batches",
        "Classroom",
        "Practice",
        "Fees",
        "Accounts",
    ] and (owner or staff and page in ["Classroom", "Practice"]):
        form_cls = {
            "Students": StudentForm,
            "Batches": BatchForm,
            "Classroom": LessonForm,
            "Practice": QuestionForm,
            "Fees": Pay,
            "Accounts": Account,
        }[page]
        if form_cls in (StudentForm, LessonForm):
            form = form_cls(data, files)
        else:
            form = form_cls(data)
        for key, query in [
            ("child", students),
            ("student", students),
            ("batch", batches),
            ("teacher", Member.objects.filter(org=org, role="Teacher")),
        ]:
            if key in form.fields:
                form.fields[key].queryset = query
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
                        elif obj.amount > student.net_fee() - total_paid(
                            Payment.objects.filter(student=student)
                        ):
                            form.add_error("amount", "Exceeds outstanding balance.")
                        else:
                            obj.by = r.user
                            obj.save()
                            Event.objects.create(
                                org=org,
                                actor=r.user,
                                label=f"Manual receipt #{obj.pk}",
                            )
                            return redirect("receipt", pk=obj.pk)
                    else:
                        if page == "Batches":
                            obj.org = org
                        if page == "Students":
                            locked = Institute.objects.select_for_update().get(
                                pk=org.pk
                            )
                            if (
                                Student.objects.filter(
                                    batch__org=org, archived=False
                                ).count()
                                >= gateway.capacity(locked)
                            ):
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
        holidays = Holiday.objects.filter(org=org)[:20]
        ctx["holidays"] = holidays
        if owner:
            ctx["holiday_form"] = HolidayForm()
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
            ctx["day_holiday"] = Holiday.objects.filter(org=org, day=day).first()
            roster = list(students.filter(batch=batch, admitted__lte=day))
            if r.method == "POST" and roster:
                with transaction.atomic():
                    for s in roster:
                        value = r.POST.get(str(s.pk))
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
        log_page, log_qs = paginate(
            r,
            attendance.select_related("student").order_by("-day", "student__name"),
            per_page=30,
        )
        from .excel_export import build_attendance_analytics

        analytics = build_attendance_analytics(
            attendance,
            students,
            day=ctx.get("day", today),
            today=today,
            batch=ctx.get("batch") if staff else None,
        )
        ctx.update(log=log_page, page_obj=log_page, page_qs=log_qs, att_analytics=analytics)

    if page == "Practice":
        base_qs = Question.objects.filter(batch__in=batches).select_related("batch").order_by("-pk")
        if m.role == "Student" and r.method == "POST":
            choice = r.POST.get("choice")
            if choice not in list("ABCD") or not r.POST.get("qid", "").isdigit():
                raise Http404
            Answer.objects.get_or_create(
                question=get_object_or_404(Question, pk=r.POST["qid"], batch__in=batches),
                student=m.child,
                defaults={"choice": choice},
            )
            return redirect(r.path)
        if staff:
            base_qs = base_qs.annotate(
                attempts=Count("answer"),
                score=Count("answer", filter=Q(answer__choice=F("key"))),
            )
        else:
            base_qs = base_qs.prefetch_related(
                Prefetch(
                    "answer_set",
                    queryset=Answer.objects.filter(student=m.child),
                    to_attr="my_answers",
                )
            )
        q_page, q_qs = paginate(r, base_qs, per_page=20)
        if not staff:
            for q in q_page:
                q.answer = q.my_answers[0] if q.my_answers else None
        ctx.update(questions=q_page, page_obj=q_page, page_qs=q_qs)
        scores = {}
        for a in Answer.objects.filter(
            student__in=students, question__batch__in=batches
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
        student_only = m.role == "Student"
        form = Studio(
            r.POST if r.method == "POST" else None,
            student_only=student_only,
            batches=batches,
        )
        if r.method == "POST" and form.is_valid():
            d = form.cleaned_data
            if ctx["ai_on"] and limited(f"ai:{org.pk}:{r.user.pk}", 10):
                form.add_error(None, "Try again in five minutes.")
            elif settings.AI_ASYNC and ctx["ai_on"]:
                draft = AIDraft.objects.create(
                    org=org,
                    batch=d.get("batch"),
                    by=r.user,
                    task=d["task"],
                    language=d["language"],
                    source_text=d["topic"][:4000],
                    output="",
                    status="queued",
                )
                ctx["queued_draft"] = draft
                messages.info(r, "AI request queued. It will appear automatically when ready.")
            else:
                output = None
                if not ctx["ai_on"]:
                    output = operations.local_study(
                        d["topic"], d["task"], d["language"]
                    )
                else:
                    try:
                        output = ai_client.generate_study_material(
                            d["task"], d["language"], d["topic"]
                        )
                    except ai_client.AIProviderError as e:
                        logger.warning("ai_error org=%s provider=%s err=%s", org.pk, ai_client.active_ai_provider(), e)
                        form.add_error(
                            None, "AI unavailable. Check provider settings or quota."
                        )
                if output:
                    ctx["output"] = output
                    draft_batch = d.get("batch") if staff else m.child.batch
                    draft = AIDraft.objects.create(
                        org=org,
                        batch=draft_batch,
                        by=r.user,
                        task=d["task"],
                        language=d["language"],
                        source_text=d["topic"][:4000],
                        output=output[:10000],
                        status="done",
                    )
                    draft.has_mcqs = (
                        staff
                        and draft.task.startswith("Draft")
                        and bool(operations.parse_mcqs(draft.output))
                    )
                    ctx["current_draft"] = draft
        if staff:
            drafts_qs = AIDraft.objects.filter(org=org).select_related("batch", "by")
            if not owner:
                drafts_qs = drafts_qs.filter(Q(batch__isnull=True) | Q(batch__in=batches))
            ctx["ai_drafts"] = list(drafts_qs[:15])
            for dr in ctx["ai_drafts"]:
                dr.has_mcqs = dr.task.startswith("Draft") and bool(
                    operations.parse_mcqs(dr.output)
                )
        elif m.role == "Student":
            ctx["ai_drafts"] = list(
                AIDraft.objects.filter(org=org, by=r.user).order_by("-pk")[:15]
            )

    if page == "Overview":
        days = []
        start_7 = today - timedelta(days=6)
        day_stats = {
            row["day"]: (row["total"], row["present"])
            for row in attendance.filter(day__gte=start_7, day__lte=today)
            .values("day")
            .annotate(
                total=Count("id"),
                present=Count("id", filter=Q(present=True)),
            )
        }
        days = []
        for i in reversed(range(7)):
            dt = today - timedelta(days=i)
            num, pres = day_stats.get(dt, (0, 0))
            days.append((dt, round(pres * 100 / num) if num else None))
        marked_today, present_today = day_stats.get(today, (0, 0))
        ctx.update(
            days=days,
            marked=marked_today,
            present=present_today,
            count=students.count(),
            recent=students.order_by("-pk")[:5],
            notices=_announcements_for(org, batches, owner)[:4],
        )

    if page in ("Overview", "Fees") and "Fees" in nav:
        paid = total_paid(payments)
        net_fees = sum(s.net_fee() for s in students)
        pay_page, pay_qs = paginate(r, payments, per_page=25, param="pay_page")
        ctx.update(
            paid=paid,
            due=max(0, net_fees - paid),
            percent=round(100 * paid / net_fees) if net_fees else 0,
            payments=pay_page,
        )
        if page == "Fees":
            ctx["pay_page_obj"] = pay_page
            ctx["pay_page_qs"] = pay_qs
        if page == "Fees" and owner:
            monthly = (
                payments.filter(voided=False)
                .annotate(month=TruncMonth("created"))
                .values("month")
                .annotate(total=Sum("amount"))
                .order_by("-month")[:6]
            )
            ctx["monthly"] = monthly
            overdue_rows = []
            for st in students.annotate(
                paid_amt=Sum(
                    "payment__amount", filter=Q(payment__voided=False), default=0
                )
            ).prefetch_related("installments"):
                rem = st.paid_amt
                for inst in st.installments.all():
                    if rem >= inst.amount:
                        rem -= inst.amount
                    else:
                        short = inst.amount - rem
                        rem = 0
                        if inst.due_date < today:
                            overdue_rows.append((st, inst, short))
            overdue_rows.sort(key=lambda x: x[1].due_date)
            ctx["overdue_installments"] = overdue_rows[:25]

    if page in ("Students", "Fees"):
        qs = students
        if r.GET.get("q"):
            qs = qs.filter(name__icontains=r.GET["q"])
        rows = list(
            qs.annotate(
                collected=Sum(
                    "payment__amount", filter=Q(payment__voided=False), default=0
                )
            )
        )
        for s in rows:
            s.net = s.net_fee()
            s.due = max(0, s.net - s.collected)
        if page == "Fees" and r.GET.get("due") == "1":
            rows = sorted([s for s in rows if s.due > 0], key=lambda x: -x.due)
        s_page, s_qs = paginate(r, rows, per_page=25)
        ctx["students"] = s_page
        ctx["page_obj"] = s_page
        ctx["page_qs"] = s_qs
        ctx["due_only"] = r.GET.get("due") == "1"
        if page == "Students" and owner:
            ctx["csv_form"] = CsvImportForm()

    if page == "Batches":
        ctx["batches"] = batches.annotate(
            active_count=Count("student", filter=Q(student__archived=False))
        ).select_related("teacher", "teacher__user")
        ctx["slots"] = ScheduleSlot.objects.filter(
            org=org, batch__in=batches
        ).select_related("batch")
        if owner:
            sf = ScheduleSlotForm()
            sf.fields["batch"].queryset = batches
            ctx["slot_form"] = sf

    if page == "Accounts":
        acc_page, acc_qs = paginate(
            r,
            Member.objects.filter(org=org).select_related("user", "child").order_by("pk"),
            per_page=25,
        )
        ctx.update(accounts=acc_page, page_obj=acc_page, page_qs=acc_qs)

    if page == "Classroom":
        l_page, l_qs = paginate(
            r,
            Lesson.objects.filter(batch__in=batches).select_related("batch").order_by("-pk"),
            per_page=15,
        )
        asg_page, asg_qs = paginate(
            r,
            Assignment.objects.filter(batch__in=batches).select_related("batch"),
            per_page=15,
            param="asg_page",
        )
        ctx["lessons"] = l_page
        ctx["page_obj"] = l_page
        ctx["page_qs"] = l_qs
        ctx["announcements"] = _announcements_for(org, batches, owner)[:15]
        ctx["assignments"] = asg_page
        ctx["asg_page_obj"] = asg_page
        ctx["asg_page_qs"] = asg_qs
        if staff:
            if "ann_form" not in ctx:
                af = AnnouncementForm()
                af.fields["batch"].queryset = batches
                ctx["ann_form"] = af
            if "asg_form" not in ctx:
                asf = AssignmentForm()
                asf.fields["batch"].queryset = batches
                ctx["asg_form"] = asf

    ctx["form"] = form
    return render(r, "desk.html", ctx)
