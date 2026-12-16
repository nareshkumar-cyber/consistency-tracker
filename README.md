# Consistency Tracker

A full-stack habit tracker built with **Flask + Supabase (PostgreSQL) + Google OAuth 2.0**,
with plain HTML/CSS/JS/Jinja templates and a modern glassmorphism UI.

## Features
- **Google OAuth 2.0 login** (Authlib) with verified-email enforcement.
- **Email + password login/registration** with Werkzeug password hashing.
- **Habit tracking**: create habits, mark them done daily, streaks and progress.
- **Session/tracker pages**: per-habit 7-day curriculum, session logs and notes.
- **Dashboard analytics**: weekly progress chart, heatmap, consistency score.
- **AI helpers**: habit suggestions, coaching and roadmaps (optional OpenAI key).
- **No guest / demo login**: every session requires real credentials.

## Project layout
```
app.py                 Flask app (exports `app` for Vercel)
schema.sql             Supabase SQL schema (idempotent)
requirements.txt       Python dependencies
test_db.py             Supabase connectivity + schema check
test_openai.py         Optional OpenAI check
tests/test_auth.py     Auth/API regression tests (fake DB, no network)
templates/             Jinja templates
static/                CSS / JS assets
```

## 1. Database setup (Supabase)
1. Open your Supabase project → **SQL Editor**.
2. Paste and run the whole of [`schema.sql`](schema.sql).
   It is idempotent: it only adds missing tables/columns and never deletes data.
3. If your project already existed, the script adds the missing pieces:
   ```sql
   ALTER TABLE public.users  ADD COLUMN IF NOT EXISTS password_hash TEXT;
   ALTER TABLE public.habits ADD COLUMN IF NOT EXISTS start_time TIME,
                             ADD COLUMN IF NOT EXISTS end_time TIME;
   ```
   It also creates `workout_logs` and `roadmaps` used by the tracker/study pages.

Access model: the backend uses a **server-side key**. Prefer
`SUPABASE_SERVICE_ROLE_KEY` (RLS can stay enabled). If you only configure the
publishable/anon key, the tables must not have RLS enabled (the default for
tables created in the SQL editor) or you must add RLS policies for every
operation the app performs.

## 2. Google OAuth setup (Google Cloud Console)
1. Go to <https://console.cloud.google.com/> → create/select a project.
2. **APIs & Services → OAuth consent screen**: configure it (External is fine).
3. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Web application**
   - Authorized JavaScript origins:
     - `http://localhost:5000`
     - `https://consistency-tracker-team7-db8a.vercel.app`
   - Authorized redirect URIs:
     - `http://localhost:5000/authorize`
     - `https://consistency-tracker-team7-db8a.vercel.app/authorize`
4. Copy the **Client ID** and **Client Secret** into the environment variables below.

## 3. Environment variables
Create `.env` from `.env.example` (never commit `.env`).

| Variable | Required | Notes |
| --- | --- | --- |
| `FLASK_SECRET_KEY` | yes | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `SUPABASE_URL` | yes | `https://<project>.supabase.co` |
| `SUPABASE_KEY` | yes | publishable/anon key (server-side only) |
| `SUPABASE_SERVICE_ROLE_KEY` | recommended | server-side only, never in the browser |
| `GOOGLE_CLIENT_ID` | yes (Google login) | Google Cloud OAuth client |
| `GOOGLE_CLIENT_SECRET` | yes (Google login) | Google Cloud OAuth client |
| `GOOGLE_REDIRECT_URI` | optional | explicit callback; defaults to `<host>/authorize` |
| `COOKIE_SECURE` | optional | force `Secure` cookies on a custom HTTPS host; always on in production |
| `OPENAI_API_KEY` | optional | AI features fall back to built-in text |
| `OAUTHLIB_INSECURE_TRANSPORT` | local only | `1` for `http://localhost`; never in production |

`FLASK_ENV=production` (or Vercel's `VERCEL_ENV=production`) enables Secure
cookies, HSTS and disables debug mode. Insecure OAuth transport is force-disabled
in production.

Missing variables are **not** fatal to the process. The app boots, logs
`CONFIG ERROR: <name> is not set`, and:
- a missing `FLASK_SECRET_KEY` shows a setup page (503) on every route;
- a missing Supabase variable keeps the public pages up but data/auth APIs
  return an explicit 503 while `/api/health` lists the missing names.

## 4. Run locally
```bash
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt

# .env must contain FLASK_SECRET_KEY, SUPABASE_*, GOOGLE_*
python app.py
```
Open <http://localhost:5000>.

## 5. Tests
```bash
# Auth/API regression tests (no network, uses an in-memory fake Supabase)
python -m unittest discover -s tests -v

# Live Supabase connectivity + schema check
python test_db.py
```

## 6. Deploy on Vercel
1. Import the GitHub repo in Vercel (Framework preset: **Other**).
2. Vercel detects the Python app from the root `app.py` (`app` = WSGI app).
   `requirements.txt` at the repo root is installed automatically.
3. Add every variable from the table above under **Settings → Environment
   Variables** (Production and Preview).
4. Add the production callback URI to Google Cloud Console:
   `https://consistency-tracker-team7-db8a.vercel.app/authorize`
5. Redeploy, then verify:
   - `GET https://consistency-tracker-team7-db8a.vercel.app/api/health` →
     `{"status":"ok","database":"ok","google_oauth":"configured"}`
   - Sign up with email, log in, continue with Google, log out.

### Troubleshooting: `500 FUNCTION_INVOCATION_FAILED`

That error means the Python file failed to **import**, before Flask could handle
the request. The Vercel runtime log shows the real traceback under
**Project → Logs** (or `vercel logs -p consistency-tracker --scope <team>`).

The most common cause is a missing environment variable. This project had no
environment variables configured at all, so `app.py` raised
`RuntimeError: FLASK_SECRET_KEY is not set` during import. `app.py` no longer
raises at import: it records the problem, serves a setup page, and reports it at
`/api/health`. If the page loads but shows "Server configuration required" (or
health returns 503), add the missing variables listed there and redeploy.

Do not put `OAUTHLIB_INSECURE_TRANSPORT` in Vercel, and set
`FLASK_SECRET_KEY` to a fresh 64-character hex value in Production **and**
Preview.

## 7. Security notes
- Passwords are hashed with `generate_password_hash` and verified with
  `check_password_hash`; passwordless login is rejected.
- Google accounts are only accepted when `email_verified` is true.
- Session cookies are `HttpOnly`, `SameSite=Lax`, and `Secure` in production.
- Mutating `/api/*` requests are rejected when the `Origin`/`Referer` is foreign.
- Login/registration are rate-limited per IP in memory.
- Supabase keys stay in server-side environment variables.
