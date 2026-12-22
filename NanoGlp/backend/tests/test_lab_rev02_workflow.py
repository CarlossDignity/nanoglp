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

        # Audit log redaction masks Step 13 animal details for a delegated audit viewer lacking animal_order
        with self.SessionLocal() as db:
            ezgi = db.get(User, self.users["ezgi"])
            from app.utils.security import enrich_user_with_permissions
            enrich_user_with_permissions(ezgi, db)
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
            redacted_items = redaction.redact_audit_items(raw_items, ezgi)
            self.assertEqual(redacted_items[0]["changes"][0]["new"], "[Gizli]")
            self.assertIn("maskelendi", redacted_items[0]["reason"])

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

        # Serialized sample displays ONGOING + "Rapor Aşamasında"
        r_get = self.client.get(f"/api/v1/samples/{sid}", headers=self._hdr("emine"))
        self.assertEqual(r_get.status_code, 200, r_get.text)
        self.assertEqual(r_get.json()["status"], "ONGOING")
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



atexit.register(TMP.cleanup)
if __name__ == "__main__":
    unittest.main()
