# NanoGLP System-Wide Audit Trail (`Denetim İzi`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a complete, human-readable, `SYSADMIN`-only system audit trail (`Denetim İzi`) that captures every data mutation (`Eski → Yeni`) and file export across NanoGLP, enforces strict `SYSADMIN`-only access on both `/audit-logs` and `/access-logs`, and provides person/study/module/category/date filtering plus a one-click drawer shortcut.

**Architecture:** Extend `AuditLog` with 6 nullable indexed metadata columns (auto-migrated cleanly on SQLite startup with a one-time `RolePolicyUpdate`-guarded metadata backfill), add a `ContextVar` + SQLAlchemy `before_flush` hybrid capture engine alongside enriched business-level `old_values → new_values` and export writers, format entries server-side via a Turkish presenter, expose `/api/v1/audit-logs` under a strict `require_strict_sysadmin` dependency, and surface `/audit-logs` in the React UI with `FilterDropdown` pickers and readable `Eski → Yeni` diff rows.

**Tech Stack:** Python 3, FastAPI, SQLAlchemy (SQLite WAL), Pydantic v2, `unittest` / `TestClient`, React 18, Vite, Tailwind CSS, Lucide React, Node `node:test` + `react-test-renderer`.

**Spec:** [2026-12-16-system-audit-trail-design.md](file:///C:/Users/Lenovo/Documents/GitHub/nanoglp_sales_filter_wt/NanoGlp/docs/superpowers/specs/2026-12-16-system-audit-trail-design.md)

## Global Constraints

- Strictly `SYSADMIN` only (`has_role(user, "SYSADMIN")`) on BOTH `/api/v1/audit-logs*` and `/api/v1/access-logs*`, and in UI menus/routes/shortcuts (`ADMIN`, `SALES`, `QA`, `STUDY_DIRECTOR`, `TFM`, `EXECUTIVE` get HTTP `403` and see nothing).
- Never mutate `nanolab_glp.db`, live uploads, or real users during testing; always use isolated temporary SQLite DBs and uploads.
- Preserve existing `audit_logs` historical rows (`old_values`, `new_values`, `reason`, `timestamp`) and operational tables intact; new columns are nullable and additive via `_ensure_sqlite_columns`.
- Never log sensitive values (`hashed_password`, `password`, `password_hash`, `smtp_password`, `token`, `access_token`, `refresh_token`, `secret`, `api_key`, `reset_token`) in plaintext.
- No update/delete endpoint for `audit_logs` (append-only integrity).
- Exclude inline OCR page thumbnails (`/pages/{page}/image`) and heartbeat/presence tables (`user_access_logs`, `user_activity_sessions`, `user_activity_opens`, `notifications`, `raw_data_compliance_alerts`, `role_policy_updates`) from ORM audit capture.
- Preserve `report_reconciliation.py` compatibility (`UPDATE_SAMPLE` keeps `new_values["changed"]`).

## Review Focus

1. **`TLP → GLP` rename continuity + deletion survival:** Filtering by `GLP2026-099` must return events recorded when the study only had `TLP2026-001`, AND filtering by `GLP2026-099` after `DELETE`/`BULK_DELETE` must still return its entire history without pulling in sibling child studies of a multi-test parent.
2. **Zero duplicate ORM spam & multi-flush safety:** `PUT /api/v1/samples/{id}` and Rev.01 `submit_step` (which flush both `SampleShipment` and synced `SampleRecord` columns) must produce clean business audit entries with real `old → new` values and NOT duplicate `ORM_UPDATE` noise in the same transaction.
3. **Sensitive secret redaction across explicit & ORM paths:** Updating a user's password or SMTP settings (`smtp_password`) must never leak hashes or plaintext passwords into `old_values`, `new_values`, or `reason`.
4. **Legacy row backward compatibility:** Pre-deploy `audit_logs` rows (including old `sample_sales_ops_rev01` full-JSON blobs and `NULL` metadata rows) must backfill safely once on startup without altering `old_values`/`new_values`/`reason`/`timestamp`, render clean Turkish `changes`, and survive later user deletion (`DELETE /api/v1/users/{id}`).
5. **Strict `SYSADMIN` isolation without breaking other admin tabs:** `ADMIN` must be blocked (`403` + hidden nav + route redirect) on `/audit-logs` and `/access-logs`, while existing `/restrictions` and `/users` behavior stays intact.

---

### Task 1: AuditLog Schema, Strict `SYSADMIN` Guards & Idempotent Historical Backfill

**Files:**
- Modify: `NanoGlp/backend/app/models/audit_log.py`
- Modify: `NanoGlp/backend/app/utils/security.py:265-274`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/access_logs.py:1-101`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/users.py:440-460`
- Modify: `NanoGlp/backend/app/main.py:68-110`
- Create: `NanoGlp/backend/app/services/audit_trail.py` (initial metadata classifier + `backfill_audit_log_metadata`)
- Modify: `NanoGlp/backend/tests/test_user_access_logs.py:160-169`
- Create: `NanoGlp/backend/tests/test_system_audit_trail.py`

**Interfaces:**
- Produces:
  - `AuditLog` columns: `actor_username`, `actor_name`, `study_code`, `request_code`, `category`, `module`.
  - `app.utils.security.require_strict_sysadmin(current_user: User = Depends(get_current_user)) -> User` (allows `has_role(current_user, "SYSADMIN")` only; raises `403` for `ADMIN` and all others).
  - `app.services.audit_trail.classify_audit_action(action: str, entity_name: str) -> tuple[str, str]` returning `(category, module)`.
  - `app.services.audit_trail.backfill_audit_log_metadata(db: Session) -> int` (guarded by `RolePolicyUpdate("audit-logs-metadata-backfill-v1")`, fills only the 6 new `NULL` columns without touching `old_values`/`new_values`/`reason`/`timestamp`).

- [ ] **Step 1: Write failing tests for strict `SYSADMIN` on `/access-logs` and `backfill_audit_log_metadata` + user deletion actor preservation**
  - Update `test_user_access_logs.py:161` to `expected = 200 if u.role.value == "SYSADMIN" else 403`.
  - In `tests/test_system_audit_trail.py`, add `test_01_metadata_backfill_and_user_deletion_preserves_actor` inserting legacy `AuditLog` rows (with `NULL` metadata columns) referencing an existing `User` and `SampleRecord`, running `backfill_audit_log_metadata(db)` twice (proving idempotency), asserting the 6 metadata columns are populated while `old_values`/`new_values`/`reason`/`timestamp` remain byte-for-byte identical, and asserting `DELETE /api/v1/users/{id}` preserves `actor_username`/`actor_name` after `user_id` becomes `None`.

- [ ] **Step 2: Run tests to verify they fail**
  - Run: `python -m unittest tests.test_user_access_logs tests.test_system_audit_trail -v`
  - Expected: FAIL (`ADMIN` currently gets 200 on `/access-logs`; `audit_trail` module and new `AuditLog` columns do not exist yet).

- [ ] **Step 3: Implement schema additions, `require_strict_sysadmin`, backfill, and `users.py` preservation**
  - Add the 6 nullable columns to `AuditLog` in `app/models/audit_log.py`.
  - Add `require_strict_sysadmin` in `app/utils/security.py` and switch `access_logs.py` (`list_access_logs`, `list_activity_presence`) to `Depends(require_strict_sysadmin)`.
  - Implement `classify_audit_action` and `backfill_audit_log_metadata` in `app/services/audit_trail.py` (resolving actor from `User`, codes from `SampleRecord`/`Study`/`Document`/JSON/reason without modifying raw columns).
  - Wire idempotent SQLite indexes (`ix_audit_logs_timestamp`, `ix_audit_logs_study_code`, `ix_audit_logs_request_code`, `ix_audit_logs_user_id`, `ix_audit_logs_category`, `ix_audit_logs_module`) and `backfill_audit_log_metadata(db)` into `app/main.py:_initialize_database`.
  - In `app/api/v1/endpoints/users.py:446` (before nulling `AuditLog.user_id`), backfill missing `actor_username`, `actor_name`, `user_email` from `target_user` on that user's audit rows.

- [ ] **Step 4: Run tests to verify Task 1 passes**
  - Run: `python -m unittest tests.test_user_access_logs tests.test_system_audit_trail tests.test_clean_pilot_startup -v`
  - Expected: PASS (all 3 suites green).

- [ ] **Step 5: Commit**
  - `git add` modified/created files and commit: `feat(audit): add AuditLog metadata columns, backfill, and strict SYSADMIN guard`.

---

### Task 2: Actor Context, Hybrid SQLAlchemy `before_flush` Hook & Secret Redaction

**Files:**
- Modify: `NanoGlp/backend/app/services/audit_trail.py`
- Modify: `NanoGlp/backend/app/utils/security.py` (`get_current_user` sets actor context)
- Modify: `NanoGlp/backend/app/main.py` (HTTP middleware resets actor context + registers ORM listener)
- Modify: `NanoGlp/backend/app/database.py` (registers `before_flush` listener on `Session`)
- Test: `NanoGlp/backend/tests/test_system_audit_trail.py`

**Interfaces:**
- Consumes: Task 1 `AuditLog` columns + `classify_audit_action`.
- Produces:
  - `set_audit_actor(user: Optional[User]) -> None` and `clear_audit_actor() -> None` (`ContextVar` backed).
  - `SENSITIVE_FIELDS: frozenset[str]` and `sanitize_audit_payload(value: Any) -> Any` (recursively redacting `hashed_password`, `password`, `password_hash`, `smtp_password`, `token`, `access_token`, `refresh_token`, `secret`, `api_key`, `reset_token`).
  - `extract_study_codes(session: Session, entity_name: str, entity_id: int, obj: Any = None, extra: Optional[dict] = None) -> tuple[Optional[str], Optional[str]]`.
  - `register_audit_listeners() -> None` (idempotent SQLAlchemy `before_flush` registration on `Session`).
  - `record_audit_event(db: Session, *, user: Optional[User], entity_name: str, entity_id: int, action: str, old_values=None, new_values=None, reason: str = "", study_code: Optional[str] = None, request_code: Optional[str] = None, category: Optional[str] = None, module: Optional[str] = None) -> AuditLog`.

- [ ] **Step 1: Write failing tests for ORM safety-net capture, explicit-log deduplication, and secret redaction**
  - In `tests/test_system_audit_trail.py`, add `test_02_hybrid_orm_capture_dedup_and_secret_redaction`:
    - Mutate an ORM model that has no explicit endpoint audit write (e.g. `Equipment` insert/update/delete, `NotificationSettings` `smtp_password` change, `User.hashed_password` change) with active actor context -> verify `ORM_CREATE`/`ORM_UPDATE`/`ORM_DELETE` rows are written with real `old_values`/`new_values`, actor populated, and ZERO plaintext password/hash/token values leaked (replaced by `"password_changed": True` or redacted).
    - Verify noisy tables (`UserAccessLog`, `UserActivitySession`, `Notification`) and auth-only `User` columns (`last_login_at`, `failed_login_attempts`, `locked_until`) do NOT trigger `ORM_UPDATE`.
    - Verify adding an explicit `AuditLog` alongside modifying `SampleRecord` in the same flush enriches the explicit row (`actor_name`, `study_code`, `category`, `module`) and produces ZERO duplicate `ORM_UPDATE` row for that entity.

- [ ] **Step 2: Run test to verify it fails**
  - Run: `python -m unittest tests.test_system_audit_trail.SystemAuditTrailTests.test_02_hybrid_orm_capture_dedup_and_secret_redaction -v`
  - Expected: FAIL (`register_audit_listeners` / `set_audit_actor` not implemented).

- [ ] **Step 3: Implement `audit_trail.py` actor context, sanitizer, `record_audit_event`, and `before_flush` listener**
  - Implement `ContextVar` actor storage, recursive `sanitize_audit_payload`, `EXCLUDED_TABLES`, `USER_NOISE_COLUMNS`, composite-PK safe `entity_id` resolution, session-scoped `session.info["_audited_entities"]` tracking cleared on `after_commit`/`after_rollback` so multi-flush transactions never double-log, and automatic enrichment of explicit `AuditLog` entries.
  - Wire `set_audit_actor(user)` in `security.py:get_current_user`, context cleanup middleware in `main.py`, and `register_audit_listeners()` on import in `database.py`.

- [ ] **Step 4: Run tests to verify Task 2 passes (and no regressions in Rev.01 / startup tests)**
  - Run: `python -m unittest tests.test_system_audit_trail tests.test_sales_ops_workflow_rev01 tests.test_clean_pilot_startup -v`
  - Expected: PASS.

- [ ] **Step 5: Commit**
  - Commit: `feat(audit): add ContextVar actor tracking, SQLAlchemy before_flush capture, and secret redaction`.

---

### Task 3: Business-Level `Eski → Yeni` Diffs & Complete Export Logging

**Files:**
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py` (`create_sample`, `update_sample`, `delete_sample`, `bulk_delete_samples`, `export_samples_xlsx`, file downloads)
- Modify: `NanoGlp/backend/app/services/sales_ops_workflow.py` (`_commit` compact structured diffs + `generate_step_06_agreement` export log)
- Modify: `NanoGlp/backend/app/api/v1/endpoints/equipment.py` (`POST /equipment`, `POST /rooms`)
- Modify: `NanoGlp/backend/app/api/v1/endpoints/personnel.py` (`POST /personnel`)
- Modify: `NanoGlp/backend/app/api/v1/endpoints/studies.py`, `fm084.py`, `raw_data_verification.py`, `cytotoxicity.py` (ensure all exports & full PDF downloads emit `category="EXPORT"` with `study_code` + `filename`, excluding `/pages/{page}/image` thumbnails)
- Test: `NanoGlp/backend/tests/test_system_audit_trail.py`

**Interfaces:**
- Consumes: Task 2 `record_audit_event`, `sanitize_audit_payload`.
- Produces:
  - Structured `old_values` & `new_values` field dicts on `CREATE_SAMPLE`, `UPDATE_SAMPLE` (keeping `new_values["changed"]` for `report_reconciliation.py`), `DELETE_SAMPLE`, `BULK_DELETE_SAMPLES` (one linked audit row per deleted sample + summary), and `sample_sales_ops_rev01` compact diffs.
  - Export audit actions (`category="EXPORT"`): `EXPORT_SAMPLES_EXCEL`, `EXPORT_STUDY_PLAN_DOCX`, `STUDY_DRAFT_REPORT_EXPORT`, `UNIFIED_DRAFT_REPORT_EXPORT`, `FM084_DRAFT_EXPORT`, `EXPORT_SPONSOR_AGREEMENT`, `EXPORT_DOCUMENT_DOWNLOAD`.

- [ ] **Step 1: Write failing tests for real `Eski → Yeni` sample/sales-ops diffs, per-record bulk delete history, and export logging**
  - In `tests/test_system_audit_trail.py`, add `test_03_business_diffs_and_export_logging`:
    - Create sample (`POST /samples`) -> verify `CREATE_SAMPLE` captures initial field values (`quote_no`, `sales_manager`, `glp_type`) and `request_code`.
    - Update `study_note` and `sales_manager` (`PUT /samples/{id}`) -> verify `UPDATE_SAMPLE` records exact `old_values` and `new_values` for both fields AND produces no duplicate `ORM_UPDATE`.
    - Assign official study code (`TLP...` -> `GLP2026-AUD1`) and submit Step 01 & cancel in Rev.01 -> verify compact structured field changes (no 20KB raw `rev01` blob) and both `study_code` + `request_code` populated.
    - Call `GET /api/v1/samples/export.xlsx` and `GET /api/v1/samples/{id}/sales-ops/files/{kind}` -> verify `EXPORT_SAMPLES_EXCEL` (with `row_count`, `filename`) and `EXPORT_DOCUMENT_DOWNLOAD` (`category="EXPORT"`, `study_code`) are logged.
    - Bulk delete the sample (`POST /api/v1/samples/bulk-delete`) -> verify `BULK_DELETE_SAMPLES` preserves `study_code="GLP2026-AUD1"` and `request_code` with pre-delete snapshot in `old_values`.
    - Create equipment (`POST /api/v1/equipment/equipment`) and room (`POST /api/v1/equipment/rooms`) -> verify `CREATE_EQUIPMENT` / `CREATE_ROOM` logged.

- [ ] **Step 2: Run test to verify it fails**
  - Run: `python -m unittest tests.test_system_audit_trail.SystemAuditTrailTests.test_03_business_diffs_and_export_logging -v`
  - Expected: FAIL (`UPDATE_SAMPLE` lacks `old_values`, `export.xlsx` writes no audit log, `sales_ops` writes raw blob).

- [ ] **Step 3: Enrich business writers and export endpoints**
  - Snapshot `old_values` before `apply_field_updates` in `samples.py:update_sample` (and for propagated related samples) and record exact changed `old_values` + `new_values` (retaining `changed`, `study_changed`, `propagated_to`).
  - Enrich `create_sample`, `delete_sample`, `bulk_delete_samples` (emit per-record `DELETE_SAMPLE` or linked entries with `study_code` + `request_code` + deleted summary while keeping `BULK_DELETE_SAMPLES` action compatibility with existing `test_08`!).
  - Add `_diff_rev01_states(old_rev, new_rev)` in `sales_ops_workflow.py` so `_commit` stores clean flat diff dicts (`old_values`, `new_values`) instead of dumping full `rev01` JSON.
  - Add `EXPORT_SAMPLES_EXCEL` to `export_samples_xlsx`, `EXPORT_SPONSOR_AGREEMENT` to `generate_step_06_agreement`, and `EXPORT_DOCUMENT_DOWNLOAD` to full-document download endpoints (`sales-ops/files/{kind}`, `shipment/files/{kind}`, `shipment/customer-documents/{document_id}`, `samples/{id}/documents/{doc_id}/source`, `acute/sensitization/cytotoxicity` source downloads, `raw-verification/scan-batches/{batch_id}/pdf`, `fm084/{doc_id}/pdf`).
  - Add explicit `AuditLog` writes to `equipment.py` and `personnel.py` `POST` routes.

- [ ] **Step 4: Run tests to verify Task 3 passes**
  - Run: `python -m unittest tests.test_system_audit_trail tests.test_sales_ops_workflow_rev01 tests.test_sample_tracking_export -v` (or relevant export tests)
  - Expected: PASS.

- [ ] **Step 5: Commit**
  - Commit: `feat(audit): record structured old->new diffs and complete export/download audit logs`.

---

### Task 4: Human-Readable Turkish Presenter & Strict `SYSADMIN` `/api/v1/audit-logs` API

**Files:**
- Create: `NanoGlp/backend/app/services/audit_presenter.py`
- Create: `NanoGlp/backend/app/api/v1/endpoints/audit_logs.py`
- Modify: `NanoGlp/backend/app/api/v1/api.py` (mount `audit_logs.router`)
- Test: `NanoGlp/backend/tests/test_system_audit_trail.py`

**Interfaces:**
- Consumes: Task 1 `require_strict_sysadmin` & `AuditLog` schema; Task 2–3 `AuditLog` entries.
- Produces:
  - `present_audit_logs(db: Session, rows: list[AuditLog]) -> list[dict]` returning `{ id, timestamp, actor, study_code, request_code, module, module_label, category, category_label, action, action_label, summary, reason, changes: [{ field, label, old, new }], entity_name, entity_id, raw_old_values, raw_new_values }`.
  - `GET /api/v1/audit-logs` (strict `SYSADMIN`, query params: `user_id`, `actor`, `study_code`, `category`, `module`, `include_auth=false`, `date_from`, `date_to`, `q`, `page=1`, `page_size=50`).
  - `GET /api/v1/audit-logs/filters` (strict `SYSADMIN`, returns `{ users: [...], studies: [...], categories: [...], modules: [...] }`).

- [ ] **Step 1: Write failing API + presenter tests covering RBAC, Turkish diffs, legacy `rev01` blobs, `TLP ↔ GLP` continuity, and all filters**
  - In `tests/test_system_audit_trail.py`, add `test_04_audit_logs_api_strict_rbac_filters_and_turkish_presenter`:
    - Verify `401` unauthenticated; `403` for `ADMIN`, `SALES`, `SALES_SUPPORT`, `STUDY_DIRECTOR`, `QA`, `TFM`, `EXECUTIVE` on BOTH `/api/v1/audit-logs` and `/api/v1/audit-logs/filters`; `200` for `SYSADMIN`.
    - Verify `study_code=GLP2026-AUD1` returns events from when it was `TLP...`, when renamed, when edited, when exported, AND after deletion — without leaking unrelated sibling child study events.
    - Verify `user_id` / `actor`, `category=EXPORT`, `module=SAMPLES`, `date_from`/`date_to` (Istanbul timezone boundary), `include_auth=false` vs `true`, and `q` search work accurately.
    - Verify `changes` array translates `study_note` -> `"Çalışma Notu"`, `None` -> `"Boş"`, ISO dates -> `"GG.AA.YYYY"`, and also extracts readable `changes` from a legacy full-JSON `sample_sales_ops_rev01` row.

- [ ] **Step 2: Run test to verify it fails**
  - Run: `python -m unittest tests.test_system_audit_trail.SystemAuditTrailTests.test_04_audit_logs_api_strict_rbac_filters_and_turkish_presenter -v`
  - Expected: FAIL (`404 Not Found` on `/api/v1/audit-logs`).

- [ ] **Step 3: Implement `audit_presenter.py`, `endpoints/audit_logs.py`, and mount in `api.py`**
  - Implement comprehensive Turkish dictionaries (`ACTION_LABELS`, `CATEGORY_LABELS`, `MODULE_LABELS`, `FIELD_LABELS`, `STATUS_VALUE_LABELS`), value formatters, legacy `rev01` step differ, batch lookup maps (`User`, `SampleRecord`, `Study`), and plain-Turkish summary builder in `audit_presenter.py`.
  - Implement `GET /api/v1/audit-logs` (with safe `TLP ↔ GLP` code pair expansion that excludes sibling child records of multi-test parents, Istanbul timezone boundaries matching `access_logs.py`, and `include_auth` filtering) and `GET /api/v1/audit-logs/filters` in `endpoints/audit_logs.py`, mounted in `api.py`.

- [ ] **Step 4: Run tests to verify Task 4 passes**
  - Run: `python -m unittest tests.test_system_audit_trail tests.test_sales_ops_workflow_rev01 tests.test_user_access_logs -v`
  - Expected: PASS.

- [ ] **Step 5: Commit**
  - Commit: `feat(audit): add Turkish diff presenter and strict SYSADMIN /api/v1/audit-logs API`.

---

### Task 5: Strict `SYSADMIN` Frontend Navigation, `AuditLogs.jsx`, Drawer Shortcut & Live Verification

**Files:**
- Modify: `NanoGlp/frontend/src/services/api.js` (`getAuditLogs`, `getAuditLogFilters`)
- Modify: `NanoGlp/frontend/src/state/AuthContext.jsx` (expose `isStrictSysAdmin = hasRole('SYSADMIN')`)
- Modify: `NanoGlp/frontend/src/components/ProtectedRoute.jsx` (support `strictSysadminOnly`)
- Modify: `NanoGlp/frontend/src/components/Sidebar.jsx` (add `/audit-logs` `Denetim İzi`, mark both `/access-logs` and `/audit-logs` as `strictSysadminOnly: true`)
- Modify: `NanoGlp/frontend/src/components/UntitledShell.jsx` (honor `strictSysadminOnly` via `isStrictSysAdmin`)
- Modify: `NanoGlp/frontend/src/pages/AccessLogs.jsx` (check `isStrictSysAdmin`)
- Modify: `NanoGlp/frontend/src/App.jsx` (mount `/audit-logs` and switch `/access-logs` to `<ProtectedRoute strictSysadminOnly>`)
- Create: `NanoGlp/frontend/src/pages/AuditLogs.jsx`
- Modify: `NanoGlp/frontend/src/pages/SampleTracking.jsx` (add `isStrictSysAdmin` `Denetim İzi` drawer header shortcut -> `/audit-logs?study_code=...`)
- Modify: `NanoGlp/frontend/tests/access-logs.test.mjs` (update line 40: `allowed = role === 'SYSADMIN'`, include `/audit-logs` check)
- Create: `NanoGlp/frontend/tests/audit-logs.test.mjs`

**Interfaces:**
- Consumes: Task 4 `GET /api/v1/audit-logs` & `GET /api/v1/audit-logs/filters`; existing `FilterDropdown` component.
- Produces:
  - `getAuditLogs(params)` and `getAuditLogFilters()` in `api.js`.
  - `isStrictSysAdmin` on `useAuth()`.
  - `/audit-logs` page (`AuditLogs.jsx`) with URL `?study_code=` support, person/study/category/module `FilterDropdown`s, Istanbul date presets, readable `Eski → Yeni` cards, clickable actor/study filter pills, optional `"Teknik detay"` toggle, and pagination.
  - `[data-testid="drawer-audit-trail-btn"]` in `SampleTracking.jsx` (only rendered when `isStrictSysAdmin`).

- [ ] **Step 1: Write failing frontend tests (`tests/audit-logs.test.mjs` + updated `tests/access-logs.test.mjs`)**
  - Update `tests/access-logs.test.mjs:40` to `const allowed = role === 'SYSADMIN';` and pass `strictSysadminOnly: true` to `Guard` (asserting `ADMIN` is blocked from BOTH `/access-logs` and `/audit-logs` in `Sidebar` and `Guard`).
  - Create `tests/audit-logs.test.mjs` testing:
    - `SYSADMIN` renders `/audit-logs` with filters, Turkish summary, `Eski → Yeni` diff table (`Çalışma Notu: Boş → Güncel not`), clickable study/actor pills, `"Teknik detay"` toggle, and pagination; `ADMIN` and `SALES` trigger zero API calls.
    - Opening `/audit-logs?study_code=GLP2026-059` pre-populates the study filter in the API request.
    - `SampleTracking` drawer displays `[data-testid="drawer-audit-trail-btn"]` ONLY for `SYSADMIN` (hidden for `ADMIN` and `SALES`) and navigates to `/audit-logs?study_code=...`.

- [ ] **Step 2: Run frontend tests to verify they fail**
  - Run: `node --test tests/access-logs.test.mjs tests/audit-logs.test.mjs`
  - Expected: FAIL (`AuditLogs.jsx` missing, `ADMIN` still allowed in `Sidebar`/`ProtectedRoute`).

- [ ] **Step 3: Implement strict `SYSADMIN` frontend guards, `AuditLogs.jsx`, and drawer shortcut**
  - Add `getAuditLogs`, `getAuditLogFilters` to `api.js`.
  - Add `isStrictSysAdmin` to `AuthContext.jsx`; wire `strictSysadminOnly` in `ProtectedRoute.jsx`, `Sidebar.jsx`, `UntitledShell.jsx`, `AccessLogs.jsx`, `App.jsx`.
  - Build `AuditLogs.jsx` using `FilterDropdown` for Kişi / Çalışma / İşlem Türü / Modül, Istanbul date range + quick presets (`Bugün`, `Son 7 Gün`, `Son 30 Gün`, `Tümü`), `Oturum olaylarını göster` toggle, readable timeline cards with inline `Eski → Yeni` tables and expandable `"Teknik detay"`, and pagination.
  - Add `data-testid="drawer-audit-trail-btn"` in `SampleTracking.jsx` drawer header (visible only when `isStrictSysAdmin && drawerId !== 'new' && detail`).

- [ ] **Step 4: Run ALL frontend & backend tests, rebuild dist, restart 8797, and verify live in browser**
  - Run: `node --test tests\*.test.mjs` (all pass), `npm.cmd run build` (clean build).
  - Run: full backend regression (`test_system_audit_trail`, `test_sales_ops_workflow_rev01`, `test_user_access_logs`, `test_clean_pilot_startup`).
  - Restart local preview server on `http://127.0.0.1:8797` and verify live in real browser (`admin`/`SYSADMIN` sees `Denetim İzi` & `Giriş / Çıkış Kayıtları`, filters by person & study, sees real `Eski → Yeni` diffs, jumps from drawer shortcut; `ilknur.toklu`/`SALES` sees neither menu item and is redirected from `/audit-logs` and `/access-logs`; 0 console errors, 0 HTTP >= 400 errors).

- [ ] **Step 5: Final Code Review & Commit**
  - Dispatch a fresh `research` subagent (`requesting-code-review`) to audit the full diff against the spec & GLP security rules, fix any findings, and commit cleanly on `feat/sales-manager-column-and-filter`.
