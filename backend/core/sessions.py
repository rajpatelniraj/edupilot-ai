"""Active device session tracking and single/global revocation (DB + cached_db safe)."""

import importlib
import logging
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.models import Session
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone as tz
from django.views.decorators.http import require_POST

from .common import client_ip
from .models import Event, Member, UserSession

logger = logging.getLogger(__name__)
SESSION_TOUCH_INTERVAL_SECS = 300
SESSION_TOUCH_KEY = "_st"


def parse_device(user_agent):
    ua = (user_agent or "").lower()
    if "edg/" in ua or "edge/" in ua:
        browser = "Edge"
    elif "opr/" in ua or "opera" in ua:
        browser = "Opera"
    elif "firefox/" in ua or "fxios/" in ua:
        browser = "Firefox"
    elif "chrome/" in ua or "crios/" in ua:
        browser = "Chrome"
    elif "safari/" in ua:
        browser = "Safari"
    else:
        browser = "Browser"

    if "iphone" in ua:
        os_name = "iPhone"
    elif "ipad" in ua:
        os_name = "iPad"
    elif "android" in ua:
        os_name = "Android"
    elif "windows" in ua:
        os_name = "Windows"
    elif "mac os" in ua or "macintosh" in ua:
        os_name = "macOS"
    elif "linux" in ua:
        os_name = "Linux"
    else:
        os_name = "Unknown Device"
    return f"{browser} on {os_name}"[:80]


def _device_kind(device_label):
    low = (device_label or "").lower()
    if any(k in low for k in ("iphone", "android", "ipad")):
        return "mobile"
    return "desktop"


def _session_store(session_key):
    engine = importlib.import_module(settings.SESSION_ENGINE)
    return engine.SessionStore(session_key=session_key)


def revoke_session_key(session_key):
    """Delete a session from both DB and cache (when cached_db/Redis is enabled)."""
    if not session_key:
        return
    try:
        _session_store(session_key).delete()
    except Exception:
        logger.warning("session_store_delete_failed")
        Session.objects.filter(session_key=session_key).delete()


def record_session(request, user=None):
    """Upsert UserSession metadata for the current authenticated request."""
    user = user or getattr(request, "user", None)
    if not user or not getattr(user, "is_authenticated", False):
        return None
    sk = request.session.session_key
    if not sk:
        request.session.save()
        sk = request.session.session_key
    if not sk:
        return None
    ua = request.META.get("HTTP_USER_AGENT", "")
    device = parse_device(ua)
    ip = (client_ip(request) or "")[:45]
    existing = UserSession.objects.filter(session_key=sk).first()
    if existing:
        existing.user = user
        if ua.strip():
            existing.device = device
        if ip:
            existing.ip = ip
        existing.save(update_fields=["user", "device", "ip", "last_seen"])
        obj = existing
    else:
        obj = UserSession.objects.create(
            session_key=sk, user=user, device=device, ip=ip
        )
    request.session[SESSION_TOUCH_KEY] = int(time.time())
    return obj


def on_user_logged_in(sender, request, user, **kwargs):
    try:
        record_session(request, user=user)
    except Exception:
        logger.warning("session_track_login_failed user=%s", getattr(user, "pk", None))


def on_user_logged_out(sender, request, user, **kwargs):
    try:
        sk = request.session.session_key if request and hasattr(request, "session") else None
        if sk:
            UserSession.objects.filter(session_key=sk).delete()
    except Exception:
        logger.warning("session_track_logout_failed")


class SessionTrackerMiddleware:
    """Throttled last_seen tracker (at most 1 DB write per 5 minutes per session)."""

    def __init__(self, get_response):
        self.next = get_response

    def __call__(self, request):
        response = self.next(request)
        try:
            user = getattr(request, "user", None)
            if (
                user
                and user.is_authenticated
                and not request.path.startswith(("/static/", "/health/", "/logout/"))
                and hasattr(request, "session")
                and request.session.session_key
            ):
                now_ts = int(time.time())
                last_ts = int(request.session.get(SESSION_TOUCH_KEY) or 0)
                if now_ts - last_ts >= SESSION_TOUCH_INTERVAL_SECS:
                    record_session(request, user=user)
        except Exception:
            logger.warning("session_track_touch_failed")
        return response


def _prune_expired(user):
    rows = list(UserSession.objects.filter(user=user))
    if not rows:
        return []
    keys = [row.session_key for row in rows]
    live_keys = set(
        Session.objects.filter(
            session_key__in=keys, expire_date__gt=tz.now()
        ).values_list("session_key", flat=True)
    )
    stale_ids = [row.pk for row in rows if row.session_key not in live_keys]
    if stale_ids:
        UserSession.objects.filter(pk__in=stale_ids, user=user).delete()
        rows = [row for row in rows if row.pk not in stale_ids]
    return rows


def _log_member_event(user, label):
    member = Member.objects.select_related("org").filter(user=user).first()
    if member:
        Event.objects.create(org=member.org, actor=user, label=label[:128])


@login_required
def active_sessions(r):
    # Ensure the current browser session is always represented.
    record_session(r, user=r.user)
    rows = _prune_expired(r.user)
    current_key = r.session.session_key
    items = []
    other_count = 0
    for row in rows:
        is_current = row.session_key == current_key
        if not is_current:
            other_count += 1
        items.append(
            {
                "id": row.pk,
                "device": row.device,
                "kind": _device_kind(row.device),
                "ip": row.ip or "Local / Unknown",
                "created": row.created,
                "last_seen": row.last_seen,
                "is_current": is_current,
            }
        )
    items.sort(key=lambda x: (not x["is_current"], -int(x["last_seen"].timestamp())))
    return render(
        r,
        "sessions.html",
        {
            "sessions": items,
            "total_count": len(items),
            "other_count": other_count,
        },
    )


@login_required
@require_POST
def revoke_session(r, pk):
    row = get_object_or_404(UserSession, pk=pk, user=r.user)
    is_current = row.session_key == r.session.session_key
    sk = row.session_key
    device = row.device
    with transaction.atomic():
        row.delete()
    revoke_session_key(sk)
    if is_current:
        messages.info(r, f"Signed out of this device ({device}).")
        return redirect("/login/")
    _log_member_event(r.user, f"Signed out device session: {device}")
    messages.success(r, f"Signed out {device}.")
    return redirect("active_sessions")


@login_required
@require_POST
def logout_all_sessions(r):
    keep_current = r.POST.get("keep_current", "1") == "1"
    current_key = r.session.session_key
    qs = UserSession.objects.filter(user=r.user)
    if keep_current and current_key:
        qs = qs.exclude(session_key=current_key)
    rows = list(qs)
    count = len(rows)
    keys = [row.session_key for row in rows]
    with transaction.atomic():
        UserSession.objects.filter(pk__in=[row.pk for row in rows]).delete()
    for sk in keys:
        revoke_session_key(sk)
    _log_member_event(
        r.user,
        f"Signed out {count} {'other ' if keep_current else ''}device session(s)",
    )
    if not keep_current:
        messages.info(r, "Signed out of all devices.")
        return redirect("/login/")
    if count:
        messages.success(r, f"Signed out of {count} other device(s).")
    else:
        messages.info(r, "No other active device sessions to sign out.")
    return redirect("active_sessions")
