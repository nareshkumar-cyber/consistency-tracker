"""Auth / API regression tests for the Consistency Tracker Flask app.

These tests run the real Flask routes with an in-memory fake of the Supabase
client, so they verify application logic (validation, password hashing, session
handling, ownership checks, guest-login removal) without touching a real
database. Run with:

    python -m unittest discover -s tests -v
"""

import os
import sys
import unittest
import uuid
from datetime import date

# Configure the environment BEFORE importing the app: no network, no real keys.
os.environ["FLASK_SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["SUPABASE_URL"] = "https://fake-project.supabase.co"
os.environ["SUPABASE_KEY"] = "fake-publishable-key"
os.environ.pop("SUPABASE_SERVICE_ROLE_KEY", None)
os.environ.pop("VERCEL", None)
os.environ.pop("VERCEL_ENV", None)
os.environ["FLASK_ENV"] = "development"
os.environ.pop("OPENAI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402


class FakeResult:
    def __init__(self, data):
        self.data = data


UNIQUE_KEYS = {
    "users": ["email"],
    "habit_logs": ["habit_id", "completed_date"],
    "workout_logs": ["habit_id", "log_date"],
    "roadmaps": ["user_id"],
}


class FakeQuery:
    def __init__(self, db, table):
        self.db = db
        self.table = table
        self.filters = []
        self._limit = None
        self._order = None
        self._action = "select"
        self._payload = None
        self._on_conflict = None

    # --- query builders -------------------------------------------------
    def select(self, *args, **kwargs):
        return self

    def eq(self, column, value):
        self.filters.append(("eq", column, value))
        return self

    def in_(self, column, values):
        self.filters.append(("in", column, list(values)))
        return self

    def limit(self, value):
        self._limit = value
        return self

    def order(self, column, desc=False):
        self._order = (column, desc)
        return self

    def insert(self, payload):
        self._action = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._action = "update"
        self._payload = payload
        return self

    def upsert(self, payload, on_conflict=None):
        self._action = "upsert"
        self._payload = payload
        self._on_conflict = on_conflict
        return self

    def delete(self):
        self._action = "delete"
        return self

    # --- helpers --------------------------------------------------------
    def _rows(self):
        return self.db.tables.setdefault(self.table, [])

    def _match(self, row):
        for op, column, value in self.filters:
            if op == "eq" and row.get(column) != value:
                return False
            if op == "in" and row.get(column) not in value:
                return False
        return True

    def _check_unique(self, candidate, ignore_index=None):
        for keys in [UNIQUE_KEYS.get(self.table, [])]:
            if not keys or not all(candidate.get(k) is not None for k in keys):
                continue
            for index, row in enumerate(self._rows()):
                if index == ignore_index:
                    continue
                if all(row.get(k) == candidate.get(k) for k in keys):
                    raise Exception(
                        'duplicate key value violates unique constraint "%s"' % "_".join(keys)
                    )

    def _new_id(self):
        return str(uuid.uuid4())

    # --- execution ------------------------------------------------------
    def execute(self):
        rows = self._rows()

        if self._action == "insert":
            payload = self._payload
            candidate = dict(payload)
            candidate.setdefault("id", self._new_id())
            self._check_unique(candidate)
            rows.append(candidate)
            return FakeResult([candidate])

        if self._action == "upsert":
            payload = self._payload
            keys = (self._on_conflict or "").split(",") if self._on_conflict else []
            keys = [k for k in keys if k]
            for index, row in enumerate(rows):
                if keys and all(row.get(k) == payload.get(k) for k in keys):
                    row.update(payload)
                    return FakeResult([row])
            candidate = dict(payload)
            candidate.setdefault("id", self._new_id())
            rows.append(candidate)
            return FakeResult([candidate])

        if self._action == "update":
            updated = []
            for row in rows:
                if self._match(row):
                    row.update(self._payload)
                    updated.append(row)
            return FakeResult(updated)

        if self._action == "delete":
            removed = [row for row in rows if self._match(row)]
            self.db.tables[self.table] = [row for row in rows if not self._match(row)]
            return FakeResult(removed)

        matched = [dict(row) for row in rows if self._match(row)]
        if self._order:
            column, desc = self._order
            matched.sort(key=lambda row: str(row.get(column) or ""), reverse=desc)
        if self._limit is not None:
            matched = matched[: self._limit]
        return FakeResult(matched)


class FakeDB:
    def __init__(self):
        self.tables = {
            "users": [],
            "habits": [],
            "habit_logs": [],
            "workout_logs": [],
            "roadmaps": [],
        }

    def table(self, name):
        return FakeQuery(self, name)


class AuthFlowTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        app_module.supabase = self.db
        app_module._THROTTLE_HITS.clear()
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()

    # --- helpers --------------------------------------------------------
    def _insert_user(self, email="existing@example.com", password="Password123", name="Existing"):
        user = {
            "id": str(uuid.uuid4()),
            "email": email,
            "name": name,
            "password_hash": generate_password_hash(password) if password else None,
        }
        self.db.tables["users"].append(user)
        return user

    def _login(self, email, password):
        return self.client.post("/api/auth/login", json={"email": email, "password": password})

    def _is_logged_in(self):
        with self.client.session_transaction() as flask_session:
            return bool(flask_session.get("user")) and flask_session.get("sv") == 2

    # --- registration ---------------------------------------------------
    def test_register_creates_hashed_user_and_session(self):
        res = self.client.post(
            "/api/auth/register",
            json={"name": "Alice", "email": "Alice@Example.com", "password": "Password123"},
        )
        self.assertEqual(res.status_code, 201, res.get_data(as_text=True))
        self.assertTrue(res.get_json()["success"])

        users = self.db.tables["users"]
        self.assertEqual(len(users), 1)
        self.assertEqual(users[0]["email"], "alice@example.com")
        self.assertNotEqual(users[0]["password_hash"], "Password123")
        self.assertTrue(users[0]["password_hash"].startswith("scrypt") or ":" in users[0]["password_hash"])
        self.assertTrue(self._is_logged_in())

    def test_register_rejects_duplicate_email(self):
        self._insert_user(email="dupe@example.com")
        res = self.client.post(
            "/api/auth/register",
            json={"name": "Bob", "email": "dupe@example.com", "password": "Password123"},
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(len(self.db.tables["users"]), 1)

    def test_register_rejects_google_only_email(self):
        self._insert_user(email="google@example.com", password=None)
        res = self.client.post(
            "/api/auth/register",
            json={"name": "G", "email": "google@example.com", "password": "Password123"},
        )
        self.assertEqual(res.status_code, 409)
        self.assertIn("Google", res.get_json()["error"])

    def test_register_rejects_short_password_and_bad_email(self):
        short = self.client.post(
            "/api/auth/register",
            json={"name": "A", "email": "a@example.com", "password": "short"},
        )
        self.assertEqual(short.status_code, 400)

        bad_email = self.client.post(
            "/api/auth/register",
            json={"name": "A", "email": "not-an-email", "password": "Password123"},
        )
        self.assertEqual(bad_email.status_code, 400)

    # --- password login -------------------------------------------------
    def test_login_with_correct_password(self):
        user = self._insert_user()
        res = self._login("existing@example.com", "Password123")
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        self.assertEqual(res.get_json()["user"]["id"], user["id"])
        self.assertTrue(self._is_logged_in())

    def test_login_rejects_wrong_password(self):
        self._insert_user()
        res = self._login("existing@example.com", "WrongPassword")
        self.assertEqual(res.status_code, 401)
        self.assertFalse(self._is_logged_in())

    def test_login_rejects_unknown_email(self):
        res = self._login("nobody@example.com", "Password123")
        self.assertEqual(res.status_code, 401)

    def test_login_never_allows_passwordless_access(self):
        self._insert_user(email="google@example.com", password=None)
        res = self._login("google@example.com", "anything")
        self.assertEqual(res.status_code, 401)
        self.assertIn("Google", res.get_json()["error"])

        empty = self.client.post("/api/auth/login", json={"email": "google@example.com"})
        self.assertEqual(empty.status_code, 400)

    # --- guest login removal -------------------------------------------
    def test_guest_routes_removed(self):
        for path in ("/login-guest", "/guest", "/api/auth/guest"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_no_mock_auth_symbols_left(self):
        with open(app_module.__file__, encoding="utf-8") as handle:
            source = handle.read()
        for forbidden in ("MOCK_USERS", "login_guest", "mock_db.json", "MOCK_HABITS"):
            self.assertNotIn(forbidden, source, forbidden)

    # --- logout / session ----------------------------------------------
    def test_logout_clears_session(self):
        self._insert_user()
        self._login("existing@example.com", "Password123")
        self.assertTrue(self._is_logged_in())

        res = self.client.get("/logout")
        self.assertEqual(res.status_code, 302)
        self.assertFalse(self._is_logged_in())

        dashboard = self.client.get("/dashboard")
        self.assertEqual(dashboard.status_code, 302)
        self.assertIn("/auth", dashboard.headers["Location"])

    def test_dashboard_requires_login(self):
        res = self.client.get("/dashboard")
        self.assertEqual(res.status_code, 302)
        self.assertIn("/auth", res.headers["Location"])

    def test_old_session_version_is_rejected(self):
        with self.client.session_transaction() as flask_session:
            flask_session["user"] = {"id": str(uuid.uuid4()), "email": "old@example.com", "name": "Old"}
            flask_session["sv"] = 1
        res = self.client.get("/dashboard")
        self.assertEqual(res.status_code, 302)

    # --- google oauth ---------------------------------------------------
    def test_google_login_creates_then_reuses_user(self):
        from unittest.mock import patch

        info = {"email": "New.Google@example.com", "email_verified": True, "name": "New Google"}

        with patch.object(app_module.oauth.google, "authorize_access_token", return_value={"userinfo": info}):
            first = self.client.get("/authorize")
            self.assertEqual(first.status_code, 302)
            self.assertIn("/dashboard", first.headers["Location"])

        google_users = [u for u in self.db.tables["users"] if u["email"] == "new.google@example.com"]
        self.assertEqual(len(google_users), 1)
        self.assertFalse(google_users[0].get("password_hash"))
        self.assertTrue(self._is_logged_in())

        self.client.get("/logout")

        with patch.object(app_module.oauth.google, "authorize_access_token", return_value={"userinfo": info}):
            second = self.client.get("/authorize")
            self.assertEqual(second.status_code, 302)
            self.assertIn("/dashboard", second.headers["Location"])

        google_users = [u for u in self.db.tables["users"] if u["email"] == "new.google@example.com"]
        self.assertEqual(len(google_users), 1, "existing Google user must be reused, not duplicated")

    def test_google_unverified_email_is_rejected_without_creating_user(self):
        from unittest.mock import patch

        info = {"email": "unverified@example.com", "email_verified": False, "name": "Nope"}
        with patch.object(app_module.oauth.google, "authorize_access_token", return_value={"userinfo": info}):
            res = self.client.get("/authorize")

        self.assertEqual(res.status_code, 302)
        self.assertIn("/auth", res.headers["Location"])
        self.assertEqual(len(self.db.tables["users"]), 0)

    def test_google_failure_does_not_create_user(self):
        from unittest.mock import patch

        with patch.object(app_module.oauth.google, "authorize_access_token", side_effect=Exception("bad token")):
            res = self.client.get("/authorize")

        self.assertEqual(res.status_code, 302)
        self.assertIn("error=", res.headers["Location"])
        self.assertEqual(len(self.db.tables["users"]), 0)

    def test_login_and_google_report_unreachable_database_clearly(self):
        class FailingQuery:
            def select(self, *args, **kwargs):
                return self

            def eq(self, *args, **kwargs):
                return self

            def execute(self):
                raise Exception("[Errno 11001] getaddrinfo failed")

        class FailingDB:
            def table(self, _name):
                return FailingQuery()

        from unittest.mock import patch

        app_module.supabase = FailingDB()
        res = self._login("existing@example.com", "Password123")
        self.assertEqual(res.status_code, 503)
        self.assertIn("unreachable", res.get_json()["error"].lower())

        info = {"email": "oauth@example.com", "email_verified": True, "name": "OAuth User"}
        with patch.object(app_module.oauth.google, "authorize_access_token", return_value={"userinfo": info}):
            oauth_res = self.client.get("/authorize")
        self.assertEqual(oauth_res.status_code, 302)
        self.assertIn("unreachable", oauth_res.headers["Location"].lower())

    def test_login_reports_schema_errors_clearly(self):
        class SchemaErrorQuery:
            def select(self, *args, **kwargs):
                return self

            def eq(self, *args, **kwargs):
                return self

            def execute(self):
                raise Exception("column users.password_hash does not exist")

        class SchemaErrorDB:
            def table(self, _name):
                return SchemaErrorQuery()

        app_module.supabase = SchemaErrorDB()
        res = self._login("existing@example.com", "Password123")
        self.assertEqual(res.status_code, 503)
        self.assertIn("schema.sql", res.get_json()["error"].lower())

    # --- habits / data layer -------------------------------------------
    def _login_existing(self):
        user = self._insert_user()
        self._login("existing@example.com", "Password123")
        return user

    def test_habit_create_and_retrieve(self):
        user = self._login_existing()
        created = self.client.post(
            "/api/habits",
            json={
                "name": "Morning Run",
                "schedule_time": "Morning",
                "start_time": "07:30",
                "end_time": "08:15",
                "start_date": "",
                "end_date": "",
            },
        )
        self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
        habit = created.get_json()
        self.assertIsNone(habit["start_date"], "empty dates must be stored as NULL, not ''")
        self.assertIsNone(habit["end_date"])
        self.assertEqual(habit["start_time"], "07:30:00" if habit["start_time"].count(":") == 2 else "07:30")
        self.assertEqual(habit["user_id"], user["id"])

        listed = self.client.get("/api/habits")
        self.assertEqual(listed.status_code, 200)
        habits = listed.get_json()
        self.assertEqual(len(habits), 1)
        self.assertEqual(habits[0]["name"], "Morning Run")
        self.assertFalse(habits[0]["completed_today"])
        self.assertEqual(habits[0]["progress"], None)

    def test_habit_invalid_time_rejected(self):
        self._login_existing()
        res = self.client.post("/api/habits", json={"name": "Bad", "start_time": "25:99"})
        self.assertEqual(res.status_code, 400)

    def test_mark_requires_ownership(self):
        owner = self._insert_user(email="owner@example.com")
        habit_id = str(uuid.uuid4())
        self.db.tables["habits"].append(
            {"id": habit_id, "user_id": owner["id"], "name": "Owner habit", "schedule_time": "Anytime"}
        )

        self._insert_user(email="intruder@example.com")
        self._login("intruder@example.com", "Password123")

        res = self.client.post("/api/habits/%s/mark" % habit_id)
        self.assertEqual(res.status_code, 404)
        self.assertEqual(len(self.db.tables["habit_logs"]), 0)

    def test_mark_toggles_and_stats(self):
        self._login_existing()
        habit = self.client.post("/api/habits", json={"name": "Read"}).get_json()

        first = self.client.post("/api/habits/%s/mark" % habit["id"])
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.get_json()["completed"])

        stats = self.client.get("/api/stats")
        self.assertEqual(stats.status_code, 200)
        self.assertEqual(stats.get_json()["total_completed"], 1)

        second = self.client.post("/api/habits/%s/mark" % habit["id"])
        self.assertFalse(second.get_json()["completed"])

    def test_tracker_log_persists_and_marks_habit(self):
        self._login_existing()
        habit = self.client.post("/api/habits", json={"name": "Python"}).get_json()

        res = self.client.post(
            "/api/tracker/%s/log" % habit["id"],
            json={
                "day_number": 1,
                "day_label": "Python Basics",
                "topic": "Variables",
                "subtopics_done": ["Variables & Data Types", "Print statements"],
                "notes": "Good session",
                "mood": "great",
            },
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        self.assertEqual(len(self.db.tables["workout_logs"]), 1)
        self.assertEqual(len(self.db.tables["habit_logs"]), 1)
        self.assertEqual(res.get_json()["log"]["date"], date.today().isoformat())

        tracker = self.client.get("/tracker/%s" % habit["id"])
        self.assertEqual(tracker.status_code, 200)
        self.assertIn(b"Python Basics", tracker.data)

    def test_heatmap_and_report(self):
        self._login_existing()
        habit = self.client.post("/api/habits", json={"name": "Walk"}).get_json()
        self.client.post("/api/habits/%s/mark" % habit["id"])

        heatmap = self.client.get("/api/heatmap")
        self.assertEqual(heatmap.status_code, 200)
        self.assertIn(date.today().isoformat(), heatmap.get_json())

        report = self.client.get("/api/report")
        self.assertEqual(report.status_code, 200)
        self.assertIn(b"Consistency Report", report.data)

    # --- deployment / config -------------------------------------------
    def test_health_endpoint(self):
        res = self.client.get("/api/health")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["database"], "ok")

    def test_app_exports_flask_app(self):
        self.assertTrue(hasattr(app_module, "app"))
        self.assertEqual(app_module.app.name, "app")

    def test_session_cookie_flags(self):
        config = app_module.app.config
        self.assertTrue(config["SESSION_COOKIE_HTTPONLY"])
        self.assertEqual(config["SESSION_COOKIE_SAMESITE"], "Lax")
        self.assertEqual(app_module.IS_PRODUCTION, False)

    def test_cross_origin_post_rejected(self):
        res = self.client.post(
            "/api/auth/login",
            json={"email": "a@example.com", "password": "Password123"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(res.status_code, 403)

    # --- configuration / crash regression ------------------------------
    def test_app_imports_without_any_configuration(self):
        """Regression: missing env vars must not crash the function at import."""
        import subprocess
        import tempfile

        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        stripped = {
            "FLASK_SECRET_KEY",
            "SUPABASE_URL",
            "SUPABASE_KEY",
            "SUPABASE_SERVICE_ROLE_KEY",
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "OPENAI_API_KEY",
            "VERCEL",
            "VERCEL_ENV",
            "FLASK_ENV",
        }
        env = {k: v for k, v in os.environ.items() if k not in stripped}
        env["PYTHONPATH"] = repo_root

        # Run from a scratch directory so load_dotenv() cannot pick up the
        # developer's real .env file.
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(
                [sys.executable, "-c", "import app; print('import-ok')"],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("import-ok", proc.stdout)
        self.assertIn("FLASK_SECRET_KEY", proc.stdout)

    def test_missing_session_key_shows_setup_page_instead_of_500(self):
        original_missing = list(app_module.CONFIG_MISSING)
        original_fatal = list(app_module.FATAL_CONFIG_MISSING)
        try:
            app_module.CONFIG_MISSING = ["FLASK_SECRET_KEY"]
            app_module.FATAL_CONFIG_MISSING = ["FLASK_SECRET_KEY"]

            page = self.client.get("/")
            self.assertEqual(page.status_code, 503)
            body = page.get_data(as_text=True)
            self.assertIn("Server configuration required", body)
            self.assertIn("FLASK_SECRET_KEY", body)

            api = self.client.get("/api/habits")
            self.assertEqual(api.status_code, 503)
            self.assertEqual(api.get_json()["missing"], ["FLASK_SECRET_KEY"])

            health = self.client.get("/api/health")
            self.assertEqual(health.status_code, 503)
            self.assertEqual(health.get_json()["status"], "misconfigured")
        finally:
            app_module.CONFIG_MISSING = original_missing
            app_module.FATAL_CONFIG_MISSING = original_fatal

    def test_missing_database_keeps_pages_up_and_fails_api_cleanly(self):
        original_missing = list(app_module.CONFIG_MISSING)
        original_fatal = list(app_module.FATAL_CONFIG_MISSING)
        original_supabase = app_module.supabase
        try:
            app_module.CONFIG_MISSING = ["SUPABASE_URL", "SUPABASE_KEY"]
            app_module.FATAL_CONFIG_MISSING = []
            app_module.supabase = None

            self.assertEqual(self.client.get("/").status_code, 200)
            self.assertEqual(self.client.get("/auth").status_code, 200)

            login = self.client.post(
                "/api/auth/login",
                json={"email": "a@example.com", "password": "Password123"},
            )
            self.assertEqual(login.status_code, 503)
            self.assertIn("unavailable", login.get_json()["error"].lower())

            health = self.client.get("/api/health")
            self.assertEqual(health.status_code, 503)
            self.assertEqual(health.get_json()["status"], "misconfigured")
        finally:
            app_module.CONFIG_MISSING = original_missing
            app_module.FATAL_CONFIG_MISSING = original_fatal
            app_module.supabase = original_supabase


if __name__ == "__main__":
    unittest.main(verbosity=2)
