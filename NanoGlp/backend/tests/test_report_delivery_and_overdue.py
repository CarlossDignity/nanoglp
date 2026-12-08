import atexit
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import openpyxl
from fastapi.testclient import TestClient

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_report_delivery_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(TMP.name).as_posix()}/test.db"
os.environ["UPLOAD_DIR"] = str(Path(TMP.name) / "uploads")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal, engine
from app.main import app
from app.models.audit_log import AuditLog
from app.models.raw_data_verification import RawDraftApproval
from app.models.role_permission import ensure_default_role_permissions
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.user import User
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel
from app.services import sample_service as ss
from app.services.report_reconciliation import build_report_reconciliation_preview
from app.utils.security import get_password_hash

atexit.register(engine.dispose)

REF_DATE = date(2026, 12, 8)


def _excel_wf(serial_no: int, item: str, draft_iso: str, exp_end_iso: str, final_iso=None):
    return {
        "_legacy_ongoing": True,
        "4": {"done": True, "marker": "+", "source": "excel"},
        "7": {"done": True, "marker": "+", "source": "excel"},
        "8": {"done": True, "marker": "+", "source": "excel"},
        "9": {"done": False, "marker": "-", "source": "excel"},
        "10": {"done": False, "marker": "-", "source": "excel"},
        "11": {"done": False, "marker": "-", "source": "excel"},
        "_excel_source": {
            "serial_no": serial_no,
            "glp_type": "GLP",
            "test_item_name": item,
            "experiment_end_date": exp_end_iso,
            "planned_end": exp_end_iso,
            "draft_report_date": draft_iso,
            "final_report_date": final_iso,
            "stored_status": "ONGOING",
            "raw_status_text": "Devem eden/On going",
        },
    }


class ReportDeliveryAndOverdueTests(unittest.TestCase):
    def setUp(self):
        reset_schema()
        self.db = SessionLocal()
        self.addCleanup(self.db.close)
        ensure_default_role_permissions(self.db)
        self.people = {u.username: u for u in seed_personnel(self.db)}
        pwd = get_password_hash(DEFAULT_PASSWORD)
        self.planner = User(
            username="planner_rd",
            full_name="Plan Hazırlayan",
            email="planner.rd@nanolab.com.tr",
            role="PLAN_PREPARER",
            hashed_password=pwd,
            is_active=True,
        )
        self.vet = User(
            username="vet_rd",
            full_name="Vet RD",
            email="vet.rd@nanolab.com.tr",
            role="VET",
            hashed_password=pwd,
            is_active=True,
        )
        self.db.add_all([self.planner, self.vet])
        self.db.commit()
        self.client = TestClient(app)

    def _login(self, username: str) -> dict:
        r = self.client.post("/api/v1/auth/login", json={"username": username, "password": DEFAULT_PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def test_08_12_2026_excel_delivered_draft_vs_truly_overdue_and_customer_approval(self):
        admin_hdr = self._login("admin")
        sd = self.people["ezgi"]

        # GLP2026-075 & GLP2026-076: Excel GLP Medikal rows 20-21 (T=30.11.2026, U=04.12.2026, W=-)
        s75 = SampleRecord(
            serial_no=13,
            study_code="GLP2026-075",
            glp_type="GLP",
            template_code="ISO_10993_5_CYTO",
            test_item_name="MERKEN CaHA+HA",
            sponsor_name="ELİSA TIBBİ GEREÇLER SAN. A.Ş.",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            raw_status_text="Devem eden/On going",
            planned_start=date(2026, 11, 6),
            planned_end=date(2026, 11, 30),
            experiment_start_date=date(2026, 11, 16),
            experiment_end_date=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 4),
            final_report_date=None,
            workflow=_excel_wf(13, "MERKEN CaHA+HA", "2026-12-04", "2026-11-30"),
        )
        s76 = SampleRecord(
            serial_no=14,
            study_code="GLP2026-076",
            glp_type="GLP",
            template_code="ISO_10993_5_CYTO",
            test_item_name="MERKEN PLLA+HA",
            sponsor_name="ELİSA TIBBİ GEREÇLER SAN. A.Ş.",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            raw_status_text="Devem eden/On going",
            planned_start=date(2026, 11, 6),
            planned_end=date(2026, 11, 30),
            experiment_start_date=date(2026, 11, 16),
            experiment_end_date=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 4),
            final_report_date=None,
            workflow=_excel_wf(14, "MERKEN PLLA+HA", "2026-12-04", "2026-11-30"),
        )
        # Truly overdue undelivered draft (real due date 03.12.2026 < 08.12.2026, NOT delivered)
        s91 = SampleRecord(
            serial_no=15,
            study_code="GLP2026-091",
            glp_type="GLP",
            template_code="ISO_10993_23_IC",
            test_item_name="Geciken Numune",
            sponsor_name="Demo Sponsor",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            planned_start=date(2026, 11, 20),
            planned_end=date(2026, 11, 30),
            experiment_end_date=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 3),
            final_report_date=None,
            workflow={"9": {"done": False}, "_report_delivery": {"draft_due_date": "2026-12-03"}},
        )
        # Draft delivered + customer approved, final NOT sent
        st92 = Study(
            study_code="GLP2026-092",
            title="Customer Approved Study",
            test_type="IC",
            guideline="ISO 10993-23",
            template_code="ISO_10993_23_IC",
            sponsor_name="Demo Sponsor",
            test_item_name="Onaylı Numune",
            study_director_id=sd.id,
            status=StudyStatus.IN_PROGRESS,
            acclimatization_start_date=date(2026, 11, 20),
            target_end_date=date(2026, 11, 30),
        )
        self.db.add(st92)
        self.db.flush()
        self.db.add(
            RawDraftApproval(
                study_id=st92.id,
                draft_version=1,
                draft_fingerprint="f" * 64,
                internal_verification_ready=True,
                customer_approved=True,
                customer_approver_name="Sponsor Yetkilisi",
                customer_approval_ref="MAIL-092",
                customer_approved_at=datetime(2026, 12, 6, 10, 0),
                recorded_by_id=self.people["admin"].id,
                recorded_by_name=self.people["admin"].full_name,
            )
        )
        s92 = SampleRecord(
            serial_no=16,
            study_code="GLP2026-092",
            glp_type="GLP",
            template_code="ISO_10993_23_IC",
            test_item_name="Onaylı Numune",
            sponsor_name="Demo Sponsor",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            planned_start=date(2026, 11, 20),
            planned_end=date(2026, 11, 30),
            experiment_end_date=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 4),
            final_report_date=None,
            workflow={
                "9": {"done": True, "done_by": sd.full_name, "done_at": "2026-12-04T11:00:00"},
                "_report_delivery": {"draft_delivered_date": "2026-12-04", "draft_due_date": "2026-12-03"},
            },
        )
        self.db.add_all([s75, s76, s91, s92])
        self.db.commit()

        with (
            patch("app.services.sample_service.facility_today", return_value=REF_DATE),
            patch("app.api.v1.planning.facility_today", return_value=REF_DATE),
        ):
            list_resp = self.client.get("/api/v1/samples", headers=admin_hdr)
            self.assertEqual(list_resp.status_code, 200, list_resp.text)
            payload = list_resp.json()
            by_code = {i["study_code"]: i for i in payload["items"]}

            # 1) GLP2026-075 & GLP2026-076: delivered 04.12.2026, final empty, Müşteri incelemesinde, NOT overdue
            for code in ("GLP2026-075", "GLP2026-076"):
                row = by_code[code]
                self.assertEqual(row["dates"]["draft_report"], "2026-12-04")
                self.assertIsNone(row["dates"]["final_report"], f"{code} must not fabricate end+7/draft+4 final date")
                self.assertEqual(row["ongoing_phase"], "CUSTOMER_REVIEW")
                self.assertEqual(row["ongoing_phase_label"], "Müşteri incelemesinde")
                self.assertFalse(row["is_draft_report_overdue"])
                self.assertFalse(row["is_overdue"])
                self.assertEqual(row["overdue_reasons"], [])
                self.assertTrue(row["report_status"]["draft_delivered"])
                self.assertFalse(row["report_status"]["customer_approved"])
                self.assertFalse(row["report_status"]["final_sent"])

                detail = self.client.get(f"/api/v1/samples/{row['id']}", headers=admin_hdr).json()
                step9 = next(w for w in detail["workflow"] if w["no"] == 9)
                step11 = next(w for w in detail["workflow"] if w["no"] == 11)
                self.assertTrue(step9["done"])
                self.assertFalse(step9["overdue"])
                self.assertFalse(step9["can_edit"], "Excel-confirmed draft must not ask for redundant button press")
                self.assertEqual(step9["done_at"], "2026-12-04")
                self.assertNotEqual(step9.get("marker"), "-")
                self.assertFalse(step11["done"])
                self.assertFalse(step11["overdue"])
                self.assertIsNone(step11["due_date"])

            # 2) Truly overdue undelivered draft remains in overdue counters
            row91 = by_code["GLP2026-091"]
            self.assertFalse(row91["report_status"]["draft_delivered"])
            self.assertIsNone(row91["dates"]["draft_report"])
            self.assertEqual(row91["dates"]["draft_due"], "2026-12-03")
            self.assertIsNone(row91["dates"]["final_report"])
            self.assertTrue(row91["is_draft_report_overdue"])
            self.assertTrue(row91["is_overdue"])

            # 3) Customer approval alone does NOT mark final report as sent or study COMPLETED
            row92 = by_code["GLP2026-092"]
            self.assertEqual(row92["status"], "ONGOING")
            self.assertTrue(row92["report_status"]["draft_delivered"])
            self.assertTrue(row92["report_status"]["customer_approved"])
            self.assertFalse(row92["report_status"]["final_sent"])
            self.assertIsNone(row92["dates"]["final_report"])
            self.assertEqual(row92["ongoing_phase"], "CUSTOMER_APPROVED")
            self.assertFalse(row92["is_overdue"])

            # 4) SampleTracking summary and Executive Dashboard summary match 100%
            s_sum = payload["summary"]
            dash = self.client.get("/api/v1/planning/summary", headers=admin_hdr).json()
            self.assertEqual(s_sum["ongoing_overdue_draft"], 1)
            self.assertEqual(s_sum["overdue"], 1)
            self.assertEqual(s_sum["ongoing_in_customer_review"], 3)
            self.assertEqual(dash["ongoing_overdue_draft"], s_sum["ongoing_overdue_draft"])
            self.assertEqual(dash["overdue_samples"], s_sum["overdue"])
            self.assertEqual(dash["ongoing_in_customer_review"], s_sum["ongoing_in_customer_review"])
            self.assertEqual(dash["ongoing_in_reporting"], s_sum["ongoing_in_reporting"])

    def test_replanning_preserves_actual_delivered_draft_and_never_fabricates_final(self):
        sd = self.people["ezgi"]
        sample = SampleRecord(
            study_code="GLP2026-RPL1",
            glp_type="GLP",
            template_code="ISO_10993_23_IC",
            test_item_name="Replan Protected Item",
            sponsor_name="Demo Sponsor",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            planned_start=date(2026, 11, 10),
            planned_end=date(2026, 11, 25),
            draft_report_date=date(2026, 12, 4),
            final_report_date=None,
            workflow={
                "9": {"done": True, "done_by": sd.full_name, "done_at": "2026-12-04T10:00:00"},
                "_report_delivery": {"draft_delivered_date": "2026-12-04"},
            },
        )
        self.db.add(sample)
        self.db.commit()

        ss.sync_replan_report_dates(self.db, sample, date(2026, 12, 20))
        self.db.commit()
        self.db.refresh(sample)
        self.assertEqual(sample.draft_report_date, date(2026, 12, 4), "Actual delivered draft date must not be overwritten")
        self.assertIsNone(sample.final_report_date, "Final report date must never be fabricated on replanning")

        # Also test undelivered sample: replanning sets draft_due_date only, does NOT mark delivered or fabricate final
        undelivered = SampleRecord(
            study_code="GLP2026-RPL2",
            glp_type="GLP",
            template_code="ISO_10993_23_IC",
            test_item_name="Undelivered Item",
            sponsor_name="Demo Sponsor",
            study_director_name=sd.full_name,
            stored_status="PLANNED",
            workflow={},
        )
        self.db.add(undelivered)
        self.db.commit()
        ss.sync_replan_report_dates(self.db, undelivered, date(2026, 12, 20))
        self.db.commit()
        state = ss.resolve_report_delivery_state(self.db, undelivered, None, today=date(2026, 12, 25))
        self.assertFalse(state["draft_delivered"])
        self.assertEqual(state["draft_due_date"], date(2026, 12, 23))
        self.assertIsNone(undelivered.final_report_date)
        self.assertTrue(state["draft_overdue"])

    def test_readonly_excel_reconciliation_preview_classifies_clean_conflict_and_manual_edits(self):
        xlsx_path = Path(TMP.name) / "ref_study_status.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "GLP Medikal "
        # Header at row 7
        ws.cell(7, 8, "ÇALIŞMA KODU")
        ws.cell(7, 20, "Test Bitiş Tarihi")
        ws.cell(7, 21, "Taslak Rapor Teslim Tarihi")
        ws.cell(7, 23, "Final Rapor Gönderim Tarihi")
        ws.cell(7, 25, "Durum")
        # Row 8: GLP2026-075 clean Excel delivered draft, final empty
        ws.cell(8, 8, "GLP2026-075"); ws.cell(8, 20, date(2026, 11, 30)); ws.cell(8, 21, date(2026, 12, 4)); ws.cell(8, 23, "-"); ws.cell(8, 25, "Devam eden/On going")
        # Row 9: GLP2026-081 future draft target (> 08.12.2026) -> KEEP_TARGET_ONLY
        ws.cell(9, 8, "GLP2026-081"); ws.cell(9, 20, date(2026, 12, 12)); ws.cell(9, 21, date(2026, 12, 15)); ws.cell(9, 23, "-"); ws.cell(9, 25, "Devam eden/On going")
        # Row 10: GLP2026-099 conflict with DB manual edit -> MANUAL_REVIEW
        ws.cell(10, 8, "GLP2026-099"); ws.cell(10, 20, date(2026, 11, 20)); ws.cell(10, 21, date(2026, 11, 25)); ws.cell(10, 23, "-"); ws.cell(10, 25, "Devam eden/On going")
        wb.save(xlsx_path)

        s75 = SampleRecord(
            study_code="GLP2026-075", stored_status="ONGOING", planned_end=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 4), final_report_date=None,
            workflow=_excel_wf(1, "Item 75", "2026-12-04", "2026-11-30"),
        )
        s81 = SampleRecord(
            study_code="GLP2026-081", stored_status="ONGOING", planned_end=date(2026, 12, 12),
            draft_report_date=date(2026, 12, 15), final_report_date=None,
            workflow=_excel_wf(2, "Item 81", "2026-12-15", "2026-12-12"),
        )
        s99 = SampleRecord(
            study_code="GLP2026-099", stored_status="ONGOING", planned_end=date(2026, 11, 20),
            draft_report_date=date(2026, 11, 28), final_report_date=None,
            workflow=_excel_wf(3, "Item 99", "2026-11-25", "2026-11-20"),
        )
        s_calc = SampleRecord(
            study_code="GLP2026-CALC", stored_status="ONGOING", planned_end=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 3), final_report_date=None, workflow={},
        )
        self.db.add_all([s75, s81, s99, s_calc])
        self.db.flush()
        self.db.add(AuditLog(user_id=self.people["admin"].id, entity_name="SampleRecord", entity_id=s99.id, action="UPDATE_SAMPLE", reason="Manual edit"))
        self.db.commit()

        preview = build_report_reconciliation_preview(self.db, xlsx_path, reference_date=REF_DATE)
        by_code = {e["study_code"]: e for e in preview["entries"]}
        self.assertEqual(by_code["GLP2026-075"]["action"], "UPDATE_CONFIRMED_EXCEL_DELIVERY")
        self.assertEqual(by_code["GLP2026-081"]["action"], "KEEP_TARGET_ONLY")
        self.assertEqual(by_code["GLP2026-099"]["action"], "MANUAL_REVIEW")
        self.assertEqual(by_code["GLP2026-CALC"]["action"], "KEEP_TARGET_ONLY")
        # Strictly read-only: DB row workflow was NOT mutated
        self.db.refresh(s75)
        self.assertFalse((s75.workflow or {}).get("9", {}).get("done"))


if __name__ == "__main__":
    unittest.main()
