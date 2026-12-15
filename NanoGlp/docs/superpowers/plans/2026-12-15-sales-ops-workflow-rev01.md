# GLP Satış ve Operasyon İş Akışı (Rev.01) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the Sample & Study Tracking right drawer and backend around the strict 11-step (`01–10` + `08A`) `GLP_Is_Akis_Semasi_Rev01` workflow with role-separated permissions (`SALES`, `SALES_SUPPORT`, `PLANNING_COORDINATOR`, `GLP_LAB_MANAGER`, `TRM_KABUL`, `GLPTOTLP`, `SYSADMIN`), real `FM.060` Sponsor Agreement `.docx` generation, non-OCR Step 01 intake vs OCR Step 02, `complete_study` end-date sync, and bottom-pinned TLP/GLP code assignment restricted to `GLPTOTLP` + `SYSADMIN`.

**Architecture:** Store Rev.01 step state, approvals, attachments, cancellation, and `FM.060` contract fields inside `SampleShipment.data["rev01"]` with optimistic locking (`revision`) and `AuditLog`, synced cleanly to existing `SampleRecord` columns (`sponsor_name`, `billing_company`, `payment_status`, `istanbul_arrival_date`, `planned_start`, `planned_end`, `study_agreement_date`, `stored_status`, `lab_arrival_date`). Existing historical records remain intact and unblocked; new records strictly enforce step-by-step gates (HTTP 409) in both backend and UI.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy (SQLite), `python-docx`, React (Vite), TailwindCSS, `unittest`, `node --test`.

**Spec:** `NanoGlp/docs/superpowers/specs/2026-12-15-sales-ops-workflow-rev01-design.md`

## Global Constraints
- Never modify real `nanolab_glp.db` or existing users/passwords/overrides; only add missing roles to `role_permissions` catalog and apply one-time `RolePolicyUpdate` for `PLANNING_COORDINATOR` `samples: WRITE`.
- Never commit customer PDFs (`MEASUR LABS`) or example quotation IDs (`T26004641IT`, `04.03.2026`) into Git; scrub placeholders in `fm060_sponsor_agreement_template.docx`.
- Never run OCR during `+ Yeni Kayıt` / Step 01 Quote & Customer Approval upload; run OCR strictly on Step 02 (TIIS/CoA/MSDS/SDS).
- Enforce every sequential gate server-side (HTTP 409) as well as client-side; enforce two distinct actors on Step 09 (`TRM_KABUL`/`TRM_ACCEPTANCE` vs `PLANNING_COORDINATOR`).
- Keep local commits on `feat/sales-ops-workflow-rev01`; no push, merge, or live deploy without explicit user approval.

## Review Focus
1. **Out-of-order bypass attempt:** Direct API call to Step 02..10 before previous step is complete, or Step 05 when Step 04 `arrived_istanbul=False`, or Step 09/10 after Step 08A `cancelled=True` -> MUST return HTTP 409 with clear prerequisite error.
2. **Step 03 rejection loop:** When `PLANNING_COORDINATOR` rejects Step 03 with mandatory reason, Step 02 reopens with the return note, Step 03 clears, and Step 04 remains locked until Step 02 is resubmitted and Step 03 is approved.
3. **Self-dual-approval on Step 09:** A user holding both `TRM_KABUL` and `PLANNING_COORDINATOR` (or `SYSADMIN`) attempting to sign both slots -> MUST return HTTP 409 (two distinct users required).
4. **TLP / GLP code permission isolation:** A `PLANNING_COORDINATOR` user WITHOUT `GLPTOTLP` attempting `PUT /samples/{id}/study-code` or `PUT /samples/{id}/request-code` -> MUST return HTTP 403; a user WITH `GLPTOTLP` or `SYSADMIN` -> MUST succeed (200).
5. **FM.060 placeholder scrubbing & zero leakage:** Generated `FM.060` `.docx` must preserve corporate header/clauses/IBAN/signature blocks, fill merged cells accurately, replace both TR and EN quotation clauses with the sample's `quote_no` + `quote_date`, and NEVER contain `T26004641IT` or `04.03.2026`.

---

### Task 1: Role Catalog & RBAC Updates (`SALES_SUPPORT`, `GLP_LAB_MANAGER`, `GLPTOTLP`, `PLANNING_COORDINATOR`)

**Files:**
- Modify: `NanoGlp/backend/app/models/role_permission.py`
- Modify: `NanoGlp/backend/app/main.py`
- Modify: `NanoGlp/backend/app/utils/security.py`
- Modify: `NanoGlp/backend/app/services/sample_service.py`
- Modify: `NanoGlp/backend/app/services/sample_access.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`

**Interfaces:**
- Produces: `DEFAULT_ROLE_PERMISSIONS` entries `SALES_SUPPORT`, `GLP_LAB_MANAGER`, `GLPTOTLP`; `apply_sales_ops_role_update(db)`; `sample_access.tracking_permissions(user)` returning `can_assign_study_code` and `can_edit_request_code` scoped strictly to `GLPTOTLP` + `SUPER_ROLES`, plus `can_sales_ops_step(user, step)` flags.

- [ ] Add `SALES_SUPPORT`, `GLP_LAB_MANAGER`, `GLPTOTLP` to `DEFAULT_ROLE_PERMISSIONS`, update `SALES` label to `"Satış Sorumlusu"`, update `PLANNING_COORDINATOR` `samples` to `WRITE`, add idempotent `apply_sales_ops_role_update(db)` called in `main.py`.
- [ ] Update `MANAGEMENT_READ_ROLES`, `MANAGEMENT_WRITE_ROLES`, `SAMPLE_ACCESS_ROLES`, `PLAN_ROLES` and `sample_access.tracking_permissions(user)`.
- [ ] Update `PUT /request-code` and `PUT /study-code` 403 messages to reference `GLPtoTLP` / Sistem Yöneticisi.

---

### Task 2: Clean `FM.060` Sponsor Agreement Template & Generator Service

**Files:**
- Create: `NanoGlp/backend/app/templates/fm060_sponsor_agreement_template.docx`
- Create: `NanoGlp/backend/app/services/fm060_sponsor_agreement.py`

**Interfaces:**
- Produces: `FM060_DEFAULT_FIELDS(sample, rev01_state) -> dict`, `FM060AgreementInput` (Pydantic model), `build_fm060_docx(fields: dict) -> bytes`.

- [ ] Build clean scrubbed `fm060_sponsor_agreement_template.docx` from `C:\Users\Lenovo\Desktop\satis\sponsor sözleşmesi.docx` replacing `T26004641IT` -> `{{QUOTE_NO}}` and `04.03.2026` -> `{{QUOTE_DATE}}`.
- [ ] Implement `fm060_sponsor_agreement.py` filling all merged cells in Tables 0, 1, 2 cleanly (preserving XML borders, styles, header/footer, bilingual labels, and language checkbox selection).

---

### Task 3: Sequential 11-Step Sales & Ops Workflow Service + Non-OCR Intake + `complete_study` End-Date Sync

**Files:**
- Create: `NanoGlp/backend/app/services/sales_ops_workflow.py`
- Modify: `NanoGlp/backend/app/services/document_ingest.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/studies.py`
- Modify: `NanoGlp/backend/app/api/v1/planning.py`

**Interfaces:**
- Produces:
  - `GET /api/v1/samples/{sample_id}/sales-ops`
  - `POST /api/v1/samples/{sample_id}/sales-ops/step/{step_key}`
  - `POST /api/v1/samples/{sample_id}/sales-ops/step/{step_key}/files/{kind}`
  - `GET /api/v1/samples/{sample_id}/sales-ops/files/{kind}` (and index query param for multi-file kinds like `sample_photos`)
  - `POST /api/v1/samples/{sample_id}/sales-ops/step/06/generate-agreement`
  - `POST /api/v1/samples/{sample_id}/sales-ops/cancel`
  - `POST /api/v1/samples/draft-documents` with `run_ocr: bool = Form(True)` (when `False`, stores Quote/Approval/Photo without calling OCR!)
  - `POST /api/v1/studies/{study_id}/complete` auto-syncing `SampleRecord.experiment_end_date` with `facility_today()`.

- [ ] Implement `sales_ops_workflow.py` with full role matrix, strict sequential step gates (`01..10` + `08A`), Step 03->02 return loop, Step 04 `arrived_istanbul` hard lock, Step 05 auto-end-date helper + manual override, Step 06 `FM.060` generation, Step 08A/early cancellation hard lock (blocking Step 09/10 and `/planning`), Step 09 two-distinct-person approval + return + Edirne receipt, Step 10 free invoice upload + 7-day reminder badge.
- [ ] Extend `document_ingest.py` (`stage_draft_documents`, `attach_draft_documents`) with `run_ocr: bool = True` and `doc_role` (`quote_pdf`, `customer_approval`, `sample_photo`) so `+ Yeni Kayıt` stores Quote + Customer Approval + Sample Photos WITHOUT invoking OCR, while Step 02 uploads run full OCR autofill.
- [ ] Update `endpoints/studies.py` `complete_study` to record actual `experiment_end_date = facility_today()` on linked `SampleRecord` (if empty) + `AuditLog`.
- [ ] Block `/planning/preview-schedule` and `/planning/schedule-study` with 409 if the linked sample was cancelled (`stored_status == "CANCELLED"` or `rev01` cancelled).

---

### Task 4: Frontend Right Drawer Redesign & New-Record Non-OCR Intake

**Files:**
- Create: `NanoGlp/frontend/src/components/SalesOpsWorkflow.jsx`
- Modify: `NanoGlp/frontend/src/services/api.js`
- Modify: `NanoGlp/frontend/src/pages/SampleTracking.jsx`

**Interfaces:**
- Consumes: new `salesOps` API helpers in `services/api.js`.
- Produces: Complete Rev.01 11-step sequential stepper UI inside right drawer, non-OCR Quote/Approval/Photo upload in `+ Yeni Kayıt`, collapsible secondary legacy technical sections (`b/c/d`), and bottom-pinned `TLP Talep Kodu & GLP Çalışma Kodu` restricted to `GLPTOTLP` + `SYSADMIN`.

- [ ] Add all `salesOps` API methods and `uploadDraftSampleDocuments(..., { runOcr })` in `services/api.js`.
- [ ] Build `SalesOpsWorkflow.jsx` rendering Steps `01`–`10` (+ `08A`) with clear status badges, locked-step reasons, role-gated action forms, Step 02 OCR upload + autofill feedback, Step 03 approve/reject-to-02, Step 04 payment + Istanbul gate, Step 05 manual/auto dates, Step 06 `FM.060` form + `.docx` download, Step 07/08 uploads, Step 08A + early cancel, Step 09 two-signer approval + Edirne receipt, Step 10 invoice + ≤7 day alert.
- [ ] Update `SampleTracking.jsx`: replace `+ Yeni Kayıt` TIIS/CoA OCR box with non-OCR Quote PDF & Customer Approval & Sample Photo upload; mount `<SalesOpsWorkflow />` as the primary right-drawer body; wrap legacy `b/c/d` sections inside a clean collapsible `<details>` block; move `<RequestCodeEditor />` and `<StudyCodeAssignment />` to the very bottom of the right drawer.

---

### Task 5: Comprehensive Backend TDD & Frontend Regression Tests

**Files:**
- Create: `NanoGlp/backend/tests/test_sales_ops_workflow_rev01.py`
- Create: `NanoGlp/frontend/tests/sales-ops-workflow-rev01.test.mjs`
- Modify: existing tests affected by `GLPTOTLP` role split (`test_request_code_tlp.py`, `test_acute_e2e.py`, `test_sensitization_e2e.py`, `test_manual_experiment_start.py`, `test_study_approvals.py`, `test_protocol_registry_and_routing.py`, `test_raw_data_verification.py`, `test_cytotoxicity_mtt.py` where `tby` assigns study codes).

- [ ] Write full backend E2E & RBAC test suite covering all 5 Review Focus failure modes + full 01→10 flow + `FM.060` `.docx` inspection + `complete_study` auto end-date sync + non-OCR Step 01 vs OCR Step 02 + legacy record non-breakage.
- [ ] Write frontend unit/component tests covering drawer section order (Rev01 stepper top, collapsible legacy lab sections, bottom TLP/GLP code editor), locked steps, non-OCR new-record box, and role visibility.
- [ ] Run full frontend test suite + `npm run build` + all isolated backend suites.

---

### Task 6: Independent Code Review, Live Browser Verification & Documentation

- [ ] Dispatch independent `research` subagent for adversarial code review; fix all Critical/Important findings.
- [ ] Seed isolated local test DB with all 7 roles (`SALES`, `SALES_SUPPORT`, `PLANNING_COORDINATOR`, `GLP_LAB_MANAGER`, `TRM_KABUL`, `GLPTOTLP`, `SYSADMIN`), run live browser E2E walkthrough across all 11 steps (`01`→`10` + `08A`), download and inspect real generated `FM.060` `.docx`, verify `GLPTOTLP` vs `PLANNING_COORDINATOR` code gate at bottom of drawer.
- [ ] Update `PROJECT_CONTEXT.md` and create clean local commit on `feat/sales-ops-workflow-rev01` (no push/merge/deploy).
