import json
import os
import re
import secrets
import time
import uuid
from collections import deque
from datetime import date, datetime, timedelta, timezone
from threading import Lock
from urllib.parse import urlparse

from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from authlib.integrations.flask_client import OAuth
from supabase import create_client
from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from openai import OpenAI

load_dotenv()

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
openai_client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

def env_value(name):
    return (os.environ.get(name) or "").strip()


_vercel_env = env_value("VERCEL_ENV").lower()
# Vercel sets VERCEL_ENV=production|preview|development. Used to enable Secure
# cookies, disable debug mode and keep insecure OAuth transport off in production.
IS_PRODUCTION = (
    os.environ.get("FLASK_ENV") == "production"
    or _vercel_env in ("production", "preview")
    or (bool(os.environ.get("VERCEL")) and _vercel_env != "development")
)

app = Flask(__name__)

# --- Configuration -----------------------------------------------------------
# Environment problems must never raise during import. When a module raises at
# import time Vercel aborts the invocation with an opaque
# "500 FUNCTION_INVOCATION_FAILED" and no hint about the real cause. Instead we
# collect the problems, keep the process alive, and surface them through
# /api/health and a setup page.
CONFIG_MISSING = []


def _record_missing(name, reason):
    if name not in CONFIG_MISSING:
        CONFIG_MISSING.append(name)
        print(f"CONFIG ERROR: {name} is not set - {reason}", flush=True)


# --- Secure session configuration ---
# No hardcoded fallback secret: the key must come from the environment.
secret_key = env_value("FLASK_SECRET_KEY")
if not secret_key:
    # Ephemeral key: real sessions cannot be trusted, so the request gate below
    # blocks application routes. Keeping the process alive lets the deployment
    # report the missing variable instead of failing with an opaque 500.
    secret_key = secrets.token_hex(32)
    _record_missing("FLASK_SECRET_KEY", "required to sign session cookies")

# Missing session key is fatal for every route (cookies cannot be trusted).
FATAL_CONFIG_MISSING = ["FLASK_SECRET_KEY"] if "FLASK_SECRET_KEY" in CONFIG_MISSING else []

app.secret_key = secret_key
COOKIE_SECURE = IS_PRODUCTION or env_value("COOKIE_SECURE").lower() in (
    "1",
    "true",
    "yes",
    "on",
)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=COOKIE_SECURE,
    SESSION_COOKIE_NAME="consistency_session",
    SESSION_COOKIE_PATH="/",
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,
)
if IS_PRODUCTION:
    app.config["PREFERRED_URL_SCHEME"] = "https"

# Vercel terminates TLS at its edge, so trust its proxy headers. Without this,
# url_for('authorize', _external=True) would build an http:// redirect URI that
# does not match the https:// callback registered with Google.
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


@app.route("/css/<path:filename>")
def serve_css(filename):
    return send_from_directory(os.path.join(app.root_path, "css"), filename)


# Only allow OAuth over plain HTTP for explicit local development (never in production).
if IS_PRODUCTION:
    os.environ.pop("OAUTHLIB_INSECURE_TRANSPORT", None)
elif os.environ.get("OAUTHLIB_INSECURE_TRANSPORT") == "1":
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

def _is_configured(value):
    return bool(value) and not value.startswith("YOUR_")


# Supabase Initialization (server-side only; the key is never sent to the browser)
SUPABASE_URL = env_value("SUPABASE_URL")
# Prefer the server-side service-role/secret key for backend writes; fall back to the publishable key.
SUPABASE_KEY = env_value("SUPABASE_SERVICE_ROLE_KEY") or env_value("SUPABASE_KEY")

if not _is_configured(SUPABASE_URL):
    SUPABASE_URL = ""
    _record_missing("SUPABASE_URL", "Supabase project URL")
if not _is_configured(SUPABASE_KEY):
    SUPABASE_KEY = ""
    _record_missing("SUPABASE_KEY", "Supabase API key (or set SUPABASE_SERVICE_ROLE_KEY)")

supabase = None
if SUPABASE_URL and SUPABASE_KEY:
    try:
        supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception as e:
        print(
            f"Supabase client initialization failed: {type(e).__name__}: {e}",
            flush=True,
        )

# OAuth Initialization
GOOGLE_CLIENT_ID = env_value("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = env_value("GOOGLE_CLIENT_SECRET")
GOOGLE_OAUTH_READY = _is_configured(GOOGLE_CLIENT_ID) and _is_configured(GOOGLE_CLIENT_SECRET)
if not GOOGLE_OAUTH_READY:
    print(
        "CONFIG ERROR: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET are not set - "
        "Google sign-in is disabled (email/password still works).",
        flush=True,
    )

oauth = OAuth(app)
google = oauth.register(
    name="google",
    client_id=GOOGLE_CLIENT_ID or None,
    client_secret=GOOGLE_CLIENT_SECRET or None,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)

# APP_READY reflects "no configuration problems at all". A missing session key
# blocks every route; a missing database only makes the data/auth APIs return
# an explicit 503 while the public pages still render.
APP_READY = not CONFIG_MISSING

# Sessions created before this version (including old guest sessions) are rejected.
SESSION_VERSION = 2
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def get_current_user():
    user = session.get("user")
    if not user or session.get("sv") != SESSION_VERSION:
        return None
    return user


def start_session(user_record):
    """Start a fresh authenticated session (also prevents session fixation)."""
    session.clear()
    session.permanent = True
    session["sv"] = SESSION_VERSION
    session["user"] = {
        "id": user_record["id"],
        "email": user_record["email"],
        "name": user_record.get("name") or user_record["email"].split("@")[0],
    }
    return session["user"]


def auth_error_redirect(message):
    return redirect(url_for("auth_page", error=message))


def db_unavailable_message():
    return "Authentication service is temporarily unavailable. Please try again later."


def classify_auth_db_error(exc, default_message):
    """Map Supabase network/schema errors to actionable 503 messages without leaking secrets."""
    parts = []
    seen = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        parts.append(type(cur).__name__.lower())
        parts.append(str(cur).lower())
        cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None)
    combined = " ".join(parts)

    if any(
        token in combined
        for token in (
            "getaddrinfo",
            "connecterror",
            "connectionerror",
            "timeout",
            "timed out",
            "name or service not known",
            "nodename nor servname",
            "failed to establish a new connection",
            "network is unreachable",
            "temporary failure in name resolution",
        )
    ):
        return (
            503,
            "Database is unreachable right now. Verify SUPABASE_URL in .env and your internet connection.",
        )

    if any(
        token in combined
        for token in (
            "does not exist",
            "pgrst204",
            "pgrst205",
            "42p01",
            "42703",
            "row-level security",
            "permission denied",
        )
    ):
        return (
            503,
            "Database schema or permissions are incomplete. Run schema.sql in Supabase.",
        )

    return 500, default_message


def clean_text(value, max_length=200):
    if value is None:
        return ""
    return str(value).strip()[:max_length]


def clean_optional_date(value):
    """Return a YYYY-MM-DD string, or None for empty input. Raises ValueError."""
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")


def clean_optional_time(value):
    """Return an HH:MM string, or None for empty input. Raises ValueError."""
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return datetime.strptime(value, "%H:%M").strftime("%H:%M")


# --- Minimal in-memory brute-force protection (per IP + bucket) ---
_THROTTLE_LOCK = Lock()
_THROTTLE_HITS = {}


def throttle_hit(bucket, limit, window_seconds):
    """Record an attempt. Returns False when the caller is over the limit."""
    now = time.time()
    with _THROTTLE_LOCK:
        hits = _THROTTLE_HITS.setdefault(bucket, deque())
        while hits and now - hits[0] > window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True


def throttle_clear(bucket):
    with _THROTTLE_LOCK:
        _THROTTLE_HITS.pop(bucket, None)


def client_ip():
    # ProxyFix already maps X-Forwarded-For onto request.remote_addr, so this
    # value is the client address set by the edge proxy, not client input.
    return request.remote_addr or "unknown"


def google_redirect_uri():
    """Absolute OAuth callback URL registered in Google Cloud Console."""
    configured = (os.environ.get("GOOGLE_REDIRECT_URI") or "").strip()
    if configured:
        if IS_PRODUCTION and not configured.startswith("https://"):
            print(
                "GOOGLE_REDIRECT_URI must use https in production; ignoring it.",
                flush=True,
            )
        else:
            return configured
    uri = url_for("authorize", _external=True)
    # Behind a proxy chain the scheme can still be http; the registered callback is https.
    if IS_PRODUCTION and uri.startswith("http://"):
        uri = "https://" + uri[len("http://"):]
    return uri


@app.before_request
def require_configuration():
    """Block the app with a clear message when a fatal variable is missing."""
    if not FATAL_CONFIG_MISSING:
        return None
    if (
        request.path == "/api/health"
        or request.path.startswith("/static/")
        or request.path.startswith("/css/")
    ):
        return None
    if request.path.startswith("/api/"):
        return (
            jsonify(
                {
                    "error": "Server configuration is incomplete. Check /api/health for details.",
                    "missing": list(CONFIG_MISSING),
                }
            ),
            503,
        )
    return (
        render_template(
            "server_error.html",
            title="Server configuration required",
            message="This deployment is not fully configured yet.",
            issues=list(CONFIG_MISSING),
        ),
        503,
    )


@app.before_request
def verify_same_origin():
    """Reject cross-site state-changing API calls (defence in depth for CSRF)."""
    if request.method in ("GET", "HEAD", "OPTIONS") or not request.path.startswith("/api/"):
        return None
    origin = request.headers.get("Origin")
    if origin:
        if urlparse(origin).netloc.lower() != request.host.lower():
            return jsonify({"error": "Cross-origin request blocked."}), 403
        return None
    referer = request.headers.get("Referer")
    if referer and urlparse(referer).netloc.lower() != request.host.lower():
        return jsonify({"error": "Cross-origin request blocked."}), 403
    return None


@app.before_request
def enforce_localhost():
    if request.method == "GET" and request.host.split(":")[0] == "127.0.0.1":
        return redirect(request.url.replace("127.0.0.1", "localhost", 1))
    return None


@app.after_request
def set_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if IS_PRODUCTION:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    if request.path.startswith(("/dashboard", "/auth", "/logout")):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.errorhandler(404)
def not_found(_err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found."}), 404
    return (
        render_template(
            "server_error.html",
            title="Page not found",
            message="The page you requested does not exist.",
            issues=[],
        ),
        404,
    )


@app.errorhandler(413)
def payload_too_large(_err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Request body is too large."}), 413
    return (
        render_template(
            "server_error.html",
            title="Request too large",
            message="The request is too large to process.",
            issues=[],
        ),
        413,
    )


@app.errorhandler(500)
def unhandled_error(err):
    original = getattr(err, "original_exception", None) or err
    # Log the type and message only: never headers, cookies or credentials.
    print(
        f"UNHANDLED ERROR {request.method} {request.path}: "
        f"{type(original).__name__}: {original}",
        flush=True,
    )
    if request.path.startswith("/api/"):
        return jsonify({"error": "Internal server error. Please try again."}), 500
    return (
        render_template(
            "server_error.html",
            title="Something went wrong",
            message="An unexpected error occurred. Please try again.",
            issues=[],
        ),
        500,
    )


@app.route("/")
def index():
    if get_current_user():
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/auth")
def auth_page():
    if get_current_user():
        return redirect(url_for("dashboard"))
    return render_template("auth.html")


@app.route("/api/health")
def health():
    payload = {
        "status": "ok",
        "database": "not-configured",
        "session": "configured",
        "google_oauth": "configured" if GOOGLE_OAUTH_READY else "not-configured",
    }
    if CONFIG_MISSING:
        payload["status"] = "misconfigured"
        payload["missing"] = list(CONFIG_MISSING)
        return jsonify(payload), 503
    if not supabase:
        payload["status"] = "degraded"
        payload["database"] = "unavailable"
        return jsonify(payload), 503
    try:
        supabase.table("users").select("id").limit(1).execute()
        payload["database"] = "ok"
    except Exception as e:
        print(
            f"Health check database error: {type(e).__name__}: {e}",
            flush=True,
        )
        payload["database"] = "unreachable"
        payload["status"] = "degraded"
        return jsonify(payload), 503
    return jsonify(payload)


@app.route("/api/auth/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    name = clean_text(data.get("name"), 80)
    email = clean_text(data.get("email"), 254).lower()
    password = data.get("password") or ""

    if not name or not email or not password:
        return jsonify({"error": "Name, email, and password are required."}), 400

    if not EMAIL_RE.match(email):
        return jsonify({"error": "Please enter a valid email address."}), 400

    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters."}), 400
    if len(password) > 200:
        return jsonify({"error": "Password must be 200 characters or fewer."}), 400

    if not supabase:
        return jsonify({"error": db_unavailable_message()}), 503

    throttle_bucket = f"register:{client_ip()}"
    if not throttle_hit(throttle_bucket, limit=10, window_seconds=3600):
        return jsonify({"error": "Too many sign-up attempts. Please try again later."}), 429

    try:
        existing = (
            supabase.table("users").select("id,password_hash").eq("email", email).execute()
        )
        if existing.data:
            if not existing.data[0].get("password_hash"):
                return jsonify(
                    {
                        "error": "This email is already registered with Google. "
                        "Please continue with Google."
                    }
                ), 409
            return jsonify(
                {"error": "An account with this email already exists. Please sign in."}
            ), 409

        created = (
            supabase.table("users")
            .insert(
                {
                    "email": email,
                    "name": name,
                    "password_hash": generate_password_hash(password),
                }
            )
            .execute()
        )
        if not created.data:
            return jsonify({"error": "Could not create your account. Please try again."}), 500
    except Exception as e:
        message = str(e).lower()
        print(f"Supabase register error: {type(e).__name__}: {e}", flush=True)
        if "duplicate" in message or "unique" in message:
            return jsonify(
                {"error": "An account with this email already exists. Please sign in."}
            ), 409
        status_code, err_msg = classify_auth_db_error(
            e, "Could not create your account. Please try again."
        )
        return jsonify({"error": err_msg}), status_code

    user = start_session(created.data[0])
    throttle_clear(throttle_bucket)
    return jsonify({"success": True, "user": user}), 201


@app.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    email = clean_text(data.get("email"), 254).lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Please enter both email and password."}), 400

    if not supabase:
        return jsonify({"error": db_unavailable_message()}), 503

    throttle_bucket = f"login:{client_ip()}"
    if not throttle_hit(throttle_bucket, limit=8, window_seconds=600):
        return jsonify(
            {"error": "Too many failed sign-in attempts. Please wait a few minutes and try again."}
        ), 429

    try:
        res = (
            supabase.table("users")
            .select("id,email,name,password_hash")
            .eq("email", email)
            .execute()
        )
    except Exception as e:
        print(f"Supabase login error: {type(e).__name__}: {e}", flush=True)
        status_code, err_msg = classify_auth_db_error(
            e, "Could not sign you in. Please try again."
        )
        return jsonify({"error": err_msg}), status_code

    if not res.data:
        return jsonify({"error": "Invalid email or password."}), 401

    user_rec = res.data[0]
    stored_hash = user_rec.get("password_hash")

    # Accounts created via Google have no password: never allow passwordless login here.
    if not stored_hash:
        return jsonify(
            {"error": "This account was created with Google. Please sign in with Google."}
        ), 401

    if not check_password_hash(stored_hash, password):
        return jsonify({"error": "Incorrect password. Please try again."}), 401

    throttle_clear(throttle_bucket)
    user = start_session(user_rec)
    return jsonify({"success": True, "user": user})

@app.route('/login')
def login():
    # Google sign-in requires configured OAuth credentials; there is no guest fallback.
    if get_current_user():
        return redirect(url_for('dashboard'))

    if not GOOGLE_OAUTH_READY:
        return auth_error_redirect('Google sign-in is not configured. Please use email and password.')

    try:
        return oauth.google.authorize_redirect(google_redirect_uri())
    except Exception as e:
        print(f"Google OAuth init error: {e}", flush=True)
        return auth_error_redirect('Could not start Google sign-in. Please try again.')


@app.route('/authorize')
def authorize():
    if not GOOGLE_OAUTH_READY:
        return auth_error_redirect('Google sign-in is not configured. Please use email and password.')
    try:
        # Authlib validates the OAuth state and the ID token (issuer, audience, nonce).
        token = oauth.google.authorize_access_token()
    except Exception as e:
        print(f"Google OAuth token error: {e}", flush=True)
        return auth_error_redirect('Google sign-in failed. Please try again.')

    user_info = token.get('userinfo') if token else None
    if not user_info:
        try:
            resp = oauth.google.get('https://openidconnect.googleapis.com/v1/userinfo', token=token)
            user_info = resp.json()
        except Exception as e:
            print(f"Google userinfo error: {e}", flush=True)
            return auth_error_redirect('Could not read your Google profile. Please try again.')

    email = clean_text(user_info.get('email'), 254).lower()
    if not email:
        return auth_error_redirect('Could not read your Google email. Please try again.')

    # Only accept Google accounts whose email is verified (never create a user otherwise).
    email_verified = user_info.get('email_verified')
    if isinstance(email_verified, str):
        email_verified = email_verified.lower() == 'true'
    if email_verified is not True:
        return auth_error_redirect('Your Google email is not verified. Please verify it and try again.')

    if not supabase:
        return auth_error_redirect(db_unavailable_message())

    google_name = clean_text(user_info.get('name'), 80) or email.split('@')[0]

    try:
        res = supabase.table('users').select('id,email,name').eq('email', email).execute()
        if res.data:
            user_record = res.data[0]
        else:
            created = supabase.table('users').insert({"email": email, "name": google_name}).execute()
            if not created.data:
                return auth_error_redirect('Could not create your account. Please try again.')
            user_record = created.data[0]
    except Exception as db_err:
        print(f"Database error during Google sign-in: {type(db_err).__name__}: {db_err}", flush=True)
        _, err_msg = classify_auth_db_error(
            db_err, "Could not sign you in. Please try again."
        )
        return auth_error_redirect(err_msg)

    start_session(user_record)
    return redirect(url_for('dashboard'))


@app.route('/logout', methods=['GET', 'POST'])
def logout():
    session.clear()
    response = redirect(url_for('auth_page'))
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.route('/dashboard')
def dashboard():
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    return render_template('dashboard.html', user=user)

# ============================================================
# DATA ACCESS HELPERS (Supabase only - no mock / file fallback)
# ============================================================

def db_error(message, status=503):
    return jsonify({"error": message}), status


def fetch_user_habits(user_id):
    res = supabase.table('habits').select('*').eq('user_id', user_id).execute()
    return res.data or []


def fetch_habit(habit_id, user_id):
    """Fetch a habit only when it belongs to the given user."""
    res = (
        supabase.table('habits')
        .select('*')
        .eq('id', habit_id)
        .eq('user_id', user_id)
        .limit(1)
        .execute()
    )
    return res.data[0] if res.data else None


def fetch_habit_logs(habit_ids, only_completed=False):
    if not habit_ids:
        return []
    query = supabase.table('habit_logs').select('*').in_('habit_id', habit_ids)
    if only_completed:
        query = query.eq('completed', True)
    res = query.execute()
    return res.data or []


def fetch_session_logs(habit_id, user_id):
    """Session/tracker logs from workout_logs, with a `date` alias used by templates."""
    res = (
        supabase.table('workout_logs')
        .select('*')
        .eq('habit_id', habit_id)
        .eq('user_id', user_id)
        .order('log_date', desc=True)
        .execute()
    )
    rows = res.data or []
    for row in rows:
        row['date'] = str(row.get('log_date') or '')
        if not isinstance(row.get('exercises_done'), list):
            row['exercises_done'] = []
    return rows


def calculate_habit_progress(habit, completed_logs):
    """Attach total_completions/progress/days_remaining to a habit dict in place."""
    today_date = date.today()
    habit['total_completions'] = len(completed_logs)
    habit['progress'] = None
    habit['days_remaining'] = None
    habit['total_days'] = None

    start = habit.get('start_date')
    end = habit.get('end_date')
    if not start or not end:
        return habit

    try:
        start_date = datetime.strptime(str(start)[:10], '%Y-%m-%d').date()
        end_date = datetime.strptime(str(end)[:10], '%Y-%m-%d').date()
    except ValueError:
        return habit

    total_days = (end_date - start_date).days + 1
    if total_days <= 0:
        return habit

    days_left = max((end_date - today_date).days, 0)
    progress = int((len(completed_logs) / total_days) * 100)
    habit['progress'] = min(progress, 100)
    habit['days_remaining'] = days_left
    habit['total_days'] = total_days
    return habit


def mark_habit_completed(habit_id, day_str):
    """Mark a habit as completed for a given day (idempotent)."""
    supabase.table('habit_logs').upsert(
        {"habit_id": habit_id, "completed_date": day_str, "completed": True},
        on_conflict='habit_id,completed_date',
    ).execute()

@app.route('/api/habits', methods=['GET', 'POST'])
def handle_habits():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    if request.method == 'POST':
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be JSON"}), 400

        name = clean_text(data.get('name'), 120)
        if not name:
            return jsonify({"error": "Name is required"}), 400

        try:
            insert_data = {
                "user_id": user['id'],
                "name": name,
                "schedule_time": clean_text(data.get('schedule_time'), 40) or 'Anytime',
                "start_time": clean_optional_time(data.get('start_time')),
                "end_time": clean_optional_time(data.get('end_time')),
                "start_date": clean_optional_date(data.get('start_date')),
                "end_date": clean_optional_date(data.get('end_date')),
            }
        except ValueError:
            return jsonify({"error": "Invalid date or time format."}), 400

        if (
            insert_data['start_date']
            and insert_data['end_date']
            and insert_data['start_date'] > insert_data['end_date']
        ):
            return jsonify({"error": "End date must be on or after the start date."}), 400

        try:
            res = supabase.table('habits').insert(insert_data).execute()
        except Exception as e:
            print(f"Supabase habit insert error: {e}", flush=True)
            return db_error("Could not save your habit. Please try again.")

        if not res.data:
            return db_error("Could not save your habit. Please try again.")
        return jsonify(res.data[0]), 201

    today_str = date.today().isoformat()

    try:
        habits = fetch_user_habits(user['id'])
        all_logs = fetch_habit_logs([h['id'] for h in habits])
    except Exception as e:
        print(f"Supabase habit select error: {e}", flush=True)
        return db_error("Could not load your habits. Please try again.")

    completed_today = {
        log['habit_id']: bool(log.get('completed'))
        for log in all_logs
        if str(log.get('completed_date')) == today_str
    }

    for habit in habits:
        habit['completed_today'] = completed_today.get(habit['id'], False)
        completed = [
            log for log in all_logs
            if log['habit_id'] == habit['id'] and log.get('completed')
        ]
        calculate_habit_progress(habit, completed)

    return jsonify(habits)

@app.route('/api/habits/<habit_id>', methods=['DELETE'])
def delete_habit(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    try:
        owned = (
            supabase.table('habits')
            .select('id')
            .eq('id', habit_id)
            .eq('user_id', user['id'])
            .execute()
        )
    except Exception as e:
        print(f"Supabase habit lookup error: {e}", flush=True)
        return db_error("Could not delete the habit. Please try again.")

    if not owned.data:
        return jsonify({"error": "Habit not found"}), 404

    try:
        # habit_logs / workout_logs are removed by ON DELETE CASCADE.
        supabase.table('habits').delete().eq('id', habit_id).eq('user_id', user['id']).execute()
    except Exception as e:
        print(f"Supabase habit delete error: {e}", flush=True)
        return db_error("Could not delete the habit. Please try again.")

    return jsonify({"success": True, "message": "Habit deleted"})


@app.route('/habit/<habit_id>')
def habit_detail(habit_id):
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    if not supabase:
        return "Database is not configured.", 503

    habit = fetch_habit(habit_id, user['id'])
    if not habit:
        return "Habit not found", 404

    try:
        completed_logs = fetch_habit_logs([habit_id], only_completed=True)
    except Exception as e:
        print(f"Supabase habit log fetch error: {e}", flush=True)
        return "Could not load this habit right now.", 503

    calculate_habit_progress(habit, completed_logs)

    # Calculate Guidance
    guidance = "Stay consistent! Every day counts towards building this habit. Try setting a specific daily alarm to remind yourself."
    if habit['progress'] is not None:
        daysPassed = habit['total_days'] - habit['days_remaining']
        expectedProgress = (daysPassed / habit['total_days']) * 100 if habit['total_days'] > 0 else 0

        if habit['progress'] >= 100:
            guidance = "Incredible job! You have fully completed this work target. Take a moment to celebrate!"
        elif habit['progress'] >= expectedProgress:
            guidance = "You're ahead of schedule! Keep up the great momentum. Consistency is your superpower right now."
        else:
            guidance = "You're slightly behind. To finish fast, break this down into 15-minute micro-tasks and do one right now without overthinking it!"

    return render_template('habit_detail.html', habit=habit, guidance=guidance, user=user)

# ============================================================
# WORKOUT TRACKER
# ============================================================

WORKOUT_PLAN = [
    {"day": 1, "label": "Chest Day", "icon": "💪", "color": "#e11d48",
     "exercises": ["Push-ups (4×15)", "Bench Press (4×10)", "Incline Dumbbell Press (3×12)", "Chest Flyes (3×12)", "Cable Crossovers (3×15)", "Dips (3×failure)"]},
    {"day": 2, "label": "Back Day", "icon": "🔙", "color": "#7c3aed",
     "exercises": ["Pull-ups (4×failure)", "Bent-over Rows (4×10)", "Lat Pulldown (3×12)", "Seated Cable Row (3×12)", "Single-arm Dumbbell Row (3×12)", "Deadlift (3×8)"]},
    {"day": 3, "label": "Leg Day", "icon": "🦵", "color": "#0891b2",
     "exercises": ["Barbell Squats (4×10)", "Leg Press (4×12)", "Walking Lunges (3×20)", "Romanian Deadlift (3×10)", "Leg Curls (3×12)", "Calf Raises (4×20)"]},
    {"day": 4, "label": "Shoulders Day", "icon": "🏋️", "color": "#d97706",
     "exercises": ["Overhead Press (4×10)", "Lateral Raises (4×15)", "Front Raises (3×12)", "Rear Delt Flyes (3×15)", "Arnold Press (3×10)", "Shrugs (3×15)"]},
    {"day": 5, "label": "Arms Day", "icon": "🤜", "color": "#059669",
     "exercises": ["Barbell Bicep Curls (4×12)", "Tricep Pushdowns (4×12)", "Hammer Curls (3×12)", "Skull Crushers (3×10)", "Concentration Curls (3×12)", "Diamond Push-ups (3×failure)"]},
    {"day": 6, "label": "Abs & Core Day", "icon": "🔥", "color": "#dc2626",
     "exercises": ["Plank (4×60s)", "Crunches (4×20)", "Russian Twists (3×30)", "Leg Raises (3×15)", "Mountain Climbers (3×30s)", "Bicycle Crunches (3×20)"]},
    {"day": 7, "label": "Rest & Recovery", "icon": "😴", "color": "#6b7280",
     "exercises": ["Light Walk (20 mins)", "Full-body Stretching (15 mins)", "Foam Rolling", "Meditation (10 mins)"]},
]

@app.route('/workout/<habit_id>')
def workout_detail(habit_id):
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    if not supabase:
        return "Database is not configured.", 503

    habit = fetch_habit(habit_id, user['id'])
    if not habit:
        return redirect(url_for('dashboard'))

    # Calculate current workout day from creation date
    created_str = str(habit.get('created_at') or date.today())
    try:
        created_date = datetime.strptime(created_str[:10], '%Y-%m-%d').date()
    except ValueError:
        created_date = date.today()

    days_since_start = (date.today() - created_date).days
    current_day_index = days_since_start % 7  # 0-based index
    today_plan = WORKOUT_PLAN[current_day_index]
    today_str = date.today().isoformat()

    try:
        workout_logs = fetch_session_logs(habit_id, user['id'])
    except Exception as e:
        print(f"Supabase workout log fetch error: {e}", flush=True)
        return "Could not load your workout logs right now.", 503

    today_log = next((l for l in workout_logs if l['date'] == today_str), None)

    return render_template('workout.html',
        user=user,
        habit=habit,
        today_plan=today_plan,
        workout_plan=WORKOUT_PLAN,
        workout_logs=workout_logs,
        today_log=today_log,
        days_since_start=days_since_start,
        today_str=today_str
    )

@app.route('/api/workout/<habit_id>/log', methods=['POST'])
def log_workout(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")
    if not fetch_habit(habit_id, user['id']):
        return jsonify({"error": "Habit not found"}), 404

    data = request.get_json(silent=True) or {}

    today_str = date.today().isoformat()
    exercises_done = data.get('exercises_done')
    if not isinstance(exercises_done, list):
        exercises_done = []
    try:
        day_number = int(data.get('day_number') or 1)
    except (TypeError, ValueError):
        day_number = 1

    payload = {
        "habit_id": habit_id,
        "user_id": user['id'],
        "log_date": today_str,
        "day_number": day_number,
        "day_label": clean_text(data.get('day_label'), 120),
        "topic": clean_text(data.get('topic'), 160),
        "exercises_done": [clean_text(item, 200) for item in exercises_done][:50],
        "notes": clean_text(data.get('notes'), 2000),
        "mood": clean_text(data.get('mood'), 40),
    }

    try:
        res = supabase.table('workout_logs').upsert(
            payload, on_conflict='habit_id,log_date'
        ).execute()
        mark_habit_completed(habit_id, today_str)
    except Exception as e:
        print(f"Supabase workout log error: {e}", flush=True)
        return db_error("Could not save your workout log. Please try again.")

    saved = res.data[0] if res.data else dict(payload)
    saved['date'] = str(saved.get('log_date') or today_str)
    return jsonify({"success": True, "log": saved})

@app.route('/api/workout/<habit_id>/logs', methods=['GET'])
def get_workout_logs(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    try:
        return jsonify(fetch_session_logs(habit_id, user['id']))
    except Exception as e:
        print(f"Supabase workout logs error: {e}", flush=True)
        return db_error("Could not load your workout logs. Please try again.")

@app.route('/api/habits/<habit_id>/schedule', methods=['PATCH'])
def update_habit_schedule(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    data = request.get_json(silent=True) or {}
    update = {}
    try:
        if data.get('start_time'):
            update['start_time'] = clean_optional_time(data['start_time'])
        if data.get('end_time'):
            update['end_time'] = clean_optional_time(data['end_time'])
    except ValueError:
        return jsonify({"error": "Invalid time format. Use HH:MM."}), 400

    if data.get('schedule_time'):
        update['schedule_time'] = clean_text(data['schedule_time'], 40)

    if not update:
        return jsonify({"error": "Nothing to update."}), 400

    if not fetch_habit(habit_id, user['id']):
        return jsonify({"error": "Habit not found"}), 404

    try:
        supabase.table('habits').update(update).eq('id', habit_id).eq('user_id', user['id']).execute()
    except Exception as e:
        print(f"Supabase schedule update error: {e}", flush=True)
        return db_error("Could not update the schedule. Please try again.")

    return jsonify({"success": True})

# ============================================================
# UNIVERSAL SMART HABIT TRACKER
# ============================================================

def parse_time_preference(goal_text):
    """Extracts schedule preference and realistic base start and end time from user goal prompt."""
    goal_lower = (goal_text or '').lower()
    
    if any(k in goal_lower for k in ['night', 'before sleep', '9pm', '10pm', '11pm', 'late night', 'night tim', 'night time']):
        return "Night", "21:00", "21:45"
    elif any(k in goal_lower for k in ['evening', 'after work', 'after office', 'after school', 'pm', '6pm', '7pm', '8pm', 'dusk', 'evening tim', 'evening time']):
        return "Evening", "18:30", "19:15"
    elif any(k in goal_lower for k in ['afternoon', 'noon', 'lunch', '1pm', '2pm', '3pm', '4pm', '5pm']):
        return "Afternoon", "14:00", "14:45"
    elif any(k in goal_lower for k in ['morning', 'am', 'early', '6am', '7am', '8am', '9am', 'dawn']):
        return "Morning", "07:30", "08:15"
    else:
        return "Evening", "18:30", "19:15"


def get_habit_time_slots(schedule_time):
    """
    Returns non-overlapping time slots (each 30 to 45 mins long, strictly <= 1.5 hrs).
    """
    sched = (schedule_time or 'Evening').capitalize()
    
    if sched == "Night":
        return [
            ("21:00", "21:45"),
            ("21:45", "22:30"),
            ("22:30", "23:00")
        ]
    elif sched == "Evening":
        return [
            ("18:30", "19:15"),
            ("19:15", "20:00"),
            ("20:00", "20:30")
        ]
    elif sched == "Afternoon":
        return [
            ("14:00", "14:45"),
            ("14:45", "15:30"),
            ("15:30", "16:00")
        ]
    elif sched == "Morning":
        return [
            ("07:30", "08:15"),
            ("08:15", "09:00"),
            ("09:00", "09:30")
        ]
    else:
        return [
            ("09:00", "09:45"),
            ("10:00", "10:45"),
            ("11:00", "11:30")
        ]


def clean_goal_title(g):
    if not g:
        return "Daily Focus & Master Plan"
    
    g_str = str(g).strip()
    import re
    
    # Strip conversational timing, duration, and availability phrases
    noise_patterns = [
        r'\b(?:i\s*am|iam|i)\s+free.*$',
        r'\bfree\s+(?:in|at|on|during).*$',
        r'\b(?:in|at|during)\s+(?:the\s+)?(?:night|evening|morning|afternoon)(?:\s*t(?:i|ee)m(?:e)?)?.*$',
        r'\b(?:night|evening|morning|afternoon)\s*t(?:i|ee)m(?:e)?.*$',
        r'\bto\s+make\s+s[hH]?[uU]d[uU]le.*$',
        r'\b(?:for|make)\s+schedule.*$',
        r'\bin\s+\d+\s+(?:days?|months?|weeks?|year)',
        r'\b\d+\s+(?:days?|months?|weeks?)\b',
    ]
    cleaned = g_str
    for pat in noise_patterns:
        cleaned = re.sub(pat, '', cleaned, flags=re.IGNORECASE).strip()
        
    # Strip common prefixes
    prefix_patterns = [
        r'^(?:i\s+want\s+to\s+prepare\s+for\s+(?:the\s+)?|i\s+want\s+to\s+|want\s+to\s+|how\s+to\s+|prepare\s+for\s+|i\s+need\s+to\s+|help\s+me\s+|build\s+a\s+|start\s+)',
    ]
    for pat in prefix_patterns:
        cleaned = re.sub(pat, '', cleaned, flags=re.IGNORECASE).strip()
        
    cleaned = re.sub(r'^(?:i|am|me)\s+', '', cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r'\s+(?:i|am|me)$', '', cleaned, flags=re.IGNORECASE).strip()
    
    if not cleaned:
        cleaned = g_str
        
    # Standardize common acronyms
    words = cleaned.split()
    formatted_words = []
    for w in words:
        w_lower = w.lower()
        if w_lower in ['ai', 'ml', 'llm', 'llms', 'api', 'apis', 'html', 'css', 'js', 'sql', 'ui', 'ux', 'upsc', 'ias', 'gate', 'neet', 'jee']:
            formatted_words.append(w.upper())
        else:
            formatted_words.append(w.capitalize())
            
    title_str = ' '.join(formatted_words)
    if not title_str or len(title_str) < 2:
        title_str = "Daily Habit"
    return title_str[:40] if len(title_str) > 40 else title_str


def generate_habit_curriculum(habit_name):
    """Generate a topic-based curriculum/plan based on the habit name."""
    name_lower = habit_name.lower()

    # 1. AI & Machine Learning Category (High Priority)
    if any(k in name_lower for k in ['ai', 'machine learning', 'deep learning', 'ml', 'llm', 'chatgpt', 'artificial intelligence', 'prompt', 'data science']):
        return {
            "type": "learning",
            "icon": "🤖",
            "color": "#8b5cf6",
            "category": "AI & Machine Learning",
            "topics": [
                {"day": 1, "title": "AI Foundations & Setup", "subtopics": ["Intro to AI & LLM Models", "Setup Python & Jupyter Notebook", "Explore AI Use Cases & Prompts", "30 mins Daily Evening Learning Session"], "emoji": "🤖"},
                {"day": 2, "title": "Machine Learning Core Concepts", "subtopics": ["Supervised vs Unsupervised ML", "Scikit-Learn Fundamentals", "Train & Evaluate First AI Model", "Review Model Accuracy & Features"], "emoji": "🧠"},
                {"day": 3, "title": "Prompt Engineering & LLM APIs", "subtopics": ["OpenAI & Claude API Calls", "System Prompts & Few-Shot Techniques", "Build 1 Practical AI Script", "Test & Optimize Prompt Output"], "emoji": "⚡"},
                {"day": 4, "title": "Neural Networks & Deep Learning", "subtopics": ["Perceptrons & Neural Architectures", "PyTorch / TensorFlow Fundamentals", "Build a Simple Neural Network", "Debug Loss & Model Weights"], "emoji": "🕸️"},
                {"day": 5, "title": "Vector DBs & RAG Systems", "subtopics": ["Understanding Text Embeddings", "Vector Databases (Pinecone/Chroma)", "Build RAG Search Engine", "Query Custom Documents"], "emoji": "📚"},
                {"day": 6, "title": "Capstone AI Project", "subtopics": ["Build End-to-End AI Assistant", "Connect API + Interactive Interface", "Refine Error Handling & Edge Cases", "Test Full AI Agent Workflow"], "emoji": "🛠️"},
                {"day": 7, "title": "30-Day AI Roadmap & Showcase", "subtopics": ["30-Day Learning Progress Check", "Plan Next Level AI Architecture", "Document & Share Your Project", "Celebrate Consistency & Next Goals"], "emoji": "🎯"}
            ],
            "session_prompts": ["What AI concept did you master today?", "What code or prompt did you write?", "Top discovery in today's AI session?"]
        }

    # 2. UPSC & Civil Services
    elif any(k in name_lower for k in ['upsc', 'ias', 'civil service', 'exam', 'gate', 'neet', 'jee', 'gre', 'cat', 'test']):
        return {
            "type": "exam",
            "icon": "🏛️",
            "color": "#ef4444",
            "category": "UPSC & Exam Prep",
            "topics": [
                {"day": 1, "title": "GS-1: History & Geography", "subtopics": ["Ancient & Medieval History", "Modern Indian Freedom Struggle", "Physical & World Geography", "NCERT Chapter Notes"], "emoji": "📜"},
                {"day": 2, "title": "GS-2: Indian Polity & Governance", "subtopics": ["Constitution Fundamentals & Preamble", "Fundamental Rights & Directives", "Parliament & Judiciary System", "Governance Policies & Schemes"], "emoji": "🏛️"},
                {"day": 3, "title": "GS-3: Economy & Environment", "subtopics": ["Indian Economy & Union Budget", "Biodiversity & Climate Action", "Science & Tech Breakthroughs", "Disaster Management"], "emoji": "📊"},
                {"day": 4, "title": "GS-4: Ethics & CSAT Aptitude", "subtopics": ["Ethics & Human Interface Concepts", "Case Studies Practice", "CSAT Reading Comprehension", "Logical Reasoning & Quant"], "emoji": "⚖️"},
                {"day": 5, "title": "Daily Current Affairs & Editorials", "subtopics": ["The Hindu / Indian Express Analysis", "Monthly PIB Summary Notes", "International Relations Briefs", "Current Affairs Quiz"], "emoji": "📰"},
                {"day": 6, "title": "Mains Answer Writing & Essay", "subtopics": ["Write 2 GS Mains Answers (Timed)", "Intro-Body-Conclusion Structuring", "Diagrams & Flowcharts Practice", "Essay Outline Prep"], "emoji": "✍️"},
                {"day": 7, "title": "Weekly Mock Test & Revision", "subtopics": ["Attempt 50 Prelims MCQs", "Analyze Mistake Log & Weak Areas", "Revise Key Memory Flashcards", "Weekly Target Review"], "emoji": "🎯"},
            ],
            "session_prompts": ["What GS topic did you master today?", "How many Mains answers did you practice?", "Current affairs key takeaway?"]
        }

    # 3. Programming & Python
    elif any(k in name_lower for k in ['python', 'coding', 'programming', 'code']):
        return {
            "type": "learning",
            "icon": "🐍",
            "color": "#3b82f6",
            "category": "Programming",
            "topics": [
                {"day": 1, "title": "Python Basics", "subtopics": ["Variables & Data Types", "Print statements", "User Input", "Comments"], "emoji": "🏗️"},
                {"day": 2, "title": "Control Flow", "subtopics": ["If/elif/else", "Comparison operators", "Logical operators", "Nested conditions"], "emoji": "🔀"},
                {"day": 3, "title": "Loops", "subtopics": ["for loops", "while loops", "range()", "break & continue"], "emoji": "🔄"},
                {"day": 4, "title": "Functions", "subtopics": ["def keyword", "Parameters", "Return values", "Scope"], "emoji": "⚙️"},
                {"day": 5, "title": "Data Structures", "subtopics": ["Lists", "Tuples", "Dictionaries", "Sets"], "emoji": "📦"},
                {"day": 6, "title": "File Handling & Modules", "subtopics": ["open() / read / write", "import statement", "os module", "json module"], "emoji": "📁"},
                {"day": 7, "title": "Project Day", "subtopics": ["Build a mini-project", "Apply all concepts", "Debug & test", "Share your work"], "emoji": "🚀"},
            ],
            "session_prompts": ["What did you code today?", "Which concept clicked for you?", "What are you building?"]
        }

    # 4. Web Development
    elif any(k in name_lower for k in ['web', 'html', 'css', 'javascript', 'js', 'react', 'node']):
        return {
            "type": "learning",
            "icon": "🌐",
            "color": "#06b6d4",
            "category": "Web Development",
            "topics": [
                {"day": 1, "title": "HTML Foundations", "subtopics": ["Structure & semantics", "Tags & attributes", "Forms & inputs", "Build a page"], "emoji": "🏗️"},
                {"day": 2, "title": "CSS Styling", "subtopics": ["Selectors", "Box model", "Flexbox", "Grid layout"], "emoji": "🎨"},
                {"day": 3, "title": "JavaScript Basics", "subtopics": ["Variables & types", "DOM manipulation", "Events", "Functions"], "emoji": "⚡"},
                {"day": 4, "title": "Responsive Design", "subtopics": ["Media queries", "Mobile-first", "Viewport units", "Breakpoints"], "emoji": "📱"},
                {"day": 5, "title": "APIs & Fetch", "subtopics": ["REST APIs", "fetch()", "JSON data", "Async/await"], "emoji": "🔌"},
                {"day": 6, "title": "Framework Intro", "subtopics": ["React/Vue basics", "Components", "State management", "Props"], "emoji": "⚛️"},
                {"day": 7, "title": "Deploy Your Project", "subtopics": ["GitHub Pages", "Vercel/Netlify", "Version control", "Share your work"], "emoji": "🚀"},
            ],
            "session_prompts": ["What did you build today?", "Which concept was tricky?", "Show your code!"]
        }

    # 5. Wellness & Meditation
    elif any(k in name_lower for k in ['meditation', 'mindful', 'yoga', 'breath', 'calm', 'relax']):
        return {
            "type": "wellness",
            "icon": "🧘",
            "color": "#8b5cf6",
            "category": "Wellness",
            "topics": [
                {"day": 1, "title": "Breathing Foundation", "subtopics": ["4-7-8 Breathing", "Box breathing", "Diaphragmatic breath", "5 minute session"], "emoji": "🌬️"},
                {"day": 2, "title": "Body Scan", "subtopics": ["Progressive relaxation", "Tension awareness", "Head to toe scan", "10 minute session"], "emoji": "🫁"},
                {"day": 3, "title": "Mindful Observation", "subtopics": ["5-4-3-2-1 grounding", "Present moment focus", "Thought awareness", "15 minute session"], "emoji": "👁️"},
                {"day": 4, "title": "Loving Kindness", "subtopics": ["Self compassion", "Gratitude practice", "Sending kindness", "15 minute session"], "emoji": "❤️"},
                {"day": 5, "title": "Walking Meditation", "subtopics": ["Mindful steps", "Sensory awareness", "Breath + movement", "20 minute walk"], "emoji": "🚶"},
                {"day": 6, "title": "Visualization", "subtopics": ["Safe place imagery", "Future self", "Goal visualization", "15 minute session"], "emoji": "🌅"},
                {"day": 7, "title": "Integrative Practice", "subtopics": ["Combined techniques", "Personal ritual", "Journaling", "30 minute deep session"], "emoji": "✨"},
            ],
            "session_prompts": ["How do you feel after today's session?", "What thoughts came up?", "Rate your calm (1-10)"]
        }

    # 6. Reading Books (Strictly for Book Reading)
    elif any(k in name_lower for k in ['read', 'reading', 'book', 'novel', 'literature']):
        return {
            "type": "learning",
            "icon": "📚",
            "color": "#f59e0b",
            "category": "Book Reading",
            "topics": [
                {"day": 1, "title": "Active Reading Setup", "subtopics": ["Choose your book", "Set reading goals", "SQ3R method", "Read for 20 mins"], "emoji": "📖"},
                {"day": 2, "title": "Note Taking Systems", "subtopics": ["Cornell method", "Mind mapping", "Key concepts", "Summarize chapter"], "emoji": "📝"},
                {"day": 3, "title": "Deep Comprehension", "subtopics": ["Re-read key sections", "Ask questions", "Connect ideas", "Write 5 insights"], "emoji": "🔍"},
                {"day": 4, "title": "Speed Reading", "subtopics": ["Eliminate sub-vocalization", "Use a pointer", "Peripheral vision", "Time yourself"], "emoji": "⚡"},
                {"day": 5, "title": "Retention Techniques", "subtopics": ["Spaced repetition", "Feynman technique", "Teaching others", "Quiz yourself"], "emoji": "🧠"},
                {"day": 6, "title": "Research & References", "subtopics": ["Cross-reference sources", "Check footnotes", "Related books", "Build reading list"], "emoji": "🔗"},
                {"day": 7, "title": "Review & Apply", "subtopics": ["Full book summary", "Key takeaways", "Apply one concept", "Write a review"], "emoji": "🎯"},
            ],
            "session_prompts": ["What did you read today?", "Top insight from today's reading?", "Pages / chapters completed?"]
        }

    # 7. Fitness & Health
    elif any(k in name_lower for k in ['fitness', 'gym', 'workout', 'health', 'exercise', 'weight', 'running', 'cardio', 'muscle']):
        return {
            "type": "wellness",
            "icon": "🏋️",
            "color": "#10b981",
            "category": "Fitness & Health",
            "topics": [
                {"day": 1, "title": "Upper Body & Warmup", "subtopics": ["Dynamic Warmup 5 mins", "Pushups & Upper Body Drills", "Core Activation", "Post-Workout Stretch"], "emoji": "🏋️"},
                {"day": 2, "title": "Lower Body & Mobility", "subtopics": ["Leg Warmup 5 mins", "Squats & Lunges Routine", "Hamstring & Calf Stretch", "Hydration Check"], "emoji": "🦵"},
                {"day": 3, "title": "Cardio & Stamina", "subtopics": ["Light Jog / Cycling 20 mins", "HIIT Interval Sprints", "Breathing Recovery", "Log Calories / Distance"], "emoji": "🏃"},
                {"day": 4, "title": "Core & Balance", "subtopics": ["Planks & Side Planks", "Leg Raises & Twists", "Balance Drills", "Cool Down Stretch"], "emoji": "💪"},
                {"day": 5, "title": "Active Recovery & Mobility", "subtopics": ["Full Body Mobility Routine", "Foam Rolling", "Light Walk 30 mins", "Mindful Breathing"], "emoji": "🧘"},
                {"day": 6, "title": "Full Body Conditioning", "subtopics": ["Compound Movements Circuit", "Strength Challenge", "Endurance Set", "Post-Workout Meal Log"], "emoji": "🔥"},
                {"day": 7, "title": "Progress Check & Rest", "subtopics": ["Measure Progress & Stats", "Plan Next Week Workouts", "Full Rest & Recovery", "Celebrate Consistency"], "emoji": "🎯"}
            ],
            "session_prompts": ["What workout did you complete today?", "How do your energy levels feel?", "What is your next fitness goal?"]
        }

    else:
        # Dynamic Fallback Curriculum tailored specifically using the habit name
        clean_name = habit_name.replace(" - Concepts & Theory", "").replace(" - Code & Prompts", "").replace(" - Daily Review & Log", "").replace(" - Core Practice", "").strip()
        return {
            "type": "custom",
            "icon": "🎯",
            "color": "#10b981",
            "category": f"{clean_name} Plan",
            "topics": [
                {"day": 1, "title": f"Getting Started with {clean_name}", "subtopics": [f"Set clear goals for {clean_name}", f"Research core fundamentals of {clean_name}", f"Gather tools & setup workspace", f"Complete 30-min first session"], "emoji": "🌱"},
                {"day": 2, "title": f"Building Foundation in {clean_name}", "subtopics": [f"Master core principles of {clean_name}", f"Practice fundamental techniques", f"Take structured notes & log insights", f"Complete daily hands-on practice"], "emoji": "🏗️"},
                {"day": 3, "title": f"Deepening Skill in {clean_name}", "subtopics": [f"Explore intermediate concepts", f"Apply learned skills to practical tasks", f"Review & correct common mistakes", f"Focused 45-min practice block"], "emoji": "🔍"},
                {"day": 4, "title": f"Hands-on Application & Practice", "subtopics": [f"Execute real-world {clean_name} exercises", f"Experiment with new techniques", f"Test your recall & execution speed", f"Log session notes & progress"], "emoji": "⚙️"},
                {"day": 5, "title": f"Overcoming Challenges in {clean_name}", "subtopics": [f"Identify & work on weak spots", f"Seek solutions or reference guides", f"Refine technique & consistency", f"Complete intensive practice"], "emoji": "💪"},
                {"day": 6, "title": f"Advanced {clean_name} Exploration", "subtopics": [f"Tackle complex scenarios in {clean_name}", f"Challenge yourself beyond limits", f"Produce tangible output or project", f"Share or document results"], "emoji": "🚀"},
                {"day": 7, "title": f"Review, Progress & Plan Ahead", "subtopics": [f"Review 7-day progress in {clean_name}", f"Evaluate key breakthroughs & learnings", f"Set target goals for next week", f"Celebrate milestone achievement"], "emoji": "🎉"},
            ],
            "session_prompts": [f"What did you focus on for {clean_name} today?", f"Any breakthroughs or discoveries in {clean_name}?", "What will you tackle next?"]
        }


def generate_smart_fallback_habits(goal):
    """Generates 1 clean, goal-specific habit with non-overlapping <=45 min schedule."""
    clean_title = clean_goal_title(goal)
    schedule_time, start_time, end_time = parse_time_preference(goal)
    
    return [
        {
            "name": clean_title,
            "schedule_time": schedule_time,
            "start_time": start_time,
            "end_time": end_time
        }
    ]

@app.route('/tracker/<habit_id>')
def habit_tracker(habit_id):
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    if not supabase:
        return "Database is not configured.", 503

    habit = fetch_habit(habit_id, user['id'])
    if not habit:
        return redirect(url_for('dashboard'))

    curriculum = generate_habit_curriculum(habit['name'])

    try:
        tracker_logs = fetch_session_logs(habit_id, user['id'])
    except Exception as e:
        print(f"Supabase tracker log fetch error: {e}", flush=True)
        return "Could not load your sessions right now.", 503

    created_str = str(habit.get('created_at') or date.today())
    try:
        created_date = datetime.strptime(created_str[:10], '%Y-%m-%d').date()
    except ValueError:
        created_date = date.today()

    days_since_start = (date.today() - created_date).days
    current_day_index = days_since_start % 7
    today_plan = curriculum['topics'][current_day_index]
    today_str = date.today().isoformat()
    today_log = next((l for l in tracker_logs if l['date'] == today_str), None)

    # Calculate streak
    streak = 0
    check_date = date.today()
    log_dates = {l['date'] for l in tracker_logs if l.get('exercises_done') or l.get('topic')}
    while check_date.isoformat() in log_dates:
        streak += 1
        check_date -= timedelta(days=1)

    return render_template('habit_tracker.html',
        user=user,
        habit=habit,
        curriculum=curriculum,
        today_plan=today_plan,
        tracker_logs=tracker_logs,
        today_log=today_log,
        days_since_start=days_since_start,
        today_str=today_str,
        streak=streak
    )

@app.route('/api/tracker/<habit_id>/log', methods=['POST'])
def log_tracker_session(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")
    if not fetch_habit(habit_id, user['id']):
        return jsonify({"error": "Habit not found"}), 404

    data = request.get_json(silent=True) or {}

    today_str = date.today().isoformat()
    topic = clean_text(data.get('topic'), 160)
    subtopics_done = data.get('subtopics_done')
    if not isinstance(subtopics_done, list):
        subtopics_done = []
    try:
        day_number = int(data.get('day_number') or 1)
    except (TypeError, ValueError):
        day_number = 1

    payload = {
        "habit_id": habit_id,
        "user_id": user['id'],
        "log_date": today_str,
        "day_number": day_number,
        "day_label": clean_text(data.get('day_label'), 120) or topic,
        "topic": topic,
        "exercises_done": [clean_text(item, 200) for item in subtopics_done][:50],
        "notes": clean_text(data.get('notes'), 2000),
        "mood": clean_text(data.get('mood'), 40),
    }

    try:
        res = supabase.table('workout_logs').upsert(
            payload, on_conflict='habit_id,log_date'
        ).execute()
        mark_habit_completed(habit_id, today_str)
    except Exception as e:
        print(f"Supabase tracker log error: {e}", flush=True)
        return db_error("Could not save your session. Please try again.")

    saved = res.data[0] if res.data else dict(payload)
    saved['date'] = str(saved.get('log_date') or today_str)
    return jsonify({"success": True, "log": saved})

@app.route('/api/habits/<habit_id>/mark', methods=['POST'])
def mark_habit(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    # Ownership check: never let one user toggle another user's habit.
    if not fetch_habit(habit_id, user['id']):
        return jsonify({"error": "Habit not found"}), 404

    today_str = date.today().isoformat()

    try:
        res = supabase.table('habit_logs').select('id,completed').eq('habit_id', habit_id).eq('completed_date', today_str).execute()
        if res.data:
            new_status = not bool(res.data[0].get('completed'))
            supabase.table('habit_logs').update({"completed": new_status}).eq('id', res.data[0]['id']).execute()
        else:
            new_status = True
            supabase.table('habit_logs').insert({
                "habit_id": habit_id,
                "completed_date": today_str,
                "completed": True
            }).execute()
    except Exception as e:
        print(f"Supabase habit mark error: {e}", flush=True)
        return db_error("Could not update this habit. Please try again.")

    return jsonify({"completed": new_status})

@app.route('/api/stats', methods=['GET'])
def get_stats():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    try:
        habits_res = supabase.table('habits').select('id').eq('user_id', user['id']).execute()
        habit_ids = [h['id'] for h in habits_res.data]
        logs = fetch_habit_logs(habit_ids, only_completed=True)
    except Exception as e:
        print(f"Supabase stats error: {e}", flush=True)
        return db_error("Could not load your statistics right now.")

    if not habit_ids:
        return jsonify({
            "current_streak": 0,
            "longest_streak": 0,
            "total_completed": 0,
            "weekly_progress": [0,0,0,0,0,0,0],
            "consistency_score": 0,
            "ai_suggestion": "Try adding a small, easy habit to get started!"
        })
        
    total_completed = len(logs)
    
    dates_completed = set(log['completed_date'] for log in logs)
    sorted_dates = sorted([datetime.strptime(d, '%Y-%m-%d').date() for d in dates_completed], reverse=True)
    
    current_streak = 0
    today = date.today()
    yesterday = today - timedelta(days=1)
    
    check_date = today
    if today in sorted_dates:
        current_streak = 1
        check_date = yesterday
    elif yesterday in sorted_dates:
        check_date = yesterday
        
    for d in sorted_dates:
        if d == today and current_streak == 1:
            continue
        if d == check_date:
            current_streak += 1
            check_date -= timedelta(days=1)
        elif d < check_date:
            break
            
    longest_streak = 0
    temp_streak = 0
    prev_date = None
    
    for d in reversed(sorted_dates):
        if prev_date is None:
            temp_streak = 1
        elif d == prev_date + timedelta(days=1):
            temp_streak += 1
        else:
            temp_streak = 1
        longest_streak = max(longest_streak, temp_streak)
        prev_date = d
        
    weekly_progress = []
    for i in range(6, -1, -1):
        target_date = today - timedelta(days=i)
        count = sum(1 for log in logs if log['completed_date'] == target_date.isoformat())
        weekly_progress.append({"date": target_date.strftime('%a'), "count": count})
        
    total_completed_this_week = sum(d['count'] for d in weekly_progress)
    total_possible_this_week = len(habit_ids) * 7
    consistency_score = int((total_completed_this_week / total_possible_this_week) * 100) if total_possible_this_week > 0 else 0

    if openai_client:
        try:
            completion = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are an AI habit coach. Generate a 1-2 sentence extremely personalized and motivational insight based on the user's data."},
                    {"role": "user", "content": f"My current streak is {current_streak}, longest is {longest_streak}. I have completed {total_completed_this_week} out of {total_possible_this_week} habits this week. Give me a short tip."}
                ]
            )
            ai_suggestions = completion.choices[0].message.content
        except Exception:
            ai_suggestions = "Keep up the momentum and stay consistent today!"
    else:
        ai_suggestions = "You are doing great! Keep up the momentum."
        if total_completed == 0:
            ai_suggestions = "Try adding a small, easy habit to get started!"
        elif current_streak == 0 and total_completed > 0:
            ai_suggestions = "You missed yesterday. Don't break the chain twice, start again today!"
    
    return jsonify({
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "total_completed": total_completed,
        "weekly_progress": weekly_progress,
        "ai_suggestion": ai_suggestions,
        "consistency_score": consistency_score
    })

@app.route('/api/report', methods=['GET'])
def generate_report():
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    if not supabase:
        return "Database is not configured.", 503

    try:
        habits = fetch_user_habits(user['id'])
        habit_ids = [h['id'] for h in habits]
        logs = fetch_habit_logs(habit_ids, only_completed=True)
    except Exception as e:
        print(f"Supabase report error: {e}", flush=True)
        return "Could not generate the report right now.", 503

    report_lines = [f"Consistency Report for {user['name']}", "="*40, ""]
    
    # Calculate stats per habit
    for habit in habits:
        habit_logs = [log for log in logs if log['habit_id'] == habit['id']]
        schedule = habit.get('schedule_time', 'Anytime')
        report_lines.append(f"Habit: {habit['name']} (Schedule: {schedule})")
        report_lines.append(f"Total Completed: {len(habit_logs)} times")
        report_lines.append("-" * 20)
        
    report_text = "\n".join(report_lines)
    
    from flask import Response
    return Response(
        report_text,
        mimetype="text/plain",
        headers={"Content-disposition": "attachment; filename=consistency_report.txt"}
    )

@app.route('/api/heatmap', methods=['GET'])
def get_heatmap():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    try:
        habits_res = supabase.table('habits').select('id').eq('user_id', user['id']).execute()
        habit_ids = [h['id'] for h in habits_res.data]
        logs = fetch_habit_logs(habit_ids, only_completed=True)
    except Exception as e:
        print(f"Supabase heatmap error: {e}", flush=True)
        return db_error("Could not load your heatmap right now.")

    heatmap_data = {}
    for log in logs:
        date_str = str(log['completed_date'])
        heatmap_data[date_str] = heatmap_data.get(date_str, 0) + 1

    return jsonify(heatmap_data)


def generate_smart_chat_fallback(message, user):
    """Fallback responses when OpenAI API is unavailable or quota is exceeded."""
    msg = (message or '').lower()
    name = user.get('name', 'Friend') if user else 'Friend'
    
    if any(k in msg for k in ['streak', 'missed', 'skip', 'failed', 'broke']):
        return f"Don't worry, {name}! Missing a day happens. The key is never missing twice—get back on track today and keep your momentum going!"
    elif any(k in msg for k in ['motivation', 'lazy', 'tired', 'hard', 'unmotivated']):
        return f"Remember why you started, {name}! Action creates motivation, not the other way around. Pick one 2-minute habit and do it right now."
    elif any(k in msg for k in ['plan', 'routine', 'schedule', 'time', 'morning', 'night']):
        return f"Consistency is built on predictable routines. Anchor your habits to existing daily triggers like morning coffee or bedtime."
    elif any(k in msg for k in ['goal', 'target', 'habit', 'create', 'build']):
        return f"Make your habits micro-small so they are effortless to complete! Focus on consistency first, then scale up."
    else:
        return f"Stay consistent today, {name}! Small daily actions compounded over time lead to incredible long-term results."

@app.route('/api/chat', methods=['POST'])
def chat():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    data = request.get_json(silent=True) or {}
    message = clean_text(data.get('message'), 1000)
    
    if not openai_client:
        return jsonify({"response": generate_smart_chat_fallback(message, user)})
        
    try:
        completion = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a highly motivating AI productivity coach inside the 'Consistency Tracker' app. Give short, punchy, and highly encouraging advice (2-3 sentences max)."},
                {"role": "user", "content": message}
            ]
        )
        
        response = completion.choices[0].message.content
        return jsonify({"response": response})
    except Exception as e:
        print(f"OpenAI Chat Error (using fallback): {e}")
        return jsonify({"response": generate_smart_chat_fallback(message, user)})


@app.route('/api/ai/generate-habits', methods=['POST'])
def ai_generate_habits():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    data = request.get_json(silent=True) or {}
    goal = clean_text(data.get('goal'), 300)
    if not goal:
        goal = 'Improve daily productivity and health'
    
    schedule_pref, default_start, default_end = parse_time_preference(goal)
    
    generated_habits = []
    if openai_client:
        try:
            completion = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": 'You are an expert habit formation coach. Given the user\'s goal instructions and time preference (e.g. "learn ai in 30 days i free in evening"), create exactly ONE single, clear, highly-actionable daily habit tailored to their goal. Return JSON strictly in format: {"habits": [{"name": "Habit Name", "schedule_time": "Evening", "start_time": "18:30", "end_time": "19:15"}]}'},
                    {"role": "user", "content": f"Goal and Schedule Constraints: {goal}"}
                ]
            )
            result = json.loads(completion.choices[0].message.content)
            raw_habits = result.get('habits', [])
            if raw_habits and isinstance(raw_habits, list) and len(raw_habits) > 0:
                generated_habits = [raw_habits[0]]
            else:
                generated_habits = generate_smart_fallback_habits(goal)
        except Exception as e:
            print(f"AI Habit Gen OpenAI Error (using smart fallback): {e}")
            generated_habits = generate_smart_fallback_habits(goal)
    else:
        generated_habits = generate_smart_fallback_habits(goal)

    if not generated_habits:
        generated_habits = generate_smart_fallback_habits(goal)
        
    saved_habits = []
    for h in generated_habits[:1]:
        habit_name = clean_text(h.get('name'), 120) or clean_goal_title(goal)
        schedule = clean_text(h.get('schedule_time'), 40) or schedule_pref
        try:
            start_time = clean_optional_time(h.get('start_time'))
            end_time = clean_optional_time(h.get('end_time'))
        except ValueError:
            start_time, end_time = None, None

        # Ensure a valid, non-conflicting time range
        if not start_time or not end_time or start_time == end_time:
            start_time, end_time = default_start, default_end

        # Guarantee no overflow or strange midnight time mismatch
        if schedule.capitalize() == "Night" and (end_time.startswith("08:") or end_time.startswith("07:")):
            start_time, end_time = "21:00", "21:45"

        try:
            res = supabase.table('habits').insert({
                'user_id': user['id'],
                'name': habit_name,
                'schedule_time': schedule,
                'start_time': start_time,
                'end_time': end_time
            }).execute()
        except Exception as e:
            print(f"Supabase AI habit insert error: {e}", flush=True)
            return db_error("Could not save the generated habit. Please try again.")

        if not res.data:
            return db_error("Could not save the generated habit. Please try again.")
        saved_habits.append(res.data[0])

    return jsonify({"success": True, "habits": saved_habits, "goal": goal})

@app.route('/api/ai/coach-advice', methods=['POST'])
def ai_coach_advice():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    
    data = request.get_json(silent=True) or {}
    question = clean_text(data.get('question'), 500) or 'How can I stay consistent?'
    
    advice = ""
    if openai_client:
        try:
            completion = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are an elite AI Life Coach specializing in habit loops, atomic habits, and peak human performance. Provide inspiring, actionable, 3-bullet advice."},
                    {"role": "user", "content": f"User Name: {user.get('name')}. Question: {question}"}
                ]
            )
            advice = completion.choices[0].message.content
        except Exception as e:
            advice = "1. Start small with 2-minute habits.\n2. Stack new habits onto existing routines.\n3. Track your streak daily!"
    else:
        advice = "1. **Focus on identity**: Act like the person you want to become.\n2. **Never miss twice**: If you skip a day, recover immediately.\n3. **Environment design**: Make good habits obvious and frictionless."

    return jsonify({"advice": advice})


# --- ROADMAP & STUDY (stored in Supabase) ---

def load_roadmap(user_id):
    res = supabase.table('roadmaps').select('roadmap').eq('user_id', user_id).limit(1).execute()
    return res.data[0]['roadmap'] if res.data else None


def save_roadmap(user_id, roadmap):
    supabase.table('roadmaps').upsert(
        {
            'user_id': user_id,
            'roadmap': roadmap,
            'updated_at': datetime.now(timezone.utc).isoformat(),
        },
        on_conflict='user_id',
    ).execute()


@app.route('/roadmap')
def roadmap_page():
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    return render_template('roadmap.html', user=user)

@app.route('/study')
def study_page():
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    if not supabase:
        return "Database is not configured.", 503

    force_new = request.args.get('new') == 'true'

    roadmap = None
    if not force_new:
        try:
            roadmap = load_roadmap(user['id'])
        except Exception as e:
            print(f"Supabase roadmap load error: {e}", flush=True)

    return render_template('study.html', user=user, roadmap=roadmap)

@app.route('/invoice')
def invoice_page():
    user = get_current_user()
    if not user:
        return redirect(url_for('auth_page'))
    
    invoice_data = {
        "invoice_number": "INV-2026-8942",
        "date": "August 19, 2026",
        "due_date": "September 18, 2026",
        "status": "PAID",
        "payment_method": "Visa ending in 4242",
        "transaction_id": "TXN-9842107743",
        "company": {
            "name": "Consistency Tracker Inc.",
            "subtitle": "AI Life & Habit OS",
            "address": "100 Innovation Way, Suite 400, San Francisco, CA 94105",
            "email": "billing@consistency.ai",
            "phone": "+1 (800) 555-0199",
            "tax_id": "US-987654321"
        },
        "customer": {
            "name": user.get('name', 'Valued Customer'),
            "email": user.get('email', 'customer@example.com'),
            "address": "418 Karambakkudi, Pudukkottai 622304, TN",
            "phone": "+91 98765 43210"
        },
        "items": [
            {
                "description": "Consistency Tracker Pro OS - Annual Subscription",
                "category": "Software / SaaS",
                "qty": 1,
                "unit_price": 149.00,
                "amount": 149.00
            },
            {
                "description": "AI Personal Life Coach & Habit Generator Add-on",
                "category": "AI Services",
                "qty": 1,
                "unit_price": 49.00,
                "amount": 49.00
            },
            {
                "description": "Priority Cloud Heatmap Analytics & Backup",
                "category": "Infrastructure",
                "qty": 12,
                "unit_price": 2.50,
                "amount": 30.00
            }
        ],
        "subtotal": 228.00,
        "tax": 18.24,
        "discount": 20.00,
        "total": 226.24
    }
    
    return render_template('invoice.html', user=user, invoice=invoice_data)


@app.route('/api/roadmap/generate', methods=['POST'])
def generate_roadmap():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    
    data = request.get_json(silent=True) or {}
    topic = clean_text(data.get('topic'), 120) or 'General Learning'
    duration = clean_text(data.get('duration'), 60) or '1 month'
    
    try:
        if not openai_client:
            raise Exception("OpenAI API key not configured")
            
        completion = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            response_format={ "type": "json_object" },
            messages=[
                {"role": "system", "content": 'You are an expert curriculum designer. Output a roadmap strictly in this JSON format: {"title": "String", "modules": [{"id": "m1", "title": "Module 1 - Topic", "weeks": [{"title": "Day/Week X", "tasks": [{"id": "uuid", "title": "Task Name", "completed": false}]}]}]}'},
                {"role": "user", "content": f"Create a comprehensive learning roadmap for: {topic}. The total duration is {duration}. Structure the timeline (e.g., daily or weekly) appropriately based on the duration to give actionable tasks for the user to achieve the work."}
            ]
        )
        
        roadmap_json_str = completion.choices[0].message.content
    except Exception as e:
        print(f"OpenAI Roadmap Error (using smart fallback): {e}")
        # MOCK FALLBACK IF OPENAI FAILS OR NOT CONFIGURED
        import json
        roadmap_json_str = json.dumps({
            "title": f"Mastering {topic} in {duration}",
            "modules": [
                {
                    "id": "m1",
                    "title": "Phase 1: Foundations",
                    "weeks": [
                        {
                            "title": "Week 1",
                            "tasks": [
                                {"title": f"Introduction to {topic}", "completed": False},
                                {"title": "Setup development environment", "completed": False},
                                {"title": "Basic syntax and rules", "completed": False}
                            ]
                        }
                    ]
                },
                {
                    "id": "m2",
                    "title": "Phase 2: Intermediate Concepts",
                    "weeks": [
                        {
                            "title": "Week 2",
                            "tasks": [
                                {"title": "Deep dive into core mechanics", "completed": False},
                                {"title": "Build a mini project", "completed": False}
                            ]
                        }
                    ]
                }
            ]
        })
        
    try:
        import json
        import uuid
        roadmap_data = json.loads(roadmap_json_str)
        
        # Ensure UUIDs for tasks if AI didn't generate proper ones
        for i, m in enumerate(roadmap_data.get('modules', [])):
            if not m.get('id'): m['id'] = f"m{i}"
            for w in m.get('weeks', []):
                for t in w.get('tasks', []):
                    if not t.get('id'):
                        t['id'] = str(uuid.uuid4())
                    t['completed'] = False
                    
        return jsonify(roadmap_data)
    except Exception as e:
        print(f"JSON Parse Error: {e}")
        return jsonify({"error": "Failed to generate roadmap"}), 500

@app.route('/api/roadmap/confirm', methods=['POST'])
def confirm_roadmap():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    if not supabase:
        return db_error("Database is not configured.")

    data = request.get_json(silent=True) or {}
    roadmap = data.get('roadmap')
    if not isinstance(roadmap, dict) or not roadmap:
        return jsonify({"error": "Invalid data"}), 400

    try:
        save_roadmap(user['id'], roadmap)
    except Exception as e:
        print(f"Supabase roadmap save error: {e}", flush=True)
        return db_error("Could not save your roadmap. Please try again.")

    return jsonify({"success": True, "redirect": url_for('study_page')})

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    # Debug mode must never be enabled in production.
    app.run(host='0.0.0.0', port=port, debug=not IS_PRODUCTION)


