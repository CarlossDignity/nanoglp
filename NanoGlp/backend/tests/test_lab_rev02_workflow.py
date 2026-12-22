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
                ("selin", "Selin QA", ["QA"]),
                ("umut", "Umut TBY", ["PLANNING_COORDINATOR", "GLPTOTLP"]),
                ("tek1", "Teknisyen 1", ["TECHNICIAN"]),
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


atexit.register(TMP.cleanup)
if __name__ == "__main__":
    unittest.main()
