"""Hosted payments. Student fees and platform subscriptions use separate credentials."""

import hmac
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.utils.timezone import now
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import crypto
from .models import Checkout, Event, GatewayConfig, Institute, Payment, Student

logger = logging.getLogger(__name__)
PLANS = {"Basic": (499, 100), "Professional": (1499, 500), "Premium": (2999, 1500)}
TERMINAL = ("cancelled", "expired", "completed", "paid", "rejected")


class Problem(Exception):
    pass


def config(scope):
    if scope != "PLATFORM":
        try:
            org_id = int(scope)
        except (TypeError, ValueError):
            org_id = None
        if org_id:
            row = GatewayConfig.objects.filter(org_id=org_id).first()
            if row and row.is_complete():
                try:
                    return (
                        row.key_id,
                        crypto.decrypt_secret(row.key_secret_enc),
                        crypto.decrypt_secret(row.webhook_secret_enc),
                    )
                except crypto.CryptoError as e:
                    logger.error("gateway_config_decrypt_error org=%s err=%s", org_id, e)
                    return ("", "", "")
    prefix = f"RZP_{scope}_"
    return tuple(os.getenv(prefix + k, "") for k in ["KEY", "SECRET", "WEBHOOK"])


def enabled(scope):
    return all(config(scope))


def active(org):
    return Checkout.objects.filter(
        org=org, student=None, status="active", until__gt=now()
    ).first()


def capacity(org):
    sub = active(org)
    return PLANS[sub.plan][1] if sub else 30


def balance(student):
    return student.net_fee() - (
        Payment.objects.filter(student=student, voided=False).aggregate(
            paid=Sum("amount")
        )["paid"]
        or 0
    )


def api(scope, path, body=None):
    if (
        config(scope)[0].startswith("rzp_live_")
        and os.getenv("ENABLE_LIVE_PAYMENTS") != "1"
    ):
        raise Problem("Live mode is disabled.")
    if not enabled(scope):
        raise Problem("Razorpay is not configured.")
    key, secret, _ = config(scope)
    try:
        res = requests.request(
            "GET" if body is None else "POST",
            "https://api.razorpay.com/v1/" + path,
            auth=(key, secret),
            json=body,
            timeout=10,
            allow_redirects=False,
        )
        if not 200 <= res.status_code < 300:
            logger.warning(
                "razorpay_http_error scope=%s status=%s", scope, res.status_code
            )
            raise Problem(
                "Razorpay did not confirm the request. Check the dashboard before retrying."
            )
        return res.json()
    except (requests.RequestException, ValueError) as e:
        logger.warning("razorpay_request_error scope=%s err=%s", scope, type(e).__name__)
        raise Problem(
            "Gateway unavailable. Verify the transaction before retrying."
        ) from e


def start(member, student=None, plan=""):
    scope = member.org_id if student else "PLATFORM"
    if not enabled(scope):
        raise Problem("Gateway not configured.")
    if not student and plan not in PLANS:
        raise Problem("Invalid plan.")
    plan_id = ""
    if not student:
        plan_id = os.getenv("RZP_PLAN_" + plan.upper(), "")
        if not re.fullmatch(r"plan_[A-Za-z0-9]+", plan_id):
            raise Problem("Set a monthly Razorpay plan ID.")
        info = api(scope, "plans/" + plan_id)
        item = info.get("item", {})
        if (
            info.get("period"),
            info.get("interval"),
            item.get("currency"),
            item.get("amount"),
        ) != ("monthly", 1, "INR", PLANS[plan][0] * 100):
            raise Problem("Monthly price mismatch. Check the configured plan.")
    with transaction.atomic():
        org = Institute.objects.select_for_update().get(pk=member.org_id)
        if student:
            student = Student.objects.select_for_update().get(
                pk=student.pk, batch__org=org
            )
            amount = balance(student)
            if amount <= 0:
                raise Problem("No outstanding balance.")
        else:
            amount, limit = PLANS[plan]
            if (
                Student.objects.filter(batch__org=org, archived=False).count()
                > limit
            ):
                raise Problem("Select a larger plan.")
        if (
            Checkout.objects.filter(org=org, student=student)
            .exclude(status__in=TERMINAL)
            .exists()
        ):
            raise Problem("An existing request is open. Check its status below.")
        c = Checkout.objects.create(
            org=org,
            student=student,
            amount=amount,
            actor=member.user,
            plan=plan,
            plan_id=plan_id,
            reference=uuid.uuid4(),
        )
    try:
        if student:
            response = api(
                scope,
                "payment_links",
                dict(
                    amount=amount * 100,
                    currency="INR",
                    reference_id=c.reference.hex,
                    accept_partial=False,
                    description="Course fee",
                    expire_by=int((now() + timedelta(hours=1)).timestamp()),
                ),
            )
        else:
            response = api(
                scope,
                "subscriptions",
                dict(
                    plan_id=plan_id,
                    total_count=12,
                    quantity=1,
                    customer_notify=0,
                    notes={"reference": c.reference.hex},
                ),
            )
        c.remote = response.get("id", "")
        c.url = response.get("short_url", "")
        parsed = urlparse(c.url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in ("rzp.io", "rzp.in", "razorpay.com")
            or not re.fullmatch(
                ("plink_" if student else "sub_") + "[A-Za-z0-9]+", c.remote
            )
        ):
            raise Problem("Unexpected gateway response.")
    except (Problem, ValueError, TypeError, AttributeError) as e:
        Checkout.objects.filter(pk=c.pk).update(status="review")
        raise Problem(
            "Request unconfirmed. Reconcile reference "
            + c.reference.hex
            + " with Razorpay before retrying."
        ) from e
    c.status = "created"
    c.save()
    Event.objects.create(org=org, actor=member.user, label=f"Checkout #{c.pk} created")
    return c


@transaction.atomic
def sync(pk, action="refresh"):
    """Read canonical gateway state even if an old webhook arrives after a newer one."""
    c = Checkout.objects.select_for_update().get(pk=pk)
    if c.status in TERMINAL:
        return
    if not c.remote:
        raise Problem("Manual reconciliation required.")
    fee = bool(c.student_id)
    if action == "cancel" and (fee or c.status != "active" or c.cancel_pending):
        raise Problem("Cancellation unavailable.")
    path = ("payment_links/" if fee else "subscriptions/") + c.remote
    data = api(
        c.org_id if fee else "PLATFORM",
        path + "/cancel" if action == "cancel" else path,
        {"cancel_at_cycle_end": 1} if action == "cancel" else None,
    )
    if data.get("id") != c.remote:
        raise Problem("Unexpected ID.")
    c.status = data["status"]
    if fee:
        if (
            data.get("currency") != "INR"
            or data.get("amount") != c.amount * 100
            or data.get("reference_id") != c.reference.hex
        ):
            raise Problem("Payment mismatch.")
        if c.status == "paid" and data.get("amount_paid") != c.amount * 100:
            raise Problem("Amount mismatch.")
    else:
        if data.get("plan_id") != c.plan_id or data.get("quantity") != 1:
            raise Problem("Plan mismatch.")
        c.until = (
            datetime.fromtimestamp(data["current_end"], tz=timezone.utc)
            if data.get("current_end")
            else None
        )
        if action == "cancel":
            c.cancel_pending = True
    if fee and c.status == "paid" and not c.receipt_id:
        student = Student.objects.select_for_update().get(
            pk=c.student_id, batch__org=c.org
        )
        if balance(student) < c.amount:
            c.status = "review"
        else:
            c.receipt = Payment.objects.create(
                student=student,
                amount=c.amount,
                method="Razorpay",
                by=c.actor,
                token=c.reference,
            )
    c.save()
    Event.objects.create(org=c.org, label=f"Checkout #{c.pk} • {c.status}")


@csrf_exempt
@require_POST
def webhook(request, scope):
    if not re.fullmatch("PLATFORM|[1-9][0-9]{0,15}", scope):
        return HttpResponse(status=404)
    secret = config(scope)[2]
    signature = request.headers.get("X-Razorpay-Signature", "")
    if (
        not secret
        or not re.fullmatch("[a-fA-F0-9]{64}", signature)
        or not hmac.compare_digest(
            hmac.digest(secret.encode(), request.body, "sha256").hex(), signature
        )
    ):
        logger.warning("razorpay_webhook_invalid_signature scope=%s", scope)
        return HttpResponse(status=403)
    try:
        kind = "subscription" if scope == "PLATFORM" else "payment_link"
        event = json.loads(request.body)
        if not event["event"].startswith(kind + "."):
            return HttpResponse(status=204)
        rid = event["payload"][kind]["entity"]["id"]
        if not isinstance(rid, str) or not rid:
            raise ValueError
        qs = Checkout.objects.filter(remote=rid)
        c = (
            qs.filter(student=None)
            if scope == "PLATFORM"
            else qs.filter(org_id=int(scope), student__isnull=False)
        ).first()
        if not c:
            return HttpResponse(status=404)
        sync(c.pk)
    except (KeyError, TypeError, ValueError, AttributeError):
        return HttpResponse(status=400)
    except Problem as e:
        logger.error("razorpay_webhook_sync_error scope=%s err=%s", scope, e)
        return HttpResponse(status=503)
    return HttpResponse(status=204)
