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

    def test_planning_profiles_upgrade_once_and_admin_screen_edits_survive_restart(self):
        from app.models.role_permission import RolePermission
        with SessionLocal() as db:
            db.add(RolePermission(role_code="PLANNING_COORDINATOR", role_label="TBY",
                                  allowed_menus=["planning"], screen_permissions={"planning": "WRITE"}))
            db.add(User(username="shivadasan.anoop", full_name="Pilot planner", role="EXECUTIVE",
                        custom_screen_permissions={"planning": "NONE", "users": "NONE"},
                        hashed_password=db.get(User, self.ids["admin"]).hashed_password))
            db.commit()
        _initialize_database()
        account = self.login("shivadasan.anoop")
        self.assertEqual(set(account["user"]["roles"]), {"EXECUTIVE", "PLAN_PREPARER"})
        self.assertEqual(account["user"]["screen_permissions"]["planning"], "WRITE")
        coordinator = self.login("koray")
        self.assertEqual(set(coordinator["user"]["allowed_menus"]), {"samples", "personnel", "studies", "conflicts"})
        self.assertEqual(coordinator["user"]["write_menus"], ["samples"])
        updated = self.client.put("/api/v1/users/roles/PLANNING_COORDINATOR", headers=self.admin,
                                  json={"screen_permissions": {"planning": "READ"}})
        self.assertEqual(updated.status_code, 200, updated.text)
        _initialize_database()
        me = self.client.get("/api/v1/auth/me", headers=coordinator["headers"]).json()
        self.assertEqual(me["screen_permissions"]["planning"], "READ")
        manager = self.login("emine")
        self.assertNotIn("my_tasks", manager["user"]["allowed_menus"])
        result = self.client.put("/api/v1/users/roles/TFM", headers=self.admin,
                                 json={"screen_permissions": {"my_tasks": "READ", "planning": "READ"}})
        self.assertEqual(result.status_code, 200, result.text)
        _initialize_database()
        self.assertEqual(self.client.get("/api/v1/planning/my-tasks", headers=manager["headers"]).status_code, 200)

    def test_role_actions_on_existing_studies(self):
        from app.services.scheduling_engine import is_eligible_lab_personnel
        with SessionLocal() as db:
            vet = User(username="fixture_vet", full_name="Veteriner", role="VET")
            db.add(vet)
            tfm = db.get(User, self.ids["emine"])
            tfm.replace_roles(["TFM", "TECHNICIAN", "VET"])
            db.add(SampleRecord(study_code="ROLE-PILOT", study_director_name="Ezgi Nur AKIN"))
            db.commit()
            self.assertFalse(is_eligible_lab_personnel(tfm))
        changed = self.update_roles("invivo_1", ["STUDY_DIRECTOR"])
        self.assertEqual(changed.status_code, 200, changed.text)
        sd, tfm, tby = (self.login(u)["headers"] for u in ("ezgi", "emine", "koray"))
        self.assertNotIn("my_tasks", self.client.get("/api/v1/auth/me", headers=tfm).json()["allowed_menus"])
        self.assertEqual(self.client.get("/api/v1/planning/my-tasks", headers=tfm).status_code, 403)
        payload = {"study_code": "ROLE-PILOT", "template_code": "ISO_10993_23_IC",
                   "acclimatization_start_date": "2029-01-06", "study_director_id": self.ids["ezgi"],
                   "find_clean_suggestion": False}
        for headers in (tfm, sd):
            preview = self.client.post("/api/v1/planning/preview-schedule", headers=headers, json=payload)
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertEqual(preview.json()["steps"][0]["assignee_names"], ["Veteriner"])
        other = self.login("invivo_1")["headers"]
        for headers in (tfm, tby, other):
            denied = self.client.post("/api/v1/planning/schedule-study", headers=headers, json=payload)
            self.assertEqual(denied.status_code, 403, denied.text)
        with SessionLocal() as db:
            self.assertEqual(db.query(Study).count(), 0)
        self.assertEqual(self.client.post("/api/v1/planning/preview-schedule", headers=tby, json=payload).status_code, 403)
        self.update_roles("koray", ["PLANNING_COORDINATOR", "PLAN_PREPARER"])
        result = self.client.post("/api/v1/planning/schedule-study", headers=tby, json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        sid = result.json()["study_id"]
        # The manual backup action must reject the same dual-role manager as automatic planning.
        from app.models.conflict import Conflict, ConflictSeverity, ConflictType
        from app.services.scheduling_engine import apply_conflict_resolution
        with SessionLocal() as db:
            step = db.query(StudyStep).filter_by(study_id=sid, step_order=2).one()
            conflict = Conflict(study_id=sid, step_id=step.id, conflict_type=ConflictType.PERSONNEL_OVERLAP,
                                severity=ConflictSeverity.WARNING, title="Fixture", description="Fixture")
            db.add(conflict)
            db.flush()
            with self.assertRaisesRegex(ValueError, "atamaya uygun"):
                apply_conflict_resolution(db, conflict.id, "REASSIGN_TO_BACKUP_TECHNICIAN",
                                          db.get(User, self.ids["admin"]), self.ids["emine"])
            self.assertNotIn(self.ids["emine"], step.assignee_ids)
            db.rollback()
        for headers in (tfm, tby, other, sd):
            self.assertEqual(self.client.post(f"/api/v1/planning/studies/{sid}/approve", headers=headers).status_code, 403)
        with SessionLocal() as db:
            sample_id = db.query(SampleRecord).filter_by(study_code="ROLE-PILOT").one().id
        sign = f"/api/v1/samples/{sample_id}/workflow/6"
        for headers, key in ((tfm, "TBY"), (other, "CY")):
            self.assertEqual(self.client.post(sign, headers=headers, json={"action": "sign", "approver": key}).status_code, 403)
        own_sign = self.client.post(sign, headers=sd, json={"action": "sign", "approver": "CY"})
        self.assertEqual(own_sign.status_code, 200, own_sign.text)
        approved = self.client.post(f"/api/v1/planning/studies/{sid}/approve", headers=self.admin)
        self.assertEqual(approved.status_code, 200, approved.text)

    def test_plan_signatures_complete_in_either_order_and_revoke_independently(self):
        sd = self.login("ezgi")["headers"]
        qa = self.login("qa_user")["headers"]

        for code, first, second in (("FORMAL-A", (sd, "CY"), (qa, "KG")),
                                   ("FORMAL-B", (qa, "KG"), (sd, "CY"))):
            with SessionLocal() as db:
                sample = SampleRecord(study_code=code, study_director_name="Ezgi Nur AKIN")
                db.add(sample)
                db.commit()
                url = f"/api/v1/samples/{sample.id}"
            def signature(headers, key, action="sign"):
                return self.client.post(url + "/workflow/6", headers=headers, json={"action": action, "approver": key})
            def step(response, number=6):
                self.assertEqual(response.status_code, 200, response.text)
                return next(s for s in response.json()["workflow"] if s["no"] == number)

            self.assertEqual(signature(self.admin, "TBY").status_code, 403)
            self.assertEqual(signature(self.admin, "CY").status_code, 403)
            first_result = step(signature(*first))
            self.assertEqual([a["key"] for a in first_result["approvals"]], ["CY", "KG"])
            self.assertFalse(first_result["done"])
            self.assertEqual(first_result["approvals"], step(signature(*first))["approvals"])
            self.assertTrue(step(signature(*second))["done"])
            detail = self.client.get(url, headers=sd)
            self.assertTrue(step(detail)["done"])
            self.assertEqual([a["key"] for a in step(detail, 11)["approvals"]], ["CY", "KG", "TBY"])
            self.assertFalse(step(signature(*first, action="revoke"))["done"])
            self.assertTrue(step(signature(*first))["done"])

    def test_two_signers_can_submit_together_without_losing_a_signature(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        with SessionLocal() as db:
            sample = SampleRecord(study_code="CONCURRENT-SIGN", study_director_name="Ezgi Nur AKIN")
            db.add(sample)
            db.commit()
            url = f"/api/v1/samples/{sample.id}"
        sd = self.login("ezgi")["headers"]
        qa = self.login("qa_user")["headers"]
        ready = Barrier(2)

        def sign(headers, key):
            ready.wait(timeout=5)
            return self.client.post(url + "/workflow/6", headers=headers, json={"action": "sign", "approver": key})

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(sign, sd, "CY")
            second = pool.submit(sign, qa, "KG")
            for response in (first.result(timeout=15), second.result(timeout=15)):
                self.assertEqual(response.status_code, 200, response.text)
        detail = self.client.get(url, headers=sd).json()
        entry = next(s for s in detail["workflow"] if s["no"] == 6)
        self.assertTrue(entry["done"])
        self.assertTrue(all(a["signed"] for a in entry["approvals"]))

    def test_existing_two_signatures_count_and_old_facility_signature_is_kept(self):
        signatures = {key: {"by": key, "at": "2026-10-01T08:10:00"} for key in ("CY", "KG")}
        with SessionLocal() as db:
            for code, entries in (("OLD-TWO", signatures), ("OLD-THREE", {**signatures, "TBY": {"by": "Former signer"}})):
                db.add(SampleRecord(study_code=code, workflow={"6": {"approvals": entries}}))
            db.commit()
        _initialize_database()
        _initialize_database()
        with SessionLocal() as db:
            for sample in db.query(SampleRecord).filter(SampleRecord.study_code.in_(["OLD-TWO", "OLD-THREE"])).all():
                state = sample.workflow["6"]
                self.assertTrue(state["done"])
                self.assertEqual(state["approvals"]["CY"], signatures["CY"])
                response = self.client.get(f"/api/v1/samples/{sample.id}", headers=self.admin)
                self.assertEqual(response.status_code, 200, response.text)
                row = next(s for s in response.json()["workflow"] if s["no"] == 6)
                self.assertTrue(row["done"])
                self.assertEqual(len(row["approvals"]), 2)
                self.assertEqual([a["by"] for a in row["previous_approvals"]],
                                 ["Former signer"] if sample.study_code == "OLD-THREE" else [])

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
            db.add_all([SampleRecord(study_code="TEST-MULTI-ROLE"), SampleRecord(study_code="TEST-ROL-REVOKED"),
                        User(username="fixture_vet", full_name="Fixture Vet", role="VET")])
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

    def test_temporary_emine_and_eda_overrides_clear_once_and_future_edits_survive_restart(self):
        from app.models.role_permission import RolePolicyUpdate
        temp_override = {
            "dashboard": "NONE", "samples": "WRITE", "upload": "NONE", "planning": "NONE",
            "personnel": "NONE", "studies": "NONE", "conflicts": "NONE", "my_tasks": "NONE",
            "users": "NONE", "settings": "NONE",
        }
        with SessionLocal() as db:
            pwd = db.get(User, self.ids["admin"]).hashed_password
            db.query(RolePolicyUpdate).filter_by(name="clear-temp-emine-eda-overrides-v1").delete()
            db.add_all([
                User(username="emine.armutoglu", full_name="Emine Armutoglu", role="TFM",
                     hashed_password=pwd, custom_screen_permissions=dict(temp_override)),
                User(username="eda.aydin", full_name="Eda Aydin", role="SALES",
                     hashed_password=pwd, custom_screen_permissions=dict(temp_override)),
                User(username="other.sales", full_name="Other Sales", role="SALES",
                     hashed_password=pwd, custom_screen_permissions={"samples": "READ"}),
            ])
            db.commit()

        _initialize_database()
        emine_login = self.login("emine.armutoglu")
        eda_login = self.login("eda.aydin")
        other_login = self.login("other.sales")

        self.assertEqual(emine_login["user"]["custom_screen_permissions"], {})
        self.assertEqual(set(emine_login["user"]["allowed_menus"]),
                         {"dashboard", "samples", "planning", "personnel", "studies", "conflicts"})
        self.assertEqual(emine_login["user"]["screen_permissions"]["planning"], "READ")
        self.assertEqual(emine_login["user"]["screen_permissions"]["conflicts"], "WRITE")
        self.assertEqual(eda_login["user"]["custom_screen_permissions"], {})
        self.assertEqual(eda_login["user"]["allowed_menus"], ["samples"])
        self.assertEqual(eda_login["user"]["screen_permissions"]["samples"], "WRITE")
        self.assertEqual(other_login["user"]["custom_screen_permissions"], {"samples": "READ"})

        emine_id = emine_login["user"]["id"]
        edited = self.client.put(
            f"/api/v1/users/{emine_id}",
            headers=self.admin,
            json={"custom_screen_permissions": {"studies": "WRITE"}},
        )
        self.assertEqual(edited.status_code, 200, edited.text)
        _initialize_database()
        after_restart = self.client.get("/api/v1/auth/me", headers=emine_login["headers"]).json()
        self.assertEqual(after_restart["custom_screen_permissions"], {"studies": "WRITE"})
        self.assertEqual(after_restart["screen_permissions"]["studies"], "WRITE")
