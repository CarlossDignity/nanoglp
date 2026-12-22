# Edirne Laboratuvar Sağ Çekmecesi & Çok Aşamalı Onay Zinciri (Rev.02) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the role-aware two-tab right drawer (`[Satış & Sevkiyat]` | `[Laboratuvar & Raporlama]`), per-test month-based tentative period (`ÇY → Emine` for FM.060 & Draft Study Plan), split cargo photos + auto-dated Edirne receipt, TRM technical acceptance gate, Ethics Committee title+scan step, Emine-only Animal Order + 3(+1) acceptance documents, `ÇY → Emine` operational schedule approval, `REPORTING` ("Rapor Aşamasında") status, and payment-gated Koray Draft/Final Report dispatch workflow.

**Architecture:** 100% additive JSON persistence (`SampleShipment.data["rev01"]` for Steps 01–10 and `SampleRecord.workflow["lab_rev02"]` for Steps 11–16 with optimistic `revision` locking) plus UUID-named files under `{UPLOAD_DIR}/sales_ops/` and `{UPLOAD_DIR}/lab_ops/{sample_id}/`. Single-source authorization in `permission_catalog.py` + defense-in-depth server redaction in `permission_redaction.py` (`financials` for Emine+Koray; `animal_order` exclusively for Emine+SYSADMIN). Strictly new Rev.02 records (`enforced=True`) apply hard gates while existing live records remain non-blocking.

**Tech Stack:** FastAPI, SQLAlchemy (SQLite), Pydantic, python-docx, React (Vite + Tailwind), Node `node:test`.

**Spec:** `NanoGlp/docs/superpowers/specs/2026-12-22-lab-drawer-and-approval-workflow-design.md`

## Global Constraints
- Never modify real `nanolab_glp.db`, existing uploads, or live server; all tests use temporary SQLite/uploads.
- Live DB startup must never reset existing accounts, passwords, role customizations, or user overrides (`apply_lab_rev02_role_update` runs once idempotently).
- All new capabilities must be registered in `permission_catalog.py` (`AGENTS.md` rule).
- Month-based tentative dates (`YYYY-MM` / `MM.YYYY`) must NEVER mutate `planned_start`, `planned_end`, `experiment_start_date`, `experiment_end_date`, `StudyStep`, Draft Report, or Final Report.
- Existing pre-Rev.02 live records (`enforced != True`) must never be blocked by new mandatory Rev.02 gates; existing `COMPLETED` records stay `COMPLETED`.
- Do NOT push/merge to `main` or touch Draft PR `#25` (`feat/odoo-sso-user-mapping`).

## Review Focus
1. **Multi-test add/withdraw after Step 05 approval (before Step 06 lock):** Adding a new child test or withdrawing an existing one must keep `s05["test_periods"]` synchronized and recompute FM.060 `min(start) → max(end)` (re-opening Step 05 if an unapproved child test is added).
2. **Legacy bypass endpoints on Rev.02 enforced records:** Direct calls to `POST /samples/{id}/workflow/3`, `/workflow/9`, `/workflow/11`, `PUT /samples/{id}` (mutating `payment_status`, `draft_report_entry_type="actual"`, `animal_*`, `sample_status`), or `POST /samples/{id}/plan` must enforce the same Rev.02 gates (`403`/`409`) as the new `/lab-ops` routes.
3. **`animal_order` data & file leakage:** Non-Emine/non-SYSADMIN users (including `STUDY_DIRECTOR`, `TRM_KABUL`, `QA`, `SALES`) must see zero animal fields in `GET /samples`, `GET /samples/{id}`, `GET /lab-ops`, Excel export, and `GET /audit-logs`, and receive `403` on `GET /lab-ops/files/animal_*`.
4. **Concurrent multi-step edits & partial-upload validation:** Uploading only 1 of 2 cargo photos (Step 09), selecting `HAS_ISSUE` without uploading the 4th `animal_issue_report_doc` (Step 13B), clicking `Ödeme Tamamlandı` without `invoice_file` (Step 10), or clicking `Taslak Rapor Onaylandı` without `draft_customer_approval_doc` (Step 15B) must return `422` and leave step `done = False`; stale `revision` must return `409`.
5. **Capacity freedom in `StudyStatus.REPORTING`:** Once `POST /studies/{id}/complete` transitions a Rev.02 study to `REPORTING`, `scheduling_engine.py` and `capacity_service.py` must NOT treat it as occupying rabbit/guinea-pig rooms, water bath, or technician workload, while `quote_service.py` still blocks withdrawing it and `SampleRecord` displays `Devam Eden · Rapor Aşamasında` until Step 16B closes both to `COMPLETED`.

---

### Task 1: Permission Catalog, Animal-Order Redaction & Idempotent Role Migration

**Files:**
- Modify: `NanoGlp/backend/app/services/permission_catalog.py`
- Modify: `NanoGlp/backend/app/models/role_permission.py`
- Modify: `NanoGlp/backend/app/services/permission_redaction.py`
- Modify: `NanoGlp/backend/app/services/sample_tracking_xlsx.py`
- Modify: `NanoGlp/backend/app/services/audit_presenter.py`
- Create: `NanoGlp/backend/tests/test_lab_rev02_workflow.py`

**Interfaces:**
- Produces:
  - 9 new capability keys in `permission_catalog.CAPABILITY_DEFINITIONS` (`workflow.step_05_assign_sd`, `workflow.step_05_sd_dates`, `lab.ethics_approval`, `lab.animal_order_manage`, `planning.lab_manager_approve`, `report.koray_draft_dispatch`, `report.koray_draft_customer_approval`, `report.tby_final_sign`, `report.koray_final_dispatch`) + updated defaults (`TRM_KABUL`/`TRM_ACCEPTANCE` in `visibility.financials`; `STUDY_DIRECTOR` in `planning.prepare_schedule`).
  - `apply_lab_rev02_role_update(db: Session) -> None` in `role_permission.py` (invoked idempotently from `ensure_default_role_permissions`).
  - `visibility_flags(user)["animal_order"]` + `"animal_order"` redaction in `redact_sample_payload`, `redact_workflow_payload`, `assert_file_download_allowed`, `is_audit_entry_hidden`, and `sample_tracking_xlsx.py`.

- [ ] **Step 1: Write failing tests in `NanoGlp/backend/tests/test_lab_rev02_workflow.py`**
  - Test `test_01_catalog_defaults_and_idempotent_role_migration`: verifies all 9 new capability keys exist in `/api/v1/users/permission-catalog`, `TRM_KABUL` (Koray) & `GLP_LAB_MANAGER` (Emine) have `visibility.financials=True` while `STUDY_DIRECTOR`/`QA`/`TECHNICIAN` have `False`, `STUDY_DIRECTOR` has `planning.prepare_schedule=True` & `planning.lab_manager_approve=False`, `GLP_LAB_MANAGER` has `lab.animal_order_manage=True` & `planning.lab_manager_approve=True`, and re-running `ensure_default_role_permissions` preserves a custom admin edit.
  - Test `test_02_animal_order_full_redaction`: verifies `animal_consumable_status`, `animal_procurement_date`, legacy `workflow["3"]`, `lab_rev02.animal`, Excel animal columns, and Step 13 `AuditLog` rows are stripped for `SALES`, `TRM_KABUL`, `STUDY_DIRECTOR`, `QA` and preserved for `GLP_LAB_MANAGER` & `SYSADMIN`, and `assert_file_download_allowed` raises `403` for `animal_*` kinds.
- [ ] **Step 2: Run test to verify FAIL**
  - Run: `& 'C:\Users\Lenovo\Documents\GitHub\nanoglp_uat_d81d5ab\.uat_venv\Scripts\python.exe' -m unittest tests.test_lab_rev02_workflow -v`
- [ ] **Step 3: Implement catalog updates, idempotent migration, full `animal_order` redaction, Excel masking, and Turkish audit presenter labels**
  - Update `permission_catalog.py`, `role_permission.py`, `permission_redaction.py`, `sample_tracking_xlsx.py`, `audit_presenter.py`.
- [ ] **Step 4: Run tests to verify PASS**
  - Run `test_lab_rev02_workflow` + `test_tree_authorization` (all PASS).
- [ ] **Step 5: Commit**
  - `git commit -m "feat(auth): add Rev.02 lab capabilities, Koray financials, and Emine-only animal redaction"`

---

### Task 2: Sales & Sevkiyat Rev.02 (Step 05 Per-Test Months, FM.060 + Draft Study Plan DOCX, Step 09 Dual Cargo + Auto Edirne Date, Step 10 Payment Gate)

**Files:**
- Modify: `NanoGlp/backend/app/services/sales_ops_workflow.py`
- Modify: `NanoGlp/backend/app/services/fm060_sponsor_agreement.py`
- Modify: `NanoGlp/backend/app/services/study_plan_docx.py`
- Modify: `NanoGlp/backend/app/services/acute_docx.py`
- Modify: `NanoGlp/backend/app/services/sensitization_docx.py`
- Modify: `NanoGlp/backend/app/services/quote_service.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Test: `NanoGlp/backend/tests/test_lab_rev02_workflow.py`

**Interfaces:**
- Consumes: Task 1 capabilities (`workflow.step_05_assign_sd`, `workflow.step_05_sd_dates`, `workflow.step_05`, `visibility.financials`).
- Produces:
  - `init_rev02_sample_markers(db: Session, sample: SampleRecord)` — marks newly created root/child samples `lab_rev02.enforced = True` & `rev01.step_schema = "rev02"`.
  - `is_rev02_enforced(sample: SampleRecord, root_shipment: Optional[SampleShipment]) -> bool`.
  - `resolve_tentative_study_plan_months(db: Session, study: Study) -> Optional[Tuple[str, str]]` (returns `(start_mm_yyyy, end_mm_yyyy)` for that specific child/root sample if approved in Step 05, else `None`).
  - `is_root_payment_completed(db: Session, sample: SampleRecord) -> Tuple[bool, str]` (checks root Step 10 `payment_completed` + `invoice_file` on Rev.02; legacy-compatible on pre-Rev.02).

- [ ] **Step 1: Write failing tests in `test_lab_rev02_workflow.py`**
  - Test `test_03_step05_per_test_months_fm060_and_draft_study_plan_isolation`: multi-test sample (Irritation + Sensitization); Sales does NOT see Step 05 in `steps` (`visible_in_stepper=False`) but sees read-only `tentative_period_summary`; Emine assigns Ezgi (IC) + Selin (Sens); Ezgi enters `2027-02..2027-03`, Selin enters `2027-02..2027-05`; Emine returns one with reason (`RETURNED`), ÇY re-submits, Emine approves both → Step 05 `done=True`, FM.060 defaults get `02.2027` & `05.2027`, `planned_start`/`experiment_start_date`/`stored_status` stay untouched (`None`/`EXPECTED`), and Draft Study Plan DOCX Section 4 summary shows `02.2027`/`03.2027` for IC and `02.2027`/`05.2027` for Sens while keeping inner dates & reports exact! Also tests adding a new child test re-opens Step 05 before Step 06 lock.
  - Test `test_04_step09_dual_cargo_photos_auto_edirne_date_and_step10_payment`: uploading only `shipment_photo_inside` leaves Step 09 `done=False`; uploading `shipment_photo_outside` too completes cargo; Koray `edirne_receipt` auto-records `facility_today()` (ignoring any manual date passed on Rev.02) and sets `sample_status = "Edirne'de teslim alındı"` (NOT `"Kabul edildi"`); Step 10 opens right after Step 04 (before Step 09); partial payment sets `payment_completed=False`; clicking `payment_completed=True` without `invoice_file` returns `422`; with `invoice_file` sets `payment_completed=True`.
- [ ] **Step 2: Run test to verify FAIL**
- [ ] **Step 3: Implement Sales/Sevkiyat Rev.02 changes across `sales_ops_workflow.py`, `fm060_sponsor_agreement.py`, the 3 Study Plan DOCX builders, `quote_service.py`, and `endpoints/samples.py`**
- [ ] **Step 4: Run tests to verify PASS**
  - Run `test_lab_rev02_workflow`, `test_sales_ops_workflow_rev01`, `test_docx_isolation`, `test_quote_samples_hierarchy`.
- [ ] **Step 5: Commit**
  - `git commit -m "feat(sales-ops): add Step 05 per-test monthly approval, dual cargo photos, auto Edirne date, and Step 10 payment gate"`

---

### Task 3: Planning Approval (`ÇY → Emine`), `StudyStatus.REPORTING` & Capacity Safety

**Files:**
- Modify: `NanoGlp/backend/app/api/v1/planning.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/studies.py`
- Modify: `NanoGlp/backend/app/services/scheduling_engine.py`
- Modify: `NanoGlp/backend/app/services/quote_service.py`
- Modify: `NanoGlp/backend/app/services/sample_service.py`
- Test: `NanoGlp/backend/tests/test_lab_rev02_workflow.py` (and align any pre-existing planning-approval test if needed)

**Interfaces:**
- Consumes: Task 1 `planning.prepare_schedule`, `planning.lab_manager_approve`; Task 2 `is_rev02_enforced`.
- Produces:
  - `POST /api/v1/planning/schedule-study`: SD-scoped `DRAFT` creation (forbids SD planning someone else's study or reassigning `study_director_id` or `auto_approve=True`).
  - `POST /api/v1/planning/studies/{study_id}/approve`: requires `planning.lab_manager_approve` (`GLP_LAB_MANAGER`, `SYSADMIN`, `ADMIN`; `STUDY_DIRECTOR` gets `403`).
  - `POST /api/v1/planning/studies/{study_id}/request-revision`: `GLP_LAB_MANAGER` / `SYSADMIN` records reason (≥ 3 chars) in `study.dossier_metadata["schedule_review"]` + `AuditLog`.
  - `POST /api/v1/studies/{study_id}/complete`: transitions Rev.02 studies to `StudyStatus.REPORTING` (capacity released in `scheduling_engine.py`, withdrawal blocked in `quote_service.py`, `SampleRecord` shows `Rapor Aşamasında` under `ONGOING`).

- [ ] **Step 1: Write failing tests in `test_lab_rev02_workflow.py`**
  - Test `test_05_planning_sd_draft_emine_approve_and_reporting_capacity`: assigned ÇY creates `DRAFT` schedule (another ÇY gets `403`; assigned ÇY trying `/approve` gets `403`); Emine requests revision with reason → logged in `schedule_review`; ÇY replans; Emine approves → `APPROVED`; `POST /studies/{id}/complete` transitions Rev.02 study to `REPORTING` (NOT `COMPLETED`), `SampleRecord.status` stays `ONGOING` with `ongoing_phase_label == "Rapor Aşamasında"`, withdrawal is blocked (`409`), and scheduling a second study on the same dates does NOT hit capacity conflict from the `REPORTING` study!
- [ ] **Step 2: Run test to verify FAIL**
- [ ] **Step 3: Implement changes in `planning.py`, `studies.py`, `scheduling_engine.py`, `quote_service.py`, `sample_service.py`**
- [ ] **Step 4: Run tests to verify PASS**
  - Run `test_lab_rev02_workflow`, `test_raw_data_verification`, `test_sensitization_e2e`, `test_tree_authorization`, `test_manual_experiment_start`.
- [ ] **Step 5: Commit**
  - `git commit -m "feat(planning): enforce SD-draft to Lab-Manager approval and REPORTING status with capacity release"`

---

### Task 4: Lab Ops Workflow Engine (`lab_ops_workflow.py` Steps 11–16 + Legacy Bypass Guards)

**Files:**
- Create: `NanoGlp/backend/app/services/lab_ops_workflow.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Modify: `NanoGlp/backend/app/services/sample_service.py`
- Test: `NanoGlp/backend/tests/test_lab_rev02_workflow.py`

**Interfaces:**
- Consumes: Task 1 capabilities & redaction; Task 2 `is_rev02_enforced`, `is_root_payment_completed`; Task 3 `StudyStatus.REPORTING`.
- Produces:
  - `get_lab_ops_state(db, sample, user, perms) -> Dict[str, Any]`
  - `execute_lab_step(db, sample, user, perms, step_key, payload) -> Dict[str, Any]` (Steps `11`, `12`, `13`, `15`, `16`)
  - `upload_lab_file(db, sample, user, perms, step_key, kind, revision, filename, content) -> Dict[str, Any]`
  - `get_lab_file(db, sample, user, kind) -> Tuple[Path, str, str]`
  - REST routes under `/api/v1/samples/{sample_id}/lab-ops*`.

- [ ] **Step 1: Write failing tests in `test_lab_rev02_workflow.py`**
  - Test `test_06_full_lab_chain_steps_11_to_16_and_gates`:
    - Step 11 (`TRM Kabul`): blocked (`409`) before Step 09 Edirne receipt; Koray enters `test_item_code` + completes → `sample_status == "Kabul edildi"`, unlocks Step 12.
    - Step 12 (`Etik Kurul`): blocked before Step 11; In Vitro (`ISO_10993_5_CYTO`) & `NON-GLP` auto-skip (`not_applicable=True`); In Vivo GLP requires assigned ÇY `study_title` + `ethics_approval_doc` → unlocks Steps 13 & 14.
    - Step 13 (`Hayvan Siparişi & 3+1 Belge`): hidden from Koray/ÇY/Sales/QA (`animal` omitted + `403` on file download); Emine orders → uploads 3 docs → `HAS_ISSUE` without 4th doc returns `422` → uploads 4th `animal_issue_report_doc` → completes!
    - Step 15 (`Taslak Rapor` — Koray): blocked (`409`) while root Step 10 `payment_completed == False`; once Sales completes Step 10, Koray clicks 15A (`Taslak Rapor Gönderildi`), cannot complete 15B without `draft_customer_approval_doc` (`422`), uploads proof + completes 15B → `_customer_approval.approved == True`.
    - Step 16 (`Final Rapor`): blocked before 15B (`409`); SD + TBY + QA sign (distinct actors, `CY != QA`) → status `READY_FOR_DISPATCH`, study & sample NOT `COMPLETED` yet! → Koray clicks 16B (`Final Rapor Gönderildi`) → BOTH `SampleRecord.stored_status == "COMPLETED"` AND `Study.status == StudyStatus.COMPLETED`!
  - Test `test_07_legacy_bypass_guards_and_pre_rev02_grandfathering`: verifies legacy `/workflow/3`, `/workflow/9`, `/workflow/11`, `PUT /samples/{id}`, and `POST /samples/{id}/plan` cannot bypass Rev.02 locks on `enforced=True` records, while pre-Rev.02 records (`enforced=False`) continue working unblocked!
- [ ] **Step 2: Run test to verify FAIL**
- [ ] **Step 3: Implement `lab_ops_workflow.py`, mount routes in `endpoints/samples.py`, and add Rev.02 bypass guards in `endpoints/samples.py` + `sample_service.py`**
- [ ] **Step 4: Run tests to verify PASS**
  - Run `test_lab_rev02_workflow`, `test_sales_ops_workflow_rev01`, `test_sample_shipment`, `test_tree_authorization`, `test_system_audit_trail`.
- [ ] **Step 5: Commit**
  - `git commit -m "feat(lab-ops): implement Steps 11-16 sequential engine, Emine 3+1 animal docs, and Koray report dispatch"`

---

### Task 5: Frontend Two-Tab Drawer, `LabOpsWorkflow.jsx`, `SalesOpsWorkflow.jsx`, `Planning.jsx` & Unit Tests

**Files:**
- Modify: `NanoGlp/frontend/src/services/api.js`
- Create: `NanoGlp/frontend/src/utils/labDrawerHelpers.js`
- Create: `NanoGlp/frontend/src/components/LabOpsWorkflow.jsx`
- Modify: `NanoGlp/frontend/src/components/SalesOpsWorkflow.jsx`
- Modify: `NanoGlp/frontend/src/pages/SampleTracking.jsx`
- Modify: `NanoGlp/frontend/src/pages/Planning.jsx`
- Create: `NanoGlp/frontend/tests/lab-drawer-rev02.test.mjs`

**Interfaces:**
- Consumes: Task 2 & Task 4 `/sales-ops*` and `/lab-ops*` API payloads; Task 3 `/planning/studies/{id}/approve` & `/request-revision`.
- Produces:
  - `getDefaultDrawerTab({ user, sample, salesOps, labOps }) -> "sales" | "lab"` and `formatTentativeMonthRange(startYm, endYm)` in `labDrawerHelpers.js`.
  - `<LabOpsWorkflow sample={...} onSampleRefresh={...} onOpenPlanning={...} />` rendering Steps 11–16 with inline file preview modal and role-gated Step 13.
  - 2-tab drawer shell in `SampleTracking.jsx` with persistent read-only `Tahmini Analiz Dönemi` pill and pending-count badges.

- [ ] **Step 1: Write failing frontend unit tests in `NanoGlp/frontend/tests/lab-drawer-rev02.test.mjs`**
  - Tests `getDefaultDrawerTab` for Sales, Edirne roles (with/without pending Tab 1 action), child samples, and SYSADMIN.
  - Tests `formatTentativeMonthRange` (`"2027-02"`, `"2027-05"` → `"02.2027 – 05.2027"`), single-month & empty handling.
  - Tests static/contract assertions on `SalesOpsWorkflow.jsx` (Step 05 hidden when `visible_in_stepper === false`, dual cargo photo upload slots, auto-dated Edirne button without date input, Step 10 `Ödeme Tamamlandı`), `LabOpsWorkflow.jsx` (Step 13 strictly gated on `can_manage_animal_order`, 3+1 animal docs, `HAS_ISSUE` 4th doc, Koray Step 15/16 buttons), and `Planning.jsx` (Emine `approve` + `request-revision`, SD draft-only).
- [ ] **Step 2: Run test to verify FAIL**
  - Run: `cd C:\Users\Lenovo\Documents\GitHub\nanoglp_tree_auth_wt\NanoGlp\frontend; node --test tests/lab-drawer-rev02.test.mjs`
- [ ] **Step 3: Implement `api.js`, `labDrawerHelpers.js`, `LabOpsWorkflow.jsx`, `SalesOpsWorkflow.jsx`, `SampleTracking.jsx`, and `Planning.jsx`**
- [ ] **Step 4: Run ALL frontend tests + production build**
  - Run: `node --test tests/*.test.mjs` (all PASS) and `npm.cmd run build` (EXIT 0).
- [ ] **Step 5: Commit**
  - `git commit -m "feat(ui): build two-tab Sales/Lab drawer, LabOpsWorkflow (11-16), and Emine planning approval UI"`

---

### Task 6: Independent `pro` Code Review, Full Regression, 6-Role Live `8796` Browser E2E & `PROJECT_CONTEXT.md`

**Files:**
- Modify: any files flagged by independent code review
- Modify: `C:\Users\Lenovo\.gemini\antigravity\brain\ae728bac-ba9e-4457-a59a-001a7693a9b3\scratch\tree_auth_8796\seed_8796.py`
- Modify: `NanoGlp/docs/PROJECT_CONTEXT.md`

- [ ] **Step 1: Dispatch independent `pro` Code Reviewer** over `c04671a..HEAD`; fix every Critical, Important, and Minor finding with regression tests and commit fixes.
- [ ] **Step 2: Run full backend + frontend regression & Vite build** and confirm zero regressions.
- [ ] **Step 3: Re-seed isolated `8796` DB** (including a fresh Rev.02 multi-test demo sample + all 6 role accounts: `esra`, `emine`, `koray`, `ezgi`, `selin`, `umut`/`anoop`, `yigit` + `GLP2026-DEMO`), restart `http://127.0.0.1:8796`, and run live `browser` subagent (`Model: "flash"`) E2E across roles (verify strictly against `BROWSER_HOST_FACTS` + screenshot inspection).
- [ ] **Step 4: Update `NanoGlp/docs/PROJECT_CONTEXT.md`** with exact commits, test counts, 8796 E2E proof, and the explicit reminder note ("Koray Taslak Rapor Onayı ↔ Dijital Ham Veri Doğrulaması ilişkisi — sonradan tekrar değerlendirilecek"), commit cleanly, leave `http://127.0.0.1:8796` running, and report concise Turkish summary (NO push/merge to `main`).
