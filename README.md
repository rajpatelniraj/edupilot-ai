# EduPilot AI

Pilot release for coaching centres. Django 5.2, server-rendered HTML, CSS and JavaScript. One shared schema with institute-scoped queries. English interface, Hindi or English generated study material. Use fictional data for evaluation.

## v2 • Windows 11 quick start

1. Use 64-bit Python 3.12 with its py launcher. Extract all files to a short writable path such as C:\EduPilot. The source ZIP fetches dependencies at first launch. The Windows offline ZIP includes 27 pinned wheels under wheels/ and checks their hashes. No provider accounts are needed.
2. Run Demo-Windows.bat → Open new sample institute. Leave the terminal open. The sandbox runs at http://127.0.0.1:8010/login/. Each click creates a fresh fictional institute with 18 learners. It cannot contact providers, even with keys present. Demo logins are temporary. For repeat visits register your own demo username instead.
3. Billing → choose a plan → Simulate success. Create checkout → Simulate success → View receipt. Try Record consent, reselect the learner and channel, then Simulate reminder. Practice in AI Studio with a paragraph of notes. No message or money moves.
4. Run Start-Windows.bat for the separate regular workspace at http://127.0.0.1:8000/join/. Create your own account. Stop either server using Ctrl+C. Sign in again after restart. Demo data stays in demo.sqlite3 and ordinary data in db.sqlite3. Never publish either.
5. Run Backup-Windows.bat for an integrity-checked regular database copy in backups/. Store it privately on encrypted storage. To test recovery, stop the server, extract a separate application folder, copy a backup into that folder as db.sqlite3 and launch there. Keep originals intact.

Upgrading v1? Stop the old server, back up db.sqlite3, then copy that database to a fresh v2 folder before launching regular mode. Do not copy the virtual environment. Review trial limits before migration.

## Manual setup (Python 3.12)

    python -m venv .venv
    # Windows PowerShell
    .venv\Scripts\Activate.ps1
    # On Linux or macOS use source .venv/bin/activate instead
    python -m pip install -r requirements.txt
    python manage.py migrate
    python manage.py test
    python manage.py runserver 127.0.0.1:8000 --noreload

## First walkthrough

1. Register an institute. Usernames must be unique across the installation.
2. Accounts → New entry → Teacher. Leave linked student empty. Batches → New entry → select that teacher, specify a schedule. Owners can leave a batch unassigned.
3. Students → New entry. Use a fictitious ten-digit Indian mobile and total course fee in whole INR. One batch per learner. Accounts → create separate Student and Parent logins linked to that learner. Transfer initial credentials privately and change passwords at /password/.
4. Attendance → choose batch and date → Load → mark everyone → Save. Reload a day to correct attendance. Only students enrolled by that date appear.
5. Fees → Record payment. Example: ₹15,000 course, ₹5,000 cash received, ₹10,000 outstanding. Print or save the receipt. Cash, bank and UPI entries are bookkeeping only. CSV exports all receipts. No live fund movement or automated refunds.
6. Publish text lessons in Classroom. In Practice create an MCQ. Sign in as the student in a separate browser, submit once, then check the parent view and topic accuracy. Teachers see assigned batches only. Owners see all batches.
7. AI Studio offers local sentence extraction, cloze questions and revision plans. These use only supplied text and do not translate. Generative AI needs OPENAI_API_KEY in the server environment. Local PowerShell example: set $env:OPENAI_API_KEY from a secret manager before starting Django. Local launch does not load .env automatically. AI_MODEL overrides the default. Only submitted prompt material, task and language are sent. Avoid personal data. Review drafts manually. API usage can incur charges. The automated AI test uses a mock.
8. For the platform operator run python manage.py createsuperuser and open /admin/. Manage institute access there. Seat limits come from the active checkout, independently of admin labels. Never share a superuser login.

## Staging with Docker Compose

Copy .env.example to .env on the server only. Set HOSTS to your exact domain without scheme. Generate SECRET_KEY and DB_PASSWORD independently with python -c "import secrets;print(secrets.token_hex(48))". Use hexadecimal values. Protect the file. Configure a trusted TLS reverse proxy on the host forwarding to 127.0.0.1:8000 and overwriting X-Forwarded-Proto with the actual scheme. Preserve Host. HTTPS and HSTS apply in production mode. Do not expose the application port directly.

    docker compose build
    docker compose run --rm web python manage.py migrate
    docker compose run --rm web python manage.py createsuperuser
    docker compose run --rm web python manage.py check --deploy
    docker compose up -d
    docker compose logs --tail 100 web

Review HSTS warnings for your domain before considering subdomain coverage or preload. Static assets are collected at build time. Server data lives in the pg volume. Take encrypted off-host PostgreSQL backups and prove restore in isolation before rollout. Avoid deleting the volume. A PWA manifest and an offline notice are provided. Access requires connectivity. No private pages are cached by the service worker.

## Optional services • staging only

Environment settings appear in .env.example. Compose reads .env. For local Django, export variables only into the server process. Do not paste secrets in a chat, commit them, or put them in frontend files. Use test credentials and a separate staging database. Production registration defaults closed. Set ALLOW_SIGNUP=1 only for a controlled registration window.

- Razorpay platform subscriptions require RZP_PLATFORM_KEY, RZP_PLATFORM_SECRET, RZP_PLATFORM_WEBHOOK and a plan ID per offered tier. Configure monthly INR plans with exact prices Basic 499 / 100 seats, Professional 1499 / 500, Premium 2999 / 1500. Trial has 30 seats. Paid subscriptions request 12 billing cycles, with cancellation at cycle end. Seat entitlement is checked at admission. A lapsed subscription leaves existing records accessible. Plan pricing is provisional.
- Student fees use separate merchant keys for each institute. Replace 1 in RZP_1_KEY, RZP_1_SECRET and RZP_1_WEBHOOK with the numeric ID shown in Billing. Configure independent webhook signing secrets. Subscribe to payment_link.paid, payment_link.expired and payment_link.cancelled at /hooks/razorpay/1/ for that merchant, and subscription events at /hooks/razorpay/PLATFORM/ for the platform. Use public HTTPS on staging. Only signed events trigger a provider lookup. Never treat browser redirects as payment confirmation. Refresh recovers missed events. ENABLE_LIVE_PAYMENTS defaults off. Keep it off during evaluation.
- Online checkout reserves the full balance. A conflicting manual receipt is blocked. A request stuck in creating/review requires operator investigation using the reference and provider ledger. Do not retry blindly. Refunds, disputes, failed mandate recovery, accounting reconciliation and switching active plans need further implementation before launch.
- Twilio fee reminders use Indian mobile numbers. Configure a verified sender and approved static SMS template via TWILIO_SMS_FROM and TWILIO_SMS_BODY. WhatsApp uses a whatsapp:+... sender and a preapproved, variable-free TWILIO_WHATSAPP_CONTENT_SID. Use only authorised test recipients. Consent history is per number and channel. Registered operators must verify consent, record withdrawals and monitor provider opt-outs before sending. Accepted means provider acceptance, not delivery. Delivery callbacks and automated opt-out ingestion are pending. Do not include personal details in templates.
- Razorpay reference: https://razorpay.com/docs/webhooks/payment-links/ and https://razorpay.com/docs/webhooks/subscriptions/
- Twilio reference: https://www.twilio.com/docs/content/content-api-resources

## Verification and limits

27 tests passed on SQLite and PostgreSQL 16. Chromium checked local browser flows at 390 and 1280 px. Provider calls were mocked. Windows dependency resolution was checked for Python 3.12 x64. Actual Windows execution, hosted HTTPS, Docker, PWA installation and external services are unverified. The CI configuration runs after extracting the project tree into a Git repository. A ZIP-only checkout does not run workflows.

Bandit reported no issues in application code. pip-audit reported no known vulnerabilities for the resolved requirements at scan time. Django deployment checks retain two HSTS warnings about subdomains and preload. Review domain ownership and HTTPS coverage before enabling either. These checks are preliminary. Before real student data or billing, add account recovery, MFA, corrections, provider and audit monitoring, abuse controls, verified backups, privacy procedures and independent load/security testing. The current app does not implement payroll, native apps, QR attendance, media hosting or a translated interface.
