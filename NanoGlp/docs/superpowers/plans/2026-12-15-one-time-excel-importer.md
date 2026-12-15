# One-Time Study Status Excel CLI Importer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify a safe, idempotent, one-time CLI importer (`import_study_status_once.py`) that inserts only missing GLP and Non-GLP rows from `Study Status last version GLP.xlsx` into an existing NanoGLP SQLite database with sequential `TLP` request codes and editable study codes.

**Architecture:** Place all pure parsing, matching, planning, and transactional DB insertion logic in `NanoGlp/backend/app/services/study_status_once_importer.py` and expose a thin CLI entrypoint in `NanoGlp/backend/scripts/import_study_status_once.py` defaulting to read-only `--dry-run`. Do not touch `/api/v1/samples/import-excel` (must remain removed) or any production startup seeding.

**Tech Stack:** Python 3.11, SQLAlchemy, SQLite (`BEGIN IMMEDIATE`, `PRAGMA integrity_check`), `openpyxl`, FastAPI TestClient, pytest.

**Spec:** [2026-12-15-one-time-excel-importer-design.md](../specs/2026-12-15-one-time-excel-importer-design.md)

## Global Constraints

- Never re-enable `/api/v1/samples/import-excel` or add UI Excel bulk upload.
- Never commit customer `.xlsx` files, real `.db` files, or secret keys to Git.
- Never modify, update, or delete any existing `SampleRecord`, `Study`, `User`, or `RolePermission` row during import.
- Refuse to run `--apply` if target SQLite file does not exist or `--confirm-backup` is omitted.
- All dates with year typos/inversions preserve raw values and never trigger false `draft_delivered=True` or `is_draft_overdue=True`.
- Must use strict `infer_sample_template_code` + `assign_sample_template`; never bind ambiguous irritation strings to `ISO_10993_23_IC`.

## Review Focus

1. **Cleared-code rows (`Inceler Medikal / Membrane TI-2026-0032`):** Excel has `-` in study code column while live DB already holds `GLP2026-083..087`; must match by `(sponsor, item, analysis)` and `(test_item_code, analysis)` fingerprint and skip without duplicating.
2. **Turkish date strings & sentinel values (`'5 Kasım 2026 Perşembe'`, `'16 Ekim 2025'`, `'Mevcut'`, `'BAŞLANMADI.'`, `'PLANNİNG'`):** Must parse valid Turkish/English dates cleanly and convert non-date text sentinels to `None` while preserving `raw_start`/`raw_status_text` in `_excel_source`.
3. **Inverted year-typo dates (`start=2026-12-30, end=2026-01-30, draft=2026-02-02`) & future planned draft dates (`2026-12-28`):** Inverted rows must not populate `_report_delivery.draft_due_date` and must yield `is_draft_overdue=False` and `draft_delivered=False`; future planned rows must keep `draft_due_date` and stay `draft_delivered=False` even after the calendar passes that date.
4. **Sequential `TLP` allocation + editable codes via real API:** Inserted rows get `TLP2026-xxx` strictly above max existing `TLP` in both `sample_records` and `studies`, and `GLPTOTLP` / `SYSADMIN` can edit both `PUT /samples/{id}/request-code` and `PUT /samples/{id}/study-code` on both coded and codeless imported rows.
5. **Blank-sponsor Non-GLP rows (`R31–R45`) + atomic rollback + strict idempotency:** Sponsor must stay `None` (never guessed as `GETİR`), second `--apply` run inserts `0` rows, and any simulated DB error mid-apply rolls back 100% of inserts with `0` partial writes.

---

### Task 1: Workbook Parsing, Turkish Dates, Contacts, and Strict Mapping (TDD)

**Files:**
- Create: `NanoGlp/backend/tests/test_one_time_excel_importer.py`
- Create: `NanoGlp/backend/app/services/study_status_once_importer.py`

**Interfaces:**
- Produces:
  - `ExcelRowCandidate` (dataclass)
  - `parse_excel_date(value: Any) -> Optional[date]`
  - `parse_excel_contacts(value: Any) -> List[Dict[str, str]]`
  - `load_study_status_rows(xlsx_path: Path, *, include_codeless_nonglp: bool = True) -> List[ExcelRowCandidate]`

- [ ] **Step 1: Write failing tests for parsing GLP/Non-GLP rows, Turkish/English dates, contacts, blank sponsors, and `Z+AA` notes**

Test names & assertions in `NanoGlp/backend/tests/test_one_time_excel_importer.py`:
- `test_parse_excel_date_handles_turkish_english_and_sentinels`: asserts `'5 Kasım 2026 Perşembe' -> date(2026, 11, 5)`, `'16 Ekim 2025' -> date(2025, 10, 16)`, `'07 July 2026' -> date(2026, 7, 7)`, `'Mevcut' -> None`, `'BAŞLANMADI.' -> None`, `'-' -> None`.
- `test_parse_excel_contacts_handles_slash_space_and_name_only`: asserts `'Pelin Sayıtoğlu/\npelin@example.com'`, `'DİCLE DENİZHAN d@genilac.com'`, `'BÜŞRA NUR AKSAN'`.
- `test_load_study_status_rows_reads_glp_and_nonglp_without_guessing_blank_sponsor`: creates a synthetic workbook via `openpyxl` matching exact sheet titles (`GLP Medikal `, `Fiziksel Kimyasal non-GLP`), asserts GLP row with `Z+AA` note combines notes cleanly, Non-GLP row with blank Col `B` keeps `sponsor_name=None` & `billing_company=None`, and `include_codeless_nonglp=False` filters only codeless Non-GLP rows.

- [ ] **Step 2: Run pytest to verify RED**

Run: `pytest tests/test_one_time_excel_importer.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.services.study_status_once_importer'`).

- [ ] **Step 3: Implement parsing layer in `NanoGlp/backend/app/services/study_status_once_importer.py`**

Implement `ExcelRowCandidate`, `parse_excel_date`, `parse_excel_contacts`, `normalize_study_code`, `normalize_text_key`, and `load_study_status_rows`.

- [ ] **Step 4: Run pytest to verify GREEN**

Run: `pytest tests/test_one_time_excel_importer.py -v`
Expected: PASS.

---

### Task 2: Two-Layer Matching, Sequential TLP Allocation, Report-Delivery Safety & Transactional Apply (TDD)

**Files:**
- Modify: `NanoGlp/backend/tests/test_one_time_excel_importer.py`
- Modify: `NanoGlp/backend/app/services/study_status_once_importer.py`

**Interfaces:**
- Consumes: `ExcelRowCandidate`, `load_study_status_rows`, `SampleRecord`, `Study`, `AuditLog`, `compute_next_request_code`, `infer_sample_template_code`, `assign_sample_template`.
- Produces:
  - `ImportAction` (dataclass: `decision`, `reason`, `row`, `assigned_request_code`, `matched_sample_id`, `matched_study_code`, `warnings`)
  - `ImportPlan` (dataclass: `actions`, `counts`, `snapshot_date`, `next_tlp_start`)
  - `plan_study_status_import(db: Session, rows: List[ExcelRowCandidate], *, snapshot_date: date) -> ImportPlan`
  - `apply_study_status_import(db: Session, plan: ImportPlan, *, actor_user_id: Optional[int] = None) -> Dict[str, Any]`

- [ ] **Step 1: Write failing tests covering all matching, safety, and API integration invariants**

Test cases in `NanoGlp/backend/tests/test_one_time_excel_importer.py`:
- `test_existing_coded_and_cleared_code_inceler_rows_are_skipped_untouched`: seeds existing DB rows including `GLP2026-075` and `GLP2026-083` (`Inceler Medikal / Membrane / TI-2026-0032 / Sitotoksisite`) with custom `sample_note="CANLI NOT"`, imports Excel where `075` has different note and `Inceler` row has `code='-'`. Asserts BOTH are skipped and `GLP2026-075` + `GLP2026-083` remain 100% unchanged in DB.
- `test_new_rows_get_sequential_tlp_editable_codes_and_strict_templates`: seeds `TLP2026-004` in `sample_records` and `TLP2026-006` in `studies`; imports 1 coded new row (`GLP2026-099`), 2 codeless rows for same sample (`DB Medikal Drape` Irritation + Sensitization), and 1 `oecd 404- Irritation` row. Asserts assigned codes are `TLP2026-007..010`, `needs_official_code=True`, `oecd 404` & `ISO 10993-23` without sub-method get `template_code=None`, `Sensitization` gets `ISO_10993_10_SENS`, and via FastAPI `TestClient` as `GLPTOTLP` user BOTH `PUT /samples/{id}/request-code` AND `PUT /samples/{id}/study-code` succeed on both coded (`GLP2026-099 -> GLP2026-199`) and codeless rows!
- `test_inverted_year_typo_and_future_planned_draft_dates_never_trigger_false_delivery_or_overdue`: imports an inverted row (`expS=2026-12-30, expE=2026-01-30, draft=2026-02-02`) and a future planned row (`expS=2026-12-16, expE=2026-12-24, draft=2026-12-28`). Calls `resolve_report_delivery_state` on `2026-12-15` AND `2027-01-10`; asserts inverted row has `draft_delivered=False`, `is_draft_overdue=False`, `date_inconsistency_warnings` non-empty; future planned row has `draft_due_date=2026-12-28`, `draft_delivered=False` on BOTH dates (never auto-converts to delivered!).
- `test_second_apply_run_is_completely_idempotent_including_blank_sponsor_nonglp`: runs plan + apply twice on the same workbook (including blank-sponsor Non-GLP rows); second run inserts `0` rows and skips every row.
- `test_rev01_drawer_loads_cleanly_for_imported_records`: calls `GET /api/v1/samples/{id}` and `GET /api/v1/samples/{id}/sales-ops` for both GLP and Non-GLP imported rows and verifies 200 OK with prefilled Step 01/04/05 fields and editable bottom code permissions.

- [ ] **Step 2: Run pytest to verify RED**

Run: `pytest tests/test_one_time_excel_importer.py -v`
Expected: FAIL on missing `plan_study_status_import` / `apply_study_status_import`.

- [ ] **Step 3: Implement `plan_study_status_import` and `apply_study_status_import`**

Implement two-layer matching, `REVIEW_HINT` detection, `TLP` sequence allocation across `SampleRecord` and `Study`, strict template assignment, safe `_excel_source` / `_report_delivery` construction, `AuditLog` insertion, and single-transaction commit/rollback handling.

- [ ] **Step 4: Run pytest to verify GREEN**

Run: `pytest tests/test_one_time_excel_importer.py -v`
Expected: PASS.

---

### Task 3: Production-Safe CLI Script (`import_study_status_once.py`) & Real-Excel Isolated Verification

**Files:**
- Create: `NanoGlp/backend/scripts/import_study_status_once.py`
- Modify: `NanoGlp/backend/tests/test_one_time_excel_importer.py`

**Interfaces:**
- Produces CLI flags: `--db` (required existing SQLite path), `--xlsx` (required existing `.xlsx` path), `--snapshot-date` (optional `YYYY-MM-DD`, defaults to file mtime date in facility TZ), `--dry-run` (default), `--apply`, `--confirm-backup` (required with `--apply`), `--skip-codeless-nonglp`, `--actor-username`, `--json-out`.

- [ ] **Step 1: Write failing CLI tests**

Test cases:
- `test_cli_dry_run_makes_zero_db_writes_and_prints_summary`
- `test_cli_apply_refuses_missing_db_and_missing_confirm_backup`
- `test_cli_apply_atomic_rollback_and_integrity_check`

- [ ] **Step 2: Run pytest to verify RED**

- [ ] **Step 3: Implement `NanoGlp/backend/scripts/import_study_status_once.py`**

Verify DB file exists (never create blank SQLite), verify `PRAGMA integrity_check == 'ok'`, run `--dry-run` without commits, require `--confirm-backup` for `--apply`, execute `BEGIN IMMEDIATE` atomic transaction, print crisp tabular summary (`SKIP_EXISTING_CODE`, `SKIP_EXISTING_FINGERPRINT`, `INSERT_NEW`, `REVIEW_HINT`), optionally emit `--json-out`.

- [ ] **Step 4: Run pytest to verify GREEN, then test CLI on an isolated temp DB seeded with realistic production-like records + the real `Study Status last version GLP.xlsx` (read-only!), and verify rendered rows in live local UI**

- [ ] **Step 5: Run full coupled backend regression suite + adversarial code review + update `PROJECT_CONTEXT.md`**
  - Verify `test_sample_study_sync.py`, `test_request_code_tlp.py`, `test_sales_ops_workflow_rev01.py`, `test_clean_pilot_startup.py`, `test_sample_tracking_xlsx.py`, `test_one_time_excel_importer.py`, and full backend `pytest` suite.
  - Ensure `git status` contains ZERO `.xlsx`, `.db`, or secret files.
