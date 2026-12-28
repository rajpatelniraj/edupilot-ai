# EduPilot AI

Pilot release for coaching centres. Django 5.2, server-rendered HTML, CSS and JavaScript. One shared schema with institute-scoped queries. English interface, Hindi or English generated study material. Use fictional data for evaluation.

## Windows 11

Install Python 3.12 with the Python launcher. Extract the whole archive before opening Start-Windows.bat. Internet is required for dependencies. Keep the terminal open, visit http://127.0.0.1:8000/join/ and create an owner. Later use /login/. Ctrl+C stops the local server. Local data persists in db.sqlite3. Do not share this file. Use the same launcher to start again.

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
7. AI Studio needs OPENAI_API_KEY in the server environment. Local PowerShell example: set $env:OPENAI_API_KEY from a secret manager before starting Django. Local launch does not load .env automatically. AI_MODEL overrides the default. Only submitted prompt material, task and language are sent. Avoid personal data. Review drafts manually. API usage can incur charges. The automated AI test uses a mock.
8. For the platform operator run python manage.py createsuperuser and open /admin/. Manage institute access and plan labels there. Plan labels do not enforce billing. Never share a superuser login.

## Staging with Docker Compose

Copy .env.example to .env on the server only. Set HOSTS to your exact domain without scheme. Generate SECRET_KEY and DB_PASSWORD independently with python -c "import secrets;print(secrets.token_hex(48))". Use hexadecimal values. Protect the file. Configure a trusted TLS reverse proxy on the host forwarding to 127.0.0.1:8000 and overwriting X-Forwarded-Proto with the actual scheme. Preserve Host. HTTPS and HSTS apply in production mode. Do not expose the application port directly.

    docker compose build
    docker compose run --rm web python manage.py migrate
    docker compose run --rm web python manage.py createsuperuser
    docker compose run --rm web python manage.py check --deploy
    docker compose up -d
    docker compose logs --tail 100 web

Review HSTS warnings for your domain before considering subdomain coverage or preload. Static assets are collected at build time. Server data lives in the pg volume. Take encrypted off-host PostgreSQL backups and prove restore in isolation before rollout. Avoid deleting the volume. A PWA manifest and an offline notice are provided. Access requires connectivity. No private pages are cached by the service worker.

## Verification and release boundary

11 Django tests passed on SQLite and PostgreSQL 16. Chromium smoke test covered registration, batch, admission, attendance, fee receipt, dashboard and layout checks at 390 and 1280 px. Windows launcher, Docker build, hosted HTTPS, live provider calls and device installation require staging verification. CI workflow included.

Before real enrolment add correction and audit workflows for roster/fee mistakes, account recovery, MFA, signup controls, privacy and retention procedures, monitored backups, edge throttling and per-tenant AI spend limits. Test concurrent users, permission boundaries and accessibility under realistic load. Current login limiter uses the connection address, which can be shared behind a proxy. Obtain independent security review. The pilot does not include subscription checkout, online payment verification, payroll, QR, notifications, video/file hosting, timed mock tests, ID cards, automated grading of written work or a translated interface.
