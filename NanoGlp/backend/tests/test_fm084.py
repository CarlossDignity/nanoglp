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
