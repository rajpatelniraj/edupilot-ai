import base64
import hashlib
import hmac
import logging
import os
import re
import uuid
from datetime import timedelta

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.timezone import now
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import crypto
from . import gateway as g
from .models import Checkout, Consent, Delivery, Event, GatewayConfig, Member, Student

logger = logging.getLogger(__name__)


def ready(request):
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM core_checkout LIMIT 1")
    except DatabaseError:
        return HttpResponse("Unavailable", status=503)
    return HttpResponse("Ready")


def messaging(channel):
    keys = [
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_" + channel.upper() + "_FROM",
    ]
    if channel == "WhatsApp":
        keys.append("TWILIO_WHATSAPP_CONTENT_SID")
    else:
        keys.append("TWILIO_SMS_BODY")
    return [os.getenv(k, "") for k in keys]


def has_consent(s, ch):
    last = Consent.objects.filter(student=s, channel=ch).order_by("-pk").first()
    return last and last.allowed and last.phone == s.phone


def notify(m, s, ch, token, kind="fee", custom_body=""):
    cfg = messaging(ch)
    if not all(cfg):
        raise g.Problem("Configure messaging credentials and approved template first.")
    with transaction.atomic():
        s = Student.objects.select_for_update().get(pk=s.pk, batch__org=m.org)
        if not has_consent(s, ch):
            raise g.Problem("Record explicit permission for this channel first.")
        if kind == "fee" and g.balance(s) <= 0:
            raise g.Problem("No pending fees.")
        if (
            Delivery.objects.filter(
                student=s,
                channel=ch,
                kind=kind,
                created__gte=now() - timedelta(hours=24),
            )
            .exclude(state="failed")
            .exists()
        ):
            raise g.Problem(f"{kind.title()} alert already requested within 24 hours.")
        delivery, created = Delivery.objects.get_or_create(
            token=token,
            defaults=dict(actor=m.user, student=s, channel=ch, kind=kind),
        )
        if not created:
            raise g.Problem("Duplicate request.")
    sid, auth, sender, template = cfg
    if not re.fullmatch("AC[0-9a-fA-F]{32}", sid):
        delivery.state = "failed"
    else:
        payload = {"From": sender, "To": "+91" + s.phone}
        if settings.SITE_URL:
            payload["StatusCallback"] = settings.SITE_URL + "/hooks/twilio/"
        if ch == "WhatsApp":
            payload.update(To="whatsapp:+91" + s.phone, ContentSid=template)
        else:
            payload["Body"] = custom_body or template
        try:
            res = requests.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                data=payload,
                auth=(sid, auth),
                timeout=10,
                allow_redirects=False,
            )
            if res.status_code == 201:
                delivery.remote = res.json()["sid"]
                delivery.state = "accepted"
            else:
                logger.warning(
                    "twilio_send_error channel=%s status=%s", ch, res.status_code
                )
                delivery.state = "failed" if 400 <= res.status_code < 500 else "unknown"
        except (requests.RequestException, ValueError, KeyError) as e:
            logger.warning(
                "twilio_request_error channel=%s err=%s", ch, type(e).__name__
            )
            delivery.state = "unknown"
    delivery.save()
    Event.objects.create(
        org=m.org,
        actor=m.user,
        label=f"{ch} {kind} alert #{delivery.pk} • {delivery.state}",
    )
    return delivery.state


def bulk_fee_notify(m, students_qs, ch):
    sent = skipped = 0
    for s in students_qs:
        if g.balance(s) <= 0 or not has_consent(s, ch):
            skipped += 1
            continue
        try:
            notify(m, s, ch, uuid.uuid4(), kind="fee")
            sent += 1
        except g.Problem:
            skipped += 1
    return sent, skipped


def parse_mcqs(text):
    """Parse structured MCQs produced by local_study or OpenAI into Question dicts."""
    blocks = re.split(r"\n\s*\n+", text.strip())
    ans_match = re.search(
        r"(?:Answers|उत्तर)\s*[•:\-]\s*(.+)$", text.strip(), flags=re.IGNORECASE
    )
    answer_list = (
        [x.strip() for x in ans_match.group(1).split(",") if x.strip()]
        if ans_match
        else []
    )
    parsed = []
    for block in blocks:
        m = re.match(
            r"^\s*\d+[.)]\s*(.+?)\n\s*A[.)]\s*(.+?)\s+B[.)]\s*(.+?)\s+C[.)]\s*(.+?)\s+D[.)]\s*(.+?)\s*$",
            block.strip(),
            flags=re.DOTALL,
        )
        if not m:
            continue
        prompt, a, b, c, d = (x.strip()[:1000] for x in m.groups())
        idx = len(parsed)
        key = "A"
        if idx < len(answer_list):
            ans = answer_list[idx]
            if ans.upper() in ("A", "B", "C", "D"):
                key = ans.upper()
            else:
                for letter, opt in zip("ABCD", [a, b, c, d]):
                    if opt.lower() == ans.lower():
                        key = letter
                        break
        parsed.append(dict(prompt=prompt, a=a[:200], b=b[:200], c=c[:200], d=d[:200], key=key))
    return parsed


def scope(r):
    m = get_object_or_404(Member, user=r.user, org__enabled=True)
    students = Student.objects.filter(batch__org=m.org)
    if m.role in ("Parent", "Student"):
        students = students.filter(pk=m.child_id)
    elif m.role != "Owner":
        raise Http404
    return m, students


@login_required
@require_POST
def action(r):
    m, students = scope(r)
    students = students.filter(archived=False)
    op = r.POST.get("op", "")
    owner = m.role == "Owner"
    if not owner and op not in ("pay", "refresh"):
        raise Http404
    try:
        if op == "subscribe":
            if r.POST.get("agree") != "yes":
                raise g.Problem("Confirm the billing terms.")
            g.start(m, plan=r.POST.get("plan", ""))
        elif op == "save_gateway":
            if not owner:
                raise Http404
            key_id = (r.POST.get("key_id") or "").strip()
            key_secret = (r.POST.get("key_secret") or "").strip()
            webhook_secret = (r.POST.get("webhook_secret") or "").strip()
            if not re.fullmatch(r"rzp_(test|live)_[A-Za-z0-9]+", key_id):
                raise g.Problem("Enter a valid Razorpay Key ID (rzp_test_... or rzp_live_...).")
            existing_cfg = GatewayConfig.objects.filter(org=m.org).first()
            try:
                sec_enc = (
                    crypto.encrypt_secret(key_secret)
                    if key_secret
                    else (existing_cfg.key_secret_enc if existing_cfg else "")
                )
                hook_enc = (
                    crypto.encrypt_secret(webhook_secret)
                    if webhook_secret
                    else (existing_cfg.webhook_secret_enc if existing_cfg else "")
                )
            except crypto.CryptoError as e:
                raise g.Problem(str(e))
            if not sec_enc or not hook_enc:
                raise g.Problem("Enter both Key Secret and Webhook Secret.")
            GatewayConfig.objects.update_or_create(
                org=m.org,
                defaults=dict(
                    key_id=key_id,
                    key_secret_enc=sec_enc,
                    webhook_secret_enc=hook_enc,
                    updated_by=r.user,
                ),
            )
            Event.objects.create(
                org=m.org, actor=r.user, label="Razorpay credentials updated (encrypted)"
            )
            messages.success(r, "Razorpay credentials saved securely.")
        elif op == "remove_gateway":
            if not owner:
                raise Http404
            GatewayConfig.objects.filter(org=m.org).delete()
            Event.objects.create(
                org=m.org, actor=r.user, label="Razorpay credentials removed"
            )
            messages.success(r, "Stored Razorpay credentials removed.")
        elif op in ("bulk_send", "absent_alert", "bulk_absent_alert"):
            if r.POST.get("agree") != "yes":
                raise g.Problem("Confirm consent before sending alerts.")
            ch = r.POST.get("channel")
            if ch not in ["SMS", "WhatsApp"]:
                raise Http404
            if op == "bulk_send":
                sent, skipped = bulk_fee_notify(m, students, ch)
                messages.info(
                    r, f"Bulk reminder finished • {sent} sent, {skipped} skipped."
                )
            elif op == "bulk_absent_alert":
                from .models import Attendance

                day_str = r.POST.get("day", "")
                batch_id = r.POST.get("batch", "")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day_str):
                    raise g.Problem("Invalid date.")
                absent_qs = students.filter(
                    attendance__day=day_str, attendance__present=False
                ).distinct()
                if batch_id.isdecimal():
                    absent_qs = absent_qs.filter(batch_id=int(batch_id))
                sent = skipped = 0
                for s in absent_qs:
                    if not has_consent(s, ch):
                        skipped += 1
                        continue
                    try:
                        notify(
                            m,
                            s,
                            ch,
                            uuid.uuid4(),
                            kind="absent",
                            custom_body=f"Attendance alert: {s.name} was marked absent on {day_str}.",
                        )
                        sent += 1
                    except g.Problem:
                        skipped += 1
                messages.info(
                    r, f"Absent alerts finished • {sent} sent, {skipped} skipped."
                )
                return redirect(
                    f"/app/Attendance/?day={day_str}"
                    + (f"&batch={batch_id}" if batch_id.isdecimal() else "")
                )
            else:
                s = get_object_or_404(students, pk=number(r, "student"))
                day_str = r.POST.get("day", "")
                msg_text = f"Attendance alert: {s.name} was marked absent on {day_str}."
                state = notify(
                    m, s, ch, uuid.uuid4(), kind="absent", custom_body=msg_text
                )
                messages.info(r, "Absent alert status • " + state)
                return redirect(f"/app/Attendance/?day={day_str}")
        elif op in ("pay", "allow", "revoke", "send"):
            s = get_object_or_404(students, pk=number(r, "student"))
            if op == "pay":
                g.start(m, student=s)
            else:
                ch = r.POST.get("channel")
                if ch not in ["SMS", "WhatsApp"]:
                    raise Http404
                if op == "send":
                    if r.POST.get("agree") != "yes":
                        raise g.Problem("Confirm the recipient before sending.")
                    try:
                        token = uuid.UUID(r.POST.get("token", ""))
                    except ValueError:
                        raise Http404
                    state = notify(m, s, ch, token)
                    messages.info(r, "Reminder status • " + state)
                else:
                    if op == "allow" and r.POST.get("agree") != "yes":
                        raise g.Problem("Confirm recipient opt-in first.")
                    with transaction.atomic():
                        s = Student.objects.select_for_update().get(pk=s.pk)
                        Consent.objects.create(
                            student=s,
                            phone=s.phone,
                            actor=m.user,
                            channel=ch,
                            allowed=op == "allow",
                        )
                        Event.objects.create(
                            org=m.org,
                            actor=m.user,
                            label=f"{ch} {op} • student #{s.pk}",
                        )
        elif op in ("refresh", "cancel"):
            if op == "cancel" and r.POST.get("agree") != "yes":
                raise g.Problem("Confirm cancellation.")
            qs = Checkout.objects.filter(org=m.org)
            if not owner:
                qs = qs.filter(student__in=students)
            c = get_object_or_404(qs, pk=number(r, "checkout"))
            g.sync(c.pk, op)
        elif op == "remove_checkout":
            if not owner:
                raise Http404
            c = get_object_or_404(Checkout, pk=number(r, "checkout"), org=m.org)
            protected = ("active", "paid", "completed", "authenticated")
            if c.receipt_id or c.status in protected:
                raise g.Problem("Paid or active payment requests cannot be removed.")
            gw_scope = m.org_id if c.student_id else "PLATFORM"
            if c.remote and c.status in ("created", "issued", "pending") and g.enabled(gw_scope):
                try:
                    if c.remote.startswith("sub_"):
                        g.api(gw_scope, f"subscriptions/{c.remote}/cancel", {"cancel_at_cycle_end": 0})
                    elif c.remote.startswith("plink_"):
                        g.api(gw_scope, f"payment_links/{c.remote}/cancel", {})
                except g.Problem:
                    logger.warning("checkout_remote_cancel_skipped id=%s", c.pk)
            with transaction.atomic():
                c = get_object_or_404(
                    Checkout.objects.select_for_update(), pk=c.pk, org=m.org
                )
                if c.receipt_id or c.status in protected:
                    raise g.Problem("Paid or active payment requests cannot be removed.")
                cid = c.pk
                target = c.student.name if c.student_id else (c.plan or "Checkout")
                c.delete()
                Event.objects.create(
                    org=m.org,
                    actor=r.user,
                    label=f"Removed unpaid payment request #{cid} ({target})",
                )
            messages.success(r, f"Payment request #{cid} removed.")
        else:
            raise Http404
    except g.Problem as e:
        messages.error(r, str(e))
    return redirect("/app/Billing/")


def number(r, key):
    value = r.POST.get(key, "")
    if not re.fullmatch("[1-9][0-9]{0,15}", value):
        raise Http404
    return int(value)


def panel(ctx, students):
    org = ctx["org"]
    owner = ctx["owner"]
    orders = Checkout.objects.filter(org=org).select_related("student").order_by("-pk")
    if not owner:
        orders = orders.filter(student__in=students)
    from django.db.models import Q, Sum

    rows = list(
        students.annotate(
            paid=Sum("payment__amount", filter=Q(payment__voided=False), default=0)
        )
    )
    for s in rows:
        s.due = s.net_fee() - s.paid
    rows.sort(key=lambda row: -row.due)
    ctx.update(
        students=rows,
        orders=orders[:100],
        orders_qs=orders,
        plans=g.PLANS.items(),
        limit=g.capacity(org),
        fee_on=g.enabled(org.pk),
        sub_on=g.enabled("PLATFORM"),
        token=uuid.uuid4(),
    )
    if owner:
        gw_cfg = GatewayConfig.objects.filter(org=org).first()
        ctx.update(
            gw_cfg=gw_cfg,
            webhook_url=(
                (settings.SITE_URL + f"/hooks/razorpay/{org.pk}/")
                if settings.SITE_URL
                else f"/hooks/razorpay/{org.pk}/"
            ),
            consents=Consent.objects.filter(student__batch__org=org)
            .select_related("student")
            .order_by("-pk")[:15],
            deliveries=Delivery.objects.filter(student__batch__org=org)
            .select_related("student")
            .order_by("-pk")[:20],
            events=Event.objects.filter(org=org)
            .select_related("actor")
            .order_by("-pk")[:30],
            sms=all(messaging("SMS")),
            wa=all(messaging("WhatsApp")),
        )


TWILIO_STATUS_ORDER = {
    "pending": 0,
    "accepted": 1,
    "queued": 1,
    "sending": 2,
    "sent": 3,
    "undelivered": 4,
    "failed": 4,
    "delivered": 5,
}


def twilio_signature(auth_token, url, params):
    payload = url + "".join(f"{k}{params[k]}" for k in sorted(params.keys()))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


@csrf_exempt
@require_POST
def twilio_webhook(request):
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    sig = request.headers.get("X-Twilio-Signature", "")
    if not auth_token or not sig:
        return HttpResponse(status=403)
    full_url = (
        settings.SITE_URL + request.get_full_path()
        if settings.SITE_URL
        else request.build_absolute_uri()
    )
    params = {k: request.POST.get(k, "") for k in request.POST.keys()}
    expected = twilio_signature(auth_token, full_url, params)
    if not hmac.compare_digest(expected, sig):
        logger.warning("twilio_webhook_invalid_signature")
        return HttpResponse(status=403)
    sid = params.get("MessageSid", "")
    status = params.get("MessageStatus", "").lower()
    if not sid or status not in TWILIO_STATUS_ORDER:
        return HttpResponse(status=400)
    with transaction.atomic():
        d = (
            Delivery.objects.select_for_update()
            .select_related("student__batch")
            .filter(remote=sid)
            .first()
        )
        if not d:
            return HttpResponse(status=404)
        current_rank = TWILIO_STATUS_ORDER.get(d.state, 0)
        new_rank = TWILIO_STATUS_ORDER[status]
        if new_rank >= current_rank:
            d.state = status
            d.save(update_fields=["state"])
            Event.objects.create(
                org_id=d.student.batch.org_id,
                label=f"{d.channel} delivery #{d.pk} • {status}",
            )
    return HttpResponse(status=204)


def local_study(content, task, lang):
    """Extractive fallback, deterministic and local. No API calls."""
    paragraphs = [
        x.strip() for x in re.split(r"(?<=[.!?।])\s+|\n+", content) if x.strip()
    ]
    hi = lang == "Hindi"
    label = "ऑफलाइन अभ्यास • AI बंद है" if hi else "Offline study tools • no AI call"
    if task.startswith("Create"):
        tasks = (
            [
                "मुख्य बातें लिखें",
                "उदाहरण खोजें",
                "सवाल हल करें",
                "गलतियाँ सुधारें",
                "बिना नोट्स समझाएँ",
                "समय बाँधकर अभ्यास करें",
                "दोहराएँ",
            ]
            if hi
            else [
                "List key ideas",
                "Find examples",
                "Solve problems",
                "Correct mistakes",
                "Explain from memory",
                "Timed practice",
                "Review",
            ]
        )
        result = "\n".join(
            f"{i + 1}. {t} — {paragraphs[i % len(paragraphs)][:120]}"
            for i, t in enumerate(tasks)
        )
    elif task.startswith("Summarize"):
        from collections import Counter

        words = lambda x: re.findall(r"[^\s,.!?।]{4,}", x.lower())
        freq = Counter(words(content))
        keep = sorted(
            sorted(
                range(len(paragraphs)),
                key=lambda i: (
                    -sum(freq[w] for w in set(words(paragraphs[i])))
                    / max(1, len(words(paragraphs[i]))) ** 0.5
                ),
            )[:3]
        )
        result = "\n".join("• " + paragraphs[i] for i in keep)
    elif task.startswith("Draft"):
        terms = list(dict.fromkeys(re.findall(r"[^\s,.!?।]{4,}", content)))
        if len(terms) < 4:
            result = (
                "कम से कम चार अलग शब्दों वाले नोट्स डालें।"
                if hi
                else "Paste full notes with four or more distinct terms."
            )
        else:
            import secrets

            rand = secrets.SystemRandom()
            items = []
            for p in paragraphs:
                possible = [
                    w for w in terms if w in p and w not in [x[0] for x in items]
                ]
                if not possible:
                    continue
                key = max(possible, key=len)
                opts = [key] + rand.sample([x for x in terms if x != key], 3)
                rand.shuffle(opts)
                items.append(
                    (
                        key,
                        p.replace(key, "____")
                        + "\n"
                        + "  ".join(f"{i}. {v}" for i, v in zip("ABCD", opts)),
                    )
                )
                if len(items) == 5:
                    break
            result = (
                "\n\n".join(f"{n}. {v}" for n, (_, v) in enumerate(items, 1))
                + "\n\n"
                + ("उत्तर" if hi else "Answers")
                + " • "
                + ", ".join(x for x, _ in items)
            )
    else:
        result = (
            "सवाल समझाने के लिए AI कनेक्ट करें। ऑफलाइन नोट्स, अभ्यास और योजना उपलब्ध हैं।"
            if hi
            else "Connect AI to explain a doubt. Notes, cloze practice and study plans work locally."
        )
    return label + "\n\n" + result
