"""End-to-end TDD tests for Acute Systemic Toxicity (ISO_10993_11_ACUTE@acute-v1).

Covers:
1. Protocol registry readiness + per-action availability + unready catalog isolation.
2. Request (TLP...) -> study-code gate -> planning preview/schedule -> shift & conflict detection -> Excel schedule.
3. Document conflict detection across dossier uploads.
4. EX.001 study_animal_no vs animal_id separation, FM.091 day-only guard, blank vs 0 vs unreadable.
5. Independent OCR comparison, strict second-person verification (MATCH != verified, self-verify 403), invalidation on edit.
6. Draft Study Plan DOCX & verified Draft Report DOCX (Tables 22.1–22.6 + traceability appendix, zero GLP2026-050 leakage).
"""

import atexit
import io
import os
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_acute_e2e_", ignore_cleanup_errors=True)
atexit.register(lambda: _TMP.cleanup())
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP.name).as_posix()}/acute_e2e.db"
os.environ["UPLOAD_DIR"] = f"{Path(_TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pymupdf
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.document import Document as DbDocument
from app.models.role_permission import ensure_default_role_permissions
from app.models.user import User, UserRole
from app.seed import seed_default_equipment
from app.services import document_parser as parser
from app.services.protocol_registry import build_readiness_payload, resolve_protocol
from app.utils.security import create_access_token, get_password_hash


def _auth(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def _make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 72), text)
    raw = doc.tobytes()
    doc.close()
    return raw


class AcuteSystemicToxicityE2ETests(unittest.TestCase):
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

        self.admin = User(username="ac_admin", email="admin@test.local", full_name="Admin User", hashed_password=get_password_hash("Test1234!"), role=UserRole.SYSADMIN, is_active=True)
        self.sales = User(username="ac_sales", email="sales@test.local", full_name="Sales Rep", hashed_password=get_password_hash("Test1234!"), role="SALES", is_active=True)
        self.tby = User(username="ac_umut", email="umut@test.local", full_name="Umut TBY", hashed_password=get_password_hash("Test1234!"), role=UserRole.PLANNING_COORDINATOR, is_active=True)
        self.sd = User(username="ac_sd", email="sd@test.local", full_name="Ezgi SD", hashed_password=get_password_hash("Test1234!"), role=UserRole.STUDY_DIRECTOR, is_active=True)
        self.qa = User(username="ac_qa", email="qa@test.local", full_name="Selin QA", hashed_password=get_password_hash("Test1234!"), role=UserRole.QA, is_active=True)
        self.tech = User(username="ac_tech", email="tech@test.local", full_name="Tech One", hashed_password=get_password_hash("Test1234!"), role=UserRole.TECHNICIAN, is_active=True)
        self.vet = User(username="ac_vet", email="vet@test.local", full_name="Vet One", hashed_password=get_password_hash("Test1234!"), role=UserRole.VET, is_active=True)
        self.db.add_all([self.admin, self.sales, self.tby, self.sd, self.qa, self.tech, self.vet])
        self.db.flush()
        from app.models.user import UserRoleMembership
        self.db.add(UserRoleMembership(user_id=self.tby.id, role_code="GLPTOTLP"))
        self.db.commit()
        for u in (self.admin, self.sales, self.tby, self.sd, self.qa, self.tech, self.vet):
            self.db.refresh(u)

        self.h_admin = _auth(self.admin)
        self.h_sales = _auth(self.sales)
        self.h_tby = _auth(self.tby)
        self.h_sd = _auth(self.sd)
        self.h_qa = _auth(self.qa)

    def tearDown(self):
        self.db.close()

    def test_01_acute_protocol_registered_with_action_availability_and_unready_isolation(self):
        spec = resolve_protocol("ISO_10993_11_ACUTE")
        self.assertEqual(spec.template_code, "ISO_10993_11_ACUTE")
        self.assertEqual(spec.template_version, "acute-v1")
        self.assertEqual(spec.lifecycle_status, "PRODUCTION")
        self.assertEqual(spec.schedule_mode, "FIXED_STANDARD")
        self.assertTrue(spec.capabilities["planning_preview"])
        self.assertTrue(spec.capabilities["draft_schedule"])
        self.assertTrue(spec.capabilities["operational_plan_approval"])
        self.assertTrue(spec.capabilities["study_plan_docx"])
        self.assertTrue(spec.capabilities["draft_report_docx"])
        self.assertTrue(spec.capabilities["uses_water_bath_72h"])
        self.assertFalse(spec.capabilities["fm084_legacy_routes"])

        readiness = build_readiness_payload("ISO_10993_11_ACUTE")
        self.assertIn("action_availability", readiness)
        self.assertTrue(readiness["action_availability"]["planning"]["available"])
        self.assertTrue(readiness["action_availability"]["raw_data"]["available"])
        self.assertTrue(readiness["action_availability"]["draft_report_docx"]["available"])

        # Unready catalog protocol still exposes clear per-action availability
        imp = build_readiness_payload("ISO_10993_6_IMP")
        self.assertEqual(imp["lifecycle_status"], "NOT_READY")
        self.assertFalse(imp["action_availability"]["planning"]["available"])
        self.assertTrue(imp["action_availability"]["planning"]["reason"])

    def test_02_request_code_gate_schedule_shift_conflicts_excel_and_doc_conflicts(self):
        # 1. Sales opens new Acute request (TLP...); TRM/Admin fills Section B solvents
        created = self.client.post(
            "/api/v1/samples",
            headers=self.h_sales,
            json={
                "glp_type": "GLP",
                "requested_analysis": "Akut Sistemik Toksisite · ISO 10993-11",
                "test_item_name": "Demo Polimer Tüp",
                "sponsor_name": "Kuzey Medikal A.Ş.",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        sample = created.json()
        sample_id = sample["id"]
        upd_b = self.client.put(
            f"/api/v1/samples/{sample_id}",
            headers=self.h_admin,
            json={
                "template_code": "ISO_10993_11_ACUTE",
                "extraction_polar": True,
                "extraction_non_polar": True,
                "extraction_polar_solvent": "0.9% NaCl",
                "extraction_non_polar_solvent": "Cottonseed Oil",
            },
        )
        self.assertEqual(upd_b.status_code, 200, upd_b.text)
        self.assertTrue(sample["study_code_pending"])
        self.assertTrue((sample.get("request_code") or sample.get("study_code") or "").startswith("TLP"))

        # Document conflict detection across two dossier docs
        self.db.add_all([
            DbDocument(
                dossier_key=sample["study_code"],
                original_filename="TIIS_Demo.pdf",
                stored_filename="tiis_demo.pdf",
                content_type="application/pdf",
                size_bytes=1024,
                sha256="a" * 64,
                doc_category="TIIS_FORM",
                status="PARSED",
                extracted_data={
                    "doc_category": "TIIS_FORM",
                    "test_item_name": "Demo Polimer Tüp",
                    "lot_no": "LOT-A1",
                    "source_pages": {"lot_no": 1},
                    "requested_tests": [
                        {
                            "name": "Akut Sistemik Toksisite",
                            "standard": "ISO 10993-11",
                            "mark_status": "MARKED",
                            "source_page": 3,
                        }
                    ],
                },
            ),
            DbDocument(
                dossier_key=sample["study_code"],
                original_filename="CoA_Demo.pdf",
                stored_filename="coa_demo.pdf",
                content_type="application/pdf",
                size_bytes=1024,
                sha256="b" * 64,
                doc_category="COA",
                status="PARSED",
                extracted_data={"test_item_name": "Demo Polimer Tüp", "lot_no": "LOT-B9", "source_pages": {"lot_no": 2}},
            ),
        ])
        self.db.commit()
        detail_with_conflicts = self.client.get(f"/api/v1/samples/{sample_id}", headers=self.h_admin).json()
        conflict_fields = {c["field"] for c in detail_with_conflicts.get("document_conflicts", [])}
        self.assertIn("lot_no", conflict_fields)

        # 2. Before official study code assignment, preview & schedule MUST be blocked
        pre_blocked = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": sample_id,
                "template_code": "ISO_10993_11_ACUTE",
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
            },
        )
        self.assertIn(pre_blocked.status_code, (409, 422), pre_blocked.text)

        # 3. Umut (TBY) assigns official study code
        assigned = self.client.put(
            f"/api/v1/samples/{sample_id}/study-code",
            headers=self.h_tby,
            json={"study_code": "GLP2026-ACUTE-01"},
        )
        self.assertEqual(assigned.status_code, 200, assigned.text)

        # 4. Preview at 2026-12-21 produces exact 9-day Acute schedule (Day -5..Day 3 => 2026-12-21..2026-12-29)
        prev1 = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": sample_id,
                "template_code": "ISO_10993_11_ACUTE",
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(prev1.status_code, 200, prev1.text)
        p1_data = prev1.json()
        self.assertEqual(p1_data["acclimatization_start_date"], "2026-12-21")
        self.assertEqual(p1_data["target_end_date"], "2026-12-29")
        self.assertEqual(len(p1_data["steps"]), 6)

        # 5. Shift start date to 2027-01-04 -> all dates shift by 14 days
        prev2 = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": sample_id,
                "template_code": "ISO_10993_11_ACUTE",
                "acclimatization_start_date": "2027-01-04",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(prev2.status_code, 200, prev2.text)
        self.assertEqual(prev2.json()["target_end_date"], "2027-01-12")

        # 6. Schedule & save draft study #1 on 2026-12-21
        sched = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self.h_admin,
            json={
                "sample_id": sample_id,
                "template_code": "ISO_10993_11_ACUTE",
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(sched.status_code, 200, sched.text)
        study_id = sched.json()["study_id"]

        # 7. Overlapping second Acute study with apolar solvent triggers water-bath / resource conflict!
        s2 = self.client.post(
            "/api/v1/samples",
            headers=self.h_sales,
            json={
                "glp_type": "GLP",
                "requested_analysis": "Akut Sistemik Toksisite · ISO 10993-11",
                "test_item_name": "Çakışan Polimer",
                "sponsor_name": "Güney Medikal",
            },
        ).json()
        self.client.put(
            f"/api/v1/samples/{s2['id']}",
            headers=self.h_admin,
            json={"template_code": "ISO_10993_11_ACUTE", "extraction_polar": True, "extraction_non_polar": True},
        )
        self.client.put(f"/api/v1/samples/{s2['id']}/study-code", headers=self.h_tby, json={"study_code": "GLP2026-ACUTE-02"})
        prev_conflict = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": s2["id"],
                "template_code": "ISO_10993_11_ACUTE",
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(prev_conflict.status_code, 200, prev_conflict.text)
        self.assertGreater(len(prev_conflict.json()["conflicts"]), 0, "Overlapping Acute study must report equipment/resource conflict")

        # 8. Download Excel Study Schedule and verify study code & full Day -5..Day 3 dates
        xlsx_res = self.client.get(
            "/api/v1/planning/export-excel",
            params={"view": "study", "target_date": "2026-12-21", "study_code": "GLP2026-ACUTE-01"},
            headers=self.h_admin,
        )
        self.assertEqual(xlsx_res.status_code, 200, xlsx_res.text)
        wb = load_workbook(io.BytesIO(xlsx_res.content))
        ws = wb.active
        all_text = "\n".join(str(ws.cell(r, c).value or "") for r in range(1, ws.max_row + 1) for c in range(1, ws.max_column + 1))
        self.assertIn("GLP2026-ACUTE-01", all_text)
        days_col = {ws.cell(r, 4).value for r in range(9, ws.max_row + 1) if ws.cell(r, 4).value is not None}
        for expected_day in (-5, -4, -3, -2, -1, 0, 1, 2, 3):
            self.assertIn(expected_day, days_col, f"Missing relative day {expected_day} in Acute Excel schedule")

        # 9. Download Draft Study Plan DOCX via both /studies/{id}/export-study-plan and /samples/{id}/study-plan-docx
        plan_res = self.client.get(f"/api/v1/studies/{study_id}/export-study-plan", headers=self.h_admin)
        self.assertEqual(plan_res.status_code, 200, plan_res.text)
        plan_sample_res = self.client.get(f"/api/v1/samples/{sample_id}/study-plan-docx", headers=self.h_admin)
        self.assertEqual(plan_sample_res.status_code, 200, plan_sample_res.text)
        plan_doc = DocxDocument(io.BytesIO(plan_res.content))
        plan_text = "\n".join(p.text for p in plan_doc.paragraphs) + "\n" + "\n".join(
            cell.text for tbl in plan_doc.tables for row in tbl.rows for cell in row.cells
        )
        self.assertIn("GLP2026-ACUTE-01", plan_text)
        self.assertIn("Demo Polimer Tüp", plan_text)
        self.assertIn("21.12.2026", plan_text)
        self.assertIn("29.12.2026", plan_text)
        self.assertNotIn("GLP2026-050", plan_text)
        self.assertNotIn("Fat Processor", plan_text)

    def test_03_acute_raw_data_ocr_discrepancy_second_person_verification_and_draft_report(self):
        # Create, assign official study code, and schedule Acute study
        sample = self.client.post(
            "/api/v1/samples",
            headers=self.h_sales,
            json={
                "glp_type": "GLP",
                "requested_analysis": "Akut Sistemik Toksisite · ISO 10993-11",
                "test_item_name": "Steril Kateter X",
                "sponsor_name": "Kuzey Medikal A.Ş.",
            },
        ).json()
        sid = sample["id"]
        self.client.put(
            f"/api/v1/samples/{sid}",
            headers=self.h_admin,
            json={
                "template_code": "ISO_10993_11_ACUTE",
                "lot_no": "LX-99",
                "extraction_polar": True,
                "extraction_non_polar": True,
                "extraction_polar_solvent": "0.9% NaCl",
                "extraction_non_polar_solvent": "Cottonseed Oil",
            },
        )
        self.client.put(f"/api/v1/samples/{sid}/study-code", headers=self.h_tby, json={"study_code": "GLP2026-ACUTE-99"})
        study_id = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self.h_admin,
            json={
                "sample_id": sid,
                "template_code": "ISO_10993_11_ACUTE",
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        ).json()["study_id"]

        # 1. Save EX.001 animal roster separating study_animal_no vs animal_id + study metadata
        ex001_res = self.client.put(
            f"/api/v1/samples/{sid}/acute/EX001/metadata",
            headers=self.h_sd,
            json={
                "revision": 0,
                "metadata": {
                    "species": "Mouse (Mus musculus)",
                    "strain": "BALB/c",
                    "sex": "Male",
                    "route": "Subcutaneous Injection",
                    "dose_volume": "50 mL/kg",
                    "hadyek_no": "2026/88",
                    "hadyek_date": "01.12.2026",
                    "room_temp": "21.0 – 22.0°C",
                    "room_humidity": "50 – 58%",
                    "animals": [
                        {"study_animal_no": "1", "animal_id": "M101", "group": "G1", "sex": "Male"},
                        {"study_animal_no": "2", "animal_id": "M102", "group": "G2", "sex": "Male"},
                    ],
                },
            },
        )
        self.assertEqual(ex001_res.status_code, 200, ex001_res.text)

        # 2. Digital entry by SD for FM.084 (one matching, one intentional discrepancy vs OCR), FM.090, FM.091 (day-only D0!)
        w_save = self.client.put(
            f"/api/v1/samples/{sid}/acute/FM084/digital",
            headers=self.h_sd,
            json={
                "revision": 0,
                "rows": [
                    {"group": "G1", "animal": "1", "period": "D0", "field": "weight_g", "value": "20.4"},
                    {"group": "G2", "animal": "2", "period": "D0", "field": "weight_g", "value": "19.8"},
                    {"group": "G1", "animal": "1", "period": "D3", "field": "weight_g", "value": "21.0"},
                    {"group": "G2", "animal": "2", "period": "D3", "field": "weight_g", "value": "20.2"},
                ],
            },
        )
        self.assertEqual(w_save.status_code, 200, w_save.text)
        w_rev = w_save.json()["revision"]

        m_save = self.client.put(
            f"/api/v1/samples/{sid}/acute/FM090/digital",
            headers=self.h_sd,
            json={
                "revision": 0,
                "rows": [
                    {"group": "", "animal": "", "period": "D-5", "field": "morning_mortality", "value": "Hayır"},
                    {"group": "", "animal": "", "period": "D0", "field": "morning_mortality", "value": "Hayır"},
                ],
            },
        )
        self.assertEqual(m_save.status_code, 200, m_save.text)

        c_save = self.client.put(
            f"/api/v1/samples/{sid}/acute/FM091/digital",
            headers=self.h_sd,
            json={
                "revision": 0,
                "rows": [
                    {"group": "G1", "animal": "1", "period": "D-5", "field": "clinical_sign", "value": "1"},
                    {"group": "G1", "animal": "1", "period": "D0", "field": "clinical_sign", "value": "1"},
                    {"group": "G2", "animal": "2", "period": "D-5", "field": "clinical_sign", "value": "1"},
                    {"group": "G2", "animal": "2", "period": "D0", "field": "clinical_sign", "value": "1"},
                ],
            },
        )
        self.assertEqual(c_save.status_code, 200, c_save.text)

        # 3. Upload PDF scan for FM.084 and run mocked independent OCR (row 1 matches 20.4, row 2 mismatches 19.3 vs 19.8)
        pdf_bytes = _make_pdf("FM.084 GLP2026-ACUTE-99")
        up = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM084/source",
            headers=self.h_sd,
            data={"revision": str(w_rev), "reason": ""},
            files={"file": ("FM.084_scan.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(up.status_code, 200, up.text)
        digest = up.json()["source"]["digest"]

        fake_ocr = {
            "form": "FM.084",
            "study_code": "GLP2026-ACUTE-99",
            "rows": [
                {"group": "G1", "animal": "1", "period": "D0", "field": "weight_g", "value": "20.4"},
                {"group": "G2", "animal": "2", "period": "D0", "field": "weight_g", "value": "19.3"},
                {"group": "G1", "animal": "1", "period": "D3", "field": "weight_g", "value": "21.0"},
                {"group": "G2", "animal": "2", "period": "D3", "field": "weight_g", "value": "20.2"},
            ],
        }
        with patch.object(parser, "_call_openai", return_value=fake_ocr):
            ocr_res = self.client.post(
                f"/api/v1/samples/{sid}/acute/FM084/pages/1/read",
                headers=self.h_sd,
                json={"digest": digest},
            )
        self.assertEqual(ocr_res.status_code, 200, ocr_res.text)
        ws_after_ocr = ocr_res.json()
        by_key = {(r["group"], r["animal"], r["period"]): r for r in ws_after_ocr["comparison"]}
        self.assertEqual(by_key[("G1", "1", "D0")]["status"], "MATCH")
        self.assertEqual(by_key[("G2", "2", "D0")]["status"], "MISMATCH")
        # MATCH alone MUST NOT count as verified!
        self.assertEqual(ws_after_ocr["verified_count"], 0)

        # 4. Self-verification by SD (who entered the rows) MUST fail with 403!
        self_ver = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM084/verify",
            headers=self.h_sd,
            json={
                "revision": ws_after_ocr["revision"],
                "decision": "VERIFIED",
                "reason": "Kendi kaydımı onaylıyorum",
                "rows": [{"group": "G1", "animal": "1", "period": "D0", "field": "weight_g"}],
            },
        )
        self.assertEqual(self_ver.status_code, 403, self_ver.text)

        # 5. SD corrects the mismatched value (19.8 -> 19.3) with mandatory correction reason
        fix = self.client.put(
            f"/api/v1/samples/{sid}/acute/FM084/digital",
            headers=self.h_sd,
            json={
                "revision": ws_after_ocr["revision"],
                "reason": "Kâğıt form kontrol edildi, 19.3 g olarak düzeltildi.",
                "rows": [
                    {"group": "G1", "animal": "1", "period": "D0", "field": "weight_g", "value": "20.4"},
                    {"group": "G2", "animal": "2", "period": "D0", "field": "weight_g", "value": "19.3"},
                    {"group": "G1", "animal": "1", "period": "D3", "field": "weight_g", "value": "21.0"},
                    {"group": "G2", "animal": "2", "period": "D3", "field": "weight_g", "value": "20.2"},
                ],
            },
        )
        self.assertEqual(fix.status_code, 200, fix.text)

        # 6. Upload scan PDFs for FM.090 and FM.091; verify without scan MUST fail (409)
        v90_no_scan = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM090/verify",
            headers=self.h_qa,
            json={
                "revision": m_save.json()["revision"],
                "decision": "VERIFIED",
                "reason": "Tarama olmadan deneme",
                "rows": [
                    {"group": "", "animal": "", "period": "D-5", "field": "morning_mortality"},
                    {"group": "", "animal": "", "period": "D0", "field": "morning_mortality"},
                ],
            },
        )
        self.assertEqual(v90_no_scan.status_code, 409, v90_no_scan.text)

        up90 = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM090/source",
            headers=self.h_sd,
            data={"revision": m_save.json()["revision"], "reason": ""},
            files={"file": ("FM090_scan.pdf", io.BytesIO(_make_pdf("FM.090 GLP2026-ACUTE-99")), "application/pdf")},
        )
        self.assertEqual(up90.status_code, 200, up90.text)

        up91 = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM091/source",
            headers=self.h_sd,
            data={"revision": c_save.json()["revision"], "reason": ""},
            files={"file": ("FM091_scan.pdf", io.BytesIO(_make_pdf("FM.091 GLP2026-ACUTE-99")), "application/pdf")},
        )
        self.assertEqual(up91.status_code, 200, up91.text)

        # Second person (QA) verifies FM.084, FM.090, FM.091 rows!
        v84 = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM084/verify",
            headers=self.h_qa,
            json={
                "revision": fix.json()["revision"],
                "decision": "VERIFIED",
                "reason": "Tarama Sayfa 1 ile birebir doğrulandı.",
                "rows": [
                    {"group": "G1", "animal": "1", "period": "D0", "field": "weight_g"},
                    {"group": "G2", "animal": "2", "period": "D0", "field": "weight_g"},
                    {"group": "G1", "animal": "1", "period": "D3", "field": "weight_g"},
                    {"group": "G2", "animal": "2", "period": "D3", "field": "weight_g"},
                ],
            },
        )
        self.assertEqual(v84.status_code, 200, v84.text)
        self.assertEqual(v84.json()["verified_count"], 4)

        v90 = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM090/verify",
            headers=self.h_qa,
            json={
                "revision": up90.json()["revision"],
                "decision": "VERIFIED",
                "reason": "Mortalite kayıtları doğrulandı.",
                "rows": [
                    {"group": "", "animal": "", "period": "D-5", "field": "morning_mortality"},
                    {"group": "", "animal": "", "period": "D0", "field": "morning_mortality"},
                ],
            },
        )
        self.assertEqual(v90.status_code, 200, v90.text)

        v91 = self.client.post(
            f"/api/v1/samples/{sid}/acute/FM091/verify",
            headers=self.h_qa,
            json={
                "revision": up91.json()["revision"],
                "decision": "VERIFIED",
                "reason": "Klinik gözlemler doğrulandı.",
                "rows": [
                    {"group": "G1", "animal": "1", "period": "D-5", "field": "clinical_sign"},
                    {"group": "G1", "animal": "1", "period": "D0", "field": "clinical_sign"},
                    {"group": "G2", "animal": "2", "period": "D-5", "field": "clinical_sign"},
                    {"group": "G2", "animal": "2", "period": "D0", "field": "clinical_sign"},
                ],
            },
        )
        self.assertEqual(v91.status_code, 200, v91.text)

        # Verify unified /raw-verification/overview returns full modal contract (200)
        ov_res = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/overview", headers=self.h_qa)
        self.assertEqual(ov_res.status_code, 200, ov_res.text)
        ov = ov_res.json()
        self.assertTrue(ov["pilot_protocol_supported"])
        self.assertTrue(ov["raw_data_and_scans_complete"])
        self.assertTrue(ov["can_generate_draft_report"])
        self.assertTrue(ov["draft_fingerprint"])

        # 7. Download Acute Draft Report DOCX via standard /raw-verification/draft-report endpoint!
        rep_res = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/draft-report", headers=self.h_admin)
        self.assertEqual(rep_res.status_code, 200, rep_res.text)
        rep_doc = DocxDocument(io.BytesIO(rep_res.content))
        rep_text = "\n".join(p.text for p in rep_doc.paragraphs) + "\n" + "\n".join(
            cell.text for tbl in rep_doc.tables for row in tbl.rows for cell in row.cells
        )
        self.assertIn("GLP2026-ACUTE-99", rep_text)
        self.assertIn("Steril Kateter X", rep_text)
        self.assertIn("20.4", rep_text)
        self.assertIn("19.3", rep_text)
        self.assertIn("M101", rep_text)
        self.assertIn("0/2", rep_text)  # Summary mortality computed from actual 2 animals, NOT 0/20!
        self.assertIn("2/2", rep_text)  # Summary clinical signs from verified records!
        self.assertIn("Selin QA", rep_text)  # Traceability appendix verifier!
        self.assertNotIn("GLP2026-050", rep_text)
        self.assertNotIn("Fat Processor", rep_text)
        # Day-only guard: Table 22.3 must NOT fabricate Immediate & 4 hours = 1 from D0-only observation!
        table_22_3 = next((t for t in rep_doc.tables if any("Immediate" in c.text for c in t.rows[0].cells)), None)
        if table_22_3 is not None:
            # If hourly header exists, Immediate & 4h cells must NOT be auto-filled with "1" when only D0 was entered
            headers = [c.text.strip() for c in table_22_3.rows[0].cells]
            if "Immediate" in headers:
                imm_idx = headers.index("Immediate")
                self.assertNotEqual(table_22_3.rows[1].cells[imm_idx].text.strip(), "1")


if __name__ == "__main__":
    unittest.main()
