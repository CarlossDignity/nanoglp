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
from app.services.report_reconciliation import build_report_reconciliation_preview, match_excel_workflow_row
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

            # 3) Customer approval alone does NOT mark final report as sent or study COMPLETED (stays in top-level REPORTING)
            row92 = by_code["GLP2026-092"]
            self.assertEqual(row92["status"], "REPORTING")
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

    def test_081_planned_target_does_not_auto_deliver_and_becomes_overdue_on_dec_16_while_075_076_stay_delivered(self):
        admin_hdr = self._login("admin")
        sd = self.people["ezgi"]
        sd_hdr = self._login("ezgi")
        s75 = SampleRecord(
            study_code="GLP2026-075",
            glp_type="GLP",
            template_code="ISO_10993_5_CYTO",
            test_item_name="MERKEN CaHA+HA",
            sponsor_name="ELİSA",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            planned_start=date(2026, 11, 6),
            planned_end=date(2026, 11, 30),
            experiment_end_date=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 4),
            final_report_date=None,
            workflow=_excel_wf(13, "MERKEN CaHA+HA", "2026-12-04", "2026-11-30"),
        )
        s76 = SampleRecord(
            study_code="GLP2026-076",
            glp_type="GLP",
            template_code="ISO_10993_5_CYTO",
            test_item_name="MERKEN PLLA+HA",
            sponsor_name="ELİSA",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            planned_start=date(2026, 11, 6),
            planned_end=date(2026, 11, 30),
            experiment_end_date=date(2026, 11, 30),
            draft_report_date=date(2026, 12, 4),
            final_report_date=None,
            workflow=_excel_wf(14, "MERKEN PLLA+HA", "2026-12-04", "2026-11-30"),
        )
        s81 = SampleRecord(
            study_code="GLP2026-081",
            glp_type="GLP",
            template_code="ISO_10993_10_SENS",
            test_item_name="Vakum Yardımlı Abdomen Kapama Seti",
            sponsor_name="DB Medikal",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            planned_start=date(2026, 11, 11),
            planned_end=date(2026, 12, 12),
            experiment_end_date=date(2026, 12, 12),
            draft_report_date=date(2026, 12, 15),
            final_report_date=None,
            workflow=_excel_wf(17, "Vakum Yardımlı", "2026-12-15", "2026-12-12"),
        )
        self.db.add_all([s75, s76, s81])
        self.db.commit()

        # On 08.12.2026: 075 & 076 are confirmed delivered (04.12); 081 is planned for 15.12 and NOT overdue
        with patch.object(ss, "facility_today", return_value=date(2026, 12, 8)):
            resp_dec8 = self.client.get("/api/v1/samples/", headers=admin_hdr).json()
            by_code_8 = {i["study_code"]: i for i in resp_dec8["items"]}
            for code in ("GLP2026-075", "GLP2026-076"):
                self.assertTrue(by_code_8[code]["report_status"]["draft_delivered"])
                self.assertEqual(by_code_8[code]["dates"]["draft_report"], "2026-12-04")
                self.assertFalse(by_code_8[code]["is_draft_report_overdue"])
            self.assertFalse(by_code_8["GLP2026-081"]["report_status"]["draft_delivered"])
            self.assertIsNone(by_code_8["GLP2026-081"]["dates"]["draft_report"])
            self.assertEqual(by_code_8["GLP2026-081"]["dates"]["draft_due"], "2026-12-15")
            self.assertFalse(by_code_8["GLP2026-081"]["is_draft_report_overdue"])
            self.assertEqual(resp_dec8["summary"]["ongoing_overdue_draft"], 0)

        # On 15.12.2026 (due day itself): 081 is still NOT delivered and NOT yet overdue
        with patch.object(ss, "facility_today", return_value=date(2026, 12, 15)):
            resp_dec15 = self.client.get("/api/v1/samples/", headers=admin_hdr).json()
            by_code_15 = {i["study_code"]: i for i in resp_dec15["items"]}
            self.assertFalse(by_code_15["GLP2026-081"]["report_status"]["draft_delivered"])
            self.assertEqual(by_code_15["GLP2026-081"]["dates"]["draft_due"], "2026-12-15")
            self.assertFalse(by_code_15["GLP2026-081"]["is_draft_report_overdue"])

        # On 16.12.2026 (day after planned target with no delivery recorded):
        # 081 MUST NOT auto-convert to delivered — it MUST be overdue!
        with patch.object(ss, "facility_today", return_value=date(2026, 12, 16)):
            resp_dec16 = self.client.get("/api/v1/samples/", headers=admin_hdr).json()
            by_code_16 = {i["study_code"]: i for i in resp_dec16["items"]}
            # 075 & 076 remain delivered 04.12
            for code in ("GLP2026-075", "GLP2026-076"):
                self.assertTrue(by_code_16[code]["report_status"]["draft_delivered"])
                self.assertEqual(by_code_16[code]["dates"]["draft_report"], "2026-12-04")
                self.assertFalse(by_code_16[code]["is_draft_report_overdue"])
            # 081 is overdue on 16.12.2026
            r81 = by_code_16["GLP2026-081"]
            self.assertFalse(r81["report_status"]["draft_delivered"])
            self.assertIsNone(r81["dates"]["draft_report"])
            self.assertEqual(r81["dates"]["draft_due"], "2026-12-15")
            self.assertTrue(r81["is_draft_report_overdue"])
            self.assertTrue(r81["is_overdue"])
            self.assertEqual(resp_dec16["summary"]["ongoing_overdue_draft"], 1)
            self.assertEqual(resp_dec16["summary"]["overdue"], 1)
            # Dashboard matches SampleTracking on 16.12.2026
            dash_metrics = ss.summarize_sample_report_metrics(self.db, today=date(2026, 12, 16))
            self.assertEqual(dash_metrics["ongoing_overdue_draft"], 1)

        # Now on 17.12.2026, record actual delivery (2 days late) -> target 15.12 MUST be preserved!
        with patch.object(ss, "facility_today", return_value=date(2026, 12, 17)):
            upd = self.client.put(
                f"/api/v1/samples/{s81.id}",
                headers=sd_hdr,
                json={"draft_report_entry_date": "2026-12-17", "draft_report_entry_type": "actual"},
            )
            self.assertEqual(upd.status_code, 200, upd.text)
            body = upd.json()
            self.assertTrue(body["report_status"]["draft_delivered"])
            self.assertEqual(body["dates"]["draft_report"], "2026-12-17")
            self.assertEqual(body["dates"]["draft_due"], "2026-12-15", "Planned target date must be preserved after actual delivery")
            self.assertEqual(body["report_status"]["draft_delivery_variance_days"], 2)
            self.assertEqual(body["report_status"]["draft_delivery_variance_label"], "2 gün geç")
            self.assertFalse(body["is_draft_report_overdue"])
            self.assertEqual(body["ongoing_phase"], "CUSTOMER_REVIEW")

            # Also verify early delivery (-2 days) preserves target 15.12
            upd_early = self.client.put(
                f"/api/v1/samples/{s81.id}",
                headers=sd_hdr,
                json={"draft_report_entry_date": "2026-12-13", "draft_report_entry_type": "actual"},
            )
            self.assertEqual(upd_early.status_code, 200, upd_early.text)
            b_early = upd_early.json()
            self.assertEqual(b_early["dates"]["draft_due"], "2026-12-15")
            self.assertEqual(b_early["dates"]["draft_report"], "2026-12-13")
            self.assertEqual(b_early["report_status"]["draft_delivery_variance_days"], -2)
            self.assertEqual(b_early["report_status"]["draft_delivery_variance_label"], "2 gün erken")

    def test_manual_draft_date_rules_today_choice_past_as_target_and_no_auto_conversion(self):
        admin_hdr = self._login("admin")
        sd = self.people["ezgi"]
        sd_hdr = self._login("ezgi")
        sample = SampleRecord(
            study_code="GLP2026-MNL1",
            glp_type="GLP",
            template_code="ISO_10993_23_IC",
            test_item_name="Manual Entry Item",
            sponsor_name="Demo Sponsor",
            study_director_name=sd.full_name,
            stored_status="ONGOING",
            planned_start=date(2026, 11, 20),
            planned_end=date(2026, 11, 30),
            experiment_end_date=date(2026, 11, 30),
            workflow={},
        )
        self.db.add(sample)
        self.db.commit()

        with patch.object(ss, "facility_today", return_value=date(2026, 12, 8)):
            # 1. Today's date without explicit type -> 422
            r_missing = self.client.put(
                f"/api/v1/samples/{sample.id}",
                headers=admin_hdr,
                json={"draft_report_entry_date": "2026-12-08"},
            )
            self.assertEqual(r_missing.status_code, 422)
            self.assertIn("Bugünün tarihi", r_missing.json()["detail"])

            # 2. Future date cannot be saved as actual -> 422
            r_future_actual = self.client.put(
                f"/api/v1/samples/{sample.id}",
                headers=admin_hdr,
                json={"draft_report_entry_date": "2026-12-15", "draft_report_entry_type": "actual"},
            )
            self.assertEqual(r_future_actual.status_code, 422)

            # 3. Past date CAN be saved as planned target -> NOT delivered, immediately overdue!
            r_past_planned = self.client.put(
                f"/api/v1/samples/{sample.id}",
                headers=admin_hdr,
                json={"draft_report_entry_date": "2026-12-03", "draft_report_entry_type": "planned"},
            )
            self.assertEqual(r_past_planned.status_code, 200, r_past_planned.text)
            bp = r_past_planned.json()
            self.assertFalse(bp["report_status"]["draft_delivered"])
            self.assertIsNone(bp["dates"]["draft_report"])
            self.assertEqual(bp["dates"]["draft_due"], "2026-12-03")
            self.assertTrue(bp["is_draft_report_overdue"])

            # 4. Today's date explicitly chosen as 'planned' -> saved as target, not delivered
            r_today_planned = self.client.put(
                f"/api/v1/samples/{sample.id}",
                headers=admin_hdr,
                json={"draft_report_entry_date": "2026-12-08", "draft_report_entry_type": "planned"},
            )
            self.assertEqual(r_today_planned.status_code, 200, r_today_planned.text)
            bt = r_today_planned.json()
            self.assertFalse(bt["report_status"]["draft_delivered"])
            self.assertEqual(bt["dates"]["draft_due"], "2026-12-08")
            self.assertFalse(bt["is_draft_report_overdue"])

        # 5. Advancing calendar to 09.12.2026 NEVER auto-converts saved target 08.12 into delivered -> overdue!
        with patch.object(ss, "facility_today", return_value=date(2026, 12, 9)):
            r_next_day = self.client.get(f"/api/v1/samples/{sample.id}", headers=admin_hdr).json()
            self.assertFalse(r_next_day["report_status"]["draft_delivered"])
            self.assertEqual(r_next_day["dates"]["draft_due"], "2026-12-08")
            self.assertTrue(r_next_day["is_draft_report_overdue"])

            # 6. Completing Step 9 on 09.12 preserves target 08.12 -> +1 gün geç!
            r_wf9 = self.client.post(
                f"/api/v1/samples/{sample.id}/workflow/9",
                headers=sd_hdr,
                json={"action": "complete"},
            )
            self.assertEqual(r_wf9.status_code, 200, r_wf9.text)
            bw = r_wf9.json()
            self.assertTrue(bw["report_status"]["draft_delivered"])
            self.assertEqual(bw["dates"]["draft_due"], "2026-12-08")
            self.assertEqual(bw["dates"]["draft_report"], "2026-12-09")
            self.assertEqual(bw["report_status"]["draft_delivery_variance_days"], 1)
            self.assertEqual(bw["report_status"]["draft_delivery_variance_label"], "1 gün geç")

    def test_payment_hold_source_notes_vs_debt_only_and_sales_conflict_confirmation(self):
        admin_hdr = self._login("admin")
        sd = self.people["ezgi"]
        note_071 = (
            "Taslak rapor müşteriye gönderildi. Ödeme bilgisi bekleniyor, durum netleştiğinde final rapor "
            "müşteri ile paylaşılacaktır. / The draft report has been sent to the customer. Payment confirmation "
            "is pending. Once the payment status is confirmed, the final report will be shared with the customer."
        )
        note_conflict = (
            "Ödemenin tamamlanmasının ardından önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır. "
            "/Upon completion of the payment, the draft report will be shared with the customer first, followed by "
            "the final report."
        )
        s071 = SampleRecord(
            study_code="GLP2026-071", glp_type="GLP", template_code="ISO_10993_5_CYTO",
            test_item_name="Item 71", sponsor_name="Sponsor", study_director_name=sd.full_name,
            stored_status="ONGOING", planned_end=date(2026, 11, 2), experiment_end_date=date(2026, 11, 2),
            draft_report_date=date(2026, 11, 5), final_report_date=None, payment_status=None,
            sample_note=note_071, workflow=_excel_wf(31, "Item 71", "2026-11-05", "2026-11-02"),
        )
        s067 = SampleRecord(
            study_code="GLP2026-067", glp_type="GLP", template_code="ISO_10993_5_CYTO",
            test_item_name="Item 67", sponsor_name="Sponsor", study_director_name=sd.full_name,
            stored_status="ONGOING", planned_end=date(2026, 11, 5), experiment_end_date=date(2026, 11, 5),
            draft_report_date=date(2026, 11, 10), final_report_date=None, payment_status="Ödeme yapılmadı.",
            sample_note=note_conflict, workflow=_excel_wf(28, "Item 67", "2026-11-10", "2026-11-05"),
        )
        s065 = SampleRecord(
            study_code="GLP2026-065", glp_type="GLP", template_code="ISO_10993_5_CYTO",
            test_item_name="Item 65", sponsor_name="Sponsor", study_director_name=sd.full_name,
            stored_status="ONGOING", planned_end=date(2026, 11, 5), experiment_end_date=date(2026, 11, 5),
            draft_report_date=date(2026, 11, 10), final_report_date=None, payment_status="100.000 tl borcu var",
            sample_note=note_conflict, workflow=_excel_wf(29, "Item 65", "2026-11-10", "2026-11-05"),
        )
        s082 = SampleRecord(
            study_code="GLP2026-082", glp_type="GLP", template_code="ISO_10993_23_IC",
            test_item_name="Item 82", sponsor_name="Sponsor", study_director_name=sd.full_name,
            stored_status="ONGOING", planned_end=date(2026, 11, 24), experiment_end_date=date(2026, 11, 24),
            draft_report_date=date(2026, 11, 27), final_report_date=None, payment_status="349.200 tl borcu var.",
            sample_note=None, workflow=_excel_wf(16, "Item 82", "2026-11-27", "2026-11-24"),
        )
        self.db.add_all([s071, s067, s065, s082])
        self.db.commit()

        with patch.object(ss, "facility_today", return_value=REF_DATE):
            lst = self.client.get("/api/v1/samples/", headers=admin_hdr).json()
            by_code = {i["study_code"]: i for i in lst["items"]}

            # 071: source note confirms draft sent + final awaiting payment; no conflict
            rs71 = by_code["GLP2026-071"]["report_status"]
            self.assertTrue(rs71["draft_delivered"])
            self.assertEqual(rs71["draft_delivered_date"], "2026-11-05")
            self.assertFalse(rs71["customer_approved"])
            self.assertTrue(rs71["final_payment_hold"])
            self.assertEqual(rs71["final_payment_hold_source"], "source_note")
            self.assertFalse(rs71["delivery_note_conflict"])
            self.assertFalse(rs71["final_sent"])

            # 065: date vs note conflicts -> zero-contradiction state (flagged for Sales confirmation, unconfirmed date kept)
            rs65 = by_code["GLP2026-065"]["report_status"]
            self.assertTrue(rs65["delivery_note_conflict"])
            self.assertEqual(rs65["delivery_note_conflict_owner"], "SALES")
            self.assertFalse(rs65["final_payment_hold"])
            self.assertFalse(rs65["draft_delivered"])
            self.assertIsNone(rs65["draft_delivered_date"])
            self.assertEqual(rs65["excel_unconfirmed_draft_date"], "2026-11-10")
            self.assertEqual(by_code["GLP2026-065"]["ongoing_phase"], "CONFIRMATION_PENDING")
            self.assertIn("önce taslak rapor", rs65["source_note_excerpt"])

            # 082: debt text alone MUST NOT trigger payment hold or conflict
            rs82 = by_code["GLP2026-082"]["report_status"]
            self.assertTrue(rs82["draft_delivered"])
            self.assertEqual(rs82["draft_delivered_date"], "2026-11-27")
            self.assertFalse(rs82["final_payment_hold"])
            self.assertFalse(rs82["delivery_note_conflict"])

            # 067: confirm user verification (draft sent 10.11.2026, final awaiting payment) while preserving raw Excel note
            confirm_resp = self.client.put(
                f"/api/v1/samples/{s067.id}",
                headers=admin_hdr,
                json={
                    "sales_delivery_confirmation": "draft_sent_final_payment_hold",
                    "draft_report_entry_date": "2026-11-10",
                    "final_payment_hold_note": "Kullanıcı teyidi: Taslak 10.11.2026 tarihinde gönderildi, final ödeme bekliyor.",
                },
            )
            self.assertEqual(confirm_resp.status_code, 200, confirm_resp.text)
            b67 = confirm_resp.json()
            rs67 = b67["report_status"]
            self.assertTrue(rs67["draft_delivered"])
            self.assertEqual(rs67["draft_delivered_date"], "2026-11-10")
            self.assertEqual(rs67["draft_delivery_source"], "user_confirmed")
            self.assertFalse(rs67["customer_approved"])
            self.assertTrue(rs67["final_payment_hold"])
            self.assertEqual(rs67["final_payment_hold_source"], "user_confirmed")
            self.assertFalse(rs67["delivery_note_conflict"])
            self.assertFalse(rs67["final_sent"])
            self.assertIsNone(b67["dates"]["final_report"])
            # Raw Excel sample_note is 100% preserved!
            self.assertEqual(b67["sample_note"], note_conflict)

    def test_overdue_basis_080_nglp008_contract_scope_implantation_membrane_toxlab_and_037_sd_qa_routing(self):
        admin_hdr = self._login("admin")
        sd = self.people["ezgi"]
        sd_hdr = self._login("ezgi")
        pwd = get_password_hash(DEFAULT_PASSWORD)
        qa_user = User(
            username="qa_rd", full_name="Kalite Güvence", email="qa.rd@nanolab.com.tr",
            role="QA", hashed_password=pwd, is_active=True,
        )
        sales_user = User(
            username="sales_rd", full_name="Satış Uzmanı", email="sales.rd@nanolab.com.tr",
            role="SALES", hashed_password=pwd, is_active=True,
        )
        self.db.add_all([qa_user, sales_user])
        self.db.commit()
        qa_hdr = self._login("qa_rd")
        sales_hdr = self._login("sales_rd")

        # 1. GLP2026-080: inverted dates (end < start, draft < start) -> keep raw dates, emit warning, NO overdue
        s080 = SampleRecord(
            study_code="GLP2026-080", glp_type="GLP", template_code="ISO_10993_11_SUBACUTE",
            test_item_name="Vakum Yardımlı Abdomen Kapama Seti-Viseral",
            sponsor_name="DB Medikal", study_director_name=sd.full_name,
            stored_status="PLANNED", planned_start=date(2026, 12, 10), planned_end=date(2026, 1, 18),
            experiment_start_date=date(2026, 12, 10), experiment_end_date=date(2026, 1, 18),
            draft_report_date=date(2026, 1, 21), workflow={"3": {"done": True, "marker": "+", "source": "excel"}, "_excel_source": {"draft_report_date": "2026-01-21"}},
        )
        # 2. NGLP-2026-008: planning/not started, no draft target -> NO fabricated end+3 overdue
        s_nglp8 = SampleRecord(
            study_code="NGLP-2026-008", glp_type="NON-GLP", template_code="PHYS_CHEM_MONO",
            test_item_name="GADOBUTROL MONOHİDRAT", sponsor_name="ONKO KOÇSEL",
            study_director_name=sd.full_name, stored_status="PLANNED",
            planned_end=date(2026, 6, 26), experiment_end_date=date(2026, 6, 26),
            raw_status_text="Planlanan/Planning",
            workflow={"_excel_source": {"experiment_start_date": "BAŞLANMADI.", "draft_report_date": None}},
        )
        # 3. Valid explicit planned target in another study -> STILL counts overdue when passed
        s_valid_overdue = SampleRecord(
            study_code="GLP2026-901", glp_type="GLP", template_code="ISO_10993_23_IC",
            test_item_name="Geçerli Hedefli Test", sponsor_name="Demo", study_director_name=sd.full_name,
            stored_status="ONGOING", planned_start=date(2026, 11, 1), planned_end=date(2026, 11, 20),
            workflow={"_report_delivery": {"draft_due_date": "2026-12-01", "draft_due_source": "manual"}},
        )
        # 4. Implantation studies with "İmplantasyon Hariç" -> excluded from commitment overdue
        s030 = SampleRecord(
            study_code="GLP2026-030", glp_type="GLP", template_code="ISO_10993_6_IMP_13W",
            requested_analysis="İmplantasyon Testi- Deri Altı",
            test_item_name="Merken+ Ultra-Advanced", sponsor_name="ELISA", billing_company="ELISA",
            study_director_name=sd.full_name, stored_status="ONGOING",
            planned_start=date(2026, 11, 13), planned_end=date(2027, 9, 3), draft_report_date=date(2027, 9, 10),
            workflow={"_excel_source": {"draft_report_date": "2027-09-10"}},
        )
        # 5. Membrane (Inceler Medikal) vs Manşon (Saniter/Inceler) -> Membrane MUST NOT get Manşon contract
        s084 = SampleRecord(
            study_code="GLP2026-084", glp_type="GLP",
            test_item_name="Membrane ( TI – 2026- 0032)",
            sponsor_name="Inceler Medikal Sağlık Hizmetleri Sanayi Ticaret Limited Şirketi",
            billing_company="Inceler Medikal Sağlık Hizmetleri Sanayi Ticaret Limited Şirketi",
            study_agreement_date=date(2026, 3, 17),
            stored_status="EXPECTED",
            workflow={"3": {"done": True, "marker": "+", "source": "excel"}, "_excel_source": {"study_agreement_date": "2026-03-17"}},
        )
        s068_manson = SampleRecord(
            study_code="GLP2026-068", glp_type="GLP",
            test_item_name="Manşon",
            sponsor_name="İNCELER MEDİKAL", billing_company="Saniter Gıda Çevre Bilimi",
            study_agreement_date=date(2026, 3, 17), stored_status="ONGOING",
            planned_start=date(2026, 10, 21), planned_end=date(2026, 11, 27), draft_report_date=date(2026, 11, 30),
            workflow={"_excel_source": {"draft_report_date": "2026-11-30"}},
        )
        # 6. ToxLab 041: draft delivered 23.10.2026 (<= 10.11 commit), final awaiting payment, commit 10.11 passed
        note_final_pay = "Ödemenin tamamlanmasının ardından Final rapor müşteri ile paylaşılacaktır."
        wf041 = _excel_wf(44, "PRP Syringe", "2026-10-23", "2026-09-25")
        wf041["7"] = {"done": False, "marker": "-", "source": "excel"}
        wf041["8"] = {"done": False, "marker": "-", "source": "excel"}
        s041 = SampleRecord(
            study_code="GLP2026-041", glp_type="GLP", template_code="ISO_10993_23_IC",
            test_item_name="PRP Syringe", sponsor_name="T-LAB Regenerative Medicine",
            billing_company="ToxLab Ar-Ge", study_director_name=sd.full_name,
            stored_status="ONGOING", planned_start=date(2026, 9, 11), planned_end=date(2026, 9, 25),
            experiment_end_date=date(2026, 9, 25), draft_report_date=date(2026, 10, 23),
            study_agreement_date=date(2026, 7, 16), sample_note=note_final_pay, workflow=wf041,
        )
        # 7. GLP2026-037: payment DONE, open topic is technical revision & draft delivery -> SD/QA owner, STAYS overdue!
        note_037 = "Son düzenlemeler sonrası önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır."
        wf037 = _excel_wf(40, "Bakteri Viral Hme Filtre", "2026-10-19", "2026-09-21")
        wf037["7"] = {"done": False, "marker": "-", "source": "excel"}
        wf037["8"] = {"done": False, "marker": "-", "source": "excel"}
        s037 = SampleRecord(
            study_code="GLP2026-037", glp_type="GLP", template_code="ISO_10993_11_PYRO",
            test_item_name="Bakteri Viral Hme Filtre",
            sponsor_name="Plasti-med Plastik Medikal", billing_company="Plasti-med Plastik Medikal",
            study_director_name=sd.full_name, stored_status="ONGOING",
            planned_start=date(2026, 9, 10), planned_end=date(2026, 9, 21), experiment_end_date=date(2026, 9, 21),
            draft_report_date=date(2026, 10, 19), study_agreement_date=date(2026, 6, 19),
            payment_status="Ödeme yapıldı.", sample_note=note_037, workflow=wf037,
        )
        # 8. GLP2026-065: unpaid conflict routed to SALES
        note_065 = "Ödemenin tamamlanmasının ardından önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır."
        s065 = SampleRecord(
            study_code="GLP2026-065", glp_type="GLP", template_code="ISO_10993_10_SENS",
            test_item_name="Ayak Giysisi", sponsor_name="ALKAN AYAKKABI", billing_company="ALKAN AYAKKABI",
            study_director_name=sd.full_name, stored_status="ONGOING",
            planned_start=date(2026, 10, 28), planned_end=date(2026, 11, 5), experiment_end_date=date(2026, 11, 5),
            draft_report_date=date(2026, 11, 10), study_agreement_date=date(2026, 5, 8),
            payment_status="100.000 tl borcu var", sample_note=note_065,
            workflow=_excel_wf(29, "Ayak Giysisi", "2026-11-10", "2026-11-05"),
        )
        self.db.add_all([s080, s_nglp8, s_valid_overdue, s030, s084, s068_manson, s041, s037, s065])
        self.db.commit()

        with patch.object(ss, "facility_today", return_value=REF_DATE):
            lst = self.client.get("/api/v1/samples/", headers=admin_hdr).json()
            by_code = {i["study_code"]: i for i in lst["items"]}

            # 080 & NGLP-008: no fabricated overdue, valid target 901 IS overdue
            r80 = self.client.get(f"/api/v1/samples/{s080.id}", headers=admin_hdr).json()
            self.assertFalse(r80["is_overdue"])
            self.assertFalse(r80["is_draft_report_overdue"])
            self.assertEqual(r80["dates"]["start"], "2026-12-10")
            self.assertEqual(r80["dates"]["end"], "2026-01-18")
            self.assertGreaterEqual(len(r80["date_inconsistency_warnings"]), 1)

            self.assertFalse(by_code["NGLP-2026-008"]["is_overdue"])
            self.assertIsNone(by_code["NGLP-2026-008"]["dates"]["draft_due"])
            self.assertTrue(by_code["GLP2026-901"]["is_draft_report_overdue"])

            # Implantation excluded
            r30 = by_code["GLP2026-030"]
            self.assertIsNone(r30["contract_commitment_date"])
            self.assertTrue(r30["contract_commitment_excluded"])
            self.assertFalse(r30["is_contract_deadline_exceeded"])
            self.assertFalse(r30["is_overdue"])

            # Membrane has NO Manşon contract leak & NO bogus Step 3 '+'
            r84 = self.client.get(f"/api/v1/samples/{s084.id}", headers=admin_hdr).json()
            self.assertIsNone(r84["study_agreement_date"])
            self.assertIsNone(r84["contract_commitment_date"])
            step3_84 = next(st for st in r84["workflow"] if st["no"] == 3)
            self.assertFalse(step3_84["done"])
            self.assertNotIn("marker", step3_84)
            # While Manşon retains its real contract
            self.assertEqual(by_code["GLP2026-068"]["study_agreement_date"], "2026-03-17")
            self.assertEqual(by_code["GLP2026-068"]["contract_commitment_date"], "2026-12-10")

            # Check on 11.12.2026 too: Membrane stays unaffected!
            with patch.object(ss, "facility_today", return_value=date(2026, 12, 11)):
                r84_dec11 = self.client.get(f"/api/v1/samples/{s084.id}", headers=admin_hdr).json()
                self.assertFalse(r84_dec11["is_overdue"])
                self.assertIsNone(r84_dec11["contract_commitment_date"])

            # ToxLab 041: delivered on Excel U, final awaiting payment, commit passed separately, Steps 7 & 8 clean
            r41 = self.client.get(f"/api/v1/samples/{s041.id}", headers=admin_hdr).json()
            self.assertTrue(r41["report_status"]["draft_delivered"])
            self.assertEqual(r41["report_status"]["draft_delivery_source_label"], "Excel U kaydı")
            self.assertTrue(r41["report_status"]["final_payment_hold"])
            self.assertEqual(r41["contract_deadline_status"], "PASSED_WHILE_AWAITING_PAYMENT")
            self.assertTrue(r41["contract_deadline_passed_while_payment_hold"])
            self.assertFalse(r41["is_contract_deadline_exceeded"])
            self.assertFalse(r41["is_overdue"])
            for st_no in (7, 8):
                st = next(x for x in r41["workflow"] if x["no"] == st_no)
                self.assertTrue(st["done"])
                self.assertIsNone(st.get("marker"))

            # 037: Step 10 DONE (Ödeme yapıldı.), Step 9 NOT done (teyit bekliyor), routed to SD/QA, REMAINS overdue!
            r37 = self.client.get(f"/api/v1/samples/{s037.id}", headers=admin_hdr).json()
            self.assertTrue(r37["is_overdue"])
            self.assertTrue(r37["is_contract_deadline_exceeded"])
            self.assertEqual(r37["contract_deadline_status"], "EXCEEDED")
            self.assertEqual(r37["report_status"]["delivery_note_conflict_owner"], "SD_QA")
            self.assertFalse(r37["report_status"]["draft_delivered"])
            self.assertEqual(r37["report_status"]["excel_unconfirmed_draft_date"], "2026-10-19")
            step9_37 = next(x for x in r37["workflow"] if x["no"] == 9)
            step10_37 = next(x for x in r37["workflow"] if x["no"] == 10)
            self.assertFalse(step9_37["done"])
            self.assertIn("Teyit bekliyor", step9_37["status_note"])
            self.assertTrue(step10_37["done"])
            self.assertIsNone(step10_37.get("marker"))

            # Sales CANNOT confirm 037 (SD_QA conflict), and payment-hold option on 037 returns 422
            r37_sales = self.client.put(
                f"/api/v1/samples/{s037.id}", headers=sales_hdr,
                json={"sales_delivery_confirmation": "draft_sent_no_payment_hold"},
            )
            self.assertEqual(r37_sales.status_code, 403)
            r37_bad_mode_sd = self.client.put(
                f"/api/v1/samples/{s037.id}", headers=sd_hdr,
                json={"sales_delivery_confirmation": "draft_sent_final_payment_hold"},
            )
            self.assertEqual(r37_bad_mode_sd.status_code, 403)
            r37_bad_mode_admin = self.client.put(
                f"/api/v1/samples/{s037.id}", headers=admin_hdr,
                json={"sales_delivery_confirmation": "draft_sent_final_payment_hold"},
            )
            self.assertEqual(r37_bad_mode_admin.status_code, 422)
            # QA CAN confirm 037 revision status
            r37_qa_ok = self.client.put(
                f"/api/v1/samples/{s037.id}", headers=qa_hdr,
                json={"sales_delivery_confirmation": "draft_not_sent"},
            )
            self.assertEqual(r37_qa_ok.status_code, 200, r37_qa_ok.text)
            self.assertFalse(r37_qa_ok.json()["report_status"]["delivery_note_conflict"])
            self.assertFalse(r37_qa_ok.json()["report_status"]["draft_delivered"])

            # 065: SD CANNOT confirm SALES conflict; SALES CAN confirm
            r65_sd_forbidden = self.client.put(
                f"/api/v1/samples/{s065.id}", headers=sd_hdr,
                json={"sales_delivery_confirmation": "draft_sent_final_payment_hold"},
            )
            self.assertEqual(r65_sd_forbidden.status_code, 403)
            r65_sales_ok = self.client.put(
                f"/api/v1/samples/{s065.id}", headers=sales_hdr,
                json={"sales_delivery_confirmation": "draft_sent_final_payment_hold"},
            )
            self.assertEqual(r65_sales_ok.status_code, 200, r65_sales_ok.text)
            self.assertTrue(r65_sales_ok.json()["report_status"]["draft_delivered"])
            self.assertEqual(r65_sales_ok.json()["report_status"]["draft_delivered_date"], "2026-11-10")
            self.assertTrue(r65_sales_ok.json()["report_status"]["final_payment_hold"])

            # Strict code-less workflow matcher MUST NOT guess when sponsor has multiple studies
            all_samples = self.db.query(SampleRecord).all()
            wf_rows = [
                {"row_no": 11, "study_code": None, "sponsor_name": "Inceler Medikal", "sample_name": "İrritasyon"},
                {"row_no": 25, "study_code": None, "sponsor_name": "Tekil Sponsor", "sample_name": "Tekil"},
            ]
            # Inceler has both s084 and s068_manson (>1 study) -> must return None
            self.assertIsNone(match_excel_workflow_row(wf_rows, s084, all_samples))
            # Single study sponsor -> matches deterministically
            s_single = SampleRecord(study_code="GLP2026-SINGLE", sponsor_name="Tekil Sponsor", test_item_name="Tekil", workflow={})
            self.assertIsNotNone(match_excel_workflow_row(wf_rows, s_single, all_samples + [s_single]))


if __name__ == "__main__":
    unittest.main()
