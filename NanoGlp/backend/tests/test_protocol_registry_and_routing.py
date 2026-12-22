"""TDD tests for TestProtocolRegistry, versioned study isolation, routing guards, and live-DB upgrade safety.

Uses strictly temporary SQLite DB and synthetic study codes.
"""

import atexit
from datetime import date, datetime
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_proto_reg_")
atexit.register(lambda: _TMP.cleanup())
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP.name).as_posix()}/proto_reg.db"
os.environ["UPLOAD_DIR"] = f"{Path(_TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.calibration import SystemCalibration
from app.models.role_permission import ensure_default_role_permissions
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.study_step import StepStatus, StudyStep
from app.models.user import User, UserRole
from app.seed import seed_default_equipment
from app.services import fm084 as fm084_service
from app.services import study_plan_docx
from app.services.protocol_registry import (
    CYTOTOXICITY_DRAFT_VERSION,
    INTRACUTANEOUS_PROD_VERSION,
    UNREADY_CATALOG_VERSION,
    UnknownProtocolError,
    build_readiness_payload,
    resolve_protocol,
)
from app.services.templates import get_template
from app.utils.security import create_access_token, get_password_hash


def _auth(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


class ProtocolRegistryAndRoutingTests(unittest.TestCase):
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

        self.admin = User(username="pr_admin", email="admin@example.com", full_name="PR Admin", hashed_password=get_password_hash("Test1234!"), role=UserRole.SYSADMIN, is_active=True)
        self.sd = User(username="pr_sd", email="sd@example.com", full_name="PR Study Director", hashed_password=get_password_hash("Test1234!"), role=UserRole.STUDY_DIRECTOR, is_active=True)
        self.qa = User(username="pr_qa", email="qa@example.com", full_name="PR QA", hashed_password=get_password_hash("Test1234!"), role=UserRole.QA, is_active=True)
        self.tech = User(username="pr_tech", email="tech@example.com", full_name="PR Tech", hashed_password=get_password_hash("Test1234!"), role=UserRole.TECHNICIAN, is_active=True)
        self.vet = User(username="pr_vet", email="vet@example.com", full_name="PR Vet", hashed_password=get_password_hash("Test1234!"), role=UserRole.VET, is_active=True)
        self.manager = User(username="pr_manager", full_name="PR Manager", role=UserRole.PLANNING_COORDINATOR)
        self.db.add_all([self.admin, self.sd, self.qa, self.tech, self.vet, self.manager])
        self.db.flush()
        from app.models.user import UserRoleMembership
        self.db.add(UserRoleMembership(user_id=self.manager.id, role_code="GLPTOTLP"))
        self.db.commit()
        for u in (self.admin, self.sd, self.qa, self.tech, self.vet):
            self.db.refresh(u)

        self.h_admin = _auth(self.admin)
        self.h_sd = _auth(self.sd)
        self.h_qa = _auth(self.qa)

    def tearDown(self):
        self.db.close()

    def open_coded_sample(self, **fields):
        official_code = fields.pop("study_code", "SYNTH-PR-" + fields["template_code"])
        response = self.client.post("/api/v1/samples", headers=self.h_admin, json=fields)
        self.assertEqual(response.status_code, 201, response.text)
        assigned = self.client.put(
            f"/api/v1/samples/{response.json()['id']}/study-code",
            headers=_auth(self.manager), json={"study_code": official_code},
        )
        self.assertEqual(assigned.status_code, 200, assigned.text)
        s_row = self.db.get(SampleRecord, response.json()["id"])
        wf_r = dict(s_row.workflow or {})
        wf_r["lab_rev02"] = {**dict(wf_r.get("lab_rev02") or {}), "enforced": True, "trm_acceptance": {"done": True}, "ethics": {"done": True}}
        s_row.workflow = wf_r
        self.db.commit()
        return response

    def test_01_registry_resolves_versions_aliases_legacy_null_and_unknown(self):
        ic = resolve_protocol("ISO_10993_23_IC")
        self.assertEqual(ic.template_code, "ISO_10993_23_IC")
        self.assertEqual(ic.template_version, INTRACUTANEOUS_PROD_VERSION)
        self.assertEqual(ic.lifecycle_status, "PRODUCTION")
        self.assertTrue(ic.capabilities["study_plan_docx"])
        self.assertTrue(ic.capabilities["draft_report_docx"])
        self.assertTrue(ic.capabilities["operational_plan_approval"])
        self.assertTrue(ic.capabilities["fm084_legacy_routes"])

        # Legacy None/empty resolves to IC production without requiring DB mutation
        legacy = resolve_protocol(None)
        self.assertEqual((legacy.template_code, legacy.template_version), ("ISO_10993_23_IC", INTRACUTANEOUS_PROD_VERSION))

        # Cytotoxicity + alias
        cyto = resolve_protocol("ISO_10993_5_CYT")
        self.assertEqual(cyto.template_code, "ISO_10993_5_CYTO")
        self.assertEqual(cyto.template_version, CYTOTOXICITY_DRAFT_VERSION)
        self.assertEqual(cyto.lifecycle_status, "DRAFT_TEST_MODE")
        self.assertEqual(cyto.schedule_mode, "DRAFT_PROVISIONAL")
        self.assertTrue(cyto.capabilities["planning_preview"])
        self.assertTrue(cyto.capabilities["draft_schedule"])
        self.assertTrue(cyto.capabilities["raw_data_verification"])
        self.assertTrue(cyto.capabilities["raw_data_in_draft_test_mode"])
        self.assertTrue(cyto.capabilities["cytotoxicity_mtt_workspace"])
        self.assertFalse(cyto.capabilities["operational_plan_approval"])
        self.assertFalse(cyto.capabilities["study_plan_docx"])
        self.assertFalse(cyto.capabilities["draft_report_docx"])
        self.assertFalse(cyto.capabilities["final_report_release"])
        self.assertFalse(cyto.capabilities["fm084_legacy_routes"])
        self.assertFalse(cyto.capabilities["uses_water_bath_72h"])
        self.assertFalse(cyto.capabilities["uses_animals"])
        self.assertFalse(cyto.capabilities["uses_system_calibration"])
        self.assertGreaterEqual(len(cyto.pending_confirmations), 6)

        # Unready catalog test (ISO_10993_6_IMP)
        imp = resolve_protocol("ISO_10993_6_IMP")
        self.assertEqual(imp.template_code, "ISO_10993_6_IMP")
        self.assertEqual(imp.template_version, UNREADY_CATALOG_VERSION)
        self.assertEqual(imp.lifecycle_status, "NOT_READY")
        self.assertFalse(imp.capabilities["planning_preview"])
        self.assertFalse(imp.capabilities["draft_schedule"])
        self.assertFalse(imp.capabilities["study_plan_docx"])
        self.assertFalse(imp.capabilities["draft_report_docx"])
        self.assertFalse(imp.capabilities["raw_data_verification"])
        self.assertFalse(imp.capabilities["fm084_legacy_routes"])
        imp_readiness = build_readiness_payload(imp.template_code, capability="draft_schedule")
        self.assertFalse(imp_readiness["ready"])
        self.assertEqual(imp_readiness["readiness_status"], "PROTOCOL_NOT_READY")

        # Sensitization and Acute are now registered PRODUCTION protocols (never fall back to IC/FM084)
        sens = resolve_protocol("ISO_10993_10_SENS")
        self.assertEqual(sens.lifecycle_status, "PRODUCTION")
        self.assertFalse(sens.capabilities["fm084_legacy_routes"])
        acute = resolve_protocol("ISO_10993_11_ACUTE")
        self.assertEqual(acute.lifecycle_status, "PRODUCTION")
        self.assertFalse(acute.capabilities["fm084_legacy_routes"])

        # Unknown template code raises explicit error (never silently falls back to IC)
        with self.assertRaises(UnknownProtocolError):
            resolve_protocol("NON_EXISTENT_TEST_999")

        payload = build_readiness_payload("ISO_10993_5_CYTO", capability="draft_report_docx")
        self.assertFalse(payload["ready"])
        self.assertEqual(payload["readiness_status"], "DRAFT_PENDING_CONFIRMATION")
        self.assertTrue(payload["blocking_reasons"])

    def test_02_service_layer_guards_prevent_ic_generators_on_non_ic_studies(self):
        ic_legacy = Study(
            study_code="SYNTH-PR-LEGACY-IC",
            title="Legacy IC",
            template_code="ISO_10993_23_IC",
            template_version=None,
            test_item_name="Legacy Hydrogel",
            study_director_id=self.sd.id,
            status=StudyStatus.DRAFT,
            dossier_metadata={"raw_data_mode": "LEGACY_PDF_ONLY"},
        )
        cyto_study = Study(
            study_code="SYNTH-PR-CYTO-SVC",
            title="Cyto Draft",
            template_code="ISO_10993_5_CYTO",
            template_version=CYTOTOXICITY_DRAFT_VERSION,
            test_item_name="Cyto Film",
            study_director_id=self.sd.id,
            status=StudyStatus.DRAFT,
        )
        sens_study = Study(
            study_code="SYNTH-PR-SENS-SVC",
            title="Sens Unready",
            template_code="ISO_10993_10_SENS",
            template_version=UNREADY_CATALOG_VERSION,
            test_item_name="Sens Film",
            study_director_id=self.sd.id,
            status=StudyStatus.DRAFT,
        )
        self.db.add_all([ic_legacy, cyto_study, sens_study])
        self.db.commit()

        # Legacy IC with template_version=NULL succeeds cleanly and leaves DB column untouched
        plan_bytes = study_plan_docx.generate_study_plan_docx(self.db, ic_legacy)
        self.assertGreater(len(plan_bytes), 5000)
        self.db.refresh(ic_legacy)
        self.assertIsNone(ic_legacy.template_version)

        report_bytes = fm084_service.build_draft_report(self.db, ic_legacy)
        self.assertGreater(len(report_bytes), 5000)

        # Direct service calls on CYTO and SENS MUST fail
        for bad_study in (cyto_study, sens_study):
            with self.assertRaises(Exception):
                study_plan_docx.generate_study_plan_docx(self.db, bad_study)
            with self.assertRaises(Exception):
                fm084_service.build_draft_report(self.db, bad_study)

    def test_03_cyto_provisional_schedule_ignores_legacy_4step_calibrations_and_blocks_approval(self):
        # Simulate pre-existing live DB having legacy 4-step ISO_10993_5_CYTO calibrations
        for idx, (day, name) in enumerate((
            (0, "L929 Hücre Kültürü Pasajlama ve 96 Kuyucuklu Plak Ekimi"),
            (4, "Ekstraksiyon Kurulumu (ISO 10993-12 Kültür Besiyeri)"),
            (7, "Hücrelere Ekstrakt Dozlaması ve CO2 İnkübatörüne Alma"),
            (8, "24. Saat Mikroskobik Morfoloji Değerlendirmesi ve MTT Spektrofotometrik Okuma"),
        ), 1):
            self.db.add(SystemCalibration(
                template_code="ISO_10993_5_CYTO",
                step_order=idx,
                study_day=day,
                step_name=name,
                category="Hazırlık",
                start_time="09:00",
                duration_minutes=90,
                tolerance_minutes=30,
                is_biological_fixed_time=(idx >= 2),
            ))
        self.db.commit()

        # get_template MUST ignore legacy CYTO calibrations and NOT mutate the DB rows
        tpl = get_template("ISO_10993_5_CYTO", db=self.db)
        self.assertEqual(len(tpl.steps), 1)
        self.assertFalse(tpl.steps[0].is_biological_fixed_time)
        self.assertFalse(tpl.steps[0].is_biological_reference)
        self.assertEqual(tpl.equipment_codes, ())
        self.assertEqual(tpl.equipment_windows, ())
        self.assertEqual(
            self.db.query(SystemCalibration).filter_by(template_code="ISO_10993_5_CYTO").count(),
            4,
            "Live DB system_calibrations rows must never be deleted or mutated",
        )

        # Create & plan CYTO sample
        r_s = self.open_coded_sample(**{
            "study_code": "SYNTH-PR-CYTO-01",
            "glp_type": "GLP",
            "template_code": "ISO_10993_5_CYTO",
            "requested_analysis": "In Vitro Sitotoksisite — ISO 10993-5",
            "test_item_name": "Sentetik Polimer",
            "sponsor_name": "Sentetik Sponsor",
            "study_director_name": self.sd.full_name,
            "extraction_polar": True,
            "extraction_polar_solvent": "MEM + %10 FBS",
            "extraction_non_polar": True,
            "extraction_non_polar_solvent": "Susam Yağı",
        })
        self.assertEqual(r_s.status_code, 201, r_s.text)
        sample_id = r_s.json()["id"]

        r_prev = self.client.post("/api/v1/planning/preview-schedule", headers=self.h_admin, json={
            "sample_id": sample_id,
            "template_code": "ISO_10993_5_CYTO",
            "acclimatization_start_date": "2026-12-14",
            "study_director_id": self.sd.id,
        })
        self.assertEqual(r_prev.status_code, 200, r_prev.text)
        prev = r_prev.json()
        self.assertEqual(len(prev["steps"]), 1)
        self.assertFalse(prev["can_approve_immediately"])
        self.assertEqual(prev["protocol_readiness"]["lifecycle_status"], "DRAFT_TEST_MODE")

        r_plan = self.client.post(f"/api/v1/samples/{sample_id}/plan", headers=self.h_admin, json={"start_date": "2026-12-14"})
        self.assertEqual(r_plan.status_code, 200, r_plan.text)
        study_id = r_plan.json()["plan"]["study_id"]

        # Verify persisted template_version, no water-bath equipment reservation, no fabricated +3d draft_due_date
        study = self.db.get(Study, study_id)
        sample = self.db.get(SampleRecord, sample_id)
        self.assertEqual(study.template_code, "ISO_10993_5_CYTO")
        self.assertEqual(study.template_version, CYTOTOXICITY_DRAFT_VERSION)
        self.assertEqual(sample.template_version, CYTOTOXICITY_DRAFT_VERSION)
        self.assertIsNone(sample.draft_report_date)
        self.assertFalse((sample.workflow or {}).get("_draft_due_date"))
        steps = self.db.query(StudyStep).filter_by(study_id=study_id).all()
        self.assertEqual(len(steps), 1)
        self.assertIsNone(steps[0].equipment_id)

        # Operational approval MUST be blocked with structured 409 (Lab Manager / Admin checks protocol readiness)
        r_app = self.client.post(f"/api/v1/planning/studies/{study_id}/approve", headers=self.h_admin)
        self.assertEqual(r_app.status_code, 409, r_app.text)
        self.assertEqual(r_app.json()["detail"]["code"], "OPERATIONAL_APPROVAL_NOT_READY")

        # Study Plan DOCX, Sample Study Plan DOCX, Unified Draft Report, Final Release, Draft Approval, Complete -> 409
        for method, url, kwargs in (
            ("get", f"/api/v1/studies/{study_id}/export-study-plan", {}),
            ("get", f"/api/v1/samples/{sample_id}/study-plan-docx", {}),
            ("get", f"/api/v1/studies/{study_id}/raw-verification/draft-report", {}),
            ("post", f"/api/v1/studies/{study_id}/raw-verification/final-report-approve", {"json": {"require_customer_approval": False, "include_supporting_check": False}}),
            ("post", f"/api/v1/studies/{study_id}/raw-verification/draft-approvals", {"json": {"customer_approver_name": "Sponsor", "customer_approval_ref": "EMAIL-001"}}),
            ("post", f"/api/v1/studies/{study_id}/raw-verification/shared-sources", {"json": {"form_code": "FM024", "source_scope": "ROOM", "source_reference": "REF"}}),
            ("post", f"/api/v1/studies/{study_id}/complete", {}),
        ):
            res = getattr(self.client, method)(url, headers=self.h_sd, **kwargs)
            self.assertEqual(res.status_code, 409, f"{method.upper()} {url} expected 409, got {res.status_code}: {res.text}")
            detail = res.json()["detail"]
            self.assertIsInstance(detail, dict)
            self.assertIn("readiness", detail)
            self.assertEqual(detail["readiness"]["template_code"], "ISO_10993_5_CYTO")

        # Legacy FM084 routes blocked
        r_fm = self.client.get(f"/api/v1/studies/{study_id}/fm084", headers=self.h_sd)
        self.assertIn(r_fm.status_code, (409, 422))

        # SampleTracking animal-only step 3 and official step 6/11 bypass blocked for CYTO
        r_w3 = self.client.post(f"/api/v1/samples/{sample_id}/workflow/3", headers=self.h_sd, json={"action": "order", "order_date": "2026-12-10"})
        self.assertEqual(r_w3.status_code, 409, r_w3.text)
        r_w6 = self.client.post(f"/api/v1/samples/{sample_id}/workflow/6", headers=self.h_sd, json={"action": "sign", "approver": "CY"})
        self.assertEqual(r_w6.status_code, 409, r_w6.text)
        r_w11 = self.client.post(f"/api/v1/samples/{sample_id}/workflow/11", headers=self.h_sd, json={"action": "sign", "approver": "CY"})
        self.assertEqual(r_w11.status_code, 409, r_w11.text)

        # Operation plan Excel export for CYTO does NOT emit Intracutaneous Day 0 footnote
        r_xlsx = self.client.get(
            "/api/v1/planning/export-excel",
            headers=self.h_admin,
            params={"view": "study", "target_date": "2026-12-14", "study_code": r_s.json()["request_code"]},
        )
        self.assertEqual(r_xlsx.status_code, 200, r_xlsx.text)
        wb = load_workbook(io.BytesIO(r_xlsx.content))
        ws = wb.active
        meta_text = "\n".join(str(ws.cell(r, 1).value or "") for r in range(1, 8))
        self.assertNotIn("İntrakütanöz Gün 0", meta_text)

    def test_04_unready_third_catalog_test_never_falls_back_to_ic_or_fm084(self):
        r_s = self.open_coded_sample(**{
            "study_code": "SYNTH-PR-IMP-01",
            "glp_type": "GLP",
            "template_code": "ISO_10993_6_IMP",
            "requested_analysis": "İmplantasyon Testi — ISO 10993-6",
            "test_item_name": "Sentetik Kateter",
            "sponsor_name": "Sentetik Sponsor",
            "study_director_name": self.sd.full_name,
        })
        self.assertEqual(r_s.status_code, 201, r_s.text)
        sample_id = r_s.json()["id"]

        # Preview & plan blocked with structured 409 PROTOCOL_NOT_READY
        for url, payload in (
            ("/api/v1/planning/preview-schedule", {"sample_id": sample_id, "template_code": "ISO_10993_6_IMP", "acclimatization_start_date": "2026-12-14", "study_director_id": self.sd.id}),
            ("/api/v1/planning/schedule-study", {"sample_id": sample_id, "template_code": "ISO_10993_6_IMP", "acclimatization_start_date": "2026-12-14", "study_director_id": self.sd.id}),
            (f"/api/v1/samples/{sample_id}/plan", {"start_date": "2026-12-14"}),
        ):
            r = self.client.post(url, headers=self.h_admin, json=payload)
            self.assertEqual(r.status_code, 409, f"{url}: {r.status_code} {r.text}")
            self.assertEqual(r.json()["detail"]["readiness"]["readiness_status"], "PROTOCOL_NOT_READY")

        # A historical record can still be rendered with its original protocol.
        legacy_sample = SampleRecord(study_code="SYNTH-PR-IMP-LEGACY", requested_analysis="İmplantasyon Testi")
        self.db.add(legacy_sample)
        self.db.add(SampleRecord(study_code="SYNTH-PR-BAD"))
        self.db.commit()
        r_st = self.client.post("/api/v1/studies", headers=self.h_admin, json={
            "study_code": legacy_sample.study_code,
            "title": "İmplantasyon Test",
            "template_code": "ISO_10993_6_IMP",
            "test_item_name": "Sentetik Kateter",
            "study_director_id": self.sd.id,
        })
        self.assertEqual(r_st.status_code, 201, r_st.text)
        st_json = r_st.json()
        self.assertEqual(st_json["template_code"], "ISO_10993_6_IMP")
        self.assertEqual(st_json["template_version"], UNREADY_CATALOG_VERSION)
        self.assertEqual(st_json["protocol_readiness"]["readiness_status"], "PROTOCOL_NOT_READY")
        study_id = st_json["id"]

        # Raw overview returns 200 with empty forms and PROTOCOL_NOT_READY
        r_ov = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/overview", headers=self.h_sd)
        self.assertEqual(r_ov.status_code, 200, r_ov.text)
        self.assertEqual(r_ov.json()["forms"], [])
        self.assertEqual(r_ov.json()["protocol_readiness"]["readiness_status"], "PROTOCOL_NOT_READY")

        # All generators & approvals blocked with 409 (never IC DOCX)
        for url in (
            f"/api/v1/studies/{study_id}/export-study-plan",
            f"/api/v1/samples/{legacy_sample.id}/study-plan-docx",
            f"/api/v1/studies/{study_id}/raw-verification/draft-report",
        ):
            r = self.client.get(url, headers=self.h_sd)
            self.assertEqual(r.status_code, 409, f"GET {url}: {r.status_code} {r.text}")
            self.assertEqual(r.json()["detail"]["readiness"]["template_code"], "ISO_10993_6_IMP")

        # Unknown template code in POST /studies rejected with 422
        r_bad = self.client.post("/api/v1/studies", headers=self.h_admin, json={
            "study_code": "SYNTH-PR-BAD",
            "title": "Bad",
            "template_code": "UNKNOWN_XYZ",
            "test_item_name": "Item",
            "study_director_id": self.sd.id,
        })
        self.assertEqual(r_bad.status_code, 422, r_bad.text)

    def test_05_simultaneous_ic_and_cyto_studies_never_interfere(self):
        r_ic_s = self.open_coded_sample(**{
            "study_code": "SYNTH-PR-IC-A",
            "glp_type": "GLP",
            "template_code": "ISO_10993_23_IC",
            "requested_analysis": "İntrakütanöz Reaktivite — ISO 10993-23",
            "test_item_name": "IC Jel A",
            "sponsor_name": "Sponsor A",
            "study_director_name": self.sd.full_name,
            "extraction_polar": True,
            "extraction_polar_solvent": "0.9% NaCl",
        })
        r_cy_s = self.open_coded_sample(**{
            "study_code": "SYNTH-PR-CY-B",
            "glp_type": "GLP",
            "template_code": "ISO_10993_5_CYTO",
            "requested_analysis": "In Vitro Sitotoksisite — ISO 10993-5",
            "test_item_name": "Cyto Membran B",
            "sponsor_name": "Sponsor B",
            "study_director_name": self.sd.full_name,
            "extraction_polar": True,
            "extraction_polar_solvent": "MEM + %10 FBS",
        })
        ic_sid = r_ic_s.json()["id"]
        cy_sid = r_cy_s.json()["id"]

        # Plan IC -> Plan CYTO -> Re-check IC
        ic_study_id = self.client.post(f"/api/v1/samples/{ic_sid}/plan", headers=self.h_admin, json={"start_date": "2026-12-10"}).json()["plan"]["study_id"]
        cy_study_id = self.client.post(f"/api/v1/samples/{cy_sid}/plan", headers=self.h_admin, json={"start_date": "2026-12-10"}).json()["plan"]["study_id"]

        # Mismatched template_code on existing study rejected (422)
        r_mismatch = self.client.post("/api/v1/planning/preview-schedule", headers=self.h_admin, json={
            "sample_id": ic_sid,
            "study_id": ic_study_id,
            "template_code": "ISO_10993_5_CYTO",
            "acclimatization_start_date": "2026-12-10",
            "study_director_id": self.sd.id,
        })
        self.assertEqual(r_mismatch.status_code, 422, r_mismatch.text)

        # Both schedules stay strictly isolated
        ic_sched = self.client.get(f"/api/v1/planning/studies/{ic_study_id}/schedule", headers=self.h_admin).json()
        cy_sched = self.client.get(f"/api/v1/planning/studies/{cy_study_id}/schedule", headers=self.h_admin).json()
        self.assertEqual(ic_sched["template"]["code"], "ISO_10993_23_IC")
        self.assertEqual(len(ic_sched["steps"]), 6)
        self.assertTrue(ic_sched["can_approve"])
        self.assertEqual(cy_sched["template"]["code"], "ISO_10993_5_CYTO")
        self.assertEqual(len(cy_sched["steps"]), 1)
        self.assertFalse(cy_sched["can_approve"])

        # IC operational approve (Lab Manager / Admin) + Study Plan DOCX still work cleanly after CYTO created
        self.assertEqual(self.client.post(f"/api/v1/planning/studies/{ic_study_id}/approve", headers=self.h_admin).status_code, 200)
        r_ic_doc = self.client.get(f"/api/v1/studies/{ic_study_id}/export-study-plan", headers=self.h_sd)
        self.assertEqual(r_ic_doc.status_code, 200)
        doc = DocxDocument(io.BytesIO(r_ic_doc.content))
        txt = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("Intracutaneous Reactivity", txt)
        self.assertNotIn("L929", txt)

    def test_06_cross_protocol_raw_verification_calibration_guard_and_auth_before_capability(self):
        # Create IC, CYTO, and unready SENS studies
        ic_s = self.open_coded_sample(**{
            "study_code": "SYNTH-XPROT-IC", "glp_type": "GLP", "template_code": "ISO_10993_23_IC",
            "requested_analysis": "İntrakütanöz Reaktivite", "test_item_name": "Jel", "sponsor_name": "S1",
            "study_director_name": self.sd.full_name, "extraction_polar": True, "extraction_polar_solvent": "Salin",
        }).json()["id"]
        ic_id = self.client.post(f"/api/v1/samples/{ic_s}/plan", headers=self.h_admin, json={"start_date": "2026-12-21"}).json()["plan"]["study_id"]

        cy_s = self.open_coded_sample(**{
            "study_code": "SYNTH-XPROT-CY", "glp_type": "GLP", "template_code": "ISO_10993_5_CYTO",
            "requested_analysis": "In Vitro Sitotoksisite", "test_item_name": "Polimer", "sponsor_name": "S2",
            "study_director_name": self.sd.full_name,
        }).json()["id"]
        cy_id = self.client.post(f"/api/v1/samples/{cy_s}/plan", headers=self.h_admin, json={"start_date": "2026-12-21"}).json()["plan"]["study_id"]

        imp_study = Study(
            study_code="SYNTH-XPROT-IMP", title="İmplantasyon", test_item_name="T",
            template_code="ISO_10993_6_IMP", study_director_id=self.sd.id, status=StudyStatus.DRAFT,
        )
        self.db.add(imp_study)
        self.db.commit()
        self.db.refresh(imp_study)

        # 1. FM084 workspace & manual entry MUST be rejected on CYTO and unready IMP with 409
        for sid, expected_code in ((cy_id, "FORM_NOT_ALLOWED_FOR_PROTOCOL"), (imp_study.id, "PROTOCOL_NOT_READY")):
            r_ws = self.client.get(f"/api/v1/studies/{sid}/raw-verification/workspace?form_code=FM084", headers=self.h_sd)
            self.assertEqual(r_ws.status_code, 409, r_ws.text)
            self.assertEqual(r_ws.json()["detail"]["code"], expected_code)

            r_me = self.client.post(f"/api/v1/studies/{sid}/raw-verification/manual-entries", headers=self.h_sd, json={
                "form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "2500", "unit": "g",
            })
            self.assertEqual(r_me.status_code, 409, r_me.text)

        # 2. FM244 workspace & scan upload MUST be rejected on IC study with 409
        r_ic_fm244 = self.client.get(f"/api/v1/studies/{ic_id}/raw-verification/workspace?form_code=FM244", headers=self.h_sd)
        self.assertEqual(r_ic_fm244.status_code, 409, r_ic_fm244.text)
        self.assertEqual(r_ic_fm244.json()["detail"]["code"], "FORM_NOT_ALLOWED_FOR_PROTOCOL")

        r_ic_scan = self.client.post(
            f"/api/v1/studies/{ic_id}/raw-verification/scan-batches",
            headers=self.h_sd,
            data={"form_code": "FM244"},
            files={"file": ("wrong.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")},
        )
        self.assertEqual(r_ic_scan.status_code, 409, r_ic_scan.text)

        # 3. PUT /planning/calibration MUST block non-PRODUCTION protocol (C4)
        self.db.add(SystemCalibration(
            template_code="ISO_10993_5_CYTO", step_order=1, study_day=0,
            step_name="Legacy Row", category="LAB", start_time="09:00", duration_minutes=60,
        ))
        self.db.commit()
        r_cal_put = self.client.put("/api/v1/planning/calibration", headers=self.h_admin, json={
            "reason": "Yetkisiz taslak kalibrasyon testi",
            "template_code": "ISO_10993_5_CYTO",
            "step_order": 1,
            "start_time": "10:00",
        })
        self.assertEqual(r_cal_put.status_code, 409, r_cal_put.text)

        # 4. Unauthorized user (other SD) MUST get 403 (not 409) on gated report/shared endpoints
        other_sd = User(
            username="prot_other_sd", email="other_sd@example.com", full_name="Other SD",
            hashed_password=get_password_hash("Test1234!"), role=UserRole.STUDY_DIRECTOR, is_active=True,
        )
        self.db.add(other_sd)
        self.db.commit()
        self.db.refresh(other_sd)
        h_other = _auth(other_sd)
        for url, payload in (
            (f"/api/v1/studies/{cy_id}/raw-verification/shared-sources", {"form_code": "FM024", "source_scope": "ROOM", "source_reference": "REF-01"}),
            (f"/api/v1/studies/{cy_id}/raw-verification/draft-approvals", {"customer_approver_name": "Sponsor Name", "customer_approval_ref": "REF-01"}),
            (f"/api/v1/studies/{cy_id}/raw-verification/final-report-approve", {"require_customer_approval": False}),
            (f"/api/v1/studies/{cy_id}/complete", {}),
        ):
            r_unauth = self.client.post(url, headers=h_other, json=payload)
            self.assertEqual(r_unauth.status_code, 403, f"Expected 403 for {url}, got {r_unauth.status_code}: {r_unauth.text}")


if __name__ == "__main__":
    unittest.main()
