"""TDD test suite for one-time Study Status Excel CLI importer.

Covers:
1. Turkish/English date parsing + sentinel filtering ('Mevcut', 'BAŞLANMADI.', 'PLANNİNG', '-').
2. Contact parsing ('Name / email', 'Name email', name-only, multiline).
3. Workbook parsing across 'GLP Medikal ' and 'Fiziksel Kimyasal non-GLP' without guessing blank sponsors.
4. Two-layer duplicate detection: coded rows by normalized code, codeless rows by fingerprint
   (including Inceler Medikal / Membrane TI-2026-0032 whose codes GLP2026-083..087 were cleared to '-').
5. Zero mutation guarantee on existing DB rows (including existing records with different Excel notes/dates).
6. Sequential TLP allocation above max existing TLP across both SampleRecord and Study,
   with editable request_code and official_study_code via real FastAPI endpoints for GLPTOTLP & SYSADMIN.
7. Strict catalog template matching (never binding 'oecd 404- Irritation' or generic 'ISO 10993-23' to IC).
8. Inverted year-typo dates & future planned draft dates never producing false draft_delivered or draft_overdue.
9. 100% idempotency on repeat runs (including blank-sponsor Non-GLP rows).
10. CLI safety gates: default --dry-run (0 writes), --apply refusing missing DB or missing --confirm-backup,
    atomic rollback on error, PRAGMA integrity_check, and Rev.01 drawer compatibility.
"""

from __future__ import annotations

import atexit
from datetime import date, datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import openpyxl

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_once_import_", ignore_cleanup_errors=True)
atexit.register(lambda: _TMP.cleanup())
_DB_FILE = Path(_TMP.name) / "importer_test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_FILE.as_posix()}"
os.environ["UPLOAD_DIR"] = (Path(_TMP.name) / "uploads").as_posix()
os.environ["SEED_DEMO_SAMPLES"] = "false"

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.audit_log import AuditLog
from app.models.role_permission import apply_sales_ops_role_update, ensure_default_role_permissions
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.user import User, UserRole
from app.services import sample_service as ss
from app.utils.security import create_access_token, get_password_hash

from app.services.study_status_once_importer import (
    apply_study_status_import,
    load_study_status_rows,
    parse_excel_contacts,
    parse_excel_date,
    plan_study_status_import,
)


def _auth(user: User) -> dict[str, str]:
    role_val = user.role.value if hasattr(user.role, "value") else str(user.role)
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": role_val})
    return {"Authorization": f"Bearer {token}"}


def _build_workbook(path: Path, *, glp_rows: list[dict], nonglp_rows: list[dict]) -> Path:
    wb = openpyxl.Workbook()
    ws_glp = wb.active
    ws_glp.title = "GLP Medikal "
    # Row 7 headers
    ws_glp["A7"] = "SIRA NO"
    ws_glp["B7"] = "TALEP EDİLEN ANALİZLER"
    ws_glp["H7"] = "ÇALIŞMA KODU"
    for idx, row in enumerate(glp_rows, start=8):
        for col, val in row.items():
            ws_glp[f"{col}{idx}"] = val

    ws_nglp = wb.create_sheet("Fiziksel Kimyasal non-GLP")
    ws_nglp["B6"] = "FİRMA ADI"
    ws_nglp["N6"] = "ÇALIŞMA KODU"
    for idx, row in enumerate(nonglp_rows, start=7):
        for col, val in row.items():
            ws_nglp[f"{col}{idx}"] = val

    wb.save(path)
    wb.close()
    return path


class OneTimeExcelImporterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app)
        cls._pw_hash = get_password_hash("NanoTest2026!")

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        engine.dispose()

    def setUp(self):
        self.enterContext(
            patch("app.utils.facility_time.facility_now", return_value=datetime(2026, 12, 15, 16, 0))
        )
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        self.db = SessionLocal()
        ensure_default_role_permissions(self.db)
        apply_sales_ops_role_update(self.db)
        pw = self._pw_hash
        self.admin = User(
            username="yigit",
            full_name="Yiğit Kadir",
            role=UserRole.SYSADMIN.value,
            email="yigit@nanolab-glp.com",
            hashed_password=pw,
            is_active=True,
        )
        self.umut = User(
            username="umut",
            full_name="Umut Demir",
            role="GLPTOTLP",
            email="umut@nanolab-glp.com",
            hashed_password=pw,
            is_active=True,
        )
        self.sd = User(
            username="ezgi.akin",
            full_name="Ezgi Nur AKIN",
            role=UserRole.STUDY_DIRECTOR.value,
            email="ezgi@nanolab-glp.com",
            hashed_password=pw,
            is_active=True,
        )
        self.db.add_all([self.admin, self.umut, self.sd])
        self.db.commit()
        self.work_dir = Path(tempfile.mkdtemp(dir=_TMP.name))

    def tearDown(self):
        self.db.close()

    def test_parse_excel_date_handles_turkish_english_and_sentinels(self):
        self.assertEqual(parse_excel_date("5 Kasım 2026 Perşembe"), date(2026, 11, 5))
        self.assertEqual(parse_excel_date("16 Ekim 2025"), date(2025, 10, 16))
        self.assertEqual(parse_excel_date("07 July 2026"), date(2026, 7, 7))
        self.assertEqual(parse_excel_date("26 June 2026"), date(2026, 6, 26))
        self.assertEqual(parse_excel_date(datetime(2026, 12, 11, 0, 0)), date(2026, 12, 11))
        self.assertEqual(parse_excel_date("15.12.2026"), date(2026, 12, 15))
        self.assertIsNone(parse_excel_date("-"))
        self.assertIsNone(parse_excel_date("Mevcut"))
        self.assertIsNone(parse_excel_date("Mevcut / available"))
        self.assertIsNone(parse_excel_date("BAŞLANMADI."))
        self.assertIsNone(parse_excel_date("PLANNİNG"))
        self.assertIsNone(parse_excel_date(None))

    def test_parse_excel_contacts_handles_slash_space_and_name_only(self):
        self.assertEqual(
            parse_excel_contacts("Pelin Sayıtoğlu/\npelinelifs.oglu@forenscope.com"),
            [{"name": "Pelin Sayıtoğlu", "email": "pelinelifs.oglu@forenscope.com"}],
        )
        self.assertEqual(
            parse_excel_contacts("DİCLE DENİZHAN d.denizhan@genilac.com"),
            [{"name": "DİCLE DENİZHAN", "email": "d.denizhan@genilac.com"}],
        )
        self.assertEqual(
            parse_excel_contacts("BÜŞRA NUR AKSAN"),
            [{"name": "BÜŞRA NUR AKSAN", "email": ""}],
        )
        self.assertEqual(
            parse_excel_contacts("Antje Stolzenburg/ \nstolzenburg.hygcen"),
            [{"name": "Antje Stolzenburg", "email": "stolzenburg.hygcen"}],
        )
        self.assertEqual(parse_excel_contacts("-"), [])

    def test_load_study_status_rows_reads_glp_and_nonglp_without_guessing_blank_sponsor(self):
        xlsx = _build_workbook(
            self.work_dir / "sample.xlsx",
            glp_rows=[
                {
                    "A": 1,
                    "B": "İn Vitro Sitotoksisite Testi (In vitro Cytotoxicity Test)- ISO 10993-5",
                    "C": "BT SAFE KW IMPLANT",
                    "D": "Ayşe Özgür",
                    "E": "White Lab",
                    "F": "White Lab",
                    "G": "Giampaolo Burani /\ngiampaolo@biochem.com",
                    "H": "GLP2026-059",
                    "I": "İlknur Toklu",
                    "J": "T26010156IT",
                    "N": "Edirne Lab",
                    "O": "106 adet",
                    "X": "GLP",
                    "Y": "Beklenen/Expected",
                    "Z": "Not 1",
                    "AA": "Not 2",
                },
                {
                    "A": None,
                    "B": " ",
                },  # whitespace-only row must be ignored
            ],
            nonglp_rows=[
                {
                    "A": 6,
                    "B": "GETİR",
                    "C": "BÜŞRA NUR AKSAN",
                    "E": "BÜŞRA NUR AKSAN",
                    "H": "Nitrosamin, NDELA",
                    "I": "Edirne Lab",
                    "J": "Burcu DİGER KULAKSIZ",
                    "L": "Dove Şampuan",
                    "M": "375 g",
                },
                {
                    "E": "BÜŞRA NUR AKSAN",
                    "H": "Nitrosamin\nNDELA\n",
                    "I": "Edirne Lab",
                    "J": "Burcu DİGER KULAKSIZ",
                    "L": "Porçöz Jel",
                    "M": "750 ml",
                },
            ],
        )

        rows_all = load_study_status_rows(xlsx, include_codeless_nonglp=True)
        self.assertEqual(len(rows_all), 3)
        self.assertEqual(rows_all[0].official_study_code, "GLP2026-059")
        self.assertIn("Not 1", rows_all[0].sample_note or "")
        self.assertIn("Not 2", rows_all[0].sample_note or "")
        self.assertEqual(rows_all[1].sponsor_name, "GETİR")
        self.assertEqual(rows_all[1].glp_type, "NON-GLP")
        # Blank Col B MUST remain None (never guessed as GETİR)
        self.assertIsNone(rows_all[2].sponsor_name)
        self.assertIsNone(rows_all[2].billing_company)
        self.assertEqual(rows_all[2].sales_manager, "BÜŞRA NUR AKSAN")
        self.assertEqual(rows_all[2].test_item_name, "Porçöz Jel")

        rows_skip_codeless = load_study_status_rows(xlsx, include_codeless_nonglp=False)
        self.assertEqual(len(rows_skip_codeless), 1)

    def test_existing_coded_and_cleared_code_inceler_rows_are_skipped_untouched(self):
        # Seed existing live records
        existing_075 = SampleRecord(
            study_code="GLP2026-075",
            glp_type="GLP",
            sponsor_name="ELİSA TIBBİ GEREÇLER SAN. A.Ş.",
            test_item_name="MERKEN CaHA+HA",
            requested_analysis="İn Vitro Sitotoksisite Testi (In vitro Cytotoxicity Test)- ISO 10993-5",
            sample_note="CANLI DB NOTU - DOKUNMA",
            stored_status="ONGOING",
            workflow={"9": {"done": True, "source": "excel"}},
        )
        existing_083 = SampleRecord(
            study_code="GLP2026-083",
            glp_type="GLP",
            sponsor_name="Inceler Medikal Sağlık Hizmetleri Sanayi Ticaret Limited Şirketi",
            billing_company="Inceler Medikal Sağlık Hizmetleri Sanayi Ticaret Limited Şirketi",
            test_item_name="Membrane ( TI – 2026- 0032)",
            test_item_code="TI-2026-0032",
            requested_analysis="İn Vitro Sitotoksisite Testi (In vitro Cytotoxicity Test)- ISO 10993-5",
            sample_note="MEVCUT INCELER KAYDI",
            stored_status="EXPECTED",
            workflow={},
        )
        self.db.add_all([existing_075, existing_083])
        self.db.commit()

        xlsx = _build_workbook(
            self.work_dir / "dedup.xlsx",
            glp_rows=[
                {
                    "A": 1,
                    "B": "İn Vitro Sitotoksisite Testi (In vitro Cytotoxicity Test)- ISO 10993-5",
                    "C": "MERKEN CaHA+HA",
                    "F": "ELİSA TIBBİ GEREÇLER SAN. A.Ş.",
                    "H": "GLP2026-075",
                    "X": "GLP",
                    "Y": "Biten/Finished",
                    "Z": "EXCELDEKI FARKLI NOT",
                },
                {
                    # Code cleared to '-' in new Excel! Must match GLP2026-083 by fingerprint & skip!
                    "A": 2,
                    "B": "İn Vitro Sitotoksisite Testi (In vitro Cytotoxicity Test)- ISO 10993-5",
                    "C": "Membrane ( TI – 2026- 0032)",
                    "E": "Inceler Medikal Sağlık Hizmetleri Sanayi Ticaret Limited Şirketi",
                    "F": "Inceler Medikal Sağlık Hizmetleri Sanayi Ticaret Limited Şirketi",
                    "H": "-",
                    "M": "TI-2026-0032",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                    "Z": "inan beylerin firması",
                },
            ],
            nonglp_rows=[],
        )

        rows = load_study_status_rows(xlsx)
        plan = plan_study_status_import(self.db, rows, snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan.counts["INSERT_NEW"], 0)
        self.assertEqual(plan.counts["SKIP_EXISTING_CODE"], 1)
        self.assertEqual(plan.counts["SKIP_EXISTING_FINGERPRINT"], 1)

        res = apply_study_status_import(self.db, plan, actor_user_id=self.admin.id)
        self.assertEqual(res["inserted"], 0)

        # Verify zero mutation on existing DB records
        self.db.refresh(existing_075)
        self.db.refresh(existing_083)
        self.assertEqual(existing_075.sample_note, "CANLI DB NOTU - DOKUNMA")
        self.assertEqual(existing_075.stored_status, "ONGOING")
        self.assertEqual(existing_083.sample_note, "MEVCUT INCELER KAYDI")
        self.assertEqual(existing_083.stored_status, "EXPECTED")
        self.assertEqual(self.db.query(SampleRecord).count(), 2)

    def test_new_rows_get_sequential_tlp_editable_codes_and_strict_templates(self):
        # Seed existing TLP2026-004 in SampleRecord and TLP2026-006 in Study
        self.db.add(
            SampleRecord(
                study_code="TLP2026-004",
                intake_request_code="TLP2026-004",
                needs_official_code=True,
                glp_type="GLP",
                stored_status="EXPECTED",
                workflow={},
            )
        )
        self.db.add(
            Study(
                study_code="TLP2026-006",
                request_study_code="TLP2026-006",
                official_study_code="GLP2026-090",
                title="Existing Study",
                test_type="Test",
                guideline="ISO",
                test_item_name="Item",
                study_director_id=self.sd.id,
                status=StudyStatus.DRAFT,
            )
        )
        self.db.commit()

        xlsx = _build_workbook(
            self.work_dir / "new_rows.xlsx",
            glp_rows=[
                {
                    "A": 1,
                    "B": "Akut Sistemik Toksisite (In VivoAcute Systemic Toxicity)-ISO 10993-11",
                    "C": "Yeni Coded Ürün",
                    "D": "Ezgi Nur AKIN",
                    "E": "Sponsor A",
                    "F": "Sponsor A",
                    "H": "GLP2026-099",
                    "I": "İlknur Toklu",
                    "J": "T26099999IT",
                    "L": datetime(2026, 12, 11, 0, 0),
                    "N": "Edirne Lab",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
                {
                    "A": 2,
                    "B": "İrritasyon Testi- - ISO 10993-23",
                    "C": "Drape (Drep)",
                    "D": "Selin CUMALI",
                    "E": "DB Medikal",
                    "F": "DB Medikal",
                    "H": None,
                    "L": datetime(2026, 12, 4, 0, 0),
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
                {
                    "A": 3,
                    "B": "Sensitizasyon Testi (Sensitization Test)- ISO 10993-10",
                    "C": "Drape (Drep)",
                    "D": "Ezgi Nur AKIN",
                    "E": "DB Medikal",
                    "F": "DB Medikal",
                    "H": None,
                    "L": datetime(2026, 12, 4, 0, 0),
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
                {
                    "A": 4,
                    "B": "oecd 404- Irritation",
                    "C": "Aseptoderm",
                    "D": "Selin CUMALI",
                    "E": "Dr. Schumacher",
                    "F": "Dr. Schumacher",
                    "H": None,
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
            ],
            nonglp_rows=[],
        )

        rows = load_study_status_rows(xlsx)
        plan = plan_study_status_import(self.db, rows, snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan.counts["INSERT_NEW"], 4)
        self.assertEqual(
            [a.assigned_request_code for a in plan.actions],
            ["TLP2026-007", "TLP2026-008", "TLP2026-009", "TLP2026-010"],
        )

        res = apply_study_status_import(self.db, plan, actor_user_id=self.admin.id)
        self.assertEqual(res["inserted"], 4)

        rec_coded = self.db.query(SampleRecord).filter_by(intake_request_code="TLP2026-007").one()
        rec_irr = self.db.query(SampleRecord).filter_by(intake_request_code="TLP2026-008").one()
        rec_sens = self.db.query(SampleRecord).filter_by(intake_request_code="TLP2026-009").one()
        rec_oecd = self.db.query(SampleRecord).filter_by(intake_request_code="TLP2026-010").one()

        self.assertEqual(rec_coded.official_study_code, "GLP2026-099")
        self.assertTrue(rec_coded.needs_official_code)
        self.assertEqual(rec_coded.template_code, "ISO_10993_11_ACUTE")
        # Strict template matching: generic ISO 10993-23 & OECD 404 MUST NOT bind to IC
        self.assertIsNone(rec_irr.template_code)
        self.assertIsNone(rec_oecd.template_code)
        self.assertEqual(rec_sens.template_code, "ISO_10993_10_SENS")

        # Verify AuditLog recorded
        logs = self.db.query(AuditLog).filter_by(action="ONE_TIME_EXCEL_IMPORT").all()
        self.assertEqual(len(logs), 4)

        # Verify GLPTOTLP user can edit BOTH request_code and official_study_code via live API
        r_study_edit = self.client.put(
            f"/api/v1/samples/{rec_coded.id}/study-code",
            json={"study_code": "GLP2026-199"},
            headers=_auth(self.umut),
        )
        self.assertEqual(r_study_edit.status_code, 200, r_study_edit.text)
        self.assertEqual(r_study_edit.json()["official_study_code"], "GLP2026-199")

        r_req_edit = self.client.put(
            f"/api/v1/samples/{rec_coded.id}/request-code",
            json={"request_code": "TLP2026-777"},
            headers=_auth(self.umut),
        )
        self.assertEqual(r_req_edit.status_code, 200, r_req_edit.text)
        self.assertEqual(r_req_edit.json()["request_code"], "TLP2026-777")

        # Codeless row can receive a new official study code
        r_assign = self.client.put(
            f"/api/v1/samples/{rec_sens.id}/study-code",
            json={"study_code": "GLP2026-101"},
            headers=_auth(self.umut),
        )
        self.assertEqual(r_assign.status_code, 200, r_assign.text)
        self.assertEqual(r_assign.json()["official_study_code"], "GLP2026-101")

        # Verify Rev.01 drawer loads cleanly for imported records
        r_detail = self.client.get(f"/api/v1/samples/{rec_irr.id}", headers=_auth(self.admin))
        self.assertEqual(r_detail.status_code, 200)
        self.assertTrue(r_detail.json()["sample_permissions"]["can_assign_study_code"])
        self.assertTrue(r_detail.json()["sample_permissions"]["can_edit_request_code"])

        r_ops = self.client.get(f"/api/v1/samples/{rec_irr.id}/sales-ops", headers=_auth(self.admin))
        self.assertEqual(r_ops.status_code, 200, r_ops.text)
        self.assertEqual(r_ops.json()["sample_snapshot"]["sponsor_name"], "DB Medikal")

    def test_inverted_year_typo_and_future_planned_draft_dates_never_trigger_false_delivery_or_overdue(self):
        xlsx = _build_workbook(
            self.work_dir / "dates.xlsx",
            glp_rows=[
                {
                    # Inverted year typo like R11/R12/R14/R15
                    "A": 4,
                    "B": "OECD TG 423",
                    "C": "ForenScope Reagent",
                    "D": "Ezgi Nur AKIN",
                    "E": "Forenscope",
                    "F": "Forenscope",
                    "L": datetime(2026, 12, 3, 0, 0),
                    "R": datetime(2026, 12, 30, 0, 0),
                    "S": datetime(2026, 12, 30, 0, 0),
                    "T": datetime(2026, 1, 30, 0, 0),
                    "U": datetime(2026, 2, 2, 0, 0),
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
                {
                    # Valid future planned target like R16
                    "A": 9,
                    "B": "Akut Sistemik Toksisite (In VivoAcute Systemic Toxicity)-ISO 10993-11",
                    "C": "OZONOSAN",
                    "D": "Ezgi Nur AKIN",
                    "E": "Hygen Germany GmbH",
                    "F": "Hygen Germany GmbH",
                    "L": datetime(2026, 12, 11, 0, 0),
                    "R": datetime(2026, 12, 16, 0, 0),
                    "S": datetime(2026, 12, 16, 0, 0),
                    "T": datetime(2026, 12, 24, 0, 0),
                    "U": datetime(2026, 12, 28, 0, 0),
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
            ],
            nonglp_rows=[],
        )

        plan = plan_study_status_import(self.db, load_study_status_rows(xlsx), snapshot_date=date(2026, 12, 15))
        apply_study_status_import(self.db, plan, actor_user_id=self.admin.id)

        inv_rec = self.db.query(SampleRecord).filter_by(test_item_name="ForenScope Reagent").one()
        fut_rec = self.db.query(SampleRecord).filter_by(test_item_name="OZONOSAN").one()

        # Check on snapshot date 2026-12-15
        st_inv = ss.resolve_report_delivery_state(self.db, inv_rec, None, today=date(2026, 12, 15))
        self.assertFalse(st_inv["draft_delivered"])
        self.assertFalse(st_inv["draft_overdue"])
        self.assertIsNone(st_inv["draft_due_date"])
        self.assertTrue(len(st_inv["date_inconsistency_warnings"]) >= 1)

        st_fut_before = ss.resolve_report_delivery_state(self.db, fut_rec, None, today=date(2026, 12, 15))
        self.assertFalse(st_fut_before["draft_delivered"])
        self.assertFalse(st_fut_before["draft_overdue"])
        self.assertEqual(st_fut_before["draft_due_date"], date(2026, 12, 28))

        # Check AFTER planned target date passes (2027-01-10): MUST NEVER auto-convert into delivered!
        st_fut_after = ss.resolve_report_delivery_state(self.db, fut_rec, None, today=date(2027, 1, 10))
        self.assertFalse(st_fut_after["draft_delivered"])
        self.assertEqual(st_fut_after["draft_due_date"], date(2026, 12, 28))
        self.assertTrue(st_fut_after["draft_overdue"])

    def test_second_apply_run_is_completely_idempotent_including_blank_sponsor_nonglp(self):
        xlsx = _build_workbook(
            self.work_dir / "idem.xlsx",
            glp_rows=[
                {
                    "A": 1,
                    "B": "OECD TG 423",
                    "C": "Item 1",
                    "F": "Sponsor 1",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
            ],
            nonglp_rows=[
                {
                    "B": "GETİR",
                    "E": "BÜŞRA NUR AKSAN",
                    "H": "Nitrosamin, NDELA",
                    "I": "Edirne Lab",
                    "J": "Burcu DİGER KULAKSIZ",
                    "L": "Dove Şampuan",
                    "M": "375 g",
                },
                {
                    "E": "BÜŞRA NUR AKSAN",
                    "H": "Nitrosamin\nNDELA\n",
                    "I": "Edirne Lab",
                    "J": "Burcu DİGER KULAKSIZ",
                    "L": "Porçöz Jel",
                    "M": "750 ml",
                },
            ],
        )

        rows = load_study_status_rows(xlsx)
        plan1 = plan_study_status_import(self.db, rows, snapshot_date=date(2026, 12, 15))
        res1 = apply_study_status_import(self.db, plan1, actor_user_id=self.admin.id)
        self.assertEqual(res1["inserted"], 3)

        # Second run MUST insert 0 and skip all 3
        plan2 = plan_study_status_import(self.db, rows, snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan2.counts["INSERT_NEW"], 0)
        self.assertEqual(plan2.counts["SKIP_EXISTING_FINGERPRINT"], 3)
        res2 = apply_study_status_import(self.db, plan2, actor_user_id=self.admin.id)
        self.assertEqual(res2["inserted"], 0)
        self.assertEqual(self.db.query(SampleRecord).count(), 3)

    def test_cli_dry_run_safety_gates_and_apply_on_isolated_sqlite(self):
        script_path = BACKEND_DIR / "scripts" / "import_study_status_once.py"
        self.assertTrue(script_path.is_file(), f"Missing CLI script: {script_path}")

        xlsx = _build_workbook(
            self.work_dir / "cli_test.xlsx",
            glp_rows=[
                {
                    "A": 1,
                    "B": "Sensitizasyon Testi (Sensitization Test)- ISO 10993-10",
                    "C": "CLI Test Item",
                    "D": "Ezgi Nur AKIN",
                    "E": "CLI Sponsor",
                    "F": "CLI Sponsor",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                }
            ],
            nonglp_rows=[],
        )
        json_out = self.work_dir / "report.json"

        # 1. Missing DB must fail (never create blank SQLite!)
        missing_db = self.work_dir / "does_not_exist.db"
        p_missing = subprocess.run(
            [sys.executable, str(script_path), "--db", str(missing_db), "--xlsx", str(xlsx)],
            capture_output=True,
            text=True,
            cwd=str(BACKEND_DIR),
        )
        self.assertNotEqual(p_missing.returncode, 0)
        self.assertFalse(missing_db.exists())

        # 2. Default --dry-run makes ZERO writes to DB
        before_count = self.db.query(SampleRecord).count()
        p_dry = subprocess.run(
            [
                sys.executable,
                str(script_path),
                "--db",
                str(_DB_FILE),
                "--xlsx",
                str(xlsx),
                "--snapshot-date",
                "2026-12-15",
                "--json-out",
                str(json_out),
            ],
            capture_output=True,
            text=True,
            cwd=str(BACKEND_DIR),
        )
        self.assertEqual(p_dry.returncode, 0, p_dry.stdout + "\n" + p_dry.stderr)
        self.assertEqual(self.db.query(SampleRecord).count(), before_count)
        payload = json.loads(json_out.read_text(encoding="utf-8"))
        self.assertEqual(payload["mode"], "dry-run")
        self.assertEqual(payload["counts"]["INSERT_NEW"], 1)

        # 3. --apply WITHOUT --confirm-backup MUST be rejected
        p_no_confirm = subprocess.run(
            [sys.executable, str(script_path), "--db", str(_DB_FILE), "--xlsx", str(xlsx), "--apply"],
            capture_output=True,
            text=True,
            cwd=str(BACKEND_DIR),
        )
        self.assertNotEqual(p_no_confirm.returncode, 0)
        self.assertEqual(self.db.query(SampleRecord).count(), before_count)

        # 4. --apply WITH --confirm-backup inserts atomically and passes integrity check
        p_apply = subprocess.run(
            [
                sys.executable,
                str(script_path),
                "--db",
                str(_DB_FILE),
                "--xlsx",
                str(xlsx),
                "--snapshot-date",
                "2026-12-15",
                "--actor-username",
                "yigit",
                "--apply",
                "--confirm-backup",
            ],
            capture_output=True,
            text=True,
            cwd=str(BACKEND_DIR),
        )
        self.assertEqual(p_apply.returncode, 0, p_apply.stdout + "\n" + p_apply.stderr)
        self.db.expire_all()
        self.assertEqual(self.db.query(SampleRecord).count(), before_count + 1)

        con = sqlite3.connect(str(_DB_FILE))
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        con.close()
        self.assertEqual(integrity, "ok")

    def test_atomic_rollback_on_mid_import_failure_leaves_zero_partial_writes(self):
        # Create an existing official_study_code that bypasses plan check by simulating concurrent insert
        xlsx = _build_workbook(
            self.work_dir / "rollback.xlsx",
            glp_rows=[
                {"A": 1, "B": "OECD TG 423", "C": "Row 1", "F": "Sp1", "H": "GLP2026-501", "X": "GLP", "Y": "Planlanan/Planning"},
                {"A": 2, "B": "OECD TG 423", "C": "Row 2", "F": "Sp2", "H": "GLP2026-502", "X": "GLP", "Y": "Planlanan/Planning"},
            ],
            nonglp_rows=[],
        )
        plan = plan_study_status_import(self.db, load_study_status_rows(xlsx), snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan.counts["INSERT_NEW"], 2)

        # Simulate concurrent creation of GLP2026-502 after planning so row 2 violates unique index mid-apply
        self.db.add(
            SampleRecord(
                study_code="TLP2026-999",
                intake_request_code="TLP2026-999",
                official_study_code="GLP2026-502",
                needs_official_code=True,
                glp_type="GLP",
                stored_status="EXPECTED",
                workflow={},
            )
        )
        self.db.commit()

        with self.assertRaises(Exception):
            apply_study_status_import(self.db, plan, actor_user_id=self.admin.id)

        # Row 1 (GLP2026-501) MUST have been rolled back — 0 partial inserts, 0 audit logs
        self.assertIsNone(self.db.query(SampleRecord).filter_by(official_study_code="GLP2026-501").first())
        self.assertEqual(self.db.query(AuditLog).filter_by(action="ONE_TIME_EXCEL_IMPORT").count(), 0)
        self.assertEqual(self.db.query(SampleRecord).count(), 1)

    def test_review_hint_warns_on_similar_manual_item_and_api_excel_upload_stays_disabled(self):
        # Simulate a manually created UI record with shortened sponsor name
        self.db.add(
            SampleRecord(
                study_code="TLP2026-001",
                intake_request_code="TLP2026-001",
                needs_official_code=True,
                glp_type="GLP",
                sponsor_name="DB Medikal",
                test_item_name="Drape (Drep)",
                requested_analysis="İrritasyon Testi – Deri Maruziyeti · ISO 10993-23",
                stored_status="EXPECTED",
                workflow={},
            )
        )
        self.db.commit()

        xlsx = _build_workbook(
            self.work_dir / "hint.xlsx",
            glp_rows=[
                {
                    "A": 7,
                    "B": "İrritasyon Testi- - ISO 10993-23",
                    "C": "Drape (Drep)",
                    "F": "DB Medikal Arge Ithalat Ihracat Limited Sirketi",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                }
            ],
            nonglp_rows=[],
        )
        plan = plan_study_status_import(self.db, load_study_status_rows(xlsx), snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan.counts["INSERT_NEW"], 1)
        self.assertEqual(plan.counts["REVIEW_HINTS"], 1)
        self.assertTrue(any("REVIEW_HINT" in w for w in plan.actions[0].warnings))

        # Verify UI/API bulk Excel upload endpoint stays permanently removed
        resp = self.client.post("/api/v1/samples/import-excel", headers=_auth(self.admin))
        self.assertIn(resp.status_code, (404, 405))

    def test_forenscope_import_never_inherits_legacy_sponsor_contract_overdue(self):
        """Regression for Critical #2: brand-new Dec 2026 ForenScope row must NOT get March 2026 contract overdue."""
        xlsx = _build_workbook(
            self.work_dir / "forenscope.xlsx",
            glp_rows=[
                {
                    "A": 4,
                    "B": "OECD TG 423",
                    "C": "ForenScope Fingerprint Reagent",
                    "D": "Ezgi Nur AKIN",
                    "E": "Forenscope Scientific Teknoloji Limited Şirketi",
                    "F": "Forenscope Scientific Teknoloji Limited Şirketi",
                    "L": datetime(2026, 12, 3, 0, 0),
                    "R": datetime(2026, 12, 30, 0, 0),
                    "S": datetime(2026, 12, 30, 0, 0),
                    "T": datetime(2026, 1, 30, 0, 0),
                    "U": datetime(2026, 2, 2, 0, 0),
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                }
            ],
            nonglp_rows=[],
        )
        plan = plan_study_status_import(self.db, load_study_status_rows(xlsx), snapshot_date=date(2026, 12, 15))
        apply_study_status_import(self.db, plan, actor_user_id=self.admin.id, actor_user_email=self.admin.email)

        rec = self.db.query(SampleRecord).filter_by(test_item_name="ForenScope Fingerprint Reagent").one()
        resp = self.client.get(f"/api/v1/samples/{rec.id}", headers=_auth(self.admin))
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertIsNone(body["contract_commitment_date"])
        self.assertFalse(body["is_contract_deadline_exceeded"])
        self.assertFalse(body["is_overdue"])
        self.assertEqual(body["overdue_reasons"], [])
        self.assertIsNone(rec.serial_no)

    def test_dedup_unicode_dash_turkish_i_slash_compound_distinct_batches_and_missing_item_idempotency(self):
        """Regression for Critical #3 and #4."""
        self.db.add_all([
            SampleRecord(
                study_code="GLP2026-083",
                glp_type="GLP",
                sponsor_name="Inceler Medikal",
                test_item_name="Membrane",
                test_item_code="TI-2026-0032",
                requested_analysis="İn Vitro Sitotoksisite",
                stored_status="EXPECTED",
                workflow={},
            ),
            SampleRecord(
                study_code="NGLP-2026-009/010/011",
                glp_type="NON-GLP",
                sponsor_name="GEN İLAÇ",
                test_item_name="Eliglustat",
                requested_analysis="NDMA",
                stored_status="COMPLETED",
                workflow={},
            ),
            SampleRecord(
                study_code="GLP2026-050",
                glp_type="GLP",
                sponsor_name="Batch Co",
                test_item_name="Catheter",
                test_item_code="TI-2026-0010",
                requested_analysis="Akut Sistemik Toksisite",
                stored_status="COMPLETED",
                workflow={},
            ),
        ])
        self.db.commit()

        xlsx = _build_workbook(
            self.work_dir / "complex_dedup.xlsx",
            glp_rows=[
                # 1. En-dash + Turkish İ in test_item_code -> must match GLP2026-083 and skip
                {
                    "A": 1,
                    "B": "İn Vitro Sitotoksisite",
                    "C": "Different Display Name",
                    "F": "Other Sponsor Spelling",
                    "H": "-",
                    "M": "Tİ – 2026–0032",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
                # 2. Compound code component -> must match NGLP-2026-009/010/011 and skip
                {
                    "A": 2,
                    "B": "NDMA",
                    "C": "Eliglustat",
                    "F": "GEN İLAÇ",
                    "H": "NGLP-2026-009",
                    "X": "NON-GLP",
                    "Y": "Biten/Finished",
                },
                # 3. Distinct batch (TI-2026-0055 != TI-2026-0010) -> MUST NOT be falsely skipped!
                {
                    "A": 3,
                    "B": "Akut Sistemik Toksisite",
                    "C": "Catheter",
                    "F": "Batch Co",
                    "H": "-",
                    "M": "TI-2026-0055",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
                # 4. Codeless row with missing test_item_name -> must insert once & stay idempotent on 2nd run
                {
                    "A": 4,
                    "B": "ISO 10993-5 Cytotoxicity",
                    "C": None,
                    "F": "Minimal Sponsor",
                    "H": None,
                    "J": "T26011111IT",
                    "X": "GLP",
                    "Y": "Beklenen/Expected",
                },
            ],
            nonglp_rows=[],
        )

        rows = load_study_status_rows(xlsx)
        plan1 = plan_study_status_import(self.db, rows, snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan1.counts["SKIP_EXISTING_FINGERPRINT"], 1)
        self.assertEqual(plan1.counts["SKIP_EXISTING_CODE"], 1)
        self.assertEqual(plan1.counts["INSERT_NEW"], 2)
        apply_study_status_import(self.db, plan1, actor_user_id=self.admin.id, actor_user_email=self.admin.email)

        # Second run MUST be 100% idempotent even for minimal row missing test_item_name!
        plan2 = plan_study_status_import(self.db, rows, snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan2.counts["INSERT_NEW"], 0)
        self.assertEqual(plan2.counts["SKIP_EXISTING_FINGERPRINT"], 3)
        self.assertEqual(plan2.counts["SKIP_EXISTING_CODE"], 1)

    def test_next_code_advances_past_imported_official_code_and_parsing_edge_cases(self):
        """Regression for Important #5, #6, #7, #8 and Minor #2/#3."""
        # Contacts edge cases
        self.assertEqual(
            parse_excel_contacts("Ali Veli\nali@example.com"),
            [{"name": "Ali Veli", "email": "ali@example.com"}],
        )
        self.assertEqual(
            parse_excel_contacts("Bora MALTEPE / Sinem KİRAZ"),
            [{"name": "Bora MALTEPE", "email": ""}, {"name": "Sinem KİRAZ", "email": ""}],
        )
        self.assertEqual(
            parse_excel_contacts("Ayşe Demir <ayse@test.com>"),
            [{"name": "Ayşe Demir", "email": "ayse@test.com"}],
        )

        long_quote = "Q" * 130  # exceeds 100-char limit
        xlsx = _build_workbook(
            self.work_dir / "edges.xlsx",
            glp_rows=[
                {
                    "A": 1.0,
                    "B": "OECD TG 423",
                    "C": "Edge Product",
                    "F": "Edge Sponsor",
                    "H": "GLP2026-099",
                    "J": long_quote,
                    "O": 106.0,
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
                {
                    # Formula errors in Col H MUST NOT become study_code='#N/A'
                    "A": 2,
                    "B": "OECD TG 423",
                    "C": "Err Product",
                    "F": "Err Sponsor",
                    "H": "#N/A",
                    "S": "15.13.2026",
                    "X": "GLP",
                    "Y": "Planlanan/Planning",
                },
            ],
            nonglp_rows=[
                {
                    # Future reporting date in Non-GLP MUST NOT fabricate COMPLETED / final_sent=True
                    "A": 1,
                    "B": "Future NonGLP Co",
                    "H": "Nitrosamin",
                    "L": "Future Item",
                    "N": "NGLP-2026-020",
                    "S": datetime(2026, 12, 30, 0, 0),
                },
            ],
        )

        rows = load_study_status_rows(xlsx)
        plan = plan_study_status_import(self.db, rows, snapshot_date=date(2026, 12, 15))
        self.assertEqual(plan.counts["INSERT_NEW"], 3)
        apply_study_status_import(self.db, plan, actor_user_id=self.admin.id, actor_user_email=self.admin.email)

        # Next-code MUST advance past GLP2026-099 and NGLP-2026-020
        r_next = self.client.get("/api/v1/samples/next-code", headers=_auth(self.admin))
        self.assertEqual(r_next.status_code, 200)
        self.assertEqual(r_next.json()["next_glp_code"], "GLP2026-100")
        self.assertEqual(r_next.json()["next_non_glp_code"], "NGLP-2026-021")

        # Truncated quote_no fits 100 chars and raw full value preserved in _excel_source; float 106.0 -> "106"
        rec_edge = self.db.query(SampleRecord).filter_by(official_study_code="GLP2026-099").one()
        self.assertEqual(len(rec_edge.quote_no), 100)
        self.assertEqual(rec_edge.received_quantity, "106")
        self.assertEqual(rec_edge.workflow["_excel_source"]["raw_truncated_fields"]["quote_no"], long_quote)

        # Formula error #N/A became None (codeless) with warning
        rec_err = self.db.query(SampleRecord).filter_by(test_item_name="Err Product").one()
        self.assertIsNone(rec_err.official_study_code)

        # Future Non-GLP reporting date did NOT become COMPLETED or final_sent=True
        rec_fut_ng = self.db.query(SampleRecord).filter_by(official_study_code="NGLP-2026-020").one()
        self.assertNotEqual(rec_fut_ng.stored_status, "COMPLETED")
        self.assertIsNone(rec_fut_ng.final_report_date)

        # AuditLog carries actor email
        log = self.db.query(AuditLog).filter_by(entity_id=rec_edge.id, action="ONE_TIME_EXCEL_IMPORT").one()
        self.assertEqual(log.user_email, self.admin.email)

        # CLI --apply without --snapshot-date or invalid --tlp-year MUST fail
        script_path = BACKEND_DIR / "scripts" / "import_study_status_once.py"
        p_no_snap = subprocess.run(
            [sys.executable, str(script_path), "--db", str(_DB_FILE), "--xlsx", str(xlsx), "--apply", "--confirm-backup"],
            capture_output=True, text=True, cwd=str(BACKEND_DIR),
        )
        self.assertNotEqual(p_no_snap.returncode, 0)

        p_bad_year = subprocess.run(
            [sys.executable, str(script_path), "--db", str(_DB_FILE), "--xlsx", str(xlsx), "--tlp-year", "26"],
            capture_output=True, text=True, cwd=str(BACKEND_DIR),
        )
        self.assertNotEqual(p_bad_year.returncode, 0)


if __name__ == "__main__":
    unittest.main()
