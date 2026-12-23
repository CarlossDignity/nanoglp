"""NanoGLP Faz 1 Kapanış — Kapsamlı otomatik kabul, güvenlik, 7+ sayfa PDF, çoklu form ve rapor tutarlılık testleri.

Tüm testler yalnızca sentetik çalışma kodları (SYNTH-2026-...) ve izole geçici SQLite veritabanı +
geçici yükleme dizini kullanır. Hiçbir gerçek müşteri/çalışma kaydı veya canlı OpenAI çağrısı içermez.
OCR çıktıları üretim HTTP arayüzünden değil, yalnızca test düzeneğindeki unittest.mock.patch ile enjekte edilir.
"""

from datetime import date, datetime, timedelta
import io
import os
import tempfile
import unittest
from unittest.mock import patch

import fitz  # PyMuPDF
from docx import Document as DocxDocument
from fastapi.testclient import TestClient

_TMP_RAW = tempfile.TemporaryDirectory(prefix="nanoglp_faz1_closure_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_RAW.name}/test_faz1.db"
os.environ["UPLOAD_DIR"] = f"{_TMP_RAW.name}/uploads"
os.environ["SEED_DEMO_SAMPLES"] = "false"

from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.document import Document as DbDocument
from app.models.raw_data_verification import RawFieldVerification, RawManualEntry
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.study_step import StudyStep, StepStatus
from app.models.user import User, UserRole
from app.services import document_parser as parser_svc
from app.services import fm084 as fm084_service
from app.services import raw_data_verification as svc
from app.utils.security import create_access_token, get_password_hash


def _make_synthetic_pdf(page_texts: list[str]) -> bytes:
    doc = fitz.open()
    for txt in page_texts:
        page = doc.new_page()
        page.insert_text((72, 72), txt, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "username": user.username, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


class Faz1ClosureAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        cls.client = TestClient(app)

        db = SessionLocal()
        try:
            cls.operator = User(
                username="synth_op1",
                email="op1@synth.test",
                full_name="Sentetik Operatör 1",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.TECHNICIAN,
                is_active=True,
            )
            cls.other_operator = User(
                username="synth_op2",
                email="op2@synth.test",
                full_name="Yetkisiz Operatör 2",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.TECHNICIAN,
                is_active=True,
            )
            cls.reviewer_sd = User(
                username="synth_sd1",
                email="synth-sd1@example.com",
                full_name="Sentetik Çalışma Direktörü",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.STUDY_DIRECTOR,
                is_active=True,
            )
            cls.unrelated_sd = User(
                username="synth_sd2",
                email="sd2@synth.test",
                full_name="Başka Çalışmanın SD'si",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.STUDY_DIRECTOR,
                is_active=True,
            )
            cls.qa_user = User(
                username="synth_qa1",
                email="qa1@synth.test",
                full_name="Sentetik QA",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.QA,
                is_active=True,
            )
            db.add_all([cls.operator, cls.other_operator, cls.reviewer_sd, cls.unrelated_sd, cls.qa_user])
            db.commit()
            for u in (cls.operator, cls.other_operator, cls.reviewer_sd, cls.unrelated_sd, cls.qa_user):
                db.refresh(u)

            cls.op_headers = _auth_header(cls.operator)
            cls.other_op_headers = _auth_header(cls.other_operator)
            cls.sd_headers = _auth_header(cls.reviewer_sd)
            cls.unrelated_sd_headers = _auth_header(cls.unrelated_sd)
            cls.qa_headers = _auth_header(cls.qa_user)
        finally:
            db.close()

    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def _create_study(
        self,
        code: str,
        raw_templates: dict[str, list[dict]],
        step_specs: list[tuple[int, date, list[User]]] | None = None,
        extra_meta: dict | None = None,
    ) -> tuple[int, dict[int, int]]:
        db = SessionLocal()
        try:
            dmeta = {"raw_form_templates": raw_templates, **(extra_meta or {})}
            base_date = step_specs[0][1] if step_specs else date(2026, 11, 25)
            study = Study(
                study_code=code,
                title=f"Synthetic GLP Study {code}",
                template_code="ISO_10993_23_IC",
                test_item_name="Synthetic Test Item",
                study_director_id=self.reviewer_sd.id,
                qa_officer_id=self.qa_user.id,
                status=StudyStatus.IN_PROGRESS,
                animal_count=3,
                acclimatization_start_date=base_date,
                target_start_date=base_date,
                target_end_date=base_date + timedelta(days=3),
                dossier_metadata=dmeta,
            )
            db.add(study)
            db.flush()

            step_ids_by_order: dict[int, int] = {}
            specs = step_specs or [(1, base_date, [self.operator])]
            for order_no, st_date, assignees in specs:
                step = StudyStep(
                    study_id=study.id,
                    step_order=order_no,
                    step_name=f"Sentetik Adım {order_no}",
                    planned_start=datetime.combine(st_date, datetime.min.time().replace(hour=9)),
                    planned_end=datetime.combine(st_date, datetime.min.time().replace(hour=10)),
                    status=StepStatus.IN_PROGRESS,
                )
                step.assignees = [db.get(User, u.id) for u in assignees]
                db.add(step)
                db.flush()
                step_ids_by_order[order_no] = step.id

            db.commit()
            return study.id, step_ids_by_order
        finally:
            db.close()

    def _upload_with_mock_ocr(
        self,
        study_id: int,
        pdf_bytes: bytes,
        ocr_result: dict,
        *,
        form_code: str = "FM084",
        filename: str = "scan.pdf",
        headers: dict | None = None,
    ):
        with patch.object(svc, "extract_scan_pages", return_value=ocr_result):
            return self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/scan-batches",
                headers=headers or self.sd_headers,
                files={"file": (filename, pdf_bytes, "application/pdf")},
                data={"form_code": form_code},
            )

    # ------------------------------------------------------------------
    # 1) Operatör → Görevlerim → Veri Gir → Çok satırlı kısmi kayıt (FM.084 & FM.090)
    # ------------------------------------------------------------------
    def test_01_batch_partial_save_fm084_and_fm090_and_scoped_task_rows(self):
        today = date(2026, 11, 25)
        raw_tpls = {
            "FM084": [
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-02", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-03", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                # Gelecek görevdeki başka sayfa — bugün görevinde 9 satır değil yalnız bugünkü 3 satır görünmeli!
                {"page_key": "FM084-P2", "day": 0, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 3, "expected_date": (today + timedelta(days=5)).isoformat()},
            ],
            "FM090": [
                {"page_key": "FM090-P1", "day": -5, "row_key": "DAY--5", "field_key": "morning_mortality", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM090-P1", "day": -5, "row_key": "DAY--5", "field_key": "evening_mortality", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM090-P1", "day": -5, "row_key": "DAY--5", "field_key": "dead_count", "unit": "adet", "step_order": 1, "expected_date": today.isoformat()},
            ],
        }
        study_id, steps = self._create_study(
            "SYNTH-F1-001",
            raw_tpls,
            step_specs=[(1, today, [self.operator]), (3, today + timedelta(days=5), [self.operator])],
        )

        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 25, 10, 15)):
            # Görev ekranı yalnız ilgili görevin form örneğini (3 satır FM.084 + 3 alan FM.090) gösterir
            mt = self.client.get(f"/api/v1/planning/my-tasks?target_date={today.isoformat()}", headers=self.op_headers)
            self.assertEqual(mt.status_code, 200)
            task1 = next(t for t in mt.json()["todays_tasks"] if t["id"] == steps[1])
            inst_by_code = {fi["form_code"]: fi for fi in task1["raw_data_summary"]["form_instances"]}
            self.assertEqual(inst_by_code["FM084"]["expected_count"], 3)
            self.assertEqual(inst_by_code["FM084"]["ui_status"], "Giriş Bekliyor")
            self.assertEqual(inst_by_code["FM090"]["expected_count"], 3)

            # FM.084 kısmi kayıt: 1 geçerli, 1 hatalı ('350O'), 1 boş bırakılan zorunlu alan
            b_res = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries/batch",
                headers=self.op_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "step_id": steps[1],
                    "items": [
                        {"row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3450", "unit": "g"},
                        {"row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "350O", "unit": "g"},
                        {"row_key": "ANIMAL-03", "field_key": "weight_g", "raw_value": "", "unit": "g"},
                    ],
                },
            )
            self.assertEqual(b_res.status_code, 200, b_res.text)
            body = b_res.json()
            self.assertEqual(body["saved_count"], 1)
            self.assertEqual(body["error_count"], 1)
            # Yalnızca gerçekten boş bırakılan ANIMAL-03 missing_required sayılır; hatalı girilmiş ANIMAL-02 "boş" sayılmaz!
            self.assertEqual(body["missing_required_count"], 1)
            self.assertEqual(body["missing_required"][0]["row_key"], "ANIMAL-03")

            # FM.090 farklı alan tipleri (enum H/E + integer adet) aynı genel form uç noktasından kaydedilir
            m90 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries/batch",
                headers=self.op_headers,
                json={
                    "form_code": "FM090",
                    "page_key": "FM090-P1",
                    "step_id": steps[1],
                    "items": [
                        {"row_key": "DAY--5", "field_key": "morning_mortality", "raw_value": "H"},
                        {"row_key": "DAY--5", "field_key": "evening_mortality", "raw_value": "H"},
                        {"row_key": "DAY--5", "field_key": "dead_count", "raw_value": "0", "unit": "adet"},
                    ],
                },
            )
            self.assertEqual(m90.status_code, 200, m90.text)
            self.assertEqual(m90.json()["saved_count"], 3)
            self.assertEqual(m90.json()["missing_required_count"], 0)
            self.assertEqual(m90.json()["workspace"]["form_ui_status"], "Tarama Bekliyor")

    # ------------------------------------------------------------------
    # 2) Aynı gün, ertesi gün, gece yarısı sınırı, gelecekteki görev ve yetkili tarih kanıtı
    # ------------------------------------------------------------------
    def test_02_same_day_midnight_boundary_next_day_future_task_and_date_evidence(self):
        day1 = date(2026, 11, 25)
        day_future = date(2026, 11, 28)
        raw_tpls = {
            "FM084": [
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": day1.isoformat()},
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-02", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": day1.isoformat()},
                {"page_key": "FM084-P2", "day": 0, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 3, "expected_date": day_future.isoformat()},
            ]
        }
        study_id, steps = self._create_study(
            "SYNTH-F1-002",
            raw_tpls,
            step_specs=[(1, day1, [self.operator]), (3, day_future, [self.operator])],
        )

        # (a) 23:55 aynı gün -> gecikme yok, observed_date boş (kaynak yok)
        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 25, 23, 55)):
            r1 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3500", "step_id": steps[1]},
            )
            self.assertEqual(r1.status_code, 201, r1.text)
            self.assertFalse(r1.json()["is_late"])
            self.assertIsNone(r1.json()["observed_date"])
            self.assertEqual(r1.json()["planned_date"], day1.isoformat())

            # (b) Gelecek tarihli görev (2026-11-28) -> 409 engellenir
            r_fut = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FM084-P2", "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3600", "step_id": steps[3]},
            )
            self.assertEqual(r_fut.status_code, 409)

        # (c) Gece yarısını geçtikten 5 dk sonra (2026-11-26 00:05) -> ANIMAL-02 gecikmiş görünür ve geç kaydedilir
        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 26, 0, 5)):
            ws_before = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/workspace?form_code=FM084", headers=self.op_headers).json()
            row2_before = next(r for r in ws_before["rows"] if r["row_key"] == "ANIMAL-02")
            self.assertTrue(row2_before["overdue"])
            self.assertEqual(row2_before["ui_status"], "Gecikti")

            r2 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "3510", "step_id": steps[1]},
            )
            self.assertEqual(r2.status_code, 201)
            self.assertTrue(r2.json()["is_late"])
            self.assertEqual(r2.json()["delay_days"], 1)
            self.assertEqual(r2.json()["facility_recorded_date"], "2026-11-26")
            entry2_id = r2.json()["entry_id"]

            # Yetkili tarih kanıtı düzeltmesi ilk dijital kayıt zamanını ve gecikmeyi KORUR
            amend = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries/{entry2_id}/date-evidence",
                headers=self.sd_headers,
                json={"observed_date": "2026-11-25", "reason": "Kâğıt FM.084 formunda 25.11.2026 tarihli tartım teyit edildi."},
            )
            self.assertEqual(amend.status_code, 200, amend.text)
            self.assertEqual(amend.json()["observed_date"], "2026-11-25")
            self.assertTrue(amend.json()["is_late"])
            self.assertEqual(amend.json()["delay_days"], 1)

    # ------------------------------------------------------------------
    # 3) Parça parça P1 & P2 taramaları + hatalı yükleme P1'i bozmaz + yalnız değişen P1 yeniden açılır
    # ------------------------------------------------------------------
    def test_03_incremental_p1_p2_scans_preserve_p1_verification_and_isolate_reopen(self):
        today = date(2026, 11, 25)
        raw_tpls = {
            "FM084": [
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P2", "day": 0, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
            ]
        }
        study_id, steps = self._create_study("SYNTH-F1-003", raw_tpls, step_specs=[(1, today, [self.operator])])

        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 25, 10, 0)):
            for pk, val in (("FM084-P1", "3400"), ("FM084-P2", "3500")):
                self.client.post(
                    f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                    headers=self.op_headers,
                    json={"form_code": "FM084", "page_key": pk, "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": val, "step_id": steps[1]},
                )

            # 1) Yalnız P1 taraması yüklenir ve doğrulanır
            pdf_p1 = _make_synthetic_pdf(["SYNTH-F1-003 P1"])
            upload_p1 = self._upload_with_mock_ocr(
                study_id,
                pdf_p1,
                {
                    "page_count": 1,
                    "ocr_status": "COMPLETED",
                    "pages": [{"pdf_page_number": 1, "detected_study_code": "SYNTH-F1-003", "detected_page_key": "FM084-P1", "detected_observed_date": "2026-11-25", "readings": [{"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_value": "3400", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"}]}],
                },
                filename="P1.pdf",
            )
            row = next(r for r in upload_p1.json()["workspace"]["rows"] if r["page_key"] == "FM084-P1")
            self.assertEqual(row["comparison_status"], svc.COMP_MATCHED)
            self.assertFalse(row["is_verified"])
            v_p1 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.sd_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "row_key": "ANIMAL-01",
                    "field_key": "weight_g",
                    "decision": "VERIFY",
                    "expected_manual_version_id": row["manual_entry"]["current_version_id"],
                    "expected_scan_page_id": row["ocr_reading"]["scan_page_id"],
                },
            )
            self.assertEqual(v_p1.status_code, 200, v_p1.text)
            with SessionLocal() as db:
                verification = db.get(RawFieldVerification, v_p1.json()["verification_id"])
                self.assertEqual(verification.reason, "Manuel değer ile OCR değeri eşleşti. Kaynak PDF doğrulandı.")
                self.assertEqual(verification.comparison_status_at_decision, svc.COMP_MATCHED)
                self.assertEqual(verification.manual_entry_version_id, row["manual_entry"]["current_version_id"])
                self.assertEqual(verification.scan_page_id, row["ocr_reading"]["scan_page_id"])

            # 2) P2 ayrı PDF olarak yüklenir -> P1 doğrulaması GEÇERLİ KALIR, hem P1 hem P2 birikir!
            pdf_p2 = _make_synthetic_pdf(["SYNTH-F1-003 P2"])
            u_p2 = self._upload_with_mock_ocr(
                study_id,
                pdf_p2,
                {
                    "page_count": 1,
                    "ocr_status": "COMPLETED",
                    "pages": [{"pdf_page_number": 1, "detected_study_code": "SYNTH-F1-003", "detected_page_key": "FM084-P2", "readings": [{"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_value": "3500", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"}]}],
                },
                filename="P2.pdf",
            )
            ws2 = u_p2.json()["workspace"]
            by_pk = {r["page_key"]: r for r in ws2["rows"]}
            self.assertTrue(by_pk["FM084-P1"]["is_verified"])
            self.assertEqual(len(ws2["accumulated_pages"]), 2)
            self.assertEqual(by_pk["FM084-P2"]["comparison_status"], svc.COMP_MATCHED)

            # P2 de doğrulanır
            self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.sd_headers,
                json={"form_code": "FM084", "page_key": "FM084-P2", "row_key": "ANIMAL-01", "field_key": "weight_g", "decision": "VERIFY", "reason": "P2 doğrulandı"},
            )

            # 3) Yanlış çalışma + boş sayfa yüklemesi -> Önceki geçerli P1 ve P2 devre dışı KALMAZ!
            pdf_bad = _make_synthetic_pdf(["OTHER-STUDY", ""])
            u_bad = self._upload_with_mock_ocr(
                study_id,
                pdf_bad,
                {
                    "page_count": 2,
                    "ocr_status": "COMPLETED",
                    "pages": [
                        {"pdf_page_number": 1, "detected_study_code": "WRONG-999", "detected_page_key": "FM084-P1", "page_state": "readable"},
                        {"pdf_page_number": 2, "detected_study_code": "SYNTH-F1-003", "detected_page_key": None, "page_state": "blank"},
                    ],
                },
                filename="bad.pdf",
            )
            by_pk_bad = {r["page_key"]: r for r in u_bad.json()["workspace"]["rows"]}
            self.assertTrue(by_pk_bad["FM084-P1"]["is_verified"])
            self.assertTrue(by_pk_bad["FM084-P2"]["is_verified"])

            # 4) Yalnız P1'in yeni geçerli sürümü yüklenir -> YALNIZ P1 yeniden açılır, P2 doğrulu kalır!
            pdf_p1_v2 = _make_synthetic_pdf(["SYNTH-F1-003 P1 rescan v2"])
            u_p1_v2 = self._upload_with_mock_ocr(
                study_id,
                pdf_p1_v2,
                {
                    "page_count": 1,
                    "ocr_status": "COMPLETED",
                    "pages": [{"pdf_page_number": 1, "detected_study_code": "SYNTH-F1-003", "detected_page_key": "FM084-P1", "readings": [{"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_value": "3400", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"}]}],
                },
                filename="P1_v2.pdf",
            )
            by_pk_v2 = {r["page_key"]: r for r in u_p1_v2.json()["workspace"]["rows"]}
            self.assertFalse(by_pk_v2["FM084-P1"]["is_verified"])
            self.assertEqual(by_pk_v2["FM084-P1"]["verification_status"], svc.VERIF_STALE)
            self.assertTrue(by_pk_v2["FM084-P2"]["is_verified"])

            # 5) Aynı dosya tekrar yüklenirse idempotent (kopya yok)
            u_dup = self._upload_with_mock_ocr(study_id, pdf_p1_v2, {"page_count": 1, "ocr_status": "COMPLETED", "pages": []}, filename="P1_v2_retry.pdf")
            self.assertTrue(u_dup.json()["idempotent_replay"])

    # ------------------------------------------------------------------
    # 4) 7+ sayfa (8 sayfalık gerçek PDF) parça parça işleme ve sahte olmayan confidence=None
    # ------------------------------------------------------------------
    def test_04_over_six_pages_real_pdf_chunked_extraction_and_unknown_confidence(self):
        pdf_8 = _make_synthetic_pdf([f"SYNTH-F1-004 Page {i}" for i in range(1, 9)])
        imgs, total_pages, _ = parser_svc.extract_all_pdf_page_images(pdf_8)
        self.assertEqual(total_pages, 8)
        self.assertEqual(len(imgs), 8)

        # extract_scan_pages 8 sayfayı 5 + 3 olarak 2 Vision çağrısında kesintisiz işler ve confidence=None bırakır
        expected_slots = [{"page_key": f"FM084-P{i}", "row_key": "ANIMAL-01", "field_key": "weight_g"} for i in range(1, 9)]
        chunk_calls = []

        def fake_openai(messages, response_schema=None):
            chunk_calls.append(len(messages[1]["content"]))
            if len(chunk_calls) == 1:
                pages = [
                    {"pdf_page_number": p, "detected_study_code": "SYNTH-F1-004", "detected_form_code": "FM084", "detected_page_key": f"FM084-P{p}", "detected_observed_date": None, "page_state": "readable", "readings": [{"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_raw_text": "3500", "ocr_value": "3500", "ocr_unit": "g", "ocr_state": "readable"}]}
                    for p in range(1, 6)
                ]
            else:
                pages = [
                    {"pdf_page_number": p, "detected_study_code": "SYNTH-F1-004", "detected_form_code": "FM084", "detected_page_key": f"FM084-P{p}", "detected_observed_date": None, "page_state": "readable", "readings": [{"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_raw_text": "3500", "ocr_value": "3500", "ocr_unit": "g", "ocr_state": "readable"}]}
                    for p in range(6, 9)
                ]
            return {"pages": pages}

        with patch.object(parser_svc, "_call_openai", side_effect=fake_openai):
            res = svc.extract_scan_pages(pdf_8, "eight_pages.pdf", "SYNTH-F1-004", "FM084", expected_slots)

        self.assertEqual(len(chunk_calls), 2)
        self.assertEqual(res["page_count"], 8)
        self.assertEqual([p["pdf_page_number"] for p in res["pages"]], [1, 2, 3, 4, 5, 6, 7, 8])
        # Sağlayıcı skor vermediği için confidence sahte sayı değil, None olmalıdır!
        self.assertIsNone(res["pages"][6]["readings"][0]["confidence"])

    # ------------------------------------------------------------------
    # 5) 7/4 uyuşmazlık, 4/4 yanlış otomatik eşleşme, sürüm kilidi (409) ve çalışma/görev yetki denetimi (403)
    # ------------------------------------------------------------------
    def test_05_reviewer_version_lock_mismatch_false_match_and_study_authz(self):
        today = date(2026, 11, 25)
        raw_tpls = {
            "FM084": [
                {"page_key": "FM084-P1", "day": 0, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P1", "day": 0, "row_key": "ANIMAL-02", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
            ]
        }
        study_id, steps = self._create_study("SYNTH-F1-005", raw_tpls, step_specs=[(1, today, [self.operator])])

        # Yetkisiz operatör ve başka çalışmanın SD'si 403 ile reddedilir
        self.assertEqual(self.client.get(f"/api/v1/studies/{study_id}/raw-verification/overview", headers=self.other_op_headers).status_code, 403)
        self.assertEqual(self.client.get(f"/api/v1/studies/{study_id}/raw-verification/overview", headers=self.unrelated_sd_headers).status_code, 403)

        # Şablonda olmayan rastgele alan reddedilir (422)
        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 25, 11, 0)):
            bad_slot = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FAKE-P9", "row_key": "ANIMAL-99", "field_key": "weight_g", "raw_value": "7"},
            )
            self.assertEqual(bad_slot.status_code, 422)

            # ANIMAL-01: kâğıt=7, manuel=7, OCR=4 (uyuşmazlık) | ANIMAL-02: kâğıt=7, manuel=4, OCR=4 (yanlış otomatik eşleşme)
            m1 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "7", "step_id": steps[1]},
            )
            m2 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "4", "step_id": steps[1]},
            )
            e2_id = m2.json()["entry_id"]

            pdf = _make_synthetic_pdf(["SYNTH-F1-005 P1: A1=7, A2=7"])
            self._upload_with_mock_ocr(
                study_id,
                pdf,
                {
                    "page_count": 1,
                    "ocr_status": "COMPLETED",
                    "pages": [
                        {
                            "pdf_page_number": 1,
                            "detected_study_code": "SYNTH-F1-005",
                            "detected_page_key": "FM084-P1",
                            "readings": [
                                {"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_value": "4", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"},
                                {"row_key": "ANIMAL-02", "field_key": "weight_g", "ocr_value": "4", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"},
                            ],
                        }
                    ],
                },
            )

            # İnceleme kuyruğunda uyuşmazlık (ANIMAL-01) otomatik eşleşmeden (ANIMAL-02) ÖNCE gelir!
            q = self.client.get(f"/api/v1/studies/{study_id}/raw-verification/review-queue", headers=self.sd_headers).json()
            self.assertEqual(q["items"][0]["row_key"], "ANIMAL-01")
            self.assertEqual(q["items"][0]["comparison_status"], svc.COMP_MISMATCHED)
            self.assertEqual(q["items"][1]["row_key"], "ANIMAL-02")
            self.assertEqual(q["items"][1]["comparison_status"], svc.COMP_MATCHED)

            review_path = f"/api/v1/studies/{study_id}/raw-verification/reviews"
            review_slot = {"form_code": "FM084", "page_key": "FM084-P1", "field_key": "weight_g"}
            without_reason = self.client.post(
                review_path,
                headers=self.sd_headers,
                json={**review_slot, "row_key": "ANIMAL-01", "decision": "VERIFY"},
            )
            self.assertEqual(without_reason.status_code, 422)
            self.assertIn("gerekçe", without_reason.json()["detail"])
            for decision in ("RETURN_TO_OPERATOR", "REQUEST_RESCAN", "PAPER_CORRECTION_REQUIRED"):
                with self.subTest(decision=decision):
                    without_reason = self.client.post(
                        review_path,
                        headers=self.sd_headers,
                        json={**review_slot, "row_key": "ANIMAL-02", "decision": decision},
                    )
                    self.assertEqual(without_reason.status_code, 422)
                    self.assertIn("gerekçe", without_reason.json()["detail"])

            self_match = self.client.post(
                review_path,
                headers=self.op_headers,
                json={**review_slot, "row_key": "ANIMAL-02", "decision": "VERIFY"},
            )
            self.assertEqual(self_match.status_code, 403)
            with SessionLocal() as db:
                self.assertEqual(db.query(RawFieldVerification).filter_by(study_id=study_id).count(), 0)

            # Eski sürüm ID ile karar göndermek 409 Conflict ile reddedilir!
            stale_rev = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.sd_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "row_key": "ANIMAL-01",
                    "field_key": "weight_g",
                    "decision": "VERIFY",
                    "reason": "Eski sürüm testi",
                    "expected_manual_version_id": 999999,
                },
            )
            self.assertEqual(stale_rev.status_code, 409)

            # Kendi girdiği kaydı operatör doğrulayamaz (403)
            self_rev = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-01", "field_key": "weight_g", "decision": "VERIFY", "reason": "Kendi kaydım"},
            )
            self.assertEqual(self_rev.status_code, 403)

            # Bağımsız SD ANIMAL-01'i doğrular, yanlış eşleşen ANIMAL-02'yi iade eder
            ok1 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.sd_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "row_key": "ANIMAL-01",
                    "field_key": "weight_g",
                    "decision": "VERIFY",
                    "reason": "Kâğıtta 7 görüldü, OCR 4 okumuş.",
                    "expected_manual_version_id": q["items"][0]["manual_entry"]["current_version_id"],
                    "expected_scan_page_id": q["items"][0]["ocr_reading"]["scan_page_id"],
                },
            )
            self.assertEqual(ok1.status_code, 200)

            ret2 = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.sd_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-02", "field_key": "weight_g", "decision": "RETURN_TO_OPERATOR", "reason": "Kâğıtta 7 yazıyor, hem manuel hem OCR 4"},
            )
            self.assertEqual(ret2.status_code, 200)

            # Operatör 4 -> 7 düzeltir, SD doğrular
            corr = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries/{e2_id}/corrections",
                headers=self.op_headers,
                json={"expected_version": 1, "new_value": "7", "reason": "Kâğıt forma göre düzeltildi"},
            )
            self.assertEqual(corr.status_code, 200)

    # ------------------------------------------------------------------
    # 6) FM.084 tamam, FM.090 eksikken final engellenir + ortak kaynak FM.024 + müşteri taslak onayı + tüm Word yolları tutarlı
    # ------------------------------------------------------------------
    def test_06_multi_form_gate_customer_draft_approval_and_all_docx_paths_ignore_legacy_rows(self):
        today = date(2026, 11, 25)
        raw_tpls = {
            "FM084": [
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
            ],
            "FM090": [
                {"page_key": "FM090-P1", "day": 0, "row_key": "DAY-0", "field_key": "morning_mortality", "step_order": 1, "expected_date": today.isoformat()},
            ],
            "FM024": [
                {"page_key": "FM024-P1", "day": 0, "row_key": "ROOM-ENV", "field_key": "temp_min_c", "unit": "°C", "step_order": 1, "expected_date": today.isoformat()},
            ],
        }
        study_id, steps = self._create_study("SYNTH-F1-006", raw_tpls, step_specs=[(1, today, [self.operator])])

        # Çelişen ESKİ PDF reviewed_rows (9999 g) kaydı veritabanında mevcut olsun — hiçbir taslak yolu bunu kullanmamalı!
        db = SessionLocal()
        try:
            legacy_doc = DbDocument(
                original_filename="legacy_fm084.pdf",
                stored_filename="legacy_fm084.pdf",
                content_type="application/pdf",
                size_bytes=100,
                sha256="a" * 64,
                dossier_key=f"RAW-FM084:{study_id}",
                doc_category=fm084_service.CATEGORY,
                status="PARSED",
                extracted_data={
                    "rows": [{"id": 1, "page": 1, "animal": "01", "day": 0, "date": today.isoformat(), "raw": "9999", "weight_g": "9999", "state": "readable"}],
                    "reviewed_rows": [{"id": 1, "include": True, "animal": "01", "day": 0, "date": today.isoformat(), "reviewed_weight_g": "9999", "review_note": "Legacy"}],
                },
                uploaded_by_id=self.reviewer_sd.id,
            )
            db.add(legacy_doc)
            db.commit()
            legacy_doc_id = legacy_doc.id
        finally:
            db.close()

        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 25, 14, 0)):
            # Yalnız FM.084 tamamlanır ve doğrulanır (1232 g)
            self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "1232", "step_id": steps[1]},
            )
            self._upload_with_mock_ocr(
                study_id,
                _make_synthetic_pdf(["SYNTH-F1-006 FM084=1232"]),
                {"page_count": 1, "ocr_status": "COMPLETED", "pages": [{"pdf_page_number": 1, "detected_study_code": "SYNTH-F1-006", "detected_page_key": "FM084-P1", "readings": [{"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_value": "1232", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"}]}]},
                form_code="FM084",
                filename="fm084.pdf",
            )
            self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.sd_headers,
                json={"form_code": "FM084", "page_key": "FM084-P1", "row_key": "ANIMAL-01", "field_key": "weight_g", "decision": "VERIFY", "reason": "FM.084 doğrulandı"},
            )

            draft_paths = (
                (f"/api/v1/studies/{study_id}/raw-verification/draft-report", "GET"),
                (f"/api/v1/studies/{study_id}/fm084/draft", "GET"),
                (f"/api/v1/studies/{study_id}/fm084/{legacy_doc_id}/draft", "POST"),
            )
            for url, method in draft_paths:
                response = self.client.request(method, url, headers=self.sd_headers)
                self.assertEqual(response.status_code, 409, f"{method} {url}: {response.text}")
                detail = response.json()["detail"]
                self.assertEqual(detail["code"], "MISSING_RAW_DATA_OR_SCAN")
                self.assertTrue(any("FM090" in reason for reason in detail["blocking_reasons"]))

            # FM.084 tamam, FM.090 eksikken final onay 409 ile engellenir!
            blocked = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/final-report-approve",
                headers=self.sd_headers,
                json={"require_customer_approval": True, "include_supporting_check": False},
            )
            self.assertEqual(blocked.status_code, 409)
            self.assertTrue(any("FM090" in r for r in blocked.json()["detail"]["blocking_reasons"]))

            # FM.090 tamamlanıp doğrulanır + FM.024 ortak oda kaynağı bağlanır
            self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries",
                headers=self.op_headers,
                json={"form_code": "FM090", "page_key": "FM090-P1", "row_key": "DAY-0", "field_key": "morning_mortality", "raw_value": "H", "step_id": steps[1]},
            )
            self._upload_with_mock_ocr(
                study_id,
                _make_synthetic_pdf(["SYNTH-F1-006 FM090=H"]),
                {"page_count": 1, "ocr_status": "COMPLETED", "pages": [{"pdf_page_number": 1, "detected_study_code": "SYNTH-F1-006", "detected_page_key": "FM090-P1", "readings": [{"row_key": "DAY-0", "field_key": "morning_mortality", "ocr_value": "H", "ocr_unit": None, "confidence": None, "ocr_state": "readable"}]}]},
                form_code="FM090",
                filename="fm090.pdf",
            )
            self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/reviews",
                headers=self.sd_headers,
                json={"form_code": "FM090", "page_key": "FM090-P1", "row_key": "DAY-0", "field_key": "morning_mortality", "decision": "VERIFY", "reason": "FM.090 doğrulandı"},
            )
            sh = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/shared-sources",
                headers=self.sd_headers,
                json={"form_code": "FM024", "source_scope": "ROOM", "source_reference": "RABBIT-ROOM-2026-11"},
            )
            self.assertEqual(sh.status_code, 200)

            # Müşteri taslak onayı olmadan final serbest bırakma hâlâ 409 ile engellenir!
            no_cust = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/final-report-approve",
                headers=self.sd_headers,
                json={"require_customer_approval": True, "include_supporting_check": False},
            )
            self.assertEqual(no_cust.status_code, 409)

            # Müşteri taslak onayı ayrı kaydedilir -> ardından final serbest bırakma 200 OK
            cust = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/draft-approvals",
                headers=self.sd_headers,
                json={"customer_approver_name": "Sponsor QA Lead", "customer_approval_ref": "EMAIL-2026-11-25-OK"},
            )
            self.assertEqual(cust.status_code, 200, cust.text)
            draft_app_id = cust.json()["draft_approval_id"]

            rel = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/final-report-approve",
                headers=self.sd_headers,
                json={"require_customer_approval": True, "include_supporting_check": False},
            )
            self.assertEqual(rel.status_code, 200, rel.text)
            self.assertEqual(rel.json()["draft_approval_id"], draft_app_id)

            # ÜÇ GÖRÜNÜR WORD İNDİRME YOLUNUN TAMAMI eski 9999 yerine doğrulanmış 1232 değerini ve izlenebilirliği üretir!
            for url, method in draft_paths:
                resp = self.client.request(method, url, headers=self.sd_headers)
                self.assertEqual(resp.status_code, 200, f"{method} {url}: {resp.text}")
                docx_obj = DocxDocument(io.BytesIO(resp.content))
                first_animal = docx_obj.tables[17].rows[1].cells
                self.assertEqual(first_animal[0].text, "01")
                self.assertEqual(first_animal[2].text, "1232 g")
                full_txt = "\n".join(p.text for p in docx_obj.paragraphs)
                table_txt = "\n".join(c.text for t in docx_obj.tables for r in t.rows for c in r.cells)
                combined = full_txt + "\n" + table_txt
                self.assertIn("1232", combined, f"{url} doğrulanmış 1232 değerini içermeli")
                self.assertNotIn("9999", combined, f"{url} eski 9999 değerini sessizce kullanmamalı!")
                self.assertIn("Manual Entry #", full_txt)
                self.assertIn("RABBIT-ROOM-2026-11", full_txt)

    # ------------------------------------------------------------------
    # 7) GLP2026-001 Uçtan Uca: Teknisyen Eksikliği Tespiti → Teknisyen Atama → Plan Onayı → FM.084 Girişi
    # ------------------------------------------------------------------
    def test_07_glp2026_001_technician_assignment_plan_approval_pre_entry_blocks_and_fm084_save(self):
        from app.models.conflict import Conflict, ConflictType
        from app.services.scheduling_engine import schedule_new_study

        # Çarşamba 2026-12-09 başlangıç -> Ekstraksiyon Cuma (11.12), Uygulama Pzt (14.12), 24/48/72s Sal-Çar-Per (sıfır hafta sonu çakışması)
        start_d = date(2026, 12, 9)
        app_d = date(2026, 12, 14)

        # (a) Aktif TECHNICIAN yokken GLP2026-001 planlandığında 5 adım için QUALIFICATION_MISMATCH oluşur
        db = SessionLocal()
        try:
            techs = db.query(User).filter(User.role == UserRole.TECHNICIAN).all()
            for t in techs:
                t.is_active = False
            tfm = User(
                username="synth_tfm_001",
                email="tfm001@synth.test",
                full_name="Sentetik TFM",
                hashed_password=get_password_hash("Test1234!"),
                role=UserRole.TFM,
                is_active=True,
            )
            vet = User(username="fixture_vet_001", full_name="Sentetik Veteriner", role="VET")
            db.add_all([tfm, vet])
            db.commit()
            db.refresh(tfm)

            db.add(SampleRecord(study_code="GLP2026-001"))
            study = Study(
                study_code="GLP2026-001",
                title="ISO 10993-23 Sentetik Pilot Çalışma",
                template_code="ISO_10993_23_IC",
                test_item_name="Sentetik Ekstrakt",
                study_director_id=self.reviewer_sd.id,
                qa_officer_id=self.qa_user.id,
                status=StudyStatus.DRAFT,
                animal_count=3,
                acclimatization_start_date=start_d,
                target_start_date=start_d,
                extraction_polar=True,
                extraction_non_polar=True,
            )
            db.add(study)
            db.commit()
            db.refresh(study)
            sid = study.id

            schedule_new_study(db, sid, start_d)
            q_conflicts = (
                db.query(Conflict)
                .filter(
                    Conflict.study_id == sid,
                    Conflict.conflict_type == ConflictType.QUALIFICATION_MISMATCH,
                    Conflict.is_resolved == False,  # noqa: E712
                )
                .all()
            )
            self.assertEqual(len(q_conflicts), 1)
            self.assertIn("TECHNICIAN", q_conflicts[0].title)
            self.assertIn("5 adımda", q_conflicts[0].description)

            # (b) Aktif TECHNICIAN etkinleştirilip yeniden planlandığında 5 adımın tamamına teknisyen atanır
            for t in techs:
                t.is_active = True
            db.commit()

            schedule_new_study(db, sid, start_d)
            q_after = (
                db.query(Conflict)
                .filter(
                    Conflict.study_id == sid,
                    Conflict.conflict_type == ConflictType.QUALIFICATION_MISMATCH,
                    Conflict.is_resolved == False,  # noqa: E712
                )
                .all()
            )
            self.assertEqual(len(q_after), 0)
            steps = db.query(StudyStep).filter(StudyStep.study_id == sid).order_by(StudyStep.step_order).all()
            self.assertEqual(len(steps), 6)
            tech_steps = [s for s in steps if s.step_order in (2, 3, 4, 5, 6)]
            self.assertTrue(all(any(u.role == UserRole.TECHNICIAN for u in s.assignees) for s in tech_steps))
            assigned_tech = next(u for u in tech_steps[0].assignees if u.role == UserRole.TECHNICIAN)
            assigned_tech_headers = _auth_header(assigned_tech)
            vet_headers = _auth_header(vet)
        finally:
            db.close()

        # (c) DRAFT iken ham veri ekranı Kaydet'e basmadan önce PLAN_NOT_APPROVED engelini döner
        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 25, 16, 0)):
            ws_draft = self.client.get(
                f"/api/v1/studies/{sid}/raw-verification/workspace?form_code=FM084",
                headers=self.sd_headers,
            ).json()
            p1_rows = [r for r in ws_draft["rows"] if r["page_key"] == "FM084-P1"]
            self.assertTrue(all(r["entry_blocked"] for r in p1_rows))
            self.assertEqual(p1_rows[0]["entry_block_code"], "PLAN_NOT_APPROVED")

            # DRAFT iken batch Kaydet 3 kez tekrarlanan satır hatası değil TEK 409 engeli döner
            draft_save = self.client.post(
                f"/api/v1/studies/{sid}/raw-verification/manual-entries/batch",
                headers=self.sd_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "items": [
                        {"row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3400"},
                        {"row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "3500"},
                        {"row_key": "ANIMAL-03", "field_key": "weight_g", "raw_value": "3600"},
                    ],
                },
            )
            self.assertEqual(draft_save.status_code, 409)
            self.assertEqual(draft_save.json()["detail"]["code"], "PLAN_NOT_APPROVED")

        # (d) Rev.02: SD kendi taslağını onaylayamaz (403); GLP Laboratuvar Müdürü onaylar -> Study APPROVED olur
        sd_denied = self.client.post(
            f"/api/v1/planning/studies/{sid}/approve",
            headers=self.sd_headers,
        )
        self.assertEqual(sd_denied.status_code, 403, sd_denied.text)

        db = SessionLocal()
        try:
            lab_mgr = db.query(User).filter(User.username == "synth_lab_mgr_t07").first()
            if lab_mgr is None:
                lab_mgr = User(
                    username="synth_lab_mgr_t07",
                    email="labmgr-t07@synth.test",
                    full_name="Sentetik GLP Lab Müdürü",
                    hashed_password=get_password_hash("Test1234!"),
                    role="GLP_LAB_MANAGER",
                    is_active=True,
                )
                db.add(lab_mgr)
                db.commit()
                db.refresh(lab_mgr)
            lab_mgr_headers = _auth_header(lab_mgr)
        finally:
            db.close()

        app_res = self.client.post(
            f"/api/v1/planning/studies/{sid}/approve",
            headers=lab_mgr_headers,
        )
        self.assertEqual(app_res.status_code, 200, app_res.text)

        # (e) Plan onaylandı ama görev tarihi (2026-12-09) henüz gelmedi -> FUTURE_TASK_DATE engeli önceden görünür
        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 25, 16, 0)):
            ws_future = self.client.get(
                f"/api/v1/studies/{sid}/raw-verification/workspace?form_code=FM084",
                headers=self.sd_headers,
            ).json()
            p1_f = [r for r in ws_future["rows"] if r["page_key"] == "FM084-P1"]
            self.assertTrue(all(r["entry_blocked"] for r in p1_f))
            self.assertEqual(p1_f[0]["entry_block_code"], "FUTURE_TASK_DATE")

        # (f) Planlanan günde (2026-12-09): engel kalkar ve FM.084 3 satırı tek seferde kaydedilir (PDF olmadan!)
        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 12, 9, 10, 0)):
            ws_open = self.client.get(
                f"/api/v1/studies/{sid}/raw-verification/workspace?form_code=FM084",
                headers=vet_headers,
            ).json()
            p1_open = [r for r in ws_open["rows"] if r["page_key"] == "FM084-P1"]
            self.assertFalse(any(r["entry_blocked"] for r in p1_open))

            save_ok = self.client.post(
                f"/api/v1/studies/{sid}/raw-verification/manual-entries/batch",
                headers=vet_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "items": [
                        {"row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3410"},
                        {"row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "3520"},
                        {"row_key": "ANIMAL-03", "field_key": "weight_g", "raw_value": "3630"},
                    ],
                },
            )
            self.assertEqual(save_ok.status_code, 200, save_ok.text)
            self.assertEqual(save_ok.json()["saved_count"], 3)
            self.assertEqual(save_ok.json()["error_count"], 0)
            self.assertEqual(save_ok.json()["missing_required_count"], 0)

        # (g) Uygulama gününde (2026-12-14, step 3 teknisyene atanmış) teknisyen FM.084-P2 satırlarını kaydedebilir!
        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 12, 14, 9, 30)):
            tech_save = self.client.post(
                f"/api/v1/studies/{sid}/raw-verification/manual-entries/batch",
                headers=assigned_tech_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P2",
                    "items": [
                        {"row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3480"},
                        {"row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "3590"},
                        {"row_key": "ANIMAL-03", "field_key": "weight_g", "raw_value": "3700"},
                    ],
                },
            )
            self.assertEqual(tech_save.status_code, 200, tech_save.text)
            self.assertEqual(tech_save.json()["saved_count"], 3)

    # ------------------------------------------------------------------
    # 8) OCR başarısız kayıtlı PDF görünürlüğü + PDF'yi Aç + aynı dosya/sürümde OCR'ı Yeniden Dene
    # ------------------------------------------------------------------
    def test_08_scan_ocr_failure_visibility_pdf_open_and_same_version_retry_comparison(self):
        from app.models.audit_log import AuditLog
        from app.models.raw_data_verification import RawScanBatch

        today = date(2026, 11, 26)
        raw_tpls = {
            "FM084": [
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-02", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-03", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
            ]
        }
        study_id, steps = self._create_study("SYNTH-F1-008", raw_tpls, step_specs=[(1, today, [self.operator])])

        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 26, 8, 15)):
            # 1) Manuel FM.084-P1 kayıtları girilir
            save_res = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries/batch",
                headers=self.op_headers,
                json={
                    "form_code": "FM084",
                    "page_key": "FM084-P1",
                    "step_id": steps[1],
                    "items": [
                        {"row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3232", "unit": "g"},
                        {"row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "3332", "unit": "g"},
                        {"row_key": "ANIMAL-03", "field_key": "weight_g", "raw_value": "3433", "unit": "g"},
                    ],
                },
            )
            self.assertEqual(save_res.status_code, 200, save_res.text)
            self.assertEqual(save_res.json()["saved_count"], 3)

            # 2) PDF yüklenir ancak OCR yetki hatası (401) verir -> Sürüm 1 OCR_ERROR olarak kaydedilir
            pdf_v1 = _make_synthetic_pdf(["SYNTH-F1-008 FM084-P1 Page 1", "SYNTH-F1-008 FM084-P1 Page 2"])
            up_err = self._upload_with_mock_ocr(
                study_id,
                pdf_v1,
                {
                    "page_count": 2,
                    "ocr_status": "OCR_ERROR",
                    "ocr_error_message": "OCR servisi hatası (sayfalar 1–2): OpenAI API anahtarı geçersiz veya yetkisiz (401).",
                    "pages": [],
                },
                filename="FM.084.pdf",
            )
            self.assertEqual(up_err.status_code, 200, up_err.text)
            up_body = up_err.json()
            batch_id = up_body["batch_id"]
            orig_sha = up_body["sha256"]
            self.assertEqual(up_body["scan_version"], 1)
            self.assertEqual(up_body["ocr_status"], "OCR_ERROR")

            # 3) Overview'da FM.084 kartı kayıtlı PDF'yi OCR_ERROR durumuyla döner ve PDF'yi Aç çalışır
            ov_err = self.client.get(
                f"/api/v1/studies/{study_id}/raw-verification/overview?include_supporting_check=true",
                headers=self.sd_headers,
            ).json()
            fm84_card = next(f for f in ov_err["forms"] if f["form_code"] == "FM084")
            self.assertEqual(len(fm84_card["scan_batches"]), 1)
            self.assertEqual(fm84_card["scan_batches"][0]["id"], batch_id)
            self.assertEqual(fm84_card["scan_batches"][0]["scan_version"], 1)
            self.assertEqual(fm84_card["scan_batches"][0]["ocr_status"], "OCR_ERROR")
            self.assertEqual(fm84_card["scan_batches"][0]["filename"], "FM.084.pdf")

            pdf_get = self.client.get(
                f"/api/v1/studies/{study_id}/raw-verification/scan-batches/{batch_id}/pdf",
                headers=self.sd_headers,
            )
            self.assertEqual(pdf_get.status_code, 200)
            self.assertEqual(pdf_get.headers["content-type"], "application/pdf")
            self.assertTrue(pdf_get.content.startswith(b"%PDF"))

            # Yetkisiz QA kullanıcısı retry-ocr çağıramaz (403)
            qa_retry = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/scan-batches/{batch_id}/retry-ocr",
                headers=self.qa_headers,
            )
            self.assertEqual(qa_retry.status_code, 403)

            # 4) Yetkili kullanıcı AYNI dosya ve Sürüm 1 üzerinden OCR'ı Yeniden Dene çağırır
            ok_ocr = {
                "page_count": 2,
                "ocr_status": "COMPLETED",
                "ocr_error_message": None,
                "pages": [
                    {
                        "pdf_page_number": 1,
                        "detected_study_code": "SYNTH-F1-008",
                        "detected_form_code": "FM084",
                        "detected_page_key": "FM084-P1",
                        "detected_observed_date": "2026-11-26",
                        "page_state": "readable",
                        "readings": [
                            {"row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_value": "3232", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"},
                            {"row_key": "ANIMAL-02", "field_key": "weight_g", "ocr_value": "3350", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"},
                            {"row_key": "ANIMAL-03", "field_key": "weight_g", "ocr_value": "3433", "ocr_unit": "g", "confidence": None, "ocr_state": "readable"},
                        ],
                    }
                ],
            }
            with patch.object(svc, "extract_scan_pages", return_value=ok_ocr):
                retry_res = self.client.post(
                    f"/api/v1/studies/{study_id}/raw-verification/scan-batches/{batch_id}/retry-ocr",
                    headers=self.sd_headers,
                )
            self.assertEqual(retry_res.status_code, 200, retry_res.text)
            rb = retry_res.json()
            # Aynı batch_id, aynı scan_version (1) ve aynı SHA-256 korunur!
            self.assertEqual(rb["batch_id"], batch_id)
            self.assertEqual(rb["scan_version"], 1)
            self.assertEqual(rb["sha256"], orig_sha)
            self.assertEqual(rb["ocr_status"], "COMPLETED")
            self.assertIsNone(rb["ocr_error_message"])

            # DB'de ikinci bir batch satırı oluşmamış ve AuditLog kaydedilmiş olmalıdır
            db = SessionLocal()
            try:
                batches = db.query(RawScanBatch).filter(RawScanBatch.study_id == study_id, RawScanBatch.form_code == "FM084").all()
                self.assertEqual(len(batches), 1)
                self.assertEqual(batches[0].scan_version, 1)
                audit = (
                    db.query(AuditLog)
                    .filter(AuditLog.entity_name == "RawScanBatch", AuditLog.entity_id == batch_id, AuditLog.action == "RETRY_RAW_SCAN_OCR")
                    .first()
                )
                self.assertIsNotNone(audit)
            finally:
                db.close()

            # 5) Manuel değerlerle OCR karşılaştırması çalışma alanına ve inceleme kuyruğuna gelir (uyuşmazlık önce!)
            ws_rows = {r["row_key"]: r for r in rb["workspace"]["rows"]}
            self.assertEqual(ws_rows["ANIMAL-01"]["comparison_status"], svc.COMP_MATCHED)
            self.assertEqual(ws_rows["ANIMAL-02"]["comparison_status"], svc.COMP_MISMATCHED)
            self.assertEqual(ws_rows["ANIMAL-03"]["comparison_status"], svc.COMP_MATCHED)
            self.assertEqual(ws_rows["ANIMAL-02"]["manual_entry"]["value"], "3332")
            self.assertEqual(ws_rows["ANIMAL-02"]["ocr_reading"]["ocr_value"], "3350")

            q_res = self.client.get(
                f"/api/v1/studies/{study_id}/raw-verification/review-queue",
                headers=self.sd_headers,
            ).json()
            self.assertEqual(q_res["mismatch_count"], 1)
            self.assertEqual(q_res["items"][0]["row_key"], "ANIMAL-02")
            self.assertEqual(q_res["items"][0]["comparison_status"], svc.COMP_MISMATCHED)

    # ------------------------------------------------------------------
    # 9) Prompt'a çalışma kodu verilmez + Yanlış çalışma / Çalışma kodu okunamadı + FM.084 aynı sayfada Gün 0 & Gün 3
    # ------------------------------------------------------------------
    def test_09_no_study_code_in_prompt_wrong_or_unreadable_code_and_multiday_fm084_same_page(self):
        today = date(2026, 11, 26)
        raw_tpls = {
            "FM084": [
                {"page_key": "FM084-P1", "day": -5, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P2", "day": 0, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P2", "day": 0, "row_key": "ANIMAL-02", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P3", "day": 3, "row_key": "ANIMAL-01", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P3", "day": 3, "row_key": "ANIMAL-02", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
                {"page_key": "FM084-P3", "day": 3, "row_key": "ANIMAL-03", "field_key": "weight_g", "unit": "g", "step_order": 1, "expected_date": today.isoformat()},
            ]
        }
        study_id, steps = self._create_study("SYNTH-F1-009", raw_tpls, step_specs=[(1, today, [self.operator])])

        # (a) Beklenen çalışma kodu OCR prompt'una ASLA verilmez!
        seen_prompts: list[str] = []
        pdf_1 = _make_synthetic_pdf(["DUMMY PAGE"])

        def capture_prompt(messages, response_schema=None):
            seen_prompts.append(str(messages[0]["content"]))
            return {"pages": []}

        with patch.object(parser_svc, "_call_openai", side_effect=capture_prompt):
            svc.extract_scan_pages(pdf_1, "check.pdf", "SYNTH-F1-009", "FM084", raw_tpls["FM084"])
        self.assertEqual(len(seen_prompts), 1)
        self.assertNotIn("SYNTH-F1-009", seen_prompts[0])

        with patch.object(svc, "_server_facility_now", return_value=datetime(2026, 11, 26, 9, 30)):
            # Manuel değerler (Gün 0 & Gün 3)
            save_m = self.client.post(
                f"/api/v1/studies/{study_id}/raw-verification/manual-entries/batch",
                headers=self.op_headers,
                json={
                    "form_code": "FM084",
                    "step_id": steps[1],
                    "items": [
                        {"page_key": "FM084-P2", "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3680", "unit": "g"},
                        {"page_key": "FM084-P2", "row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "3800", "unit": "g"},
                        {"page_key": "FM084-P3", "row_key": "ANIMAL-01", "field_key": "weight_g", "raw_value": "3791", "unit": "g"},
                        {"page_key": "FM084-P3", "row_key": "ANIMAL-02", "field_key": "weight_g", "raw_value": "3926", "unit": "g"},
                        {"page_key": "FM084-P3", "row_key": "ANIMAL-03", "field_key": "weight_g", "raw_value": "4021", "unit": "g"},
                    ],
                },
            )
            self.assertEqual(save_m.status_code, 200, save_m.text)
            self.assertEqual(save_m.json()["saved_count"], 5)

            # (b) Yanlış çalışma (GLP2026-041) & okunamayan çalışma kodu (None): önizleme açılır, değerler bağlanmaz!
            pdf_wrong = _make_synthetic_pdf(["Belgede GLP2026-041", "Calisma kodu bos"])
            up_wrong = self._upload_with_mock_ocr(
                study_id,
                pdf_wrong,
                {
                    "page_count": 2,
                    "ocr_status": "COMPLETED",
                    "pages": [
                        {
                            "pdf_page_number": 1,
                            "detected_study_code": "GLP2026-041",
                            "detected_form_code": "FM084",
                            "detected_page_key": "FM084-P2",
                            "page_state": "readable",
                            "readings": [
                                {"page_key": "FM084-P2", "column_day": 0, "row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_raw_text": "3680", "ocr_value": "3680", "ocr_unit": "g", "ocr_state": "readable"}
                            ],
                        },
                        {
                            "pdf_page_number": 2,
                            "detected_study_code": None,
                            "detected_form_code": "FM084",
                            "detected_page_key": "FM084-P1",
                            "page_state": "readable",
                            "readings": [
                                {"page_key": "FM084-P1", "column_day": -5, "row_key": "ANIMAL-01", "field_key": "weight_g", "ocr_raw_text": "3576", "ocr_value": "3576", "ocr_unit": "g", "ocr_state": "readable"}
                            ],
                        },
                    ],
                },
                filename="wrong_and_blank_code.pdf",
            )
            self.assertEqual(up_wrong.status_code, 200, up_wrong.text)
            wrong_batch_id = up_wrong.json()["batch_id"]
            ws_wrong = up_wrong.json()["workspace"]
            self.assertEqual(len(ws_wrong["accumulated_pages"]), 0)
            self.assertEqual(len(ws_wrong["unmatched_pages"]), 2)
            by_pno = {u["pdf_page_number"]: u for u in ws_wrong["unmatched_pages"]}
            self.assertEqual(by_pno[1]["match_status"], svc.PAGE_WRONG_STUDY)
            self.assertEqual(by_pno[1]["warning_label"], "Yanlış çalışma · Belgede GLP2026-041")
            self.assertEqual(by_pno[2]["match_status"], svc.PAGE_STUDY_CODE_UNREADABLE)
            self.assertEqual(by_pno[2]["warning_label"], "Çalışma kodu okunamadı")

            # Değerler karşılaştırmaya BAĞLANMAMIŞ olmalı!
            for r in ws_wrong["rows"]:
                self.assertIsNone(r["ocr_reading"])
                self.assertFalse(r["has_valid_scan_source"])

            # Her iki sayfanın PNG önizlemesi açılabilir!
            for pno in (1, 2):
                img_res = self.client.get(
                    f"/api/v1/studies/{study_id}/raw-verification/scan-batches/{wrong_batch_id}/pages/{pno}/image",
                    headers=self.sd_headers,
                )
                self.assertEqual(img_res.status_code, 200)
                self.assertEqual(img_res.headers["content-type"], "image/png")

            # (c) Aynı PDF sayfasında Gün 0 (FM084-P2) ve Gün 3 (FM084-P3) + ham metin + üstü çizili düzeltme + belirsiz ondalık!
            pdf_multi = _make_synthetic_pdf(["SYNTH-F1-009 FM084 Day 0 & Day 3"])
            up_multi = self._upload_with_mock_ocr(
                study_id,
                pdf_multi,
                {
                    "page_count": 1,
                    "ocr_status": "COMPLETED",
                    "pages": [
                        {
                            "pdf_page_number": 1,
                            "detected_study_code": "SYNTH-F1-009",
                            "detected_form_code": "FM084",
                            "detected_page_key": None,
                            "page_state": "readable",
                            "readings": [
                                {"column_day": 0, "row_key": "01", "field_key": "weight_g", "ocr_raw_text": "3680", "ocr_value": "3680", "ocr_unit": "g", "ocr_state": "readable"},
                                {"column_day": 0, "row_key": "02", "field_key": "weight_g", "ocr_raw_text": "3824", "ocr_value": "3824", "ocr_unit": "g", "ocr_state": "readable"},
                                {"column_day": 3, "row_key": "01", "field_key": "weight_g", "ocr_raw_text": "3791", "ocr_value": "3791", "ocr_unit": "g", "ocr_state": "readable"},
                                {"column_day": 3, "row_key": "02", "field_key": "weight_g", "ocr_raw_text": "392.6?", "ocr_value": "392.6", "ocr_unit": "g", "ocr_state": "ambiguous"},
                                {"column_day": 3, "row_key": "03", "field_key": "weight_g", "ocr_raw_text": "4201* -> 4021", "ocr_value": "4021", "ocr_unit": "g", "ocr_state": "corrected"},
                            ],
                        }
                    ],
                },
                filename="fm084_same_page_day0_day3.pdf",
            )
            self.assertEqual(up_multi.status_code, 200, up_multi.text)
            ws_multi = up_multi.json()["workspace"]
            acc_keys = {p["page_key"] for p in ws_multi["accumulated_pages"]}
            self.assertIn("FM084-P2", acc_keys)
            self.assertIn("FM084-P3", acc_keys)
            row_map = {(r["page_key"], r["row_key"]): r for r in ws_multi["rows"]}
            self.assertEqual(row_map[("FM084-P2", "ANIMAL-01")]["comparison_status"], svc.COMP_MATCHED)
            self.assertEqual(row_map[("FM084-P2", "ANIMAL-02")]["comparison_status"], svc.COMP_MISMATCHED)
            self.assertEqual(row_map[("FM084-P3", "ANIMAL-01")]["comparison_status"], svc.COMP_MATCHED)
            # Belirsiz ondalık & üstü çizilip düzeltilmiş değer ham metniyle incelemeye çıkar!
            self.assertEqual(row_map[("FM084-P3", "ANIMAL-02")]["comparison_status"], svc.COMP_UNREADABLE)
            self.assertEqual(row_map[("FM084-P3", "ANIMAL-02")]["ocr_reading"]["ocr_raw_text"], "392.6?")
            self.assertEqual(row_map[("FM084-P3", "ANIMAL-03")]["comparison_status"], svc.COMP_UNREADABLE)
            self.assertEqual(row_map[("FM084-P3", "ANIMAL-03")]["ocr_reading"]["ocr_raw_text"], "4201* -> 4021")


    def test_10_pilot_lists_only_intracutaneous_template_and_keeps_other_studies(self):
        response = self.client.get("/api/v1/planning/templates", headers=self.sd_headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [template["code"] for template in response.json()["templates"]],
            ["ISO_10993_23_IC", "ISO_10993_5_CYTO", "ISO_10993_10_SENS", "ISO_10993_11_ACUTE"],
        )

        # Unready catalog test (ISO_10993_6_IMP) has empty forms and blocked draft-report
        study_id, _ = self._create_study("SYNTH-2026-PILOT-SCOPE", {})
        with SessionLocal() as db:
            study = db.get(Study, study_id)
            study.template_code = "ISO_10993_6_IMP"
            db.commit()
            self.assertEqual(svc.list_form_templates(study), [])
            self.assertFalse(svc.check_study_raw_data_and_scan_completeness(db, study)[0])
            self.assertEqual(study.template_code, "ISO_10993_6_IMP")

        draft = self.client.get(
            f"/api/v1/studies/{study_id}/raw-verification/draft-report",
            headers=self.sd_headers,
        )
        self.assertIn(draft.status_code, (409, 422))

        # Cytotoxicity (draft mode) exposes FM244/FM245/FM246 and still gates Word draft-report with 409
        with SessionLocal() as db:
            study = db.get(Study, study_id)
            study.template_code = "ISO_10993_5_CYTO"
            db.commit()
            self.assertEqual([f["form_code"] for f in svc.list_form_templates(study)], ["FM244", "FM245", "FM246"])
        draft_cyto = self.client.get(
            f"/api/v1/studies/{study_id}/raw-verification/draft-report",
            headers=self.sd_headers,
        )
        self.assertEqual(draft_cyto.status_code, 409)

    def test_11_fm180_uses_five_verified_site_scores_without_legacy_scalar_fallback(self):
        spec = {"value_type": "site_scores"}
        self.assertFalse(svc.parse_strict_value("1", "skor", spec).ok)
        self.assertFalse(svc.parse_strict_value("0/0//0/0", "skor", spec).ok)
        self.assertEqual(
            svc.parse_strict_value("0 / 1 / 0 / 0 / 0", "skor", spec).canonical_text,
            "0/1/0/0/0",
        )

        study_id, _ = self._create_study("SYNTH-2026-PILOT-FM180", {})
        fields = [spec["field_key"] for spec in svc.FORM_TEMPLATES["FM180"]["fields"]]
        verified = []
        for animal in ("01", "02", "03"):
            for time in ("INITIAL", "24H", "48H", "72H"):
                for field in fields:
                    scores = "0/0/0/0/0"
                    if field == "polar_test_erythema":
                        scores = "4/4/4/4/4" if time == "INITIAL" else "1/2/0/0/2"
                    verified.append({
                        "is_verified": True,
                        "manual_entry": {"value": scores, "unit": "skor"},
                        "row_key": f"ANIMAL-{animal}",
                        "page_key": f"FM180-{time}-A{animal}",
                        "field_key": field,
                    })

        with SessionLocal() as db:
            study = db.get(Study, study_id)
            with patch.object(svc, "build_verification_workspace", return_value={"form_ready": True, "rows": verified}):
                complete = svc.build_fm177_reconciliation(db, study)
                self.assertTrue(complete["reconciled"])
                self.assertEqual(complete["calculated_summary"]["final_polar_score"], "1")
                self.assertEqual(complete["calculated_summary"]["final_nonpolar_score"], "0")

                self.assertEqual(len(complete["verified_fm180_rows"]), 12)
                verified[len(fields)]["manual_entry"]["value"] = "1"
                incomplete = svc.build_fm177_reconciliation(db, study)
                self.assertFalse(incomplete["reconciled"])
                self.assertEqual(incomplete["calculated_summary"]["final_polar_score"], "TBD")

    def test_12_draft_names_test_separately_from_the_animal_strain(self):
        study_id, _ = self._create_study("SYNTH-2026-PILOT-TITLE", {})
        with SessionLocal() as db:
            study = db.get(Study, study_id)
            report = DocxDocument(io.BytesIO(fm084_service.build_draft_report(db, study)))

        title = "Intracutaneous Reactivity Test (ISO 10993-23) — Synthetic Test Item"
        self.assertTrue(any(paragraph.text.strip() == title for paragraph in report.paragraphs))
        self.assertEqual(report.tables[0].rows[1].cells[2].text, title)


    def test_13_fm180_scans_attach_each_animals_time_blocks_to_its_own_page(self):
        code = "SYNTH-2026-PILOT-FM180-SHEETS"
        study_id, _ = self._create_study(code, {})
        pages = []
        for page_no, animal in enumerate(("01", "02", "03"), 1):
            readings = [
                {
                    "page_key": f"FM180-{time}-A{animal}",
                    "row_key": f"ANIMAL-{animal}",
                    "field_key": "polar_test_erythema",
                    "ocr_value": "0/0/0/0/0",
                    "ocr_unit": "skor",
                    "ocr_state": "readable",
                }
                for time in ("INITIAL", "24H", "48H", "72H")
            ]
            pages.append({"pdf_page_number": page_no, "detected_study_code": code, "readings": readings})
        response = self._upload_with_mock_ocr(
            study_id,
            _make_synthetic_pdf(["Synthetic animal 01", "Synthetic animal 02", "Synthetic animal 03"]),
            {"ocr_status": "COMPLETED", "page_count": 3, "pages": pages},
            form_code="FM180",
        )
        self.assertIn(response.status_code, (200, 201), response.text)
        workspace = response.json()["workspace"]
        matched = {row["page_key"]: row["ocr_reading"]["pdf_page_number"] for row in workspace["rows"] if row["ocr_reading"]}
        self.assertEqual(len(matched), 12)
        self.assertEqual(matched["FM180-INITIAL-A01"], 1)
        self.assertEqual(matched["FM180-24H-A02"], 2)
        self.assertEqual(matched["FM180-72H-A03"], 3)


    def test_14_new_pilot_is_dual_entry_even_before_the_first_measurement(self):
        with SessionLocal() as db:
            from app.models.sample import SampleRecord

            admin = User(username="fixture_study_admin", full_name="Fixture Admin", role=UserRole.SYSADMIN)
            db.add(admin)
            db.add(SampleRecord(study_code="SYNTH-2026-PILOT-NEW"))
            db.commit()
            admin_headers = _auth_header(admin)
        response = self.client.post("/api/v1/studies", headers=admin_headers, json={
            "study_code": "SYNTH-2026-PILOT-NEW",
            "title": "Synthetic new pilot",
            "test_item_name": "Synthetic sample",
            "study_director_id": self.reviewer_sd.id,
            "dossier_metadata": {"raw_data_mode": "LEGACY_PDF_ONLY", "example_key": "preserved"},
        })
        self.assertEqual(response.status_code, 201, response.text)
        with SessionLocal() as db:
            study = db.get(Study, response.json()["id"])
            self.assertEqual(study.dossier_metadata["raw_data_mode"], "DUAL_ENTRY")
            self.assertEqual(study.dossier_metadata["example_key"], "preserved")
            self.assertTrue(svc.is_dual_entry_study(db, study))
            self.assertEqual(
                {form["form_code"] for form in svc.list_form_templates(study)},
                {"FM024", "FM083", "FM084", "FM090", "FM091", "FM180", "FM219", "FM225"},
            )
            for code in ("FM090", "FM091"):
                self.assertEqual({slot["day"] for slot in svc.resolve_expected_slots(db, study, code)}, set(range(-5, 4)))
            with self.assertRaises(svc.VerificationServiceError) as exc:
                svc.link_shared_source(db, study, db.get(User, self.reviewer_sd.id), form_code="FM024",
                                       source_scope="ROOM", source_reference="Reference without a verified value")
            self.assertEqual(exc.exception.status_code, 422)

    def test_15_verified_fields_from_all_six_forms_feed_the_draft_body(self):
        study_id, _ = self._create_study("SYNTH-2026-PILOT-MAPPED", {}, extra_meta={"raw_data_mode": "DUAL_ENTRY"})
        fields = []

        def add(code, row, day, values, verified=True):
            for field_key, value in values.items():
                fields.append({
                    "form_code": code, "row_key": row, "day": day, "field_key": field_key,
                    "preview_manual_value": value, "report_value": value if verified else "TBD", "verified": verified,
                    "report_section": "Synthetic", "report_field": field_key,
                    "manual_entry_id": 1, "manual_entry_version_id": 1, "manual_version": 1,
                    "verified_by": "Synthetic reviewer", "scan_version": 1,
                    "scan_filename": "synthetic.pdf", "pdf_page_number": 1,
                })

        add("FM024", "ROOM-ENV", 0, {
            "temp_min_c": "20.3", "temp_max_c": "21.2", "humidity_min_pct": "45", "humidity_max_pct": "55",
        })
        add("FM083", "DELIVERY-01", -5, {"sex": "Erkek", "animal_count": "3"})
        for day in range(-5, 4):
            add("FM090", f"DAY-{day}", day, {"morning_mortality": "H", "evening_mortality": "H", "dead_count": "0"})
            for animal in ("01", "02", "03"):
                is_verified = not (day == 2 and animal == "02")
                add("FM091", f"ANIMAL-{animal}", day, {"clinical_status": "Normal"}, is_verified)
        add("FM219", "ANIMAL-01", 0, {"dose_volume_ml": "0.22", "injections_per_site": "4"})
        add("FM219", "ANIMAL-02", 0, {"dose_volume_ml": "0.31"}, verified=False)
        add("FM225", "SOLVENT-POLAR", -3, {
            "control_volume_ml": "10.1", "extract_volume_ml": "11.2",
            "surface_area_cm2": "58.3", "extraction_temp_c": "36.5",
            "start_date": "2026-11-22", "end_date": "2026-11-25",
        })
        add("FM225", "SOLVENT-NONPOLAR", -3, {
            "control_volume_ml": "10.2", "extract_volume_ml": "11.4",
            "surface_area_cm2": "62.4", "start_date": "2026-11-23", "end_date": "2026-11-25",
        })

        from app.services.intracutaneous_report import build_verified_form_summaries
        summaries = build_verified_form_summaries(fields, 3)
        self.assertIsNone(summaries["FM225"]["table_rows"][0][2])
        self.assertEqual(summaries["FM225"]["table_rows"][0][3], "25.11.2026")
        self.assertNotIn("treatment_sign", summaries["FM091"])

        trace = {"fields": fields, "is_early_preview": True, "blocking_reasons": ["Synthetic incomplete field"]}
        with SessionLocal() as db:
            study = db.get(Study, study_id)
            with patch.object(svc, "get_verified_fm084_rows_for_report", return_value=([], trace)):
                report = DocxDocument(io.BytesIO(fm084_service.build_draft_report(db, study)))

        self.assertEqual(report.tables[10].rows[5].cells[2].text, "Male")
        self.assertEqual(report.tables[11].rows[1].cells[2].text, "20.3 – 21.2 °C")
        self.assertEqual(report.tables[11].rows[2].cells[2].text, "45 – 55 %")
        self.assertEqual(report.tables[12].rows[1].cells[3].text, "10.2")
        self.assertEqual(report.tables[12].rows[2].cells[2].text, "62.4")
        self.assertEqual(report.tables[12].rows[3].cells[3].text, "10.1")
        self.assertEqual(report.tables[12].rows[4].cells[3].text, "11.2")
        self.assertEqual(report.tables[14].rows[4].cells[2].text, "0/3")
        self.assertEqual(report.tables[15].rows[3].cells[1].text, "Normal")
        self.assertEqual(report.tables[15].rows[4].cells[1].text, "TBD")
        self.assertEqual(report.tables[16].rows[4].cells[9].text, "TBD")
        self.assertEqual(report.tables[18].rows[1].cells[3].text, "0.22")
        self.assertEqual(report.tables[18].rows[1].cells[4].text, "4")
        self.assertEqual(report.tables[18].rows[5].cells[3].text, "TBD")


if __name__ == "__main__":
    unittest.main()
