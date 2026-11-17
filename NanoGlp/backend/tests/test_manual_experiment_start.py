"""Operational planning requires a chosen experiment start and an identified SD."""
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import date

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_manual_start_")
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(_TMP.name) / "manual_start.db")
os.environ["UPLOAD_DIR"] = str(Path(_TMP.name) / "uploads")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document as WordDocument
from fastapi.testclient import TestClient
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.sample import SampleRecord
from app.models.study import Study
from app.models.study_step import StudyStep
from app.models.test_restriction import TestRestriction
from app.seed import reset_schema, seed_personnel
from app.services import sample_service as ss
from app.services.study_plan_docx import generate_study_plan_docx
from app.utils.security import get_current_user

START = date(2029, 1, 6)  # Saturday: never silently replace the selected date.


class ManualExperimentStartTests(unittest.TestCase):
    def setUp(self):
        reset_schema()
        self.db = SessionLocal()
        self.people = {u.username: u for u in seed_personnel(self.db)}
        self.user = self.people["emine"]
        self.user.allowed_menus = ["samples", "planning"]
        app.dependency_overrides[get_current_user] = lambda: self.user
        self.client = TestClient(app, raise_server_exceptions=False)
        self.sample = SampleRecord(
            study_code="MANUAL-PILOT", test_item_name="Pilot item",
            template_code="ISO_10993_23_IC", stored_status="PLANNED",
            study_director_name=self.people["ezgi"].full_name,
            planned_start=date(2028, 12, 4),
        )
        self.db.add(self.sample)
        self.db.commit()

    def tearDown(self):
        self.client.close()
        app.dependency_overrides.pop(get_current_user, None)
        self.db.close()

    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def snapshot(self):
        with SessionLocal() as session:
            return {t.name: [dict(row) for row in session.execute(
                t.select().order_by(*t.primary_key.columns)).mappings()]
                for t in Base.metadata.sorted_tables}

    def test_missing_start_rejected_without_using_excel_or_today(self):
        before = self.snapshot()
        response = self.client.post(f"/api/v1/samples/{self.sample.id}/plan", json={})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.snapshot(), before)

    def test_service_requires_explicit_start_before_creating_study(self):
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "başlangıç"):
            ss.plan_sample(self.db, self.sample, self.user)
        self.assertEqual(self.snapshot(), before)

    def test_word_download_cannot_create_a_study_for_a_planner(self):
        before = self.snapshot()
        response = self.client.get(f"/api/v1/samples/{self.sample.id}/study-plan-docx")
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.snapshot(), before)

    def test_unselected_or_unknown_director_does_not_choose_first_user(self):
        for name in (None, "Unknown appointed director"):
            with self.subTest(name=name):
                self.sample.study_director_name = name
                self.db.commit()
                before = self.snapshot()
                with self.assertRaisesRegex(ValueError, "Yöneticisi"):
                    ss.plan_sample(self.db, self.sample, self.user, start_date=START)
                self.assertEqual(self.snapshot(), before)

    def test_selected_date_is_preserved_and_finish_is_computed(self):
        response = self.client.post(f"/api/v1/samples/{self.sample.id}/plan",
                                    json={"start_date": START.isoformat()})
        self.assertEqual(response.status_code, 200, response.text)
        study = self.db.query(Study).filter_by(study_code=self.sample.study_code).one()
        self.assertEqual(study.acclimatization_start_date, START)
        self.assertEqual(study.study_director_id, self.people["ezgi"].id)
        self.assertGreater(study.target_end_date, START)
        steps = self.db.query(StudyStep).filter_by(study_id=study.id).all()
        self.assertTrue(steps)
        self.assertTrue(all(s.actual_start is None and s.actual_end is None
                            and s.actual_reference_time is None for s in steps))

    def restriction(self):
        self.db.add(TestRestriction(template_code="ISO_10993_23_IC",
            test_name="Pilot restriction", reason="Unavailable facility",
            restricted_from=START, restricted_until=date(2029, 1, 10), is_active=True))
        self.db.commit()

    def test_restricted_sample_start_rejected_without_partial_study(self):
        self.restriction()
        before = self.snapshot()
        response = self.client.post(f"/api/v1/samples/{self.sample.id}/plan",
                                    json={"start_date": START.isoformat()})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn("2029-01-11", response.json()["detail"])
        self.assertEqual(self.snapshot(), before)

    def test_restricted_planning_start_rejected_before_create_commit(self):
        self.restriction()
        before = self.snapshot()
        response = self.client.post("/api/v1/planning/schedule-study", json={
            "study_code": "MANUAL-NEW", "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": START.isoformat(),
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.snapshot(), before)

    def test_new_planning_study_requires_an_explicit_director(self):
        before = self.snapshot()
        response = self.client.post("/api/v1/planning/schedule-study", json={
            "study_code": "MANUAL-NEW", "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": START.isoformat(),
        })
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.snapshot(), before)

    def test_bulk_endpoint_cannot_bypass_manual_date_selection(self):
        before = self.snapshot()
        response = self.client.post("/api/v1/samples/auto-schedule-all")
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.snapshot(), before)

    def test_experiment_start_does_not_invent_formal_initiation(self):
        ss.plan_sample(self.db, self.sample, self.user, start_date=START)
        study = self.db.query(Study).filter_by(study_code=self.sample.study_code).one()
        word = WordDocument(io.BytesIO(generate_study_plan_docx(self.db, study)))
        values = {row.cells[0].text.strip(): row.cells[2].text.strip()
                  for table in word.tables for row in table.rows if len(row.cells) >= 3}
        self.assertEqual(values["Experiment Start Date"], "06.01.2029")
        self.assertEqual(values["Study Initiation Date"], "TBD")

