# EduPilot AI — Production Launch Runbook

Everything needed to deploy EduPilot AI with **PostgreSQL 16**, **Gunicorn**, the **async AI worker**, **persistent media volume**, and **Caddy automatic HTTPS (Let's Encrypt)**.

## 1. Prerequisites
- A Linux VPS (Ubuntu 22.04/24.04 recommended, 1+ vCPU, 2 GB+ RAM) with **Docker** and **Docker Compose v2**.
- A domain (e.g. `app.yourdomain.com`) with its DNS `A` (and optional `AAAA`) record pointing to the server IP, and ports `80` and `443` open.

## 2. Generate Strong Secrets
Run on the server (or locally with Python 3.12):

```bash
# SECRET_KEY (50+ chars random hex)
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(48))"

# DB_PASSWORD
python3 -c "import secrets; print('DB_PASSWORD=' + secrets.token_hex(32))"

# ENCRYPTION_KEY (Fernet key for encrypting per-institute Razorpay credentials in DB)
python3 -c "from cryptography.fernet import Fernet; print('ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

## 3. Configure `backend/.env`
Recommended (auto-generates strong `SECRET_KEY`, `DB_PASSWORD`, and `ENCRYPTION_KEY` without overwriting an existing file):

```bash
python3 backend/init_env.py --domain app.yourdomain.com --email support@yourdomain.com --business "Your Institute Name"
```

Or copy `backend/.env.example` manually:

```bash
cp backend/.env.example backend/.env
chmod 600 backend/.env
```

Minimum required for HTTPS launch:
- `SECRET_KEY`, `DB_PASSWORD`, `ENCRYPTION_KEY` (from step 2)
- `HOSTS=app.yourdomain.com`
- `SITE_DOMAIN=app.yourdomain.com`
- `SITE_URL=https://app.yourdomain.com`
- `ALLOW_SIGNUP=1` (keep `0` if you only want invite/admin-created institutes)
- **Mandatory for Razorpay live KYC approval:**
  - `BUSINESS_NAME=...`
  - `SUPPORT_EMAIL=...`
  - `SUPPORT_PHONE=...`
  - `BUSINESS_ADDRESS=...`

Optional integrations (turn on when ready):
- **Email / Password Reset:** `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `EMAIL_HOST`, `EMAIL_PORT=587`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS=1`, `DEFAULT_FROM_EMAIL`
- **OpenAI (AI Studio):** `OPENAI_API_KEY=...`, `AI_MODEL=gpt-4o-mini` (`AI_ASYNC=1` is automatically set by `compose.yaml`)
- **Platform Razorpay Subscriptions:** `RZP_PLATFORM_KEY`, `RZP_PLATFORM_SECRET`, `RZP_PLATFORM_WEBHOOK`, `RZP_PLAN_BASIC`, `RZP_PLAN_PROFESSIONAL`, `RZP_PLAN_PREMIUM`, and set `ENABLE_LIVE_PAYMENTS=1` only after staging verification!
  - Webhook URL: `https://app.yourdomain.com/hooks/razorpay/PLATFORM/`
- **Per-institute Razorpay Course Fees:** Institute Owners enter credentials directly inside **Billing → Razorpay gateway settings (encrypted)** — no restart required!
  - Webhook URL for institute ID `N`: `https://app.yourdomain.com/hooks/razorpay/N/`

## 4. Build, Migrate & Launch

```bash
docker compose --env-file backend/.env up -d --build
docker compose --env-file backend/.env ps
docker compose --env-file backend/.env logs -f web worker caddy
```

Create the Platform Administrator (`/admin/`):

```bash
docker compose --env-file backend/.env exec web python manage.py createsuperuser
```

Run Django production security check:

```bash
docker compose --env-file backend/.env exec web python manage.py check --deploy
```

## 5. Automated PostgreSQL Backups (Cron)
Install `postgresql-client` (or run inside the `db` container), and run daily:

```bash
# Example using the db container directly:
docker compose --env-file backend/.env exec -T db pg_dump -U campus --no-owner --no-acl campus | gzip > ~/campus-$(date +%Y%m%d).sql.gz

# Or using backend/backup_postgres.py on a host with pg_dump:
DATABASE_URL="postgres://campus:<DB_PASSWORD>@127.0.0.1:5432/campus" python3 backend/backup_postgres.py
```

Restore example:

```bash
gunzip -c campus-YYYYMMDD.sql.gz | docker compose --env-file backend/.env exec -T db psql -U campus campus
```

## 6. Post-Launch Smoke Checklist
- [ ] `https://app.yourdomain.com/health/` returns `Ready`
- [ ] `https://app.yourdomain.com/` loads landing page with valid HTTPS certificate and EN/हिन्दी toggle
- [ ] `/privacy/`, `/terms/`, `/refund-policy/`, `/contact/` show real business contact details
- [ ] `/robots.txt` and `/sitemap.xml` reference `https://app.yourdomain.com`
- [ ] Owner signup/login, Batch, Student admission, Attendance, Manual Payment, Receipt Void, PDF upload, Exam marks, Enquiry conversion all succeed
- [ ] Worker log shows `AI worker started.` and async AI drafts move from `queued` → `done`
- [ ] Test Razorpay webhook (test mode) before switching `ENABLE_LIVE_PAYMENTS=1`
- [ ] Verify backup archive restores cleanly into a separate empty database

## 7. Load Balancing & Scaling (50–150+ Institutes)
The stack ships pre-configured for multi-replica zero-cost open-source scaling on a single VPS:

- **3 `web` replicas** (`WEB_REPLICAS=3`) running Gunicorn **`gthread`** workers (`GUNICORN_WORKERS=2`, `GUNICORN_THREADS=4` → **24 concurrent requests** across replicas, auto-restarting every 1,000 requests to prevent memory leaks).
- **Caddy dynamic load balancer** (`dynamic a web 8000`, `lb_policy least_conn`) with active `/health/` checks, automatic failover/retries (`lb_try_duration 5s`), and a `15MB` upload body guard.
- **Redis 7** (`REDIS_URL=redis://redis:6379/0`) for atomic cross-replica rate limiting (falls back safely to PostgreSQL if Redis momentarily restarts) and `cached_db` sessions.
- **PostgreSQL 16 tuning** (`max_connections=150`, `shared_buffers=256MB`, `effective_cache_size=768MB`, `work_mem=4MB`) plus container memory limits.

Scale `web` replicas up/down live with zero config edits:

```bash
docker compose --env-file backend/.env up -d --scale web=5
```

Quick VPS sizing guide:

| Institutes | Recommended VPS | `WEB_REPLICAS` | `GUNICORN_WORKERS × THREADS` |
| :--- | :--- | :--- | :--- |
| 1–30 | 1–2 vCPU · 2 GB RAM | `2` | `2 × 3` (12 concurrent) |
| 50–150 | 2–4 vCPU · 4 GB RAM | `3` | `2 × 4` (24 concurrent) |
| 150–300+ | 4+ vCPU · 8 GB RAM | `5` | `3 × 4` (60 concurrent) + consider PgBouncer & R2/S3 media |

Run the built-in concurrency smoke benchmark against your staging/prod `/health/` or `/` URL:

```bash
python3 backend/load_test.py --url https://app.yourdomain.com/health/ --users 50 --requests 200
```

## 8. Option B: Free Render + Neon + Upstash Deploy

Use [`render.yaml`](render.yaml) (at repo root) with permanent free tiers (**avoid Render's free Postgres**, which expires after 30 days):

1. Push this repo to a **private GitHub repository**.
2. Create a free PostgreSQL database at **Neon** (`DATABASE_URL` ending with `?sslmode=require`).
3. Create a free Redis instance at **Upstash** (`REDIS_URL` starting with `rediss://`).
4. In **Render → New → Blueprint**, connect your GitHub repo (`render.yaml` auto-configures `Dockerfile`, `RUN_MIGRATE=1`, `GUNICORN_WORKERS=1`, `GUNICORN_THREADS=4`, `AI_ASYNC=0`, `CONN_MAX_AGE=0`, and `/health/`).
5. Fill the `sync: false` secrets in Render Dashboard (`SECRET_KEY` ≥ 50 chars, `ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_URL`, `EMAIL_*`, `GEMINI_API_KEY`, `FIREBASE_*`, `SUPPORT_*`, `RZP_*`).
   - `HOSTS`, `SITE_URL`, and `SITE_DOMAIN` auto-default from `RENDER_EXTERNAL_HOSTNAME` if left blank (set them explicitly once you attach a custom domain).
6. Add `<your-app>.onrender.com` to **Firebase Console → Authentication → Settings → Authorized Domains**.
7. *Note:* Render Free spins down after 15 min idle (~30–60s cold start) and uses ephemeral disk (`media/` resets on redeploy while all Neon Postgres records stay safe). For 24/7 always-on production with 50+ institutes, use Option A (`compose.yaml` on Oracle Cloud Always Free or a 4 GB VPS).
