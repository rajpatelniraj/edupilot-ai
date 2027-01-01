"""Shared tenant scoping, CSV safety, and rate-limiting helpers."""

import logging
import secrets
from datetime import timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone as tz

from . import gateway
from .models import Attendance, Batch, Hit, Member, Payment, Student

logger = logging.getLogger(__name__)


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
    if getattr(settings, "REDIS_URL", ""):
        try:
            bucket = int(now.timestamp()) // 300
            cache_key = f"rl:{key}:{bucket}"
            if cache.add(cache_key, 1, timeout=360):
                return False
            return cache.incr(cache_key) > n
        except Exception:
            logger.warning("redis_rate_limit_fallback")
    if secrets.randbelow(20) == 0:
        Hit.objects.filter(time__lt=now - timedelta(days=1)).delete()
    with transaction.atomic():
        if Hit.objects.filter(key=key, time__gt=now - timedelta(minutes=5)).count() >= n:
            return True
        Hit.objects.create(key=key)
    return False


def safe_csv_cell(value):
    s = str(value if value is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def validate_http_url(value):
    if not value:
        return value
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValidationError("Enter a valid http:// or https:// URL.")
    return value


def total_paid(payments_qs):
    return payments_qs.filter(voided=False).aggregate(x=Sum("amount"))["x"] or 0


def paginate(request, items, per_page=25, param="page"):
    paginator = Paginator(items, per_page)
    page_obj = paginator.get_page(request.GET.get(param))
    params = request.GET.copy()
    params.pop(param, None)
    return page_obj, params.urlencode()


def build_nav(owner, staff):
    return (
        ["Overview"]
        + (["Students", "Batches"] if staff else [])
        + (["Enquiries"] if owner else [])
        + ["Attendance"]
        + (["Fees", "Billing"] if owner or not staff else [])
        + ["Classroom", "Practice", "Exams"]
        + (["Accounts"] if owner else [])
        + (["AI Studio"] if staff or not owner else [])
    )


def get_scope(r, include_archived=False):
    if r.user.is_superuser:
        return None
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
    if not include_archived:
        students = students.filter(archived=False)
    if not staff:
        students = students.filter(pk=m.child_id)
    payments = (
        Payment.objects.filter(student__in=students)
        .select_related("student", "student__batch")
        .order_by("-pk")
    )
    attendance = Attendance.objects.filter(student__in=students)
    nav = (
        ["Overview"]
        + (["Students", "Batches"] if staff else [])
        + (["Enquiries"] if owner else [])
        + ["Attendance"]
        + (["Fees", "Billing"] if owner or not staff else [])
        + ["Classroom", "Practice", "Exams"]
        + (["Accounts"] if owner else [])
        + (["AI Studio"] if staff or m.role == "Student" else [])
    )
    return dict(
        m=m,
        org=org,
        owner=owner,
        staff=staff,
        batches=batches,
        students=students,
        payments=payments,
        attendance=attendance,
        nav=nav,
        today=tz.localdate(),
    )
