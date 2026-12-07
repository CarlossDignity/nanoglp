import atexit
import io
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from docx import Document

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_uat_r2_")
os.environ["DATABASE_URL"] = f"sqlite:///{TMP.name}/test.db"
os.environ["UPLOAD_DIR"] = f"{TMP.name}/uploads"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal, engine
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.user import User
from app.seed import DEFAULT_PASSWORD, reset_schema, seed_personnel
from app.services.fm084 import build_draft_report
from app.services.scheduling_engine import preview_study_schedule, schedule_new_study
from app.services.study_plan_docx import generate_study_plan_docx
from app.utils.security import get_password_hash

atexit.register(engine.dispose)


def _all_docx_text(doc: Document) -> str:
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


class UatRound2RegressionTests(unittest.TestCase):
    def setUp(self):
        reset_schema()
        self.db = SessionLocal()
        self.addCleanup(self.db.close)
        self.people = {u.username: u for u in seed_personnel(self.db)}
        hashed = get_password_hash(DEFAULT_PASSWORD)
        for uname, fname, role in (
            ("vet_r2", "Vet R2", "VET"),
            ("planner_r2", "Planner R2", "PLAN_PREPARER"),
        ):
            u = User(
                username=uname,
                full_name=fname,
                role=role,
                max_daily_hours=9,
                qualifications=[],
                hashed_password=hashed,
                is_active=True,
            )
            self.db.add(u)
            self.people[uname] = u
        self.db.commit()

    def test_hydrogel_vs_catheter_word_isolation_solvents_and_no_duplicate_storage(self):
        sd = self.people["ezgi"]

        s_gel = SampleRecord(
            study_code="GLP2026-GEL1",
            sponsor_name="Anatolia BioMed A.S.",
            test_item_name="Steril Hidrojel Yara Ortusu 50mL",
            lot_no="LOT-GEL-2026",
            manufacture_date="01.06.2026",
            expiry_date="01.06.2029",
            storage_condition="2-8 C",
            extraction_polar=True,
            extraction_polar_solvent="0.9% NaCl",
            extraction_non_polar=True,
            extraction_non_polar_solvent="Cottonseed Oil",
            planned_start=date(2026, 11, 25),
        )
        st_gel = Study(
            study_code="GLP2026-GEL1",
            title="Hydrogel IC",
            sponsor_name="Anatolia BioMed A.S.",
            test_item_name="Steril Hidrojel Yara Ortusu 50mL",
            test_item_batch="LOT-GEL-2026",
            manufacture_date="01.06.2026",
            expiry_date="01.06.2029",
            test_item_storage_condition="2-8 C",
            extraction_polar=True,
            extraction_polar_solvent="0.9% NaCl",
            extraction_non_polar=True,
            extraction_non_polar_solvent="Cottonseed Oil",
            study_director_id=sd.id,
            status=StudyStatus.DRAFT,
            template_code="ISO_10993_23_IC",
        )

        s_cath = SampleRecord(
            study_code="GLP2026-CATH2",
            sponsor_name="Marmara MedTech Ltd.",
            test_item_name="Silikon Uriner Kateter 16Fr",
            lot_no="LOT-CATH-2026",
            manufacture_date="05.07.2026",
            expiry_date="05.07.2029",
            storage_condition="15-25 C",
            extraction_polar=True,
            extraction_polar_solvent="0.9% NaCl",
            extraction_non_polar=True,
            extraction_non_polar_solvent="Sesame Oil",
            planned_start=date(2026, 12, 16),
        )
        st_cath = Study(
            study_code="GLP2026-CATH2",
            title="Catheter IC",
            sponsor_name="Marmara MedTech Ltd.",
            test_item_name="Silikon Uriner Kateter 16Fr",
            test_item_batch="LOT-CATH-2026",
            manufacture_date="05.07.2026",
            expiry_date="05.07.2029",
            test_item_storage_condition="15-25 C",
            extraction_polar=True,
            extraction_polar_solvent="0.9% NaCl",
            extraction_non_polar=True,
            extraction_non_polar_solvent="Sesame Oil",
            study_director_id=sd.id,
            status=StudyStatus.DRAFT,
            template_code="ISO_10993_23_IC",
        )

        st_empty = Study(
            study_code="GLP2026-EMPTY3",
            title="Empty Solvents",
            test_item_name="Unknown Device",
            study_director_id=sd.id,
            status=StudyStatus.DRAFT,
            template_code="ISO_10993_23_IC",
        )

        self.db.add_all([s_gel, st_gel, s_cath, st_cath, st_empty])
        self.db.commit()

        gel_plan = Document(io.BytesIO(generate_study_plan_docx(self.db, st_gel)))
        cath_plan = Document(io.BytesIO(generate_study_plan_docx(self.db, st_cath)))
        empty_plan = Document(io.BytesIO(generate_study_plan_docx(self.db, st_empty)))

        for doc in (gel_plan, cath_plan, empty_plan):
            full = _all_docx_text(doc)
            # DEF-04: no template syringe carryover
            for forbidden in ("67,25 cm", "Luer lock", "46,75 cm", "14,83 cm"):
                self.assertNotIn(forbidden, full)
            # DEF-04: Table 2 must contain exactly one Storage condition row
            item_tbl = next(t for t in doc.tables if any("Name of the test item" in r.cells[0].text for r in t.rows))
            storage_rows = [r for r in item_tbl.rows if "Storage condition" in r.cells[0].text]
            self.assertEqual(len(storage_rows), 1, f"Expected 1 Storage condition row, got {len(storage_rows)}")

        gel_plan_txt = _all_docx_text(gel_plan)
        cath_plan_txt = _all_docx_text(cath_plan)
        empty_plan_txt = _all_docx_text(empty_plan)

        self.assertIn("Cottonseed Oil", gel_plan_txt)
        self.assertNotIn("Sesame Oil", gel_plan_txt)
        self.assertNotIn("Silikon Uriner Kateter", gel_plan_txt)

        self.assertIn("Sesame Oil", cath_plan_txt)
        self.assertNotIn("cottonseed oil", cath_plan_txt.lower())
        self.assertNotIn("Steril Hidrojel", cath_plan_txt)

        self.assertNotIn("cottonseed oil", empty_plan_txt.lower())
        self.assertNotIn("normal saline", empty_plan_txt.lower().replace("evans blue in normal saline", ""))

        # Draft reports for Gel vs Catheter vs Empty
        gel_rep = Document(io.BytesIO(build_draft_report(self.db, st_gel)))
        cath_rep = Document(io.BytesIO(build_draft_report(self.db, st_cath)))
        empty_rep = Document(io.BytesIO(build_draft_report(self.db, st_empty)))

        gel_rep_txt = _all_docx_text(gel_rep)
        cath_rep_txt = _all_docx_text(cath_rep)
        empty_rep_txt = _all_docx_text(empty_rep)

        self.assertIn("Cottonseed Oil", gel_rep_txt)
        self.assertNotIn("Sesame Oil", gel_rep_txt)
        self.assertIn("Sesame Oil", cath_rep_txt)
        self.assertNotIn("cottonseed oil", cath_rep_txt.lower())
        self.assertNotIn("cottonseed oil", empty_rep_txt.lower())

    def test_preview_and_save_assign_identical_personnel_and_no_false_missing_start_date(self):
        sd = self.people["ezgi"]
        sr = SampleRecord(
            study_code="GLP2026-PREV1",
            sponsor_name="Preview Sponsor",
            test_item_name="Preview Gel",
            extraction_polar=True,
            extraction_polar_solvent="0.9% NaCl",
            extraction_non_polar=True,
            extraction_non_polar_solvent="Cottonseed Oil",
            planned_start=date(2026, 12, 14),  # Monday -> triggers weekend warning on Day 6 (Sun)
        )
        st = Study(
            study_code="GLP2026-PREV1",
            title="Preview Consistency",
            test_item_name="Preview Gel",
            study_director_id=sd.id,
            status=StudyStatus.DRAFT,
            template_code="ISO_10993_23_IC",
            extraction_polar=True,
            extraction_polar_solvent="0.9% NaCl",
            extraction_non_polar=True,
            extraction_non_polar_solvent="Cottonseed Oil",
        )
        self.db.add_all([sr, st])
        self.db.commit()

        # First schedule on Wed 2026-12-16
        saved1 = schedule_new_study(self.db, st.id, date(2026, 12, 16))
        # Now preview the SAME existing study for Monday 2026-12-14, then save it
        prev = preview_study_schedule(
            self.db,
            acclimatization_start_date=date(2026, 12, 14),
            template_code="ISO_10993_23_IC",
            study_id=st.id,
            study_code=st.study_code,
            study_director_id=sd.id,
        )
        saved2 = schedule_new_study(self.db, st.id, date(2026, 12, 14))

        prev_assignees = [
            (s["study_day"], sorted(s.get("assignee_names", [])))
            for s in prev["steps"]
        ]
        saved_assignees = [
            (s["study_day"], sorted(a["full_name"] for a in s.get("assignees", [])))
            for s in saved2["steps"]
        ]
        self.assertEqual(prev_assignees, saved_assignees, "Preview and Save must assign identical personnel")

        # DEF-06b: Entered start date must NEVER be flagged as MISSING_START_DATE
        self.assertTrue(len(saved2["conflicts"]) >= 1, "Monday start should trigger Sunday weekend warning")
        for c in saved2["conflicts"]:
            self.assertNotIn("MISSING_START_DATE", c.get("missing_info_codes") or [])
            self.assertNotIn("Başlangıç Tarihi Eksik", c.get("missing_info_badges") or [])


if __name__ == "__main__":
    unittest.main()
