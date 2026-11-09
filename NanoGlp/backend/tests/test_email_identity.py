"""Case-insensitive identity regressions, isolated from the application DB."""
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

import app.models
from app.api.v1.endpoints import auth, personnel, users
from app.database import Base, get_db
from app.models.user import User
from app.models.audit_log import AuditLog
from app.models.user_access_log import UserAccessLog
from app.utils.security import create_access_token, get_password_hash


class EmailIdentityTests(unittest.TestCase):
    def setUp(self):
        auth.reset_login_rate_limiter()
        self.addCleanup(auth.reset_login_rate_limiter)
        self.tmp = tempfile.TemporaryDirectory(prefix="nanoglp_email_")
        self.addCleanup(self.tmp.cleanup)
        self.engine = create_engine(
            "sqlite:///" + str(Path(self.tmp.name) / "test.db"),
            connect_args={"check_same_thread": False},
        )
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.sessions = sessionmaker(bind=self.engine, autoflush=False)
        self.password = "Isolated-QA-password-123"
        self.password_hash = get_password_hash(self.password)
        with self.sessions() as db:
            self.ids = {}
            for name, role in (("identity_admin", "SYSADMIN"), ("tech.alpha", "TECHNICIAN"), ("tech.beta", "TECHNICIAN")):
                row = User(username=name, full_name=name, role=role, is_active=True, hashed_password=self.password_hash)
                db.add(row)
                db.flush()
                self.ids[name] = row.id
            db.commit()
        application = FastAPI()
        for router in (auth.router, personnel.router, users.router):
            application.include_router(router, prefix="/api/v1")

        def isolated_db():
            with self.sessions() as db:
                yield db
        application.dependency_overrides[get_db] = isolated_db
        self.client = TestClient(application)
        self.addCleanup(self.client.close)
        self.headers = {"Authorization": "Bearer " + create_access_token({"sub": str(self.ids["identity_admin"])})}

    def create(self, path, username, email):
        return self.client.post(path, headers=self.headers, json={
            "username": username, "full_name": username, "role": "TECHNICIAN",
            "email": email, "password": self.password,
        })

    def login(self, identifier):
        return self.client.post("/api/v1/auth/login", json={"identifier": identifier, "password": self.password})

    def set_emails(self, alpha, beta=None):
        with self.sessions() as db:
            db.get(User, self.ids["tech.alpha"]).email = alpha
            db.get(User, self.ids["tech.beta"]).email = beta
            db.commit()

    def test_personnel_case_variant_duplicate_rejected_without_new_record(self):
        first = self.create("/api/v1/personnel", "new.alpha", "Duplicate.Person@example.com")
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(first.json()["email"], "duplicate.person@example.com")
        second = self.create("/api/v1/personnel", "new.beta", "DUPLICATE.PERSON@example.com")
        self.assertEqual(second.status_code, 400, second.text)
        with self.sessions() as db:
            self.assertEqual(db.query(User).count(), 4)
            self.assertIsNone(db.query(User).filter_by(username="new.beta").first())

    def test_legacy_mixed_case_owner_is_detected_without_rewriting_it(self):
        self.set_emails("Legacy.Owner@example.com")
        response = self.create("/api/v1/personnel", "new.beta", "legacy.owner@example.com")
        self.assertEqual(response.status_code, 400, response.text)
        with self.sessions() as db:
            self.assertEqual(db.get(User, self.ids["tech.alpha"]).email, "Legacy.Owner@example.com")
            self.assertEqual(db.query(User).count(), 3)

    def test_all_contact_write_paths_canonicalize_and_partial_phone_keeps_email(self):
        response = self.create("/api/v1/users", "new.owner", "Mixed.One@example.com")
        self.assertEqual(response.status_code, 201, response.text)
        self.assertEqual(response.json()["email"], "mixed.one@example.com")
        alpha = self.ids["tech.alpha"]
        response = self.client.put(f"/api/v1/users/{alpha}", headers=self.headers, json={"email": " Mixed.Two@example.com "})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["email"], "mixed.two@example.com")
        response = self.client.put(f"/api/v1/users/{alpha}", headers=self.headers, json={"phone": "+90 555 100 00 01"})
        self.assertEqual(response.json()["email"], "mixed.two@example.com")
        beta = self.ids["tech.beta"]
        response = self.client.patch(f"/api/v1/personnel/{beta}/contact", headers=self.headers, json={"email": "Mixed.Three@example.com"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["email"], "mixed.three@example.com")
        response = self.client.patch(f"/api/v1/personnel/{beta}/contact", headers=self.headers, json={"phone": "123"})
        self.assertEqual(response.json()["email"], "mixed.three@example.com")
        self.assertEqual(self.login("MIXED.TWO@example.com").json()["user"]["id"], alpha)

    def test_duplicate_email_rejected_on_users_create_and_both_update_routes(self):
        self.set_emails("owner@example.com")
        self.assertEqual(self.create("/api/v1/users", "new.owner", "OWNER@example.com").status_code, 400)
        beta = self.ids["tech.beta"]
        self.assertEqual(self.client.put(
            f"/api/v1/users/{beta}", headers=self.headers, json={"email": "OWNER@example.com"},
        ).status_code, 400)
        self.assertEqual(self.client.patch(
            f"/api/v1/personnel/{beta}/contact", headers=self.headers, json={"email": "OWNER@example.com"},
        ).status_code, 400)
        with self.sessions() as db:
            self.assertIsNone(db.get(User, beta).email)

    def test_legacy_ambiguous_email_never_authenticates_or_logs_wrong_identity(self):
        self.set_emails("duplicate.person@example.com", "Duplicate.Person@example.com")
        for email in ("duplicate.person@example.com", "Duplicate.Person@example.com"):
            response = self.login(email)
            self.assertEqual(response.status_code, 401, response.text)
            self.assertNotIn("access_token", response.json())
        with self.sessions() as db:
            failures = db.query(UserAccessLog).filter_by(event_type="LOGIN_FAILED").all()
            self.assertEqual(len(failures), 2)
            self.assertTrue(all(row.user_id is None and row.username is None for row in failures))
            self.assertEqual(db.get(User, self.ids["tech.alpha"]).email, "duplicate.person@example.com")
            self.assertEqual(db.get(User, self.ids["tech.beta"]).email, "Duplicate.Person@example.com")
        # Username login remains available to resolve old bad email data manually.
        for name in ("tech.alpha", "tech.beta"):
            response = self.login(name)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["user"]["id"], self.ids[name])

    def test_inactive_duplicate_does_not_shadow_active_account(self):
        self.set_emails("duplicate@example.com", "Duplicate@example.com")
        with self.sessions() as db:
            db.get(User, self.ids["tech.beta"]).is_active = False
            db.commit()
        self.assertEqual(self.login("duplicate@example.com").status_code, 401)
        response = self.login("tech.alpha")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["user"]["id"], self.ids["tech.alpha"])

    def test_locked_ambiguous_email_failures_have_no_arbitrary_user_snapshot(self):
        self.set_emails("duplicate@example.com", "Duplicate@example.com")
        for _ in range(5):
            self.assertEqual(self.login("duplicate@example.com").status_code, 401)
        self.assertEqual(self.login("duplicate@example.com").status_code, 429)
        with self.sessions() as db:
            rows = db.query(UserAccessLog).all()
            self.assertEqual(len(rows), 6)
            self.assertTrue(all(row.event_type == "LOGIN_FAILED" and row.user_id is None for row in rows))

    def test_canonical_stored_email_is_protected_by_existing_unique_constraint(self):
        response = self.create("/api/v1/personnel", "new.owner", "Mixed.Owner@example.com")
        self.assertEqual(response.status_code, 201, response.text)
        with self.sessions() as db:
            db.add(User(username="db.duplicate", full_name="Duplicate", role="TECHNICIAN", email="mixed.owner@example.com"))
            with self.assertRaises(IntegrityError):
                db.commit()
            db.rollback()
            self.assertIsNone(db.query(User).filter_by(username="db.duplicate").first())

    def test_user_contact_changes_keep_old_and_new_values_in_existing_audit(self):
        alpha = self.ids["tech.alpha"]
        response = self.client.put(
            f"/api/v1/users/{alpha}", headers=self.headers,
            json={"phone": "+90 555 123 45 67", "email": "Audit.User@example.com"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        with self.sessions() as db:
            row = db.query(AuditLog).filter_by(action="UPDATE_USER", entity_id=alpha).order_by(AuditLog.id.desc()).first()
            self.assertEqual(row.old_values, {"email": None, "phone": None})
            self.assertEqual(row.new_values["phone"], "+90 555 123 45 67")
            self.assertEqual(row.new_values["email"], "audit.user@example.com")
            self.assertNotIn(self.password, str(row.new_values))
        response = self.client.put(
            f"/api/v1/users/{alpha}", headers=self.headers, json={"phone": None},
        )
        self.assertEqual(response.status_code, 200, response.text)
        with self.sessions() as db:
            row = db.query(AuditLog).filter_by(action="UPDATE_USER", entity_id=alpha).order_by(AuditLog.id.desc()).first()
            self.assertEqual(row.old_values, {"phone": "+90 555 123 45 67"})
            self.assertIsNone(row.new_values["phone"])
            self.assertNotIn("email", row.new_values)

    def test_blank_contact_values_remain_nullable(self):
        for index, email in enumerate(("", None)):
            response = self.create("/api/v1/personnel", f"empty.{index}", email)
            self.assertEqual(response.status_code, 201, response.text)
            self.assertIsNone(response.json()["email"])


if __name__ == "__main__":
    unittest.main()
