# Implementation Plan: TIIS OCR Requested Tests & Strict Template Matching

**Spec:** `NanoGlp/docs/superpowers/specs/2026-12-09-tiis-ocr-requested-tests-design.md`
**Branch / Worktree:** `feat/tiis-ocr-test-matching` at `C:\Users\Lenovo\Documents\GitHub\nanoglp_tiis_ocr_wt`

## Tasks (Strict TDD Order)

### Task 1: Strict Test Catalog & Sample Template Matcher (`test_catalog_matcher.py`)
- **RED:** Create `backend/tests/test_tiis_ocr_test_matching.py` with failing unit tests for:
  - Exact matching of all TIIS tests (`Deri Maruziyeti ≠ ISO_10993_23_IC`, `İntrakütanöz + ISO 10993-23 == ISO_10993_23_IC`, `Sensitizasyon + ISO 10993-10 == TEMPLATE_NOT_READY`, `Sitotoksisite + ISO 10993-5 == TEMPLATE_NOT_READY`, etc.).
  - `format_test_display_label` producing `İrritasyon Testi – Deri Maruziyeti · ISO 10993-23` and `Sensitizasyon Testi · ISO 10993-10`.
  - `resolve_sample_template_match`: single exact active match, single unready match, multi-test without tie-breaker (`Çalışma eşleşmesi teyit bekliyor`), multi-test with unique `requested_analysis` or explicit `study_code`, unreadable mark (`UNCLEAR`), and approved-plan lock guard.
- **GREEN:** Implement `backend/app/services/test_catalog_matcher.py` and re-run tests to verify GREEN.

### Task 2: Page Orientation Normalization & Structured OCR Extraction (`document_parser.py`)
- **RED:** Add failing tests in `test_tiis_ocr_test_matching.py` for:
  - `rotate_image_bytes_cw` rotating 90/180/270 CW properly via PyMuPDF.
  - `_extract_pdf_vision` embedded text direction detection + `VISION_DPI = 200`.
  - `_normalize_scanned_page_orientations` using `_orientation_call` and recording `page_rotations_applied`.
  - `_build_messages` inserting explicit `--- Sayfa N ---` labels before each page image.
  - `_normalize_llm_output` + `parse_document` returning normalized `requested_tests` (excluding unchecked/empty items, flagging `UNCLEAR` with `needs_review=True`, removing blind `or "ISO_10993_23_IC"` fallback) and `suggest_template` rejecting `Deri Maruziyeti -> ISO_10993_23_IC`.
  - `aggregate_dossier` aggregating `requested_tests` across dossier documents and removing blind `ISO_10993_23_IC` fallback.
- **GREEN:** Update `backend/app/services/document_parser.py` and verify tests pass (plus `test_clean_pilot_startup.py`).

### Task 3: Ingestion, Persistence, Serialization & Planning Guards (`document_ingest.py`, `sample_service.py`, `endpoints/samples.py`, `api/v1/planning.py`)
- **RED:** Add failing integration tests in `test_tiis_ocr_test_matching.py` for:
  - Uploading TIIS with 2 tests (`Deri Maruziyeti` + `Sensitizasyon`) via `POST /api/v1/samples/{id}/documents`: persists `document_requested_tests` (2 items), persists across `GET /api/v1/samples/{id}`, leaves `template_code=None` (never `ISO_10993_23_IC`), creates zero `Study`/`StudyStep` rows.
  - Uploading single exact-match active TIIS (`İntrakütanöz · ISO 10993-23`): auto-binds `sample.template_code == "ISO_10993_23_IC"` without creating `Study`/`StudyStep`.
  - Uploading unreadable checkbox (`UNCLEAR`): preserved in `document_requested_tests`, sets `CONFIRMATION_REQUIRED`, never auto-binds.
  - Uploading TIIS to a sample with an `APPROVED` study plan: preserves `study.template_code` and `sample.template_code`.
  - `POST /api/v1/planning/preview-schedule`, `POST /api/v1/planning/schedule-study`, and `POST /api/v1/samples/{id}/plan` reject `TEMPLATE_NOT_READY` and `CONFIRMATION_REQUIRED` samples with 422 while preserving Irritation (`ISO_10993_23_IC`) planning.
- **GREEN:** Update `document_ingest.py`, `sample_service.py`, `endpoints/samples.py`, and `api/v1/planning.py`. Verify GREEN.

### Task 4: Frontend Drawer & Planning UI (`SampleTracking.jsx`, `Planning.jsx`, `i18n/translations.js`)
- **RED:** Create `frontend/tests/tiis-ocr-drawer-and-planning.test.mjs` testing:
  - Right drawer `Çalışma Bilgileri → Belgeden Okunan Testler` displays exact rows immediately after upload and after reload; shows `UNCLEAR` confirmation badge.
  - Section C `Test şablonu` is read-only showing match status (`ISO_10993_23_IC`, `Planlama şablonu hazır değil`, `Çalışma eşleşmesi teyit bekliyor`); `"ÇY ata"` edits ONLY `study_director_name` without `template_code`.
  - `Planning.jsx` clears/withholds `ISO_10993_23_IC` for `TEMPLATE_NOT_READY` / `CONFIRMATION_REQUIRED` samples, displays status notice, and preserves normal Irritation planning.
- **GREEN:** Implement UI updates in `SampleTracking.jsx`, `Planning.jsx`, `translations.js`, and update `sample-tracking-status.test.mjs` button assertion (`ÇY ata`). Run `node --test` and `npm.cmd run build`.

### Task 5: Independent Review #2, Full Regression & REAL Vision OCR + Browser E2E Verification
- Dispatch independent `research` subagent for Review #2 of the full git diff (`OCR → kayıt → çekmece → planlama`). Fix any Critical/Important issues.
- Run full backend regression suite + `verify_engine.py` + full frontend test suite + `npm.cmd run build`.
- Spin up isolated temp SQLite DB + temp uploads dir + Uvicorn with real OpenAI API key, run REAL OCR on `C:\Users\Lenovo\Desktop\DB MEDİKAL DRAPE FORM güncel (2).pdf`, verify UI via real browser subagent (`Model: "flash"`) including immediate post-upload display, full page reload persistence, read-only Section C, and Planning screen behavior.
- Update `NanoGlp/docs/PROJECT_CONTEXT.md` with exact commit SHA, real OCR vs mocked test results, and clean local commit on `feat/tiis-ocr-test-matching` (NO push/merge/deploy).
