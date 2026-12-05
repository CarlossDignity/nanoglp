"""Role assignment, authorization, and scheduling against disposable SQLite."""
import atexit
import os
from pathlib import Path
import sys
import tempfile
import unittest

tmp = tempfile.TemporaryDirectory(prefix="nanoglp_multi_role_")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp.name}/roles.db"
os.environ["UPLOAD_DIR"] = str(Path(tmp.name) / "uploads")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.database import SessionLocal, engine
from app.main import _initialize_database, app
from app.models.audit_log import AuditLog
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.study_step import StudyStep
from app.models.user import User, UserRoleMembership
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel

atexit.register(engine.dispose)


class MultipleUserRolesTests(unittest.TestCase):
    def setUp(self):
        reset_schema()
        with SessionLocal() as db:
            self.ids = {user.username: user.id for user in seed_personnel(db)}
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.admin = self.login("admin")["headers"]

    def login(self, username):
        response = self.client.post(
            "/api/v1/auth/login", json={"username": username, "password": DEFAULT_PASSWORD}
        )
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        return {"user": result["user"], "headers": {"Authorization": f"Bearer {result['access_token']}"}}

    def update_roles(self, username, roles, headers=None):
        return self.client.put(
            f"/api/v1/users/{self.ids[username]}",
            json={"roles": roles},
            headers=headers or self.admin,
        )

    def test_schema_upgrade_preserves_existing_account(self):
        with SessionLocal() as db:
            user = db.get(User, self.ids["ezgi"])
            before = (user.id, user.role, user.hashed_password, user.full_name, user.is_active)
        UserRoleMembership.__table__.drop(engine)
        _initialize_database()
        _initialize_database()
        self.assertTrue(inspect(engine).has_table("user_role_memberships"))
        with SessionLocal() as db:
            user = db.get(User, self.ids["ezgi"])
            self.assertEqual(before, (user.id, user.role, user.hashed_password, user.full_name, user.is_active))
            self.assertEqual(user.roles, ["STUDY_DIRECTOR"])

    def test_add_and_remove_role_on_existing_session(self):
        account = self.login("invivo_1")
        self.assertEqual(account["user"]["roles"], ["TECHNICIAN"])
        self.assertNotIn("hashed_password", account["user"])

        grant = self.update_roles("invivo_1", ["TECHNICIAN", "study_director", "TECHNICIAN"])
        self.assertEqual(grant.status_code, 200, grant.text)
        self.assertEqual(grant.json()["roles"], ["TECHNICIAN", "STUDY_DIRECTOR"])
        me = self.client.get("/api/v1/auth/me", headers=account["headers"]).json()
        self.assertEqual(me["screen_permissions"]["studies"], "WRITE")
        self.assertEqual(me["screen_permissions"]["my_tasks"], "WRITE")
        self.assertEqual(self.client.get("/api/v1/studies", headers=account["headers"]).status_code, 200)

        revoke = self.update_roles("invivo_1", ["TECHNICIAN"])
        self.assertEqual(revoke.status_code, 200, revoke.text)
        me = self.client.get("/api/v1/auth/me", headers=account["headers"]).json()
        self.assertEqual(me["roles"], ["TECHNICIAN"])
        self.assertEqual(me["screen_permissions"]["studies"], "NONE")
        self.assertEqual(self.client.get("/api/v1/studies", headers=account["headers"]).status_code, 403)
        with SessionLocal() as db:
            changes = db.query(AuditLog).filter_by(action="UPDATE_USER").order_by(AuditLog.id).all()
            self.assertEqual(changes[-1].old_values["roles"], ["TECHNICIAN", "STUDY_DIRECTOR"])
            self.assertEqual(changes[-1].new_values["roles"], ["TECHNICIAN"])

    def test_invalid_selection_does_not_change_previous_roles(self):
        for selection in ([], ["TECHNICIAN", "UNDEFINED_ROLE"]):
            with self.subTest(selection=selection):
                result = self.update_roles("invivo_1", selection)
                self.assertEqual(result.status_code, 422, result.text)
        with SessionLocal() as db:
            self.assertEqual(db.get(User, self.ids["invivo_1"]).roles, ["TECHNICIAN"])

    def test_plan_preview_and_saved_plan_use_selected_dual_role_account_once(self):
        with SessionLocal() as db:
            db.add_all([SampleRecord(study_code="TEST-MULTI-ROLE"), SampleRecord(study_code="TEST-ROL-REVOKED")])
            db.get(User, self.ids["invivo_2"]).is_active = False
            db.commit()
        roles = self.update_roles("invivo_1", ["TECHNICIAN", "STUDY_DIRECTOR"])
        self.assertEqual(roles.status_code, 200, roles.text)
        payload = {
            "study_code": "TEST-MULTI-ROLE",
            "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": "2029-01-06",
            "study_director_id": self.ids["invivo_1"],
            "find_clean_suggestion": False,
        }
        preview = self.client.post("/api/v1/planning/preview-schedule", json=payload, headers=self.admin)
        self.assertEqual(preview.status_code, 200, preview.text)
        with SessionLocal() as db:
            name = db.get(User, self.ids["invivo_1"]).full_name
            self.assertEqual(db.query(Study).count(), 0)
        self.assertEqual([step["assignee_names"] for step in preview.json()["steps"][1:]], [[name]] * 5)
        self.assertFalse(any(
            conflict["conflict_type"] == "QUALIFICATION_MISMATCH" for conflict in preview.json()["conflicts"]
        ))

        scheduled = self.client.post("/api/v1/planning/schedule-study", json=payload, headers=self.admin)
        self.assertEqual(scheduled.status_code, 200, scheduled.text)
        with SessionLocal() as db:
            study = db.query(Study).filter_by(study_code=payload["study_code"]).one()
            self.assertEqual(study.study_director_id, self.ids["invivo_1"])
            steps = db.query(StudyStep).filter_by(study_id=study.id).order_by(StudyStep.step_order).all()
            self.assertEqual([step.assignee_ids for step in steps[1:]], [[self.ids["invivo_1"]]] * 5)

        removed = self.update_roles("invivo_1", ["TECHNICIAN"])
        self.assertEqual(removed.status_code, 200, removed.text)
        candidates = self.client.get("/api/v1/personnel", headers=self.admin).json()
        account = next(person for person in candidates if person["id"] == self.ids["invivo_1"])
        self.assertEqual(account["roles"], ["TECHNICIAN"])
        new_payload = {**payload, "study_code": "TEST-ROL-REVOKED", "acclimatization_start_date": "2029-01-20"}
        rejected = self.client.post("/api/v1/planning/schedule-study", json=new_payload, headers=self.admin)
        self.assertEqual(rejected.status_code, 400, rejected.text)
        with SessionLocal() as db:
            self.assertEqual(db.query(Study).filter_by(study_code=payload["study_code"]).one().study_director_id,
                             self.ids["invivo_1"])
            self.assertIsNone(db.query(Study).filter_by(study_code=new_payload["study_code"]).first())
