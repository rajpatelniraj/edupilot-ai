# Firebase Auth Setup Guide (Free Spark Plan — Email + Google)

EduPilot AI uses a **Hybrid Firebase Auth** bridge:
- **Firebase** handles **Google Sign-In**, **Verified Email Sign-In**, **Email Verification**, and **Password Reset Emails** (up to **50,000 MAU free**, no card or SMS billing needed).
- **Django** cryptographically verifies every Firebase **RS256 ID token** against Google's official public X.509 certificates (no private service-account JSON key needed!) and keeps all multi-tenant **Roles**, **Institutes**, **Teacher/Student/Parent logins**, and **Active Sessions / Logout All Devices** securely inside PostgreSQL/SQLite.

## Step 1 — Create a Free Firebase Project
1. Open https://console.firebase.google.com/ and click **Create a project**.
2. Name it (e.g., `edupilot-ai`) and continue on the **Spark (Free)** plan. (Google Analytics is optional.)

## Step 2 — Enable Email/Password & Google Sign-In
1. In the left menu, go to **Build → Authentication → Get started**.
2. Under **Sign-in method**, enable:
   - **Email/Password** (leave Email link optional; standard Email/Password is ready).
   - **Google** → choose a project support email → **Save**.
3. *(Skip Phone SMS — not needed here.)*

## Step 3 — Add Authorized Domains
1. Go to **Authentication → Settings → Authorized domains**.
2. Verify `localhost` and add `127.0.0.1` (for local testing).
3. For production, add your live domain (e.g., `app.yourdomain.com`).

## Step 4 — Register a Web App & Copy 4 Values
1. Click the **Gear icon → Project settings → General → Your apps → Web (`</>`)**.
2. Register an app nickname (e.g., `EduPilot Web`).
3. Copy these **4 values** into `backend/.env`:

```env
FIREBASE_PROJECT_ID=your-project-id
FIREBASE_API_KEY=AIza...
FIREBASE_AUTH_DOMAIN=your-project-id.firebaseapp.com
FIREBASE_APP_ID=1:1234567890:web:abcdef...
```

*(Never commit `backend/.env` to Git. All 4 keys above are public Firebase web config values — zero private admin JSON key is required.)*

## Step 5 — Restart Server & Verify
- **Local dev:** Restart `manage.py runserver 127.0.0.1:8001 --noreload`.
- **Docker prod:** `docker compose --env-file backend/.env up -d --build`.
- Open `/login/`:
  - **Continue With Google** now uses Firebase popup sign-in automatically.
  - **Sign In With Verified Email** appears below **Sign In With Email OTP**.
  - Verified users are matched to their existing unique EduPilot AI `Member` account, auto-tracked inside **Active Sessions (`/sessions/`)**, and can unlink anytime under **`/password/` → Firebase Account**.
- When the 4 env vars are blank, **zero external Firebase scripts are loaded** and strict `default-src 'self'` CSP remains active everywhere.
