"""TDD tests for traceable StudyApprovalStep workflow and Irritation approval regression."""

import atexit
from datetime import date
import os
from pathlib import Path
import sys
import tempfile
import unittest

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_approvals_")
atexit.register(lambda: _TMP.cleanup())
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP.name).as_posix()}/approvals.db"
os.environ["UPLOAD_DIR"] = f"{Path(_TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.role_permission import ensure_default_role_permissions
from app.models.study import Study, StudyStatus
from app.models.study_approval import StudyApprovalStep
from app.models.user import User, UserRole
from app.seed import seed_default_equipment
from app.utils.security import create_access_token, get_password_hash


def _auth(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


class StudyApprovalsWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app)

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        engine.dispose()

    def setUp(self):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        self.db = SessionLocal()
        ensure_default_role_permissions(self.db)
        seed_default_equipment(self.db)

        self.admin = User(username="ap_admin", email="admin@example.com", full_name="AP Admin", hashed_password=get_password_hash("Test1234!"), role=UserRole.SYSADMIN, is_active=True)
        self.sd = User(username="ap_sd", email="sd@example.com", full_name="AP Study Director", hashed_password=get_password_hash("Test1234!"), role=UserRole.STUDY_DIRECTOR, is_active=True)
        self.other_sd = User(username="ap_sd2", email="sd2@example.com", full_name="Other Director", hashed_password=get_password_hash("Test1234!"), role=UserRole.STUDY_DIRECTOR, is_active=True)
        self.qa = User(username="ap_qa", email="qa@example.com", full_name="AP QA Auditor", hashed_password=get_password_hash("Test1234!"), role=UserRole.QA, is_active=True)
        self.mgmt = User(username="ap_tby", email="tby@example.com", full_name="AP Coordinator", hashed_password=get_password_hash("Test1234!"), role=UserRole.PLANNING_COORDINATOR, is_active=True)
        self.tfm = User(username="ap_tfm", email="tfm@example.com", full_name="AP Facility Manager", hashed_password=get_password_hash("Test1234!"), role=UserRole.TFM, is_active=True)
        self.tech = User(username="ap_tech", email="tech@example.com", full_name="AP Tech", hashed_password=get_password_hash("Test1234!"), role=UserRole.TECHNICIAN, is_active=True)
        self.vet = User(username="ap_vet", email="vet@example.com", full_name="AP Vet", hashed_password=get_password_hash("Test1234!"), role=UserRole.VET, is_active=True)
        self.db.add_all([self.admin, self.sd, self.other_sd, self.qa, self.mgmt, self.tfm, self.tech, self.vet])
        self.db.flush()
        from app.models.user import UserRoleMembership
        self.db.add(UserRoleMembership(user_id=self.mgmt.id, role_code="GLPTOTLP"))
        self.db.commit()
        for u in (self.admin, self.sd, self.other_sd, self.qa, self.mgmt, self.tfm, self.tech, self.vet):
            self.db.refresh(u)

        self.h_admin = _auth(self.admin)
        self.h_sd = _auth(self.sd)
        self.h_other_sd = _auth(self.other_sd)
        self.h_qa = _auth(self.qa)
        self.h_mgmt = _auth(self.mgmt)
        self.h_tfm = _auth(self.tfm)
        self.h_tech = _auth(self.tech)

        # Create Cytotoxicity study
        r_s = self.client.post("/api/v1/samples", headers=self.h_admin, json={
            "glp_type": "GLP",
            "template_code": "ISO_10993_5_CYTO",
            "requested_analysis": "In Vitro Sitotoksisite — ISO 10993-5",
            "test_item_name": "AP Polimer",
            "sponsor_name": "AP Sponsor",
            "study_director_name": self.sd.full_name,
        })
        self.cyto_sample_id = r_s.json()["id"]
        assignment = self.client.put(f"/api/v1/samples/{self.cyto_sample_id}/study-code", headers=self.h_mgmt,
                                     json={"study_code": "SYNTH-AP-CYTO-01"})
        self.assertEqual(assignment.status_code, 200, assignment.text)
        from app.models.sample import SampleRecord as _SR
        cyto_s = self.db.get(_SR, self.cyto_sample_id)
        cyto_wf = dict(cyto_s.workflow or {})
        cyto_wf["lab_rev02"] = {**dict(cyto_wf.get("lab_rev02") or {}), "enforced": True, "trm_acceptance": {"done": True}}
        cyto_s.workflow = cyto_wf
        self.db.commit()
        self.cyto_study_id = self.client.post(
            f"/api/v1/samples/{self.cyto_sample_id}/plan",
            headers=self.h_admin,
            json={"start_date": "2026-12-15"},
        ).json()["plan"]["study_id"]

    def tearDown(self):
        self.db.close()

    def test_01_cyto_plan_approvals_rbac_flexible_order_sponsor_and_event_separation(self):
        r_get = self.client.get(f"/api/v1/studies/{self.cyto_study_id}/approvals", headers=self.h_qa)
        self.assertEqual(r_get.status_code, 200, r_get.text)
        body = r_get.json()

        # Policy transparency: flexible order & sponsor RBAC pending confirmation
        self.assertFalse(body["policies"]["sequence_enforced"])
        self.assertTrue(body["policies"]["sequence_confirmation_pending"])
        self.assertTrue(body["policies"]["sponsor_rbac_confirmation_pending"])

        plan_steps = body["stages"]["PLAN_APPROVAL"]["steps"]
        self.assertEqual(
            [s["role_code"] for s in plan_steps],
            ["STUDY_DIRECTOR", "QA", "MANAGEMENT", "SPONSOR"],
        )
        by_role = {s["role_code"]: s for s in plan_steps}

        # QA (is_read_only=True in RolePermission!) has can_act=True for QA step, False for SD/MANAGEMENT
        self.assertTrue(by_role["QA"]["can_act"])
        self.assertFalse(by_role["STUDY_DIRECTOR"]["can_act"])
        self.assertFalse(by_role["MANAGEMENT"]["can_act"])

        # Flexible order: QA can sign BEFORE SD!
        r_qa_ok = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{by_role['QA']['id']}/act",
            headers=self.h_qa,
            json={"action": "APPROVE", "decision_note": "QA taslak plan incelemesi tamam"},
        )
        self.assertEqual(r_qa_ok.status_code, 200, r_qa_ok.text)
        qa_step = next(s for s in r_qa_ok.json()["stages"]["PLAN_APPROVAL"]["steps"] if s["role_code"] == "QA")
        self.assertEqual(qa_step["status"], "APPROVED")
        self.assertEqual(qa_step["approver_name"], self.qa.full_name)
        self.assertIsNotNone(qa_step["approved_at"])
        self.assertEqual(qa_step["document_version"], "v1")

        # Unrelated SD cannot sign STUDY_DIRECTOR step -> 403
        r_wrong_sd = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{by_role['STUDY_DIRECTOR']['id']}/act",
            headers=self.h_other_sd,
            json={"action": "APPROVE"},
        )
        self.assertEqual(r_wrong_sd.status_code, 403)

        # Assigned SD signs STUDY_DIRECTOR step
        r_sd_ok = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{by_role['STUDY_DIRECTOR']['id']}/act",
            headers=self.h_sd,
            json={"action": "APPROVE", "decision_note": "ÇY onayı"},
        )
        self.assertEqual(r_sd_ok.status_code, 200, r_sd_ok.text)

        # PLANNING_COORDINATOR (is_read_only=True in RolePermission!) CAN sign MANAGEMENT step
        r_mgmt_ok = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{by_role['MANAGEMENT']['id']}/act",
            headers=self.h_mgmt,
            json={"action": "APPROVE", "decision_note": "Yönetim/TBY onayı"},
        )
        self.assertEqual(r_mgmt_ok.status_code, 200, r_mgmt_ok.text)

        # SPONSOR step without external_reference or approver_name -> 422
        r_sp_bad = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{by_role['SPONSOR']['id']}/act",
            headers=self.h_sd,
            json={"action": "APPROVE"},
        )
        self.assertEqual(r_sp_bad.status_code, 422, r_sp_bad.text)

        # SPONSOR step with explicit external evidence succeeds & marks is_external_recorded=True
        r_sp_ok = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{by_role['SPONSOR']['id']}/act",
            headers=self.h_sd,
            json={
                "action": "APPROVE",
                "approver_name": "Dr. Sponsor Temsilcisi",
                "external_reference": "E-posta 09.12.2026 / İmzalı Plan PDF",
                "decision_note": "Harici sponsor onayı kaydedildi",
            },
        )
        self.assertEqual(r_sp_ok.status_code, 200, r_sp_ok.text)
        after_plan = r_sp_ok.json()
        sp_step = next(s for s in after_plan["stages"]["PLAN_APPROVAL"]["steps"] if s["role_code"] == "SPONSOR")
        self.assertEqual(sp_step["status"], "APPROVED")
        self.assertTrue(sp_step["is_external_recorded"])
        self.assertEqual(sp_step["approver_name"], "Dr. Sponsor Temsilcisi")
        self.assertEqual(sp_step["recorded_by_name"], self.sd.full_name)

        # STRICT EVENT SEPARATION: Plan Approval does NOT mark Report Approval or Customer Dispatch done!
        self.assertTrue(after_plan["stages"]["PLAN_APPROVAL"]["all_approved"])
        self.assertFalse(after_plan["stages"]["REPORT_APPROVAL"]["all_approved"])
        self.assertFalse(after_plan["stages"]["CUSTOMER_DISPATCH"]["all_approved"])
        self.assertTrue(all(s["status"] == "PENDING" for s in after_plan["stages"]["REPORT_APPROVAL"]["steps"]))
        self.assertTrue(all(s["status"] == "PENDING" for s in after_plan["stages"]["CUSTOMER_DISPATCH"]["steps"]))

        # Completing draft plan approval steps does NOT bypass operational plan approval gate (409)
        # SD cannot approve operational plan directly (403); Lab Manager / Admin hits protocol readiness gate (409)
        self.assertEqual(
            self.client.post(f"/api/v1/planning/studies/{self.cyto_study_id}/approve", headers=self.h_sd).status_code,
            403,
        )
        r_op = self.client.post(f"/api/v1/planning/studies/{self.cyto_study_id}/approve", headers=self.h_admin)
        self.assertEqual(r_op.status_code, 409, r_op.text)

        # Recording CUSTOMER_DISPATCH separately does NOT alter REPORT_APPROVAL
        disp_step = after_plan["stages"]["CUSTOMER_DISPATCH"]["steps"][0]
        r_disp = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{disp_step['id']}/act",
            headers=self.h_sd,
            json={
                "action": "APPROVE",
                "external_reference": "MAIL-2026-12-18",
                "decision_note": "Taslak müşteri incelemesine gönderildi",
                "metadata": {"recipient": "sponsor@example.com"},
            },
        )
        self.assertEqual(r_disp.status_code, 200, r_disp.text)
        self.assertTrue(r_disp.json()["stages"]["CUSTOMER_DISPATCH"]["all_approved"])
        self.assertFalse(r_disp.json()["stages"]["REPORT_APPROVAL"]["all_approved"])

    def test_02_document_version_bump_preserves_v1_history_and_creates_clean_v2(self):
        r1 = self.client.get(f"/api/v1/studies/{self.cyto_study_id}/approvals", headers=self.h_sd).json()
        sd_v1 = next(s for s in r1["stages"]["PLAN_APPROVAL"]["steps"] if s["role_code"] == "STUDY_DIRECTOR")
        self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{sd_v1['id']}/act",
            headers=self.h_sd,
            json={"action": "APPROVE", "decision_note": "v1 onay"},
        )

        # Bump STUDY_PLAN to v2
        r_v2 = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/versions",
            headers=self.h_sd,
            json={"workflow_stage": "PLAN_APPROVAL", "document_type": "STUDY_PLAN", "document_version": "v2"},
        )
        self.assertEqual(r_v2.status_code, 201, r_v2.text)
        v2_body = r_v2.json()
        self.assertEqual(v2_body["stages"]["PLAN_APPROVAL"]["active_version"], "v2")
        self.assertTrue(all(s["status"] == "PENDING" for s in v2_body["stages"]["PLAN_APPROVAL"]["steps"]))
        self.assertIn("v1", v2_body["stages"]["PLAN_APPROVAL"]["versions"])
        self.assertIn("v2", v2_body["stages"]["PLAN_APPROVAL"]["versions"])

        # Querying v1 history shows preserved APPROVED record
        r_hist = self.client.get(
            f"/api/v1/studies/{self.cyto_study_id}/approvals",
            headers=self.h_sd,
            params={"plan_version": "v1"},
        ).json()
        sd_hist = next(s for s in r_hist["stages"]["PLAN_APPROVAL"]["steps"] if s["role_code"] == "STUDY_DIRECTOR")
        self.assertEqual(sd_hist["status"], "APPROVED")

        # Cascade delete removes all StudyApprovalStep rows
        from app.api.v1.endpoints.studies import purge_study_cascade
        st = self.db.get(Study, self.cyto_study_id)
        purge_study_cascade(self.db, st, delete_linked_sample=True)
        self.db.commit()
        self.assertEqual(self.db.query(StudyApprovalStep).count(), 0)

    def test_03_irritation_existing_approval_flow_unaffected_and_reflected_cleanly(self):
        r_ic = self.client.post("/api/v1/samples", headers=self.h_admin, json={
            "glp_type": "GLP",
            "template_code": "ISO_10993_23_IC",
            "requested_analysis": "İntrakütanöz Reaktivite — ISO 10993-23",
            "test_item_name": "AP Jel",
            "sponsor_name": "AP Sponsor",
            "study_director_name": self.sd.full_name,
            "extraction_polar": True,
            "extraction_polar_solvent": "0.9% NaCl",
        })
        ic_sid = r_ic.json()["id"]
        assignment = self.client.put(f"/api/v1/samples/{ic_sid}/study-code", headers=self.h_mgmt,
                                     json={"study_code": "SYNTH-AP-IC-01"})
        self.assertEqual(assignment.status_code, 200, assignment.text)
        from app.models.sample import SampleRecord as _SR
        ic_s = self.db.get(_SR, ic_sid)
        ic_wf = dict(ic_s.workflow or {})
        ic_wf["lab_rev02"] = {**dict(ic_wf.get("lab_rev02") or {}), "enforced": True, "trm_acceptance": {"done": True}, "ethics": {"done": True}}
        ic_s.workflow = ic_wf
        self.db.commit()
        ic_study_id = self.client.post(
            f"/api/v1/samples/{ic_sid}/plan",
            headers=self.h_admin,
            json={"start_date": "2026-12-21"},
        ).json()["plan"]["study_id"]

        # Existing Irritation Step 6 CY + KG + Operational Approve all work untouched
        r_cy = self.client.post(f"/api/v1/samples/{ic_sid}/workflow/6", headers=self.h_sd, json={"action": "sign", "approver": "CY"})
        self.assertEqual(r_cy.status_code, 200, r_cy.text)
        r_kg = self.client.post(f"/api/v1/samples/{ic_sid}/workflow/6", headers=self.h_qa, json={"action": "sign", "approver": "KG"})
        self.assertEqual(r_kg.status_code, 200, r_kg.text)
        r_ap_op = self.client.post(f"/api/v1/planning/studies/{ic_study_id}/approve", headers=self.h_admin)
        self.assertEqual(r_ap_op.status_code, 200, r_ap_op.text)

        # Unified approvals endpoint returns read-only mirror of Irritation's existing workflow
        r_ap = self.client.get(f"/api/v1/studies/{ic_study_id}/approvals", headers=self.h_sd)
        self.assertEqual(r_ap.status_code, 200, r_ap.text)
        ap_body = r_ap.json()
        self.assertEqual(ap_body["mode"], "LEGACY_IC_MIRROR")
        self.assertTrue(ap_body["stages"]["PLAN_APPROVAL"]["all_approved"])
        self.assertFalse(ap_body["stages"]["CUSTOMER_DISPATCH"]["all_approved"])

    def test_tracking_shows_actual_cyto_approvers_and_official_dispatch_remains_closed(self):
        url = f"/api/v1/studies/{self.cyto_study_id}/approvals"
        approval = self.client.get(url, headers=self.h_sd).json()["stages"]["PLAN_APPROVAL"]["steps"][0]
        signed = self.client.post(f"{url}/steps/{approval['id']}/act", headers=self.h_sd,
                                  json={"action": "APPROVE"})
        self.assertEqual(signed.status_code, 200, signed.text)
        sample = self.client.get(f"/api/v1/samples/{self.cyto_sample_id}", headers=self.h_admin)
        self.assertEqual(sample.status_code, 200, sample.text)
        step = next(s for s in sample.json()["workflow"] if s["no"] == 6)
        self.assertEqual([a["key"] for a in step["approvals"]], ["STUDY_DIRECTOR", "QA", "MANAGEMENT", "SPONSOR"])
        self.assertTrue(step["approvals"][0]["signed"])
        self.assertFalse(any(a["can_sign"] for a in step["approvals"]))
        for stage in ("REPORT_APPROVAL", "CUSTOMER_DISPATCH"):
            official = self.client.post(f"{url}/versions", headers=self.h_sd, json={
                "workflow_stage": stage, "document_version": "v2", "document_type": "FINAL_REPORT",
            })
            self.assertEqual(official.status_code, 422, official.text)

    def test_04_sales_dispatch_view_qa_version_guard_and_revoke_reject_cleanup(self):
        sales = User(username="ap_sales", email="sales@example.com", full_name="AP Sales", hashed_password=get_password_hash("Test1234!"), role="SALES", is_active=True)
        other_qa = User(username="ap_qa2", email="qa2@example.com", full_name="Other QA", hashed_password=get_password_hash("Test1234!"), role=UserRole.QA, is_active=True)
        self.db.add_all([sales, other_qa])
        self.db.commit()
        self.db.refresh(sales)
        self.db.refresh(other_qa)

        # Assign self.qa as study's QA officer
        st = self.db.get(Study, self.cyto_study_id)
        st.qa_officer_id = self.qa.id
        self.db.commit()

        h_sales = _auth(sales)
        h_other_qa = _auth(other_qa)

        # SALES can view GET /approvals (200), sees can_create_version=False, and can act on CUSTOMER_DISPATCH
        r_s_get = self.client.get(f"/api/v1/studies/{self.cyto_study_id}/approvals", headers=h_sales)
        self.assertEqual(r_s_get.status_code, 200, r_s_get.text)
        s_body = r_s_get.json()
        self.assertFalse(s_body["can_create_version"])
        disp_step = s_body["stages"]["CUSTOMER_DISPATCH"]["steps"][0]
        self.assertTrue(disp_step["can_act"])
        self.assertEqual(disp_step["document_type"], "DRAFT_REPORT")
        r_s_disp = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{disp_step['id']}/act",
            headers=h_sales,
            json={"action": "APPROVE", "external_reference": "MAIL-SALES-001", "metadata": {"recipient": "sponsor@client.com"}},
        )
        self.assertEqual(r_s_disp.status_code, 200, r_s_disp.text)

        # REVOKE clears external_reference, is_external_recorded, metadata_json, approver_role_snapshot
        r_rev = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{disp_step['id']}/act",
            headers=h_sales,
            json={"action": "REVOKE", "decision_note": "Yanlış mail kaydı"},
        )
        self.assertEqual(r_rev.status_code, 200, r_rev.text)
        rev_step = r_rev.json()["stages"]["CUSTOMER_DISPATCH"]["steps"][0]
        self.assertEqual(rev_step["status"], "REVOKED")
        self.assertIsNone(rev_step["external_reference"])
        self.assertFalse(rev_step["is_external_recorded"])
        self.assertEqual(rev_step["metadata"], {})

        # SPONSOR REJECT with approver_name sets is_external_recorded=True and approver_user_id=None
        sp_step = next(s for s in s_body["stages"]["PLAN_APPROVAL"]["steps"] if s["role_code"] == "SPONSOR")
        r_sp_rej = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/steps/{sp_step['id']}/act",
            headers=self.h_sd,
            json={"action": "REJECT", "approver_name": "Sponsor Yetkilisi", "decision_note": "Revizyon istendi", "external_reference": "MAIL-SP-REJ"},
        )
        self.assertEqual(r_sp_rej.status_code, 200, r_sp_rej.text)
        sp_after = next(s for s in r_sp_rej.json()["stages"]["PLAN_APPROVAL"]["steps"] if s["role_code"] == "SPONSOR")
        self.assertEqual(sp_after["status"], "REJECTED")
        self.assertTrue(sp_after["is_external_recorded"])
        self.assertIsNone(sp_after["approver_user_id"])

        # Unassigned QA is blocked from creating a new approval version (403)
        r_qa_ver = self.client.post(
            f"/api/v1/studies/{self.cyto_study_id}/approvals/versions",
            headers=h_other_qa,
            json={"workflow_stage": "PLAN_APPROVAL", "document_version": "v2"},
        )
        self.assertEqual(r_qa_ver.status_code, 403, r_qa_ver.text)


if __name__ == "__main__":
    unittest.main()
