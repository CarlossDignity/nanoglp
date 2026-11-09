"""Excel refresh contract; every run owns a disposable SQLite database."""

import atexit
import copy
import io
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest.mock import patch
from pathlib import Path

TMP = tempfile.TemporaryDirectory(prefix="nanoglp_excel_")
os.environ["DATABASE_URL"] = f"sqlite:///{TMP.name}/test.db"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from openpyxl import Workbook
from app.database import SessionLocal, engine

atexit.register(engine.dispose)
from app.seed import reset_schema, seed_personnel
from app.models.sample import SampleRecord
from app.models.study import Study, StudyStatus
from app.models.study_step import StudyStep, StepStatus
from app.services import sample_service as ss


def workbook(code="GLP2026-901", lot="LOT-A", duplicate=False, blank=False):
    w = Workbook()
    s = w.active
    s.title = "GLP Medikal"
    values = {
        1: 1,
        2: "Intracutaneous Reactivity",
        3: "Item",
        4: "Ezgi Nur AKIN",
        5: "Company",
        8: code,
        13: "TI-SHARED",
        18: date(2026, 12, 7),
        25: "Planlanan",
        28: lot,
    }
    s.cell(7, 28, "Lot No")
    for c, v in values.items():
        s.cell(8, c, v)
    if blank:
        s.cell(8, 3).value = None
    if duplicate:
        for c, v in values.items():
            s.cell(9, c, v)
    b = io.BytesIO()
    w.save(b)
    return b.getvalue()


class ExcelUpdates(unittest.TestCase):
    def setUp(self):
        # Live indicators must not depend on the machine's calendar date.
        self.enterContext(patch("app.utils.facility_time.facility_now", return_value=datetime(2026, 11, 5, 12)))
        reset_schema()
        self.db = SessionLocal()
        self.user = seed_personnel(self.db)[1]

    def tearDown(self):
        self.db.close()

    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def load(self, data=None, **kw):
        return ss.import_study_status_workbook(
            self.db, data or workbook(), self.user, **kw
        )

    def test_repeat_preserves_steps_and_new_once(self):
        self.load()
        ids = [s.id for s in self.db.query(StudyStep)]
        r = self.load()
        self.assertEqual(r["updated"], 0)
        self.assertEqual(r["created"], 0)
        self.assertEqual(ids, [s.id for s in self.db.query(StudyStep)])

    def test_approved_actual_and_workflow_preserved(self):
        self.load()
        st = self.db.query(Study).one()
        s = self.db.query(SampleRecord).one()
        st.status = StudyStatus.APPROVED
        st.protocol_approved_at = datetime(2026, 11, 1)
        s.workflow = {
            "6": {"approvals": {"CY": {"by": "Real", "at": "2026-11-01T09:31:00"}}}
        }
        step = self.db.query(StudyStep).first()
        step.actual_start = datetime(2026, 11, 2, 9, 31)
        step.status = StepStatus.IN_PROGRESS
        self.db.commit()
        old = s.workflow.copy()
        sid = step.id
        r = self.load(workbook(lot="LOT-B"))
        self.assertEqual(st.status, StudyStatus.APPROVED)
        self.assertEqual(s.workflow["6"], old["6"])
        self.assertEqual(
            self.db.get(StudyStep, sid).actual_start, datetime(2026, 11, 2, 9, 31)
        )
        self.assertEqual(s.lot_no, "LOT-B")
        self.assertEqual(st.test_item_batch, "LOT-B")
        self.assertGreater(r["review_required"], 0)

    def test_duplicate_rejected_atomically(self):
        try:
            r = self.load(workbook(duplicate=True))
        except ValueError:
            pass
        else:
            self.assertTrue(r["errors"])
        self.assertEqual(self.db.query(SampleRecord).count(), 0)

    def test_blank_preserves_value(self):
        self.load(auto_schedule=False)
        r = self.load(workbook(blank=True), auto_schedule=False)
        self.assertEqual(self.db.query(SampleRecord).one().test_item_name, "Item")
        self.assertGreater(r["review_required"], 0)

    def test_marker_has_no_signature_or_time(self):
        wf = ss._build_workflow_from_markers(
            ["+"] * 11, None, None, None, None, None, None, None, None
        )
        for item in wf.values():
            self.assertNotIn("approvals", item)
            self.assertNotIn("done_by", item)
            self.assertNotIn("done_at", item)

    def test_failure_rolls_back_all(self):
        with patch.object(
            ss, "plan_sample", side_effect=RuntimeError("injected failure")
        ):
            with self.assertRaises(RuntimeError):
                self.load()
        self.assertEqual(self.db.query(SampleRecord).count(), 0)

    def test_same_ti_distinct_studies_missing_row_preserved(self):
        self.load(auto_schedule=False)
        self.load(workbook("GLP2026-902"), auto_schedule=False)
        self.assertEqual(self.db.query(SampleRecord).count(), 2)

    def test_deadline_updates_without_touching_approved_schedule(self):
        self.load()
        st = self.db.query(Study).one()
        sample = self.db.query(SampleRecord).one()
        st.status = StudyStatus.IN_PROGRESS
        step = self.db.query(StudyStep).first()
        step.actual_reference_time = datetime(2026, 12, 7, 11, 23)
        self.db.commit()
        before = [
            {c.name: getattr(x, c.name) for c in StudyStep.__table__.columns}
            for x in self.db.query(StudyStep)
        ]
        from openpyxl import load_workbook

        w = load_workbook(io.BytesIO(workbook()))
        ws = w.active
        ws.cell(8, 18).value = date(2027, 1, 4)
        ws.cell(8, 23).value = date(2027, 2, 1)
        b = io.BytesIO()
        w.save(b)
        r = self.load(b.getvalue())
        self.assertEqual(sample.final_report_date, date(2027, 2, 1))
        self.assertNotEqual(st.target_start_date, date(2027, 1, 4))
        self.assertEqual(
            sample.workflow["_excel_source"]["planned_start"], "2027-01-04"
        )
        self.assertGreater(r["review_required"], 0)
        self.assertEqual(
            before,
            [
                {c.name: getattr(x, c.name) for c in StudyStep.__table__.columns}
                for x in self.db.query(StudyStep)
            ],
        )
        self.assertEqual(self.load(b.getvalue())["updated"], 0)

    def test_deleted_column_does_not_shift_fields(self):
        from app.services.excel_refresh import HEADERS
        from openpyxl import load_workbook

        w = load_workbook(io.BytesIO(workbook()))
        ws = w.active
        for c, h in HEADERS["glp"].items():
            ws.cell(7, c, h)
        b = io.BytesIO()
        w.save(b)
        self.load(b.getvalue(), auto_schedule=False)
        ws.delete_cols(3)
        b = io.BytesIO()
        w.save(b)
        self.load(b.getvalue(), auto_schedule=False)
        sample = self.db.query(SampleRecord).one()
        self.assertEqual(sample.test_item_name, "Item")
        self.assertEqual(sample.billing_company, "Company")
        self.assertEqual(sample.lot_no, "LOT-A")

    def test_official_unnamed_note_columns_follow_status(self):
        from app.services.excel_refresh import HEADERS
        from openpyxl import load_workbook

        w = load_workbook(io.BytesIO(workbook()))
        for c, h in HEADERS["glp"].items():
            w.active.cell(7, c, h)
        w.active.cell(8, 26, "Changed source note")
        w.active.delete_cols(3)
        b = io.BytesIO()
        w.save(b)
        self.load(b.getvalue(), auto_schedule=False)
        self.assertEqual(
            self.db.query(SampleRecord).one().sample_note, "Changed source note"
        )

    def test_full_workbook_repeat_is_noop(self):
        content = (
            Path(__file__).resolve().parents[2] / "Study Status last version (2).xlsx"
        ).read_bytes()
        first = self.load(content)
        self.assertEqual(first["created"], 93)
        snapshot = [
            {c.name: getattr(x, c.name) for c in StudyStep.__table__.columns}
            for x in self.db.query(StudyStep)
        ]
        second = self.load(content)
        self.assertEqual(second["updated"], 0)
        self.assertEqual(second["unchanged"], 93)
        self.assertEqual(second["auto_scheduled"], 0)
        self.assertEqual(
            snapshot,
            [
                {c.name: getattr(x, c.name) for c in StudyStep.__table__.columns}
                for x in self.db.query(StudyStep)
            ],
        )

    def test_late_failure_rolls_back_helper_commits(self):
        original = ss.plan_sample

        def fail(*args, **kwargs):
            original(*args, **kwargs)
            raise RuntimeError("after scheduling helper commits")

        with patch.object(ss, "plan_sample", side_effect=fail):
            with self.assertRaises(RuntimeError):
                self.load()
        self.assertEqual(self.db.query(SampleRecord).count(), 0)
        self.assertEqual(self.db.query(Study).count(), 0)
        self.assertEqual(self.db.query(StudyStep).count(), 0)

    def test_normalized_existing_codes_share_one_study(self):
        self.load(auto_schedule=False)
        sample = self.db.query(SampleRecord).one()
        study = self.db.query(Study).one()
        sample.study_code = " glp2026-901 "
        self.db.commit()
        from openpyxl import load_workbook

        w = load_workbook(io.BytesIO(workbook()))
        w.active.cell(8, 18).value = date(2027, 1, 4)
        b = io.BytesIO()
        w.save(b)
        self.load(b.getvalue())
        self.assertEqual(self.db.query(Study).count(), 1)
        self.assertEqual(self.db.query(SampleRecord).count(), 1)
        self.assertGreater(
            self.db.query(StudyStep).filter_by(study_id=study.id).count(), 0
        )

    def test_imported_approval_serialization_has_no_fake_signatures(self):
        self.load(auto_schedule=False)
        sample = self.db.query(SampleRecord).one()
        study = self.db.query(Study).one()
        sample.workflow = ss._build_workflow_from_markers(
            ["+"] * 11, None, None, None, None, None, None, None, None
        )
        steps = ss.build_stepper(sample, study, False, ss.sample_permissions(self.user))
        for step in steps:
            self.assertIsNone(step["done_by"])
            self.assertIsNone(step["done_at"])
            for approval in step.get("approvals", []):
                self.assertFalse(approval["signed"])
                self.assertIsNone(approval["by"])
                self.assertIsNone(approval["at"])

    def test_actual_on_draft_prevents_replanning(self):
        self.load()
        study = self.db.query(Study).one()
        step = self.db.query(StudyStep).first()
        step.actual_reference_time = datetime(2026, 12, 7, 12, 34)
        self.db.commit()
        sid = step.id
        from openpyxl import load_workbook

        w = load_workbook(io.BytesIO(workbook()))
        w.active.cell(8, 18).value = date(2027, 1, 4)
        b = io.BytesIO()
        w.save(b)
        self.assertEqual(self.load(b.getvalue())["auto_scheduled"], 0)
        self.assertEqual(
            self.db.get(StudyStep, sid).actual_reference_time,
            datetime(2026, 12, 7, 12, 34),
        )

    def refresh_workbook(self, director="Ezgi Nur AKIN", marker="-", approval="-"):
        from openpyxl import load_workbook

        w = load_workbook(io.BytesIO(workbook()))
        w.active.cell(8, 1).value = 4
        w.active.cell(8, 4).value = director
        flow = w.create_sheet("NUMUNE İŞ AKIŞI")
        flow.cell(5, 1, "Company")
        flow.cell(5, 2, "Intracutaneous Reactivity")
        for c in range(3, 18):
            flow.cell(5, c, "-")
        flow.cell(5, 4).value = marker
        flow.cell(5, 8).value = approval
        b = io.BytesIO()
        w.save(b)
        return b.getvalue()

    def test_sd_only_refresh_moves_assignees_and_detects_new_conflict(self):
        from app.models.conflict import Conflict, ConflictType

        self.load(self.refresh_workbook())
        study = self.db.query(Study).one()
        old_sd = study.study_director_id
        director = ss.match_study_director(self.db, "Ayşe Özgür", include_inactive=True)
        steps = self.db.query(StudyStep).filter_by(study_id=study.id).all()
        assigned = next(
            step for step in steps if old_sd in [u.id for u in step.assignees]
        )
        before = {
            step.id: (
                [u.id for u in step.assignees],
                step.planned_start,
                step.planned_end,
            )
            for step in steps
        }
        other = Study(
            study_code="SD-BUSY",
            title="Other study",
            test_item_name="Other",
            study_director_id=director.id,
            status=StudyStatus.APPROVED,
        )
        self.db.add(other)
        self.db.flush()
        busy = StudyStep(
            study_id=other.id,
            step_name="Director busy",
            planned_start=assigned.planned_start,
            planned_end=assigned.planned_end,
            status=StepStatus.PENDING,
        )
        busy.assignees = [director]
        self.db.add(busy)
        self.db.commit()
        content = self.refresh_workbook(director="Ayşe Özgür")
        result = self.load(content)
        self.assertEqual(result["auto_scheduled"], 0)
        self.assertEqual(study.study_director_id, director.id)
        for step in self.db.query(StudyStep).filter_by(study_id=study.id):
            old_ids, start, end = before[step.id]
            self.assertEqual(
                {u.id for u in step.assignees},
                {director.id if uid == old_sd else uid for uid in old_ids},
            )
            self.assertEqual((step.planned_start, step.planned_end), (start, end))
        conflicts = (
            self.db.query(Conflict)
            .filter_by(
                study_id=study.id,
                related_study_id=other.id,
                conflict_type=ConflictType.PERSONNEL_OVERLAP,
                is_resolved=False,
            )
            .all()
        )
        self.assertTrue(conflicts)
        self.assertTrue(any(director.full_name in c.description for c in conflicts))
        conflict_ids = [c.id for c in self.db.query(Conflict).all()]
        repeated = self.load(content)
        self.assertEqual((repeated["updated"], repeated["auto_scheduled"]), (0, 0))
        self.assertEqual(conflict_ids, [c.id for c in self.db.query(Conflict).all()])

    def test_sd_refresh_keeps_each_operational_protection(self):
        self.load(self.refresh_workbook())
        study = self.db.query(Study).one()
        sample = self.db.query(SampleRecord).one()
        step = self.db.query(StudyStep).first()
        before = {s.id: [u.id for u in s.assignees] for s in self.db.query(StudyStep)}
        old_sd = study.study_director_id
        for protection in ("approved", "started", "signed", "actual"):
            with self.subTest(protection=protection):
                study.status = StudyStatus.DRAFT
                sample.workflow = {
                    k: v for k, v in (sample.workflow or {}).items() if k != "6"
                }
                step.actual_start = None
                if protection == "approved":
                    study.status = StudyStatus.APPROVED
                if protection == "started":
                    study.status = StudyStatus.IN_PROGRESS
                if protection == "signed":
                    sample.workflow = dict(
                        sample.workflow,
                        **{
                            "6": {
                                "approvals": {
                                    "CY": {"by": "Real", "at": "2026-12-01T09:12:00"}
                                }
                            }
                        },
                    )
                if protection == "actual":
                    step.actual_start = datetime(2026, 12, 7, 9, 12)
                self.db.commit()
                self.load(self.refresh_workbook(director="Ayşe Özgür"))
                self.assertEqual(study.study_director_id, old_sd)
                self.assertEqual(
                    before,
                    {
                        s.id: [u.id for u in s.assignees]
                        for s in self.db.query(StudyStep)
                    },
                )

    def test_workflow_refresh_reaches_api_and_preserves_user_actions(self):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.seed import DEFAULT_PASSWORD

        self.load(self.refresh_workbook())
        sample = self.db.query(SampleRecord).one()
        client = TestClient(app)
        login = client.post(
            "/api/v1/auth/login",
            json={"username": self.user.username, "password": DEFAULT_PASSWORD},
        )
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}

        def flow():
            response = client.get(f"/api/v1/samples/{sample.id}", headers=headers)
            self.assertEqual(response.status_code, 200)
            return {row["no"]: row for row in response.json()["workflow"]}

        self.assertFalse(flow()[2]["done"])
        content = self.refresh_workbook(marker="+", approval="+")
        self.load(content)
        updated = flow()
        self.assertTrue(updated[2]["done"])
        self.assertTrue(updated[6]["done"])
        for n in (2, 6):
            self.assertIsNone(updated[n]["done_by"])
            self.assertIsNone(updated[n]["done_at"])
        self.assertTrue(all(not a["signed"] for a in updated[6]["approvals"]))
        self.assertEqual(self.load(content)["updated"], 0)
        self.load(self.refresh_workbook())
        self.assertFalse(flow()[2]["done"])
        self.assertFalse(flow()[6]["done"])
        # Real API actions replace Excel ownership, including undo/revoke.
        for n, data in (
            (2, {"action": "complete"}),
            (6, {"action": "sign", "approver": "TBY"}),
        ):
            self.assertEqual(
                client.post(
                    f"/api/v1/samples/{sample.id}/workflow/{n}",
                    headers=headers,
                    json=data,
                ).status_code,
                200,
            )
        self.db.expire_all()
        real = {k: sample.workflow[k] for k in ("2", "6")}
        self.load(content)
        self.assertEqual(real, {k: sample.workflow[k] for k in ("2", "6")})
        for n, data in (
            (2, {"action": "undo"}),
            (6, {"action": "revoke", "approver": "TBY"}),
        ):
            self.assertEqual(
                client.post(
                    f"/api/v1/samples/{sample.id}/workflow/{n}",
                    headers=headers,
                    json=data,
                ).status_code,
                200,
            )
        self.load(self.refresh_workbook())
        result = self.load(content)
        self.assertFalse(flow()[2]["done"])
        self.assertFalse(flow()[6]["done"])
        self.assertEqual(sample.workflow["2"], {"done": False})
        self.assertEqual(sample.workflow["6"], {"approvals": {}})
        repeated = self.load(content)
        self.assertEqual((repeated["updated"], repeated["auto_scheduled"]), (0, 0))


    def committed_snapshot(self):
        """Read every mapped table through a fresh Session, including audit/workflow data."""
        from app.database import Base

        with SessionLocal() as observer:
            return {
                table.name: sorted(
                    repr(tuple(row)) for row in observer.execute(table.select()).all()
                )
                for table in Base.metadata.sorted_tables
            }

    def import_via_api(self, content):
        from fastapi.testclient import TestClient
        from app.main import app
        from app.database import get_db
        from app.api.v1.endpoints.samples import require_samples_access

        # Authentication is outside this import regression; bypass it without
        # login logs/role initialization changing the before/after snapshot.
        with patch.dict(
            app.dependency_overrides,
            {get_db: lambda: self.db, require_samples_access: lambda: self.user},
        ):
            return TestClient(app).post(
                "/api/v1/samples/import-excel",
                files={
                    "file": (
                        "study-status.xlsx",
                        content,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )

    def test_glp_placeholder_only_workbook_skips_without_helpers_or_writes(self):
        from openpyxl import load_workbook

        before = self.committed_snapshot()
        for code in (None, "", "-", " - ", "–", "—", "GLP2026-XXX", "NGLP-2026-XXX"):
            with self.subTest(code=code):
                w = load_workbook(io.BytesIO(workbook(code=code)))
                w.active.cell(8, 1).value = 27
                output = io.BytesIO()
                w.save(output)
                w.close()
                with patch.object(ss, "ensure_excel_personnel_users") as personnel:
                    res = self.load(output.getvalue(), auto_schedule=False)
                    personnel.assert_not_called()
                self.assertEqual(res["created"], 0)
                self.assertEqual(res["updated"], 0)
                self.assertEqual(res["processed_rows"], 0)
                self.assertEqual(res["skipped"], 1)
                self.assertEqual(len(res["skipped_rows"]), 1)
                self.assertEqual(res["skipped_rows"][0]["sheet"], "GLP Medikal")
                self.assertEqual(res["skipped_rows"][0]["row"], 8)
                self.assertIn("Çalışma kodu bekleniyor", res["skipped_rows"][0]["reason"])
                self.assertIn("aktarılmadı", res["skipped_rows"][0]["reason"])
                self.assertEqual(before, self.committed_snapshot())

    def test_xxx_placeholder_row_skipped_while_matched_records_update_and_protect(self):
        from openpyxl import load_workbook

        self.load()
        study = self.db.query(Study).one()
        sample = self.db.query(SampleRecord).one()
        step = self.db.query(StudyStep).first()
        study.status = StudyStatus.IN_PROGRESS
        step.status = StepStatus.IN_PROGRESS
        step.actual_start = datetime(2026, 12, 7, 9, 30)
        sample.workflow = {
            **(sample.workflow or {}),
            "6": {"approvals": {"CY": {"by": "Real", "at": "2026-12-01T09:00:00"}}},
        }
        self.db.commit()
        sig_before = sample.workflow["6"].copy()
        step_id = step.id

        w = load_workbook(io.BytesIO(workbook(lot="LOT-UPDATED")))
        w.active.cell(8, 3).value = "Changed first valid row"
        for col in range(1, w.active.max_column + 1):
            w.active.cell(11, col).value = w.active.cell(8, col).value
        w.active.cell(11, 1).value = 4
        w.active.cell(11, 8).value = "GLP2026-XXX"
        output = io.BytesIO()
        w.save(output)
        w.close()

        res = self.load(output.getvalue())
        self.assertEqual(res["created"], 0)
        self.assertEqual(res["updated"], 1)
        self.assertEqual(res["processed_rows"], 1)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(
            res["skipped_rows"],
            [
                {
                    "sheet": "GLP Medikal",
                    "row": 11,
                    "serial_no": 4,
                    "raw_code": "GLP2026-XXX",
                    "reason": "Çalışma kodu bekleniyor — aktarılmadı",
                }
            ],
        )
        self.assertEqual(self.db.query(SampleRecord).count(), 1)
        self.assertEqual(self.db.query(Study).count(), 1)
        self.assertEqual(sample.lot_no, "LOT-UPDATED")
        self.assertEqual(sample.test_item_name, "Changed first valid row")
        self.assertEqual(sample.workflow["6"], sig_before)
        self.assertEqual(
            self.db.get(StudyStep, step_id).actual_start,
            datetime(2026, 12, 7, 9, 30),
        )

    def test_non_glp_placeholder_row_is_skipped_and_reported(self):
        from openpyxl import load_workbook

        w = load_workbook(io.BytesIO(workbook()))
        sheet = w.create_sheet("Fiziksel Kimyasal Non-GLP")
        sheet.cell(7, 1, 27)
        sheet.cell(7, 2, "Firm")
        sheet.cell(7, 14, "-")
        output = io.BytesIO()
        w.save(output)
        w.close()
        res = self.load(output.getvalue(), auto_schedule=False)
        self.assertEqual(res["created"], 1)
        self.assertEqual(res["processed_rows"], 1)
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(res["skipped_rows"][0]["sheet"], "Fiziksel Kimyasal Non-GLP")
        self.assertEqual(res["skipped_rows"][0]["row"], 7)
        self.assertEqual(res["skipped_rows"][0]["raw_code"], "-")
        self.assertEqual(
            res["skipped_rows"][0]["reason"], "Çalışma kodu bekleniyor — aktarılmadı"
        )
        self.assertEqual(self.db.query(SampleRecord).count(), 1)

    def test_refresh_preflight_rejects_missing_identity_before_helpers(self):
        from app.services.excel_refresh import apply_refresh

        before = self.committed_snapshot()
        invalid = [
            {"serial_no": 27},
            {"serial_no": 27, "study_code": None},
            {"serial_no": 27, "study_code": "-"},
            {"serial_no": 4, "study_code": "GLP2026-XXX"},
        ]
        for record in invalid:
            with self.subTest(record=record):
                with patch.object(ss, "ensure_excel_personnel_users") as personnel:
                    with self.assertRaisesRegex(ValueError, "Çalışma Kodu"):
                        apply_refresh(
                            self.db, [record], {}, self.user, auto_schedule=False
                        )
                    personnel.assert_not_called()
                self.assertEqual(before, self.committed_snapshot())

    def test_explicit_external_alias_still_imports_and_repeats(self):
        first = self.load(workbook(code="Yurt dışı"), auto_schedule=False)
        self.assertEqual(first["created"], 1)
        self.assertEqual(
            self.db.query(SampleRecord).one().study_code, "GLP2026-YD01"
        )
        repeated = self.load(workbook(code="Yurt dışı"), auto_schedule=False)
        self.assertEqual(
            (repeated["created"], repeated["updated"], repeated["auto_scheduled"]),
            (0, 0, 0),
        )

    def test_abroad_old_to_new_excel_preserves_identity_and_updates_without_duplicate(self):
        from openpyxl import load_workbook

        def make_abroad_wb(code_val, sira_val=27, row_idx=8, payment="-", note=None):
            w = Workbook()
            s = w.active
            s.title = "GLP Medikal"
            s.cell(row_idx, 1, sira_val)
            s.cell(row_idx, 2, "Irritation Test - Oral Mucosa ISO 10993-23")
            s.cell(row_idx, 3, "Synthetic Granule Item")
            s.cell(row_idx, 4, "Ezgi Nur AKIN")
            s.cell(row_idx, 5, "Synthetic Pharma Ltd.")
            s.cell(row_idx, 8, code_val)
            s.cell(row_idx, 10, "Q-2026-ABROAD-01")
            s.cell(row_idx, 13, "TI-2026-0025")
            s.cell(row_idx, 14, "Yurt Dışı (Abroad)")
            s.cell(row_idx, 22, payment)
            s.cell(row_idx, 25, "Devem eden/On going")
            if note is not None:
                s.cell(row_idx, 26, note)
            b = io.BytesIO()
            w.save(b)
            return b.getvalue()

        first = self.load(make_abroad_wb("yurt dışı", sira_val=27), auto_schedule=False)
        self.assertEqual(first["created"], 1)
        sample_before = self.db.query(SampleRecord).one()
        study_before = self.db.query(Study).one()
        self.assertEqual(sample_before.study_code, "GLP2026-YD27")
        self.assertEqual(study_before.study_code, "GLP2026-YD27")
        sample_id = sample_before.id
        study_id = study_before.id

        # Updated workbook has '-' as code, different row/serial_no, and updated payment + note.
        second = self.load(
            make_abroad_wb("-", sira_val=42, row_idx=14, payment="Ödeme Yapıldı", note="Güncel yurt dışı notu"),
            auto_schedule=False,
        )
        self.assertEqual(second["created"], 0)
        self.assertEqual(second["updated"], 1)
        self.assertEqual(second["skipped"], 0)
        self.assertEqual(self.db.query(SampleRecord).count(), 1)
        self.assertEqual(self.db.query(Study).count(), 1)
        sample_after = self.db.query(SampleRecord).one()
        study_after = self.db.query(Study).one()
        self.assertEqual(sample_after.id, sample_id)
        self.assertEqual(study_after.id, study_id)
        self.assertEqual(sample_after.study_code, "GLP2026-YD27")
        self.assertEqual(sample_after.payment_status, "Ödeme Yapıldı")
        self.assertEqual(sample_after.sample_note, "Güncel yurt dışı notu")

        # Repeating the updated workbook produces 0 changes and 0 rescheduling.
        third = self.load(
            make_abroad_wb("-", sira_val=42, row_idx=14, payment="Ödeme Yapıldı", note="Güncel yurt dışı notu"),
            auto_schedule=False,
        )
        self.assertEqual((third["created"], third["updated"], third["auto_scheduled"]), (0, 0, 0))

    def test_abroad_matching_requires_all_four_fields_and_rejects_ambiguous_candidates(self):
        def make_wb(rows):
            w = Workbook()
            s = w.active
            s.title = "GLP Medikal"
            for idx, rdata in enumerate(rows, start=8):
                for c, v in rdata.items():
                    s.cell(idx, c, v)
            b = io.BytesIO()
            w.save(b)
            return b.getvalue()

        base_abroad = {
            1: 27,
            2: "Irritation Test ISO 10993-23",
            3: "Abroad Test Material",
            4: "Ezgi Nur AKIN",
            5: "Abroad Sponsor",
            8: "yurt dışı",
            10: "QUOTE-YD-27",
            13: "TI-YD-27",
            14: "Yurt Dışı (Abroad)",
            25: "Devem eden/On going",
        }
        self.load(make_wb([base_abroad]), auto_schedule=False)
        self.assertEqual(self.db.query(SampleRecord).one().study_code, "GLP2026-YD27")

        # Same serial_no=27 and same TI/quote, but different test_item_name -> must NOT match or create a new code.
        unmatched_row = {**base_abroad, 8: "-", 3: "Different Test Material"}
        res_unmatched = self.load(make_wb([unmatched_row]), auto_schedule=False)
        self.assertEqual(res_unmatched["created"], 0)
        self.assertEqual(res_unmatched["updated"], 0)
        self.assertEqual(res_unmatched["skipped"], 1)
        self.assertIn("eşleşen mevcut yurt dışı kaydı bulunamadı", res_unmatched["skipped_rows"][0]["reason"])
        self.assertEqual(self.db.query(SampleRecord).count(), 1)

        # Missing quote_no (TI alone) -> must NOT match; skipped as insufficient fields.
        missing_quote_row = {**base_abroad, 8: "-", 10: "-"}
        res_incomplete = self.load(make_wb([missing_quote_row]), auto_schedule=False)
        self.assertEqual(res_incomplete["created"], 0)
        self.assertEqual(res_incomplete["updated"], 0)
        self.assertEqual(res_incomplete["skipped"], 1)
        self.assertIn("eksik olduğundan aktarılmadı", res_incomplete["skipped_rows"][0]["reason"])

        # If a second historical abroad record has the exact same 4 fields, reject the file without changes.
        dup_abroad = SampleRecord(
            study_code="GLP2026-YD99",
            test_laboratory="Yurt Dışı (Abroad)",
            test_item_code="TI-YD-27",
            quote_no="QUOTE-YD-27",
            test_item_name="Abroad Test Material",
            requested_analysis="Irritation Test ISO 10993-23",
            stored_status="ONGOING",
        )
        self.db.add(dup_abroad)
        self.db.commit()
        before = self.committed_snapshot()
        ambiguous_row = {**base_abroad, 8: "-", 22: "Ödeme Yapıldı"}
        response = self.import_via_api(make_wb([ambiguous_row]))
        self.assertEqual(response.status_code, 422, response.text)
        detail = response.json()["detail"]
        self.assertIn("birden fazla mevcut yurt dışı kaydı eşleşiyor", detail)
        for internal in ("INSERT INTO", "IntegrityError", "parameters:", "Abroad Sponsor"):
            self.assertNotIn(internal, detail)
        self.assertEqual(before, self.committed_snapshot())

    def test_notes_header_and_excel_serial_dates_parsed_accurately(self):
        from app.services.excel_refresh import HEADERS

        w = Workbook()
        ws = w.active
        ws.title = "GLP Medikal"
        for c, h in HEADERS["glp"].items():
            ws.cell(7, c, h)
        ws.cell(7, 26, "NOTLAR/NOTES\n\n")

        serial_cases = [
            (8, 1, "GLP2026-062", 46225, date(2026, 7, 22), "Not satırı 1"),
            (9, 2, "GLP2026-067", 46098, date(2026, 3, 17), "Not satırı 2"),
            (10, 3, "GLP2026-066", 46150, date(2026, 5, 8), "Not satırı 3"),
        ]
        for r_idx, sira, code, serial_num, _, note_txt in serial_cases:
            ws.cell(r_idx, 1, sira)
            ws.cell(r_idx, 2, "Intracutaneous Reactivity")
            ws.cell(r_idx, 3, f"Item {code}")
            ws.cell(r_idx, 4, "Ezgi Nur AKIN")
            ws.cell(r_idx, 5, "Company")
            ws.cell(r_idx, 8, code)
            ws.cell(r_idx, 11, serial_num)
            ws.cell(r_idx, 25, "Planlanan")
            ws.cell(r_idx, 26, note_txt)

        b = io.BytesIO()
        w.save(b)
        res = self.load(b.getvalue(), auto_schedule=False)
        self.assertEqual(res["created"], 3)
        for _, _, code, _, expected_dt, expected_note in serial_cases:
            rec = self.db.query(SampleRecord).filter_by(study_code=code).one()
            self.assertEqual(rec.istanbul_arrival_date, expected_dt)
            self.assertEqual(rec.sample_note, expected_note)

    def test_0911_workbook_transition_and_repeat_noop_and_rollback(self):
        from openpyxl import load_workbook
        from app.models.audit_log import AuditLog

        old_path = Path(__file__).resolve().parents[2] / "Study Status last version (2).xlsx"
        old_bytes = old_path.read_bytes()
        r1 = self.load(old_bytes)
        self.assertEqual(r1["created"], 93)

        yd_sample_before = self.db.query(SampleRecord).filter_by(study_code="GLP2026-YD27").one()
        yd_study_before = self.db.query(Study).filter_by(study_code="GLP2026-YD27").one()

        # Add an operational protection (signature + actual start) on an ongoing study before importing 09.11.
        protected_study = self.db.query(Study).filter_by(study_code="GLP2026-080").one()
        protected_sample = self.db.query(SampleRecord).filter_by(study_code="GLP2026-080").one()
        protected_sample.workflow = {
            **(protected_sample.workflow or {}),
            "6": {"approvals": {"CY": {"by": "Real", "at": "2026-11-01T10:00:00"}}},
        }
        self.db.commit()
        sig_snapshot = copy.deepcopy(protected_sample.workflow["6"])

        # Build a 09.11-equivalent workbook from the tracked baseline workbook (or use the real 09.11 file if present).
        real_0911 = Path(r"C:\Users\Lenovo\Desktop\NanoGlp\Study Status last version09.11.xlsx")
        if real_0911.exists():
            new_bytes = real_0911.read_bytes()
        else:
            wb = load_workbook(io.BytesIO(old_bytes))
            ws = [wb[n] for n in wb.sheetnames if "GLP" in n][0]
            ws.cell(7, 26, "NOTLAR/NOTES\n\n")
            ws.cell(34, 8, "-")
            ws.cell(25, 11, 46225)
            ws.cell(26, 11, 46098)
            ws.cell(28, 11, 46150)
            ws.cell(35, 26, "Ekstraksiyon tamamlandı")
            ws.insert_rows(11)
            ws.cell(11, 1, 4)
            ws.cell(11, 2, "In Vivo Intrakütanöz Reaktivite Testi")
            ws.cell(11, 3, "Dental İmplant")
            ws.cell(11, 8, "GLP2026-XXX")
            buf = io.BytesIO()
            wb.save(buf)
            wb.close()
            new_bytes = buf.getvalue()

        # Mid-import failure must roll back all writes, helpers, and AuditLog entries.
        snap_before_fail = self.committed_snapshot()
        with patch.object(ss, "plan_sample", side_effect=RuntimeError("mid-import error")):
            with self.assertRaises(RuntimeError):
                self.load(new_bytes)
        self.assertEqual(snap_before_fail, self.committed_snapshot())

        # Actual 09.11 import succeeds, skips GLP2026-XXX, preserves GLP2026-YD27, reads notes & serial dates.
        r2 = self.load(new_bytes)
        self.assertEqual(r2["created"], 0)
        self.assertEqual(r2["processed_rows"], 93)
        self.assertEqual(r2["skipped"], 1)
        self.assertEqual(len(r2["skipped_rows"]), 1)
        self.assertEqual(r2["skipped_rows"][0]["raw_code"], "GLP2026-XXX")
        self.assertEqual(r2["skipped_rows"][0]["reason"], "Çalışma kodu bekleniyor — aktarılmadı")
        self.assertEqual(self.db.query(SampleRecord).count(), 93)
        self.assertEqual(self.db.query(Study).count(), 93)
        self.assertEqual(
            self.db.query(SampleRecord).filter(SampleRecord.study_code.like("%XXX%")).count(), 0
        )

        yd_sample_after = self.db.query(SampleRecord).filter_by(study_code="GLP2026-YD27").one()
        yd_study_after = self.db.query(Study).filter_by(study_code="GLP2026-YD27").one()
        self.assertEqual(yd_sample_after.id, yd_sample_before.id)
        self.assertEqual(yd_study_after.id, yd_study_before.id)

        self.assertEqual(
            self.db.query(SampleRecord).filter_by(study_code="GLP2026-062").one().istanbul_arrival_date,
            date(2026, 7, 22),
        )
        self.assertEqual(
            self.db.query(SampleRecord).filter_by(study_code="GLP2026-067").one().istanbul_arrival_date,
            date(2026, 3, 17),
        )
        self.assertEqual(
            self.db.query(SampleRecord).filter_by(study_code="GLP2026-066").one().istanbul_arrival_date,
            date(2026, 5, 8),
        )
        self.assertIsNotNone(
            self.db.query(SampleRecord).filter_by(study_code="GLP2026-054").one().sample_note
        )
        self.assertEqual(
            self.db.query(SampleRecord).filter_by(study_code="GLP2026-080").one().workflow["6"],
            sig_snapshot,
        )

        # Second import of 09.11 produces 0 changes and 0 rescheduling.
        r3 = self.load(new_bytes)
        self.assertEqual(r3["created"], 0)
        self.assertEqual(r3["updated"], 0)
        self.assertEqual(r3["unchanged"], 93)
        self.assertEqual(r3["auto_scheduled"], 0)
        self.assertEqual(r3["skipped"], 1)

    def test_unexpected_import_exception_is_not_exposed_by_api(self):
        from app.main import app  # Finish module setup before taking the snapshot.

        before = self.committed_snapshot()
        private = "INSERT INTO sample_records; parameters: private-customer-marker"
        with patch.object(
            ss, "import_study_status_workbook", side_effect=RuntimeError(private)
        ):
            response = self.import_via_api(workbook())
        self.assertEqual(response.status_code, 422, response.text)
        detail = response.json()["detail"]
        self.assertIn("aktarım", detail)
        for internal in ("INSERT INTO", "sample_records", "private-customer-marker"):
            self.assertNotIn(internal, detail)
        self.assertEqual(before, self.committed_snapshot())


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        engine.dispose()
        TMP.cleanup()
