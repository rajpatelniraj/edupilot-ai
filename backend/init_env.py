"""Safely generate backend/.env from backend/.env.example with strong random secrets.

Never overwrites an existing file unless --force is passed, and never prints secrets.

Usage:
    python backend/init_env.py --domain app.yourdomain.com --email support@yourdomain.com
"""

import argparse
import os
import secrets
import sys
from pathlib import Path

from cryptography.fernet import Fernet


def build_env_text(template_text, overrides):
    lines = []
    seen = set()
    for raw_line in template_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or "=" not in raw_line:
            lines.append(raw_line)
            continue
        key, _, _val = raw_line.partition("=")
        key = key.strip()
        if key in overrides:
            lines.append(f"{key}={overrides[key]}")
            seen.add(key)
        else:
            lines.append(raw_line)
    for key, val in overrides.items():
        if key not in seen:
            lines.append(f"{key}={val}")
    return "\n".join(lines) + "\n"


def main():
    backend_dir = Path(__file__).resolve().parent
    example_path = backend_dir / ".env.example"

    parser = argparse.ArgumentParser(description="Generate a production-ready backend/.env safely.")
    parser.add_argument("--output", default=str(backend_dir / ".env"), help="Output .env path")
    parser.add_argument("--domain", default="", help="Domain without scheme, e.g. app.yourdomain.com")
    parser.add_argument("--email", default="", help="Support / From email address")
    parser.add_argument("--business", default="", help="Legal business name")
    parser.add_argument("--allow-signup", choices=["0", "1"], default="0", help="Allow public /join/ signup")
    parser.add_argument("--redis-url", default="", help="Optional Redis URL (Compose sets redis://redis:6379/0)")
    parser.add_argument("--force", action="store_true", help="Overwrite existing output file")
    args = parser.parse_args()

    out_path = Path(args.output).resolve()
    if not example_path.exists():
        print(f"Missing template: {example_path}", file=sys.stderr)
        return 1
    if out_path.exists() and not args.force:
        print(
            f"Refusing to overwrite existing {out_path}. Pass --force if you really want to replace it.",
            file=sys.stderr,
        )
        return 1

    overrides = {
        "SECRET_KEY": secrets.token_hex(48),
        "DB_PASSWORD": secrets.token_hex(32),
        "ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
        "ALLOW_SIGNUP": args.allow_signup,
    }
    domain = args.domain.strip().removeprefix("https://").removeprefix("http://").strip("/")
    if domain:
        overrides["HOSTS"] = domain
        overrides["SITE_DOMAIN"] = domain
        overrides["SITE_URL"] = f"https://{domain}"
        overrides["CSRF_TRUSTED_ORIGINS"] = f"https://{domain}"
    if args.email.strip():
        email = args.email.strip()
        overrides["SUPPORT_EMAIL"] = email
        overrides["DEFAULT_FROM_EMAIL"] = email
    if args.business.strip():
        overrides["BUSINESS_NAME"] = args.business.strip()
    if args.redis_url.strip():
        overrides["REDIS_URL"] = args.redis_url.strip()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = build_env_text(example_path.read_text(encoding="utf-8"), overrides)
    out_path.write_text(content, encoding="utf-8")
    if os.name != "nt":
        os.chmod(out_path, 0o600)

    print(f"Created {out_path} with strong SECRET_KEY, DB_PASSWORD, and ENCRYPTION_KEY (values hidden).")
    print("Fill these remaining values manually before going live:")
    if not domain:
        print("  - HOSTS, SITE_DOMAIN, SITE_URL, CSRF_TRUSTED_ORIGINS")
    print("  - EMAIL_BACKEND (SMTP), EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, DEFAULT_FROM_EMAIL")
    print("  - SUPPORT_PHONE, BUSINESS_ADDRESS" + ("" if args.email else ", SUPPORT_EMAIL") + ("" if args.business else ", BUSINESS_NAME"))
    print("  - Optional: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET, OPENAI_API_KEY or GEMINI_API_KEY")
    print("  - Optional: RZP_PLATFORM_* (keep ENABLE_LIVE_PAYMENTS=0 until test mode passes), TWILIO_*")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
