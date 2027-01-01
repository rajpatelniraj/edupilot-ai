"""Email OTP zero-password login and Google OAuth 2.0 (PKCE + state + nonce) views."""

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import timedelta
from urllib.parse import urlencode

import requests
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone as tz
from django.views.decorators.http import require_POST

from .common import client_ip, limited
from .models import EmailOTP, Event, Member

logger = logging.getLogger(__name__)
OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SESSION_KEY = "google_oauth"
GOOGLE_MAX_AGE_SECS = 600


def google_enabled():
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def _hash_otp(otp_id, code):
    msg = f"{otp_id}:{code}".encode("utf-8")
    return hmac.new(settings.SECRET_KEY.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _decode_jwt_payload(id_token):
    parts = (id_token or "").split(".")
    if len(parts) != 3:
        raise ValueError("Malformed ID token")
    b64 = parts[1] + "=" * (-len(parts[1]) % 4)
    return json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))


def issue_email_otp(user, email, purpose="login"):
    """Create a single-use HMAC-SHA256 hashed 6-digit OTP and email it."""
    email = email.strip().lower()
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        EmailOTP.objects.filter(user=user, purpose=purpose, used=False).update(used=True)
        otp = EmailOTP.objects.create(
            user=user,
            email=email,
            code_hash="pending",
            purpose=purpose,
            expires_at=tz.now() + timedelta(minutes=OTP_TTL_MINUTES),
        )
        otp.code_hash = _hash_otp(otp.pk, code)
        otp.save(update_fields=["code_hash"])
    if purpose == "verify":
        subject = "Verify your EduPilot AI email"
        body = (
            f"Welcome to EduPilot AI! Your 6-digit email verification code is: {code}\n\n"
            f"It expires in {OTP_TTL_MINUTES} minutes. "
            "If you did not create this account, you can safely ignore this email."
        )
    else:
        subject = "Your EduPilot AI login code"
        body = (
            f"Your 6-digit sign-in code is: {code}\n\n"
            f"It expires in {OTP_TTL_MINUTES} minutes. "
            "If you did not request this, you can safely ignore this email."
        )
    send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [email], fail_silently=False)
    logger.info("email_otp_sent user=%s purpose=%s", user.pk, purpose)
    return otp


class VerifyOTPForm(forms.Form):
    code = forms.RegexField(
        regex=r"^[0-9]{6}$",
        label="6-Digit Verification Code",
        error_messages={"invalid": "Enter the 6-digit numeric code from your email."},
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "maxlength": "6",
                "placeholder": "000000",
                "class": "otp-input",
            }
        ),
    )


class OTPRequestForm(forms.Form):
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(
            attrs={"placeholder": "you@institute.com", "autocomplete": "email"}
        ),
    )


class OTPVerifyForm(forms.Form):
    email = forms.EmailField(
        label="Email Address",
        widget=forms.EmailInput(
            attrs={"placeholder": "you@institute.com", "autocomplete": "email"}
        ),
    )
    code = forms.RegexField(
        regex=r"^[0-9]{6}$",
        label="6-Digit Login Code",
        error_messages={"invalid": "Enter the 6-digit numeric code from your email."},
        widget=forms.TextInput(
            attrs={
                "inputmode": "numeric",
                "autocomplete": "one-time-code",
                "maxlength": "6",
                "placeholder": "000000",
                "class": "otp-input",
            }
        ),
    )


def otp_request(r):
    if r.user.is_authenticated:
        return redirect("/")
    form = OTPRequestForm(r.POST or None)
    if r.method == "POST":
        if limited("otp-req-ip:" + client_ip(r), 8):
            messages.error(r, "Too many OTP requests. Try again in five minutes.")
            return render(
                r,
                "auth_otp.html",
                dict(form=form, step="request", google_on=google_enabled()),
                status=429,
            )
        if form.is_valid():
            email = form.cleaned_data["email"].strip().lower()
            if limited("otp-req-em:" + email, 4):
                messages.error(r, "Too many requests for this email. Wait five minutes.")
                return render(
                    r,
                    "auth_otp.html",
                    dict(form=form, step="request", google_on=google_enabled()),
                    status=429,
                )
            # Constant neutral response prevents user enumeration.
            matches = list(
                User.objects.filter(email__iexact=email, is_active=True, is_superuser=False)[:2]
            )
            if len(matches) == 1:
                user = matches[0]
                member = Member.objects.select_related("org").filter(user=user).first()
                if member and member.org.enabled:
                    issue_email_otp(user, email, purpose="login")
            elif len(matches) > 1:
                logger.warning("email_otp_ambiguous_email")
            r.session["otp_email"] = email
            messages.info(
                r,
                "If an account matches that email, a 6-digit code has been sent.",
            )
            return redirect("otp_verify")
    return render(
        r,
        "auth_otp.html",
        dict(form=form, step="request", google_on=google_enabled()),
    )


def otp_verify(r):
    if r.user.is_authenticated:
        return redirect("/")
    initial_email = r.session.get("otp_email", "")
    form = OTPVerifyForm(r.POST or None, initial={"email": initial_email})
    if r.method == "POST":
        if limited("otp-ver-ip:" + client_ip(r), 20):
            messages.error(r, "Too many attempts. Try again in five minutes.")
            return render(
                r,
                "auth_otp.html",
                dict(form=form, step="verify", google_on=google_enabled()),
                status=429,
            )
        if form.is_valid():
            email = form.cleaned_data["email"].strip().lower()
            code = form.cleaned_data["code"].strip()
            with transaction.atomic():
                otp = (
                    EmailOTP.objects.select_for_update()
                    .select_related("user")
                    .filter(email=email, purpose="login", used=False)
                    .first()
                )
                if not otp or otp.expires_at < tz.now():
                    if otp:
                        otp.used = True
                        otp.save(update_fields=["used"])
                    form.add_error("code", "Code is invalid or expired. Request a new one.")
                elif otp.attempts >= OTP_MAX_ATTEMPTS:
                    otp.used = True
                    otp.save(update_fields=["used"])
                    form.add_error("code", "Too many wrong attempts. Request a new code.")
                else:
                    expected = _hash_otp(otp.pk, code)
                    if not hmac.compare_digest(expected, otp.code_hash):
                        otp.attempts += 1
                        if otp.attempts >= OTP_MAX_ATTEMPTS:
                            otp.used = True
                        otp.save(update_fields=["attempts", "used"])
                        form.add_error("code", "Incorrect code. Check your email and retry.")
                    else:
                        member = (
                            Member.objects.select_related("org")
                            .filter(user=otp.user)
                            .first()
                        )
                        if not otp.user.is_active or otp.user.is_superuser or not member or not member.org.enabled:
                            otp.used = True
                            otp.save(update_fields=["used"])
                            form.add_error(None, "Account cannot sign in right now.")
                        else:
                            otp.used = True
                            otp.save(update_fields=["used"])
                            if not member.email_verified:
                                member.email_verified = True
                                member.save(update_fields=["email_verified"])
                            r.session.pop("otp_email", None)
                            login(r, otp.user)
                            Event.objects.create(
                                org=member.org,
                                actor=otp.user,
                                label="Email OTP sign-in",
                            )
                            return redirect("/")
    return render(
        r,
        "auth_otp.html",
        dict(form=form, step="verify", google_on=google_enabled()),
    )


@login_required
def verify_email_otp(r):
    member = get_object_or_404(Member, user=r.user, org__enabled=True)
    email = (r.user.email or "").strip().lower()
    if not email:
        messages.error(r, "Add an email address first to verify your account.")
        return redirect("/password/")
    if member.email_verified:
        messages.info(r, "Your email address is already verified.")
        return redirect("/")
    form = VerifyOTPForm(r.POST or None)
    if r.method == "POST":
        if limited("otp-vfy-ip:" + client_ip(r), 20):
            messages.error(r, "Too many attempts. Try again in five minutes.")
            return render(
                r,
                "auth_otp.html",
                dict(form=form, step="verify_email", verify_email=email),
                status=429,
            )
        if form.is_valid():
            code = form.cleaned_data["code"].strip()
            with transaction.atomic():
                otp = (
                    EmailOTP.objects.select_for_update()
                    .filter(user=r.user, email=email, purpose="verify", used=False)
                    .first()
                )
                if not otp or otp.expires_at < tz.now():
                    if otp:
                        otp.used = True
                        otp.save(update_fields=["used"])
                    form.add_error("code", "Code is invalid or expired. Click Resend Code.")
                elif otp.attempts >= OTP_MAX_ATTEMPTS:
                    otp.used = True
                    otp.save(update_fields=["used"])
                    form.add_error("code", "Too many wrong attempts. Click Resend Code.")
                elif not hmac.compare_digest(_hash_otp(otp.pk, code), otp.code_hash):
                    otp.attempts += 1
                    if otp.attempts >= OTP_MAX_ATTEMPTS:
                        otp.used = True
                    otp.save(update_fields=["attempts", "used"])
                    form.add_error("code", "Incorrect code. Check your email and retry.")
                else:
                    otp.used = True
                    otp.save(update_fields=["used"])
                    member.email_verified = True
                    member.save(update_fields=["email_verified"])
                    Event.objects.create(
                        org=member.org,
                        actor=r.user,
                        label="Email verified via OTP",
                    )
                    messages.success(r, "Email verified successfully! Welcome to EduPilot AI.")
                    return redirect("/")
    return render(
        r,
        "auth_otp.html",
        dict(form=form, step="verify_email", verify_email=email),
    )


@login_required
@require_POST
def resend_verify_otp(r):
    member = get_object_or_404(Member, user=r.user, org__enabled=True)
    email = (r.user.email or "").strip().lower()
    if not email:
        messages.error(r, "Add an email address first.")
        return redirect("/password/")
    if member.email_verified:
        messages.info(r, "Your email is already verified.")
        return redirect("/")
    if limited(f"otp-res-u:{r.user.pk}", 4) or limited("otp-res-ip:" + client_ip(r), 10):
        messages.error(r, "Too many OTP requests. Try again in five minutes.")
        return redirect("verify_email_otp")
    try:
        issue_email_otp(r.user, email, purpose="verify")
    except Exception:
        logger.exception("signup_verify_otp_resend_failed user=%s", r.user.pk)
        messages.error(r, "Could not send verification email right now. Please retry shortly.")
        return redirect("verify_email_otp")
    messages.success(r, f"A fresh 6-digit verification code has been sent to {email}.")
    return redirect("verify_email_otp")


def _google_redirect_uri(r):
    base = settings.SITE_URL or r.build_absolute_uri("/")[:-1]
    return f"{base}/auth/google/callback/"


def google_start(r):
    if r.user.is_authenticated:
        return redirect("/")
    if not google_enabled():
        messages.warning(
            r,
            "Google Sign-In is not configured yet. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend/.env.",
        )
        return redirect("/login/")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    r.session[GOOGLE_SESSION_KEY] = {
        "state": state,
        "nonce": nonce,
        "verifier": verifier,
        "ts": int(time.time()),
    }
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": _google_redirect_uri(r),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    }
    return redirect(GOOGLE_AUTH_URL + "?" + urlencode(params))


def google_callback(r):
    if not google_enabled():
        return redirect("/login/")
    if limited("google-cb:" + client_ip(r), 20):
        messages.error(r, "Too many Google sign-in attempts. Try again shortly.")
        return redirect("/login/")
    if r.GET.get("error"):
        messages.warning(r, "Google sign-in was cancelled.")
        return redirect("/login/")

    saved = r.session.pop(GOOGLE_SESSION_KEY, None)
    state = r.GET.get("state", "")
    code = r.GET.get("code", "")
    if (
        not saved
        or not state
        or not code
        or not hmac.compare_digest(saved.get("state", ""), state)
        or (int(time.time()) - int(saved.get("ts", 0))) > GOOGLE_MAX_AGE_SECS
    ):
        logger.warning("google_oauth_invalid_state")
        messages.error(r, "Google sign-in session expired or invalid. Please retry.")
        return redirect("/login/")

    try:
        res = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": _google_redirect_uri(r),
                "grant_type": "authorization_code",
                "code_verifier": saved["verifier"],
            },
            timeout=10,
            allow_redirects=False,
        )
        if res.status_code != 200:
            logger.warning("google_token_exchange_failed status=%s", res.status_code)
            raise ValueError("Token exchange failed")
        data = res.json()
        claims = _decode_jwt_payload(data.get("id_token", ""))
    except (requests.RequestException, ValueError, KeyError, json.JSONDecodeError) as e:
        logger.warning("google_oauth_error err=%s", type(e).__name__)
        messages.error(r, "Could not verify your Google sign-in. Please retry.")
        return redirect("/login/")

    now_ts = int(time.time())
    iss = claims.get("iss", "")
    aud = claims.get("aud", "")
    exp = int(claims.get("exp") or 0)
    nonce = claims.get("nonce", "")
    sub = (claims.get("sub") or "").strip()
    email = (claims.get("email") or "").strip().lower()
    email_verified = claims.get("email_verified") in (True, "true")

    if (
        iss not in ("https://accounts.google.com", "accounts.google.com")
        or aud != settings.GOOGLE_CLIENT_ID
        or exp <= now_ts
        or not hmac.compare_digest(nonce, saved["nonce"])
        or not sub
        or not email
        or not email_verified
        or not re.fullmatch(r"[A-Za-z0-9._\-]{1,80}", sub)
    ):
        logger.warning("google_id_token_rejected")
        messages.error(r, "Google account verification failed.")
        return redirect("/login/")

    member = (
        Member.objects.select_related("user", "org")
        .filter(google_sub=sub)
        .first()
    )
    if not member:
        matches = list(
            Member.objects.select_related("user", "org").filter(
                user__email__iexact=email,
                user__is_active=True,
                user__is_superuser=False,
            )[:2]
        )
        if len(matches) == 0:
            messages.error(
                r,
                "No EduPilot AI account is linked to this Google email. Sign up first or add your email in account settings.",
            )
            return redirect("/login/")
        if len(matches) > 1:
            messages.error(
                r,
                "Multiple accounts share this email. Please sign in with your username.",
            )
            return redirect("/login/")
        member = matches[0]
        member.google_sub = sub
        member.email_verified = True
        member.save(update_fields=["google_sub", "email_verified"])

    if not member.user.is_active or member.user.is_superuser or not member.org.enabled:
        messages.error(r, "This account is disabled or cannot use Google sign-in.")
        return redirect("/login/")

    login(r, member.user)
    Event.objects.create(org=member.org, actor=member.user, label="Google sign-in")
    return redirect("/")


@login_required
@require_POST
def google_unlink(r):
    member = get_object_or_404(Member, user=r.user)
    member.google_sub = None
    member.save(update_fields=["google_sub"])
    Event.objects.create(org=member.org, actor=r.user, label="Google account unlinked")
    messages.success(r, "Google account unlinked.")
    return redirect("/password/")
