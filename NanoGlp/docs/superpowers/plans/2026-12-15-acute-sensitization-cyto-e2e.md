# Acute Systemic Toxicity, Sensitization (GPMT), and Cytotoxicity Reference Forms Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or TDD task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver full end-to-end operational workflows (request → study code → document upload/OCR/conflict review → protocol-specific draft plan & schedule with conflict checks → actionable raw data cards with independent OCR comparison & second-person verification → downloadable Draft Study Plan DOCX, Excel Schedule, and Draft Report DOCX) for Acute Systemic Toxicity (`ISO_10993_11_ACUTE`) and Sensitization GPMT (`ISO_10993_10_SENS`), upgrade Cytotoxicity's 8 reference forms (`FM.235`, `FM.237`, `FM.240`, `FM.241`, `FM.242`, `FM.243`, `FM.088`, `FM.027`) with verified mappings while preserving MTT, and leave all 4 demo studies running on `http://127.0.0.1:8799/studies`.

**Architecture:** Register Acute (`acute-v1`) and Sensitization (`sens-gpmt-v1`) in `protocol_registry.py` with dedicated schedule definitions in `templates.py`, multi-window water-bath conflict support in `scheduling_engine.py`, protocol-specific Excel schedules in `operation_plan_xlsx.py`, dedicated DOCX builders (`acute_docx.py`, `sensitization_docx.py`), unified second-person verification & dossier/raw-data services (`acute_study.py`, `sensitization_study.py`, `fm092.py`, `cytotoxicity_mtt.py`), and actionable card UIs (`AcuteStudyForms.jsx`, `SensitizationSourceCheck.jsx`, `CytotoxicityWorkspace.jsx`, `StudyRawDataModal.jsx`, `Studies.jsx`, `Planning.jsx`, `SampleTracking.jsx`).

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy (SQLite), python-docx, openpyxl, PyMuPDF (`pymupdf`), React 18, Vite, Node test runner (`node --test`).

**Spec:** `NanoGlp/docs/superpowers/specs/2026-12-15-acute-sensitization-cyto-e2e-design.md`

## Global Constraints
- Never modify real `nanolab_glp.db`, real `uploads/`, or live server; all runtime tests use isolated temporary SQLite/uploads.
- Never commit customer scans, reference PDFs, `.env`, or SQLite DBs to Git.
- Never carry reference study (`GLP2026-050`, `GLP2026-023`, `GLP2026-035`) dates, animal counts, IDs, or outcomes as defaults into new studies.
- Official study code must be assigned before planning preview, draft schedule, Study Plan DOCX, or Draft Report DOCX.
- OCR `MATCH` alone never equals human verification; second-person segregation (`verifier != operator`) is strictly enforced (`HTTP 403`).
- Preserve existing Irritation (`ISO_10993_23_IC`) and Cytotoxicity MTT (`FM.244/245/246`) behavior without regression.

## Review Focus
1. Study code gate: requesting preview, schedule, Study Plan DOCX, or Draft Report DOCX while `study_code_pending=True` returns HTTP 409/422 across Acute and Sensitization.
2. Day-only observation on Acute `FM.091`: entering only `D0` must never produce fabricated `IMMEDIATE` and `4H` columns in report Table 22.3.
3. Self-verification block: the operator who entered digital data on Acute `FM.084`/`FM.090`/`FM.091` or Sensitization `FM.092`/`FM.091`/`FM.090`/`FM.084` gets `HTTP 403` when trying to verify their own row, and editing an already-verified row clears verification.
4. Multi-window water-bath conflict on Sensitization: overlapping a second study's 72h extraction with Sensitization's Day 4–7 or Day 18–21 extraction triggers a visible capacity conflict.
5. Conditional Sensitization phases: 2nd Challenge (Re-challenge) and Day 6 SDS remain hidden/closed unless explicitly enabled for that study, and polar/non-polar + left/right + 24h/48h cells stay segregated in Tables 6–10.

---

### Task 1: Protocol Registry, Schedules, Multi-Window Conflict Check, and Excel Export
- [ ] **Files:** `protocol_registry.py`, `templates.py`, `scheduling_engine.py`, `operation_plan_xlsx.py`, `raw_forms.py`, `sample_document_state.py`, `sample_service.py`, `study_approvals.py`, `endpoints/studies.py`, `endpoints/samples.py`, `endpoints/raw_data_verification.py`.
- [ ] Register `ISO_10993_11_ACUTE@acute-v1` and `ISO_10993_10_SENS@sens-gpmt-v1` in `protocol_registry.py`; add per-action `action_availability` to `build_readiness_payload()` across all protocols.
- [ ] Update `templates.py` with exact `GLP2026-050` 9-day Acute schedule (`Day -5..Day 3`, `MOUSE_ROOM`) and `GLP2026-023` 31-day GPMT Sensitization schedule (`Day -7..Day 24`, `GUINEA_PIG_ROOM`, 3 extraction windows).
- [ ] Extend `scheduling_engine.py` extraction-window helper to inspect multiple 72h extraction windows (`extraction_chain_start_days`) for `EQ-WB-001` conflict detection.
- [ ] Update `operation_plan_xlsx.py` to generate accurate day-by-day Excel schedules for Acute (`Day -5..Day 3`) and Sensitization (`Day -7..Day 24`) without copying Irritation's rabbit layout.
- [ ] Add `"092"` to `raw_forms.py` form detection; add `document_conflicts` detection in `sample_document_state.py` / `sample_service.py`.
- [ ] Add TDD tests verifying schedule shift, water-bath/room/personnel conflicts, study code gate, and Excel schedule dates.

### Task 2: Acute Systemic Toxicity Raw Data Verification, EX.001 Separation & DOCX Builders
- [ ] **Files:** `models/sample.py`, `services/acute_study.py`, `services/acute_docx.py` (new), `endpoints/samples.py`, `endpoints/studies.py`, `endpoints/raw_data_verification.py`.
- [ ] Extend `AcuteStudyForm` with `verifications` JSON column + SQLite column migration safety; support `entered_by_id` on digital rows, blank vs `0` vs unreadable distinction, explicit `EX001` roster (`study_animal_no` vs `animal_id`) + study metadata (`species`, `strain`, `sex`, `route`, `dose`, `hadyek`, `fm225`, `fm024`), and day-only `FM.091` guard.
- [ ] Add `verify_acute_observation()` (`POST /samples/{id}/acute/{form}/verify`) enforcing second-person segregation (`403`), mandatory justification, revision lock, and verification invalidation on edits/rescans.
- [ ] Implement `services/acute_docx.py` (`build_acute_study_plan_docx`, `build_acute_draft_report_docx`, `build_acute_report_readiness`) generating complete Word Study Plan and verified Draft Report (Tables 22.1–22.6 + traceability appendix) dispatched via `protocol_registry.py`.
- [ ] Add TDD unit & API integration tests in `backend/tests/test_acute_e2e.py`.

### Task 3: Sensitization (GPMT) Full Raw Forms, Conditional Phases & DOCX Builders
- [ ] **Files:** `models/sample.py`, `services/fm092.py`, `services/sensitization_study.py` (new), `services/sensitization_docx.py` (new), `endpoints/samples.py`, `endpoints/studies.py`, `endpoints/raw_data_verification.py`.
- [ ] Add `SensitizationStudyForm` model (table `sample_sensitization_study_forms`) for full GPMT raw forms (`FM092`, `FM091`, `FM090`, `FM084`) + supporting docs (`EX001`, `FM083`, `FM024`, `ETHICS`, `FM225`, `PLAN`, `SCHEDULE`, `REPORT`), preserving existing `FM.092` challenge routes/data and extending `FM.092` to Intradermal (Table 6), Topical Induction (Tables 7–8), Challenge (Tables 9–10), and conditional SDS / 2nd Challenge phases!
- [ ] Enforce second-person verification (`POST /samples/{id}/sensitization/{form}/verify`) + `AuditLog` + invalidation on edits/rescans.
- [ ] Implement `services/sensitization_docx.py` (`build_sensitization_study_plan_docx`, `build_sensitization_draft_report_docx`, `build_sensitization_report_readiness`) generating full GPMT Study Plan and Draft Report (Tables 1–10 + conditional Re-challenge + traceability appendix, holding scientific conclusion for SD review).
- [ ] Add TDD unit & API integration tests in `backend/tests/test_sensitization_e2e.py`.

### Task 4: Cytotoxicity 8 Reference Forms Mapping & Actionable Cards
- [ ] **Files:** `models/cytotoxicity.py`, `services/cytotoxicity_mtt.py`, `api/v1/endpoints/cytotoxicity.py`, `frontend/src/components/CytotoxicityWorkspace.jsx`, `frontend/src/services/api.js`.
- [ ] Add `CytotoxicityReferenceFormRecord` model (`cytotoxicity_reference_forms`) storing digital fields, scan PDF metadata, and explicit mapping metadata (`report_sections`, `impact`, `storage_mode`: `MAPPED_FORM` vs `ARCHIVE_SUPPORTING`) for `FM.235`, `FM.237`, `FM.240`, `FM.241`, `FM.242`, `FM.243`, `FM.088`, `FM.027`.
- [ ] Add `PUT /studies/{id}/cytotoxicity/reference-forms/{form_code}` and `POST /studies/{id}/cytotoxicity/reference-forms/{form_code}/source` endpoints; feed mapped fields into `GET /cytotoxicity/report-data` while keeping `FM.243` morphology strictly non-fabricated and keeping `FM.088`/`FM.027` open QA policy questions visible.
- [ ] Add TDD tests in `backend/tests/test_cytotoxicity_mtt.py`.

### Task 5: Frontend UX — Actionable Cards, Clear Readiness, Document Conflicts & Draft Downloads
- [ ] **Files:** `frontend/src/utils/protocolReadiness.js`, `frontend/src/components/RawFormCardHeader.jsx`, `frontend/src/components/AcuteStudyForms.jsx`, `frontend/src/components/SensitizationSourceCheck.jsx`, `frontend/src/components/CytotoxicityWorkspace.jsx`, `frontend/src/components/StudyRawDataModal.jsx`, `frontend/src/pages/Studies.jsx`, `frontend/src/pages/Planning.jsx`, `frontend/src/pages/SampleTracking.jsx`, `frontend/src/services/api.js`.
- [ ] Upgrade `RawFormCardHeader.jsx` to show real `Doğrulandı` count (strictly from verified decisions) alongside digital & scan counts.
- [ ] Upgrade `AcuteStudyForms.jsx` with EX.001 animal roster (`study_animal_no` vs `animal_id`) + study metadata editor, side-by-side discrepancy review with source page image, and second-person `Doğrula / İade Et` action + correction reason.
- [ ] Upgrade `SensitizationSourceCheck.jsx` into multi-card GPMT raw data workspace (`FM.092` with Intradermal/Topical/Challenge + conditional SDS/Re-challenge tabs, `FM.091`, `FM.090`, `FM.084`) + `Çalışma Belgeleri` tab + second-person verification.
- [ ] Upgrade `StudyRawDataModal.jsx`, `Studies.jsx`, `Planning.jsx`, `SampleTracking.jsx`, and `protocolReadiness.js` to replace generic `"Hazır Değil"` with clear per-action availability, inline draft-report readiness reasons right beside download buttons, visible `document_conflicts`, and active `Onaylar` / `Rapor` tabs for Acute & Sensitization.
- [ ] Update & add frontend unit tests (`node --test tests/*.test.mjs`) and verify `npm run build`.

### Task 6: Independent Code Review, Full Regression Suite & 4-Study Live E2E Verification on `http://127.0.0.1:8799/studies`
- [ ] Run independent `research` code review on full branch diff; fix any critical/important findings with regression tests.
- [ ] Run full backend `unittest` suite, frontend `node --test`, and `npm run build`.
- [ ] Seed isolated temporary SQLite DB + uploads, start Uvicorn on `http://127.0.0.1:8799`, run real browser E2E covering ALL 6 acceptance criteria (Acute & Sensitization new demo requests before/after study code, start-date shift & resource conflict, match + intentional discrepancy + correction reason + second-person verification, real downloads & file-content verification of Study Plan DOCX, Excel Schedule, Draft Report DOCX, plus Irritation & Cytotoxicity regression check), leaving all 4 demo studies ready on `http://127.0.0.1:8799/studies`.
- [ ] Record full verification evidence and open Anoop/QA questions in `NanoGlp/docs/PROJECT_CONTEXT.md`.
