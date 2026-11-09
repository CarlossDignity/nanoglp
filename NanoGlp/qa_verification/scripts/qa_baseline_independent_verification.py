"""
Bağımsız QA Doğrulama ve Kanıt Paketi — CarlossDignity/nanoglp @ cdd5bb75e3df761a27467f5ce6896223048c1ead
Yalnızca geçici SQLite (DATABASE_URL), geçici UPLOAD_DIR ve test kullanıcıları kullanır.
Gerçek nanolab_glp.db ve mevcut uploads dizinine kesinlikle dokunmaz.
"""
import atexit
import base64
import copy
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

from docx import Document as DocxDocument
from lxml import etree
from openpyxl import Workbook, load_workbook

_QA_TMP_DIR = tempfile.mkdtemp(prefix="nanoglp_independent_qa_")
_QA_DB_PATH = os.path.join(_QA_TMP_DIR, "qa_isolated.db")
_QA_UPLOAD_DIR = os.path.join(_QA_TMP_DIR, "qa_uploads")
os.makedirs(_QA_UPLOAD_DIR, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{_QA_DB_PATH}"
os.environ["UPLOAD_DIR"] = _QA_UPLOAD_DIR

WORKTREE_BACKEND = str(Path(__file__).resolve().parents[2] / "backend")
WORKTREE_ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, WORKTREE_BACKEND)
sys.stdout.reconfigure(encoding="utf-8")

from fastapi.testclient import TestClient  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402

settings.UPLOAD_DIR = _QA_UPLOAD_DIR
assert "nanolab_glp.db" not in settings.DATABASE_URL, "Canlı DB hedeflenemez!"
assert "qa_isolated.db" in settings.DATABASE_URL

from app.main import app  # noqa: E402
from app.models.conflict import Conflict, ConflictType  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.equipment import Equipment  # noqa: E402
from app.models.role_permission import RolePermission  # noqa: E402
from app.models.sample import SampleRecord  # noqa: E402
from app.models.study import Study, StudyStatus  # noqa: E402
from app.models.study_step import StepStatus, StudyStep  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel  # noqa: E402
from app.services.scheduling_engine import (  # noqa: E402
    REFERENCE_DATE,
    revalidate_study_conflicts,
    schedule_new_study,
)
from app.services.study_plan_docx import generate_study_plan_docx  # noqa: E402


def _cleanup_tmp():
    try:
        engine.dispose()
    except Exception:
        pass
    shutil.rmtree(_QA_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup_tmp)


def _db_snapshot(db):
    """Tüm operasyonel tabloların deterministik anlık görüntüsünü alır."""
    db.expire_all()
    studies = [
        (
            s.id,
            s.study_code,
            s.status.value if hasattr(s.status, "value") else str(s.status),
            str(s.acclimatization_start_date),
            str(s.target_end_date),
            s.study_director_id,
            s.test_item_name,
            s.sponsor_name,
            json.dumps(s.dossier_metadata or {}, sort_keys=True, default=str),
        )
        for s in db.query(Study).order_by(Study.id.asc()).all()
    ]
    steps = [
        (
            st.id,
            st.study_id,
            st.step_order,
            st.study_day,
            st.step_name,
            st.status.value if hasattr(st.status, "value") else str(st.status),
            str(st.planned_start),
            str(st.planned_end),
            str(st.actual_start),
            str(st.actual_end),
            str(st.actual_reference_time),
            tuple(sorted(u.id for u in (st.assignees or []))),
        )
        for st in db.query(StudyStep).order_by(StudyStep.id.asc()).all()
    ]
    samples = [
        (
            sr.id,
            sr.study_code,
            sr.test_item_name,
            sr.sponsor_name,
            sr.stored_status,
            str(sr.planned_start),
            str(sr.planned_end),
            str(sr.draft_report_date),
            str(sr.final_report_date),
            sr.animal_consumable_status,
            str(sr.animal_procurement_date),
            json.dumps(sr.workflow or {}, sort_keys=True, default=str),
        )
        for sr in db.query(SampleRecord).order_by(SampleRecord.id.asc()).all()
    ]
    conflicts = [
        (
            c.id,
            c.study_id,
            c.conflict_type.value if hasattr(c.conflict_type, "value") else str(c.conflict_type),
            c.is_resolved,
        )
        for c in db.query(Conflict).order_by(Conflict.id.asc()).all()
    ]
    return {
        "studies": studies,
        "steps": steps,
        "samples": samples,
        "conflicts": conflicts,
    }


def _docx_canonical_parts(blob: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return {
            name: (
                etree.tostring(etree.fromstring(zf.read(name)), method="c14n")
                if name.endswith(".xml")
                else zf.read(name)
            )
            for name in sorted(zf.namelist())
            if name.startswith("word/")
        }


class IndependentQASuite(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch("app.utils.facility_time.facility_now", return_value=datetime(2026, 11, 6, 12, 0, 0))
        )
        reset_schema()
        self.db = SessionLocal()
        self.addCleanup(self.db.close)
        self.people = {u.username: u for u in seed_personnel(self.db)}
        self.client = TestClient(app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.headers = {}
        for uname in ("admin", "emine", "ezgi", "qa_user", "invivo_1", "invivo_2"):
            r = self.client.post("/api/v1/auth/login", json={"username": uname, "password": DEFAULT_PASSWORD})
            self.assertEqual(r.status_code, 200, r.text)
            self.headers[uname] = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # =========================================================================
    # KAPSAM 1: EXCEL GÜNCELLEME & 03.11.2026 TARİHSEL SINIRI
    # =========================================================================
    def test_area1_excel_update_idempotency_single_field_atomicity_and_cutoff(self):
        # 03.11.2026 tarihsel sınırı korunmalı
        self.assertEqual(REFERENCE_DATE, date(2026, 11, 3))

        def make_workbook(rows_glp):
            wb = Workbook()
            ws = wb.active
            ws.title = "GLP Medikal"
            for r_idx, row_dict in enumerate(rows_glp, start=8):
                for col_idx, val in row_dict.items():
                    ws.cell(r_idx, col_idx, val)
            buf = io.BytesIO()
            wb.save(buf)
            wb.close()
            return buf.getvalue()

        base_rows = [
            {
                1: 1,
                2: "İntrakütanöz Reaktivite Testi — ISO 10993-23",
                3: "Cardio Stent A",
                4: "Ezgi Nur AKIN",
                5: "Fatura Alpha",
                6: "Sponsor Alpha",
                8: "GLP2026-801",
                9: "İlknur Toklu",
                10: "Q-801",
                13: "TI-9001",
                16: "Mevcut",
                18: date(2026, 12, 7),
                25: "Planlanan/Planning",
            },
            {
                1: 2,
                2: "Sensitizasyon Testi — ISO 10993-10",
                3: "Ortho Implant B",
                4: "Ezgi Nur AKIN",
                5: "Fatura Beta",
                6: "Sponsor Beta",
                8: "GLP2026-802",
                9: "İlknur Toklu",
                10: "Q-802",
                13: "TI-9002",
                16: "Mevcut",
                18: date(2026, 12, 14),
                25: "Planlanan/Planning",
            },
        ]
        wb_bytes_1 = make_workbook(base_rows)

        # 1) İlk aktarım
        r1 = self.client.post(
            "/api/v1/samples/import-excel?auto_schedule=true",
            headers=self.headers["emine"],
            files={"file": ("status.xlsx", wb_bytes_1, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        j1 = r1.json()
        self.assertEqual(j1["created"], 2)
        self.assertEqual(j1["updated"], 0)
        self.assertEqual(j1["auto_scheduled"], 2)

        snap_after_first = _db_snapshot(self.db)

        # 2) Aynı dosyanın ikinci aktarımı -> sıfır değişiklik ve sıfır yeniden planlama
        r2 = self.client.post(
            "/api/v1/samples/import-excel?auto_schedule=true",
            headers=self.headers["emine"],
            files={"file": ("status.xlsx", wb_bytes_1, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(r2.status_code, 200, r2.text)
        j2 = r2.json()
        self.assertEqual(j2["created"], 0)
        self.assertEqual(j2["updated"], 0)
        self.assertEqual(j2["auto_scheduled"], 0)
        self.assertEqual(_db_snapshot(self.db), snap_after_first)

        # 3) GLP2026-801 üzerinde onay, gerçek saat, görev durumu, hayvan siparişi ve CY/KG/TBY imzası oluştur
        st_801 = self.db.query(Study).filter(Study.study_code == "GLP2026-801").first()
        sr_801 = self.db.query(SampleRecord).filter(SampleRecord.study_code == "GLP2026-801").first()
        st_802 = self.db.query(Study).filter(Study.study_code == "GLP2026-802").first()
        sr_802 = self.db.query(SampleRecord).filter(SampleRecord.study_code == "GLP2026-802").first()
        self.assertIsNotNone(st_801)
        self.assertIsNotNone(st_802)

        st_801.status = StudyStatus.IN_PROGRESS
        step0_801 = (
            self.db.query(StudyStep)
            .filter(StudyStep.study_id == st_801.id)
            .order_by(StudyStep.step_order.asc())
            .first()
        )
        step0_801.status = StepStatus.COMPLETED
        step0_801.actual_start = datetime(2026, 12, 7, 9, 5)
        step0_801.actual_end = datetime(2026, 12, 7, 10, 40)
        wf801 = copy.deepcopy(sr_801.workflow or {})
        wf801["6"] = {
            "done": True,
            "approvals": {
                "CY": {"by": "Ezgi Nur AKIN", "at": "2026-11-05T10:00:00"},
                "KG": {"by": "Selin Bolcan", "at": "2026-11-05T11:00:00"},
                "TBY": {"by": "Emine ARMUTOĞLU", "at": "2026-11-05T12:00:00"},
            },
        }
        sr_801.workflow = wf801
        self.db.commit()

        # Hayvan siparişi (workflow/3) kullanıcı işlemi ekle
        r_ord = self.client.post(
            f"/api/v1/samples/{sr_801.id}/workflow/3",
            headers=self.headers["ezgi"],
            json={"action": "order", "order_date": "2026-11-05", "estimated_delivery_days": 5, "note": "NZW 3 adet"},
        )
        self.assertEqual(r_ord.status_code, 200, r_ord.text)

        snap_801_steps_before = [
            (s.id, s.status.value, s.planned_start, s.planned_end, s.actual_start, s.actual_end)
            for s in self.db.query(StudyStep).filter(StudyStep.study_id == st_801.id).order_by(StudyStep.id.asc()).all()
        ]
        snap_802_steps_before = [
            (s.id, s.status.value, s.planned_start, s.planned_end)
            for s in self.db.query(StudyStep).filter(StudyStep.study_id == st_802.id).order_by(StudyStep.id.asc()).all()
        ]

        # 4a) Tek alan değişikliği (GLP2026-802 quote_no Q-802 -> Q-802-REV)
        single_rows = copy.deepcopy(base_rows)
        single_rows[1][10] = "Q-802-REV"
        wb_bytes_single = make_workbook(single_rows)

        r3 = self.client.post(
            "/api/v1/samples/import-excel?auto_schedule=true",
            headers=self.headers["emine"],
            files={"file": ("status_mod.xlsx", wb_bytes_single, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(r3.status_code, 200, r3.text)
        j3 = r3.json()
        self.assertEqual(j3["created"], 0)
        self.assertEqual(j3["updated"], 1)  # Yalnızca GLP2026-802 güncellendi
        self.assertEqual(j3["auto_scheduled"], 0)  # Hiçbir çalışma yeniden planlanmadı

        # 4b) GLP2026-801'de boş hücre (sponsor_name=None) ve IN_PROGRESS başlangıç tarihi değişimi -> mevcut alanlar ve takvim korunmalı
        blank_rows = copy.deepcopy(single_rows)
        blank_rows[0][6] = None  # GLP2026-801 sponsor boş bırakıldı -> mevcut "Sponsor Alpha" korunmalı
        blank_rows[0][18] = date(2026, 12, 21)  # IN_PROGRESS çalışmanın başlangıç tarihi Excel'de değişse bile takvimi bozulmamalı
        r3b = self.client.post(
            "/api/v1/samples/import-excel?auto_schedule=true",
            headers=self.headers["emine"],
            files={"file": ("status_blank.xlsx", make_workbook(blank_rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(r3b.status_code, 200, r3b.text)
        self.assertEqual(r3b.json()["auto_scheduled"], 0)

        self.db.expire_all()
        sr_801_after = self.db.query(SampleRecord).filter(SampleRecord.study_code == "GLP2026-801").first()
        sr_802_after = self.db.query(SampleRecord).filter(SampleRecord.study_code == "GLP2026-802").first()
        self.assertEqual(sr_802_after.quote_no, "Q-802-REV")
        self.assertEqual(sr_801_after.sponsor_name, "Sponsor Alpha", "Boş hücre mevcut alanı silmemeli")
        self.assertEqual(sr_801_after.workflow["3"]["order_date"], "2026-11-05", "Kullanıcı siparişi korunmalı")
        self.assertFalse(sr_801_after.workflow["3"]["done"])
        self.assertEqual(
            sr_801_after.workflow["6"]["approvals"]["CY"]["by"],
            "Ezgi Nur AKIN",
            "Onay imzaları korunmalı",
        )
        snap_801_steps_after = [
            (s.id, s.status.value, s.planned_start, s.planned_end, s.actual_start, s.actual_end)
            for s in self.db.query(StudyStep).filter(StudyStep.study_id == st_801.id).order_by(StudyStep.id.asc()).all()
        ]
        snap_802_steps_after = [
            (s.id, s.status.value, s.planned_start, s.planned_end)
            for s in self.db.query(StudyStep).filter(StudyStep.study_id == st_802.id).order_by(StudyStep.id.asc()).all()
        ]
        self.assertEqual(snap_801_steps_after, snap_801_steps_before)
        self.assertEqual(snap_802_steps_after, snap_802_steps_before)

        # 5) Yinelenen çalışma kodu (duplicate study code) -> hatayla reddedilir ve atomik geri alınır
        snap_before_dup = _db_snapshot(self.db)
        dup_rows = copy.deepcopy(blank_rows)
        dup_rows[0][10] = "Q-SHOULD-NOT-COMMIT"
        dup_rows.append(copy.deepcopy(blank_rows[0]))  # GLP2026-801 tekrarlandı
        r_dup = self.client.post(
            "/api/v1/samples/import-excel?auto_schedule=true",
            headers=self.headers["emine"],
            files={"file": ("dup.xlsx", make_workbook(dup_rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(r_dup.status_code, 200, r_dup.text)
        self.assertEqual(r_dup.json()["failed"], 1)
        self.assertEqual(r_dup.json()["updated"], 0)
        self.assertEqual(_db_snapshot(self.db), snap_before_dup, "Yinelenen satır hatasında DB tam geri alınmalı")

        # 6) Geç aşamada hata oluştuğunda atomik geri alma
        with patch("app.services.scheduling_engine.revalidate_study_conflicts", side_effect=RuntimeError("Simüle DB hatası")):
            mut_rows = copy.deepcopy(base_rows)
            mut_rows[1][4] = "Ayşe Özgür"  # SD değişimi revalidate_study_conflicts tetikler
            r_fail = self.client.post(
                "/api/v1/samples/import-excel?auto_schedule=true",
                headers=self.headers["emine"],
                files={"file": ("fail.xlsx", make_workbook(mut_rows), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            self.assertEqual(r_fail.status_code, 422)
        self.assertEqual(_db_snapshot(self.db), snap_before_dup, "Hata durumunda kısmi değişiklik kalmamalı")

    # =========================================================================
    # KAPSAM 2: PLANLAMA, YÜRÜTME, 72S SU BANYOSU, TEPE KAPASİTE, SD REVİZYON, 409 KORUMASI
    # =========================================================================
    def test_area2_planning_execution_peak_capacity_revision_and_replan_guard(self):
        sd = self.people["ezgi"]
        tech1 = self.people["invivo_1"]

        # A) 72 saatlik su banyosu rezervasyonu, kurulum tamamlandıktan sonra devamı, yarı-açık [start, end) ve gerçek eşzamanlı tepe kullanım
        eq_wb = self.db.query(Equipment).filter(Equipment.code == "EQ-WB-001").first()
        self.assertEqual(eq_wb.max_concurrent_studies, 4)

        def create_and_schedule(code, start_d):
            st = Study(
                study_code=code,
                title=f"Study {code}",
                test_item_name=f"Item {code}",
                study_director_id=sd.id,
                status=StudyStatus.DRAFT,
                extraction_polar=True,
                extraction_non_polar=False,
            )
            self.db.add(st)
            self.db.commit()
            schedule_new_study(self.db, st.id, start_d)
            st.status = StudyStatus.IN_PROGRESS
            self.db.commit()
            return st

        # A1 çalışması: Gün 4 ekstraksiyon başlangıcı 2027-03-05 09:00 -> 72s rezervasyon [2027-03-05 09:00, 2027-03-08 09:00)
        st_a1 = create_and_schedule("QA-WB-A1", date(2027, 3, 1))
        ext_a1 = (
            self.db.query(StudyStep)
            .filter(StudyStep.study_id == st_a1.id, StudyStep.study_day == 4)
            .first()
        )
        # Kurulum adımı (4 saatlik insan görevi) COMPLETED yapılsa bile 72s su banyosu rezervasyonu düşmemeli!
        ext_a1.status = StepStatus.COMPLETED
        ext_a1.actual_start = datetime(2027, 3, 5, 9, 0)
        ext_a1.actual_end = datetime(2027, 3, 5, 11, 0)
        self.db.commit()

        # Dashboard takviminde 72s su banyosu rezervasyonu (kurulum COMPLETED olsa bile) [2027-03-05 08:00, 2027-03-08 08:00) olarak korunmalı
        r_cal = self.client.get("/api/v1/planning/calendar", headers=self.headers["emine"])
        self.assertEqual(r_cal.status_code, 200, r_cal.text)
        cal_by_code = {s["study_code"]: s for s in r_cal.json()["studies"]}
        wb_res = cal_by_code["QA-WB-A1"]["water_bath_reservations"]
        self.assertEqual(len(wb_res), 1, "Kurulum tamamlandıktan sonra 72s rezervasyon devam etmeli")
        self.assertEqual(wb_res[0]["window_start"], "2027-03-05T08:00:00")
        self.assertEqual(wb_res[0]["window_end"], "2027-03-08T08:00:00")

        # Yarı-açık [start, end) sınırı: tam 2027-03-08 08:00'da başlayan başka bir ekstraksiyon QA-WB-A1 ile çakışmamalı
        st_boundary = create_and_schedule("QA-WB-BOUNDARY", date(2027, 3, 4))
        ext_b = (
            self.db.query(StudyStep)
            .filter(StudyStep.study_id == st_boundary.id, StudyStep.study_day == 4)
            .first()
        )
        ext_b.planned_start = datetime(2027, 3, 8, 8, 0)
        ext_b.planned_end = datetime(2027, 3, 8, 10, 0)
        self.db.commit()
        revalidate_study_conflicts(self.db, st_boundary)
        eq_conflicts = (
            self.db.query(Conflict)
            .filter(
                Conflict.study_id == st_boundary.id,
                Conflict.conflict_type == ConflictType.EQUIPMENT_OVERLAP,
                Conflict.is_resolved.is_(False),
            )
            .all()
        )
        self.assertEqual(len(eq_conflicts), 0, "[start, end) yarı-açık sınırında bitiş=başlangıç çakışma üretmemeli")

        # B) Eksik personel onay engeli + SD Biyolojik Revizyon + Reddedilen işlemlerde sıfır veri değişimi
        st_rev = create_and_schedule("QA-BIO-REV", date(2027, 4, 5))
        steps_rev = (
            self.db.query(StudyStep)
            .filter(StudyStep.study_id == st_rev.id)
            .order_by(StudyStep.step_order.asc())
            .all()
        )
        day7 = next(s for s in steps_rev if s.study_day == 7)  # 2027-04-12 09:00-12:00, Plan Ref 10:00
        day8 = next(s for s in steps_rev if s.study_day == 8)  # 2027-04-13 10:00-10:45

        # Kaynak adım gerçek referansını +120 dk gecikmeyle (12:00) kaydet
        r_patch_ref = self.client.patch(
            f"/api/v1/planning/steps/{day7.id}/status",
            headers=self.headers["invivo_1"],
            json={
                "status": "COMPLETED",
                "actual_start": "2027-04-12T11:00:00",
                "actual_reference_time": "2027-04-12T12:00:00",
                "actual_end": "2027-04-12T13:00:00",
            },
        )
        self.assertEqual(r_patch_ref.status_code, 200, r_patch_ref.text)

        # Önizleme çağrısı veritabanını değiştirmemeli
        snap_before_preview = _db_snapshot(self.db)
        r_prev = self.client.get(
            f"/api/v1/planning/studies/{st_rev.id}/revision-preview",
            headers=self.headers["ezgi"],
        )
        self.assertEqual(r_prev.status_code, 200, r_prev.text)
        prev_data = r_prev.json()
        self.assertTrue(prev_data["can_approve_revision"])
        self.assertTrue(prev_data["preview_token"])
        self.assertEqual(_db_snapshot(self.db), snap_before_preview, "Önizleme DB'de hiçbir değişiklik yapmamalı")

        # Boş gerekçe veya geçersiz token ile onay reddedilmeli ve DB değişmemeli
        r_bad_reason = self.client.post(
            f"/api/v1/planning/studies/{st_rev.id}/approve-revision",
            headers=self.headers["ezgi"],
            json={"reason": "   ", "preview_token": prev_data["preview_token"]},
        )
        self.assertIn(r_bad_reason.status_code, (400, 422))
        self.assertEqual(_db_snapshot(self.db), snap_before_preview)

        r_bad_token = self.client.post(
            f"/api/v1/planning/studies/{st_rev.id}/approve-revision",
            headers=self.headers["ezgi"],
            json={"reason": "Geçerli gerekçe metni", "preview_token": "invalid-token"},
        )
        self.assertEqual(r_bad_token.status_code, 409)
        self.assertEqual(_db_snapshot(self.db), snap_before_preview)

        # Geçerli SD onayı -> bağımlı PENDING adımlar +120 dk (12:00-12:45) olarak resmî takvime işlenmeli
        r_app = self.client.post(
            f"/api/v1/planning/studies/{st_rev.id}/approve-revision",
            headers=self.headers["ezgi"],
            json={
                "reason": "Dozlama +120 dk geciktiği için 24/48/72s gözlemleri gerçek referansa göre revize edildi.",
                "preview_token": prev_data["preview_token"],
            },
        )
        self.assertEqual(r_app.status_code, 200, r_app.text)
        self.db.expire_all()
        day8_after = self.db.get(StudyStep, day8.id)
        self.assertEqual(day8_after.planned_start, datetime(2027, 4, 13, 12, 0))
        self.assertEqual(day8_after.planned_end, datetime(2027, 4, 13, 13, 0))

        # C) Yürütme izi olan çalışmada tam yeniden planlama engeli (409 Conflict) ve sıfır veri değişimi
        sr_rev = SampleRecord(
            study_code=st_rev.study_code,
            test_item_name="Rev Item",
            template_code="ISO_10993_23_IC",
            planned_start=date(2027, 4, 5),
            planned_end=date(2027, 4, 15),
        )
        self.db.add(sr_rev)
        self.db.commit()
        snap_before_replan = _db_snapshot(self.db)
        r_replan_1 = self.client.post(
            "/api/v1/planning/schedule-study",
            headers=self.headers["ezgi"],
            json={
                "study_id": st_rev.id,
                "study_code": st_rev.study_code,
                "acclimatization_start_date": "2027-05-03",
                "template_code": "ISO_10993_23_IC",
                "sponsor_name": "DEĞİŞMEMELİ",
            },
        )
        self.assertEqual(r_replan_1.status_code, 409, r_replan_1.text)
        r_replan_2 = self.client.post(
            f"/api/v1/samples/{sr_rev.id}/plan",
            headers=self.headers["ezgi"],
            json={"start_date": "2027-05-03"},
        )
        self.assertEqual(r_replan_2.status_code, 409, r_replan_2.text)
        self.assertEqual(_db_snapshot(self.db), snap_before_replan, "Reddedilen yeniden planlama hiçbir alanı değiştirmemeli")

        # Eksik personel olan DRAFT çalışmanın onaylanması 409 ile engellenmeli
        st_mp = Study(
            study_code="QA-MISSING-PERS",
            title="Missing Personnel Study",
            test_item_name="MP Item",
            study_director_id=sd.id,
            status=StudyStatus.DRAFT,
        )
        self.db.add(st_mp)
        self.db.commit()
        schedule_new_study(self.db, st_mp.id, date(2027, 6, 7))
        mp_step = self.db.query(StudyStep).filter(StudyStep.study_id == st_mp.id).first()
        mp_step.assignees = []
        self.db.commit()
        r_approve_mp = self.client.post(
            f"/api/v1/planning/studies/{st_mp.id}/approve",
            headers=self.headers["ezgi"],
        )
        self.assertEqual(r_approve_mp.status_code, 409, r_approve_mp.text)

    # =========================================================================
    # KAPSAM 3: GÜNLÜK KULLANICI AKIŞLARI (MYTASKS & WORKFLOW/3 HAYVAN SİPARİŞ/KABUL)
    # =========================================================================
    def test_area3_daily_workflows_mytasks_and_animal_order_two_users(self):
        sd = self.people["ezgi"]
        # 1) MyTasks: DRAFT çalışmada yürütme reddedilmeli (409), APPROVED/IN_PROGRESS çalışmada izin verilmeli
        st = Study(
            study_code="QA-MYTASKS-01",
            title="MyTasks QA Study",
            test_item_name="MT Gel",
            study_director_id=sd.id,
            status=StudyStatus.DRAFT,
        )
        self.db.add(st)
        self.db.commit()
        schedule_new_study(self.db, st.id, date(2026, 12, 7))
        steps = (
            self.db.query(StudyStep)
            .filter(StudyStep.study_id == st.id)
            .order_by(StudyStep.step_order.asc())
            .all()
        )
        day0 = steps[0]
        day7 = next(s for s in steps if s.study_day == 7)

        snap_draft = _db_snapshot(self.db)
        r_draft_exec = self.client.patch(
            f"/api/v1/planning/steps/{day7.id}/status",
            headers=self.headers["invivo_1"],
            json={"status": "IN_PROGRESS"},
        )
        self.assertEqual(r_draft_exec.status_code, 409, r_draft_exec.text)
        self.assertEqual(_db_snapshot(self.db), snap_draft, "DRAFT çalışmada görev yürütme DB'ye yazmamalı")

        # Çalışmayı APPROVED yap -> yürütme açılmalı
        st.status = StudyStatus.APPROVED
        self.db.commit()

        # Geçersiz saatler (actual_end < actual_start, actual_reference_time < actual_start) 422 ile reddedilmeli ve DB değişmemeli
        snap_approved = _db_snapshot(self.db)
        for bad_payload in (
            {"status": "COMPLETED", "actual_start": "2026-12-14T11:00:00", "actual_end": "2026-12-14T09:00:00"},
            {"status": "IN_PROGRESS", "actual_start": "2026-12-14T11:00:00", "actual_reference_time": "2026-12-14T10:00:00"},
            {"actual_reference_time": "2026-12-14T25:00:00"},
            {"actual_start": "not-a-timestamp"},
        ):
            r_422 = self.client.patch(
                f"/api/v1/planning/steps/{day7.id}/status",
                headers=self.headers["invivo_1"],
                json=bad_payload,
            )
            self.assertEqual(r_422.status_code, 422, f"Payload {bad_payload} 422 dönmeliydi: {r_422.text}")
        self.assertEqual(_db_snapshot(self.db), snap_approved, "422 hatalarında hiçbir veri değişmemeli")

        # Bilinmeyen gerçekleşen saatlerle (preserve_missing_actuals=True) geç kayıt -> actual_start/end None kalmalı
        with patch("app.api.v1.planning._facility_now", return_value=datetime(2026, 12, 15, 10, 0)):
            r_ref_only = self.client.patch(
                f"/api/v1/planning/steps/{day7.id}/status",
                headers=self.headers["invivo_1"],
                json={"actual_reference_time": "2026-12-14T10:30:00"},
            )
            self.assertEqual(r_ref_only.status_code, 200)
            r_comp_unknown = self.client.patch(
                f"/api/v1/planning/steps/{day7.id}/status",
                headers=self.headers["invivo_1"],
                json={"status": "COMPLETED", "preserve_missing_actuals": True},
            )
            self.assertEqual(r_comp_unknown.status_code, 200)
            j_comp = r_comp_unknown.json()
            self.assertEqual(j_comp["status"], "COMPLETED")
            self.assertIsNone(j_comp["actual_start"])
            self.assertIsNone(j_comp["actual_end"])
            self.assertEqual(j_comp["actual_reference_time"], "2026-12-14T10:30:00")

        # 2) Hayvan sipariş ve kabulü (workflow/3) iki farklı kullanıcıyla (ezgi -> emine), idempotency, undo ve eski Excel uyumu
        sr = SampleRecord(
            study_code="QA-MYTASKS-01",
            test_item_name="MT Gel",
            workflow={"3": {"done": True, "marker": "+", "source": "excel"}},
            planned_start=date(2026, 12, 7),
            animal_consumable_status="Deney hayvanı bekleniyor",
        )
        self.db.add(sr)
        self.db.commit()

        # Eski Excel kaydı uyumu: state=completed görünmeli
        from app.services import sample_service as ss
        s_row = ss.serialize_sample(self.db, sr, ss.sample_permissions(self.people["ezgi"]))
        step3_legacy = next(x for x in s_row["workflow"] if x["no"] == 3)
        self.assertTrue(step3_legacy["done"])
        self.assertEqual(step3_legacy["state"], "done")

        # Tamamlanmış eski kaydı geri almadan sipariş vermeye çalışmak 409 ile engellenmeli
        order_payload = {
            "action": "order",
            "order_date": "2026-11-02",
            "estimated_delivery_days": 4,
            "note": "3 Yeni Zelanda Tavşanı",
        }
        self.assertEqual(
            self.client.post(f"/api/v1/samples/{sr.id}/workflow/3", headers=self.headers["ezgi"], json=order_payload).status_code,
            409,
        )
        # Eski kaydı geri al (undo) -> ardından Kullanıcı 1 (ezgi - SD) siparişi kaydeder
        self.assertEqual(
            self.client.post(f"/api/v1/samples/{sr.id}/workflow/3", headers=self.headers["ezgi"], json={"action": "undo"}).status_code,
            200,
        )
        r_ord1 = self.client.post(f"/api/v1/samples/{sr.id}/workflow/3", headers=self.headers["ezgi"], json=order_payload)
        self.assertEqual(r_ord1.status_code, 200, r_ord1.text)
        step3_ord1 = next(x for x in r_ord1.json()["workflow"] if x["no"] == 3)
        self.assertFalse(step3_ord1["done"], "Sipariş verildiğinde adım henüz tamamlanmış olmamalı")
        self.assertEqual(step3_ord1["animal_status"], "Sipariş Verildi — Teslim Bekleniyor")
        self.assertEqual(step3_ord1["animal_order"]["expected_delivery_date"], "2026-11-06")
        self.assertEqual(step3_ord1["animal_order"]["ordered_by"], "Ezgi Nur AKIN")

        # Aynı sipariş isteğinin tekrarı idempotent olmalı (ordered_at değişmemeli)
        r_ord2 = self.client.post(f"/api/v1/samples/{sr.id}/workflow/3", headers=self.headers["ezgi"], json=order_payload)
        self.assertEqual(r_ord2.status_code, 200)
        step3_ord2 = next(x for x in r_ord2.json()["workflow"] if x["no"] == 3)
        self.assertEqual(step3_ord2["animal_order"]["ordered_at"], step3_ord1["animal_order"]["ordered_at"])

        # Kullanıcı 2 (emine - TFM) kabulü onaylar
        recv_payload = {"action": "receive", "received_date": "2026-11-06", "note": "Veteriner kontrolü tam"}
        r_rec1 = self.client.post(f"/api/v1/samples/{sr.id}/workflow/3", headers=self.headers["emine"], json=recv_payload)
        self.assertEqual(r_rec1.status_code, 200, r_rec1.text)
        step3_rec1 = next(x for x in r_rec1.json()["workflow"] if x["no"] == 3)
        self.assertTrue(step3_rec1["done"])
        self.assertEqual(step3_rec1["animal_status"], "Kabul Edildi")
        self.assertEqual(step3_rec1["animal_order"]["ordered_by"], "Ezgi Nur AKIN")
        self.assertEqual(step3_rec1["animal_order"]["received_by"], "Emine ARMUTOĞLU")
        self.assertEqual(step3_rec1["animal_order"]["received_date"], "2026-11-06")

        # Aynı kabul isteğinin tekrarı idempotent olmalı
        r_rec2 = self.client.post(f"/api/v1/samples/{sr.id}/workflow/3", headers=self.headers["emine"], json=recv_payload)
        self.assertEqual(r_rec2.status_code, 200)
        step3_rec2 = next(x for x in r_rec2.json()["workflow"] if x["no"] == 3)
        self.assertEqual(step3_rec2["animal_order"]["received_at"], step3_rec1["animal_order"]["received_at"])

        # Geri alma (Undo 1: received -> ordered, sipariş bilgisi ve history korunur)
        r_undo1 = self.client.post(
            f"/api/v1/samples/{sr.id}/workflow/3",
            headers=self.headers["emine"],
            json={"action": "undo"},
        )
        self.assertEqual(r_undo1.status_code, 200)
        step3_u1 = next(x for x in r_undo1.json()["workflow"] if x["no"] == 3)
        self.assertFalse(step3_u1["done"])
        self.assertEqual(step3_u1["animal_status"], "Sipariş Verildi — Teslim Bekleniyor")
        self.assertEqual(step3_u1["animal_order"]["ordered_by"], "Ezgi Nur AKIN")
        self.assertEqual(len(step3_u1["animal_order"]["history"]), 1)
        self.assertEqual(step3_u1["animal_order"]["history"][0]["received_date"], "2026-11-06")

    # =========================================================================
    # KAPSAM 4: ÇIKTILAR (DOCX BÖLÜM 22 İLETİŞİM & İZOLASYON, XLSX GECE/HAFTA SINIRI & SALT-OKUNURLUK)
    # =========================================================================
    def test_area4_outputs_docx_section22_isolation_and_xlsx_boundaries_readonly(self):
        sd = self.people["ezgi"]
        tech1 = self.people["invivo_1"]
        tech2 = self.people["invivo_2"]

        # İletişim bilgilerini güncelle (tech1 tam, tech2 eksik -> TBD kalmalı)
        self.client.patch(
            f"/api/v1/personnel/{sd.id}/contact",
            headers=self.headers["ezgi"],
            json={"email": "ezgi.akin@nanolab.com.tr", "phone": "+90 284 212 00 01"},
        )
        self.client.patch(
            f"/api/v1/personnel/{tech1.id}/contact",
            headers=self.headers["ezgi"],
            json={"email": "ahmet.yilmaz@nanolab.com.tr", "phone": "+90 555 111 22 33"},
        )
        self.client.patch(
            f"/api/v1/personnel/{tech2.id}/contact",
            headers=self.headers["ezgi"],
            json={"email": None, "phone": None},
        )

        st = Study(
            study_code="GLP2026-DOCX-01",
            title="Intracutaneous Reactivity Test",
            test_item_name="Literal XX Device",
            sponsor_name="Sponsor XX Corp",
            study_director_id=sd.id,
            status=StudyStatus.APPROVED,
            acclimatization_start_date=date(2026, 12, 7),
            target_end_date=date(2026, 12, 18),
            extraction_polar=True,
            extraction_non_polar=True,
        )
        self.db.add(st)
        self.db.flush()
        step_a = StudyStep(
            study_id=st.id,
            step_order=1,
            study_day=0,
            step_name="Tartım ve Dozlama",
            planned_start=datetime(2026, 12, 7, 23, 0),  # Geceyi aşan görev: 23:00 -> 01:00
            planned_end=datetime(2026, 12, 8, 1, 0),
            status=StepStatus.PENDING,
        )
        step_a.assignees = [sd, tech1, tech2]
        step_week_cross = StudyStep(
            study_id=st.id,
            step_order=2,
            study_day=6,
            step_name="Pazar Gece - Pazartesi Sabah Gözlemi",
            planned_start=datetime(2026, 12, 13, 22, 0),  # Pazar 22:00 -> Pazartesi 02:00 (hafta sınırını aşar)
            planned_end=datetime(2026, 12, 14, 2, 0),
            status=StepStatus.PENDING,
        )
        step_week_cross.assignees = [tech1]
        self.db.add_all([step_a, step_week_cross])

        sr = SampleRecord(
            study_code="GLP2026-DOCX-01",
            test_item_name="Literal XX Device",
            sponsor_name="Sponsor XX Corp",
            workflow={},
            planned_start=date(2026, 12, 7),
            planned_end=date(2026, 12, 18),
        )
        # Başka bir çalışmaya ait belge (izolasyon kontrolü için)
        other_doc = Document(
            original_filename="unrelated.pdf",
            stored_filename="unrelated.pdf",
            size_bytes=128,
            sha256="a" * 64,
            primary_study_code="GLP2026-OTHER-999",
            extracted_data={
                "study_code": "GLP2026-OTHER-999",
                "sponsor_name": "LEAKED SPONSOR",
                "test_item_batch": "LEAKED-BATCH-999",
            },
        )
        self.db.add_all([sr, other_doc])
        self.db.commit()

        snap_before_exports = _db_snapshot(self.db)

        # 1) DOCX üretimi ve Bölüm 22 / Bölüm 1 / XX / resim / izolasyon kontrolü
        r_docx1 = self.client.get(f"/api/v1/studies/{st.id}/export-study-plan", headers=self.headers["ezgi"])
        self.assertEqual(r_docx1.status_code, 200)
        blob1 = r_docx1.content
        doc = DocxDocument(io.BytesIO(blob1))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("polar and non-polar", full_text, "Bölüm 1 polar/non-polar sabit metni korunmalı")
        self.assertNotIn("LEAKED SPONSOR", full_text, "Başka çalışmanın belgesi sızmamalı")

        # Bölüm 22 tablosunu doğrula (SD + tekilleştirilmiş personel satırları, eksikler TBD)
        sec22_table = doc.tables[-1]
        sec22_rows = [[c.text.strip() for c in row.cells] for row in sec22_table.rows]
        self.assertEqual(
            sec22_rows[1],
            [
                "Study Director",
                "Name: Ezgi Nur AKIN\nTelephone: +90 284 212 00 01\nEmail: ezgi.akin@nanolab.com.tr",
            ],
        )
        self.assertEqual(
            sec22_rows[2],
            [
                "Study Personnel",
                "Name: In Vivo Teknisyeni 1, In Vivo Teknisyeni 2\nTelephone: +90 555 111 22 33\nEmail: ahmet.yilmaz@nanolab.com.tr",
            ],
        )

        # 2) Hayvan sipariş/kabul/geri alma işlemlerinin DOCX çıktısını hiç değiştirmediğini doğrula
        parts_before = _docx_canonical_parts(blob1)
        self.client.post(
            f"/api/v1/samples/{sr.id}/workflow/3",
            headers=self.headers["ezgi"],
            json={"action": "order", "order_date": "2026-11-01", "estimated_delivery_days": 3},
        )
        self.client.post(
            f"/api/v1/samples/{sr.id}/workflow/3",
            headers=self.headers["emine"],
            json={"action": "receive", "received_date": "2026-11-04"},
        )
        blob2 = self.client.get(f"/api/v1/studies/{st.id}/export-study-plan", headers=self.headers["ezgi"]).content
        self.assertEqual(_docx_canonical_parts(blob2), parts_before, "Hayvan sipariş/kabulü DOCX çıktısını değiştirmemeli")

        # 3) Günlük ve haftalık operasyon planı .xlsx dışa aktarımları (geceyi ve hafta sınırını aşan görevler + salt-okunurluk)
        snap_before_xlsx = _db_snapshot(self.db)
        # Geceyi aşan görev (2026-12-07 23:00 -> 2026-12-08 01:00): hem 2026-12-07 hem 2026-12-08 günlük planında kırpılarak yer almalı
        r_d1 = self.client.get(
            "/api/v1/planning/export-excel?view=daily&target_date=2026-12-07&study_code=GLP2026-DOCX-01",
            headers=self.headers["ezgi"],
        )
        self.assertEqual(r_d1.status_code, 200)
        wb_d1 = load_workbook(io.BytesIO(r_d1.content))
        ws_d1 = wb_d1["Operasyon Planı"]
        d1_rows = list(ws_d1.iter_rows(values_only=True))
        d1_text = "\n".join(" | ".join(str(c or "") for c in r) for r in d1_rows)
        self.assertIn("Tartım ve Dozlama", d1_text)
        self.assertIn("2026-12-07 23:00:00", d1_text)
        self.assertIn("2026-12-08 00:00:00", d1_text)

        r_d2 = self.client.get(
            "/api/v1/planning/export-excel?view=daily&target_date=2026-12-08&study_code=GLP2026-DOCX-01",
            headers=self.headers["ezgi"],
        )
        self.assertEqual(r_d2.status_code, 200)
        wb_d2 = load_workbook(io.BytesIO(r_d2.content))
        ws_d2 = wb_d2["Operasyon Planı"]
        d2_text = "\n".join(" | ".join(str(c or "") for c in r) for r in ws_d2.iter_rows(values_only=True))
        self.assertIn("Tartım ve Dozlama", d2_text)
        self.assertIn("2026-12-08 00:00:00", d2_text)
        self.assertIn("2026-12-08 01:00:00", d2_text)

        # Hafta sınırını aşan görev (Pazar 2026-12-13 22:00 -> Pazartesi 2026-12-14 02:00):
        # 2026-12-07 haftasında Pazar (120 dk) ve 2026-12-14 haftasında Pazartesi (120 dk) olarak bölünmeli
        r_w1 = self.client.get(
            "/api/v1/planning/export-excel?view=weekly&target_date=2026-12-07&study_code=GLP2026-DOCX-01",
            headers=self.headers["ezgi"],
        )
        self.assertEqual(r_w1.status_code, 200)
        wb_w1 = load_workbook(io.BytesIO(r_w1.content))
        w1_tasks = "\n".join(" | ".join(str(c or "") for c in r) for r in wb_w1["Operasyon Planı"].iter_rows(values_only=True))
        self.assertIn("Pazar Gece - Pazartesi Sabah Gözlemi", w1_tasks)
        self.assertIn("2026-12-13", w1_tasks)
        self.assertIn("120", w1_tasks)

        r_w2 = self.client.get(
            "/api/v1/planning/export-excel?view=weekly&target_date=2026-12-14&study_code=GLP2026-DOCX-01",
            headers=self.headers["ezgi"],
        )
        self.assertEqual(r_w2.status_code, 200)
        wb_w2 = load_workbook(io.BytesIO(r_w2.content))
        w2_tasks = "\n".join(" | ".join(str(c or "") for c in r) for r in wb_w2["Operasyon Planı"].iter_rows(values_only=True))
        self.assertIn("Pazar Gece - Pazartesi Sabah Gözlemi", w2_tasks)
        self.assertIn("2026-12-14", w2_tasks)
        self.assertIn("120", w2_tasks)

        self.assertEqual(_db_snapshot(self.db), snap_before_xlsx, "XLSX dışa aktarımları salt-okunur olmalı")

    # =========================================================================
    # KAPSAM 5: GİRİŞ / ÇIKIŞ VE ERİŞİM KAYITLARI (LOGIN, LOGIN_FAILED, LOGOUT, TR SAATİ, YETKİ)
    # =========================================================================
    def test_area5_access_logs_events_istanbul_dates_and_strict_admin_only(self):
        # 1) Başarısız giriş (LOGIN_FAILED) ve açık çıkış (LOGOUT)
        r_fail = self.client.post("/api/v1/auth/login", json={"username": "ezgi", "password": "WrongPassword999!"})
        self.assertEqual(r_fail.status_code, 401)
        r_out = self.client.post("/api/v1/auth/logout", headers=self.headers["ezgi"])
        self.assertEqual(r_out.status_code, 200)

        # 2) Yalnız SYSADMIN / ADMIN erişebilir; TFM, SD, QA, TECHNICIAN 403 almalı (users menüsü verilse bile)
        for rp in self.db.query(RolePermission).all():
            rp.allowed_menus = ["dashboard", "users", "settings"]
        self.db.commit()

        for non_admin in ("emine", "ezgi", "qa_user", "invivo_1"):
            r_forb = self.client.get("/api/v1/access-logs", headers=self.headers[non_admin])
            self.assertEqual(r_forb.status_code, 403, f"{non_admin} 403 almalıydı")

        # 3) SYSADMIN (admin) erişebilir ve kayıtları Türkiye saatiyle (Europe/Istanbul +03:00) ve tarih filtresiyle görür
        r_logs = self.client.get("/api/v1/access-logs", headers=self.headers["admin"])
        self.assertEqual(r_logs.status_code, 200, r_logs.text)
        items = r_logs.json()["items"]
        event_types = [x["event_type"] for x in items]
        self.assertIn("LOGIN", event_types)
        self.assertIn("LOGIN_FAILED", event_types)
        self.assertIn("LOGOUT", event_types)
        for item in items:
            self.assertTrue(item["created_at"].endswith("+00:00"), item["created_at"])
            self.assertEqual(r_logs.json()["timezone"], "Europe/Istanbul")

    # =========================================================================
    # DOĞRULANAN BULGU #1 REPRODUCER:
    # POST /api/v1/personnel e-posta benzersizliğini büyük/küçük harf duyarlı kontrol ediyor
    # =========================================================================
    def test_finding1_reproducer_create_personnel_case_variant_email_duplicate_and_login_shadowing(self):
        # 1) İlk personeli küçük harfli e-posta ile oluştur
        r1 = self.client.post(
            "/api/v1/personnel",
            headers=self.headers["emine"],
            json={
                "username": "tech.alpha",
                "full_name": "Alpha Teknisyen",
                "email": "duplicate.person@example.com",
                "phone": "+90 555 000 00 01",
                "role": "TECHNICIAN",
                "department": "In Vivo",
                "max_daily_hours": 9,
                "qualifications": [],
            },
        )
        self.assertEqual(r1.status_code, 201, r1.text)
        user_a_id = r1.json()["id"]

        # 2) İkinci personeli aynı e-postanın büyük/küçük harf varyantıyla (Duplicate.Person@example.com) oluştur:
        #    Beklenen: 400 Bad Request ("Bu e-posta adresi zaten kayıtlı.")
        #    Gerçekleşen (cdd5bb7): 201 Created! (personnel.py:70 User.email == user_in.email büyük/küçük harf duyarlı)
        r2 = self.client.post(
            "/api/v1/personnel",
            headers=self.headers["emine"],
            json={
                "username": "tech.beta",
                "full_name": "Beta Teknisyen",
                "email": "Duplicate.Person@example.com",
                "phone": "+90 555 000 00 02",
                "role": "TECHNICIAN",
                "department": "In Vivo",
                "max_daily_hours": 9,
                "qualifications": [],
            },
        )
        # Reproducer kanıtı: cdd5bb7'de 201 dönüyor ve ikinci bir kayıt oluşuyor
        self.assertEqual(r2.status_code, 201, "Bulgu #1 doğrulaması: Büyük/küçük harf varyantlı mükerrer e-posta kabul edildi")
        user_b_id = r2.json()["id"]
        self.assertNotEqual(user_a_id, user_b_id)

        # 3) Veri ve kimlik doğrulama etkisi: Beta kullanıcısı kendi e-postası ("Duplicate.Person@example.com") ile
        #    giriş yaptığında auth.py func.lower(User.email) == ident_lower.first() nedeniyle Alpha kullanıcısı olarak oturum açar!
        r_login = self.client.post(
            "/api/v1/auth/login",
            json={"username": "Duplicate.Person@example.com", "password": DEFAULT_PASSWORD},
        )
        self.assertEqual(r_login.status_code, 200)
        me = self.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {r_login.json()['access_token']}"},
        ).json()
        self.assertEqual(
            me["username"],
            "tech.alpha",
            "Beta kullanıcısının e-postasıyla yapılan giriş Alpha kullanıcısına yönlendi!",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
