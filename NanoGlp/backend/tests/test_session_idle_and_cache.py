"""TDD suite for HttpOnly session cookie, 2-hour sliding idle timeout, revocation, and cache-busting."""
import atexit
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_session_cache_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_session_cache.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app import database as db_mod  # noqa: E402
from app import main as main_mod  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import Base, get_db  # noqa: E402
import app.models  # noqa: F401, E402
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.auth_session import AuthSession  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.api.v1.endpoints.auth import reset_login_rate_limiter  # noqa: E402
from app.utils.security import get_password_hash  # noqa: E402


class SessionIdleAndCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_db_url = settings.DATABASE_URL
        cls._orig_engine = db_mod.engine
        cls._orig_session_local = db_mod.SessionLocal
        cls._orig_main_engine = main_mod.engine
        cls._orig_main_session_local = main_mod.SessionLocal

        db_url = f"sqlite:///{Path(TMP.name).as_posix()}/test_session_cache.db"
        settings.DATABASE_URL = db_url
        cls.engine = create_engine(db_url, connect_args={"check_same_thread": False})
        cls.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=cls.engine)
        db_mod.engine = cls.engine
        db_mod.SessionLocal = cls.SessionLocal
        main_mod.engine = cls.engine
        main_mod.SessionLocal = cls.SessionLocal
        atexit.register(cls.engine.dispose)

        def override_db():
            db = cls.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        main_mod.app.dependency_overrides[get_db] = override_db

    @classmethod
    def tearDownClass(cls):
        main_mod.app.dependency_overrides.pop(get_db, None)
        main_mod.engine = cls._orig_main_engine
        main_mod.SessionLocal = cls._orig_main_session_local
        db_mod.engine = cls._orig_engine
        db_mod.SessionLocal = cls._orig_session_local
        settings.DATABASE_URL = cls._orig_db_url
        cls.engine.dispose()

    def setUp(self):
        reset_login_rate_limiter()
        Base.metadata.drop_all(bind=self.engine)
        Base.metadata.create_all(bind=self.engine)
        with self.SessionLocal() as db:
            self.admin = User(
                username="yigit.test",
                email="yigit@example.com",
                full_name="Yiğit Test",
                role=UserRole.SYSADMIN,
                is_active=True,
                hashed_password=get_password_hash("AdminPass123!"),
            )
            self.sales = User(
                username="esra.test",
                email="esra@example.com",
                full_name="Esra Test",
                role="SALES",
                is_active=True,
                hashed_password=get_password_hash("SalesPass123!"),
            )
            db.add_all([self.admin, self.sales])
            db.commit()
            db.refresh(self.admin)
            db.refresh(self.sales)
            self.admin_id = self.admin.id
            self.sales_id = self.sales.id

    def test_01_login_sets_httponly_session_cookie_without_max_age_and_csrf_guard(self):
        with TestClient(main_mod.app) as client:
            r_login = client.post(
                "/api/v1/auth/login",
                json={"username": "esra.test", "password": "SalesPass123!"},
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_login.status_code, 200, r_login.text)
            body = r_login.json()
            self.assertEqual(body["idle_timeout_seconds"], 7200)
            self.assertTrue(body["session_expires_at"])

            set_cookie = r_login.headers.get("set-cookie", "")
            self.assertIn(f"{settings.SESSION_COOKIE_NAME}=", set_cookie)
            self.assertIn("httponly", set_cookie.lower())
            self.assertIn("samesite=lax", set_cookie.lower())
            self.assertNotIn("max-age=", set_cookie.lower())
            self.assertNotIn("expires=", set_cookie.lower())

            # Cookie-only GET /auth/me succeeds and exposes idle headers
            r_me = client.get("/api/v1/auth/me")
            self.assertEqual(r_me.status_code, 200, r_me.text)
            self.assertEqual(r_me.json()["username"], "esra.test")
            self.assertTrue(r_me.headers.get("x-session-expires-at"))
            self.assertEqual(r_me.headers.get("x-session-idle-timeout"), "7200")

            # Cookie-only unsafe POST WITHOUT X-Requested-With / same-origin -> 403 CSRF guard
            r_csrf_block = client.post("/api/v1/auth/touch")
            self.assertEqual(r_csrf_block.status_code, 403, r_csrf_block.text)

            # With X-Requested-With: XMLHttpRequest -> 200 OK
            r_touch = client.post("/api/v1/auth/touch", headers={"X-Requested-With": "XMLHttpRequest"})
            self.assertEqual(r_touch.status_code, 200, r_touch.text)
            self.assertEqual(r_touch.json()["idle_timeout_seconds"], 7200)

    def test_02_two_hour_sliding_idle_and_passive_poll_exemption(self):
        from app.utils import security as sec

        t0 = datetime(2026, 12, 24, 9, 0, 0, tzinfo=timezone.utc)
        with patch.object(sec, "_utc_now", return_value=t0):
            with TestClient(main_mod.app) as client:
                r_login = client.post(
                    "/api/v1/auth/login",
                    json={"username": "esra.test", "password": "SalesPass123!"},
                    headers={"X-Requested-With": "XMLHttpRequest"},
                )
                self.assertEqual(r_login.status_code, 200, r_login.text)

                with self.SessionLocal() as db:
                    sess = db.query(AuthSession).filter(AuthSession.user_id == self.sales_id).one()
                    sid = sess.id
                    self.assertEqual(sess.last_activity_at, t0.replace(tzinfo=None))

                # Active GET at T+4m (below 5m cookie refresh threshold!) updates last_activity_at in DB
                t_4m = t0 + timedelta(minutes=4)
                with patch.object(sec, "_utc_now", return_value=t_4m):
                    r_me4 = client.get("/api/v1/auth/me")
                    self.assertEqual(r_me4.status_code, 200, r_me4.text)
                with self.SessionLocal() as db:
                    sess = db.get(AuthSession, sid)
                    self.assertEqual(sess.last_activity_at, t_4m.replace(tzinfo=None))

                # Active request at T+121m (only 1h57m idle!) MUST SUCCEED (no early exp collision!)
                t_121m = t0 + timedelta(minutes=121)
                with patch.object(sec, "_utc_now", return_value=t_121m):
                    r_me121 = client.get("/api/v1/auth/me")
                    self.assertEqual(r_me121.status_code, 200, r_me121.text)
                    # Should also slide the session cookie forward!
                    self.assertIn(f"{settings.SESSION_COOKIE_NAME}=", r_me121.headers.get("set-cookie", ""))

                # Passive background pollers at T+180m (59m after T+121m) MUST NOT update last_activity_at!
                t_180m = t_121m + timedelta(minutes=59)
                with patch.object(sec, "_utc_now", return_value=t_180m):
                    r_notif = client.get("/api/v1/notifications/my")
                    self.assertEqual(r_notif.status_code, 200, r_notif.text)
                    r_bg = client.get("/api/v1/auth/me", headers={"X-Background-Poll": "1"})
                    self.assertEqual(r_bg.status_code, 200, r_bg.text)
                    r_hb = client.post(
                        "/api/v1/auth/activity/open",
                        json={
                            "session_id": "11111111-1111-4111-8111-111111111111",
                            "opening_id": "22222222-2222-4222-8222-222222222222",
                        },
                        headers={"X-Requested-With": "XMLHttpRequest"},
                    )
                    self.assertEqual(r_hb.status_code, 200, r_hb.text)
                with self.SessionLocal() as db:
                    sess = db.get(AuthSession, sid)
                    self.assertEqual(
                        sess.last_activity_at,
                        t_121m.replace(tzinfo=None),
                        "Passive background pollers must NEVER extend last_activity_at",
                    )

                # At T+242m (121 minutes idle since T+121m) -> 401 SESSION_IDLE_EXPIRED + clear cookie!
                t_idle = t_121m + timedelta(minutes=121)
                with patch.object(sec, "_utc_now", return_value=t_idle):
                    r_exp = client.get("/api/v1/auth/me")
                    self.assertEqual(r_exp.status_code, 401, r_exp.text)
                    self.assertEqual(r_exp.headers.get("x-auth-reason"), "SESSION_IDLE_EXPIRED")
                    self.assertIn("2 saat hareketsizlik", r_exp.json()["detail"])
                    self.assertIn("max-age=0", r_exp.headers.get("set-cookie", "").lower())

                with self.SessionLocal() as db:
                    sess = db.get(AuthSession, sid)
                    self.assertIsNotNone(sess.revoked_at)
                    self.assertEqual(sess.revoke_reason, "IDLE_TIMEOUT")
                    # Ensure auth_sessions never floods audit_logs!
                    spam = db.query(AuditLog).filter(AuditLog.entity_name == "AuthSession").count()
                    self.assertEqual(spam, 0)

    def test_03_logout_password_reset_deactivation_revoke_without_cookie_overwrite(self):
        from app.utils import security as sec

        t0 = datetime(2026, 12, 24, 10, 0, 0, tzinfo=timezone.utc)
        with patch.object(sec, "_utc_now", return_value=t0):
            with TestClient(main_mod.app) as client:
                r_login = client.post(
                    "/api/v1/auth/login",
                    json={"username": "esra.test", "password": "SalesPass123!"},
                    headers={"X-Requested-With": "XMLHttpRequest"},
                )
                self.assertEqual(r_login.status_code, 200)
                bearer_tok = r_login.json()["access_token"]

                # Logout after 10 minutes (>5m refresh window!) must delete cookie, NOT refresh it!
                t_10m = t0 + timedelta(minutes=10)
                with patch.object(sec, "_utc_now", return_value=t_10m):
                    r_out = client.post(
                        "/api/v1/auth/logout",
                        json={"reason": "LOGOUT"},
                        headers={"X-Requested-With": "XMLHttpRequest"},
                    )
                    self.assertEqual(r_out.status_code, 200, r_out.text)
                    set_cookies = [v for k, v in r_out.headers.multi_items() if k.lower() == "set-cookie"]
                    self.assertEqual(len(set_cookies), 1, f"Expected single delete cookie header, got: {set_cookies}")
                    self.assertIn("max-age=0", set_cookies[0].lower())

                    # Even replaying copied Bearer token MUST fail with 401 SESSION_REVOKED!
                    r_replay = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bearer_tok}"})
                    self.assertEqual(r_replay.status_code, 401)
                    self.assertEqual(r_replay.headers.get("x-auth-reason"), "SESSION_REVOKED")

                # Admin password reset revokes target user's active session immediately
                r_s2 = client.post(
                    "/api/v1/auth/login",
                    json={"username": "esra.test", "password": "SalesPass123!"},
                    headers={"X-Requested-With": "XMLHttpRequest"},
                )
                sales_tok2 = r_s2.json()["access_token"]
                client.cookies.clear()
                r_adm = client.post(
                    "/api/v1/auth/login",
                    json={"username": "yigit.test", "password": "AdminPass123!"},
                    headers={"X-Requested-With": "XMLHttpRequest"},
                )
                self.assertEqual(r_adm.status_code, 200)
                r_pw = client.put(
                    f"/api/v1/users/{self.sales_id}",
                    json={"password": "NewSalesPass999!"},
                    headers={"X-Requested-With": "XMLHttpRequest"},
                )
                self.assertEqual(r_pw.status_code, 200, r_pw.text)
                r_revoked = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {sales_tok2}"})
                self.assertEqual(r_revoked.status_code, 401)
                self.assertEqual(r_revoked.headers.get("x-auth-reason"), "SESSION_REVOKED")

    def test_04_cache_control_headers_and_build_id_detection(self):
        from app.utils.build_version import get_frontend_build_id

        with tempfile.TemporaryDirectory(prefix="nanoglp_dist_") as fake_dist_str:
            fake_dist = Path(fake_dist_str)
            assets_dir = fake_dist / "assets"
            assets_dir.mkdir(parents=True, exist_ok=True)
            (fake_dist / "index.html").write_text("<!doctype html><html><body>NanoLab</body></html>", encoding="utf-8")
            (fake_dist / "version.json").write_text(json.dumps({"build_id": "build-v1-abc"}), encoding="utf-8")
            (assets_dir / "index-abc123.js").write_text("console.log('v1');", encoding="utf-8")

            self.assertEqual(get_frontend_build_id(fake_dist), "build-v1-abc")

            with patch.object(main_mod, "FRONTEND_DIST_DIR", fake_dist):
                fresh_app = main_mod.create_app(is_production=False)
                fresh_app.dependency_overrides[get_db] = main_mod.app.dependency_overrides[get_db]
                with TestClient(fresh_app) as client:
                    # Root HTML & deep SPA route -> strict no-store + X-App-Build-Id
                    for spa_path in ("/", "/samples", "/login"):
                        r_html = client.get(spa_path, headers={"Accept": "text/html"})
                        self.assertEqual(r_html.status_code, 200, f"{spa_path}: {r_html.text}")
                        cc = r_html.headers.get("cache-control", "").lower()
                        self.assertIn("no-store", cc)
                        self.assertIn("no-cache", cc)
                        self.assertEqual(r_html.headers.get("pragma", "").lower(), "no-cache")
                        self.assertEqual(r_html.headers.get("expires"), "0")
                        self.assertEqual(r_html.headers.get("x-app-build-id"), "build-v1-abc")

                    # version.json -> strict no-store
                    r_ver = client.get("/version.json")
                    self.assertEqual(r_ver.status_code, 200)
                    self.assertIn("no-store", r_ver.headers.get("cache-control", "").lower())
                    self.assertEqual(r_ver.json()["build_id"], "build-v1-abc")

                    # Hashed /assets/* -> immutable long-lived cache
                    r_asset = client.get("/assets/index-abc123.js")
                    self.assertEqual(r_asset.status_code, 200)
                    self.assertIn("immutable", r_asset.headers.get("cache-control", "").lower())
                    self.assertIn("max-age=31536000", r_asset.headers.get("cache-control", "").lower())

                    # /api/v1/health -> no-store + build_id
                    r_health = client.get("/api/v1/health")
                    self.assertEqual(r_health.status_code, 200)
                    self.assertIn("no-store", r_health.headers.get("cache-control", "").lower())
                    self.assertEqual(r_health.json()["build_id"], "build-v1-abc")
                    self.assertEqual(r_health.headers.get("x-app-build-id"), "build-v1-abc")

                    # Simulate deploy: update version.json (bump mtime) -> header & health reflect build-v2 immediately!
                    v_path = fake_dist / "version.json"
                    v_path.write_text(json.dumps({"build_id": "build-v2-xyz"}), encoding="utf-8")
                    st = v_path.stat()
                    os.utime(v_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

                    r_health2 = client.get("/api/v1/health")
                    self.assertEqual(r_health2.json()["build_id"], "build-v2-xyz")
                    self.assertEqual(r_health2.headers.get("x-app-build-id"), "build-v2-xyz")

                    # Existing export endpoint Cache-Control: private, no-store MUST NOT be overwritten
                    r_adm = client.post(
                        "/api/v1/auth/login",
                        json={"username": "yigit.test", "password": "AdminPass123!"},
                        headers={"X-Requested-With": "XMLHttpRequest"},
                    )
                    self.assertEqual(r_adm.status_code, 200)
                    r_exp = client.get("/api/v1/samples/export-study-status")
                    self.assertEqual(r_exp.status_code, 200)
                    self.assertEqual(r_exp.headers.get("cache-control"), "private, no-store")

                    # Missing /assets/* must return 404, NEVER 200 text/html with immutable cache!
                    r_miss = client.get("/assets/does-not-exist-999.js")
                    self.assertEqual(r_miss.status_code, 404)
                    self.assertNotIn("immutable", (r_miss.headers.get("cache-control") or "").lower())

    def test_05_review_regressions_revocations_csrf_proxy_and_bearer_cookie_isolation(self):
        from starlette.requests import Request as StarletteRequest
        from app.config import settings
        from app.utils import security as security_mod
        from app.utils.security import is_secure_cookie_request

        t0 = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)

        # 1) Login CSRF blocks cross-site Origin / Sec-Fetch-Site, allows same-origin & API calls
        with TestClient(main_mod.app) as client:
            r_evil = client.post(
                "/api/v1/auth/login",
                data={"username": "esra.test", "password": "SalesPass123!"},
                headers={"Origin": "https://evil.example.com", "Sec-Fetch-Site": "cross-site"},
            )
            self.assertEqual(r_evil.status_code, 403)
            r_cross_no_origin = client.post(
                "/api/v1/auth/login",
                data={"username": "esra.test", "password": "SalesPass123!"},
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            self.assertEqual(r_cross_no_origin.status_code, 403)

            # 2) Cookie CSRF checks Origin scheme match (http vs https)
            r_login = client.post(
                "/api/v1/auth/login",
                json={"username": "esra.test", "password": "SalesPass123!"},
            )
            self.assertEqual(r_login.status_code, 200)
            r_scheme_mismatch = client.post(
                "/api/v1/auth/touch",
                headers={"Origin": "https://testserver", "Host": "testserver"},
            )
            self.assertEqual(r_scheme_mismatch.status_code, 403)
            r_scheme_match = client.post(
                "/api/v1/auth/touch",
                headers={"Origin": "http://testserver", "Host": "testserver"},
            )
            self.assertEqual(r_scheme_match.status_code, 200)

            # 3) Bearer 401 with invalid Bearer token MUST NOT clear valid browser session cookie!
            r_bad_bearer = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer totally.invalid.token"},
            )
            self.assertEqual(r_bad_bearer.status_code, 401)
            set_cookies_bad = r_bad_bearer.headers.get_list("set-cookie")
            self.assertFalse(
                any(settings.SESSION_COOKIE_NAME in sc and "max-age=0" in sc.lower() for sc in set_cookies_bad),
                f"Bearer 401 must not wipe valid browser cookie: {set_cookies_bad}",
            )
            # Cookie session still works right after!
            r_still_ok = client.get("/api/v1/auth/me")
            self.assertEqual(r_still_ok.status_code, 200)

        # 4) Self change-password keeps current sid alive while revoking a second session
        with TestClient(main_mod.app) as c1, TestClient(main_mod.app) as c2:
            r1 = c1.post("/api/v1/auth/login", json={"username": "esra.test", "password": "SalesPass123!"})
            r2 = c2.post("/api/v1/auth/login", json={"username": "esra.test", "password": "SalesPass123!"})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)

            r_chg = c1.post(
                "/api/v1/auth/change-password",
                json={"current_password": "SalesPass123!", "new_password": "SalesPassNew456!"},
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_chg.status_code, 200, r_chg.text)
            # Current session stays valid, other session is immediately revoked
            self.assertEqual(c1.get("/api/v1/auth/me").status_code, 200)
            r_other = c2.get("/api/v1/auth/me")
            self.assertEqual(r_other.status_code, 401)
            self.assertEqual(r_other.headers.get("x-auth-reason"), "SESSION_REVOKED")

        # 5) Admin deactivation (is_active=False) immediately revokes active sessions; DELETE user cleans auth_sessions
        with TestClient(main_mod.app) as c_adm, TestClient(main_mod.app) as c_temp:
            self.assertEqual(
                c_adm.post("/api/v1/auth/login", json={"username": "yigit.test", "password": "AdminPass123!"}).status_code,
                200,
            )
            r_new = c_adm.post(
                "/api/v1/users",
                json={
                    "username": "temp.deact",
                    "email": "temp.deact@example.com",
                    "full_name": "Temp User",
                    "password": "TempPass123!",
                    "role": "SALES",
                },
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
            self.assertIn(r_new.status_code, (200, 201), r_new.text)
            temp_id = r_new.json()["id"]

            self.assertEqual(
                c_temp.post("/api/v1/auth/login", json={"username": "temp.deact", "password": "TempPass123!"}).status_code,
                200,
            )
            self.assertEqual(c_temp.get("/api/v1/auth/me").status_code, 200)

            # Deactivate -> revokes active session immediately
            r_deact = c_adm.put(
                f"/api/v1/users/{temp_id}",
                json={"is_active": False},
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_deact.status_code, 200, r_deact.text)
            self.assertEqual(c_temp.get("/api/v1/auth/me").status_code, 401)
            with self.SessionLocal() as db:
                row = db.query(AuthSession).filter(AuthSession.user_id == temp_id).first()
                self.assertIsNotNone(row)
                self.assertEqual(row.revoke_reason, "USER_DEACTIVATED")

            # Delete user -> cleans auth_sessions rows cleanly
            r_del = c_adm.delete(
                f"/api/v1/users/{temp_id}",
                headers={"X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_del.status_code, 200, r_del.text)
            with self.SessionLocal() as db:
                self.assertEqual(db.query(AuthSession).filter(AuthSession.user_id == temp_id).count(), 0)

        # 6) Concurrent revocation during non-touch throttled request returns 401 SESSION_REVOKED (no refreshed Set-Cookie)
        with patch.object(security_mod, "_utc_now", return_value=t0):
            with TestClient(main_mod.app) as client:
                self.assertEqual(
                    client.post("/api/v1/auth/login", json={"username": "yigit.test", "password": "AdminPass123!"}).status_code,
                    200,
                )
                with self.SessionLocal() as db:
                    sess = db.query(AuthSession).filter(AuthSession.user_id == self.admin_id).order_by(AuthSession.created_at.desc()).first()
                    sid = sess.id

                # Move 10m forward (so remaining_sec < slide threshold, would trigger cookie refresh)
                # and intercept AuthSession UPDATE to simulate concurrent logout revoking the row before UPDATE runs.
                t10 = t0 + timedelta(minutes=10)
                orig_query = self.SessionLocal().query

                from sqlalchemy.orm import Query as SAQuery
                orig_update = SAQuery.update

                def racing_update(q_self, values, *args, **kwargs):
                    # Before non-touch last_activity_at update runs, revoke the session from another connection!
                    if AuthSession.last_activity_at in values:
                        with self.SessionLocal() as db2:
                            db2.query(AuthSession).filter(AuthSession.id == sid).update(
                                {AuthSession.revoked_at: t10.replace(tzinfo=None), AuthSession.revoke_reason: "LOGOUT"}
                            )
                            db2.commit()
                    return orig_update(q_self, values, *args, **kwargs)

                with patch.object(security_mod, "_utc_now", return_value=t10), patch.object(SAQuery, "update", racing_update):
                    r_race = client.get("/api/v1/auth/me")
                    self.assertEqual(r_race.status_code, 401)
                    self.assertEqual(r_race.headers.get("x-auth-reason"), "SESSION_REVOKED")
                    sc_race = r_race.headers.get_list("set-cookie")
                    self.assertFalse(
                        any(settings.SESSION_COOKIE_NAME in sc and "max-age=0" not in sc.lower() for sc in sc_race),
                        f"Concurrent revoked request must NEVER emit refreshed cookie: {sc_race}",
                    )

        # 7) Trusted proxy X-Forwarded-Proto vs untrusted peer vs explicit SESSION_COOKIE_SECURE
        def make_req(scheme="http", client_host="10.0.0.5", xfp=None):
            hdrs = []
            if xfp:
                hdrs.append((b"x-forwarded-proto", xfp.encode()))
            return StarletteRequest({
                "type": "http",
                "method": "GET",
                "scheme": scheme,
                "path": "/api/v1/auth/login",
                "query_string": b"",
                "server": ("testserver", 443 if scheme == "https" else 80),
                "client": (client_host, 12345),
                "headers": hdrs,
            })

        with patch.object(settings, "SESSION_COOKIE_SECURE", None), patch.object(settings, "TRUSTED_PROXY_CIDRS", "10.0.0.0/8"):
            self.assertTrue(is_secure_cookie_request(make_req("http", "10.0.0.5", "https")))
            self.assertFalse(is_secure_cookie_request(make_req("http", "203.0.113.9", "https")))
            self.assertTrue(is_secure_cookie_request(make_req("https", "203.0.113.9", None)))
        with patch.object(settings, "SESSION_COOKIE_SECURE", True), patch.object(settings, "TRUSTED_PROXY_CIDRS", ""):
            self.assertTrue(is_secure_cookie_request(make_req("http", "127.0.0.1", None)))


atexit.register(TMP.cleanup)

if __name__ == "__main__":
    unittest.main()
