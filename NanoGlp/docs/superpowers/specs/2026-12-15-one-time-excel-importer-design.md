# One-Time Study Status Excel CLI Importer — Design Spec

**Date:** 2026-12-15  
**Branch:** `feat/one-time-study-status-importer`  
**Status:** Approved by user (CLI approach, include codeless Non-GLP rows, separate TLP per test row)

## 1. Intent & Why

Staff continued tracking several new studies in `Study Status last version GLP.xlsx` instead of NanoGLP. The user wants one final, strictly additive migration of missing records into the live production SQLite database (`nanolab_glp.db` in Docker), after which Excel tracking will be discontinued.

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- Insert **only** studies present in the Excel workbook (`GLP Medikal` and `Fiziksel Kimyasal non-GLP` sheets) that do **not** already exist in the target SQLite database.
- Leave every existing `SampleRecord`, `Study`, `User`, `RolePermission`, and `SampleShipment` row **100% untouched** (zero updates, zero deletes).
- Assign each newly inserted record the next sequential `TLP{YEAR}-{NNN}` request code (`study_code = intake_request_code = TLP{YEAR}-{NNN}`, `needs_official_code = True`) above the highest existing `TLP` in both `sample_records` and `studies`.
- Preserve any Excel study code in `official_study_code` (or `None` when codeless) so `GLPTOTLP` and `SYSADMIN` can edit both the request code (`PUT /samples/{id}/request-code`) and the official study code (`PUT /samples/{id}/study-code`) until a `Study` schedule is created.
- Populate all verified fields available in Excel (sponsor, billing company, contacts, sales manager, quote no, requested analysis, strict catalog `template_code`/`template_version`, test item name/code/quantity, laboratory, study director, arrival/experiment/draft/final dates, payment status, animal status, agreement date, notes) and leave missing fields blank for staff to complete in the unified Rev.01 drawer.
- Open one separate sequential `TLP` record per test row (matching the Excel row granularity).
- Include both coded and codeless rows across `GLP Medikal` and `Fiziksel Kimyasal non-GLP` by default (with an optional `--skip-codeless-nonglp` flag if ever needed).

### Non-Goals
- Do **not** re-enable `/api/v1/samples/import-excel` or any UI/API Excel bulk upload.
- Do **not** update or reconcile existing records in the live DB.
- Do **not** commit the customer Excel workbook or any live DB copy to Git.
- Do **not** fabricate missing values (e.g., do not carry down `GETİR` into blank sponsor cells, do not auto-correct year typos like `2026-01-30`, do not mark future/planned draft dates as delivered, do not invent final report dates).

### Anti-Goals (Failure Modes to Prevent)
1. **Duplicate insertion of cleared-code rows:** `Inceler Medikal / Membrane (TI-2026-0032)` rows (R18–R22) previously had `GLP2026-083..087` in the DB, but their code column was cleared to `-` in the latest Excel. Codeless matching must detect them via normalized `(sponsor, test_item_name, requested_analysis)` and `(test_item_code, requested_analysis)` fingerprints and skip them cleanly.
2. **False overdue or false delivery from Excel dates:** Inverted dates (year typos such as `start=2026-12-30, end=2026-01-30, draft=2026-02-02`) must keep raw dates on `SampleRecord` without populating `_report_delivery.draft_due_date`, letting `resolve_report_delivery_state` emit date inconsistency warnings and `is_draft_overdue=False`. Future/planned draft dates (`PLANNED`/`EXPECTED` or `draft_date > snapshot_date`) must be recorded as `draft_due_date` (planned target) and never auto-convert into `draft_delivered=True`.
3. **False template matching:** Must use strict `infer_sample_template_code()` (never loose `infer_template_code()`) so `oecd 404- Irritation` or `İrritasyon Testi- - ISO 10993-23` never binds to `ISO_10993_23_IC`.
4. **Accidental production mutation:** Default CLI mode is `--dry-run` (zero commits). `--apply` requires `--confirm-backup`, refuses non-existent DB files (never creates a blank DB), executes in one atomic `BEGIN IMMEDIATE` transaction, checks `PRAGMA integrity_check`, and is 100% idempotent on repeat runs.

## 3. Approaches Considered

1. **One-time standalone CLI script (`NanoGlp/backend/scripts/import_study_status_once.py`) + reusable library module (`NanoGlp/backend/app/services/study_status_once_importer.py`) — Selected.**
   - Keeps `/api/v1/samples/import-excel` permanently removed (`test_sample_study_sync` stays green).
   - Runs directly inside the production Docker container against `/app/backend/data/nanolab_glp.db` with mandatory `--dry-run` inspection before `--apply --confirm-backup`.
   - Fully unit-testable via pytest on isolated temp SQLite DBs without touching live data.
2. **Temporary admin-only UI/API upload endpoint — Rejected.**
   - Requires two deploys (enable then remove), violates `AGENTS.md` and `test_sample_study_sync`, and risks staff relying on Excel uploads again.

## 4. Technical Design

### Modules
- `NanoGlp/backend/app/services/study_status_once_importer.py`: Pure, testable import engine (`parse_workbook_rows`, `plan_import`, `execute_import`).
- `NanoGlp/backend/scripts/import_study_status_once.py`: Thin CLI wrapper supporting `--db`, `--xlsx`, `--snapshot-date`, `--dry-run` (default), `--apply`, `--confirm-backup`, `--skip-codeless-nonglp`, `--json-out`, `--actor-username`.
- `NanoGlp/backend/tests/test_one_time_excel_importer.py`: Comprehensive TDD test suite using isolated temporary SQLite databases and synthetic + anonymized workbooks.

### Matching & Idempotency Rules
1. **Coded Excel row (`official_study_code` present):**
   - Skip (`SKIP_EXISTING_CODE`) if normalized code matches any existing `SampleRecord.study_code`, `SampleRecord.official_study_code`, `Study.study_code`, or `Study.official_study_code`.
2. **Codeless Excel row (`official_study_code` absent):**
   - Skip (`SKIP_EXISTING_FINGERPRINT`) if any of the following matches an existing `SampleRecord`:
     - Primary fingerprint: `(norm(sponsor_or_billing), norm(test_item_name), norm(requested_analysis))` (requires non-empty sponsor and item/analysis).
     - Test-item-code fingerprint: `(norm_code(test_item_code), norm(requested_analysis))` when `test_item_code` and `requested_analysis` are non-empty.
     - Sponsorless fingerprint: `(norm(test_item_name), norm(requested_analysis), norm(sales_manager))` when both Excel and DB rows have blank sponsor/billing and non-empty item + analysis.
   - Emit non-blocking `REVIEW_HINT` warning in `--dry-run` if a codeless row shares `norm(test_item_name)` with an existing DB record whose sponsor/analysis partially overlaps (so the operator spots manually created UI entries before `--apply`).
3. **Intra-file duplicate protection:** Track newly matched/planned codes and fingerprints during the same run so duplicate rows inside one Excel file can never double-insert.

### Field & Workflow Mapping
- `study_code = tlp`, `intake_request_code = tlp`, `official_study_code = excel_code_or_None`, `needs_official_code = True`.
- `glp_type`: `"NON-GLP"` if `Fiziksel Kimyasal non-GLP` sheet or Excel col `X` normalizes to `NON-GLP`, else `"GLP"`.
- Turkish + English date parser (`Ocak..Aralık`, `January..December`, `dd.mm.yyyy`, `yyyy-mm-dd`, Excel `datetime`/`date`); sentinel texts (`-`, `Mevcut`, `BAŞLANMADI.`, `PLANNİNG`) become `None`.
- Contacts parser supporting `Name / email`, `Name email`, multi-line entries, and name-only entries.
- `template_code` / `template_version`: set via `infer_sample_template_code(requested_analysis)` + `assign_sample_template()` (only on valid catalog match; never raises on unknown analysis strings).
- `workflow`:
  - `_excel_source`: `{import_tool, source_file, sheet, row_no, snapshot_date, raw_status_text, raw_start, draft_report_date, final_report_date, sample_note}`.
  - `_report_delivery`: when `draft_report_date` exists AND `(stored_status in ("EXPECTED", "PLANNED") or draft_report_date > snapshot_date)` AND dates are not inverted (`not (start_ref and draft_report_date < start_ref)` and `not (start_ref and end_ref and end_ref < start_ref)`), record `{"draft_due_date": draft_report_date.isoformat(), "draft_due_source": "excel"}`. Never fabricate `draft_delivered` or `final_sent`.
- `AuditLog`: insert one `ONE_TIME_EXCEL_IMPORT` entry per created `SampleRecord` (with optional `actor_username` user_id resolution, nullable if CLI run without user match).
