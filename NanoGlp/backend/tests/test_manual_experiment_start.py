"""Operational planning requires a chosen experiment start and an identified SD."""
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import date, timedelta

_TMP = tempfile.TemporaryDirectory(prefix="nanoglp_manual_start_")
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(_TMP.name) / "manual_start.db")
os.environ["UPLOAD_DIR"] = str(Path(_TMP.name) / "uploads")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document as WordDocument
from fastapi.testclient import TestClient
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models.sample import SampleRecord
from app.models.user import User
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
        self.planner = User(username="planner_fixture", full_name="Plan fixture", role="PLAN_PREPARER")
        self.db.add_all([self.planner, User(username="vet_fixture", full_name="Vet fixture", role="VET")])
        self.db.commit()
        self.user = self.planner
        self.user.allowed_menus = ["samples", "planning"]
        self.user.screen_permissions = {"samples": "WRITE", "planning": "WRITE"}
        self.user.custom_capability_permissions = {"studies.report_export": "ALLOW"}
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

    def test_missing_start_rejected_without_using_saved_or_current_date(self):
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
        self.assertEqual(study.target_end_date, START + timedelta(days=8))
        self.db.refresh(self.sample)
        self.assertEqual(self.sample.planned_end, study.target_end_date)
        self.assertIsNone(self.sample.experiment_end_date)
        steps = (self.db.query(StudyStep).filter_by(study_id=study.id)
                 .order_by(StudyStep.step_order).all())
        self.assertEqual([s.planned_start.date() for s in steps], [
            START + timedelta(days=day) for day in (0, 2, 5, 6, 7, 8)
        ])
        self.assertEqual(steps[3].planned_start - steps[2].planned_start, timedelta(hours=25))
        self.assertEqual([s.planned_start - steps[3].planned_start for s in steps[4:]],
                         [timedelta(hours=24), timedelta(hours=48)])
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
            "sample_id": self.sample.id, "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": START.isoformat(),
            "study_director_id": self.people["ezgi"].id,
        })
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.snapshot(), before)

    def test_new_planning_study_requires_an_explicit_director(self):
        before = self.snapshot()
        response = self.client.post("/api/v1/planning/schedule-study", json={
            "sample_id": self.sample.id, "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": START.isoformat(),
        })
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.snapshot(), before)

    def test_planning_cannot_create_or_approve_an_untracked_code(self):
        self.user = self.people["admin"]
        for auto_approve in (False, True):
            for identity in (
                {"study_code": "GLP2026-002"},
                {"sample_id": self.sample.id, "study_code": "GLP2026-002"},
                {"sample_id": 99999, "study_code": self.sample.study_code},
                {"study_id": 99999, "sample_id": self.sample.id},
            ):
                with self.subTest(auto_approve=auto_approve, identity=identity):
                    before = self.snapshot()
                    response = self.client.post("/api/v1/planning/schedule-study", json={
                        **identity, "auto_approve": auto_approve,
                        "acclimatization_start_date": START.isoformat(),
                        "study_director_id": self.people["ezgi"].id,
                    })
                    self.assertIn(response.status_code, (404, 409), response.text)
                    self.assertEqual(self.snapshot(), before)

    def test_planning_reuses_the_tracking_record_and_protects_unlinked_drafts(self):
        self.user = self.people["admin"]
        payload = {"sample_id": self.sample.id, "acclimatization_start_date": START.isoformat(),
                   "study_director_id": self.people["ezgi"].id}
        scheduled = self.client.post("/api/v1/planning/schedule-study", json=payload)
        self.assertEqual(scheduled.status_code, 200, scheduled.text)
        study_id = scheduled.json()["study_id"]
        self.assertEqual(scheduled.json()["study_code"], self.sample.study_code)
        repeated = self.client.post("/api/v1/planning/schedule-study", json=payload)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(repeated.json()["study_id"], study_id)
        self.user.allowed_menus = ["samples", "planning"]
        self.user.screen_permissions = {"samples": "WRITE", "planning": "WRITE"}
        tracking = self.client.get(f"/api/v1/samples/{self.sample.id}")
        self.assertEqual(tracking.status_code, 200, tracking.text)
        self.assertEqual(tracking.json()["study"]["id"], study_id)
        self.assertEqual(self.db.query(Study).count(), 1)

        orphan = Study(study_code="OLD-ORPHAN", title="Historical", test_item_name="Fixture",
                       study_director_id=self.people["ezgi"].id)
        self.db.add(orphan)
        self.db.commit()
        before = self.snapshot()
        mismatched = self.client.post("/api/v1/planning/schedule-study", json={**payload, "study_id": orphan.id})
        self.assertEqual(mismatched.status_code, 409, mismatched.text)
        approval = self.client.post(f"/api/v1/planning/studies/{orphan.id}/approve")
        self.assertEqual(approval.status_code, 404, approval.text)
        self.assertEqual(self.snapshot(), before)

    def test_sales_intake_to_planner_draft_to_director_approval(self):
        from app.models.user import User
        sales = User(username="fixture_sales", full_name="Fixture Sales", role="SALES",
                     email="sales@example.test", hashed_password="fixture", is_active=True)
        sales.allowed_menus = ["samples"]
        sales.screen_permissions = {"samples": "WRITE"}
        self.db.add(sales)
        self.db.commit()
        self.user = sales
        intake = self.client.post("/api/v1/samples", json={})
        self.assertEqual(intake.status_code, 201, intake.text)
        sample_id = intake.json()["id"]
        request_code = intake.json()["request_code"]
        self.assertTrue(intake.json()["created_on"])
        self.assertIsNone(intake.json()["official_study_code"])

        url = f"/api/v1/samples/{sample_id}/study-code"
        self.assertEqual(self.client.put(url, json={"study_code": "TRACKED-INTAKE"}).status_code, 403)
        self.user = self.planner
        plan_data = {
            "sample_id": sample_id, "acclimatization_start_date": START.isoformat(),
            "study_director_id": self.people["ezgi"].id,
        }
        self.assertEqual(self.client.post("/api/v1/planning/preview-schedule", json=plan_data).status_code, 409)
        self.assertEqual(self.client.post("/api/v1/planning/schedule-study", json=plan_data).status_code, 409)
        self.assertEqual(self.client.get(f"/api/v1/samples/{sample_id}/study-plan-docx").status_code, 409)
        self.assertEqual(self.db.query(Study).count(), 0)

        manager = User(username="fixture_tby", full_name="Fixture TBY", role="GLPTOTLP")
        manager.allowed_menus = ["samples"]
        manager.screen_permissions = {"samples": "READ"}
        self.db.add(manager)
        self.db.commit()
        self.user = manager
        assigned = self.client.put(url, json={"study_code": "TRACKED-INTAKE"})
        self.assertEqual(assigned.status_code, 200, assigned.text)
        self.assertEqual(assigned.json()["request_code"], request_code)
        self.assertEqual(assigned.json()["official_study_code"], "TRACKED-INTAKE")
        s_in = self.db.get(SampleRecord, sample_id)
        wf_in = dict(s_in.workflow or {})
        wf_in["lab_rev02"] = {**dict(wf_in.get("lab_rev02") or {}), "enforced": True, "trm_acceptance": {"done": True}, "ethics": {"done": True}}
        s_in.workflow = wf_in
        self.db.commit()
        self.user = self.planner
        draft = self.client.post("/api/v1/planning/schedule-study", json=plan_data)
        self.assertEqual(draft.status_code, 200, draft.text)
        self.assertEqual(draft.json()["study_status"], "DRAFT")
        self.assertEqual(draft.json()["display_study_code"], "TRACKED-INTAKE")
        study_id = draft.json()["study_id"]
        docx = self.client.get(f"/api/v1/samples/{sample_id}/study-plan-docx")
        self.assertEqual(docx.status_code, 200, docx.text)
        self.assertIn("TRACKED-INTAKE", docx.headers["content-disposition"])
        self.user = self.people["ezgi"]
        self.user.screen_permissions = {"samples": "WRITE", "planning": "WRITE"}
        self.assertEqual(self.client.post(f"/api/v1/planning/studies/{study_id}/approve").status_code, 403)
        self.user = self.people["admin"]
        self.user.screen_permissions = {"samples": "WRITE", "planning": "WRITE"}
        approved = self.client.post(f"/api/v1/planning/studies/{study_id}/approve")
        self.assertEqual(approved.status_code, 200, approved.text)
        self.user = sales
        tracking = self.client.get(f"/api/v1/samples/{sample_id}")
        self.assertEqual(tracking.status_code, 200, tracking.text)
        self.assertEqual(tracking.json()["study"]["id"], study_id)
        self.assertEqual(tracking.json()["study"]["status"], "APPROVED")
        self.assertEqual(self.db.query(Study).count(), 1)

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

    def test_two_assignment_letters_preserve_both_director_candidates_and_require_selection(self):
        from app.models.document import Document
        from app.models.user import User, UserRole
        from app.services.document_parser import aggregate_dossier

        burcu = User(
            username="burcu", full_name="Burcu DİGER KULAK",
            role=UserRole.STUDY_DIRECTOR, is_active=True, hashed_password="x",
        )
        self.db.add(burcu)
        self.db.commit()
        self.people["burcu"] = burcu

        active_sds = [u for u in self.people.values() if u.role == UserRole.STUDY_DIRECTOR and u.is_active]
        doc1 = Document(
            original_filename="Atama_Ezgi.pdf", stored_filename="s1.pdf", content_type="application/pdf",
            size_bytes=100, sha256="1" * 64, dossier_key="DOSSIER-DUAL", dossier_label="Dual SD",
            doc_category="SD_ASSIGNMENT", primary_study_code="MANUAL-PILOT", study_codes=["MANUAL-PILOT"],
            status="PARSED", extracted_data={
                "doc_category": "SD_ASSIGNMENT", "primary_study_code": "MANUAL-PILOT",
                "study_codes": ["MANUAL-PILOT"], "study_director": "Ezgi Nur AKIN",
            },
        )
        doc2 = Document(
            original_filename="Atama_Burcu.pdf", stored_filename="s2.pdf", content_type="application/pdf",
            size_bytes=100, sha256="2" * 64, dossier_key="DOSSIER-DUAL", dossier_label="Dual SD",
            doc_category="SD_ASSIGNMENT", primary_study_code="MANUAL-PILOT", study_codes=["MANUAL-PILOT"],
            status="PARSED", extracted_data={
                "doc_category": "SD_ASSIGNMENT", "primary_study_code": "MANUAL-PILOT",
                "study_codes": ["MANUAL-PILOT"], "study_director": "Burcu DİGER KULAK",
            },
        )
        self.db.add_all([doc1, doc2])
        self.db.commit()

        summary = aggregate_dossier([doc1, doc2], active_sds=active_sds, dossier_key="DOSSIER-DUAL")
        sd_res = summary["sd_resolution"]
        self.assertEqual(sd_res["status"], "MULTIPLE_CANDIDATES")
        self.assertTrue(sd_res["requires_handover"])
        self.assertTrue(sd_res["requires_selection"])
        self.assertIsNone(sd_res["matched_sd_id"])
        self.assertIsNone(sd_res["suggested_sd_id"])
        self.assertEqual(
            [(c["document_sd_name"], c["source_filename"]) for c in sd_res["candidates"]],
            [("Ezgi Nur AKIN", "Atama_Ezgi.pdf"), ("Burcu DİGER KULAK", "Atama_Burcu.pdf")],
        )
        self.assertEqual(summary["fields"]["study_director"]["value"], "Ezgi Nur AKIN / Burcu DİGER KULAK")

        chosen_sd = self.people["burcu"]
        resp = self.client.post("/api/v1/planning/schedule-study", json={
            "study_code": self.sample.study_code,
            "template_code": "ISO_10993_23_IC",
            "acclimatization_start_date": START.isoformat(),
            "study_director_id": chosen_sd.id,
        })
        self.assertEqual(resp.status_code, 200, resp.text)
        self.db.expire_all()
        study = self.db.query(Study).filter_by(study_code=self.sample.study_code).one()
        sample = self.db.query(SampleRecord).filter_by(id=self.sample.id).one()
        self.assertEqual(study.study_director_id, chosen_sd.id)
        self.assertEqual(sample.study_director_name, chosen_sd.full_name)
