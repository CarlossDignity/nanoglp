"""Hardened Odoo SSO exchange, browser binding, HMAC nonce anti-replay, multi-device sessions,
bounded outage fail-closed policy, durable retry outbox, RBAC, and legacy schema migration tests."""
import atexit
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest.mock import patch

tmp = tempfile.TemporaryDirectory(prefix="nanoglp_odoo_sso_")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp.name}/sso_test.db"
os.environ["UPLOAD_DIR"] = str(Path(tmp.name) / "uploads")
os.environ["ENV"] = "development"
os.environ["APP_ENV"] = "development"
os.environ["SEED_DEMO_SAMPLES"] = "false"
atexit.register(tmp.cleanup)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.config import settings
from app.database import Base, SessionLocal, engine
from app.main import _ensure_sqlite_columns, _initialize_database, app
from app.models.audit_log import AuditLog
from app.models.role_permission import ensure_default_role_permissions
from app.models.sso_security import SsoHmacNonce, SsoSession, SsoSyncOutbox
from app.models.user import User, UserRole
from app.models.user_access_log import UserAccessLog
from app.services.odoo_sso import SSO_BINDING_COOKIE, process_sso_sync_outbox
from app.utils.security import get_password_hash


TEST_SECRET = "a" * 64
TEST_UUID = "11111111-2222-3333-4444-555555555555"
TEST_DB = "test_odoo_db"
TEST_VERIFY_URL = "http://trusted-odoo.internal/nanoglp/sso/verify"
TEST_BIND_COOKIE = "browser_bind_nonce_1234567890abcdef"
TEST_STATE = "sso_state_value_1234567890abcdef"


def _sign(
    secret: str,
    ts: str,
    nonce: str,
    body: bytes,
    *,
    method: str = "POST",
    path: str = "",
    request_nonce: str = "",
) -> str:
    if request_nonce:
        prefix = f"{ts}.{nonce}.{request_nonce}.{method.upper()}.{path}."
    else:
        prefix = f"{ts}.{nonce}.{method.upper()}.{path}."
    return hmac.new(secret.encode("utf-8"), prefix.encode("utf-8") + body, hashlib.sha256).hexdigest()


class _FakeHttpResponse:
    def __init__(
        self,
        status_code: int,
        payload: dict,
        *,
        secret: str = TEST_SECRET,
        ts: str | None = None,
        nonce: str | None = None,
        method: str = "POST",
        path: str = "/nanoglp/sso/verify",
        request_nonce: str = "",
        tamper_sig: bool = False,
        tamper_req_nonce: str | None = None,
    ):
        self.status = status_code
        self._body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ts_val = ts if ts is not None else str(int(time.time()))
        nonce_val = nonce if nonce is not None else secrets.token_hex(16)
        corr_nonce = request_nonce or secrets.token_hex(16)
        sig = _sign(secret, ts_val, nonce_val, self._body, method=method, path=path, request_nonce=corr_nonce)
        if tamper_sig:
            sig = "0" * 64
        self.headers = {
            "X-Odoo-Timestamp": ts_val,
            "X-SSO-Nonce": nonce_val,
            "X-SSO-Request-Nonce": tamper_req_nonce if tamper_req_nonce is not None else corr_nonce,
            "X-Odoo-Signature": sig,
        }

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _valid_odoo_payload(
    odoo_user_id: int,
    login: str = "user@example.com",
    odoo_session_hash: str = "1" * 64,
) -> dict:
    clean_hash = (
        hashlib.sha256(odoo_session_hash.encode("utf-8")).hexdigest()
        if odoo_session_hash and len(odoo_session_hash) < 32
        else odoo_session_hash
    )
    return {
        "verified": True,
        "odoo_instance_uuid": TEST_UUID,
        "odoo_db": TEST_DB,
        "odoo_user_id": odoo_user_id,
        "odoo_session_hash": clean_hash,
        "odoo_login": login,
        "odoo_name": "Odoo User",
        "odoo_active": True,
        "issued_at": int(time.time()),
    }


def _req_header(req, name: str) -> str:
    for k, v in req.header_items():
        if k.lower() == name.lower():
            return str(v)
    return ""


def _mock_odoo_verify(payload: dict, **resp_kwargs):
    def _fake_urlopen(req, timeout=5.0):
        url = getattr(req, "full_url", str(req))
        req_nonce = _req_header(req, "X-SSO-Nonce")
        req_data = json.loads((req.data or b"{}").decode("utf-8"))
        if url.endswith("/nanoglp/sso/access-sync"):
            return _FakeHttpResponse(
                200,
                {
                    "synced": True,
                    "odoo_instance_uuid": TEST_UUID,
                    "odoo_db": TEST_DB,
                    "odoo_user_id": req_data.get("odoo_user_id"),
                    "has_nanoglp_access": bool(req_data.get("grant_access")),
                },
                path="/nanoglp/sso/access-sync",
                request_nonce=req_nonce,
            )
        if url.endswith("/nanoglp/sso/session-check"):
            return _FakeHttpResponse(
                200,
                {
                    "odoo_instance_uuid": TEST_UUID,
                    "odoo_db": TEST_DB,
                    "odoo_user_id": req_data.get("odoo_user_id"),
                    "active": True,
                    "checked_at": int(time.time()),
                },
                path="/nanoglp/sso/session-check",
                request_nonce=req_nonce,
            )
        return _FakeHttpResponse(
            200,
            payload,
            path="/nanoglp/sso/verify",
            request_nonce=req_nonce,
            **resp_kwargs,
        )

    return patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=_fake_urlopen)


class TestOdooSsoIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _initialize_database()
        cls.client = TestClient(app)

    def setUp(self):
        self._orig_sso = (
            settings.ODOO_SSO_ENABLED,
            settings.ODOO_SSO_VERIFY_URL,
            settings.ODOO_SSO_EXPECTED_INSTANCE_UUID,
            settings.ODOO_SSO_EXPECTED_DB,
            settings.ODOO_SSO_SHARED_SECRET,
            settings.ODOO_SSO_MAX_CLOCK_SKEW_SECONDS,
            settings.ODOO_SSO_SESSION_RECHECK_SECONDS,
            settings.ODOO_SSO_OUTAGE_GRACE_SECONDS,
        )
        settings.ODOO_SSO_ENABLED = True
        settings.ODOO_SSO_VERIFY_URL = TEST_VERIFY_URL
        settings.ODOO_SSO_EXPECTED_INSTANCE_UUID = TEST_UUID
        settings.ODOO_SSO_EXPECTED_DB = TEST_DB
        settings.ODOO_SSO_SHARED_SECRET = TEST_SECRET
        settings.ODOO_SSO_MAX_CLOCK_SKEW_SECONDS = 60
        settings.ODOO_SSO_SESSION_RECHECK_SECONDS = 300
        settings.ODOO_SSO_OUTAGE_GRACE_SECONDS = 900

        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)

        db = SessionLocal()
        try:
            ensure_default_role_permissions(db)
            pw_hash = get_password_hash("SyntheticTest2026!")
            db.add_all([
                User(
                    username="synth_sysadmin",
                    full_name="Sentetik SysAdmin",
                    email="sysadmin@example.com",
                    role=UserRole.SYSADMIN,
                    is_active=True,
                    hashed_password=pw_hash,
                    odoo_instance_uuid=TEST_UUID,
                    odoo_db=TEST_DB,
                    odoo_user_id=101,
                    sso_enabled=True,
                    token_version=1,
                ),
                User(
                    username="synth_analyst",
                    full_name="Sentetik Analist",
                    email="analyst@example.com",
                    role=UserRole.ANALYST,
                    is_active=True,
                    hashed_password=pw_hash,
                    odoo_instance_uuid=TEST_UUID,
                    odoo_db=TEST_DB,
                    odoo_user_id=102,
                    sso_enabled=True,
                    token_version=1,
                ),
                User(
                    username="synth_qa",
                    full_name="Sentetik QA",
                    email="qa@example.com",
                    role=UserRole.QA,
                    is_active=True,
                    hashed_password=pw_hash,
                    odoo_instance_uuid=TEST_UUID,
                    odoo_db=TEST_DB,
                    odoo_user_id=103,
                    sso_enabled=True,
                    token_version=1,
                ),
                User(
                    username="synth_exec",
                    full_name="Sentetik Executive",
                    email="exec@example.com",
                    role=UserRole.EXECUTIVE,
                    is_active=True,
                    hashed_password=pw_hash,
                    odoo_instance_uuid=TEST_UUID,
                    odoo_db=TEST_DB,
                    odoo_user_id=104,
                    sso_enabled=True,
                    token_version=1,
                ),
                User(
                    username="synth_inactive",
                    full_name="Sentetik Pasif",
                    email="inactive@example.com",
                    role=UserRole.ANALYST,
                    is_active=False,
                    hashed_password=pw_hash,
                    odoo_instance_uuid=TEST_UUID,
                    odoo_db=TEST_DB,
                    odoo_user_id=105,
                    sso_enabled=True,
                    token_version=1,
                ),
                User(
                    username="synth_unmapped_same_email",
                    full_name="Eslesmemis Eposta Ayni",
                    email="unmapped@example.com",
                    role=UserRole.SYSADMIN,
                    is_active=True,
                    hashed_password=pw_hash,
                    odoo_user_id=None,
                    sso_enabled=False,
                    token_version=1,
                ),
            ])
            db.commit()
        finally:
            db.close()

    def tearDown(self):
        (
            settings.ODOO_SSO_ENABLED,
            settings.ODOO_SSO_VERIFY_URL,
            settings.ODOO_SSO_EXPECTED_INSTANCE_UUID,
            settings.ODOO_SSO_EXPECTED_DB,
            settings.ODOO_SSO_SHARED_SECRET,
            settings.ODOO_SSO_MAX_CLOCK_SKEW_SECONDS,
            settings.ODOO_SSO_SESSION_RECHECK_SECONDS,
            settings.ODOO_SSO_OUTAGE_GRACE_SECONDS,
        ) = self._orig_sso

    def _exchange(self, code: str, *, state: str = TEST_STATE, bind_cookie: str | None = TEST_BIND_COOKIE):
        cookies = {SSO_BINDING_COOKIE: bind_cookie} if bind_cookie is not None else {}
        return self.client.post(
            "/api/v1/auth/sso/odoo/exchange",
            json={"code": code, "state": state},
            cookies=cookies,
        )

    def test_sso_browser_binding_and_state_required(self):
        # Missing HttpOnly browser binding cookie -> 401 (Login CSRF / stolen code blocked)
        with _mock_odoo_verify(_valid_odoo_payload(101)):
            r_no_cookie = self._exchange("code_no_cookie_12345678901234", bind_cookie=None)
        self.assertEqual(r_no_cookie.status_code, 401)

        # Missing state field -> 422
        r_no_state = self.client.post(
            "/api/v1/auth/sso/odoo/exchange",
            json={"code": "code_no_state_123456789012345"},
            cookies={SSO_BINDING_COOKIE: TEST_BIND_COOKIE},
        )
        self.assertEqual(r_no_state.status_code, 422)

    def test_sso_roles_backend_rbac_and_no_secret_leak_in_logs(self):
        raw_code = "code_sysadmin_secret_check_12345"
        with _mock_odoo_verify(_valid_odoo_payload(101)):
            r = self._exchange(raw_code)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("no-store", (r.headers.get("Cache-Control") or "").lower())
        sysadmin_token = r.json()["access_token"]
        self.assertEqual(r.json()["user"]["role"], "SYSADMIN")
        self.assertEqual(
            self.client.get("/api/v1/users", headers={"Authorization": f"Bearer {sysadmin_token}"}).status_code,
            200,
        )

        # Verify raw code, JWT, and shared secret NEVER appear in AuditLog or UserAccessLog
        db = SessionLocal()
        try:
            audit_blob = json.dumps([(a.action, a.reason, a.new_values) for a in db.query(AuditLog).all()], default=str)
            access_blob = json.dumps([(x.event_type, x.attempted_identifier) for x in db.query(UserAccessLog).all()], default=str)
            for sensitive in (raw_code, sysadmin_token, TEST_SECRET, TEST_BIND_COOKIE):
                self.assertNotIn(sensitive, audit_blob)
                self.assertNotIn(sensitive, access_blob)
        finally:
            db.close()

        # ANALYST -> 403 on /users and /studies/
        with _mock_odoo_verify(_valid_odoo_payload(102)):
            r = self._exchange("code_analyst_valid_1234567890")
        self.assertEqual(r.status_code, 200)
        analyst_token = r.json()["access_token"]
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {analyst_token}"}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/users", headers={"Authorization": f"Bearer {analyst_token}"}).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/studies/", headers={"Authorization": f"Bearer {analyst_token}"}).status_code, 403)

        # QA & EXECUTIVE -> read-only management 200, write & /users 403
        for uid, expected_role in ((103, "QA"), (104, "EXECUTIVE")):
            with _mock_odoo_verify(_valid_odoo_payload(uid)):
                r = self._exchange(f"code_role_{uid}_valid_1234567890")
            self.assertEqual(r.status_code, 200)
            tok = r.json()["access_token"]
            self.assertEqual(r.json()["user"]["role"], expected_role)
            self.assertTrue(r.json()["user"]["is_read_only"])
            self.assertEqual(self.client.get("/api/v1/studies/", headers={"Authorization": f"Bearer {tok}"}).status_code, 200)
            self.assertEqual(self.client.get("/api/v1/users", headers={"Authorization": f"Bearer {tok}"}).status_code, 403)
            self.assertEqual(
                self.client.put("/api/v1/planning/calibration", json={"work_day_hours": 8}, headers={"Authorization": f"Bearer {tok}"}).status_code,
                403,
            )

    def test_multi_device_per_session_logout_vs_account_deactivation(self):
        # Device 1 and Device 2 log in for the same ANALYST user with distinct Odoo session hashes
        with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="hash_device_1")):
            dev1_tok = self._exchange("code_dev1_12345678901234567890").json()["access_token"]
        with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="hash_device_2")):
            dev2_tok = self._exchange("code_dev2_12345678901234567890").json()["access_token"]

        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {dev1_tok}"}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {dev2_tok}"}).status_code, 200)

        # 1. Odoo logout on Device 1 revokes ONLY Device 1; Device 2 stays logged in!
        revoke_body = json.dumps(
            {
                "event": "odoo_logout",
                "odoo_instance_uuid": TEST_UUID,
                "odoo_db": TEST_DB,
                "odoo_user_id": 102,
                "odoo_session_hash": hashlib.sha256(b"hash_device_1").hexdigest(),
                "revoked_at": int(time.time()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        ts = str(int(time.time()))
        nonce = secrets.token_hex(16)
        sig = _sign(TEST_SECRET, ts, nonce, revoke_body, method="POST", path="/api/v1/auth/sso/odoo/revoke")
        headers = {
            "Content-Type": "application/json",
            "X-Odoo-Timestamp": ts,
            "X-SSO-Nonce": nonce,
            "X-Odoo-Signature": sig,
        }
        r1 = self.client.post("/api/v1/auth/sso/odoo/revoke", content=revoke_body, headers=headers)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["scope"], "single_session")

        # 2. Replaying the EXACT same signed revoke request with same nonce MUST fail (401 anti-replay!)
        r_replay = self.client.post("/api/v1/auth/sso/odoo/revoke", content=revoke_body, headers=headers)
        self.assertEqual(r_replay.status_code, 401)

        # Verify Device 1 is revoked (401) while Device 2 is STILL active (200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {dev1_tok}"}).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {dev2_tok}"}).status_code, 200)

        # 3. Open Device 3, then GLP /auth/logout on Device 2 revokes ONLY Device 2; Device 3 stays active!
        with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="hash_device_3")):
            dev3_tok = self._exchange("code_dev3_12345678901234567890").json()["access_token"]
        self.assertEqual(self.client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {dev2_tok}"}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {dev2_tok}"}).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {dev3_tok}"}).status_code, 200)

        # 4. Account deactivation on Odoo revokes ALL remaining devices (Device 3 -> 401)
        deact_body = json.dumps(
            {
                "event": "odoo_user_deactivated",
                "odoo_instance_uuid": TEST_UUID,
                "odoo_db": TEST_DB,
                "odoo_user_id": 102,
                "revoked_at": int(time.time()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        ts2 = str(int(time.time()))
        nonce2 = secrets.token_hex(16)
        sig2 = _sign(TEST_SECRET, ts2, nonce2, deact_body, method="POST", path="/api/v1/auth/sso/odoo/revoke")
        r_deact = self.client.post(
            "/api/v1/auth/sso/odoo/revoke",
            content=deact_body,
            headers={"Content-Type": "application/json", "X-Odoo-Timestamp": ts2, "X-SSO-Nonce": nonce2, "X-Odoo-Signature": sig2},
        )
        self.assertEqual(r_deact.status_code, 200)
        self.assertEqual(r_deact.json()["scope"], "all_sessions")
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {dev3_tok}"}).status_code, 401)

    def test_odoo_outage_bounded_grace_then_fail_closed(self):
        with _mock_odoo_verify(_valid_odoo_payload(102)):
            tok = self._exchange("code_outage_test_123456789012").json()["access_token"]

        # Simulate elapsed > recheck (300s) but <= grace (900s) while Odoo is unreachable -> allowed
        db = SessionLocal()
        try:
            row = db.query(SsoSession).first()
            row.last_verified_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=400)
            db.commit()
        finally:
            db.close()

        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=urllib.error.URLError("odoo down")):
            self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code, 200)

        # Simulate elapsed > outage grace (900s) while Odoo is unreachable -> FAIL-CLOSED (401)!
        db = SessionLocal()
        try:
            row = db.query(SsoSession).first()
            row.last_verified_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1200)
            db.commit()
        finally:
            db.close()

        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=urllib.error.URLError("odoo down")):
            self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code, 401)

    def test_failed_access_revoke_enqueues_durable_outbox_and_recovers(self):
        with _mock_odoo_verify(_valid_odoo_payload(101)):
            sys_tok = self._exchange("code_outbox_sys_1234567890123").json()["access_token"]
        with _mock_odoo_verify(_valid_odoo_payload(102)):
            ana_res = self._exchange("code_outbox_ana_1234567890123").json()
        ana_id = ana_res["user"]["id"]
        ana_tok = ana_res["access_token"]

        # Odoo temporarily unreachable while deactivating ANALYST -> local GLP deactivation STILL succeeds & outbox queues retry!
        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=urllib.error.URLError("temp outage")):
            r = self.client.put(
                f"/api/v1/users/{ana_id}",
                json={"is_active": False},
                headers={"Authorization": f"Bearer {sys_tok}"},
            )
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["is_active"])
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {ana_tok}"}).status_code, 401)

        db = SessionLocal()
        try:
            outbox_row = db.query(SsoSyncOutbox).filter(SsoSyncOutbox.odoo_user_id == 102, SsoSyncOutbox.status == "pending").first()
            self.assertIsNotNone(outbox_row)
            self.assertFalse(outbox_row.grant_access)
            # Make ready for immediate retry and simulate Odoo coming back online
            outbox_row.next_retry_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)
            db.commit()
            with _mock_odoo_verify(_valid_odoo_payload(102)):
                sent = process_sso_sync_outbox(db)
            self.assertEqual(sent, 1)
            db.refresh(outbox_row)
            self.assertEqual(outbox_row.status, "sent")
        finally:
            db.close()

    def test_auth_mode_standalone_preserves_live_and_odoo_only_locks_and_fails_closed(self):
        # 1) Production + default AUTH_MODE=standalone preserves existing standalone live login & password management
        with patch.dict(os.environ, {"ENV": "production", "APP_ENV": "production", "AUTH_MODE": "standalone"}):
            st = self.client.get("/api/v1/auth/sso/odoo/status").json()
            self.assertEqual(st["auth_mode"], "standalone")
            self.assertTrue(st["local_login_enabled"])
            self.assertTrue(st["password_management_enabled"])
            r_login = self.client.post(
                "/api/v1/auth/login",
                json={"username": "synth_sysadmin", "password": "SyntheticTest2026!"},
            )
            self.assertEqual(r_login.status_code, 200)
            local_tok = r_login.json()["access_token"]

        # 2) AUTH_MODE=odoo_only strictly disables local login, local JWTs, and ALL password management
        with patch.dict(os.environ, {"ENV": "production", "AUTH_MODE": "odoo_only"}), patch.object(
            settings, "ALLOW_LOCAL_LOGIN", True
        ):
            st = self.client.get("/api/v1/auth/sso/odoo/status").json()
            self.assertEqual(st["auth_mode"], "odoo_only")
            self.assertFalse(st["local_login_enabled"])
            self.assertFalse(st["password_management_enabled"])
            self.assertEqual(
                self.client.post("/api/v1/auth/login", json={"username": "synth_sysadmin", "password": "SyntheticTest2026!"}).status_code,
                403,
            )
            # Existing local JWT cannot bypass odoo_only mode
            self.assertEqual(
                self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {local_tok}"}).status_code,
                401,
            )
            with _mock_odoo_verify(_valid_odoo_payload(101)):
                sso_admin_tok = self._exchange("code_odoo_only_admin_123456789").json()["access_token"]
            sso_hdrs = {"Authorization": f"Bearer {sso_admin_tok}"}
            # Self password change blocked (403)
            self.assertEqual(
                self.client.post(
                    "/api/v1/auth/change-password",
                    json={"current_password": "SyntheticTest2026!", "new_password": "NewPassword2026!"},
                    headers=sso_hdrs,
                ).status_code,
                403,
            )
            # Admin user create/update with password blocked (403)
            self.assertEqual(
                self.client.post(
                    "/api/v1/users",
                    json={
                        "username": "pw_blocked_user",
                        "full_name": "Blocked PW",
                        "role": "ANALYST",
                        "odoo_user_id": 999,
                        "sso_enabled": True,
                        "password": "ShouldNotBeAllowed1!",
                    },
                    headers=sso_hdrs,
                ).status_code,
                403,
            )
            db = SessionLocal()
            try:
                ana_id = db.query(User).filter(User.username == "synth_analyst").first().id
            finally:
                db.close()
            self.assertEqual(
                self.client.put(
                    f"/api/v1/users/{ana_id}",
                    json={"password": "ShouldNotBeAllowed2!"},
                    headers=sso_hdrs,
                ).status_code,
                403,
            )
            # Odoo down -> fail-closed (502)
            with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
                self.assertEqual(self._exchange("code_while_odoo_down_1234567890").status_code, 502)

        # 3) AUTH_MODE=odoo_only with incomplete SSO config -> FAIL-CLOSED (503 on SSO, 403 on login)
        with patch.dict(os.environ, {"AUTH_MODE": "odoo_only"}), patch.object(settings, "ODOO_SSO_SHARED_SECRET", None):
            st_missing = self.client.get("/api/v1/auth/sso/odoo/status").json()
            self.assertFalse(st_missing["enabled"])
            self.assertFalse(st_missing["local_login_enabled"])
            self.assertEqual(
                self.client.post("/api/v1/auth/login", json={"username": "synth_sysadmin", "password": "SyntheticTest2026!"}).status_code,
                403,
            )
            self.assertEqual(self._exchange("code_missing_sso_cfg_1234567890").status_code, 503)

        # 4) Invalid AUTH_MODE typo -> FAIL-CLOSED (never silently falls back to standalone!)
        with patch.dict(os.environ, {"AUTH_MODE": "odoo-only-typo"}):
            st_bad = self.client.get("/api/v1/auth/sso/odoo/status").json()
            self.assertFalse(st_bad["auth_mode_valid"])
            self.assertFalse(st_bad["local_login_enabled"])
            self.assertEqual(
                self.client.post("/api/v1/auth/login", json={"username": "synth_sysadmin", "password": "SyntheticTest2026!"}).status_code,
                403,
            )
            self.assertEqual(self._exchange("code_invalid_auth_mode_12345678").status_code, 503)

    def test_one_time_initial_sysadmin_bootstrap(self):
        from scripts.bootstrap_initial_sysadmin_sso import bootstrap_initial_sysadmin

        db = SessionLocal()
        try:
            sys_u = db.query(User).filter(User.username == "synth_sysadmin").first()
            sys_u.odoo_user_id = None
            sys_u.odoo_instance_uuid = None
            sys_u.odoo_db = None
            sys_u.sso_enabled = False
            db.commit()
        finally:
            db.close()

        def _fake_boot(req, timeout=5.0):
            url = getattr(req, "full_url", str(req))
            req_nonce = _req_header(req, "X-SSO-Nonce")
            if url.endswith("/nanoglp/sso/users"):
                return _FakeHttpResponse(
                    200,
                    {
                        "odoo_instance_uuid": TEST_UUID,
                        "odoo_db": TEST_DB,
                        "users": [{"odoo_user_id": 500, "odoo_name": "Initial Admin", "odoo_login": "init@example.com", "odoo_email": "init@example.com", "has_nanoglp_access": False}],
                    },
                    path="/nanoglp/sso/users",
                    request_nonce=req_nonce,
                )
            return _FakeHttpResponse(
                200,
                {"synced": True, "odoo_instance_uuid": TEST_UUID, "odoo_db": TEST_DB, "odoo_user_id": 500, "has_nanoglp_access": True},
                path="/nanoglp/sso/access-sync",
                request_nonce=req_nonce,
            )

        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=_fake_boot):
            with self.assertRaises(PermissionError):
                bootstrap_initial_sysadmin("synth_analyst", 500)
            res = bootstrap_initial_sysadmin("synth_sysadmin", 500)
            self.assertEqual(res["status"], "bootstrapped")
            with self.assertRaises(RuntimeError):
                bootstrap_initial_sysadmin("synth_unmapped_same_email", 501)

    def test_legacy_pre_sso_database_migration_preserves_users_roles_permissions_and_audit(self):
        """Build a pre-SSO SQLite database without SSO columns/tables, run migration, verify 100% data integrity."""
        with tempfile.TemporaryDirectory(prefix="nanoglp_legacy_mig_") as leg_dir:
            leg_db = Path(leg_dir) / "legacy.db"
            raw_conn = sqlite3.connect(leg_db)
            raw_conn.executescript(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    username VARCHAR(100) UNIQUE NOT NULL,
                    email VARCHAR(255) UNIQUE,
                    phone VARCHAR(60),
                    hashed_password VARCHAR(255),
                    full_name VARCHAR(255) NOT NULL,
                    role VARCHAR(64) NOT NULL,
                    department VARCHAR(120),
                    is_active BOOLEAN DEFAULT 1,
                    qualifications JSON,
                    custom_screen_permissions JSON,
                    max_daily_hours INTEGER DEFAULT 9,
                    created_at DATETIME,
                    updated_at DATETIME
                );
                CREATE TABLE user_role_memberships (
                    user_id INTEGER NOT NULL,
                    role_code VARCHAR(64) NOT NULL,
                    PRIMARY KEY (user_id, role_code)
                );
                CREATE TABLE audit_logs (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER,
                    entity_name VARCHAR(100),
                    entity_id INTEGER,
                    action VARCHAR(64),
                    old_values JSON,
                    new_values JSON,
                    reason TEXT,
                    timestamp DATETIME
                );
                INSERT INTO users (id, username, email, hashed_password, full_name, role, is_active, custom_screen_permissions, max_daily_hours)
                VALUES (1, 'legacy_sd', 'legacy.sd@example.com', 'hash_preserved_123', 'Legacy SD', 'STUDY_DIRECTOR', 1, '{"settings":"READ"}', 9);
                INSERT INTO user_role_memberships (user_id, role_code) VALUES (1, 'QA');
                INSERT INTO audit_logs (id, user_id, entity_name, entity_id, action, reason)
                VALUES (1, 1, 'Study', 42, 'LEGACY_APPROVAL', 'Historical GLP audit record');
                """
            )
            raw_conn.commit()
            raw_conn.close()

            leg_engine = create_engine(f"sqlite:///{leg_db}", connect_args={"check_same_thread": False})
            try:
                with leg_engine.begin() as conn:
                    insp = inspect(conn)
                    _ensure_sqlite_columns(conn, insp)
                    Base.metadata.create_all(bind=conn)

                insp_after = inspect(leg_engine)
                user_cols = {c["name"] for c in insp_after.get_columns("users")}
                for col in ("odoo_instance_uuid", "odoo_db", "odoo_user_id", "odoo_login_hint", "sso_enabled", "token_version"):
                    self.assertIn(col, user_cols)
                tables_after = set(insp_after.get_table_names())
                for tbl in ("sso_sessions", "sso_hmac_nonces", "sso_sync_outbox"):
                    self.assertIn(tbl, tables_after)

                verify_conn = sqlite3.connect(leg_db)
                u_row = verify_conn.execute(
                    "SELECT username, hashed_password, role, custom_screen_permissions FROM users WHERE id = 1"
                ).fetchone()
                self.assertEqual(u_row, ("legacy_sd", "hash_preserved_123", "STUDY_DIRECTOR", '{"settings":"READ"}'))
                m_rows = verify_conn.execute("SELECT role_code FROM user_role_memberships WHERE user_id = 1").fetchall()
                self.assertEqual(m_rows, [("QA",)])
                a_rows = verify_conn.execute("SELECT action, reason FROM audit_logs WHERE id = 1").fetchall()
                self.assertEqual(a_rows, [("LEGACY_APPROVAL", "Historical GLP audit record")])
                verify_conn.close()
            finally:
                leg_engine.dispose()

    def test_privilege_escalation_blocked_and_mapping_switch_consistency(self):
        # 1) Delegated non-admin with users:WRITE cannot escalate to SYSADMIN or hijack a SYSADMIN's Odoo mapping
        db = SessionLocal()
        try:
            delegated = User(
                username="delegated_hr",
                full_name="Delegated HR",
                email="delegated_hr@example.com",
                role=UserRole.STUDY_DIRECTOR,
                hashed_password=None,
                is_active=True,
                custom_screen_permissions={"users": "WRITE"},
                odoo_instance_uuid=TEST_UUID,
                odoo_db=TEST_DB,
                odoo_user_id=77,
                sso_enabled=True,
            )
            delegated.replace_roles(["STUDY_DIRECTOR"])
            db.add(delegated)
            db.commit()
            db.refresh(delegated)
            delegated_id = delegated.id
            admin_id = db.query(User).filter(User.username == "synth_sysadmin").first().id
        finally:
            db.close()

        with _mock_odoo_verify(_valid_odoo_payload(77, login="delegated_hr@example.com")):
            del_tok = self._exchange("code_delegated_hr_12345678901234").json()["access_token"]
        del_headers = {"Authorization": f"Bearer {del_tok}"}

        # Attempt self-promotion to SYSADMIN -> 403
        r_esc = self.client.put(
            f"/api/v1/users/{delegated_id}",
            json={"roles": ["STUDY_DIRECTOR", "SYSADMIN"]},
            headers=del_headers,
        )
        self.assertEqual(r_esc.status_code, 403)

        # Attempt hijacking SYSADMIN Odoo mapping -> 403
        r_hijack = self.client.put(
            f"/api/v1/users/{admin_id}",
            json={"odoo_user_id": 77, "sso_enabled": True},
            headers=del_headers,
        )
        self.assertEqual(r_hijack.status_code, 403)

        # Attempt creating role -> 403 (require_sysadmin)
        r_role = self.client.post(
            "/api/v1/users/roles",
            json={"role_code": "ROGUE_ADMIN", "role_label": "Rogue", "allowed_menus": ["users"]},
            headers=del_headers,
        )
        self.assertEqual(r_role.status_code, 403)

        # 2) Switching old_uid -> new_uid when grant_access=True fails must NOT revoke old_uid
        with _mock_odoo_verify(_valid_odoo_payload(101, login="sysadmin@example.com")):
            admin_tok = self._exchange("code_sysadmin_switch_12345678901").json()["access_token"]
        admin_headers = {"Authorization": f"Bearer {admin_tok}"}
        sync_calls = []

        def _failing_grant(odoo_uid, grant_access):
            sync_calls.append((odoo_uid, grant_access))
            if grant_access:
                from app.services.odoo_sso import OdooSsoError
                raise OdooSsoError(503, "odoo_unreachable", "Odoo erişilemiyor.")
            return {"status": "ok"}

        with patch("app.api.v1.endpoints.users.sync_odoo_user_access", side_effect=_failing_grant):
            r_switch = self.client.put(
                f"/api/v1/users/{delegated_id}",
                json={"odoo_user_id": 88, "sso_enabled": True},
                headers=admin_headers,
            )
            self.assertEqual(r_switch.status_code, 503)

        # Only grant_access=True for 88 was attempted; old_uid=77 was NEVER revoked!
        self.assertEqual(sync_calls, [(88, True)])
        db = SessionLocal()
        try:
            refreshed = db.query(User).filter(User.id == delegated_id).first()
            self.assertEqual(refreshed.odoo_user_id, 77)
            self.assertTrue(refreshed.sso_enabled)
        finally:
            db.close()

    def test_sso_token_refresh_live_check_and_shift_cap(self):
        with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="refresh_hash_1")):
            tok = self._exchange("code_refresh_12345678901234567").json()["access_token"]

        # 1) Valid live Odoo session -> refresh succeeds with Cache-Control: no-store and sends odoo_session_hash
        seen_payloads = []

        def _live_check(req, timeout=5.0):
            req_nonce = _req_header(req, "X-SSO-Nonce")
            body = json.loads((req.data or b"{}").decode("utf-8"))
            seen_payloads.append(body)
            return _FakeHttpResponse(
                200,
                {
                    "odoo_instance_uuid": TEST_UUID,
                    "odoo_db": TEST_DB,
                    "odoo_user_id": body["odoo_user_id"],
                    "active": True,
                    "checked_at": int(time.time()),
                },
                path="/nanoglp/sso/session-check",
                request_nonce=req_nonce,
            )

        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=_live_check):
            r_ref = self.client.post("/api/v1/auth/sso/odoo/refresh", headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(r_ref.status_code, 200)
        self.assertIn("no-store", (r_ref.headers.get("Cache-Control") or "").lower())
        self.assertEqual(seen_payloads[-1].get("odoo_session_hash"), hashlib.sha256(b"refresh_hash_1").hexdigest())
        refreshed_tok = r_ref.json()["access_token"]

        # 2) Odoo unreachable -> fail-closed 503 (never extends offline!)
        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=urllib.error.URLError("down")):
            self.assertEqual(
                self.client.post("/api/v1/auth/sso/odoo/refresh", headers={"Authorization": f"Bearer {refreshed_tok}"}).status_code,
                503,
            )

        # 3) Shift cap exceeded (> ODOO_SSO_SESSION_MAX_HOURS) -> 401
        db = SessionLocal()
        try:
            row = db.query(SsoSession).first()
            row.created_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=13)
            db.commit()
        finally:
            db.close()
        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=_live_check):
            self.assertEqual(
                self.client.post("/api/v1/auth/sso/odoo/refresh", headers={"Authorization": f"Bearer {refreshed_tok}"}).status_code,
                401,
            )

        # 4) Odoo reports session logged out / inactive -> 401 and revokes session
        with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="refresh_hash_logged_out")):
            tok2 = self._exchange("code_refresh_2_123456789012345").json()["access_token"]

        def _denied_check(req, timeout=5.0):
            req_nonce = _req_header(req, "X-SSO-Nonce")
            body = json.loads((req.data or b"{}").decode("utf-8"))
            return _FakeHttpResponse(
                200,
                {
                    "odoo_instance_uuid": TEST_UUID,
                    "odoo_db": TEST_DB,
                    "odoo_user_id": body["odoo_user_id"],
                    "active": False,
                    "checked_at": int(time.time()),
                },
                path="/nanoglp/sso/session-check",
                request_nonce=req_nonce,
            )

        with patch("app.services.odoo_sso.urllib.request.urlopen", side_effect=_denied_check):
            self.assertEqual(
                self.client.post("/api/v1/auth/sso/odoo/refresh", headers={"Authorization": f"Bearer {tok2}"}).status_code,
                401,
            )
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code, 401)

    def test_hmac_endpoint_binding_response_correlation_and_key_rotation(self):
        # 1) Response with mismatched X-SSO-Request-Nonce MUST be rejected (401)
        with _mock_odoo_verify(_valid_odoo_payload(102), tamper_req_nonce="f" * 32):
            r_corr = self._exchange("code_bad_corr_1234567890123456")
        self.assertEqual(r_corr.status_code, 401)

        # 2) Signature computed for wrong endpoint path MUST be rejected on /revoke (401)
        revoke_body = json.dumps(
            {
                "event": "odoo_logout",
                "odoo_instance_uuid": TEST_UUID,
                "odoo_db": TEST_DB,
                "odoo_user_id": 102,
                "odoo_session_hash": "hash_wrong_path",
                "occurred_at": int(time.time()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        ts = str(int(time.time()))
        nonce = secrets.token_hex(16)
        wrong_path_sig = _sign(TEST_SECRET, ts, nonce, revoke_body, method="POST", path="/nanoglp/sso/verify")
        r_wrong_path = self.client.post(
            "/api/v1/auth/sso/odoo/revoke",
            content=revoke_body,
            headers={"Content-Type": "application/json", "X-Odoo-Timestamp": ts, "X-SSO-Nonce": nonce, "X-Odoo-Signature": wrong_path_sig},
        )
        self.assertEqual(r_wrong_path.status_code, 401)

        # 3) Zero-downtime dual-secret key rotation: PRIMARY=new_secret, PREVIOUS=TEST_SECRET
        new_secret = "b" * 64
        unknown_secret = "c" * 64
        with patch.object(settings, "ODOO_SSO_SHARED_SECRET", new_secret), patch.object(
            settings, "ODOO_SSO_SHARED_SECRET_PREVIOUS", TEST_SECRET
        ):
            # Inbound Odoo response signed with PREVIOUS secret still validates (200)
            with _mock_odoo_verify(_valid_odoo_payload(102), secret=TEST_SECRET):
                self.assertEqual(self._exchange("code_rot_prev_1234567890123456").status_code, 200)
            # Inbound Odoo revoke signed with PREVIOUS secret validates (200)
            nonce_rot = secrets.token_hex(16)
            sig_prev = _sign(TEST_SECRET, ts, nonce_rot, revoke_body, method="POST", path="/api/v1/auth/sso/odoo/revoke")
            r_prev = self.client.post(
                "/api/v1/auth/sso/odoo/revoke",
                content=revoke_body,
                headers={"Content-Type": "application/json", "X-Odoo-Timestamp": ts, "X-SSO-Nonce": nonce_rot, "X-Odoo-Signature": sig_prev},
            )
            self.assertEqual(r_prev.status_code, 200)
            # Third unknown secret rejected (401)
            nonce_unk = secrets.token_hex(16)
            sig_unk = _sign(unknown_secret, ts, nonce_unk, revoke_body, method="POST", path="/api/v1/auth/sso/odoo/revoke")
            r_unk = self.client.post(
                "/api/v1/auth/sso/odoo/revoke",
                content=revoke_body,
                headers={"Content-Type": "application/json", "X-Odoo-Timestamp": ts, "X-SSO-Nonce": nonce_unk, "X-Odoo-Signature": sig_unk},
            )
            self.assertEqual(r_unk.status_code, 401)

    def test_outbox_stale_messages_never_clobber_newer_permissions_or_sessions(self):
        # Part A: NanoGLP -> Odoo stale outbox (delayed grant_access=False must NOT revoke freshly re-granted user!)
        with _mock_odoo_verify(_valid_odoo_payload(101)):
            sys_tok = self._exchange("code_stale_sys_12345678901234").json()["access_token"]
        db = SessionLocal()
        try:
            ana = db.query(User).filter(User.username == "synth_analyst").first()
            ana_id = ana.id
            # Enqueue a delayed grant_access=False outbox row as if an older deactivation failed earlier
            stale_row = SsoSyncOutbox(
                odoo_user_id=102,
                grant_access=False,
                glp_user_id=ana_id,
                status="pending",
                attempts=1,
                next_retry_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5),
                last_error="old_temp_outage",
            )
            db.add(stale_row)
            # Authoritative state in GLP is ACTIVE + sso_enabled=True
            ana.is_active = True
            ana.sso_enabled = True
            db.commit()
            stale_id = stale_row.id

            dispatched = []
            with patch("app.services.odoo_sso.sync_odoo_user_access", side_effect=lambda uid, grant_access: dispatched.append((uid, grant_access))):
                sent = process_sso_sync_outbox(db)
            self.assertEqual(sent, 0)
            self.assertEqual(dispatched, [])
            refreshed_row = db.query(SsoSyncOutbox).filter(SsoSyncOutbox.id == stale_id).first()
            self.assertEqual(refreshed_row.status, "superseded")
        finally:
            db.close()

        # Part B: Odoo -> NanoGLP stale outbox (delayed odoo_user_deactivated occurred BEFORE re-activation & new login!)
        with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="old_sess_before_deact")):
            old_tok = self._exchange("code_stale_old_sess_1234567890").json()["access_token"]
        with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="new_sess_after_react")):
            new_tok = self._exchange("code_stale_new_sess_1234567890").json()["access_token"]

        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        occurred_ts = int((now_utc - timedelta(minutes=5)).replace(tzinfo=timezone.utc).timestamp())
        db = SessionLocal()
        try:
            sessions = db.query(SsoSession).filter(SsoSession.odoo_user_id == 102).order_by(SsoSession.created_at.asc()).all()
            self.assertEqual(len(sessions), 2)
            # Old session created 10 min ago (BEFORE occurred_at), new session created 1 min ago (AFTER occurred_at)
            sessions[0].created_at = now_utc - timedelta(minutes=10)
            sessions[1].created_at = now_utc - timedelta(minutes=1)
            db.commit()
        finally:
            db.close()

        stale_deact = json.dumps(
            {
                "event": "odoo_user_deactivated",
                "odoo_instance_uuid": TEST_UUID,
                "odoo_db": TEST_DB,
                "odoo_user_id": 102,
                "occurred_at": occurred_ts,
                "revoked_at": int(time.time()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        ts = str(int(time.time()))
        nonce = secrets.token_hex(16)
        sig = _sign(TEST_SECRET, ts, nonce, stale_deact, method="POST", path="/api/v1/auth/sso/odoo/revoke")
        r_stale = self.client.post(
            "/api/v1/auth/sso/odoo/revoke",
            content=stale_deact,
            headers={"Content-Type": "application/json", "X-Odoo-Timestamp": ts, "X-SSO-Nonce": nonce, "X-Odoo-Signature": sig},
        )
        self.assertEqual(r_stale.status_code, 200)
        self.assertEqual(r_stale.json()["status"], "ignored_stale")
        # Old session revoked (401), NEW session STILL active (200), user.sso_enabled STILL True!
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_tok}"}).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_tok}"}).status_code, 200)
        db = SessionLocal()
        try:
            ana = db.query(User).filter(User.username == "synth_analyst").first()
            self.assertTrue(ana.sso_enabled)
        finally:
            db.close()

    def test_odoo_only_missing_sso_config_blocks_existing_tokens_and_missing_session_hash(self):
        # 1) Issue a valid SSO token under AUTH_MODE=odoo_only
        with patch.dict(os.environ, {"AUTH_MODE": "odoo_only"}):
            with _mock_odoo_verify(_valid_odoo_payload(102, odoo_session_hash="valid_hash_odoo_only_1234567890")):
                tok = self._exchange("code_odoo_only_existing_tok_1234").json()["access_token"]
            self.assertEqual(
                self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code,
                200,
            )

            # 2) If SSO configuration becomes incomplete in odoo_only mode, EXISTING tokens MUST fail-closed (401)!
            with patch.object(settings, "ODOO_SSO_SHARED_SECRET", None):
                self.assertEqual(
                    self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code,
                    401,
                )
            with patch.object(settings, "ODOO_SSO_VERIFY_URL", None):
                self.assertEqual(
                    self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code,
                    401,
                )

        # 3) An SSO session missing odoo_session_hash MUST NEVER be accepted as valid (401 on /me and /refresh)
        db = SessionLocal()
        try:
            sess = db.query(SsoSession).first()
            sess.odoo_session_hash = None
            db.commit()
        finally:
            db.close()
        self.assertEqual(
            self.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code,
            401,
        )
        self.assertEqual(
            self.client.post("/api/v1/auth/sso/odoo/refresh", headers={"Authorization": f"Bearer {tok}"}).status_code,
            401,
        )

        # 4) Exchange response from Odoo without odoo_session_hash MUST fail-closed (401)
        payload_no_sid = _valid_odoo_payload(102)
        payload_no_sid["odoo_session_hash"] = ""
        with _mock_odoo_verify(payload_no_sid):
            r_no_sid = self._exchange("code_missing_sid_from_odoo_12345")
        self.assertEqual(r_no_sid.status_code, 401)


if __name__ == "__main__":
    unittest.main()
