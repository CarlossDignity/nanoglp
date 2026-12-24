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


atexit.register(TMP.cleanup)

if __name__ == "__main__":
    unittest.main()
