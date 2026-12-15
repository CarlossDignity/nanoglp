"""End-to-end TDD suite for Sensitization — GPMT (ISO_10993_10_SENS).

Covers:
1. Protocol registry readiness & per-action availability for ISO_10993_10_SENS.
2. Sample request (TLP...) -> blocked planning before official code -> Umut assigns code
   -> 31-day GPMT schedule (Day -7..Day 24, 3 separate 72h extractions) -> start-date shift
   -> multi-window water-bath conflict detection -> Excel schedule export (Day -7..Day 24)
   -> Draft Study Plan DOCX without GLP2026-023 reference leakage.
3. Full raw data flow across FM.092 Challenge (Tables 9-10), FM.092 Induction (Tables 6-8),
   conditional SDS & 2nd Challenge (closed by default, open only when enabled),
   FM.091 Clinical (Tables 1, 3, 4), FM.090 Mortality (Table 2), FM.084 Body Weight (Table 5),
   EX.001 animal identity vs study number, FM.225 3-phase extraction.
4. Independent OCR match + intentional discrepancy -> correction with reason ->
   strict second-person verification (MATCH != verified, self-verify 403, QA verifies) ->
   Draft Report DOCX containing verified Tables 1-10, SD scientific review notice,
   source traceability appendix, and zero GLP2026-023 leakage.
"""

import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
from docx import Document as DocxDocument
from openpyxl import load_workbook

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_sens_e2e_", ignore_cleanup_errors=True)
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP.name).as_posix()}/sens_e2e.db"
os.environ["UPLOAD_DIR"] = f"{Path(_TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.role_permission import ensure_default_role_permissions
from app.models.user import User, UserRole
from app.seed import seed_default_equipment
from app.services.protocol_registry import (
    SENSITIZATION_CODE,
    build_readiness_payload,
    resolve_protocol,
)
from app.utils.security import create_access_token, get_password_hash


def _auth(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def _make_pdf(text: str) -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((60, 72), text, fontsize=11)
        return pdf.tobytes()


class SensitizationGpmtE2ETests(unittest.TestCase):
    def setUp(self):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        self.db = SessionLocal()
        ensure_default_role_permissions(self.db)
        seed_default_equipment(self.db)

        def mk(username: str, full_name: str, role: str):
            u = User(
                username=username,
                full_name=full_name,
                email=f"{username}@nanolab.local",
                hashed_password=get_password_hash("Test1234!"),
                role=role,
                is_active=True,
            )
            self.db.add(u)
            self.db.flush()
            return u

        self.admin = mk("admin_s", "Sistem Yöneticisi", UserRole.SYSADMIN.value)
        self.sales = mk("ilknur_s", "İlknur Satış", "SALES")
        self.tby = mk("umut_s", "Umut TBY", UserRole.PLANNING_COORDINATOR.value)
        from app.models.user import UserRoleMembership
        self.db.add(UserRoleMembership(user_id=self.tby.id, role_code="GLPTOTLP"))
        self.sd = mk("ezgi_s", "Ezgi ÇY", UserRole.STUDY_DIRECTOR.value)
        self.qa = mk("selin_s", "Selin QA", UserRole.QA.value)
        self.tech = mk("tech_s", "İn Vivo Teknisyen", UserRole.TECHNICIAN.value)
        self.vet = mk("vet_s", "Veteriner Hekim", UserRole.VET.value)
        self.db.commit()

        self.h_admin = _auth(self.admin)
        self.h_sales = _auth(self.sales)
        self.h_tby = _auth(self.tby)
        self.h_sd = _auth(self.sd)
        self.h_qa = _auth(self.qa)
        self.client = TestClient(app)

    def tearDown(self):
        self.db.close()

    def test_01_sensitization_protocol_registered_and_available(self):
        spec = resolve_protocol(SENSITIZATION_CODE)
        self.assertEqual(spec.template_code, SENSITIZATION_CODE)
        self.assertEqual(spec.template_version, "sens-gpmt-v1")
        self.assertEqual(spec.lifecycle_status, "PRODUCTION")
        self.assertEqual(spec.schedule_mode, "FIXED_STANDARD")
        self.assertEqual(spec.study_plan_builder_key, "SENS_STUDY_PLAN_DOCX")
        self.assertEqual(spec.draft_report_builder_key, "SENS_DRAFT_REPORT_DOCX")
        self.assertFalse(spec.capabilities["fm084_legacy_routes"])

        readiness = build_readiness_payload(SENSITIZATION_CODE)
        self.assertTrue(readiness["action_availability"]["planning"]["available"])
        self.assertTrue(readiness["action_availability"]["raw_data"]["available"])
        self.assertTrue(readiness["action_availability"]["study_plan_docx"]["available"])
        self.assertTrue(readiness["action_availability"]["draft_report_docx"]["available"])

    def test_02_code_gate_31day_schedule_shift_3_extractions_conflict_excel_and_plan(self):
        # 1. Sales opens Sensitization request
        created = self.client.post(
            "/api/v1/samples",
            headers=self.h_sales,
            json={
                "glp_type": "GLP",
                "requested_analysis": "Sensitizasyon Testi · ISO 10993-10",
                "test_item_name": "Demo Silikon İmplant Örtüsü",
                "sponsor_name": "Ege Biyomedikal A.Ş.",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        sample = created.json()
        sid = sample["id"]
        self.assertTrue(sample["study_code_pending"])
        self.assertTrue((sample.get("request_code") or sample.get("study_code") or "").startswith("TLP"))

        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=self.h_admin,
                json={
                    "template_code": SENSITIZATION_CODE,
                    "extraction_polar": True,
                    "extraction_non_polar": True,
                    "extraction_polar_solvent": "0.9% NaCl",
                    "extraction_non_polar_solvent": "Sesame Oil",
                },
            ).status_code,
            200,
        )

        # 2. Planning preview blocked before official code
        blocked = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": sid,
                "template_code": SENSITIZATION_CODE,
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
            },
        )
        self.assertIn(blocked.status_code, (409, 422), blocked.text)

        # 3. Umut assigns official code
        assign = self.client.put(
            f"/api/v1/samples/{sid}/study-code",
            headers=self.h_tby,
            json={"study_code": "GLP2026-SENS-01"},
        )
        self.assertEqual(assign.status_code, 200, assign.text)

        # 4. Preview at 2026-12-21 -> 31-day GPMT schedule (Day -7..Day 24 => 2026-12-21..2027-01-21)
        prev1 = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": sid,
                "template_code": SENSITIZATION_CODE,
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(prev1.status_code, 200, prev1.text)
        p1 = prev1.json()
        self.assertEqual(p1["acclimatization_start_date"], "2026-12-21")
        self.assertEqual(p1["target_end_date"], "2027-01-21")
        self.assertEqual(len(p1["steps"]), 13)
        ext_steps = [st for st in p1["steps"] if "ekstraksiyon" in st["step_name"].lower()]
        self.assertEqual(len(ext_steps), 3, "GPMT must schedule 3 separate 72h extraction phases")

        # 5. Shift start date by +7 days -> end date shifts to 2027-01-28
        prev2 = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": sid,
                "template_code": SENSITIZATION_CODE,
                "acclimatization_start_date": "2026-12-28",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(prev2.status_code, 200, prev2.text)
        self.assertEqual(prev2.json()["target_end_date"], "2027-01-28")

        # 6. Save schedule for study #1 on 2026-12-21
        sched = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self.h_admin,
            json={
                "sample_id": sid,
                "template_code": SENSITIZATION_CODE,
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(sched.status_code, 200, sched.text)
        study_id = sched.json()["study_id"]

        # 7. Second Sensitization study overlapping Extraction #2 (start 2026-12-28 -> Ext #1 hits Study #1 Ext #2!)
        s2 = self.client.post(
            "/api/v1/samples",
            headers=self.h_sales,
            json={
                "glp_type": "GLP",
                "requested_analysis": "Sensitizasyon Testi · ISO 10993-10",
                "test_item_name": "Çakışan Silikon",
                "sponsor_name": "Marmara Medikal",
            },
        ).json()
        self.client.put(
            f"/api/v1/samples/{s2['id']}",
            headers=self.h_admin,
            json={"template_code": SENSITIZATION_CODE, "extraction_polar": True, "extraction_non_polar": True},
        )
        self.client.put(f"/api/v1/samples/{s2['id']}/study-code", headers=self.h_tby, json={"study_code": "GLP2026-SENS-02"})
        prev_conf = self.client.post(
            "/api/v1/planning/preview-schedule",
            headers=self.h_admin,
            json={
                "sample_id": s2["id"],
                "template_code": SENSITIZATION_CODE,
                "acclimatization_start_date": "2026-12-28",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(prev_conf.status_code, 200, prev_conf.text)
        self.assertGreater(len(prev_conf.json()["conflicts"]), 0, "Overlapping multi-extraction GPMT must report conflict")

        # 8. Download Excel Study Schedule and verify official code + relative days Day -7..Day 24
        xlsx_res = self.client.get(
            "/api/v1/planning/export-excel",
            params={"view": "study", "target_date": "2026-12-21", "study_code": "GLP2026-SENS-01"},
            headers=self.h_admin,
        )
        self.assertEqual(xlsx_res.status_code, 200, xlsx_res.text)
        wb = load_workbook(io.BytesIO(xlsx_res.content))
        ws = wb.active
        all_text = "\n".join(str(ws.cell(r, c).value or "") for r in range(1, ws.max_row + 1) for c in range(1, ws.max_column + 1))
        self.assertIn("GLP2026-SENS-01", all_text)
        days_col = {ws.cell(r, 4).value for r in range(9, ws.max_row + 1) if ws.cell(r, 4).value is not None}
        for d_rel in (-7, -3, 0, 1, 2, 4, 7, 9, 10, 18, 21, 23, 24):
            self.assertIn(d_rel, days_col, f"Missing GPMT relative day {d_rel} in Excel schedule")

        # 9. Download Draft Study Plan DOCX & verify zero GLP2026-023 leakage
        plan_res = self.client.get(f"/api/v1/studies/{study_id}/export-study-plan", headers=self.h_admin)
        self.assertEqual(plan_res.status_code, 200, plan_res.text)
        plan_doc = DocxDocument(io.BytesIO(plan_res.content))
        plan_text = "\n".join(p.text for p in plan_doc.paragraphs) + "\n" + "\n".join(
            cell.text for tbl in plan_doc.tables for row in tbl.rows for cell in row.cells
        )
        self.assertIn("GLP2026-SENS-01", plan_text)
        self.assertIn("Demo Silikon İmplant Örtüsü", plan_text)
        self.assertIn("21.12.2026", plan_text)
        self.assertIn("21.01.2027", plan_text)
        self.assertNotIn("GLP2026-023", plan_text)
        self.assertNotIn("Merken", plan_text)

    def test_03_full_sensitization_raw_data_ocr_discrepancy_verify_and_tables_1_to_10_docx(self):
        # Create, assign code, schedule, and approve Sensitization study
        sample = self.client.post(
            "/api/v1/samples",
            headers=self.h_sales,
            json={
                "glp_type": "GLP",
                "requested_analysis": "Sensitizasyon Testi · ISO 10993-10",
                "test_item_name": "Hidrojel Yara Örtüsü Z",
                "sponsor_name": "Ege Biyomedikal A.Ş.",
            },
        ).json()
        sid = sample["id"]
        self.client.put(
            f"/api/v1/samples/{sid}",
            headers=self.h_admin,
            json={
                "template_code": SENSITIZATION_CODE,
                "lot_no": "HZ-2026-7",
                "extraction_polar": True,
                "extraction_non_polar": True,
                "extraction_polar_solvent": "0.9% NaCl",
                "extraction_non_polar_solvent": "Sesame Oil",
            },
        )
        self.client.put(f"/api/v1/samples/{sid}/study-code", headers=self.h_tby, json={"study_code": "GLP2026-SENS-99"})
        sched = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self.h_admin,
            json={
                "sample_id": sid,
                "template_code": SENSITIZATION_CODE,
                "acclimatization_start_date": "2026-12-21",
                "study_director_id": self.sd.id,
                "extraction_polar": True,
                "extraction_non_polar": True,
            },
        )
        self.assertEqual(sched.status_code, 200, sched.text)
        study_id = sched.json()["study_id"]
        self.assertEqual(self.client.post(f"/api/v1/planning/studies/{study_id}/approve", headers=self.h_admin).status_code, 200)

        # Conditional 2nd Challenge MUST be closed by default
        rech_blocked = self.client.put(
            f"/api/v1/samples/{sid}/sensitization/FM092_RECH/digital",
            headers=self.h_sd,
            json={
                "revision": 0,
                "rows": [{"group": "G1", "animal": "1", "period": "RECH_24H", "field": "lf_score", "value": "0"}],
            },
        )
        self.assertEqual(rech_blocked.status_code, 409, "2nd Challenge must be blocked unless enabled for this study")

        # 1. Save EX.001 animal roster (4 animals covering G1, G2, G3, G4) & FM.225 3-phase extraction
        ex_res = self.client.put(
            f"/api/v1/samples/{sid}/sensitization/EX001/metadata",
            headers=self.h_sd,
            json={
                "revision": 0,
                "metadata": {
                    "species": "Guinea Pig (Dunkin Hartley)",
                    "sds_pretreatment_enabled": False,
                    "rechallenge_enabled": False,
                    "animals": [
                        {"study_animal_no": "1", "animal_id": "GP-101", "group": "G1", "sex": "M"},
                        {"study_animal_no": "11", "animal_id": "GP-111", "group": "G2", "sex": "M"},
                        {"study_animal_no": "16", "animal_id": "GP-116", "group": "G3", "sex": "M"},
                        {"study_animal_no": "26", "animal_id": "GP-126", "group": "G4", "sex": "M"},
                    ],
                },
            },
        )
        self.assertEqual(ex_res.status_code, 200, ex_res.text)

        fm225_res = self.client.put(
            f"/api/v1/samples/{sid}/sensitization/FM225/metadata",
            headers=self.h_sd,
            json={
                "revision": 0,
                "metadata": {
                    "intradermal_extraction": "3 cm2/mL, 50C, 72h, Clear",
                    "topical_extraction": "3 cm2/mL, 50C, 72h, Clear",
                    "challenge_extraction": "3 cm2/mL, 50C, 72h, Clear",
                },
            },
        )
        self.assertEqual(fm225_res.status_code, 200, fm225_res.text)

        # 2. FM.092 Challenge (Tables 9 & 10): digital entry with intentional discrepancy on animal 16 rf48
        ch_save = self.client.put(
            f"/api/v1/samples/{sid}/fm092/digital",
            headers=self.h_sd,
            json={
                "revision": 0,
                "rows": [
                    {"animal": 1, "group": "G1", "lf24": 0, "rf24": 0, "lf48": 0, "rf48": 0},
                    {"animal": 11, "group": "G2", "lf24": 0, "rf24": 0, "lf48": 0, "rf48": 0},
                    {"animal": 16, "group": "G3", "lf24": 1, "rf24": 0, "lf48": 1, "rf48": 0},  # intentional diff on lf48: 1 vs OCR 0
                    {"animal": 26, "group": "G4", "lf24": 0, "rf24": 0, "lf48": 0, "rf48": 0},
                ],
            },
        )
        self.assertEqual(ch_save.status_code, 200, ch_save.text)

        pdf_92 = _make_pdf("FM.092 GPMT SKORLAMA TABLOSU GLP2026-SENS-99")
        up92 = self.client.post(
            f"/api/v1/samples/{sid}/fm092/source",
            headers=self.h_sd,
            data={"revision": 0, "reason": ""},
            files={"file": ("FM092_Challenge.pdf", io.BytesIO(pdf_92), "application/pdf")},
        )
        self.assertEqual(up92.status_code, 200, up92.text)
        digest92 = up92.json()["source_digest"]

        ocr_92 = {
            "form": "FM.092",
            "study_code": "GLP2026-SENS-99",
            "group": "G3",
            "rows": [{"animal": 16, "lf24": 1, "rf24": 0, "lf48": 0, "rf48": 0}],
        }
        with patch("app.services.fm092.parser._call_openai", return_value=ocr_92):
            rd92 = self.client.post(
                f"/api/v1/samples/{sid}/fm092/pages/1/read",
                headers=self.h_sd,
                params={"digest": digest92},
            )
        self.assertEqual(rd92.status_code, 200, rd92.text)
        ws92 = rd92.json()["workspace"]
        comp16 = next(r for r in ws92["comparison"] if r["animal"] == 16)
        self.assertEqual(comp16["fields"]["lf24"]["status"], "MATCH")
        self.assertEqual(comp16["fields"]["lf48"]["status"], "MISMATCH")
        self.assertEqual(ws92["verified_count"], 0, "OCR MATCH alone must NOT count as human verified")

        # Self-verification by SD MUST fail with 403
        self_v = self.client.post(
            f"/api/v1/samples/{sid}/fm092/verify",
            headers=self.h_sd,
            json={
                "revision": ws92["digital"]["revision"],
                "decision": "VERIFIED",
                "reason": "Kendi kaydım",
                "animals": [1, 11, 16, 26],
            },
        )
        self.assertEqual(self_v.status_code, 403, self_v.text)

        # Correct animal 16 lf48 with justification
        fix92 = self.client.put(
            f"/api/v1/samples/{sid}/fm092/digital",
            headers=self.h_sd,
            json={
                "revision": ws92["digital"]["revision"],
                "reason": "Kâğıt FM.092 Sayfa 1 kontrol edildi; 48s LF skoru 0 olarak düzeltildi.",
                "rows": [
                    {"animal": 1, "group": "G1", "lf24": 0, "rf24": 0, "lf48": 0, "rf48": 0},
                    {"animal": 11, "group": "G2", "lf24": 0, "rf24": 0, "lf48": 0, "rf48": 0},
                    {"animal": 16, "group": "G3", "lf24": 1, "rf24": 0, "lf48": 0, "rf48": 0},
                    {"animal": 26, "group": "G4", "lf24": 0, "rf24": 0, "lf48": 0, "rf48": 0},
                ],
            },
        )
        self.assertEqual(fix92.status_code, 200, fix92.text)

        # Draft report MUST still be blocked before QA verification of all required forms
        rep_blocked = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/draft-report", headers=self.h_admin)
        self.assertEqual(rep_blocked.status_code, 409, rep_blocked.text)

        # QA verifies FM.092 Challenge rows
        v92 = self.client.post(
            f"/api/v1/samples/{sid}/fm092/verify",
            headers=self.h_qa,
            json={
                "revision": fix92.json()["digital"]["revision"],
                "decision": "VERIFIED",
                "reason": "FM.092 challenge skorları kaynak taramayla doğrulandı.",
                "animals": [1, 11, 16, 26],
            },
        )
        self.assertEqual(v92.status_code, 200, v92.text)
        self.assertEqual(v92.json()["verified_count"], 4)

        # 3. FM.092_IND (Intradermal Table 6 + Topical Induction Tables 7-8)
        ind_rows = [
            {"group": "G1", "animal": "1", "period": "ID_24H_S1", "field": "lsr_e", "value": "1"},
            {"group": "G1", "animal": "1", "period": "ID_24H_S1", "field": "lsr_o", "value": "0"},
            {"group": "G1", "animal": "1", "period": "ID_24H_S1", "field": "rsr_e", "value": "1"},
            {"group": "G1", "animal": "1", "period": "ID_24H_S1", "field": "rsr_o", "value": "0"},
            {"group": "G1", "animal": "1", "period": "ID_48H_S1", "field": "lsr_e", "value": "1"},
            {"group": "G1", "animal": "1", "period": "ID_48H_S1", "field": "lsr_o", "value": "0"},
            {"group": "G1", "animal": "1", "period": "TOP_1H", "field": "erythema", "value": "0"},
            {"group": "G1", "animal": "1", "period": "TOP_1H", "field": "oedema", "value": "0"},
            {"group": "G1", "animal": "1", "period": "TOP_24H", "field": "erythema", "value": "0"},
            {"group": "G1", "animal": "1", "period": "TOP_24H", "field": "oedema", "value": "0"},
            {"group": "G3", "animal": "16", "period": "TOP_1H", "field": "erythema", "value": "1"},
            {"group": "G3", "animal": "16", "period": "TOP_24H", "field": "erythema", "value": "0"},
        ]
        ind_save = self.client.put(
            f"/api/v1/samples/{sid}/sensitization/FM092_IND/digital",
            headers=self.h_sd,
            json={"revision": 0, "rows": ind_rows},
        )
        self.assertEqual(ind_save.status_code, 200, ind_save.text)
        # Verify without uploaded scan PDF MUST fail (409)
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{sid}/sensitization/FM092_IND/verify",
                headers=self.h_qa,
                json={
                    "revision": ind_save.json()["revision"],
                    "decision": "VERIFIED",
                    "reason": "Tarama yok denemesi",
                    "rows": [{k: r[k] for k in ("group", "animal", "period", "field")} for r in ind_rows],
                },
            ).status_code,
            409,
        )
        up_ind = self.client.post(
            f"/api/v1/samples/{sid}/sensitization/FM092_IND/source",
            headers=self.h_sd,
            data={"revision": ind_save.json()["revision"], "reason": ""},
            files={"file": ("FM092_Induction.pdf", io.BytesIO(_make_pdf("FM.092 Induction GLP2026-SENS-99")), "application/pdf")},
        )
        self.assertEqual(up_ind.status_code, 200, up_ind.text)
        v_ind = self.client.post(
            f"/api/v1/samples/{sid}/sensitization/FM092_IND/verify",
            headers=self.h_qa,
            json={
                "revision": up_ind.json()["revision"],
                "decision": "VERIFIED",
                "reason": "İndüksiyon skorları doğrulandı.",
                "rows": [{k: r[k] for k in ("group", "animal", "period", "field")} for r in ind_rows],
            },
        )
        self.assertEqual(v_ind.status_code, 200, v_ind.text)

        # 4. FM.091 Clinical Signs (Tables 1, 3, 4)
        clin_rows = [
            {"group": "G1", "animal": "1", "period": "D-7", "field": "clinical_sign", "value": "1"},
            {"group": "G1", "animal": "1", "period": "D0", "field": "clinical_sign", "value": "1"},
            {"group": "G1", "animal": "1", "period": "D24", "field": "clinical_sign", "value": "1"},
            {"group": "G3", "animal": "16", "period": "D0", "field": "clinical_sign", "value": "1"},
            {"group": "G3", "animal": "16", "period": "D24", "field": "clinical_sign", "value": "1"},
        ]
        c_save = self.client.put(
            f"/api/v1/samples/{sid}/sensitization/FM091/digital",
            headers=self.h_sd,
            json={"revision": 0, "rows": clin_rows},
        )
        self.assertEqual(c_save.status_code, 200, c_save.text)
        up_clin = self.client.post(
            f"/api/v1/samples/{sid}/sensitization/FM091/source",
            headers=self.h_sd,
            data={"revision": c_save.json()["revision"], "reason": ""},
            files={"file": ("FM091_Sens.pdf", io.BytesIO(_make_pdf("FM.091 GLP2026-SENS-99")), "application/pdf")},
        )
        self.assertEqual(up_clin.status_code, 200, up_clin.text)
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{sid}/sensitization/FM091/verify",
                headers=self.h_qa,
                json={
                    "revision": up_clin.json()["revision"],
                    "decision": "VERIFIED",
                    "reason": "Klinik gözlemler doğrulandı.",
                    "rows": [{k: r[k] for k in ("group", "animal", "period", "field")} for r in clin_rows],
                },
            ).status_code,
            200,
        )

        # 5. FM.090 Mortality (Table 2)
        mort_rows = [
            {"group": "", "animal": "", "period": "D-7", "field": "morning_mortality", "value": "H"},
            {"group": "", "animal": "", "period": "D0", "field": "morning_mortality", "value": "H"},
            {"group": "", "animal": "", "period": "D24", "field": "morning_mortality", "value": "H"},
        ]
        m_save = self.client.put(
            f"/api/v1/samples/{sid}/sensitization/FM090/digital",
            headers=self.h_sd,
            json={"revision": 0, "rows": mort_rows},
        )
        self.assertEqual(m_save.status_code, 200, m_save.text)
        up_mort = self.client.post(
            f"/api/v1/samples/{sid}/sensitization/FM090/source",
            headers=self.h_sd,
            data={"revision": m_save.json()["revision"], "reason": ""},
            files={"file": ("FM090_Sens.pdf", io.BytesIO(_make_pdf("FM.090 GLP2026-SENS-99")), "application/pdf")},
        )
        self.assertEqual(up_mort.status_code, 200, up_mort.text)
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{sid}/sensitization/FM090/verify",
                headers=self.h_qa,
                json={
                    "revision": up_mort.json()["revision"],
                    "decision": "VERIFIED",
                    "reason": "Mortalite kayıtları doğrulandı.",
                    "rows": [{k: r[k] for k in ("group", "animal", "period", "field")} for r in mort_rows],
                },
            ).status_code,
            200,
        )

        # 6. FM.084 Body Weights (Table 5)
        wt_rows = [
            {"group": "G1", "animal": "1", "period": "D0", "field": "weight_g", "value": "412.5"},
            {"group": "G1", "animal": "1", "period": "D24", "field": "weight_g", "value": "528.4"},
            {"group": "G3", "animal": "16", "period": "D0", "field": "weight_g", "value": "405.0"},
            {"group": "G3", "animal": "16", "period": "D24", "field": "weight_g", "value": "511.2"},
        ]
        w_save = self.client.put(
            f"/api/v1/samples/{sid}/sensitization/FM084/digital",
            headers=self.h_sd,
            json={"revision": 0, "rows": wt_rows},
        )
        self.assertEqual(w_save.status_code, 200, w_save.text)
        up_wt = self.client.post(
            f"/api/v1/samples/{sid}/sensitization/FM084/source",
            headers=self.h_sd,
            data={"revision": w_save.json()["revision"], "reason": ""},
            files={"file": ("FM084_Sens.pdf", io.BytesIO(_make_pdf("FM.084 GLP2026-SENS-99")), "application/pdf")},
        )
        self.assertEqual(up_wt.status_code, 200, up_wt.text)
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{sid}/sensitization/FM084/verify",
                headers=self.h_qa,
                json={
                    "revision": up_wt.json()["revision"],
                    "decision": "VERIFIED",
                    "reason": "Ağırlıklar doğrulandı.",
                    "rows": [{k: r[k] for k in ("group", "animal", "period", "field")} for r in wt_rows],
                },
            ).status_code,
            200,
        )

        # Verify unified /raw-verification/overview returns full modal contract (200)
        ov_res = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/overview", headers=self.h_qa)
        self.assertEqual(ov_res.status_code, 200, ov_res.text)
        ov = ov_res.json()
        self.assertTrue(ov["pilot_protocol_supported"])
        self.assertTrue(ov["raw_data_and_scans_complete"])
        self.assertTrue(ov["can_generate_draft_report"])
        self.assertTrue(ov["draft_fingerprint"])

        # 7. Download Sensitization Draft Report DOCX via standard /raw-verification/draft-report
        rep_res = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/draft-report", headers=self.h_admin)
        self.assertEqual(rep_res.status_code, 200, rep_res.text)
        rep_doc = DocxDocument(io.BytesIO(rep_res.content))
        rep_text = "\n".join(p.text for p in rep_doc.paragraphs) + "\n" + "\n".join(
            cell.text for tbl in rep_doc.tables for row in tbl.rows for cell in row.cells
        )
        self.assertIn("GLP2026-SENS-99", rep_text)
        self.assertIn("Hidrojel Yara Örtüsü Z", rep_text)
        self.assertIn("GP-101", rep_text)
        self.assertIn("412.5", rep_text)
        self.assertIn("528.4", rep_text)
        for tbl_label in ("Table 1", "Table 2", "Table 3", "Table 4", "Table 5", "Table 6", "Table 7", "Table 8", "Table 9", "Table 10"):
            self.assertIn(tbl_label, rep_text, f"Missing {tbl_label} in Sensitization Draft Report")
        # Scientific conclusion left to Study Director review
        self.assertIn("Study Director", rep_text)
        # Zero reference leakage & conditional Table 10B absent when disabled
        self.assertNotIn("GLP2026-023", rep_text)
        self.assertNotIn("Merken", rep_text)
        self.assertNotIn("Table 10B", rep_text)


if __name__ == "__main__":
    unittest.main()
