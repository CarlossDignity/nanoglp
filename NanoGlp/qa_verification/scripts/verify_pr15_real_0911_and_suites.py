"""Explicit verification of the real 09.11 Excel workbook and test suite runner for PR #15 + Combined QA Candidate."""
from __future__ import annotations

import argparse
from datetime import date, datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"
OUTPUTS_DIR = REPO_ROOT / "qa_verification" / "outputs"


def run_explicit_real_0911_check(real_0911_path: Path, pr15_sha: str, combined_sha: str) -> str:
    if not real_0911_path.exists():
        raise FileNotFoundError(f"Real 09.11 workbook not found at explicit path: {real_0911_path}")

    old_xlsx_path = REPO_ROOT / "Study Status last version (2).xlsx"
    if not old_xlsx_path.exists():
        raise FileNotFoundError(f"Repository baseline workbook not found: {old_xlsx_path}")

    tmp_dir = tempfile.TemporaryDirectory(prefix="nanoglp_real_0911_verify_")
    db_file = Path(tmp_dir.name) / "verify_0911.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"

    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))

    from app.database import SessionLocal, engine
    from app.models.audit_log import AuditLog
    from app.models.sample import SampleRecord
    from app.models.study import Study
    from app.models.study_step import StudyStep
    from app.seed import reset_schema, seed_personnel
    import app.services.sample_service as ss

    schedule_input_fields = (
        "planned_start",
        "planned_end",
        "template_code",
        "requested_analysis",
        "study_director_name",
    )
    extra_date_fields = (
        "animal_consumable_status",
        "animal_procurement_date",
        "experiment_start_date",
        "experiment_end_date",
        "draft_report_date",
    )

    with patch("app.utils.facility_time.facility_now", return_value=datetime(2026, 11, 5, 12)):
        reset_schema()
        db = SessionLocal()
        user = seed_personnel(db)[1]
        try:
            old_bytes = old_xlsx_path.read_bytes()
            new_bytes = real_0911_path.read_bytes()

            r1 = ss.import_study_status_workbook(db, old_bytes, user)

            yd27_before = db.query(SampleRecord).filter_by(study_code="GLP2026-YD27").one()
            yd27_study_before = db.query(Study).filter_by(study_code="GLP2026-YD27").one()
            yd27_sample_id = yd27_before.id
            yd27_study_id = yd27_study_before.id

            before_by_code = {}
            for s in db.query(SampleRecord).all():
                before_by_code[s.study_code] = {
                    f: getattr(s, f) for f in (*schedule_input_fields, *extra_date_fields)
                }

            def snapshot_counts():
                return (
                    db.query(SampleRecord).count(),
                    db.query(Study).count(),
                    db.query(StudyStep).count(),
                    db.query(AuditLog).count(),
                )

            counts_before_fail = snapshot_counts()
            with patch.object(ss, "plan_sample", side_effect=RuntimeError("mid-import error")) as mocked_plan:
                try:
                    ss.import_study_status_workbook(db, new_bytes, user)
                except RuntimeError:
                    pass
                else:
                    raise AssertionError("Expected RuntimeError from patched plan_sample")
                assert mocked_plan.called, "Expected plan_sample to be invoked during real 09.11 import"
            assert snapshot_counts() == counts_before_fail, "Atomic rollback failed on mid-import error"

            r2 = ss.import_study_status_workbook(db, new_bytes, user)

            assert r2["created"] == 0, f"Expected created=0, got {r2['created']}"
            assert r2["processed_rows"] == 93, f"Expected processed_rows=93, got {r2['processed_rows']}"
            assert r2["updated"] > 0, f"Expected updated>0, got {r2['updated']}"
            assert r2["skipped"] == 1, f"Expected skipped=1, got {r2['skipped']}"
            assert r2["auto_scheduled"] == 5, f"Expected auto_scheduled=5, got {r2['auto_scheduled']}"
            assert db.query(SampleRecord).filter_by(study_code="GLP2026-XXX").count() == 0
            assert db.query(Study).filter_by(study_code="GLP2026-XXX").count() == 0

            yd27_after = db.query(SampleRecord).filter_by(study_code="GLP2026-YD27").one()
            yd27_study_after = db.query(Study).filter_by(study_code="GLP2026-YD27").one()
            assert yd27_after.id == yd27_sample_id
            assert yd27_study_after.id == yd27_study_id

            assert db.query(SampleRecord).filter_by(study_code="GLP2026-062").one().istanbul_arrival_date == date(2026, 7, 22)
            assert db.query(SampleRecord).filter_by(study_code="GLP2026-067").one().istanbul_arrival_date == date(2026, 3, 17)
            assert db.query(SampleRecord).filter_by(study_code="GLP2026-066").one().istanbul_arrival_date == date(2026, 5, 8)
            note_054 = db.query(SampleRecord).filter_by(study_code="GLP2026-054").one().sample_note
            assert note_054 is not None and len(note_054.strip()) > 0

            rescheduled_details = []
            changes_by_code = {}
            for ch in r2.get("changes", []):
                changes_by_code.setdefault(ch["study_code"], []).append(ch)
            for item in r2.get("scheduling", []):
                code = item["study_code"]
                s_after = db.query(SampleRecord).filter_by(study_code=code).one()
                schedule_diffs = {}
                other_diffs = {}
                for ch in changes_by_code.get(code, []):
                    fld = ch["field"]
                    if fld in schedule_input_fields:
                        schedule_diffs[fld] = {"before": ch["old_value"], "after": ch["excel_value"]}
                    elif fld in extra_date_fields:
                        other_diffs[fld] = {"before": ch["old_value"], "after": ch["excel_value"]}
                rescheduled_details.append(
                    {
                        "study_code": code,
                        "reason": item.get("reason"),
                        "changed_schedule_inputs": schedule_diffs,
                        "changed_other_row_fields": other_diffs,
                        "post_plan_sample_dates": {
                            "planned_start": str(s_after.planned_start),
                            "planned_end": str(s_after.planned_end),
                        },
                    }
                )

            r3 = ss.import_study_status_workbook(db, new_bytes, user)
            assert r3["created"] == 0, f"Expected repeat created=0, got {r3['created']}"
            assert r3["updated"] == 0, f"Expected repeat updated=0, got {r3['updated']}"
            assert r3["skipped"] == 1, f"Expected repeat skipped=1, got {r3['skipped']}"
            assert r3["auto_scheduled"] == 0, f"Expected repeat auto_scheduled=0, got {r3['auto_scheduled']}"

            report = {
                "pr15_commit": pr15_sha,
                "combined_candidate_commit": combined_sha,
                "old_workbook": old_xlsx_path.name,
                "new_workbook_explicit_path": str(real_0911_path),
                "first_import_old_summary": {
                    "created": r1["created"],
                    "updated": r1["updated"],
                    "skipped": r1["skipped"],
                    "auto_scheduled": r1["auto_scheduled"],
                    "processed_rows": r1["processed_rows"],
                },
                "transition_import_0911_summary": {
                    "created": r2["created"],
                    "updated": r2["updated"],
                    "skipped": r2["skipped"],
                    "skipped_rows": r2["skipped_rows"],
                    "auto_scheduled": r2["auto_scheduled"],
                    "processed_rows": r2["processed_rows"],
                },
                "abroad_identity_verification": {
                    "study_code": "GLP2026-YD27",
                    "sample_id_before": yd27_sample_id,
                    "sample_id_after": yd27_after.id,
                    "study_id_before": yd27_study_id,
                    "study_id_after": yd27_study_after.id,
                    "total_yd_records": db.query(SampleRecord).filter(SampleRecord.study_code.like("GLP2026-YD%")).count(),
                },
                "serial_date_and_note_verification": {
                    "GLP2026-062_istanbul_arrival_date": str(
                        db.query(SampleRecord).filter_by(study_code="GLP2026-062").one().istanbul_arrival_date
                    ),
                    "GLP2026-067_istanbul_arrival_date": str(
                        db.query(SampleRecord).filter_by(study_code="GLP2026-067").one().istanbul_arrival_date
                    ),
                    "GLP2026-066_istanbul_arrival_date": str(
                        db.query(SampleRecord).filter_by(study_code="GLP2026-066").one().istanbul_arrival_date
                    ),
                    "GLP2026-054_sample_note_populated": bool(note_054),
                    "GLP2026-054_sample_note_length": len(note_054),
                },
                "rescheduled_5_studies": rescheduled_details,
                "repeat_import_0911_summary": {
                    "created": r3["created"],
                    "updated": r3["updated"],
                    "skipped": r3["skipped"],
                    "skipped_rows": r3["skipped_rows"],
                    "auto_scheduled": r3["auto_scheduled"],
                    "processed_rows": r3["processed_rows"],
                },
            }
            return json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        finally:
            db.close()
            engine.dispose()
            tmp_dir.cleanup()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--real-0911-path",
        required=True,
        help="Explicit path to Study Status last version09.11.xlsx",
    )
    parser.add_argument(
        "--pr15-sha",
        required=True,
        help="Commit SHA of PR #15 (fix/excel-placeholder-study-code)",
    )
    parser.add_argument(
        "--combined-sha",
        required=True,
        help="Commit SHA of QA combined candidate branch",
    )
    args = parser.parse_args()

    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    header = (
        f"PR #15 Commit (fix/excel-placeholder-study-code): {args.pr15_sha}\n"
        f"QA Combined Candidate Commit (qa/combined-candidate-pr13-pr12-pr14): {args.combined_sha}\n"
        + ("=" * 80)
        + "\n"
    )

    real_output = run_explicit_real_0911_check(
        Path(args.real_0911_path),
        pr15_sha=args.pr15_sha,
        combined_sha=args.combined_sha,
    )
    out_08 = OUTPUTS_DIR / "08_real_0911_explicit_verification.txt"
    out_08.write_text(header + real_output, encoding="utf-8")
    print(f"[OK] Wrote {out_08}", flush=True)

    python_exe = str(Path(r"C:\Users\Lenovo\Desktop\NanoGlp\backend\venv\Scripts\python.exe"))
    commands = [
        (
            "01_frontend_build.txt",
            FRONTEND_DIR,
            ["npm.cmd", "run", "build"],
        ),
        (
            "02_frontend_node_tests.txt",
            FRONTEND_DIR,
            [
                "node",
                "--test",
                *[f"tests/{p.name}" for p in sorted((FRONTEND_DIR / "tests").glob("*.mjs"))],
            ],
        ),
        (
            "07_targeted_test_excel_updates.txt",
            BACKEND_DIR,
            [python_exe, "tests/test_excel_updates.py", "-v"],
        ),
        (
            "04_verify_engine.txt",
            BACKEND_DIR,
            [python_exe, "tests/verify_engine.py"],
        ),
        (
            "03_backend_unittest_discover.txt",
            BACKEND_DIR,
            [python_exe, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"],
        ),
    ]

    env = os.environ.copy()
    env.pop("DATABASE_URL", None)
    env["PYTHONIOENCODING"] = "utf-8"

    for filename, cwd, cmd in commands:
        print(f"[RUN] {filename}: {' '.join(cmd)}", flush=True)
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        out_path = OUTPUTS_DIR / filename
        cmd_header = (
            header
            + f"Working Directory: {cwd}\n"
            + f"Command: {' '.join(cmd)}\n"
            + f"Exit Code: {proc.returncode}\n"
            + ("-" * 80)
            + "\n"
        )
        combined_text = cmd_header + proc.stdout
        if proc.stderr:
            combined_text += "\n--- STDERR ---\n" + proc.stderr
        out_path.write_text(combined_text, encoding="utf-8")
        print(f"[DONE] {filename} (exit={proc.returncode})", flush=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
