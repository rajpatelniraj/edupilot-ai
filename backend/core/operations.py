import logging
import os
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, connection, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.timezone import now
from django.views.decorators.http import require_POST

from . import crypto
from . import gateway as g
from .models import Checkout, Event, GatewayConfig, Member, Student

logger = logging.getLogger(__name__)


def dev_sub_allowed():
    return (
        not settings.PROD
        and os.getenv("ENABLE_LIVE_PAYMENTS") != "1"
        and getattr(settings, "ALLOW_DEV_SUBSCRIPTION", False)
    )


def ready(request):
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1 FROM core_checkout LIMIT 1")
    except DatabaseError:
        return HttpResponse("Unavailable", status=503)
    return HttpResponse("Ready")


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
        elif op == "dev_activate":
            if not owner or not dev_sub_allowed():
                raise Http404
            if r.POST.get("agree") != "yes":
                raise g.Problem("Confirm the billing terms.")
            plan = r.POST.get("plan", "")
            if plan != "Basic" or plan not in g.PLANS:
                raise g.Problem(
                    "Instant preview is available only for the Basic (₹499) plan. Use Razorpay checkout for other plans."
                )
            price, seat_limit = g.PLANS[plan]
            with transaction.atomic():
                active_count = Student.objects.filter(
                    batch__org=m.org, archived=False
                ).count()
                if active_count > seat_limit:
                    raise g.Problem("Select a larger plan.")
                if (
                    Checkout.objects.filter(org=m.org, student=None)
                    .exclude(status__in=g.TERMINAL)
                    .exclude(remote__startswith="dev_")
                    .exists()
                ):
                    raise g.Problem(
                        "An existing Razorpay request is open. Remove or complete it below first."
                    )
                Checkout.objects.filter(
                    org=m.org,
                    student=None,
                    status="active",
                    remote__startswith="dev_",
                ).update(status="cancelled", cancel_pending=False)
                c = Checkout.objects.create(
                    org=m.org,
                    student=None,
                    amount=price,
                    actor=r.user,
                    plan=plan,
                    plan_id="dev_preview",
                    remote=f"dev_{uuid.uuid4().hex[:16]}",
                    status="active",
                    until=now() + timedelta(days=30),
                    reference=uuid.uuid4(),
                )
                Event.objects.create(
                    org=m.org,
                    actor=r.user,
                    label=f"Dev preview subscription #{c.pk} activated ({plan}, 30 days, no charge)",
                )
            messages.success(
                r,
                f"{plan} plan activated for 30 days (Dev Preview — no payment charged).",
            )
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
        elif op == "pay":
            s = get_object_or_404(students, pk=number(r, "student"))
            g.start(m, student=s)
        elif op in ("refresh", "cancel"):
            if op == "cancel" and r.POST.get("agree") != "yes":
                raise g.Problem("Confirm cancellation.")
            qs = Checkout.objects.filter(org=m.org)
            if not owner:
                qs = qs.filter(student__in=students)
            c = get_object_or_404(qs, pk=number(r, "checkout"))
            if c.remote and c.remote.startswith("dev_"):
                if op == "refresh":
                    messages.info(
                        r, "Dev preview subscription is active locally (no Razorpay sync needed)."
                    )
                else:
                    c.status = "cancelled"
                    c.cancel_pending = False
                    c.save(update_fields=["status", "cancel_pending"])
                    Event.objects.create(
                        org=m.org,
                        actor=r.user,
                        label=f"Dev preview subscription #{c.pk} cancelled ({c.plan})",
                    )
                    messages.success(r, f"Dev preview subscription #{c.pk} cancelled.")
            else:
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
        dev_sub_on=dev_sub_allowed(),
    )
    if owner:
        gw_cfg = GatewayConfig.objects.filter(org=org).first()
        ctx.update(
            gw_cfg=gw_cfg,
            show_gateway_settings=getattr(settings, "SHOW_GATEWAY_SETTINGS", False),
            webhook_url=(
                (settings.SITE_URL + f"/hooks/razorpay/{org.pk}/")
                if settings.SITE_URL
                else f"/hooks/razorpay/{org.pk}/"
            ),
            events=Event.objects.filter(org=org)
            .select_related("actor")
            .order_by("-pk")[:30],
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
