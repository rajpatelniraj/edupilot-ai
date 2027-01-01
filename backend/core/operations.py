import logging
import os
import re
import uuid
from datetime import timedelta

import requests
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.timezone import now
from django.views.decorators.http import require_POST

from . import gateway as g
from .models import Checkout, Consent, Delivery, Event, Member, Student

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
        elif op in ("bulk_send", "absent_alert"):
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
        plans=g.PLANS.items(),
        limit=g.capacity(org),
        fee_on=g.enabled(org.pk),
        sub_on=g.enabled("PLATFORM"),
        token=uuid.uuid4(),
    )
    if owner:
        ctx.update(
            consents=Consent.objects.filter(student__batch__org=org)
            .select_related("student")
            .order_by("-pk")[:15],
            events=Event.objects.filter(org=org)
            .select_related("actor")
            .order_by("-pk")[:30],
            sms=all(messaging("SMS")),
            wa=all(messaging("WhatsApp")),
        )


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
