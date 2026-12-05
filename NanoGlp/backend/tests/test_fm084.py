"""FM.084 tests use synthetic measurements, with no external OCR call."""

import io
import os
import tempfile
import unittest
from unittest.mock import patch

_TMP_FM084 = tempfile.TemporaryDirectory(prefix="nanoglp_fm084_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_FM084.name}/test.db"

from docx import Document

from app.services import fm084


def scanned(cell, **overrides):
    return {
        "page": 1, "study_code": "IC-PILOT", "animal": "01", "day": 0, "measured_on": "2026-10-07", "raw": cell,
        "weight": cell, "unit": "g", "state": "readable", **overrides,
    }


class Fm084DraftTests(unittest.TestCase):
    def test_draft_uses_reviewed_values_and_holds_an_excluded_cell(self):
        payload = {
            "is_fm084": True, "study_code": "IC-PILOT",
            "rows": [
                scanned("3.8", day=-5, measured_on="2026-10-02", page=2, unit="kg"),
                scanned("3850"),
                scanned("4000", animal="02", state="crossed_out"),
                scanned("4060", animal="02", day=3, measured_on="2026-10-10", state="corrected"),
            ],
        }
        with patch.object(fm084.parser, "extract_content", return_value=fm084.parser.ExtractedContent(
            "PDF_VISION", page_images_b64=["page1", "page2"], page_count=2,
        )), patch.object(fm084.parser, "_call_openai", return_value=payload) as ocr:
            source = fm084.extract_fm084(b"test", "FM.084.pdf", "IC-PILOT")
        self.assertEqual(ocr.call_args.kwargs["response_schema"]["name"], "fm084_body_weight")
        review = [
            {"id": 1, "include": True, "weight_g": "3800", "note": ""},
            {"id": 2, "include": True, "weight_g": "3850", "note": ""},
            {"id": 3, "include": False, "weight_g": None, "note": "Source value struck out"},
            {"id": 4, "include": True, "weight_g": "4060", "note": "Checked handwritten correction"},
        ]
        with self.assertRaisesRegex(ValueError, "Her kaynak"):
            fm084.review_rows(source, review[:-1])
        with self.assertRaisesRegex(ValueError, "kaynak kontrol notu"):
            fm084.review_rows(source, review[:-1] + [{**review[-1], "note": ""}])
        rows = fm084.review_rows(source, review)
        report = Document(io.BytesIO(fm084.build_weight_section("IC-PILOT", "FM.084.pdf", rows)))
        cells = [[c.text for c in row.cells] for row in report.tables[0].rows]
        self.assertEqual(cells[1], ["01", "3800", "3850", "—"])
        self.assertEqual(cells[2], ["02", "—", "—", "4060"])
        self.assertIn("PDF p. 1", "\n".join(p.text for p in report.paragraphs))

    def test_wrong_study_and_duplicate_review_are_rejected(self):
        payload = {"is_fm084": True, "study_code": "IC-PILOT", "rows": [scanned("3300"), scanned("3400", page=2)]}
        with self.assertRaisesRegex(ValueError, "çalışma kodu"):
            fm084.normalize_extraction(payload, "IC-B", 2)
        wrong_page = {**payload, "rows": [scanned("3300"), scanned("3400", page=2, study_code="IC-B")]}
        with self.assertRaisesRegex(ValueError, "farklı veya eksik"):
            fm084.normalize_extraction(wrong_page, "IC-PILOT", 2)
        source = fm084.normalize_extraction(payload, "IC-PILOT", 2)
        self.assertTrue(all(row["state"] == "ambiguous" for row in source))
        with self.assertRaisesRegex(ValueError, "yalnızca bir tartımı"):
            fm084.review_rows(source, [
                {"id": row["id"], "include": True, "weight_g": row["weight_g"], "note": "Checked"}
                for row in source
            ])

    def test_full_draft_report_template_places_fm084_into_section_22_4_and_marks_missing_sources(self):
        from datetime import date, datetime
        from types import SimpleNamespace as NS

        source = fm084.normalize_extraction(
            {
                "is_fm084": True,
                "study_code": "IC-PILOT",
                "rows": [
                    scanned("3576", day=-5, measured_on="2026-09-17", page=2),
                    scanned("3680", day=0, measured_on="2026-09-22", page=1),
                    scanned("3576", animal="03", day=0, measured_on="2026-09-22", page=1, state="ambiguous"),
                    scanned("4021", animal="03", day=3, measured_on="2026-09-25", page=1, state="corrected"),
                ],
            },
            "IC-PILOT",
            2,
        )
        reviewed = fm084.review_rows(
            source,
            [
                {"id": 1, "include": True, "weight_g": "3576", "note": ""},
                {"id": 2, "include": True, "weight_g": "3680", "note": ""},
                {"id": 3, "include": False, "weight_g": None, "note": "Excluded for source review"},
                {"id": 4, "include": True, "weight_g": "4021", "note": "Verified handwritten correction"},
            ],
        )
        sd = NS(id=10, full_name="Ezgi Nur AKIN", phone="+90 500 000 00 00", email="ezgi@nano-lab.test")
        study = NS(
            id=5,
            study_code="IC-PILOT",
            dossier_metadata={"raw_data_mode": "LEGACY_PDF_ONLY"},
            test_item_name="Pilot Syringe",
            sponsor_name="Pilot Bio Ltd.",
            sponsor_contact=None,
            test_item_batch="LOT-P01",
            manufacture_date="01.07.2024",
            expiry_date="30.06.2029",
            test_item_storage_condition=None,
            physical_state=None,
            sterility=None,
            extraction_ratio="6 cm²/mL",
            animal_birth_date=None,
            acclimatization_start_date=date(2026, 9, 17),
            target_start_date=date(2026, 9, 17),
            target_end_date=date(2026, 9, 25),
            study_director_id=10,
            study_director=sd,
            qa_officer=None,
        )
        steps = [
            NS(step_order=2, planned_start=datetime(2026, 9, 19, 8, 0), planned_end=datetime(2026, 9, 19, 9, 30), assignees=[]),
            NS(step_order=3, planned_start=datetime(2026, 9, 22, 9, 0), planned_end=datetime(2026, 9, 22, 12, 0), assignees=[sd]),
        ]

        class _FakeQuery:
            def __init__(self, items):
                self._items = items
            def filter(self, *_a, **_k):
                return self
            def order_by(self, *_a, **_k):
                return self
            def all(self):
                return self._items
            def first(self):
                return self._items[0] if self._items else None

        class _FakeSession:
            def query(self, model):
                if model.__name__ == "StudyStep":
                    return _FakeQuery(steps)
                return _FakeQuery([])

        doc = Document(io.BytesIO(fm084.build_draft_report(_FakeSession(), study, "FM.084.pdf", reviewed)))
        sched = {r.cells[0].text.strip(): r.cells[2].text.strip() for r in doc.tables[7].rows}
        self.assertEqual(sched["Study Initiation Date"], "TBD")
        self.assertEqual(sched["Experiment Start Date"], "17.09.2026")
        self.assertEqual(sched["Administration of test item"], "22.09.2026")
        self.assertEqual(sched["Experiment Completion Date"], "25.09.2026")
        self.assertEqual(sched["Study Completion Date"], "TBD")
        t22_4 = doc.tables[17]
        rows_22_4 = [[c.text.strip() for c in r.cells] for r in t22_4.rows]
        self.assertEqual(rows_22_4[1], ["01", "TBD", "3576 g", "3680 g", "—"])
        self.assertEqual(rows_22_4[2], ["02", "TBD", "—", "—", "—"])
        self.assertEqual(rows_22_4[3], ["03", "TBD", "—", "—", "4021 g"])
        self.assertEqual(doc.tables[10].rows[3].cells[2].text.strip(), "TBD")
        self.assertEqual(doc.tables[14].rows[3].cells[2].text.strip(), "TBD")
        self.assertEqual(doc.tables[15].rows[3].cells[2].text.strip(), "TBD")
        self.assertEqual(doc.tables[16].rows[3].cells[1].text.strip(), "TBD")
        self.assertEqual(doc.tables[16].rows[4].cells[1].text.strip(), "TBD")
        self.assertEqual(doc.tables[19].rows[2].cells[3].text.strip(), "TBD")
        self.assertEqual(doc.tables[31].rows[2].cells[1].text.strip(), "TBD")
        for tidx in (14, 15, 16):
            t_text = "\n".join(c.text.strip() for r in doc.tables[tidx].rows for c in r.cells)
            self.assertNotIn("0/3", t_text)
            self.assertNotIn("Normal", t_text)
        full_text = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("KAYNAK EKSİK", full_text)
        self.assertNotIn("S0440724", full_text)
        self.assertEqual(len(doc.tables), 34)
        self.assertEqual(doc.paragraphs[312].text.strip(), "TBD")
        footer_text = "\n".join(
            "".join(part._element.itertext())
            for s in doc.sections
            for part in (s.footer, s.first_page_footer, s.even_page_footer)
        )
        for note in ("Çalışma planından alınmalı", "Müşteri için 2 of 2 olmalı", "Bizim için 1 of 2 olmalı"):
            self.assertNotIn(note, footer_text)

    def test_editing_day_and_date_requires_note_and_updates_word_header_while_keeping_raw_ocr(self):
        source = fm084.normalize_extraction(
            {
                "is_fm084": True,
                "study_code": "GLP2026-041",
                "rows": [
                    scanned("3.746", study_code="GLP2026-041", day=-7, measured_on="2026-09-13", page=2, unit="kg"),
                    scanned("3.650", study_code="GLP2026-041", day=0, measured_on="2026-09-22", page=1, unit="kg"),
                    scanned("3.791", study_code="GLP2026-041", day=3, measured_on="2026-09-25", page=1, unit="kg"),
                ],
            },
            "GLP2026-041",
            2,
        )
        # Missing note when day/date edited must be rejected
        with self.assertRaisesRegex(ValueError, "kaynak kontrol notu"):
            fm084.review_rows(
                source,
                [
                    {"id": 1, "include": True, "day": "−5", "date": "17.09.2026", "weight_g": "3746", "note": ""},
                    {"id": 2, "include": True, "day": 0, "date": "2026-09-22", "weight_g": "3650", "note": ""},
                    {"id": 3, "include": True, "day": 3, "date": "2026-09-25", "weight_g": "3791", "note": ""},
                ],
            )
        reviewed = fm084.review_rows(
            source,
            [
                {
                    "id": 1,
                    "include": True,
                    "day": "−5",
                    "date": "17.09.2026",
                    "weight_g": "3746",
                    "note": "PDF sayfa 2 sütun başlığı Gün -5 / 17.09.2026 olarak düzeltildi.",
                },
                {"id": 2, "include": True, "day": 0, "date": "2026-09-22", "weight_g": "3650", "note": ""},
                {"id": 3, "include": True, "day": 3, "date": "2026-09-25", "weight_g": "3791", "note": ""},
            ],
        )
        self.assertEqual(reviewed[0]["ocr_day"], -7)
        self.assertEqual(reviewed[0]["ocr_date"], "2026-09-13")
        self.assertEqual(reviewed[0]["day"], -5)
        self.assertEqual(reviewed[0]["date"], "2026-09-17")
        report = Document(io.BytesIO(fm084.build_weight_section("GLP2026-041", "FM.084.pdf", reviewed)))
        headers = [c.text for c in report.tables[0].rows[0].cells]
        self.assertEqual(headers, ["Animal", "Day -5\n2026-09-17", "Day 0\n2026-09-22", "Day 3\n2026-09-25"])

    def test_docx_xml_has_zero_track_changes_and_second_study_has_zero_pilot_carryover(self):
        from datetime import date, datetime
        from types import SimpleNamespace as NS
        import xml.etree.ElementTree as ET
        import zipfile
        from app.services import raw_forms

        # 1) Wrong-tab PDF selection rejection
        with self.assertRaisesRegex(ValueError, "FM083"):
            raw_forms.validate_raw_form_selection("ANIMAL_ORIGIN", "FM.083.pdf", b"%PDF-1.4")
        with self.assertRaisesRegex(ValueError, "FM083"):
            raw_forms.validate_raw_form_selection("FM090", "FM.083.pdf", b"%PDF-1.4")
        with self.assertRaisesRegex(ValueError, "FM090"):
            raw_forms.validate_raw_form_selection("FM084", "FM.090.pdf", b"%PDF-1.4")

        # 2) Second study with distinct values and no raw forms -> zero pilot carryover
        sd2 = NS(id=99, full_name="Dr. Emre KAYA", phone="+90 555 111 22 33", email="emre.kaya@nano-lab.test")
        qa2 = NS(id=98, full_name="Zeynep DEMİR")
        study2 = NS(
            id=77,
            study_code="GLP2026-099",
            test_item_name="Titanium Bone Screw",
            sponsor_name="OrthoMed Cihaz A.Ş.",
            sponsor_contact="iletisim@orthomed.test",
            test_item_batch="TBS-2026-09",
            manufacture_date="15.01.2026",
            expiry_date="15.01.2031",
            test_item_storage_condition="Room temperature",
            physical_state="Solid",
            sterility="Sterile",
            extraction_ratio="3 cm²/mL",
            animal_birth_date=None,
            animal_count=3,
            acclimatization_start_date=date(2026, 10, 1),
            target_start_date=date(2026, 10, 1),
            target_end_date=date(2026, 10, 9),
            protocol_approved_at=datetime(2026, 9, 30, 10, 0),
            actual_end_date=None,
            study_director_id=99,
            study_director=sd2,
            qa_officer=qa2,
            dossier_metadata={
                "sponsor_address": "Teknopark Bulvarı No:10 Pendik / İSTANBUL",
                "intended_use": "Orthopedic bone fixation",
                "monitoring_scientist_name": "Dr. Burak YILMAZ",
                "monitoring_scientist_email": "burak@orthomed.test",
                "monitoring_scientist_phone": "+90 544 999 88 77",
                "positive_control_study_code": "GLP2026-055",
                "positive_control_completion_date": "10 August 2026",
                "positive_control_mean_score": "3.95",
            },
        )

        class _EmptyQuery:
            def filter(self, *_a, **_k):
                return self
            def order_by(self, *_a, **_k):
                return self
            def all(self):
                return []
            def first(self):
                return None

        class _EmptySession:
            def query(self, _model):
                return _EmptyQuery()

        blob2 = fm084.build_draft_report(_EmptySession(), study2, "", [])

        # Verify inside DOCX XML that 330 rPrChange, 2 ins, del, trackRevisions, comments are 0
        with zipfile.ZipFile(io.BytesIO(blob2), "r") as zf:
            for name in zf.namelist():
                if name.endswith(".xml"):
                    root = ET.fromstring(zf.read(name))
                    for el in root.iter():
                        tag = el.tag.split("}")[-1]
                        self.assertNotIn(
                            tag,
                            {
                                "ins",
                                "del",
                                "rPrChange",
                                "pPrChange",
                                "sectPrChange",
                                "tblPrChange",
                                "trPrChange",
                                "tcPrChange",
                                "tblGridChange",
                                "trackRevisions",
                                "commentRangeStart",
                                "commentRangeEnd",
                                "commentReference",
                            },
                            f"Found residual revision/comment tag {tag} in {name}",
                        )

        doc2 = Document(io.BytesIO(blob2))
        all_p_text = "\n".join(p.text for p in doc2.paragraphs)
        all_t_text = "\n".join(c.text for t in doc2.tables for r in t.rows for c in r.cells)
        combined = all_p_text + "\n" + all_t_text

        # Second study values are present
        self.assertIn("GLP2026-099", combined)
        self.assertIn("Titanium Bone Screw", combined)
        self.assertIn("OrthoMed Cihaz A.Ş.", combined)
        self.assertIn("Teknopark Bulvarı No:10 Pendik / İSTANBUL", combined)
        self.assertIn("Orthopedic bone fixation", combined)
        self.assertIn("Dr. Emre KAYA", combined)
        self.assertIn("Dr. Burak YILMAZ", combined)
        self.assertIn("GLP2026-055", combined)
        self.assertIn("10 August 2026", combined)
        self.assertIn("3.95", combined)

        # Zero pilot / template study data leaked into second study
        for forbidden in (
            "GLP2026-041",
            "PRP Syringe",
            "T-LAB",
            "DUMLUPINAR",
            "GOKEVLER",
            "Ezgi Nur AKIN",
            "Selin CUMALI",
            "Selin BOLCAN",
            "Shivadasan ANOOP",
            "Pınar ERKEKOĞLU",
            "pinartox@gmail.com",
            "+90 532 515 14 00",
            "S0440724",
            "GLP2026-022",
            "19 June 2026",
            "4.18",
            "2026/30",
            "07.09.2026",
            "3576",
            "3680",
            "3791",
            "3824",
            "3926",
            "3935",
            "3976",
            "4021",
            "67.25",
            "11.20",
            "72 hr and 38 minutes",
            "17 hours",
            "30.10.2026",
        ):
            self.assertNotIn(forbidden, combined)

    def test_polar_2_apolar_0_and_reverse_and_missing_solvent_consistency(self):
        from datetime import date, datetime
        from types import SimpleNamespace
        from app.models.document import Document as DbDocument
        from app.services import raw_forms

        def _make_session_with_docs(docs_list):
            class _FakeQ:
                def __init__(self, items):
                    self._items = items
                def filter(self, *_a, **_k):
                    return self
                def order_by(self, *_a, **_k):
                    return self
                def all(self):
                    return self._items
                def first(self):
                    return self._items[0] if self._items else None

            class _FakeS:
                def query(self, model):
                    if model is DbDocument:
                        return _FakeQ(docs_list)
                    return _FakeQ([])
            return _FakeS()

        study = SimpleNamespace(
            id=701,
            study_code="GLP2026-701",
            title="Intracutaneous Reactivity Test of Sample X",
            test_item_name="Sample X",
            sponsor_name="Acme Medikal A.Ş.",
            sponsor_contact="info@acme.test",
            test_item_batch="LOT-701",
            manufacture_date="01.01.2026",
            expiry_date="01.01.2029",
            test_item_storage_condition="15 – 30°C",
            physical_state="Solid",
            sterility="Sterile",
            extraction_ratio="0.2 g/mL",
            animal_birth_date=None,
            animal_count=3,
            acclimatization_start_date=date(2026, 9, 17),
            target_start_date=date(2026, 9, 17),
            target_end_date=date(2026, 9, 25),
            protocol_approved_at=None,
            actual_end_date=None,
            study_director_id=10,
            study_director=SimpleNamespace(id=10, full_name="Ezgi Nur AKIN", email="ezgi@nanolab.test", phone="+90 500 000 00 00"),
            qa_officer=None,
            dossier_metadata={},
        )

        # Case 1: Polar = 2 (Does not meet criterion), Non-polar = 0 (Meets criterion), plus site-specific "2/0/0/0/0"
        fm180_rows_p2_np0 = []
        for idx, animal in enumerate(["01", "02", "03"]):
            for h_idx, h_lbl in enumerate(["24 hours", "48 hours", "72 hours"]):
                fm180_rows_p2_np0.append(
                    {
                        "id": idx * 3 + h_idx + 1,
                        "page": idx + 1,
                        "animal": animal,
                        "time_label": h_lbl,
                        "polar_extract_e": "2/2/2/2/2" if h_idx > 0 or animal != "01" else "2/0/0/0/0",
                        "polar_extract_o": "0/0/0/0/0",
                        "polar_control_e": "0/0/0/0/0",
                        "polar_control_o": "0/0/0/0/0",
                        "nonpolar_extract_e": "0/0/0/0/0",
                        "nonpolar_extract_o": "0/0/0/0/0",
                        "nonpolar_control_e": "0/0/0/0/0",
                        "nonpolar_control_o": "0/0/0/0/0",
                    }
                )
        fm177_doc_p2_np0 = SimpleNamespace(
            id=801,
            dossier_key="RAW-FM177:701",
            doc_category="RAW_FM177",
            original_filename="FM.177.pdf",
            status="VERIFIED",
            uploaded_at=datetime(2026, 9, 26, 10, 0),
            primary_study_code="GLP2026-701",
            study_codes=["GLP2026-701"],
            extracted_data={
                "summary": {
                    "animal_01": ["2", "0", "0", "0"],
                    "animal_02": ["2", "0", "0", "0"],
                    "animal_03": ["2", "0", "0", "0"],
                    "overall_mean": ["2", "0", "0", "0"],
                    "final_polar_score": "2",
                    "final_nonpolar_score": "0",
                    "polar_interpretation": "Does not meet criterion",
                    "nonpolar_interpretation": "Meets criterion",
                },
                "rows": [],
            },
        )
        fm180_doc_p2_np0 = SimpleNamespace(
            id=802,
            dossier_key="RAW-FM180:701",
            doc_category="RAW_FM180",
            original_filename="FM.180.pdf",
            status="VERIFIED",
            uploaded_at=datetime(2026, 9, 26, 10, 0),
            primary_study_code="GLP2026-701",
            study_codes=["GLP2026-701"],
            extracted_data={"summary": {"overall_mean": ["2", "0", "0", "0"]}, "rows": fm180_rows_p2_np0},
        )

        doc_p2_np0 = Document(
            io.BytesIO(
                fm084.build_draft_report(
                    _make_session_with_docs([fm177_doc_p2_np0, fm180_doc_p2_np0]),
                    study,
                    "",
                    [],
                )
            )
        )
        t31 = doc_p2_np0.tables[31]
        self.assertIn("= 2", t31.rows[5].cells[1].text.strip())
        self.assertEqual(t31.rows[7].cells[1].text.strip(), "Does not meet criterion")
        self.assertIn("= 0", t31.rows[5].cells[3].text.strip())
        self.assertEqual(t31.rows[7].cells[3].text.strip(), "Meets criterion")

        # Site-specific score preservation in Table 19 (Animal 01, 24 hours polar extract erythema = 2/0/0/0/0)
        t19 = doc_p2_np0.tables[19]
        self.assertEqual(t19.rows[2].cells[5].text.strip(), "2/0/0/0/0")

        # Unapproved state: SD scientific commentary and final classification MUST be TBD in Summary (196, 199, 203) and Section 14 (290, 294)
        for sd_p_idx in (196, 199, 203, 290, 294):
            self.assertEqual(doc_p2_np0.paragraphs[sd_p_idx].text.strip(), "TBD")

        # Numerical scores and criterion comparisons ARE populated from verified data
        for p_idx in (196, 199, 200, 202, 203, 285, 286, 290, 293, 294, 300, 301, 388):
            txt = doc_p2_np0.paragraphs[p_idx].text
            self.assertNotIn("meets the non-irritant criterion (≤ 1.0) for both polar and non-polar", txt)
            self.assertNotIn("for both the polar and non-polar extraction systems tested", txt)
        self.assertIn("Final Polar Score of 2", doc_p2_np0.paragraphs[200].text)
        self.assertIn("Final Non-polar Score of 0", doc_p2_np0.paragraphs[201].text)
        self.assertIn("did not meet the acceptance criterion", doc_p2_np0.paragraphs[202].text)
        self.assertIn("met the acceptance criterion (Meets criterion)", doc_p2_np0.paragraphs[202].text)
        self.assertIn("Final Polar Score was 2 (2 − 0 = 2)", doc_p2_np0.paragraphs[286].text)
        self.assertIn("Final Non-polar Score was 0 (0 − 0 = 0)", doc_p2_np0.paragraphs[287].text)
        self.assertIn("Final Polar Score of 2", doc_p2_np0.paragraphs[291].text)
        self.assertIn("Final Non-polar Score of 0", doc_p2_np0.paragraphs[292].text)
        self.assertIn("did not meet the acceptance criterion", doc_p2_np0.paragraphs[293].text)
        self.assertIn("= 2 − 0 = 2", doc_p2_np0.paragraphs[300].text)
        self.assertIn("= 0 − 0 = 0", doc_p2_np0.paragraphs[301].text)
        self.assertIn("did not meet the acceptance criterion (≤1.0) specified in ISO 10993-23", doc_p2_np0.paragraphs[302].text)
        self.assertIn("Final Polar Score (2) was >1.0 and therefore did not meet the acceptance criterion", doc_p2_np0.paragraphs[388].text)

        # Approved state: SD saves and approves commentary & conclusion for Polar 2 / Non-polar 0 fingerprint
        fp_p2_np0 = raw_forms.compute_study_data_fingerprints({"FM177": fm177_doc_p2_np0, "FM180": fm180_doc_p2_np0})["dermal_scores"]
        study.dossier_metadata = {
            "sd_workspace": {
                "fields": {
                    "sd_dermal_toxicological_interpretation": {
                        "value": "A Final Polar Score of 2 (>1.0) indicates an acute local inflammatory response for the polar test item extract, whereas a Final Non-polar Score of 0 (≤1.0) indicates no acute local irritation response for the non-polar test item extract.",
                        "basis": "FM.180/FM.177 SD review",
                        "approved_fingerprint": fp_p2_np0,
                        "status": "APPROVED",
                    },
                    "sd_conclusion_verification": {
                        "value": "Under the described experimental conditions, the polar extract of the test item produced an intracutaneous irritation response (Final Polar Score: 2, Does not meet criterion ≤1.0), whereas the non-polar extract did not produce an intracutaneous irritation response (Final Non-polar Score: 0, Meets criterion ≤1.0) in New Zealand White rabbits. Accordingly, under the conditions of this study, the polar extraction system did not meet the ISO 10993-23 acceptance criterion (Does not meet criterion), whereas the non-polar extraction system met the criterion (Meets criterion) and was considered non-irritant.",
                        "basis": "FM.180/FM.177 SD conclusion review",
                        "approved_fingerprint": fp_p2_np0,
                        "status": "APPROVED",
                    },
                }
            }
        }
        doc_approved = Document(
            io.BytesIO(
                fm084.build_draft_report(
                    _make_session_with_docs([fm177_doc_p2_np0, fm180_doc_p2_np0]),
                    study,
                    "",
                    [],
                )
            )
        )
        self.assertIn("A Final Polar Score of 2 (>1.0) indicates an acute local inflammatory response", doc_approved.paragraphs[196].text)
        self.assertIn("polar extract of the test item produced an intracutaneous irritation response", doc_approved.paragraphs[199].text)
        self.assertIn("Accordingly, under the conditions of this study, the polar extraction system did not meet", doc_approved.paragraphs[203].text)
        self.assertIn("polar extract of the test item produced an intracutaneous irritation response", doc_approved.paragraphs[290].text)
        self.assertIn("Accordingly, under the conditions of this study, the polar extraction system did not meet", doc_approved.paragraphs[294].text)

        # Case 2: Reversed scores (Polar = 0 -> Meets criterion, Non-polar = 2 -> Does not meet criterion)
        calc_rev = raw_forms.compute_skin_scores_summary(
            [],
            {
                "animal_01": ["0", "0", "2", "0"],
                "animal_02": ["0", "0", "2", "0"],
                "animal_03": ["0", "0", "2", "0"],
                "overall_mean": ["0", "0", "2", "0"],
                "final_polar_score": "0",
                "final_nonpolar_score": "2",
            },
        )
        self.assertEqual(calc_rev["final_polar_score"], "0")
        self.assertEqual(calc_rev["polar_interpretation"], "Meets criterion")
        self.assertEqual(calc_rev["final_nonpolar_score"], "2")
        self.assertEqual(calc_rev["nonpolar_interpretation"], "Does not meet criterion")

        # Case 3: Missing observation is NOT counted as zero ("2/0/-/0/0") and single missing solvent stays TBD
        self.assertIsNone(raw_forms._site_cell_sum("2/0/-/0/0"))
        calc_missing = raw_forms.compute_skin_scores_summary(
            [],
            {
                "animal_01": ["0", "0", "TBD", "TBD"],
                "animal_02": ["0", "0", "TBD", "TBD"],
                "animal_03": ["0", "0", "TBD", "TBD"],
                "overall_mean": ["0", "0", "TBD", "TBD"],
                "final_polar_score": "0",
                "final_nonpolar_score": "TBD",
            },
        )
        self.assertEqual(calc_missing["final_polar_score"], "0")
        self.assertEqual(calc_missing["polar_interpretation"], "Meets criterion")
        self.assertEqual(calc_missing["final_nonpolar_score"], "TBD")
        self.assertEqual(calc_missing["nonpolar_interpretation"], "TBD")

    def test_sd_workspace_role_auth_and_score_change_invalidates_approval(self):
        from types import SimpleNamespace
        from fastapi import HTTPException
        from app.api.v1.endpoints.fm084 import INTRACUTANEOUS_CODE, SdFieldEntryInput, SdWorkspaceInput, save_study_sd_workspace
        from app.models.study import Study
        from app.models.user import UserRole
        from app.services import raw_forms

        study = SimpleNamespace(
            id=702,
            study_code="GLP2026-702",
            template_code=INTRACUTANEOUS_CODE,
            study_director_id=10,
            dossier_metadata={},
        )

        class _FakeQ:
            def filter(self, *_a, **_k):
                return self
            def order_by(self, *_a, **_k):
                return self
            def first(self):
                return study
            def all(self):
                return []

        class _FakeDB:
            def get(self, model, _pk):
                return study if model is Study else None
            def query(self, model):
                if model is Study:
                    return _FakeQ()
                return SimpleNamespace(filter=lambda *_a, **_k: SimpleNamespace(order_by=lambda *_a, **_k: SimpleNamespace(all=lambda: [], first=lambda: None)))

        qa_user = SimpleNamespace(id=20, username="selin", role=UserRole.QA, full_name="Selin BOLCAN")
        tech_user = SimpleNamespace(id=30, username="tech", role=UserRole.TECHNICIAN, full_name="Teknisyen")
        other_sd = SimpleNamespace(id=11, username="other_sd", role=UserRole.STUDY_DIRECTOR, full_name="Başka SD")

        payload = SdWorkspaceInput(entries=[SdFieldEntryInput(field_key="intended_use_en", value="PRP procedure", basis="Plan 5.1")])
        # Unauthorized users rejected with 403
        for u in (qa_user, tech_user, other_sd):
            with self.assertRaises(HTTPException) as ctx:
                save_study_sd_workspace(study_id=702, payload=payload, db=_FakeDB(), user=u)
            self.assertEqual(ctx.exception.status_code, 403)

        # Fingerprint invalidation when dermal scores change
        doc_fm177 = SimpleNamespace(
            extracted_data={
                "summary": {
                    "animal_01": ["0", "0", "0", "0"],
                    "animal_02": ["0", "0", "0", "0"],
                    "animal_03": ["0", "0", "0", "0"],
                    "overall_mean": ["0", "0", "0", "0"],
                    "final_polar_score": "0",
                    "final_nonpolar_score": "0",
                }
            }
        )
        fp_initial = raw_forms.compute_study_data_fingerprints({"FM177": doc_fm177})["dermal_scores"]
        study.dossier_metadata = {
            "sd_workspace": {
                "fields": {
                    "sd_dermal_toxicological_interpretation": {
                        "value": "Approved commentary for 0/0 scores.",
                        "basis": "FM.177 0/0 scores",
                        "study_code": "GLP2026-702",
                        "saved_by_name": "Ezgi Nur AKIN",
                        "saved_by_role": "STUDY_DIRECTOR",
                        "saved_at": "2026-11-19T08:00:00Z",
                        "approved_fingerprint": fp_initial,
                        "status": "APPROVED",
                        "history": [],
                    }
                }
            }
        }
        # Matching fingerprint -> returns approved value
        self.assertEqual(
            raw_forms.get_active_sd_field_value(study, "sd_dermal_toxicological_interpretation", fp_initial),
            "Approved commentary for 0/0 scores.",
        )
        # Scores change to Polar = 2 -> fingerprint changes -> get_active_sd_field_value returns TBD (reopened for review)
        doc_fm177_changed = SimpleNamespace(
            extracted_data={
                "summary": {
                    "animal_01": ["2", "0", "0", "0"],
                    "animal_02": ["2", "0", "0", "0"],
                    "animal_03": ["2", "0", "0", "0"],
                    "overall_mean": ["2", "0", "0", "0"],
                    "final_polar_score": "2",
                    "final_nonpolar_score": "0",
                }
            }
        )
        fp_changed = raw_forms.compute_study_data_fingerprints({"FM177": doc_fm177_changed})["dermal_scores"]
        self.assertNotEqual(fp_initial, fp_changed)
        self.assertEqual(
            raw_forms.get_active_sd_field_value(study, "sd_dermal_toxicological_interpretation", fp_changed),
            "TBD",
        )

    def test_figure_1_and_appendices_and_fm225_and_slight_removal(self):
        from datetime import date, datetime
        from types import SimpleNamespace
        from app.models.document import Document as DbDocument

        class _FakeQ:
            def __init__(self, items):
                self._items = items
            def filter(self, *_a, **_k):
                return self
            def order_by(self, *_a, **_k):
                return self
            def all(self):
                return self._items
            def first(self):
                return self._items[0] if self._items else None

        fm225_doc = SimpleNamespace(
            id=901,
            dossier_key="RAW-FM225:703",
            doc_category="RAW_FM225",
            original_filename="FM.225.pdf",
            status="VERIFIED",
            uploaded_at=datetime(2026, 9, 26, 10, 0),
            primary_study_code="GLP2026-703",
            study_codes=["GLP2026-703"],
            extracted_data={
                "summary": {
                    "surface_area_cm2": "67.25",
                    "extract_volume_ml": "11.20",
                    "control_volume_ml": "11.20",
                    "start_date": "18.09.2026",
                    "start_time": "09:41",
                    "end_date": "21.09.2026",
                    "end_time": "10:19",
                    "actual_duration_en": "72 hr and 38 minutes",
                    "nonpolar_control_condition_tr": "Sarı, şeffaf, sıvı",
                    "nonpolar_extract_condition_tr": "Sarı renkli, şeffaf, sıvı",
                    "polar_control_condition_tr": "Berrak, şeffaf, sıvı, partikülsüz",
                    "polar_extract_condition_tr": "Berrak, sıvı, partikülsüz",
                },
                "rows": [],
            },
        )

        class _FakeS:
            def query(self, model):
                if model is DbDocument:
                    return _FakeQ([fm225_doc])
                return _FakeQ([])

        study = SimpleNamespace(
            id=703,
            study_code="GLP2026-703",
            title="Intracutaneous Reactivity Test of PRP Syringe Extract",
            test_item_name="PRP Syringe",
            sponsor_name="T-LAB",
            sponsor_contact="info@tlab.test",
            test_item_batch="S0440724",
            manufacture_date="07.2024",
            expiry_date="07.2029",
            test_item_storage_condition="15 – 30°C",
            physical_state="Solid",
            sterility="Sterile",
            extraction_ratio="6 cm²/mL",
            animal_birth_date=None,
            animal_count=3,
            acclimatization_start_date=date(2026, 9, 17),
            target_start_date=date(2026, 9, 17),
            target_end_date=date(2026, 9, 25),
            protocol_approved_at=None,
            actual_end_date=None,
            study_director_id=10,
            study_director=SimpleNamespace(id=10, full_name="Ezgi Nur AKIN", email="ezgi@nanolab.test", phone="+90 500 000 00 00"),
            qa_officer=None,
            dossier_metadata={},
        )
        bw_rows = [
            {"animal": "01", "day": -5, "date": "2026-09-17", "include": True, "reviewed_weight_g": "3680"},
            {"animal": "01", "day": 0, "date": "2026-09-22", "include": True, "reviewed_weight_g": "3824"},
            {"animal": "01", "day": 3, "date": "2026-09-25", "include": True, "reviewed_weight_g": "3935"},
            {"animal": "02", "day": -5, "date": "2026-09-17", "include": True, "reviewed_weight_g": "3791"},
            {"animal": "02", "day": 0, "date": "2026-09-22", "include": True, "reviewed_weight_g": "3926"},
            {"animal": "02", "day": 3, "date": "2026-09-25", "include": True, "reviewed_weight_g": "4021"},
            {"animal": "03", "day": -5, "date": "2026-09-17", "include": True, "reviewed_weight_g": "3576"},
            {"animal": "03", "day": 0, "date": "2026-09-22", "include": True, "reviewed_weight_g": "3576"},
            {"animal": "03", "day": 3, "date": "2026-09-25", "include": True, "reviewed_weight_g": "3976"},
        ]

        blob = fm084.build_draft_report(_FakeS(), study, "FM.084.pdf", bw_rows)
        doc = Document(io.BytesIO(blob))

        # 1. Figure-1 drawing present in Table 13 R[0] C[0] and legend in R[1] C[0]
        t13_xml = doc.tables[13].rows[0].cells[0]._tc.xml
        self.assertIn("<w:drawing", t13_xml)
        self.assertIn("Figure-1: Arrangement of Injection Sites", doc.tables[13].rows[1].cells[0].text)

        # 2. Appendices not confirmed -> no water/feed analysis result or "attached" in Table 11 R[8], and no drawing in P[413..420]
        t11_r8_text = doc.tables[11].rows[8].cells[1].text.strip()
        self.assertEqual(t11_r8_text, "Note: TBD")
        self.assertNotIn("routinely analyzed", t11_r8_text)
        self.assertNotIn("attached", t11_r8_text)
        for p_idx in range(413, 421):
            self.assertNotIn("<w:drawing", doc.paragraphs[p_idx]._p.xml)

        # 2b. Section 18 Deviations is TBD until confirmed
        self.assertEqual(doc.paragraphs[314].text.strip(), "TBD")
        self.assertNotIn("No deviations were observed", doc.paragraphs[314].text)

        # 3. FM.225 4-row appearance distinct and free of "viscous"
        t12 = doc.tables[12]
        self.assertEqual(t12.rows[1].cells[6].text.strip(), "Yellow, transparent liquid*")
        self.assertEqual(t12.rows[2].cells[6].text.strip(), "Yellow-colored, transparent liquid*")
        self.assertEqual(t12.rows[3].cells[6].text.strip(), "Clear, transparent liquid; no particulates*")
        self.assertEqual(t12.rows[4].cells[6].text.strip(), "Clear liquid; no particulates*")
        for r_idx in range(1, 5):
            self.assertNotIn("viscous", t12.rows[r_idx].cells[6].text.lower())

        # 4. Unverified "24 minutes" removed from P[241]
        self.assertNotIn("24 minutes", doc.paragraphs[241].text)

        # 5. "slight" removed from FM.084 body weight sentences
        self.assertNotIn("slight", doc.paragraphs[193].text.lower())
        self.assertNotIn("slight", doc.paragraphs[282].text.lower())
        self.assertIn("All rabbits showed an increase in body weight from Day 0 to Day 3", doc.paragraphs[193].text)


