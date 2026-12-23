"""TDD tests for Rev.02 Edirne Lab Drawer, Two-Tab Workflow & Multi-Stage Approvals."""
from __future__ import annotations

import atexit
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_lab_rev02_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test_lab_rev02.db"
os.environ["UPLOAD_DIR"] = f"{Path(TMP.name).as_posix()}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
import app.models  # noqa: E402, F401
from app.models.audit_log import AuditLog  # noqa: E402
from app.models.role_permission import (  # noqa: E402
    RolePermission,
    ensure_default_role_permissions,
)
from app.models.sample import SampleRecord  # noqa: E402
from app.models.user import User  # noqa: E402
from app.utils.security import create_access_token, get_password_hash  # noqa: E402


def _auth_header(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


class LabRev02Task1AuthAndRedactionTests(unittest.TestCase):
    def setUp(self):
        self.db_file = Path(TMP.name) / f"t1_{self._testMethodName}.db"
        if self.db_file.exists():
            self.db_file.unlink()
        self.engine = create_engine(
            f"sqlite:///{self.db_file.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine, autocommit=False, autoflush=False)

        def _override_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        fastapi_app.dependency_overrides[get_db] = _override_db
        self.client = TestClient(fastapi_app)
        self.pw_hash = get_password_hash("TestPass123!")

        with self.SessionLocal() as db:
            ensure_default_role_permissions(db)
            self.users = {}
            specs = [
                ("yigit", "Yiğit Kadir", ["SYSADMIN"]),
                ("esra", "Esra Satış", ["SALES"]),
                ("emine", "Emine Lab Müdürü", ["GLP_LAB_MANAGER"]),
                ("koray", "Koray Kabul", ["TRM_KABUL", "EXTRACTION_TECHNICIAN"]),
                ("ezgi", "Ezgi Çalışma Yöneticisi", ["STUDY_DIRECTOR"]),
                ("ayse", "Ayşe Çalışma Yöneticisi", ["STUDY_DIRECTOR"]),
                ("selin", "Selin QA", ["QA"]),
                ("umut", "Umut TBY", ["PLANNING_COORDINATOR", "GLPTOTLP"]),
                ("tek1", "Teknisyen 1", ["TECHNICIAN"]),
                ("vet1", "Veteriner 1", ["VET"]),
            ]
            for uname, fname, roles in specs:
                u = User(
                    username=uname,
                    full_name=fname,
                    email=f"{uname}@nanolab.local",
                    hashed_password=self.pw_hash,
                    is_active=True,
                )
                u.replace_roles(roles)
                db.add(u)
                db.flush()
                self.users[uname] = u.id
            db.commit()

    def tearDown(self):
        fastapi_app.dependency_overrides.clear()
        self.engine.dispose()

    def _hdr(self, uname: str) -> dict[str, str]:
        with self.SessionLocal() as db:
            u = db.get(User, self.users[uname])
            return _auth_header(u)

    def test_01_catalog_defaults_and_idempotent_role_migration(self):
        from app.models.role_permission import apply_lab_rev02_role_update
        from app.services.permission_catalog import (
            CAPABILITY_BY_KEY,
            CAPABILITY_DEFINITIONS,
            default_capabilities_for_role,
        )

        expected_new_keys = {
            "workflow.step_05_assign_sd",
            "workflow.step_05_sd_dates",
            "lab.ethics_approval",
            "lab.animal_order_manage",
            "planning.lab_manager_approve",
            "report.koray_draft_dispatch",
            "report.koray_draft_customer_approval",
            "report.tby_final_sign",
            "report.koray_final_dispatch",
        }
        for key in expected_new_keys:
            self.assertIn(key, CAPABILITY_BY_KEY, f"Missing capability key {key}")
        self.assertEqual(len(CAPABILITY_DEFINITIONS), 45)

        # Edirne financials: ONLY Emine (GLP_LAB_MANAGER) and Koray (TRM_KABUL / TRM_ACCEPTANCE)
        self.assertTrue(default_capabilities_for_role("GLP_LAB_MANAGER")["visibility.financials"])
        self.assertTrue(default_capabilities_for_role("TRM_KABUL")["visibility.financials"])
        self.assertTrue(default_capabilities_for_role("TRM_ACCEPTANCE")["visibility.financials"])
        for role_code in ("STUDY_DIRECTOR", "QA", "TECHNICIAN", "EXTRACTION_TECHNICIAN"):
            self.assertFalse(
                default_capabilities_for_role(role_code)["visibility.financials"],
                f"{role_code} must NOT see financials by default",
            )

        # Planning SD draft vs Emine approval
        sd_caps = default_capabilities_for_role("STUDY_DIRECTOR")
        emine_caps = default_capabilities_for_role("GLP_LAB_MANAGER")
        self.assertTrue(sd_caps["planning.prepare_schedule"])
        self.assertFalse(sd_caps["planning.lab_manager_approve"])
        self.assertTrue(emine_caps["planning.lab_manager_approve"])
        self.assertTrue(emine_caps["lab.animal_order_manage"])
        self.assertFalse(sd_caps["lab.animal_order_manage"])
        self.assertFalse(default_capabilities_for_role("TRM_KABUL")["lab.animal_order_manage"])
        self.assertFalse(default_capabilities_for_role("SALES")["lab.animal_order_manage"])
        self.assertFalse(default_capabilities_for_role("QA")["lab.animal_order_manage"])

        # Simulate pre-Rev.02 persisted RolePermission rows where STUDY_DIRECTOR lacked prepare_schedule
        # and TRM_KABUL lacked visibility.financials, then verify idempotent one-time migration!
        with self.SessionLocal() as db:
            sd_row = db.query(RolePermission).filter_by(role_code="STUDY_DIRECTOR").one()
            sd_row.capability_permissions = {**(sd_row.capability_permissions or {}), "planning.prepare_schedule": False}
            koray_row = db.query(RolePermission).filter_by(role_code="TRM_KABUL").one()
            koray_row.capability_permissions = {**(koray_row.capability_permissions or {}), "visibility.financials": False}
            db.commit()

            apply_lab_rev02_role_update(db)
            db.commit()

            sd_row = db.query(RolePermission).filter_by(role_code="STUDY_DIRECTOR").one()
            koray_row = db.query(RolePermission).filter_by(role_code="TRM_KABUL").one()
            self.assertTrue(sd_row.capability_permissions["planning.prepare_schedule"])
            self.assertTrue(koray_row.capability_permissions["visibility.financials"])

            # Now admin deliberately disables TRM_KABUL financials; re-running must NOT overwrite!
            koray_row.capability_permissions = {**(koray_row.capability_permissions or {}), "visibility.financials": False}
            db.commit()
            apply_lab_rev02_role_update(db)
            db.commit()
            koray_row = db.query(RolePermission).filter_by(role_code="TRM_KABUL").one()
            self.assertFalse(koray_row.capability_permissions["visibility.financials"])

    def test_02_animal_order_full_redaction(self):
        from app.services import permission_redaction as redaction
        from app.services.sample_tracking_xlsx import build_study_status_workbook
        from openpyxl import load_workbook
        from io import BytesIO

        with self.SessionLocal() as db:
            s = SampleRecord(
                study_code="GLP2026-ANIM1",
                intake_request_code="TLP2026-901",
                official_study_code="GLP2026-ANIM1",
                glp_type="GLP",
                sponsor_name="Test Sponsor",
                test_item_name="Test Device",
                requested_analysis="İntrakütanöz Reaktivite Testi · ISO 10993-23",
                animal_consumable_status="Sipariş verildi (3 tavşan)",
                animal_procurement_date=date(2026, 12, 20),
                workflow={
                    "3": {
                        "animal_tracking": True,
                        "order_date": "2026-12-18",
                        "expected_delivery_date": "2027-01-02",
                    },
                    "lab_rev02": {
                        "version": 2,
                        "enforced": True,
                        "animal": {
                            "order_date": "2026-12-18",
                            "issue_status": "HAS_ISSUE",
                            "issue_note": "1 kafes hasarlı",
                            "files": {
                                "delivery": {"filename": "teslim.pdf", "stored_name": "a.pdf"},
                            },
                        },
                    },
                },
            )
            db.add(s)
            db.flush()
            emine = db.get(User, self.users["emine"])
            db.add(
                AuditLog(
                    user_id=emine.id,
                    entity_name="sample_lab_ops_rev02",
                    entity_id=s.id,
                    action="LAB_OPS_STEP_13_ANIMAL_ORDER",
                    study_code="GLP2026-ANIM1",
                    module="LAB_OPS",
                    new_values={"animal_order_date": "2026-12-18", "issue_note": "1 kafes hasarlı"},
                    reason="Emine hayvan siparişi girdi",
                )
            )
            db.commit()
            sid = s.id

        # Emine & Yigit see animal fields; Esra, Koray, Ezgi, Selin do NOT!
        for uname in ("esra", "koray", "ezgi", "selin"):
            r = self.client.get(f"/api/v1/samples/{sid}", headers=self._hdr(uname))
            self.assertEqual(r.status_code, 200, f"{uname} failed GET /samples/{sid}: {r.text}")
            body = r.json()
            self.assertIsNone(body.get("animal_consumable_status"), f"{uname} saw animal_consumable_status")
            self.assertIsNone(body.get("animal_procurement_date"), f"{uname} saw animal_procurement_date")
            self.assertIn("animal_order", body.get("redacted_groups", []))
            wf_steps = body.get("workflow") or []
            self.assertFalse(any(st.get("no") == 3 for st in wf_steps), f"{uname} saw legacy wf step 3")

            with self.SessionLocal() as db:
                u = db.get(User, self.users[uname])
                from app.utils.security import enrich_user_with_permissions
                enrich_user_with_permissions(u, db)
                with self.assertRaises(HTTPException) as ctx:
                    redaction.assert_file_download_allowed(u, kind="animal_delivery_doc")
                self.assertEqual(ctx.exception.status_code, 403)

        # Emine & Yigit DO see animal fields and can download animal files
        for uname in ("emine", "yigit"):
            r = self.client.get(f"/api/v1/samples/{sid}", headers=self._hdr(uname))
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertEqual(body.get("animal_consumable_status"), "Sipariş verildi (3 tavşan)")
            self.assertEqual(body.get("animal_procurement_date"), "2026-12-20")
            self.assertNotIn("animal_order", body.get("redacted_groups", []))

            with self.SessionLocal() as db:
                u = db.get(User, self.users[uname])
                from app.utils.security import enrich_user_with_permissions
                enrich_user_with_permissions(u, db)
                redaction.assert_file_download_allowed(u, kind="animal_delivery_doc")

        # Excel export hides animal columns for Sales (esra) and preserves for Emine
        r_xlsx_sales = self.client.get("/api/v1/samples/export-study-status", headers=self._hdr("esra"))
        self.assertEqual(r_xlsx_sales.status_code, 200)
        wb_sales = load_workbook(BytesIO(r_xlsx_sales.content))
        glp_ws = wb_sales.worksheets[0]
        # Col 16 (P) = animal_consumable_status, Col 17 (Q) = animal_procurement_date
        self.assertIsNone(glp_ws.cell(8, 16).value)
        self.assertIsNone(glp_ws.cell(8, 17).value)

        r_xlsx_emine = self.client.get("/api/v1/samples/export-study-status", headers=self._hdr("emine"))
        self.assertEqual(r_xlsx_emine.status_code, 200)
        wb_emine = load_workbook(BytesIO(r_xlsx_emine.content))
        glp_ws_em = wb_emine.worksheets[0]
        self.assertEqual(glp_ws_em.cell(8, 16).value, "Sipariş verildi (3 tavşan)")

        # Audit log redaction STRICTLY OMITS Step 13 animal rows for a viewer lacking animal_order, while keeping for Emine
        with self.SessionLocal() as db:
            ezgi = db.get(User, self.users["ezgi"])
            emine = db.get(User, self.users["emine"])
            from app.utils.security import enrich_user_with_permissions
            enrich_user_with_permissions(ezgi, db)
            enrich_user_with_permissions(emine, db)
            raw_items = [
                {
                    "action": "LAB_OPS_STEP_13_ANIMAL_ORDER",
                    "action_label": "Hayvan siparişi",
                    "actor": {"full_name": "Emine Lab Müdürü"},
                    "study_code": "GLP2026-ANIM1",
                    "raw_new_values": {"animal_order_date": "2026-12-18", "issue_note": "1 kafes hasarlı"},
                    "raw_old_values": None,
                    "changes": [{"field": "animal_order_date", "label": "Sipariş", "old": "Boş", "new": "18.12.2026"}],
                    "reason": "Emine hayvan siparişi girdi",
                    "summary": "Emine: hayvan siparişi",
                }
            ]
            self.assertEqual(redaction.redact_audit_items(raw_items, ezgi), [])
            self.assertEqual(len(redaction.redact_audit_items(raw_items, emine)), 1)

    def _create_rev02_sample_through_step04(self, *, multi_test: bool = False):
        """Helper: create a fresh Rev.02 sample via API and advance cleanly through Steps 01 -> 04."""
        import io
        from unittest.mock import patch
        from app.services import document_parser
        from app.utils.facility_time import facility_today

        valid_pdf = (
            b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >> endobj\n"
            b"xref\n0 4\n0000000000 65535 f \ntrailer << /Size 4 /Root 1 0 R >>\nstartxref\n180\n%%EOF\n"
        )
        valid_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00"
            b"\x00\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        d1 = self.client.post(
            "/api/v1/samples/draft-documents",
            headers=self._hdr("esra"),
            data={"run_ocr": "false", "doc_role": "quote_pdf"},
            files={"files": ("Teklif.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        )
        self.assertEqual(d1.status_code, 200, d1.text)
        token = d1.json()["draft_token"]
        d2 = self.client.post(
            "/api/v1/samples/draft-documents",
            headers=self._hdr("esra"),
            data={"draft_token": token, "run_ocr": "false", "doc_role": "customer_approval"},
            files={"files": ("Onay.png", io.BytesIO(valid_png), "image/png")},
        )
        self.assertEqual(d2.status_code, 200, d2.text)

        analyses = (
            [
                {"analysis": "İntrakütanöz Reaktivite Testi", "method": "ISO 10993-23"},
                {"analysis": "Sensitizasyon Testi", "method": "ISO 10993-10"},
            ]
            if multi_test
            else [{"analysis": "İntrakütanöz Reaktivite Testi", "method": "ISO 10993-23"}]
        )
        created = self.client.post(
            "/api/v1/samples",
            headers=self._hdr("esra"),
            json={
                "glp_type": "GLP",
                "quote_no": "T26-REV02-01",
                "quote_date": "2026-12-15",
                "sponsor_name": "MedTech Labs GmbH",
                "billing_company": "MedTech Finance GmbH",
                "quote_analyses": analyses,
                "draft_token": token,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        sid = created.json()["id"]

        fake_tiis = {
            "extraction_method": "VISION_OCR_MOCK",
            "doc_category": "TIIS_FORM",
            "doc_category_label": "Numune Bilgi Formu (TIIS)",
            "sponsor_name": "MedTech Labs GmbH",
            "test_item_name": "Steril Kateter X1",
            "lot_batch_no": "LOT-X1-2026",
            "manufacture_date": "01.11.2026",
            "expiry_date": "01.11.2029",
            "storage_conditions": "15-25 C",
            "extraction_polar": True,
            "extraction_polar_solvent": "0.9% NaCl",
            "extraction_non_polar": True,
            "extraction_non_polar_solvent": "Cottonseed Oil",
        }
        with patch.object(document_parser, "parse_document", return_value=fake_tiis):
            r_doc = self.client.post(
                f"/api/v1/samples/{sid}/documents?step_key=02",
                headers=self._hdr("esra"),
                files={"files": ("TIIS.pdf", io.BytesIO(valid_pdf), "application/pdf")},
            )
            self.assertEqual(r_doc.status_code, 200, r_doc.text)

        st = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("esra")).json()
        r02 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/02",
            headers=self._hdr("esra"),
            json={"revision": st["revision"], "complete": True},
        )
        self.assertEqual(r02.status_code, 200, r02.text)
        r03 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/03",
            headers=self._hdr("umut"),
            json={
                "revision": r02.json()["revision"],
                "decision": "APPROVE",
                "area_calculation": "60 cm2",
                "required_quantity": "15 adet",
            },
        )
        self.assertEqual(r03.status_code, 200, r03.text)
        # Need a sales_support or sysadmin for Step 04
        r04 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/04",
            headers=self._hdr("yigit"),
            json={
                "revision": r03.json()["revision"],
                "payment_status": "Ön ödeme alındı",
                "payment_amount": "12000",
                "payment_currency": "EUR",
                "arrived_istanbul": True,
                "istanbul_arrival_date": facility_today().isoformat(),
            },
        )
        self.assertEqual(r04.status_code, 200, r04.text)
        return sid, r04.json()["revision"], valid_pdf, valid_png

    def test_03_step05_per_test_months_fm060_and_draft_study_plan_isolation(self):
        import io
        from docx import Document as DocxDocument
        from app.models.study import Study, StudyStatus
        from app.services.study_plan_docx import generate_study_plan_docx
        from app.services.sensitization_docx import build_sensitization_study_plan_docx

        # Second SD 'ayse' is already created in setUp()

        sid, rev, _, _ = self._create_rev02_sample_through_step04(multi_test=True)
        detail = self.client.get(f"/api/v1/samples/{sid}", headers=self._hdr("yigit")).json()
        children = detail.get("test_records") or []
        self.assertEqual(len(children), 2)
        ic_child = next(c for c in children if "10993-23" in (c.get("requested_test_label") or ""))
        sens_child = next(c for c in children if "10993-10" in (c.get("requested_test_label") or ""))

        # Sales (esra) MUST NOT see Step 05 as editable stepper step, only top read-only tentative_period_summary
        sales_state = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("esra")).json()
        step05_sales = next(s for s in sales_state["steps"] if s["key"] == "05")
        self.assertFalse(step05_sales.get("visible_in_stepper", True))
        self.assertIn("tentative_period_summary", sales_state)
        self.assertEqual(sales_state["tentative_period_summary"]["status"], "PENDING")

        # Emine sees Step 05 and assigns Ezgi to IC, Ayse to Sensitization
        emine_state = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("emine")).json()
        step05_emine = next(s for s in emine_state["steps"] if s["key"] == "05")
        self.assertTrue(step05_emine.get("visible_in_stepper"))

        r_a1 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={
                "revision": rev,
                "step05_action": "assign_sd",
                "target_sample_id": ic_child["id"],
                "assigned_sd_id": self.users["ezgi"],
            },
        )
        self.assertEqual(r_a1.status_code, 200, r_a1.text)
        rev = r_a1.json()["revision"]

        r_a2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={
                "revision": rev,
                "step05_action": "assign_sd",
                "target_sample_id": sens_child["id"],
                "assigned_sd_id": self.users["ayse"],
            },
        )
        self.assertEqual(r_a2.status_code, 200, r_a2.text)
        rev = r_a2.json()["revision"]

        # Ezgi cannot submit months for Ayse's Sensitization child -> 403
        r_wrong_sd = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("ezgi"),
            json={
                "revision": rev,
                "step05_action": "submit_months",
                "target_sample_id": sens_child["id"],
                "tentative_start_month": "2027-02",
                "tentative_end_month": "2027-05",
            },
        )
        self.assertEqual(r_wrong_sd.status_code, 403, r_wrong_sd.text)

        # Ezgi submits 02.2027 -> 03.2027 for IC; Ayse submits 02.2027 -> 05.2027 for Sens
        r_m1 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("ezgi"),
            json={
                "revision": rev,
                "step05_action": "submit_months",
                "target_sample_id": ic_child["id"],
                "tentative_start_month": "2027-02",
                "tentative_end_month": "2027-03",
            },
        )
        self.assertEqual(r_m1.status_code, 200, r_m1.text)
        rev = r_m1.json()["revision"]

        r_m2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("ayse"),
            json={
                "revision": rev,
                "step05_action": "submit_months",
                "target_sample_id": sens_child["id"],
                "tentative_start_month": "2027-02",
                "tentative_end_month": "2027-05",
            },
        )
        self.assertEqual(r_m2.status_code, 200, r_m2.text)
        rev = r_m2.json()["revision"]
        # Step 05 MUST NOT be done yet until Emine approves!
        d05_pending = next(s for s in r_m2.json()["steps"] if s["key"] == "05")
        self.assertFalse(d05_pending["done"])

        # Emine returns IC with reason -> then Ezgi re-submits -> Emine approves both!
        r_ret = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={
                "revision": rev,
                "step05_action": "return",
                "target_sample_id": ic_child["id"],
                "reason": "Mart yoğunluğu var, kontrol edelim",
            },
        )
        self.assertEqual(r_ret.status_code, 200, r_ret.text)
        rev = r_ret.json()["revision"]

        r_m1_resub = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("ezgi"),
            json={
                "revision": rev,
                "step05_action": "submit_months",
                "target_sample_id": ic_child["id"],
                "tentative_start_month": "2027-02",
                "tentative_end_month": "2027-03",
            },
        )
        self.assertEqual(r_m1_resub.status_code, 200, r_m1_resub.text)
        rev = r_m1_resub.json()["revision"]

        r_ap1 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={"revision": rev, "step05_action": "approve", "target_sample_id": ic_child["id"]},
        )
        self.assertEqual(r_ap1.status_code, 200, r_ap1.text)
        self.assertFalse(next(s for s in r_ap1.json()["steps"] if s["key"] == "05")["done"])
        rev = r_ap1.json()["revision"]

        r_ap2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={"revision": rev, "step05_action": "approve", "target_sample_id": sens_child["id"]},
        )
        self.assertEqual(r_ap2.status_code, 200, r_ap2.text)
        st_ap = r_ap2.json()
        self.assertTrue(next(s for s in st_ap["steps"] if s["key"] == "05")["done"])

        # FM.060 defaults MUST carry overall envelope 02.2027 -> 05.2027!
        defaults06 = next(s["data"]["fm060_defaults"] for s in st_ap["steps"] if s["key"] == "06")
        self.assertEqual(defaults06["tentative_start"], "02.2027")
        self.assertEqual(defaults06["tentative_end"], "05.2027")
        self.assertEqual(st_ap["tentative_period_summary"]["start_label"], "02.2027")
        self.assertEqual(st_ap["tentative_period_summary"]["end_label"], "05.2027")
        self.assertEqual(st_ap["tentative_period_summary"]["status"], "APPROVED")

        # CRITICAL ISOLATION: planned_start / experiment_start_date / stored_status MUST remain untouched!
        with self.SessionLocal() as db:
            root_s = db.get(SampleRecord, sid)
            ic_s = db.get(SampleRecord, ic_child["id"])
            sens_s = db.get(SampleRecord, sens_child["id"])
            for rec in (root_s, ic_s, sens_s):
                self.assertIsNone(rec.planned_start)
                self.assertIsNone(rec.planned_end)
                self.assertIsNone(rec.experiment_start_date)
                self.assertIsNone(rec.experiment_end_date)

            # Verify Draft Study Plan DOCX uses EACH child's OWN approved monthly range!
            ic_s.official_study_code = "GLP2026-IC-M1"
            ic_s.needs_official_code = False
            sens_s.official_study_code = "GLP2026-SENS-M1"
            sens_s.needs_official_code = False
            ic_study = Study(
                study_code=ic_s.study_code,
                official_study_code="GLP2026-IC-M1",
                template_code="ISO_10993_23_IC",
                title="IC Test",
                test_item_name="Steril Kateter X1",
                study_director_id=self.users["ezgi"],
                status=StudyStatus.DRAFT,
                acclimatization_start_date=date(2027, 2, 10),
                target_end_date=date(2027, 2, 18),
            )
            sens_study = Study(
                study_code=sens_s.study_code,
                official_study_code="GLP2026-SENS-M1",
                template_code="ISO_10993_10_SENS",
                title="Sens Test",
                test_item_name="Steril Kateter X1",
                study_director_id=self.users["ayse"],
                status=StudyStatus.DRAFT,
                acclimatization_start_date=date(2027, 2, 10),
                target_end_date=date(2027, 3, 13),
            )
            db.add_all([ic_study, sens_study])
            db.commit()

            ic_docx = DocxDocument(io.BytesIO(generate_study_plan_docx(db, ic_study)))
            ic_sched = {r.cells[0].text.strip(): r.cells[2].text.strip() for r in ic_docx.tables[1].rows if len(r.cells) >= 3}
            self.assertEqual(ic_sched["Experiment Start Date"], "02.2027")
            self.assertEqual(ic_sched["Experiment Completion Date"], "03.2027")

            sens_docx = DocxDocument(io.BytesIO(build_sensitization_study_plan_docx(db, sens_study)))
            sens_kv = {r.cells[0].text.strip(): r.cells[1].text.strip() for r in sens_docx.tables[0].rows if len(r.cells) >= 2}
            self.assertEqual(sens_kv["Experiment Start Date (Day -7 Acclimatization)"], "02.2027")
            self.assertEqual(sens_kv["Experiment Completion Date (Day 24)"], "05.2027")

    def test_04_step09_dual_cargo_photos_auto_edirne_date_and_step10_payment(self):
        import io
        from datetime import timedelta
        from app.models.sample import SampleShipment
        from app.utils.facility_time import facility_today

        sid, rev, valid_pdf, valid_png = self._create_rev02_sample_through_step04(multi_test=False)

        # Step 10 MUST ALREADY BE ACCESSIBLE right after Step 04 (before Steps 05-09)!
        # Partial payment without completing payment -> allowed, payment_completed=False
        r10_partial = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/10",
            headers=self._hdr("yigit"),
            json={"revision": rev, "payment_status": "Kısmi Ödeme (%50)", "payment_completed": False},
        )
        self.assertEqual(r10_partial.status_code, 200, r10_partial.text)
        d10_part = next(s["data"] for s in r10_partial.json()["steps"] if s["key"] == "10")
        self.assertFalse(d10_part.get("payment_completed"))
        rev = r10_partial.json()["revision"]

        # Clicking payment_completed=True WITHOUT invoice_file -> MUST fail 422!
        r10_no_inv = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/10",
            headers=self._hdr("yigit"),
            json={"revision": rev, "payment_status": "Ödeme Yapıldı", "payment_completed": True},
        )
        self.assertEqual(r10_no_inv.status_code, 422, r10_no_inv.text)

        # Upload invoice_file + click payment_completed=True -> 200!
        up_inv = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/10/files/invoice_file",
            headers=self._hdr("yigit"),
            data={"revision": str(rev)},
            files={"file": ("Fatura_01.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        )
        self.assertEqual(up_inv.status_code, 200, up_inv.text)
        rev = up_inv.json()["revision"]

        r10_done = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/10",
            headers=self._hdr("yigit"),
            json={"revision": rev, "payment_status": "Ödeme Yapıldı", "payment_completed": True},
        )
        self.assertEqual(r10_done.status_code, 200, r10_done.text)
        d10_ok = next(s["data"] for s in r10_done.json()["steps"] if s["key"] == "10")
        self.assertTrue(d10_ok.get("payment_completed"))
        rev = r10_done.json()["revision"]

        # Complete Step 05 -> 06 -> 07 -> 08
        for payload, actor in [
            ({"step05_action": "assign_sd", "target_sample_id": sid, "assigned_sd_id": self.users["ezgi"]}, "emine"),
            ({"step05_action": "submit_months", "target_sample_id": sid, "tentative_start_month": "2027-01", "tentative_end_month": "2027-02"}, "ezgi"),
            ({"step05_action": "approve", "target_sample_id": sid}, "emine"),
        ]:
            r = self.client.post(f"/api/v1/samples/{sid}/sales-ops/step/05", headers=self._hdr(actor), json={"revision": rev, **payload})
            self.assertEqual(r.status_code, 200, r.text)
            rev = r.json()["revision"]

        st06 = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("yigit")).json()
        f06 = next(s["data"]["fm060_defaults"] for s in st06["steps"] if s["key"] == "06")
        f06.update({
            "sponsor_address": "Berlin Str. 1",
            "authorized_person": "Dr. Max",
            "phone": "+49 30 111",
            "tax_office_no": "DE123456",
        })
        r06 = self.client.post(f"/api/v1/samples/{sid}/sales-ops/step/06/generate-agreement", headers=self._hdr("yigit"), json={"revision": rev, "fields": f06})
        self.assertEqual(r06.status_code, 200, r06.text)
        rev = r06.json()["revision"]

        r07 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/07/files/signed_agreement",
            headers=self._hdr("yigit"),
            data={"revision": str(rev)},
            files={"file": ("Signed.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        )
        self.assertEqual(r07.status_code, 200, r07.text)
        rev = r07.json()["revision"]

        r08a = self.client.post(f"/api/v1/samples/{sid}/sales-ops/step/08", headers=self._hdr("koray"), json={"revision": rev, "approval_slot": "receiving"})
        self.assertEqual(r08a.status_code, 200, r08a.text)
        rev = r08a.json()["revision"]
        r08b = self.client.post(f"/api/v1/samples/{sid}/sales-ops/step/08", headers=self._hdr("umut"), json={"revision": rev, "approval_slot": "tby"})
        self.assertEqual(r08b.status_code, 200, r08b.text)
        rev = r08b.json()["revision"]

        # Step 09: Upload ONLY inside cargo photo -> Step 09 MUST remain done=False!
        up_in = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09/files/shipment_photo_inside",
            headers=self._hdr("yigit"),
            data={"revision": str(rev)},
            files={"file": ("Kargo_Ic.png", io.BytesIO(valid_png), "image/png")},
        )
        self.assertEqual(up_in.status_code, 200, up_in.text)
        self.assertFalse(next(s for s in up_in.json()["steps"] if s["key"] == "09")["done"])
        rev = up_in.json()["revision"]

        # Upload outside cargo photo -> now BOTH present -> Step 09 cargo done=True!
        up_out = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09/files/shipment_photo_outside",
            headers=self._hdr("yigit"),
            data={"revision": str(rev)},
            files={"file": ("Kargo_Dis.png", io.BytesIO(valid_png), "image/png")},
        )
        self.assertEqual(up_out.status_code, 200, up_out.text)
        self.assertTrue(next(s for s in up_out.json()["steps"] if s["key"] == "09")["done"])
        rev = up_out.json()["revision"]

        # Koray clicks Edirne receipt: MUST automatically use facility_today() even if a past date is sent,
        # and MUST set sample_status="Edirne'de teslim alındı" (NOT "Kabul edildi")!
        past_fake = (facility_today() - timedelta(days=5)).isoformat()
        r_ed = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09",
            headers=self._hdr("koray"),
            json={"revision": rev, "approval_slot": "edirne_receipt", "edirne_receipt_date": past_fake},
        )
        self.assertEqual(r_ed.status_code, 200, r_ed.text)
        d09 = next(s["data"] for s in r_ed.json()["steps"] if s["key"] == "09")
        self.assertEqual(d09["edirne_receipt"]["date"], facility_today().isoformat())
        with self.SessionLocal() as db:
            s_db = db.get(SampleRecord, sid)
            self.assertEqual(s_db.lab_arrival_date, facility_today())
            self.assertEqual(s_db.sample_status, "Edirne'de teslim alındı")

    def test_05_planning_sd_draft_emine_approve_and_reporting_capacity(self):
        import io
        from app.models.study import Study, StudyStatus
        from app.services import acute_study as ac_svc
        from app.services import quote_service as qs
        from app.services.templates import ensure_default_calibrations
        from app.seed import seed_default_equipment

        # Create a Rev.02 Acute sample assigned to Ezgi
        r_new = self.client.post(
            "/api/v1/samples",
            headers=self._hdr("esra"),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Planlama Sponsor A.Ş.",
                "billing_company": "Planlama Sponsor A.Ş.",
                "requested_analysis": "Akut Sistemik Toksisite — ISO 10993-11",
                "test_item_name": "Planlama Kateteri",
                "quote_no": "T26-PLAN-05",
            },
        )
        self.assertEqual(r_new.status_code, 201, r_new.text)
        sid = r_new.json()["id"]
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}/study-code",
                headers=self._hdr("umut"),
                json={"study_code": "GLP2026-PLN05"},
            ).status_code,
            200,
        )
        with self.SessionLocal() as db:
            ensure_default_calibrations(db)
            seed_default_equipment(db)
            s_obj = db.get(SampleRecord, sid)
            s_obj.study_director_name = "Ezgi Çalışma Yöneticisi"
            s_obj.extraction_polar = True
            s_obj.extraction_polar_solvent = "0.9% NaCl"
            s_obj.extraction_non_polar = True
            s_obj.extraction_non_polar_solvent = "Sesame Oil"
            wf_p = dict(s_obj.workflow or {})
            lab_p = dict(wf_p.get("lab_rev02") or {"version": 2, "enforced": True, "revision": 0})
            lab_p["trm_acceptance"] = {"done": True, "test_item_code": "TM-PLN05"}
            lab_p["ethics"] = {"done": True, "study_title": "Akut Planlama Çalışması 05"}
            wf_p["lab_rev02"] = lab_p
            s_obj.workflow = wf_p
            db.commit()

        # 1. Another SD (ayse) CANNOT schedule Ezgi's sample -> 403
        r_other_sd = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self._hdr("ayse"),
            json={
                "sample_id": sid,
                "acclimatization_start_date": "2027-04-05",
                "study_director_id": self.users["ayse"],
                "template_code": "ISO_10993_11_ACUTE",
            },
        )
        self.assertEqual(r_other_sd.status_code, 403, r_other_sd.text)

        # 2. Assigned SD (ezgi) CANNOT reassign study_director_id to ayse -> 403
        r_reassign = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self._hdr("ezgi"),
            json={
                "sample_id": sid,
                "acclimatization_start_date": "2027-04-05",
                "study_director_id": self.users["ayse"],
                "template_code": "ISO_10993_11_ACUTE",
            },
        )
        self.assertEqual(r_reassign.status_code, 403, r_reassign.text)

        # 3. Assigned SD (ezgi) CANNOT auto_approve -> 403
        r_auto = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self._hdr("ezgi"),
            json={
                "sample_id": sid,
                "acclimatization_start_date": "2027-04-05",
                "study_director_id": self.users["ezgi"],
                "template_code": "ISO_10993_11_ACUTE",
                "auto_approve": True,
            },
        )
        self.assertEqual(r_auto.status_code, 403, r_auto.text)

        # 4. Assigned SD (ezgi) creates DRAFT schedule -> 200
        r_draft = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self._hdr("ezgi"),
            json={
                "sample_id": sid,
                "acclimatization_start_date": "2027-04-05",
                "study_director_id": self.users["ezgi"],
                "template_code": "ISO_10993_11_ACUTE",
            },
        )
        self.assertEqual(r_draft.status_code, 200, r_draft.text)
        study_id = r_draft.json()["study_id"]
        self.assertEqual(r_draft.json()["study_status"], "DRAFT")

        # 5. Assigned SD (ezgi) CANNOT approve own schedule -> 403!
        r_sd_app = self.client.post(
            f"/api/v1/planning/studies/{study_id}/approve",
            headers=self._hdr("ezgi"),
        )
        self.assertEqual(r_sd_app.status_code, 403, r_sd_app.text)

        # 6. Emine requests revision (short reason -> 422; valid reason -> 200)
        r_rev_bad = self.client.post(
            f"/api/v1/planning/studies/{study_id}/request-revision",
            headers=self._hdr("emine"),
            json={"reason": "x"},
        )
        self.assertEqual(r_rev_bad.status_code, 422, r_rev_bad.text)

        r_rev = self.client.post(
            f"/api/v1/planning/studies/{study_id}/request-revision",
            headers=self._hdr("emine"),
            json={"reason": "Hayvan temin takvimi nedeniyle 1 hafta ileri alınmalı"},
        )
        self.assertEqual(r_rev.status_code, 200, r_rev.text)
        rev_meta = r_rev.json().get("schedule_review") or {}
        self.assertEqual(rev_meta.get("status"), "REVISION_REQUESTED")
        self.assertIn("1 hafta", rev_meta.get("reason", ""))

        # 7. Ezgi replans to next week -> schedule_review transitions to RESUBMITTED
        r_replan = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self._hdr("ezgi"),
            json={
                "sample_id": sid,
                "acclimatization_start_date": "2027-04-12",
                "study_director_id": self.users["ezgi"],
                "template_code": "ISO_10993_11_ACUTE",
            },
        )
        self.assertEqual(r_replan.status_code, 200, r_replan.text)
        self.assertEqual((r_replan.json().get("schedule_review") or {}).get("status"), "RESUBMITTED")

        # 8. Emine (GLP_LAB_MANAGER) approves DRAFT -> APPROVED!
        r_app = self.client.post(
            f"/api/v1/planning/studies/{study_id}/approve",
            headers=self._hdr("emine"),
        )
        self.assertEqual(r_app.status_code, 200, r_app.text)
        self.assertEqual(r_app.json()["study_status"], "APPROVED")
        self.assertEqual((r_app.json().get("schedule_review") or {}).get("status"), "APPROVED")

        # 9. Satisfy Acute raw data & call POST /studies/{id}/complete -> StudyStatus.REPORTING!
        import pymupdf
        doc_p = pymupdf.open()
        page_p = doc_p.new_page()
        page_p.insert_text((72, 72), "GLP2026-PLN05 Acute Raw Data")
        pdf_bytes = doc_p.tobytes()
        doc_p.close()
        with self.SessionLocal() as db:
            s_obj = db.get(SampleRecord, sid)
            sd_u = db.get(User, self.users["ezgi"])
            qa_u = db.get(User, self.users["selin"])
            for form, rows in (
                ("FM090", [{"group": "", "animal": "", "period": "D0", "field": "morning_mortality", "value": "Hayır"}]),
                ("FM091", [{"group": "G1", "animal": "1", "period": "D0", "field": "clinical_sign", "value": "1"}]),
                ("FM084", [{"group": "G1", "animal": "1", "period": "D0", "field": "weight_g", "value": "20.5"}]),
            ):
                rr = ac_svc.save_digital(db, s_obj, sd_u, form, ac_svc.DigitalInput(revision=0, reason="", rows=rows))
                uu = ac_svc.store_file(db, s_obj, sd_u, form, f"{form}.pdf", pdf_bytes, rr["revision"], "")
                ac_svc.verify_observations(
                    db, s_obj, qa_u, form,
                    ac_svc.VerifyInput(
                        revision=uu["revision"],
                        decision="VERIFIED",
                        reason="Doğrulandı",
                        rows=[{k: x[k] for k in ("group", "animal", "period", "field")} for x in rows],
                    ),
                )

        r_comp = self.client.post(f"/api/v1/studies/{study_id}/complete", headers=self._hdr("ezgi"))
        self.assertEqual(r_comp.status_code, 200, r_comp.text)
        self.assertEqual(r_comp.json()["status"], StudyStatus.REPORTING.value)

        with self.SessionLocal() as db:
            st_db = db.get(Study, study_id)
            self.assertEqual(st_db.status, StudyStatus.REPORTING)
            s_db = db.get(SampleRecord, sid)
            self.assertEqual(s_db.stored_status, "ONGOING")
            # Withdrawal MUST remain blocked in REPORTING
            ok_withdraw, reason_w = qs.check_withdraw_test_eligibility(db, s_db)
            self.assertFalse(ok_withdraw, "REPORTING study must not be withdrawable")
            self.assertTrue(bool(reason_w))

        # Serialized sample displays top-level REPORTING ("Rapor aşamasında") + phase "Rapor Aşamasında"
        r_get = self.client.get(f"/api/v1/samples/{sid}", headers=self._hdr("emine"))
        self.assertEqual(r_get.status_code, 200, r_get.text)
        self.assertEqual(r_get.json()["status"], "REPORTING")
        self.assertEqual(r_get.json()["status_label"], "Rapor aşamasında")
        self.assertEqual(r_get.json()["ongoing_phase"], "IN_REPORTING_QA")
        self.assertEqual(r_get.json()["ongoing_phase_label"], "Rapor Aşamasında")

        # 10. Capacity freedom: second Acute study on the EXACT SAME dates MUST NOT hit water-bath or room conflict from REPORTING study!
        r_new2 = self.client.post(
            "/api/v1/samples",
            headers=self._hdr("esra"),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Kapasite Sponsor 2",
                "billing_company": "Kapasite Sponsor 2",
                "requested_analysis": "Akut Sistemik Toksisite — ISO 10993-11",
                "test_item_name": "Kateter 2",
                "quote_no": "T26-PLAN-06",
            },
        )
        sid2 = r_new2.json()["id"]
        self.client.put(f"/api/v1/samples/{sid2}/study-code", headers=self._hdr("umut"), json={"study_code": "GLP2026-PLN06"})
        with self.SessionLocal() as db:
            s2_obj = db.get(SampleRecord, sid2)
            s2_obj.study_director_name = "Ayşe Çalışma Yöneticisi"
            s2_obj.extraction_polar = True
            s2_obj.extraction_polar_solvent = "0.9% NaCl"
            s2_obj.extraction_non_polar = True
            s2_obj.extraction_non_polar_solvent = "Sesame Oil"
            wf_p2 = dict(s2_obj.workflow or {})
            lab_p2 = dict(wf_p2.get("lab_rev02") or {"version": 2, "enforced": True, "revision": 0})
            lab_p2["trm_acceptance"] = {"done": True, "test_item_code": "TM-PLN06"}
            lab_p2["ethics"] = {"done": True, "study_title": "Akut Planlama Çalışması 06"}
            wf_p2["lab_rev02"] = lab_p2
            s2_obj.workflow = wf_p2
            db.commit()

        r_draft2 = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self._hdr("ayse"),
            json={
                "sample_id": sid2,
                "acclimatization_start_date": "2027-04-12",
                "study_director_id": self.users["ayse"],
                "template_code": "ISO_10993_11_ACUTE",
            },
        )
        self.assertEqual(r_draft2.status_code, 200, r_draft2.text)
        # Water bath apolar capacity is 1! If REPORTING study still occupied it, critical_conflicts > 0!
        self.assertEqual(
            r_draft2.json()["critical_conflicts"],
            0,
            f"REPORTING study wrongly blocked capacity: {r_draft2.json().get('conflicts')}",
        )
        self.assertNotIn("GLP2026-PLN05", r_draft2.json().get("untouched_approved_studies", []))

    def test_06_full_lab_chain_steps_11_to_16_and_gates(self):
        import io
        import pymupdf
        from app.models.study import Study, StudyStatus
        from app.services.templates import ensure_default_calibrations
        from app.seed import seed_default_equipment
        from app.utils.facility_time import facility_today

        with self.SessionLocal() as db:
            ensure_default_calibrations(db)
            seed_default_equipment(db)
            db.commit()

        doc_p = pymupdf.open()
        doc_p.new_page().insert_text((72, 72), "Rev02 Lab Ops PDF Proof")
        valid_pdf = doc_p.tobytes()
        doc_p.close()
        valid_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00"
            b"\x00\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
        )

        # Create multi-test sample (In Vivo IC + In Vitro Cytotoxicity) through Step 04
        d1 = self.client.post(
            "/api/v1/samples/draft-documents",
            headers=self._hdr("esra"),
            data={"run_ocr": "false", "doc_role": "quote_pdf"},
            files={"files": ("Teklif.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        )
        token = d1.json()["draft_token"]
        self.client.post(
            "/api/v1/samples/draft-documents",
            headers=self._hdr("esra"),
            data={"draft_token": token, "run_ocr": "false", "doc_role": "customer_approval"},
            files={"files": ("Onay.png", io.BytesIO(valid_png), "image/png")},
        )
        created = self.client.post(
            "/api/v1/samples",
            headers=self._hdr("esra"),
            json={
                "glp_type": "GLP",
                "quote_no": "T26-LAB-16",
                "quote_date": "2026-12-15",
                "sponsor_name": "Edirne BioMed A.Ş.",
                "billing_company": "Edirne BioMed A.Ş.",
                "quote_analyses": [
                    {"analysis": "İntrakütanöz Reaktivite Testi", "method": "ISO 10993-23"},
                    {"analysis": "Sitotoksisite Testi", "method": "ISO 10993-5"},
                ],
                "draft_token": token,
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        root_id = created.json()["id"]
        detail = self.client.get(f"/api/v1/samples/{root_id}", headers=self._hdr("yigit")).json()
        children = detail["test_records"]
        ic_id = next(c["id"] for c in children if "10993-23" in (c.get("requested_test_label") or ""))
        cyto_id = next(c["id"] for c in children if "10993-5" in (c.get("requested_test_label") or ""))

        # Assign official GLP codes to both children
        self.assertEqual(
            self.client.put(f"/api/v1/samples/{ic_id}/study-code", headers=self._hdr("umut"), json={"study_code": "GLP2026-L16A"}).status_code,
            200,
        )
        self.assertEqual(
            self.client.put(f"/api/v1/samples/{cyto_id}/study-code", headers=self._hdr("umut"), json={"study_code": "GLP2026-L16B"}).status_code,
            200,
        )

        # Also create a NON-GLP sample to verify auto-skip on Steps 12 & 13
        non_glp = self.client.post(
            "/api/v1/samples",
            headers=self._hdr("esra"),
            json={
                "glp_type": "NON-GLP",
                "sponsor_name": "NonGLP Firma",
                "billing_company": "NonGLP Firma",
                "requested_analysis": "Fiziksel Kimyasal Analiz",
                "test_item_name": "Örnek Numune",
            },
        ).json()
        non_glp_id = non_glp["id"]

        # Advance root through Steps 01 -> 08 (BEFORE Step 09 Edirne receipt)
        st = self.client.get(f"/api/v1/samples/{root_id}/sales-ops", headers=self._hdr("yigit")).json()
        rev = st["revision"]
        rev = self.client.post(
            f"/api/v1/samples/{root_id}/sales-ops/step/01",
            headers=self._hdr("esra"),
            json={"revision": rev, "glp_type": "GLP", "quote_no": "T26-LAB-16", "complete": True},
        ).json()["revision"]
        with self.SessionLocal() as db:
            from app.models.document import Document
            doc = Document(
                original_filename="TIIS_16.pdf",
                stored_filename="tiis_16.pdf",
                content_type="application/pdf",
                size_bytes=len(valid_pdf),
                sha256="a" * 64,
                doc_category="TIIS",
                dossier_key=detail["study_code"],
                primary_study_code=detail["study_code"],
                uploaded_by_id=self.users["esra"],
            )
            db.add(doc)
            db.commit()
        rev = self.client.post(
            f"/api/v1/samples/{root_id}/sales-ops/step/02",
            headers=self._hdr("esra"),
            json={"revision": rev, "sponsor_name": "Edirne BioMed A.Ş.", "billing_company": "Edirne BioMed A.Ş.", "test_item_name": "BioMed Kateter", "complete": True},
        ).json()["revision"]
        rev = self.client.post(
            f"/api/v1/samples/{root_id}/sales-ops/step/03",
            headers=self._hdr("umut"),
            json={"revision": rev, "decision": "APPROVE", "area_calculation": "60 cm2", "required_quantity": "12 adet"},
        ).json()["revision"]
        r04 = self.client.post(
            f"/api/v1/samples/{root_id}/sales-ops/step/04",
            headers=self._hdr("yigit"),
            json={"revision": rev, "payment_status": "Ön ödeme alındı", "payment_amount": "5000", "payment_currency": "EUR", "arrived_istanbul": True, "istanbul_arrival_date": facility_today().isoformat()},
        )
        self.assertEqual(r04.status_code, 200, r04.text)
        rev = r04.json()["revision"]
        for payload, actor in [
            ({"step05_action": "assign_sd", "target_sample_id": ic_id, "assigned_sd_id": self.users["ezgi"]}, "emine"),
            ({"step05_action": "assign_sd", "target_sample_id": cyto_id, "assigned_sd_id": self.users["ayse"]}, "emine"),
            ({"step05_action": "submit_months", "target_sample_id": ic_id, "tentative_start_month": "2027-05", "tentative_end_month": "2027-06"}, "ezgi"),
            ({"step05_action": "submit_months", "target_sample_id": cyto_id, "tentative_start_month": "2027-05", "tentative_end_month": "2027-05"}, "ayse"),
            ({"step05_action": "approve", "target_sample_id": ic_id}, "emine"),
            ({"step05_action": "approve", "target_sample_id": cyto_id}, "emine"),
        ]:
            r = self.client.post(f"/api/v1/samples/{root_id}/sales-ops/step/05", headers=self._hdr(actor), json={"revision": rev, **payload})
            self.assertEqual(r.status_code, 200, r.text)
            rev = r.json()["revision"]

        st06 = self.client.get(f"/api/v1/samples/{root_id}/sales-ops", headers=self._hdr("yigit")).json()
        f06 = next(s["data"]["fm060_defaults"] for s in st06["steps"] if s["key"] == "06")
        f06.update({"sponsor_address": "Edirne Cad. 1", "authorized_person": "Dr. Ali", "phone": "+90 284 111", "tax_office_no": "1234567890"})
        rev = self.client.post(f"/api/v1/samples/{root_id}/sales-ops/step/06/generate-agreement", headers=self._hdr("yigit"), json={"revision": rev, "fields": f06}).json()["revision"]
        rev = self.client.post(
            f"/api/v1/samples/{root_id}/sales-ops/step/07/files/signed_agreement",
            headers=self._hdr("yigit"),
            data={"revision": str(rev)},
            files={"file": ("Signed.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        ).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{root_id}/sales-ops/step/08", headers=self._hdr("koray"), json={"revision": rev, "approval_slot": "receiving"}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{root_id}/sales-ops/step/08", headers=self._hdr("umut"), json={"revision": rev, "approval_slot": "tby"}).json()["revision"]

        # 1. Step 11 MUST be locked (409) BEFORE Step 09 Edirne receipt!
        lab0 = self.client.get(f"/api/v1/samples/{ic_id}/lab-ops", headers=self._hdr("koray"))
        self.assertEqual(lab0.status_code, 200, lab0.text)
        lrev = lab0.json()["revision"]
        r11_early = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/11",
            headers=self._hdr("koray"),
            json={"revision": lrev, "test_item_code": "TM-77", "complete": True},
        )
        self.assertEqual(r11_early.status_code, 409, r11_early.text)

        # Complete Step 09 dual cargo + Koray Edirne receipt
        rev = self.client.post(f"/api/v1/samples/{root_id}/sales-ops/step/09/files/shipment_photo_inside", headers=self._hdr("yigit"), data={"revision": str(rev)}, files={"file": ("In.png", io.BytesIO(valid_png), "image/png")}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{root_id}/sales-ops/step/09/files/shipment_photo_outside", headers=self._hdr("yigit"), data={"revision": str(rev)}, files={"file": ("Out.png", io.BytesIO(valid_png), "image/png")}).json()["revision"]
        rev = self.client.post(f"/api/v1/samples/{root_id}/sales-ops/step/09", headers=self._hdr("koray"), json={"revision": rev, "approval_slot": "edirne_receipt"}).json()["revision"]

        # 2. Step 11: missing test_item_code -> 422; valid -> 200 & sample_status="Kabul edildi"
        lrev = self.client.get(f"/api/v1/samples/{ic_id}/lab-ops", headers=self._hdr("koray")).json()["revision"]
        r11_bad = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/11",
            headers=self._hdr("koray"),
            json={"revision": lrev, "complete": True},
        )
        self.assertEqual(r11_bad.status_code, 422, r11_bad.text)

        r11_ok = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/11",
            headers=self._hdr("koray"),
            json={
                "revision": lrev,
                "test_item_code": "TM-2026-77",
                "lot_no": "LOT-77",
                "storage_condition": "15-25 C",
                "extraction_polar": True,
                "extraction_polar_solvent": "0.9% NaCl",
                "complete": True,
            },
        )
        self.assertEqual(r11_ok.status_code, 200, r11_ok.text)
        lrev = r11_ok.json()["revision"]
        with self.SessionLocal() as db:
            self.assertEqual(db.get(SampleRecord, ic_id).sample_status, "Kabul edildi")
            self.assertEqual(db.get(SampleRecord, ic_id).test_item_code, "TM-2026-77")
            self.assertEqual(db.get(SampleRecord, cyto_id).sample_status, "Kabul edildi")

        # 3. Auto-skip Steps 12 & 13 on In Vitro CYTO and NON-GLP
        for skip_id in (cyto_id, non_glp_id):
            st_skip = self.client.get(f"/api/v1/samples/{skip_id}/lab-ops", headers=self._hdr("emine")).json()
            s12_skip = next(x for x in st_skip["steps"] if x["key"] == "12")
            s13_skip = next(x for x in st_skip["steps"] if x["key"] == "13")
            self.assertTrue(s12_skip["not_applicable"])
            self.assertTrue(s13_skip["not_applicable"])
            r_skip_act = self.client.post(
                f"/api/v1/samples/{skip_id}/lab-ops/step/12",
                headers=self._hdr("yigit"),
                json={"revision": st_skip["revision"], "study_title": "Test Title", "complete": True},
            )
            self.assertEqual(r_skip_act.status_code, 409, r_skip_act.text)

        # 4. Step 12 (Ethics on In Vivo IC): another SD -> 403; missing file -> 422; stale revision -> 409; valid -> 200
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{ic_id}/lab-ops/step/12",
                headers=self._hdr("ayse"),
                json={"revision": lrev, "study_title": "Başka SD Denemesi", "complete": True},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{ic_id}/lab-ops/step/12",
                headers=self._hdr("ezgi"),
                json={"revision": lrev, "study_title": "MedTech Kateter İntrakütanöz Reaktivite Çalışması", "complete": True},
            ).status_code,
            422,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{ic_id}/lab-ops/step/12",
                headers=self._hdr("ezgi"),
                json={"revision": lrev + 99, "study_title": "Stale rev", "complete": False},
            ).status_code,
            409,
        )
        up12 = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/12/files/ethics_approval_doc",
            headers=self._hdr("ezgi"),
            data={"revision": str(lrev)},
            files={"file": ("Etik_Kurul_Onay.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        )
        self.assertEqual(up12.status_code, 200, up12.text)
        lrev = up12.json()["revision"]

        r12_ok = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/12",
            headers=self._hdr("ezgi"),
            json={"revision": lrev, "study_title": "MedTech Kateter İntrakütanöz Reaktivite GLP Çalışması", "complete": True},
        )
        self.assertEqual(r12_ok.status_code, 200, r12_ok.text)
        lrev = r12_ok.json()["revision"]

        # 5. Step 13 (Emine-ONLY Animal Order & 3+1 docs)
        for non_emine in ("esra", "koray", "ezgi", "selin", "umut"):
            g_ne = self.client.get(f"/api/v1/samples/{ic_id}/lab-ops", headers=self._hdr(non_emine)).json()
            self.assertFalse(any(x["key"] == "13" for x in g_ne["steps"]), f"{non_emine} saw Step 13!")
            self.assertNotIn("animal", g_ne)
            self.assertEqual(
                self.client.post(
                    f"/api/v1/samples/{ic_id}/lab-ops/step/13",
                    headers=self._hdr(non_emine),
                    json={"revision": lrev, "phase": "order", "order_date": facility_today().isoformat(), "estimated_delivery_days": 10},
                ).status_code,
                403,
            )

        # Emine 13A order
        r13a = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/13",
            headers=self._hdr("emine"),
            json={"revision": lrev, "phase": "order", "order_date": facility_today().isoformat(), "estimated_delivery_days": 14},
        )
        self.assertEqual(r13a.status_code, 200, r13a.text)
        lrev = r13a.json()["revision"]

        # Emine 13B before 3 docs -> 422
        r13b_miss = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/13",
            headers=self._hdr("emine"),
            json={"revision": lrev, "phase": "delivery", "received_date": facility_today().isoformat(), "issue_status": "NO_ISSUE"},
        )
        self.assertEqual(r13b_miss.status_code, 422, r13b_miss.text)

        # Upload the 3 mandatory docs
        for kind in ("animal_delivery_doc", "animal_suitability_doc", "animal_disinfection_doc"):
            up_a = self.client.post(
                f"/api/v1/samples/{ic_id}/lab-ops/step/13/files/{kind}",
                headers=self._hdr("emine"),
                data={"revision": str(lrev)},
                files={"file": (f"{kind}.pdf", io.BytesIO(valid_pdf), "application/pdf")},
            )
            self.assertEqual(up_a.status_code, 200, up_a.text)
            lrev = up_a.json()["revision"]

        # Non-Emine CANNOT download animal files -> 403; Emine -> 200
        self.assertEqual(
            self.client.get(f"/api/v1/samples/{ic_id}/lab-ops/files/animal_delivery_doc", headers=self._hdr("ezgi")).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f"/api/v1/samples/{ic_id}/lab-ops/files/animal_delivery_doc", headers=self._hdr("emine")).status_code,
            200,
        )

        # HAS_ISSUE without 4th doc -> 422 and Step 13 stays done=False!
        r13b_issue_no_doc = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/13",
            headers=self._hdr("emine"),
            json={"revision": lrev, "phase": "delivery", "received_date": facility_today().isoformat(), "issue_status": "HAS_ISSUE", "issue_note": "Hasarlı kafes"},
        )
        self.assertEqual(r13b_issue_no_doc.status_code, 422, r13b_issue_no_doc.text)

        # Upload 4th doc + complete 13B with HAS_ISSUE -> 200!
        up_4 = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/13/files/animal_issue_report_doc",
            headers=self._hdr("emine"),
            data={"revision": str(lrev)},
            files={"file": ("Hasar_Tutanagi.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        )
        self.assertEqual(up_4.status_code, 200, up_4.text)
        lrev = up_4.json()["revision"]

        r13b_ok = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/13",
            headers=self._hdr("emine"),
            json={"revision": lrev, "phase": "delivery", "received_date": facility_today().isoformat(), "issue_status": "HAS_ISSUE", "issue_note": "1 tavşan kafesi hasarlı teslim alındı"},
        )
        self.assertEqual(r13b_ok.status_code, 200, r13b_ok.text)
        self.assertTrue(next(x for x in r13b_ok.json()["steps"] if x["key"] == "13")["done"])
        lrev = r13b_ok.json()["revision"]

        # 6. Step 14: Ezgi creates DRAFT schedule (auto-uses Step 12 study_title) & Emine approves
        r_sched = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self._hdr("ezgi"),
            json={
                "sample_id": ic_id,
                "acclimatization_start_date": "2027-05-10",
                "study_director_id": self.users["ezgi"],
                "template_code": "ISO_10993_23_IC",
            },
        )
        self.assertEqual(r_sched.status_code, 200, r_sched.text)
        study_id = r_sched.json()["study_id"]
        self.assertEqual(r_sched.json()["title"], "MedTech Kateter İntrakütanöz Reaktivite GLP Çalışması")
        r_app14 = self.client.post(f"/api/v1/planning/studies/{study_id}/approve", headers=self._hdr("emine"))
        self.assertEqual(r_app14.status_code, 200, r_app14.text)

        # 7. Step 15 (Koray Draft Report): BLOCKED (409) until root Step 10 payment_completed == True!
        lrev = self.client.get(f"/api/v1/samples/{ic_id}/lab-ops", headers=self._hdr("koray")).json()["revision"]
        r15_unpaid = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/15",
            headers=self._hdr("koray"),
            json={"revision": lrev, "phase": "send", "sent_date": facility_today().isoformat()},
        )
        self.assertEqual(r15_unpaid.status_code, 409, r15_unpaid.text)

        # Complete Step 10 on root (upload invoice + payment_completed=True)
        rev = self.client.post(
            f"/api/v1/samples/{root_id}/sales-ops/step/10/files/invoice_file",
            headers=self._hdr("yigit"),
            data={"revision": str(rev)},
            files={"file": ("Fatura_16.pdf", io.BytesIO(valid_pdf), "application/pdf")},
        ).json()["revision"]
        r10_paid = self.client.post(
            f"/api/v1/samples/{root_id}/sales-ops/step/10",
            headers=self._hdr("yigit"),
            json={"revision": rev, "invoice_no": "FTR-16", "payment_completed": True},
        )
        self.assertEqual(r10_paid.status_code, 200, r10_paid.text)

        # Now Koray sends Draft Report (15A) -> 200 (NEVER blocked on online raw data!)
        r15a = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/15",
            headers=self._hdr("koray"),
            json={"revision": lrev, "phase": "send", "sent_date": facility_today().isoformat()},
        )
        self.assertEqual(r15a.status_code, 200, r15a.text)
        lrev = r15a.json()["revision"]

        # Step 16 MUST be blocked (409) before 15B customer approval!
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{ic_id}/lab-ops/step/16",
                headers=self._hdr("ezgi"),
                json={"revision": lrev, "phase": "sign", "approver": "CY"},
            ).status_code,
            409,
        )

        # Step 15B without proof upload -> 422!
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{ic_id}/lab-ops/step/15",
                headers=self._hdr("koray"),
                json={"revision": lrev, "phase": "customer_approve", "customer_approver_name": "Dr. Ali"},
            ).status_code,
            422,
        )
        up15 = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/15/files/draft_customer_approval_doc",
            headers=self._hdr("koray"),
            data={"revision": str(lrev)},
            files={"file": ("Musteri_Onay_Mail.png", io.BytesIO(valid_png), "image/png")},
        )
        self.assertEqual(up15.status_code, 200, up15.text)
        lrev = up15.json()["revision"]

        r15b = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/15",
            headers=self._hdr("koray"),
            json={"revision": lrev, "phase": "customer_approve", "customer_approver_name": "Dr. Ali", "customer_approval_ref": "MAIL-16"},
        )
        self.assertEqual(r15b.status_code, 200, r15b.text)
        self.assertTrue(next(x for x in r15b.json()["steps"] if x["key"] == "15")["done"])
        lrev = r15b.json()["revision"]

        # 8. Step 16: SD + TBY + QA sign (distinct actors) -> READY_FOR_DISPATCH (NOT COMPLETED yet!)
        for actor, slot in (("ezgi", "CY"), ("umut", "TBY"), ("selin", "KG")):
            rs = self.client.post(
                f"/api/v1/samples/{ic_id}/lab-ops/step/16",
                headers=self._hdr(actor),
                json={"revision": lrev, "phase": "sign", "approver": slot},
            )
            self.assertEqual(rs.status_code, 200, rs.text)
            lrev = rs.json()["revision"]

        with self.SessionLocal() as db:
            self.assertNotEqual(db.get(SampleRecord, ic_id).stored_status, "COMPLETED")
            self.assertNotEqual(db.get(Study, study_id).status, StudyStatus.COMPLETED)

        # Koray clicks 16B Final Rapor Gönderildi -> BOTH SampleRecord AND Study become COMPLETED!
        r16b = self.client.post(
            f"/api/v1/samples/{ic_id}/lab-ops/step/16",
            headers=self._hdr("koray"),
            json={"revision": lrev, "phase": "dispatch", "sent_date": facility_today().isoformat()},
        )
        self.assertEqual(r16b.status_code, 200, r16b.text)
        self.assertTrue(next(x for x in r16b.json()["steps"] if x["key"] == "16")["done"])
        with self.SessionLocal() as db:
            self.assertEqual(db.get(SampleRecord, ic_id).stored_status, "COMPLETED")
            self.assertEqual(db.get(Study, study_id).status, StudyStatus.COMPLETED)

    def test_07_legacy_bypass_guards_and_pre_rev02_grandfathering(self):
        from app.services.templates import ensure_default_calibrations
        from app.seed import seed_default_equipment
        from app.utils.facility_time import facility_today

        with self.SessionLocal() as db:
            ensure_default_calibrations(db)
            seed_default_equipment(db)
            db.commit()

        # A) Fresh Rev.02 (enforced=True) sample: legacy endpoints CANNOT bypass Rev.02 gates!
        r_new = self.client.post(
            "/api/v1/samples",
            headers=self._hdr("esra"),
            json={
                "glp_type": "GLP",
                "sponsor_name": "Guard Firma",
                "billing_company": "Guard Firma",
                "requested_analysis": "İntrakütanöz Reaktivite — ISO 10993-23",
                "test_item_name": "Guard Jel",
            },
        )
        self.assertEqual(r_new.status_code, 201, r_new.text)
        sid = r_new.json()["id"]
        self.client.put(f"/api/v1/samples/{sid}/study-code", headers=self._hdr("umut"), json={"study_code": "GLP2026-GRD01"})
        with self.SessionLocal() as db:
            s_obj = db.get(SampleRecord, sid)
            s_obj.study_director_name = "Ezgi Çalışma Yöneticisi"
            db.commit()

        # Legacy /workflow/3 -> 403 for SD, 409 for Emine/SYSADMIN on Rev.02
        self.assertEqual(
            self.client.post(f"/api/v1/samples/{sid}/workflow/3", headers=self._hdr("ezgi"), json={"action": "order", "order_date": facility_today().isoformat()}).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/samples/{sid}/workflow/3", headers=self._hdr("emine"), json={"action": "order", "order_date": facility_today().isoformat()}).status_code,
            409,
        )
        # Legacy /workflow/9 and /workflow/11 -> 409 on Rev.02
        self.assertEqual(
            self.client.post(f"/api/v1/samples/{sid}/workflow/9", headers=self._hdr("yigit"), json={"action": "complete"}).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/samples/{sid}/workflow/11", headers=self._hdr("ezgi"), json={"action": "sign", "approver": "CY"}).status_code,
            409,
        )
        # Legacy PUT /samples/{id} protected fields -> 409 on Rev.02
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=self._hdr("yigit"),
                json={"draft_report_entry_date": facility_today().isoformat(), "draft_report_entry_type": "actual"},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=self._hdr("yigit"),
                json={"payment_status": "Ödeme yapıldı."},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=self._hdr("yigit"),
                json={"animal_consumable_status": "Teslim alındı"},
            ).status_code,
            409,
        )
        # Legacy POST /samples/{id}/plan BEFORE Step 11 + Step 12 -> 409 on Rev.02!
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{sid}/plan",
                headers=self._hdr("yigit"),
                json={"start_date": "2027-06-07"},
            ).status_code,
            409,
        )

        # B) Pre-Rev.02 grandfathered sample (enforced=False): legacy endpoints KEEP working!
        with self.SessionLocal() as db:
            legacy = SampleRecord(
                study_code="GLP2026-LEG07",
                official_study_code="GLP2026-LEG07",
                glp_type="GLP",
                template_code="ISO_10993_23_IC",
                sponsor_name="Eski Sponsor",
                test_item_name="Eski Ürün",
                requested_analysis="İntrakütanöz Reaktivite — ISO 10993-23",
                study_director_name="Ezgi Çalışma Yöneticisi",
                stored_status="PLANNED",
                workflow={},
            )
            db.add(legacy)
            db.commit()
            leg_id = legacy.id

        r_leg_plan = self.client.post(
            f"/api/v1/samples/{leg_id}/plan",
            headers=self._hdr("yigit"),
            json={"start_date": "2027-06-07"},
        )
        self.assertEqual(r_leg_plan.status_code, 200, r_leg_plan.text)
        r_leg_9 = self.client.post(
            f"/api/v1/samples/{leg_id}/workflow/9",
            headers=self._hdr("yigit"),
            json={"action": "complete"},
        )
        self.assertEqual(r_leg_9.status_code, 200, r_leg_9.text)
        r_leg_11 = self.client.post(
            f"/api/v1/samples/{leg_id}/workflow/11",
            headers=self._hdr("ezgi"),
            json={"action": "sign", "approver": "CY"},
        )
        self.assertEqual(r_leg_11.status_code, 200, r_leg_11.text)

    def test_08_code_review_regressions_step05_contract_audit_redaction_and_bypass_guards(self):
        """Regression suite for all Critical & Important findings from the independent pro code review."""
        from datetime import timedelta
        from app.models.sample import SampleShipment
        from app.utils.facility_time import facility_today

        # 1. Create a Rev.02 sample and advance to Step 05
        r_new = self.client.post(
            "/api/v1/samples",
            headers=self._hdr("esra"),
            json={
                "glp_type": "GLP",
                "quote_no": "T26-CR08",
                "sponsor_name": "CR08 Medikal",
                "test_item_name": "CR08 İmplant",
                "requested_analysis": "İntrakütanöz Reaktivite — ISO 10993-23",
                "sales_manager": "Esra Satış",
            },
        )
        self.assertEqual(r_new.status_code, 201, r_new.text)
        sid = r_new.json()["id"]

        # C3: PUT /samples/{id} MUST reject lab_arrival_date, Edirne sample_status, and sales_delivery_confirmation!
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=self._hdr("yigit"),
                json={"lab_arrival_date": "2020-01-01"},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=self._hdr("yigit"),
                json={"sample_status": "Edirne'de teslim alındı"},
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.put(
                f"/api/v1/samples/{sid}",
                headers=self._hdr("yigit"),
                json={"sales_delivery_confirmation": "draft_sent_no_payment_hold"},
            ).status_code,
            409,
        )

        # C6 & I11: SD-only planner MUST NOT plan an unassigned sample via /samples/{id}/plan or /planning/schedule-study!
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{sid}/plan",
                headers=self._hdr("ezgi"),
                json={"start_date": "2027-07-05"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/planning/schedule-study",
                headers=self._hdr("ezgi"),
                json={
                    "sample_id": sid,
                    "template_code": "ISO_10993_23_IC",
                    "acclimatization_start_date": "2027-07-05",
                    "study_director_id": self.users["ezgi"],
                },
            ).status_code,
            403,
        )

        # Fast-forward Steps 01-04 so Step 05 is unlocked
        with self.SessionLocal() as db:
            ship = db.get(SampleShipment, sid)
            data = dict(ship.data or {})
            rev01 = dict(data.get("rev01") or {})
            steps = dict(rev01.get("steps") or {})
            for k in ("01", "02", "03", "04"):
                steps[k] = {"done": True}
            rev01["steps"] = steps
            data["rev01"] = rev01
            ship.data = data
            db.commit()

        # C1 & I2: Step 05 contract for Emine vs Sales vs Ezgi
        st_emine = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("emine")).json()
        self.assertTrue(len(st_emine.get("available_study_directors") or []) >= 2)
        s05_emine = next(s for s in st_emine["steps"] if s["key"] == "05")
        self.assertTrue(len(s05_emine["data"].get("available_study_directors") or []) >= 2)

        st_esra = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("esra")).json()
        self.assertNotIn("available_study_directors", st_esra)
        s05_esra = next(s for s in st_esra["steps"] if s["key"] == "05")
        self.assertFalse(s05_esra["visible_in_stepper"])
        self.assertNotIn("test_periods", s05_esra["data"])
        self.assertNotIn("available_study_directors", s05_esra["data"])

        # Emine assigns Ezgi -> Ezgi sees can_submit_months=True & status=AWAITING_SD_DATES
        rev = st_emine["revision"]
        r_a = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={"revision": rev, "step05_action": "assign_sd", "target_sample_id": sid, "assigned_sd_id": self.users["ezgi"]},
        )
        self.assertEqual(r_a.status_code, 200, r_a.text)
        rev = r_a.json()["revision"]

        st_ezgi = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("ezgi")).json()
        tp_ezgi = next(s for s in st_ezgi["steps"] if s["key"] == "05")["data"]["test_periods"][0]
        self.assertEqual(tp_ezgi["status"], "AWAITING_SD_DATES")
        self.assertTrue(tp_ezgi["can_submit_months"])
        self.assertFalse(tp_ezgi["can_approve"])
        # I1: Ezgi (no visibility.financials) sees payment_completed masked to None and invoice_reminder_due=False!
        s10_ezgi = next(s for s in st_ezgi["steps"] if s["key"] == "10")
        self.assertIsNone((s10_ezgi.get("data") or {}).get("payment_completed"))
        self.assertIsNone((s10_ezgi.get("data") or {}).get("payment_completed_stamp"))
        self.assertFalse((s10_ezgi.get("data") or {}).get("invoice_reminder_due"))

        # Ezgi submits months -> Emine sees can_approve=True -> Emine approves -> Step 05 done=True
        r_sub = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("ezgi"),
            json={"revision": rev, "step05_action": "submit_months", "target_sample_id": sid, "tentative_start_month": "2027-03", "tentative_end_month": "2027-04"},
        )
        self.assertEqual(r_sub.status_code, 200, r_sub.text)
        rev = r_sub.json()["revision"]
        st_emine2 = self.client.get(f"/api/v1/samples/{sid}/sales-ops", headers=self._hdr("emine")).json()
        tp_emine2 = next(s for s in st_emine2["steps"] if s["key"] == "05")["data"]["test_periods"][0]
        self.assertTrue(tp_emine2["can_approve"])
        self.assertEqual(tp_emine2["tentative_start_month_tr"], "03.2027")

        r_ok = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={"revision": rev, "step05_action": "approve", "target_sample_id": sid},
        )
        self.assertEqual(r_ok.status_code, 200, r_ok.text)
        self.assertTrue(next(s for s in r_ok.json()["steps"] if s["key"] == "05")["done"])
        rev = r_ok.json()["revision"]

        # I10: Reassigning an APPROVED test to Ayse MUST reset approval back to AWAITING_SD_DATES!
        r_re = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={"revision": rev, "step05_action": "assign_sd", "target_sample_id": sid, "assigned_sd_id": self.users["ayse"]},
        )
        self.assertEqual(r_re.status_code, 200, r_re.text)
        s05_re = next(s for s in r_re.json()["steps"] if s["key"] == "05")
        self.assertFalse(s05_re["done"])
        self.assertEqual(s05_re["data"]["test_periods"][0]["status"], "AWAITING_SD_DATES")
        rev = r_re.json()["revision"]

        # Re-approve Ayse, then C5: adding a second test persists Step 05 done=False on disk!
        r_sub2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("ayse"),
            json={"revision": rev, "step05_action": "submit_months", "target_sample_id": sid, "tentative_start_month": "2027-03", "tentative_end_month": "2027-04"},
        )
        rev = r_sub2.json()["revision"]
        r_ok2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/05",
            headers=self._hdr("emine"),
            json={"revision": rev, "step05_action": "approve", "target_sample_id": sid},
        )
        self.assertTrue(next(s for s in r_ok2.json()["steps"] if s["key"] == "05")["done"])

        r_add = self.client.post(
            f"/api/v1/samples/{sid}/add-test",
            headers=self._hdr("esra"),
            json={"analysis": "Sitotoksisite Testi", "method": "EN ISO 10993-5"},
        )
        self.assertEqual(r_add.status_code, 200, r_add.text)
        with self.SessionLocal() as db:
            ship_after = db.get(SampleShipment, sid)
            s05_disk = ship_after.data["rev01"]["steps"]["05"]
            self.assertFalse(s05_disk["done"], "C5: Adding test MUST persist Step 05 done=False on disk")
            self.assertEqual(len(s05_disk["test_periods"]), 2)

        # Complete Step 08/09 -> C7: Re-triggering Edirne receipt returns 409; C5: add-test after Step 08 returns 409!
        with self.SessionLocal() as db:
            import copy as _cp
            from sqlalchemy.orm.attributes import flag_modified as _fm
            ship = db.get(SampleShipment, sid)
            data = _cp.deepcopy(ship.data)
            for k in ("05", "06", "07", "08"):
                data["rev01"]["steps"][k] = {"done": True}
            ship.data = data
            _fm(ship, "data")
            ship.revision = int(ship.revision or 0) + 1
            db.commit()
            rev_s09 = ship.revision

        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{sid}/add-test",
                headers=self._hdr("esra"),
                json={"analysis": "Akut Sistemik Toksisite", "method": "ISO 10993-11"},
            ).status_code,
            409,
        )
        r_ed1 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09",
            headers=self._hdr("koray"),
            json={"revision": rev_s09, "approval_slot": "edirne_receipt"},
        )
        self.assertEqual(r_ed1.status_code, 200, r_ed1.text)
        rev_s09 = r_ed1.json()["revision"]
        # Re-triggering Edirne receipt -> 409!
        r_ed2 = self.client.post(
            f"/api/v1/samples/{sid}/sales-ops/step/09",
            headers=self._hdr("koray"),
            json={"revision": rev_s09, "approval_slot": "edirne_receipt"},
        )
        self.assertEqual(r_ed2.status_code, 409)

        # C2 + I4 + I6: Step 13 future date -> 422; no stored_name UUID leaked; AuditLog hides Step 13 from non-Emine!
        child_ic = next(c for c in r_add.json()["test_records"] if "10993-23" in (c.get("requested_analysis") or ""))
        cid = child_ic["id"]
        with self.SessionLocal() as db:
            ch_rec = db.get(SampleRecord, cid)
            ch_rec.study_director_name = "Ezgi Çalışma Yöneticisi"
            db.commit()

        l_st = self.client.get(f"/api/v1/samples/{cid}/lab-ops", headers=self._hdr("koray")).json()
        l_rev = l_st["revision"]
        r_11 = self.client.post(
            f"/api/v1/samples/{cid}/lab-ops/step/11",
            headers=self._hdr("koray"),
            json={"revision": l_rev, "test_item_code": "TIC-CR08", "complete": True},
        )
        self.assertEqual(r_11.status_code, 200, r_11.text)
        l_rev = r_11.json()["revision"]

        import pymupdf
        doc = pymupdf.open()
        doc.new_page()
        pdf_bytes = doc.tobytes()
        doc.close()

        r_12f = self.client.post(
            f"/api/v1/samples/{cid}/lab-ops/step/12/files/ethics_approval_doc",
            headers=self._hdr("ezgi"),
            data={"revision": str(l_rev)},
            files={"file": ("ethics.pdf", pdf_bytes, "application/pdf")},
        )
        self.assertEqual(r_12f.status_code, 200, r_12f.text)
        l_rev = r_12f.json()["revision"]
        # I6: stored_name MUST NOT be exposed in public file metadata!
        s12_data = next(s for s in r_12f.json()["steps"] if s["key"] == "12")["data"]
        self.assertNotIn("stored_name", s12_data["file"])

        r_12 = self.client.post(
            f"/api/v1/samples/{cid}/lab-ops/step/12",
            headers=self._hdr("ezgi"),
            json={"revision": l_rev, "study_title": "CR08 Etik Onaylı Çalışma", "committee_ref": "2026/CR-08", "complete": True},
        )
        self.assertEqual(r_12.status_code, 200, r_12.text)
        l_rev = r_12.json()["revision"]
        self.assertEqual(next(s for s in r_12.json()["steps"] if s["key"] == "12")["data"]["committee_ref"], "2026/CR-08")

        # I5: Uploading ethics doc AFTER Step 12 done -> 409!
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{cid}/lab-ops/step/12/files/ethics_approval_doc",
                headers=self._hdr("ezgi"),
                data={"revision": str(l_rev)},
                files={"file": ("ethics2.pdf", pdf_bytes, "application/pdf")},
            ).status_code,
            409,
        )

        # I4: Future animal order date -> 422!
        tomorrow = (facility_today() + timedelta(days=1)).isoformat()
        self.assertEqual(
            self.client.post(
                f"/api/v1/samples/{cid}/lab-ops/step/13",
                headers=self._hdr("emine"),
                json={"revision": l_rev, "phase": "order", "order_date": tomorrow, "estimated_delivery_days": 5},
            ).status_code,
            422,
        )

        # Valid Step 13A order -> creates LAB_OPS_STEP_13_ANIMAL_ORDER audit row
        r_13a = self.client.post(
            f"/api/v1/samples/{cid}/lab-ops/step/13",
            headers=self._hdr("emine"),
            json={"revision": l_rev, "phase": "order", "order_date": facility_today().isoformat(), "estimated_delivery_days": 5},
        )
        self.assertEqual(r_13a.status_code, 200, r_13a.text)

        # C2: Grant ezgi temporary visibility.audit_logs override -> GET /audit-logs?q=ANIMAL MUST return 0 rows!
        with self.SessionLocal() as db:
            ez_u = db.get(User, self.users["ezgi"])
            ez_u.custom_capability_permissions = {"visibility.audit_logs": "ALLOW"}
            db.commit()
        r_aud_ezgi = self.client.get("/api/v1/audit-logs?q=ANIMAL", headers=self._hdr("ezgi"))
        self.assertEqual(r_aud_ezgi.status_code, 200, r_aud_ezgi.text)
        self.assertEqual(r_aud_ezgi.json()["total"], 0)
        self.assertEqual(r_aud_ezgi.json()["items"], [])

        # SYSADMIN sees the animal audit row with Turkish label (I14)!
        r_aud_admin = self.client.get("/api/v1/audit-logs?q=ANIMAL", headers=self._hdr("yigit"))
        self.assertEqual(r_aud_admin.status_code, 200, r_aud_admin.text)
        self.assertGreaterEqual(r_aud_admin.json()["total"], 1)
        self.assertTrue(
            any("Hayvan Siparişi" in (it.get("action_label") or "") for it in r_aud_admin.json()["items"]),
            r_aud_admin.json()["items"],
        )
        # Unfiltered audit feed for Ezgi MUST also contain zero animal order / delivery rows or values
        r_aud_ezgi_all = self.client.get("/api/v1/audit-logs?page_size=100", headers=self._hdr("ezgi"))
        self.assertEqual(r_aud_ezgi_all.status_code, 200, r_aud_ezgi_all.text)
        ezgi_feed_str = str(r_aud_ezgi_all.json()["items"])
        self.assertNotIn("LAB_OPS_STEP_13", ezgi_feed_str)
        self.assertNotIn("Hayvan siparişi", ezgi_feed_str)


atexit.register(TMP.cleanup)
if __name__ == "__main__":
    unittest.main()
