"""Firebase Auth (Email + Google Sign-In) ID token RS256 verification and Django session bridge.

Zero private service-account secrets required: verifies RS256 ID tokens against Google's
official cached X.509 certificates using `cryptography` (already installed).
Maps verified Firebase identities only to existing unique, active, non-superuser Members.
"""

import base64
import json
import logging
import re
import time

import requests
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from .common import client_ip, limited
from .models import Event, Member

logger = logging.getLogger(__name__)

FIREBASE_CERTS_URL = (
    "https://www.googleapis.com/robot/v1/metadata/x509/"
    "securetoken@system.gserviceaccount.com"
)
CERTS_CACHE_KEY = "firebase_x509_certs"
MAX_BODY_BYTES = 16 * 1024
CLOCK_SKEW_SECS = 60


class TokenError(Exception):
    """Raised when a Firebase ID token fails structural, signature, or claim validation."""


def firebase_enabled():
    return bool(
        getattr(settings, "FIREBASE_PROJECT_ID", "")
        and getattr(settings, "FIREBASE_API_KEY", "")
        and getattr(settings, "FIREBASE_AUTH_DOMAIN", "")
        and getattr(settings, "FIREBASE_APP_ID", "")
    )


def firebase_web_config():
    if not firebase_enabled():
        return None
    return {
        "apiKey": settings.FIREBASE_API_KEY,
        "authDomain": settings.FIREBASE_AUTH_DOMAIN,
        "projectId": settings.FIREBASE_PROJECT_ID,
        "appId": settings.FIREBASE_APP_ID,
    }


def _b64url_decode(segment):
    padded = segment + "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _fetch_google_certs():
    cached = cache.get(CERTS_CACHE_KEY)
    if isinstance(cached, dict) and cached:
        return cached
    res = requests.get(FIREBASE_CERTS_URL, timeout=10, allow_redirects=False)
    if res.status_code != 200:
        raise TokenError("Unable to fetch Firebase public keys.")
    certs = res.json()
    if not isinstance(certs, dict) or not certs:
        raise TokenError("Invalid Firebase key response.")
    cc = res.headers.get("Cache-Control", "")
    m = re.search(r"max-age=(\d+)", cc)
    ttl = max(300, min(int(m.group(1)), 21600)) if m else 3600
    cache.set(CERTS_CACHE_KEY, certs, timeout=ttl)
    return certs


def verify_firebase_id_token(id_token, project_id=None, certs=None):
    """Verify a Firebase RS256 ID token signature and mandatory security claims."""
    project_id = project_id or getattr(settings, "FIREBASE_PROJECT_ID", "")
    if not project_id:
        raise TokenError("Firebase project is not configured.")
    if not isinstance(id_token, str):
        raise TokenError("Missing ID token.")
    parts = id_token.split(".")
    if len(parts) != 3:
        raise TokenError("Malformed ID token.")

    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        signature = _b64url_decode(parts[2])
    except (ValueError, UnicodeDecodeError) as e:
        raise TokenError("Invalid token encoding.") from e

    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise TokenError("Invalid token payload.")
    if header.get("alg") != "RS256":
        raise TokenError("Unsupported signing algorithm.")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise TokenError("Missing key identifier.")

    cert_map = certs if certs is not None else _fetch_google_certs()
    pem = cert_map.get(kid)
    if not pem and certs is None:
        # One refresh in case Google rotated keys since cache fill.
        cache.delete(CERTS_CACHE_KEY)
        cert_map = _fetch_google_certs()
        pem = cert_map.get(kid)
    if not pem:
        raise TokenError("Unknown signing key.")

    try:
        cert = x509.load_pem_x509_certificate(pem.encode("ascii"))
        pub = cert.public_key()
        if not isinstance(pub, rsa.RSAPublicKey):
            raise TokenError("Invalid public key type.")
        signed_input = f"{parts[0]}.{parts[1]}".encode("ascii")
        pub.verify(signature, signed_input, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as e:
        raise TokenError("Invalid token signature.") from e
    except Exception as e:
        raise TokenError("Certificate verification failed.") from e

    now_ts = int(time.time())
    expected_iss = f"https://securetoken.google.com/{project_id}"
    iss = claims.get("iss")
    aud = claims.get("aud")
    sub = (claims.get("sub") or "").strip() if isinstance(claims.get("sub"), str) else ""
    email = (
        (claims.get("email") or "").strip().lower()
        if isinstance(claims.get("email"), str)
        else ""
    )
    email_verified = claims.get("email_verified") is True
    try:
        exp = int(claims.get("exp") or 0)
        iat = int(claims.get("iat") or 0)
        auth_time = int(claims.get("auth_time") or 0)
    except (TypeError, ValueError) as e:
        raise TokenError("Invalid token timestamps.") from e

    if iss != expected_iss or aud != project_id:
        raise TokenError("Token issuer or audience mismatch.")
    if exp <= now_ts - CLOCK_SKEW_SECS:
        raise TokenError("Token has expired.")
    if iat > now_ts + CLOCK_SKEW_SECS or (auth_time and auth_time > now_ts + CLOCK_SKEW_SECS):
        raise TokenError("Token issued in the future.")
    if not sub or len(sub) > 128:
        raise TokenError("Invalid Firebase subject.")
    if not email or not email_verified:
        raise TokenError("Verified email is required for sign-in.")
    return {"uid": sub, "email": email, "claims": claims}


@require_POST
def firebase_verify(r):
    if not firebase_enabled():
        return JsonResponse(
            {
                "error": (
                    "Firebase Auth is not configured yet. Add FIREBASE_PROJECT_ID, "
                    "FIREBASE_API_KEY, FIREBASE_AUTH_DOMAIN, and FIREBASE_APP_ID to backend/.env."
                )
            },
            status=503,
        )
    if limited("fb-ver:" + client_ip(r), 20):
        return JsonResponse(
            {"error": "Too many sign-in attempts. Try again in five minutes."},
            status=429,
        )
    if len(r.body) > MAX_BODY_BYTES:
        return JsonResponse({"error": "Request too large."}, status=400)
    try:
        payload = json.loads(r.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Invalid JSON body."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "Invalid payload."}, status=400)

    id_token = payload.get("id_token")
    if not isinstance(id_token, str) or not id_token.strip():
        return JsonResponse({"error": "Missing Firebase ID token."}, status=400)

    try:
        verified = verify_firebase_id_token(id_token.strip())
    except TokenError as e:
        logger.warning("firebase_token_rejected reason=%s", e)
        return JsonResponse({"error": f"Authentication failed: {e}"}, status=401)
    except requests.RequestException:
        logger.warning("firebase_certs_unreachable")
        return JsonResponse({"error": "Could not reach Firebase verification service."}, status=503)

    uid = verified["uid"]
    email = verified["email"]

    member = (
        Member.objects.select_related("user", "org")
        .filter(firebase_uid=uid)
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
            return JsonResponse(
                {
                    "error": (
                        "No EduPilot AI account matches this verified email. "
                        "Register your institute at /join/ first or ask your Owner to add this email."
                    )
                },
                status=404,
            )
        if len(matches) > 1:
            return JsonResponse(
                {"error": "Multiple accounts share this email. Sign in with your username."},
                status=409,
            )
        member = matches[0]
        member.firebase_uid = uid
        member.email_verified = True
        member.save(update_fields=["firebase_uid", "email_verified"])

    if not member.user.is_active or member.user.is_superuser or not member.org.enabled:
        return JsonResponse(
            {"error": "This account is disabled or cannot use Firebase sign-in."},
            status=403,
        )

    # Normal Django login() rotates session key and triggers UserSession Active Sessions tracking.
    login(r, member.user)
    Event.objects.create(org=member.org, actor=member.user, label="Firebase sign-in")
    return JsonResponse({"ok": True, "redirect": "/"})


@login_required
@require_POST
def firebase_unlink(r):
    member = get_object_or_404(Member, user=r.user)
    member.firebase_uid = None
    member.save(update_fields=["firebase_uid"])
    Event.objects.create(org=member.org, actor=r.user, label="Firebase account unlinked")
    messages.success(r, "Firebase account unlinked.")
    return redirect("/password/")
