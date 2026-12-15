"""TDD tests for TIIS OCR requested tests, orientation normalization, drawer persistence, and strict template matching."""
from __future__ import annotations

import base64
from io import BytesIO
import os
from datetime import date, datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_tiis_ocr_")
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(_TMP.name) / "tiis_ocr.db")
os.environ["UPLOAD_DIR"] = str(Path(_TMP.name) / "uploads")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fitz  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.document import Document  # noqa: E402
from app.models.sample import SampleRecord  # noqa: E402
from app.models.study import Study, StudyStatus  # noqa: E402
from app.models.study_step import StepStatus, StudyStep  # noqa: E402
from app.models.user import User  # noqa: E402
from app.seed import reset_schema, seed_personnel  # noqa: E402
from app.services import document_parser as dp  # noqa: E402
from app.services import sample_service as ss  # noqa: E402
from app.services import test_catalog_matcher as tcm  # noqa: E402
from app.utils.security import get_current_user  # noqa: E402


def _make_pdf(pages: list[tuple[float, float, str]]) -> bytes:
    pdf = fitz.open()
    for w, h, text in pages:
        p = pdf.new_page(width=w, height=h)
        if text:
            p.insert_text((36, 54), text)
    raw = pdf.tobytes()
    pdf.close()
    return raw


def _make_png_with_size(w: int, h: int) -> bytes:
    pdf = fitz.open()
    page = pdf.new_page(width=w, height=h)
    page.draw_rect(fitz.Rect(10, 10, max(20, w - 10), max(20, h - 10)), color=(0, 0, 0), width=2)
    pix = page.get_pixmap(matrix=fitz.Matrix(1, 1), alpha=False)
    out = pix.tobytes("png")
    pdf.close()
    return out


class TestCatalogMatcherUnitTests(unittest.TestCase):
    def test_exact_match_active_intracutaneous_requires_submethod_and_iso_10993_23(self):
        m = tcm.match_test_to_catalog(
            name="İrritasyon Testi",
            sub_method="İntrakütanöz",
            standard="ISO 10993-23",
            strict_standard=True,
        )
        self.assertEqual(m["test_key"], "ISO_10993_23_IC")
        self.assertEqual(m["catalog_template_code"], "ISO_10993_23_IC")
        self.assertTrue(m["template_ready"])
        self.assertEqual(m["status"], "MATCHED_ACTIVE")
        self.assertEqual(m["display_label"], "İrritasyon Testi – İntrakütanöz · ISO 10993-23")

    def test_skin_exposure_never_maps_to_intracutaneous_template(self):
        for name, sub, std in (
            ("İrritasyon Testi", "Deri Maruziyeti", "ISO 10993-23"),
            ("Irritation Test", "Skin Exposure", "ISO 10993-23"),
            ("İrritasyon Testi- Deri Maruziyeti (Irritation Test-Skin Exposure)- ISO 10993-23", None, None),
            ("İrritasyon Testi", "Oküler", "ISO 10993-23"),
            ("İrritasyon Testi", "Oral Mukoza", "ISO 10993-23"),
            ("İrritasyon Testi", "Penil", "ISO 10993-23"),
            ("İrritasyon Testi", "Rektal", "ISO 10993-23"),
            ("İrritasyon Testi", "Vajinal", "ISO 10993-23"),
            ("İrritasyon Testi", None, "ISO 10993-23"),
        ):
            with self.subTest(name=name, sub=sub, std=std):
                m = tcm.match_test_to_catalog(name=name, sub_method=sub, standard=std, strict_standard=True)
                self.assertNotEqual(m["catalog_template_code"], "ISO_10993_23_IC")
                self.assertFalse(m["template_ready"])
                self.assertEqual(m["status"], "TEMPLATE_NOT_READY")
                self.assertEqual(m["status_label"], "Planlama şablonu hazır değil")

    def test_sensitization_is_unready_and_cytotoxicity_can_be_planned_as_draft(self):
        sens = tcm.match_test_to_catalog(name="Sensitizasyon Testi", sub_method=None, standard="ISO 10993-10", strict_standard=True)
        self.assertEqual(sens["test_key"], "ISO_10993_10_SENS")
        self.assertEqual(sens["catalog_template_code"], "ISO_10993_10_SENS")
        self.assertTrue(sens["template_ready"])
        self.assertEqual(sens["display_label"], "Sensitizasyon Testi · ISO 10993-10")

        imp = tcm.match_test_to_catalog(name="İmplantasyon Testi", sub_method=None, standard="ISO 10993-6", strict_standard=True)
        self.assertEqual(imp["catalog_template_code"], "ISO_10993_6_IMP")
        self.assertFalse(imp["template_ready"])
        self.assertEqual(imp["status_label"], "Planlama şablonu hazır değil")

        cyto = tcm.match_test_to_catalog(name="İn Vitro Sitotoksisite Testi", sub_method=None, standard="ISO 10993-5", strict_standard=True)
        self.assertEqual(cyto["test_key"], "ISO_10993_5_CYTO")
        self.assertEqual(cyto["catalog_template_code"], "ISO_10993_5_CYTO")
        self.assertTrue(cyto["template_ready"])

    def test_intracutaneous_with_wrong_or_missing_standard_does_not_auto_bind_in_strict_mode(self):
        wrong = tcm.match_test_to_catalog(name="İrritasyon Testi", sub_method="İntrakütanöz", standard="ISO 10993-10", strict_standard=True)
        self.assertNotEqual(wrong["catalog_template_code"], "ISO_10993_23_IC")
        self.assertFalse(wrong["template_ready"])

        missing = tcm.match_test_to_catalog(name="İrritasyon Testi", sub_method="İntrakütanöz", standard=None, strict_standard=True)
        self.assertFalse(missing["template_ready"])

    def test_infer_template_code_never_maps_skin_exposure_or_bare_irritation_to_ic(self):
        from app.services.sample_document_state import infer_sample_template_code

        self.assertIsNone(infer_sample_template_code("İrritasyon Testi – Deri Maruziyeti · ISO 10993-23"))
        self.assertIsNone(infer_sample_template_code("İrritasyon Testi - Oküler - ISO 10993-23"))
        self.assertIsNone(infer_sample_template_code("İrritasyon Testi - ISO 10993-23"))
        self.assertEqual(infer_sample_template_code("İntrakütanöz Reaktivite Testi — ISO 10993-23"), "ISO_10993_23_IC")
        self.assertEqual(infer_sample_template_code("Sensitizasyon Testi — ISO 10993-10"), "ISO_10993_10_SENS")

    def test_multi_test_resolution_ambiguity_and_tie_breakers(self):
        two_tests = [
            tcm.enrich_requested_test(
                {"name": "İrritasyon Testi", "sub_method": "Deri Maruziyeti", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "CHECKED"}
            ),
            tcm.enrich_requested_test(
                {"name": "Sensitizasyon Testi", "sub_method": None, "standard": "ISO 10993-10", "source_page": 3, "mark_status": "CHECKED"}
            ),
        ]
        # No requested_analysis, no explicit study code -> CONFIRMATION_REQUIRED
        ambig = tcm.resolve_sample_template_match(
            sample_study_code="GLP2026-099",
            sample_requested_analysis=None,
            sample_template_code=None,
            document_tests=two_tests,
        )
        self.assertEqual(ambig["status"], "CONFIRMATION_REQUIRED")
        self.assertEqual(ambig["label"], "Çalışma eşleşmesi teyit bekliyor")
        self.assertIsNone(ambig["matched_template_code"])
        self.assertFalse(ambig["auto_bind"])

        # Unique analysis tie-breaker matching Sensitization -> MATCHED_ACTIVE (now ready!)
        sens_match = tcm.resolve_sample_template_match(
            sample_study_code="GLP2026-099",
            sample_requested_analysis="Sensitizasyon Testi — ISO 10993-10",
            sample_template_code=None,
            document_tests=two_tests,
        )
        self.assertEqual(sens_match["status"], "MATCHED_ACTIVE")
        self.assertIn("Sensitizasyon Testi", sens_match["matched_test_label"])
        self.assertEqual(sens_match["matched_template_code"], "ISO_10993_10_SENS")

        # Two tests including IC + Sensitization: with unique IC analysis -> MATCHED_ACTIVE
        ic_and_sens = [
            tcm.enrich_requested_test(
                {"name": "İrritasyon Testi", "sub_method": "İntrakütanöz", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "CHECKED"}
            ),
            two_tests[1],
        ]
        ic_tied = tcm.resolve_sample_template_match(
            sample_study_code="GLP2026-100",
            sample_requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            sample_template_code=None,
            document_tests=ic_and_sens,
        )
        self.assertEqual(ic_tied["status"], "MATCHED_ACTIVE")
        self.assertEqual(ic_tied["matched_template_code"], "ISO_10993_23_IC")
        self.assertTrue(ic_tied["auto_bind"])

        # Without tie-breaker, IC + Sensitization MUST NOT auto-bind IC!
        ic_ambig = tcm.resolve_sample_template_match(
            sample_study_code="GLP2026-100",
            sample_requested_analysis=None,
            sample_template_code=None,
            document_tests=ic_and_sens,
        )
        self.assertEqual(ic_ambig["status"], "CONFIRMATION_REQUIRED")
        self.assertIsNone(ic_ambig["matched_template_code"])
        self.assertFalse(ic_ambig["auto_bind"])

        # Any UNCLEAR mark -> CONFIRMATION_REQUIRED, never auto-binds
        unclear_list = [
            tcm.enrich_requested_test(
                {"name": "İrritasyon Testi", "sub_method": "İntrakütanöz", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "UNCLEAR"}
            )
        ]
        unc = tcm.resolve_sample_template_match(
            sample_study_code="GLP2026-101",
            sample_requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            sample_template_code=None,
            document_tests=unclear_list,
        )
        self.assertEqual(unc["status"], "CONFIRMATION_REQUIRED")
        self.assertIsNone(unc["matched_template_code"])
        self.assertFalse(unc["auto_bind"])
        self.assertEqual(unc["unclear_count"], 1)


class DocumentParserOrientationAndExtractionTests(unittest.TestCase):
    def test_rotate_image_bytes_cw_swaps_dimensions_on_90_and_270(self):
        portrait = _make_png_with_size(200, 320)
        rot270 = dp.rotate_image_bytes_cw(portrait, 270)
        pix = fitz.Pixmap(rot270)
        self.assertEqual(pix.width, 320)
        self.assertEqual(pix.height, 200)

        rot0 = dp.rotate_image_bytes_cw(portrait, 0)
        self.assertEqual(rot0, portrait)

    def test_parse_document_normalizes_rotated_pages_labels_pages_and_extracts_requested_tests(self):
        # 3-page scanned-style PDF where Page 3 has no text and portrait dimensions (simulating sideways scan)
        pdf_bytes = _make_pdf([(600, 420, ""), (600, 420, ""), (420, 600, "")])
        captured_messages = {}

        def fake_orientation(pages):
            # pages: list of (page_no, b64)
            return {3: 270}

        def fake_llm(messages):
            captured_messages["messages"] = messages
            return {
                "doc_category": "TIIS_FORM",
                "doc_summary": "TIIS Formu — Drape",
                "primary_study_code": None,
                "study_codes": [],
                "study_code_mappings": [],
                "requested_tests": [
                    {
                        "name": "İrritasyon Testi",
                        "sub_method": "Deri Maruziyeti",
                        "standard": "ISO 10993-23",
                        "source_page": 3,
                        "mark_status": "CHECKED",
                        "raw_label": "İrritasyon Testi- Deri Maruziyeti (Irritation Test-Skin Exposure)- ISO 10993-23",
                        "study_code": None,
                    },
                    {
                        "name": "Sensitizasyon Testi",
                        "sub_method": None,
                        "standard": "ISO 10993-10",
                        "source_page": 3,
                        "mark_status": "CHECKED",
                        "raw_label": "Sensitizasyon Testi (Sensitization Test)- ISO 10993-10",
                        "study_code": None,
                    },
                ],
                "test_type": None,
                "guideline": None,
                "sponsor_name": "DB Medikal Arge",
                "test_item_name": "DRAPE (DREP)",
                "warnings": [],
            }

        with patch.object(dp, "_orientation_call", new=fake_orientation), patch.object(dp, "_llm_call", new=fake_llm):
            parsed = dp.parse_document(pdf_bytes, "TIIS_Drape.pdf")

        self.assertEqual(parsed["page_rotations_applied"], {"3": 270})
        self.assertIsNone(parsed["suggested_template_code"])
        self.assertEqual(len(parsed["requested_tests"]), 2)
        self.assertEqual(
            [t["display_label"] for t in parsed["requested_tests"]],
            [
                "İrritasyon Testi – Deri Maruziyeti · ISO 10993-23",
                "Sensitizasyon Testi · ISO 10993-10",
            ],
        )
        # Verify explicit page markers and rotated Page 3 image dimensions sent to LLM
        user_parts = captured_messages["messages"][1]["content"]
        text_parts = [p["text"] for p in user_parts if p.get("type") == "text"]
        self.assertTrue(any("Sayfa 3" in t for t in text_parts))
        img_parts = [p["image_url"]["url"] for p in user_parts if p.get("type") == "image_url"]
        self.assertEqual(len(img_parts), 3)
        p3_bytes = base64.b64decode(img_parts[2].split(",", 1)[1])
        p3_doc = fitz.open(stream=p3_bytes, filetype="png")
        try:
            self.assertGreater(p3_doc[0].rect.width, p3_doc[0].rect.height, "Page 3 must be rotated upright (landscape) before OCR")
        finally:
            p3_doc.close()

    def test_focused_tiis_read_with_zero_checks_discards_initial_false_positive(self):
        pdf = _make_pdf([(600, 420, "")])
        prelim = {
            "doc_category": "TIIS_FORM",
            "test_type": "İntrakütanöz Reaktivite",
            "guideline": "ISO 10993-23",
            "requested_tests": [{"name": "İntrakütanöz Reaktivite", "source_page": 1, "mark_status": "CHECKED"}],
        }
        with patch.object(dp, "_llm_call", return_value=prelim), patch.object(dp, "_checkbox_tests_call", return_value=[]):
            parsed = dp.parse_document(pdf, "blank.pdf")
        self.assertEqual(parsed["requested_tests"], [])
        self.assertEqual(parsed["checkbox_state"], "READ")
        self.assertIsNone(parsed["suggested_template_code"])

    def test_suggest_template_does_not_map_skin_exposure_to_ic(self):
        self.assertIsNone(dp.suggest_template("İrritasyon Testi – Deri Maruziyeti", "ISO 10993-23"))
        self.assertEqual(dp.suggest_template("İrritasyon Testi – İntrakütanöz", "ISO 10993-23"), "ISO_10993_23_IC")
        self.assertEqual(dp.suggest_template("ISO 10993-23 Intrakutanöz Reaktivite", None), "ISO_10993_23_IC")
        self.assertEqual(dp.suggest_template("Sensitizasyon Testi", "ISO 10993-10"), "ISO_10993_10_SENS")


class TiisOcrEndToEndIntegrationTests(unittest.TestCase):
    def setUp(self):
        reset_schema()
        self.db = SessionLocal()
        self.people = {u.username: u for u in seed_personnel(self.db)}
        self.planner = User(username="planner_tiis", full_name="Plan Fixture", role="PLAN_PREPARER", is_active=True)
        self.trm = User(username="trm_tiis", full_name="TRM Fixture", role="TRM_KABUL", is_active=True)
        self.sales = User(username="sales_tiis", full_name="Sales Fixture", role="SALES", is_active=True)
        self.db.add_all([self.planner, self.trm, self.sales])
        self.db.commit()
        self.user = self.people["admin"]
        self.user.allowed_menus = ["samples", "planning", "documents"]
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(app, raise_server_exceptions=False)

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_current_user, None)
        self.db.close()

    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def _create_sample(self, code: str, requested_analysis: str | None = None, template_code: str | None = None) -> SampleRecord:
        s = SampleRecord(
            study_code=code,
            requested_analysis=requested_analysis,
            template_code=template_code,
            stored_status="PLANNED",
            study_director_name=self.people["ezgi"].full_name,
            workflow={},
        )
        self.db.add(s)
        self.db.commit()
        self.db.refresh(s)
        return s

    def test_two_test_drape_tiis_upload_persists_two_rows_never_binds_ic_and_blocks_planning(self):
        sample = self._create_sample("GLP2026-082")
        pdf = _make_pdf([(600, 420, "TIIS DRAPE")])

        def fake_drape_llm(_messages):
            return {
                "doc_category": "TIIS_FORM",
                "doc_summary": "TIIS Formu — DRAPE",
                "primary_study_code": None,
                "study_codes": [],
                "study_code_mappings": [],
                "requested_tests": [
                    {
                        "name": "İrritasyon Testi",
                        "sub_method": "Deri Maruziyeti",
                        "standard": "ISO 10993-23",
                        "source_page": 3,
                        "mark_status": "CHECKED",
                        "raw_label": "İrritasyon Testi- Deri Maruziyeti (Irritation Test-Skin Exposure)- ISO 10993-23",
                        "study_code": None,
                    },
                    {
                        "name": "Sensitizasyon Testi",
                        "sub_method": None,
                        "standard": "ISO 10993-10",
                        "source_page": 3,
                        "mark_status": "CHECKED",
                        "raw_label": "Sensitizasyon Testi (Sensitization Test)- ISO 10993-10",
                        "study_code": None,
                    },
                ],
                "sponsor_name": "DB Medikal Arge",
                "test_item_name": "DRAPE (DREP)",
                "lot_batch_no": "20261030",
                "warnings": [],
            }

        self.user = self.trm
        self.user.allowed_menus = ["samples"]
        with patch.object(dp, "_llm_call", new=fake_drape_llm):
            up = self.client.post(
                f"/api/v1/samples/{sample.id}/documents",
                files=[("files", ("DB_MEDIKAL_DRAPE.pdf", pdf, "application/pdf"))],
            )
        self.assertEqual(up.status_code, 200, up.text)
        body = up.json()
        s_after = body["sample"]
        self.assertEqual(len(s_after["document_requested_tests"]), 2)
        self.assertEqual(
            [t["display_label"] for t in s_after["document_requested_tests"]],
            [
                "İrritasyon Testi – Deri Maruziyeti · ISO 10993-23",
                "Sensitizasyon Testi · ISO 10993-10",
            ],
        )
        self.assertIsNone(s_after["template_code"])
        self.assertEqual(s_after["template_resolution"]["status"], "CONFIRMATION_REQUIRED")
        self.assertEqual(s_after["template_resolution"]["label"], "Çalışma eşleşmesi teyit bekliyor")
        self.assertFalse(s_after["template_resolution"]["can_plan"])

        # Reload persistence (GET /samples/{id})
        reloaded = self.client.get(f"/api/v1/samples/{sample.id}")
        self.assertEqual(reloaded.status_code, 200, reloaded.text)
        self.assertEqual(reloaded.json()["document_requested_tests"], s_after["document_requested_tests"])
        self.assertIsNone(reloaded.json()["template_code"])

        # Must NEVER auto-create a Study or StudyStep
        self.assertEqual(self.db.query(Study).count(), 0)
        self.assertEqual(self.db.query(StudyStep).count(), 0)

        # Planning endpoints MUST reject with 422 (never silently fall back to ISO_10993_23_IC)
        self.user = self.planner
        self.user.allowed_menus = ["samples", "planning"]
        prev = self.client.post("/api/v1/planning/preview-schedule", json={
            "sample_id": sample.id,
            "acclimatization_start_date": "2029-02-05",
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(prev.status_code, 422, prev.text)

        prev_by_code = self.client.post("/api/v1/planning/preview-schedule", json={
            "study_code": sample.study_code,
            "acclimatization_start_date": "2029-02-05",
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(prev_by_code.status_code, 422, prev_by_code.text)

        sched = self.client.post("/api/v1/planning/schedule-study", json={
            "sample_id": sample.id,
            "acclimatization_start_date": "2029-02-05",
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(sched.status_code, 422, sched.text)

        plan_btn = self.client.post(f"/api/v1/samples/{sample.id}/plan", json={"start_date": "2029-02-05"})
        self.assertEqual(plan_btn.status_code, 422, plan_btn.text)
        self.assertEqual(self.db.query(Study).count(), 0)

        path = f"/api/v1/samples/{sample.id}/confirm-requested-tests"
        token = self.client.get(f"/api/v1/samples/{sample.id}").json()["requested_tests_confirmation_token"]
        self.assertEqual(self.client.post(path, json={"confirmation_token": "x" * 64}).status_code, 409)
        confirmed = self.client.post(path, json={"confirmation_token": token})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        body = confirmed.json()
        self.assertTrue(body["request_only"])
        tests = body["test_records"]
        self.assertEqual(len(tests), 2)
        self.assertEqual({row["display_study_code"] for row in tests}, {sample.study_code})
        self.assertEqual(len({row["id"] for row in tests}), 2)
        self.assertEqual({row["template_resolution"]["status"] for row in tests}, {"TEMPLATE_NOT_READY", "MATCHED_ACTIVE"})
        self.assertEqual(self.client.post(path, json={"confirmation_token": token}).status_code, 200)
        listed = self.client.get("/api/v1/samples").json()["items"]
        self.assertEqual([row["id"] for row in listed], [sample.id])
        self.assertEqual(len(listed[0]["test_records"]), 2)
        for row in tests:
            preview = self.client.post("/api/v1/planning/preview-schedule", json={
                "sample_id": row["id"], "acclimatization_start_date": "2029-02-05",
                "study_director_id": self.people["ezgi"].id, "template_code": "ISO_10993_23_IC",
            })
            self.assertIn(preview.status_code, (409, 422), preview.text)
        self.assertEqual(self.db.query(Study).count(), 0)

    def test_confirmed_tests_create_independent_study_drafts_and_preserve_public_code(self):
        sample = self._create_sample("GLP2026-121")
        self.db.add(Document(
            original_filename="TIIS.pdf", stored_filename="tiis.pdf", status="PARSED",
            size_bytes=1, sha256="0" * 64,
            dossier_key=sample.study_code, doc_category="TIIS_FORM",
            extracted_data={
                "doc_category": "TIIS_FORM",
                "requested_tests": [
                    {"name": "Intracutaneous Reactivity", "standard": "ISO 10993-23", "mark_status": "CHECKED"},
                    {"name": "In Vitro Cytotoxicity", "sub_method": "MTT", "standard": "ISO 10993-5", "mark_status": "CHECKED"},
                ],
            },
        ))
        self.db.commit()
        result = self.client.get(f"/api/v1/samples/{sample.id}").json()
        confirmed = self.client.post(f"/api/v1/samples/{sample.id}/confirm-requested-tests", json={
            "confirmation_token": result["requested_tests_confirmation_token"],
        })
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        records = confirmed.json()["test_records"]
        result = self.client.put(f"/api/v1/samples/{sample.id}", json={"sponsor_name": "Shared Sponsor"})
        self.assertEqual(result.status_code, 200, result.text)
        drafts = []
        for record, start in zip(records, ("2029-02-05", "2029-03-05")):
            scheduled = self.client.post("/api/v1/planning/schedule-study", json={
                "sample_id": record["id"], "acclimatization_start_date": start,
                "study_director_id": self.people["ezgi"].id,
                "template_code": record["template_resolution"]["matched_template_code"],
            })
            self.assertEqual(scheduled.status_code, 200, scheduled.text)
            drafts.append(scheduled.json())
        self.assertEqual(len({row["study_id"] for row in drafts}), 2)
        self.assertEqual({row["display_study_code"] for row in drafts}, {sample.study_code})
        self.assertEqual({row.template_code for row in self.db.query(Study)}, {"ISO_10993_23_IC", "ISO_10993_5_CYTO"})
        self.assertEqual({row.sponsor_name for row in self.db.query(Study)}, {"Shared Sponsor"})
        self.assertEqual({row.study_id for row in self.db.query(StudyStep)}, {row["study_id"] for row in drafts})
        forbidden = self.client.put(f"/api/v1/samples/{records[0]['id']}", json={"sponsor_name": "Different Sponsor"})
        self.assertEqual(forbidden.status_code, 409, forbidden.text)
        ic_record = next(row for row in records if row["template_code"] == "ISO_10993_23_IC")
        cyto_record = next(row for row in records if row["template_code"] == "ISO_10993_5_CYTO")
        docx = self.client.get(f"/api/v1/samples/{ic_record['id']}/study-plan-docx")
        self.assertEqual(docx.status_code, 200, docx.text if docx.status_code != 200 else "")
        with ZipFile(BytesIO(docx.content)) as archive:
            xml = archive.read("word/document.xml")
            self.assertIn(sample.study_code.encode(), xml)
            self.assertNotIn(ic_record["study_code"].encode(), xml)
        self.assertIn(sample.study_code, docx.headers["content-disposition"])
        report_date = self.client.put(f"/api/v1/samples/{ic_record['id']}", json={
            "draft_report_entry_type": "planned", "draft_report_entry_date": "2029-03-02",
        })
        self.assertEqual(report_date.status_code, 200, report_date.text)
        cyto_detail = self.client.get(f"/api/v1/samples/{cyto_record['id']}").json()
        self.assertNotEqual(cyto_detail["report_status"]["draft_due_date"], "2029-03-02")

    def test_confirming_additional_test_keeps_the_existing_approved_study_and_history(self):
        sample = self._create_sample("GLP2026-122", template_code="ISO_10993_23_IC")
        sample.workflow = {"9": {"done": True, "done_at": "2026-12-01"}}
        study = Study(
            study_code=sample.study_code, template_code="ISO_10993_23_IC",
            title="Approved study", test_item_name="Existing product", status=StudyStatus.APPROVED,
            study_director_id=self.people["ezgi"].id,
        )
        self.db.add_all([study, Document(
            original_filename="TIIS.pdf", stored_filename="tiis.pdf", status="PARSED",
            size_bytes=1, sha256="0" * 64, dossier_key=sample.study_code, doc_category="TIIS_FORM",
            extracted_data={
                "doc_category": "TIIS_FORM",
                "requested_tests": [
                    {"name": "Intracutaneous Reactivity", "standard": "ISO 10993-23", "mark_status": "CHECKED"},
                    {"name": "Sensitization Test", "standard": "ISO 10993-10", "mark_status": "CHECKED"},
                ],
            },
        )])
        self.db.commit()
        path = f"/api/v1/samples/{sample.id}"
        original = self.client.get(path).json()
        response = self.client.post(f"{path}/confirm-requested-tests", json={
            "confirmation_token": original["requested_tests_confirmation_token"],
        })
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["study"]["id"], study.id)
        self.assertEqual(data["study"]["status"], "APPROVED")
        self.assertFalse(data["request_only"])
        self.assertEqual(len(data["test_records"]), 1)
        child = self.client.get(f"/api/v1/samples/{data['test_records'][0]['id']}").json()
        self.assertFalse(child["report_status"]["draft_delivered"])
        self.db.refresh(sample)
        self.assertEqual(sample.workflow, {"9": {"done": True, "done_at": "2026-12-01"}})
        self.assertEqual(self.db.query(Study).count(), 1)

    def test_single_exact_intracutaneous_tiis_auto_binds_without_creating_study_and_plans_normally(self):
        sample = self._create_sample("GLP2026-083")
        pdf = _make_pdf([(600, 420, "TIIS IC")])

        def fake_ic_llm(_messages):
            return {
                "doc_category": "TIIS_FORM",
                "doc_summary": "TIIS Formu — İntrakütanöz",
                "primary_study_code": None,
                "study_codes": [],
                "study_code_mappings": [],
                "requested_tests": [
                    {
                        "name": "İrritasyon Testi",
                        "sub_method": "İntrakütanöz",
                        "standard": "ISO 10993-23",
                        "source_page": 3,
                        "mark_status": "CHECKED",
                        "raw_label": "İrritasyon Testi- İntrakütanöz (Irritation Test-Intracutaneous (Intradermal))- ISO 10993-23",
                        "study_code": None,
                    }
                ],
                "sponsor_name": "Pilot Sponsor",
                "test_item_name": "Hydrogel IC",
                "warnings": [],
            }

        self.user = self.trm
        self.user.allowed_menus = ["samples"]
        with patch.object(dp, "_llm_call", new=fake_ic_llm):
            up = self.client.post(
                f"/api/v1/samples/{sample.id}/documents",
                files=[("files", ("TIIS_IC.pdf", pdf, "application/pdf"))],
            )
        self.assertEqual(up.status_code, 200, up.text)
        s_after = up.json()["sample"]
        self.assertEqual(s_after["template_code"], "ISO_10993_23_IC")
        self.assertEqual(s_after["template_resolution"]["status"], "MATCHED_ACTIVE")
        self.assertEqual(s_after["template_resolution"]["matched_template_code"], "ISO_10993_23_IC")
        self.assertTrue(s_after["template_resolution"]["can_plan"])
        self.assertEqual(self.db.query(Study).count(), 0)
        self.assertEqual(self.db.query(StudyStep).count(), 0)

        # Normal Irritation planning works end-to-end
        self.user = self.planner
        self.user.allowed_menus = ["samples", "planning"]
        sched = self.client.post("/api/v1/planning/schedule-study", json={
            "sample_id": sample.id,
            "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": "2029-02-05",
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(sched.status_code, 200, sched.text)
        self.assertEqual(sched.json()["study_code"], "GLP2026-083")
        self.assertEqual(len(sched.json()["steps"]), 6)

    def test_cytotoxicity_tiis_is_routed_to_draft_only_and_not_to_ic(self):
        sample = self._create_sample("SYNTH-TIIS-CYTO")
        base = f"/api/v1/samples/{sample.id}"
        pdf = _make_pdf([(600, 420, "Fixture TIIS")])
        ocr = {"doc_category": "TIIS_FORM", "requested_tests": [{
            "name": "In Vitro Sitotoksisite",
            "standard": "ISO 10993-5",
            "source_page": 1,
            "mark_status": "CHECKED",
        }]}
        with patch.object(dp, "_llm_call", return_value=ocr):
            uploaded = self.client.post(f"{base}/documents", files=[("files", ("cyto.pdf", pdf, "application/pdf"))])
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        current = uploaded.json()["sample"]
        self.assertEqual(current["template_code"], "ISO_10993_5_CYTO")
        self.assertEqual(current["protocol_readiness"]["lifecycle_status"], "DRAFT_TEST_MODE")
        self.assertEqual(self.db.query(Study).count(), 0)
        start = {"sample_id": sample.id, "acclimatization_start_date": "2029-02-05",
                 "study_director_id": self.people["ezgi"].id}
        wrong = self.client.post("/api/v1/planning/preview-schedule", json={**start, "template_code": "ISO_10993_23_IC"})
        self.assertEqual(wrong.status_code, 422, wrong.text)
        draft = self.client.post("/api/v1/planning/schedule-study", json=start)
        self.assertEqual(draft.status_code, 200, draft.text)
        scheduled = self.db.get(Study, draft.json()["study_id"])
        self.assertEqual(scheduled.template_code, "ISO_10993_5_CYTO")
        self.assertEqual(scheduled.status, StudyStatus.DRAFT)
        approval = self.client.post(f"/api/v1/planning/studies/{draft.json()['study_id']}/approve")
        self.assertEqual(approval.status_code, 409, approval.text)

    def test_unreadable_checkbox_mark_goes_to_confirmation_and_never_binds_template(self):
        sample = self._create_sample("GLP2026-084")
        pdf = _make_pdf([(600, 420, "TIIS Smudged")])

        def fake_unclear_llm(_messages):
            return {
                "doc_category": "TIIS_FORM",
                "doc_summary": "TIIS Formu — Okunaksız işaret",
                "primary_study_code": None,
                "study_codes": [],
                "study_code_mappings": [],
                "requested_tests": [
                    {
                        "name": "İrritasyon Testi",
                        "sub_method": "İntrakütanöz",
                        "standard": "ISO 10993-23",
                        "source_page": 3,
                        "mark_status": "UNCLEAR",
                        "raw_label": "İrritasyon Testi- İntrakütanöz - ISO 10993-23",
                        "study_code": None,
                    }
                ],
                "warnings": ["Sayfa 3 İntrakütanöz kutucuğundaki işaret okunaksız."],
            }

        with patch.object(dp, "_llm_call", new=fake_unclear_llm):
            up = self.client.post(
                f"/api/v1/samples/{sample.id}/documents",
                files=[("files", ("TIIS_Smudged.pdf", pdf, "application/pdf"))],
            )
        self.assertEqual(up.status_code, 200, up.text)
        s_after = up.json()["sample"]
        self.assertIsNone(s_after["template_code"])
        self.assertEqual(s_after["template_resolution"]["status"], "CONFIRMATION_REQUIRED")
        self.assertEqual(s_after["template_resolution"]["unclear_count"], 1)
        self.assertEqual(s_after["document_requested_tests"][0]["mark_status"], "UNCLEAR")
        self.assertEqual(up.json()["documents"][0]["status"], "NEEDS_REVIEW")

    def test_manual_confirmation_and_new_empty_form_replace_stale_selections(self):
        sample = self._create_sample("GLP2026-087")
        base = f"/api/v1/samples/{sample.id}"
        pdf = _make_pdf([(600, 420, "Fixture TIIS")])
        row = {"name": "İrritasyon Testi", "sub_method": "İntrakütanöz",
               "standard": "ISO 10993-23", "source_page": 1, "mark_status": "UNCLEAR"}
        with patch.object(dp, "_llm_call", return_value={"doc_category": "TIIS_FORM", "requested_tests": [row]}):
            first = self.client.post(f"{base}/documents", files=[("files", ("unclear.pdf", pdf, "application/pdf"))])
        self.assertEqual(first.status_code, 200, first.text)
        test = first.json()["sample"]["document_requested_tests"][0]
        doc_url = f"{base}/documents/{test['source_doc_id']}"
        self.assertEqual(self.client.get(f"{doc_url}/source").content, pdf)
        reviewed = self.client.post(f"{doc_url}/test-review", json={
            "review_id": test["review_id"], "mark_status": "CHECKED", "reason": "Verified page 1",
        })
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["template_code"], "ISO_10993_23_IC")
        stale = self.client.post(f"{doc_url}/test-review", json={
            "review_id": test["review_id"], "mark_status": "UNCHECKED", "reason": "Duplicate decision",
        })
        self.assertEqual(stale.status_code, 409, stale.text)
        with patch.object(dp, "_llm_call", return_value={"doc_category": "TIIS_FORM", "requested_tests": []}):
            empty = self.client.post(f"{base}/documents", files=[("files", ("empty.pdf", pdf, "application/pdf"))])
        self.assertEqual(empty.status_code, 200, empty.text)
        current = empty.json()["sample"]
        self.assertEqual(current["document_requested_tests"], [])
        self.assertIsNone(current["template_code"])
        self.assertEqual(current["template_resolution"]["match_basis"], "TIIS_SELECTION_EMPTY")

    def test_approved_plan_template_is_immutable_on_tiis_upload(self):
        sample = self._create_sample(
            "GLP2026-085",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
        )
        approved_study = Study(
            study_code="GLP2026-085",
            template_code="ISO_10993_23_IC",
            title="Approved Irritation",
            test_item_name="Existing Device",
            study_director_id=self.people["ezgi"].id,
            status=StudyStatus.APPROVED,
            acclimatization_start_date=date(2029, 2, 5),
        )
        self.db.add(approved_study)
        self.db.commit()

        pdf = _make_pdf([(600, 420, "TIIS Skin")])

        def fake_skin_llm(_messages):
            return {
                "doc_category": "TIIS_FORM",
                "doc_summary": "TIIS Deri Maruziyeti",
                "primary_study_code": None,
                "study_codes": [],
                "study_code_mappings": [],
                "requested_tests": [
                    {
                        "name": "İrritasyon Testi",
                        "sub_method": "Deri Maruziyeti",
                        "standard": "ISO 10993-23",
                        "source_page": 3,
                        "mark_status": "CHECKED",
                        "raw_label": "İrritasyon Testi- Deri Maruziyeti - ISO 10993-23",
                        "study_code": None,
                    }
                ],
                "warnings": [],
            }

        with patch.object(dp, "_llm_call", new=fake_skin_llm):
            up = self.client.post(
                f"/api/v1/samples/{sample.id}/documents",
                files=[("files", ("TIIS_Skin.pdf", pdf, "application/pdf"))],
            )
        self.assertEqual(up.status_code, 200, up.text)
        self.db.refresh(sample)
        self.db.refresh(approved_study)
        self.assertEqual(sample.template_code, "ISO_10993_23_IC")
        self.assertEqual(approved_study.template_code, "ISO_10993_23_IC")
        self.assertTrue(up.json()["sample"]["template_resolution"]["locked_by_approved_plan"])
        # Document tests are still visible as information in drawer!
        self.assertEqual(len(up.json()["sample"]["document_requested_tests"]), 1)

    def test_reuploading_second_tiis_supersedes_tests_and_later_coa_preserves_tiis_tests(self):
        sample = self._create_sample("GLP2026-086")
        pdf = _make_pdf([(600, 420, "Doc")])

        responses = iter([
            {
                "doc_category": "TIIS_FORM",
                "doc_summary": "İlk TIIS (IC)",
                "study_codes": [], "primary_study_code": None, "study_code_mappings": [],
                "requested_tests": [
                    {"name": "İrritasyon Testi", "sub_method": "İntrakütanöz", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "CHECKED", "raw_label": None, "study_code": None}
                ],
                "warnings": [],
            },
            {
                "doc_category": "COA_CERTIFICATE",
                "doc_summary": "CoA",
                "study_codes": [], "primary_study_code": None, "study_code_mappings": [],
                "requested_tests": [],
                "lot_batch_no": "LOT-86",
                "warnings": [],
            },
            {
                "doc_category": "TIIS_FORM",
                "doc_summary": "Güncel TIIS (Deri Maruziyeti)",
                "study_codes": [], "primary_study_code": None, "study_code_mappings": [],
                "requested_tests": [
                    {"name": "İrritasyon Testi", "sub_method": "Deri Maruziyeti", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "CHECKED", "raw_label": None, "study_code": None}
                ],
                "warnings": [],
            },
        ])
        with patch.object(dp, "_llm_call", side_effect=lambda _m: next(responses)):
            r1 = self.client.post(f"/api/v1/samples/{sample.id}/documents", files=[("files", ("TIIS_v1.pdf", pdf, "application/pdf"))])
            self.assertEqual(r1.json()["sample"]["template_code"], "ISO_10993_23_IC")

            # Upload CoA -> must preserve TIIS_v1 requested_tests & IC binding
            r2 = self.client.post(f"/api/v1/samples/{sample.id}/documents", files=[("files", ("CoA.pdf", pdf, "application/pdf"))])
            self.assertEqual(r2.json()["sample"]["template_code"], "ISO_10993_23_IC")
            self.assertEqual(len(r2.json()["sample"]["document_requested_tests"]), 1)

            # Upload corrected TIIS_v2 (Skin Exposure) -> supersedes stale TIIS_v1 & clears stale unlocked IC template_code!
            r3 = self.client.post(f"/api/v1/samples/{sample.id}/documents", files=[("files", ("TIIS_v2.pdf", pdf, "application/pdf"))])
            s3 = r3.json()["sample"]
            self.assertIsNone(s3["template_code"])
            self.assertEqual(s3["template_resolution"]["status"], "TEMPLATE_NOT_READY")
            self.assertEqual(
                [t["display_label"] for t in s3["document_requested_tests"]],
                ["İrritasyon Testi – Deri Maruziyeti · ISO 10993-23"],
            )

    def test_editing_requested_analysis_resyncs_unlocked_template_code(self):
        sample = self._create_sample(
            "GLP2026-087",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
        )
        self.user = self.sales
        self.user.allowed_menus = ["samples"]
        res = self.client.put(
            f"/api/v1/samples/{sample.id}",
            json={"requested_analysis": "İrritasyon Testi – Deri Maruziyeti · ISO 10993-23"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertIsNone(res.json()["template_code"])
        self.assertEqual(res.json()["template_resolution"]["status"], "TEMPLATE_NOT_READY")

    def test_review2_multi_test_tiis_with_header_code_and_scalar_test_type_never_auto_binds_ic(self):
        sample = self._create_sample("GLP2026-088")
        pdf = _make_pdf([(600, 420, "TIIS Multi Header")])

        def fake_multi_header_llm(_messages):
            return {
                "doc_category": "TIIS_FORM",
                "doc_summary": "Multi-test TIIS with header study_code and scalar test_type",
                "primary_study_code": "GLP2026-088",
                "study_codes": ["GLP2026-088"],
                "study_code_mappings": [],
                "test_type": "İntrakütanöz Reaktivite Testi",
                "guideline": "ISO 10993-23",
                "requested_tests": [
                    {"name": "İrritasyon Testi", "sub_method": "İntrakütanöz", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "CHECKED", "raw_label": None, "study_code": None},
                    {"name": "Sensitizasyon Testi", "sub_method": None, "standard": "ISO 10993-10", "source_page": 3, "mark_status": "CHECKED", "raw_label": None, "study_code": None},
                ],
                "warnings": [],
            }

        with patch.object(dp, "_llm_call", new=fake_multi_header_llm):
            up = self.client.post(f"/api/v1/samples/{sample.id}/documents", files=[("files", ("TIIS_Multi.pdf", pdf, "application/pdf"))])
        self.assertEqual(up.status_code, 200, up.text)
        self.db.refresh(sample)
        self.assertIsNone(sample.template_code)
        self.assertEqual(up.json()["sample"]["template_resolution"]["status"], "CONFIRMATION_REQUIRED")
        self.assertEqual(sample.document_autofill["template_resolution"]["status"], "CONFIRMATION_REQUIRED")

    def test_review2_deleting_document_clears_orphaned_auto_bound_template_code(self):
        sample = self._create_sample("GLP2026-089")
        pdf = _make_pdf([(600, 420, "TIIS IC")])

        def fake_ic_llm(_messages):
            return {
                "doc_category": "TIIS_FORM",
                "doc_summary": "TIIS IC",
                "study_codes": [], "primary_study_code": None, "study_code_mappings": [],
                "requested_tests": [
                    {"name": "İrritasyon Testi", "sub_method": "İntrakütanöz", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "CHECKED", "raw_label": None, "study_code": None}
                ],
                "warnings": [],
            }

        with patch.object(dp, "_llm_call", new=fake_ic_llm):
            up = self.client.post(f"/api/v1/samples/{sample.id}/documents", files=[("files", ("TIIS_IC.pdf", pdf, "application/pdf"))])
        self.assertEqual(up.json()["sample"]["template_code"], "ISO_10993_23_IC")
        doc_id = up.json()["documents"][0]["id"]

        deleted = self.client.delete(f"/api/v1/documents/{doc_id}")
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.db.refresh(sample)
        self.assertIsNone(sample.template_code)
        reloaded = self.client.get(f"/api/v1/samples/{sample.id}").json()
        self.assertEqual(reloaded["document_requested_tests"], [])
        self.assertEqual(reloaded["template_resolution"]["status"], "UNSET")

    def test_review2_draft_study_approve_blocked_after_contradicting_tiis_and_draft_edit_preserves_ic(self):
        sample = self._create_sample(
            "GLP2026-090",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
        )
        # Create a DRAFT study with steps
        sched = self.client.post("/api/v1/planning/schedule-study", json={
            "sample_id": sample.id,
            "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": "2029-02-05",
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(sched.status_code, 200, sched.text)
        study_id = sched.json()["study_id"]

        # Typo edit keeping IC analysis must NOT wipe sample.template_code on unlocked DRAFT
        typo = self.client.put(
            f"/api/v1/samples/{sample.id}",
            json={"requested_analysis": "İntrakütanöz Reaktivite — ISO 10993-23"},
        )
        self.assertEqual(typo.status_code, 200, typo.text)
        self.assertEqual(typo.json()["template_code"], "ISO_10993_23_IC")

        # Uploading Skin Exposure TIIS blocks approving the unlocked DRAFT study into APPROVED
        pdf = _make_pdf([(600, 420, "TIIS Skin")])
        with patch.object(dp, "_llm_call", return_value={
            "doc_category": "TIIS_FORM",
            "doc_summary": "TIIS Skin",
            "study_codes": [], "primary_study_code": None, "study_code_mappings": [],
            "requested_tests": [
                {"name": "İrritasyon Testi", "sub_method": "Deri Maruziyeti", "standard": "ISO 10993-23", "source_page": 3, "mark_status": "CHECKED", "raw_label": None, "study_code": None}
            ],
            "warnings": [],
        }):
            up = self.client.post(f"/api/v1/samples/{sample.id}/documents", files=[("files", ("TIIS_Skin.pdf", pdf, "application/pdf"))])
        self.assertEqual(up.status_code, 200, up.text)

        approve = self.client.post(f"/api/v1/planning/studies/{study_id}/approve")
        self.assertEqual(approve.status_code, 422, approve.text)

    def test_review2_sensitization_intradermal_and_dermal_never_misclassify_and_stale_tat_is_none(self):
        s_id = tcm.match_test_to_catalog(name="Sensitizasyon Testi (İntradermal İndüksiyon)", strict_standard=False)
        self.assertEqual(s_id["test_key"], "ISO_10993_10_SENS")
        self.assertNotEqual(s_id["catalog_template_code"], "ISO_10993_23_IC")

        s_derm = tcm.match_test_to_catalog(name="Dermal Sensitizasyon Testi (ISO 10993-10)", strict_standard=False)
        self.assertEqual(s_derm["test_key"], "ISO_10993_10_SENS")

        # Stale DB template_code must NOT leak ISO_10993_23_IC TAT into Deri Maruziyeti
        stale = self._create_sample(
            "GLP2026-091",
            requested_analysis="İrritasyon Testi – Deri Maruziyeti · ISO 10993-23",
            template_code="ISO_10993_23_IC",
        )
        detail = self.client.get(f"/api/v1/samples/{stale.id}").json()
        self.assertEqual(detail["template_resolution"]["status"], "TEMPLATE_NOT_READY")
        self.assertIsNone(detail["effective_tat_days"])

        # Case-insensitive study_code preview must still enforce 422
        prev_lower = self.client.post("/api/v1/planning/preview-schedule", json={
            "study_code": "glp2026-091",
            "acclimatization_start_date": "2029-02-05",
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(prev_lower.status_code, 422, prev_lower.text)

    def test_review2_post_and_put_reject_conflicting_manual_template_code_and_executed_draft_is_locked(self):
        # POST /samples with Deri Maruziyeti + conflicting ISO_10993_23_IC -> 422
        bad_post = self.client.post("/api/v1/samples", json={
            "study_code": "GLP2026-092",
            "requested_analysis": "İrritasyon Testi – Deri Maruziyeti · ISO 10993-23",
            "template_code": "ISO_10993_23_IC",
        })
        self.assertEqual(bad_post.status_code, 422, bad_post.text)

        # Executed DRAFT study is locked against OCR template change
        sample = self._create_sample(
            "GLP2026-093",
            requested_analysis="İntrakütanöz Reaktivite Testi — ISO 10993-23",
            template_code="ISO_10993_23_IC",
        )
        draft_study = Study(
            study_code="GLP2026-093",
            template_code="ISO_10993_23_IC",
            title="Executed Draft",
            test_item_name="Item",
            study_director_id=self.people["ezgi"].id,
            status=StudyStatus.DRAFT,
            acclimatization_start_date=date(2029, 2, 5),
        )
        self.db.add(draft_study)
        self.db.flush()
        self.db.add(StudyStep(
            study_id=draft_study.id,
            step_order=1,
            study_day=0,
            step_name="Aklimatizasyon",
            step_type="Kabul",
            planned_start=datetime(2029, 2, 5, 9, 0),
            planned_end=datetime(2029, 2, 5, 10, 0),
            actual_start=datetime(2029, 2, 5, 9, 5),
            status=StepStatus.IN_PROGRESS,
        ))
        self.db.commit()
        self.assertTrue(tcm.is_study_plan_locked(self.db, sample, draft_study))
        bad_put = self.client.put(f"/api/v1/samples/{sample.id}", json={"template_code": "ISO_10993_5_CYTO"})
        self.assertEqual(bad_put.status_code, 409, bad_put.text)


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        _TMP.cleanup()
