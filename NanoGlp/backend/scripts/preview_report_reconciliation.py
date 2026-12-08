"""Read-only CLI preview comparing an existing SQLite DB against Study Status Excel.

Example:
  python scripts/preview_report_reconciliation.py \
      --db /path/to/nanolab_glp.db \
      --excel "/path/to/Study Status GLP1.12.xlsx" \
      --ref-date 2026-12-08
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.report_reconciliation import build_report_reconciliation_preview


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only Excel vs DB report delivery reconciliation preview")
    parser.add_argument("--db", required=True, help="Path to SQLite database (opened strictly read-only)")
    parser.add_argument("--excel", required=True, help="Path to Study Status .xlsx reference file")
    parser.add_argument("--ref-date", default="2026-12-08", help="Reference date YYYY-MM-DD (default: 2026-12-08)")
    parser.add_argument("--json-out", default="", help="Optional path to write full JSON preview")
    args = parser.parse_args()

    db_path = Path(args.db).resolve()
    xlsx_path = Path(args.excel).resolve()
    ref_date = date.fromisoformat(args.ref_date)

    # Strictly read-only SQLite URI so no writes or schema changes can occur.
    engine = create_engine(
        f"sqlite:///file:{db_path.as_posix()}?mode=ro&uri=true",
        connect_args={"uri": True, "check_same_thread": False},
    )
    SessionRO = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionRO() as db:
        report = build_report_reconciliation_preview(db, xlsx_path, reference_date=ref_date)

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Reference date : {report['reference_date']}")
    print(f"DB records     : {report['total_db_records']}")
    print(f"Excel coded    : {report['total_excel_coded_records']}")
    print("Action counts  :", json.dumps(report["counts"], ensure_ascii=False))
    print("\n--- NON-NO_CHANGE ENTRIES ---")
    for e in report["entries"]:
        if e["action"] == "NO_CHANGE":
            continue
        print(f"[{e['action']}] {e['study_code']} | {e['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
