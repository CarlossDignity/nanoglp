# Tree-Based Authorization & Per-User Capability Overrides Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native, previously selected by user) or superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace NanoGLP's flat role management and hardcoded `has_role(...)` action checks with an arbitrary-depth organizational tree (`Departments → Groups → Users`), a single-source 9-screen + 36-capability catalog, per-user 3-state (`INHERIT / ALLOW / DENY`) overrides, and defense-in-depth server-side data redaction.

**Architecture:** Extend `RolePermission` with additive nullable tree & capability columns (`parent_role_code`, `node_type`, `sort_order`, `capability_permissions`) and `User` with `custom_capability_permissions` (`ALLOW | DENY`), preserving `user_role_memberships` for multi-group membership and zero live-DB disruption. Centralize all 36 capabilities in `backend/app/services/permission_catalog.py`, resolve effective permissions in `enrich_user_with_permissions`, enforce capabilities and server-side redaction across backend endpoints, and drive the new `Yetki Ağacı` UI in `UserManagement.jsx` dynamically from `GET /api/v1/users/permission-catalog`.

**Tech Stack:** FastAPI, SQLAlchemy 2.x, SQLite (additive `_ensure_sqlite_columns`), Pydantic v2, React 18, Vite, Tailwind CSS, Python `unittest`, Node `node:test`.

**Spec:** `NanoGlp/docs/superpowers/specs/2026-12-18-tree-authorization-design.md` (`f6f5283` / updated spec commit)

## Global Constraints
- Live SQLite safety (`AGENTS.md`): `_initialize_database()` MUST NOT modify existing live `users`, passwords, role assignments, or customized `role_permissions.screen_permissions`, and MUST NOT seed new rows during `is_production=True` startup. Missing default nodes (`DEPT_*`, `SALES_MANAGER`) and `NULL` `capability_permissions` merge in-memory via `get_role_permission_map(db)` and materialize on demand via `ensure_default_role_permissions(db)`.
- Non-cascading tree: `parent_role_code` is organizational only; `DEPARTMENT` permissions apply exclusively to users directly attached to that `DEPARTMENT` node.
- Strict `SYSADMIN` authority: Tree/role CRUD (`POST/PUT/DELETE /users/roles`) and modifying `custom_capability_permissions` require strict `has_role(actor, "SYSADMIN")` (NOT legacy `ADMIN`, NOT non-admin `users: WRITE`).
- Preserved destructive guard: `require_yigit_kadir` on `POST /studies/reset-all-data` and `DELETE /studies/{study_id}` remains untouched.
- Preserved GLP invariants: `studies.raw_data_entry` (operators, excluding `GLP_LAB_MANAGER`/`QA`) and `studies.raw_data_verify` (second-person reviewers, excluding operators/`GLP_LAB_MANAGER`) stay distinct; `glp.sd_sign` / `glp.qa_sign` default OFF for `SYSADMIN`/`ADMIN` and preserve `_owns_director_assignment`, `not has_role(user, "TFM")`, and `CY != KG`; Step 08 dual-person shipment rule and `User.with_role(...)` scheduling pools remain intact.
- Screen vs. capability precedence: `WRITE` capabilities require owning screen `WRITE` (`studies.raw_data_entry` allows `studies == "WRITE"` OR `my_tasks == "WRITE"`); `READ` capabilities require `!= "NONE"` (including `is_read_only=True`); `ANY_NON_NONE` (`sample.assign_study_code`) requires `samples != "NONE"`.
- Full auditability: Every role/tree mutation and `custom_capability_permissions` edit records `AuditLog` with `old_values` and `new_values`.

## Review Focus
1. **Legacy DB upgrade with `NULL` new columns:** Existing SQLite rows created before this feature have `parent_role_code=NULL`, `node_type=NULL`, `capability_permissions=NULL`, `custom_capability_permissions=NULL`; upgrading must preserve 100% of existing permissions without raising `TypeError`/`AttributeError` or losing access.
2. **Multi-group union + `DENY` precedence (Selin Balcan scenario):** A user in 2+ groups (`STUDY_DIRECTOR` + `QA`, or `SALES` + `SALES_MANAGER`) gets union of group defaults, and a personal `"DENY"` must override `"True"` even when multiple groups grant that capability.
3. **Explicit `samples: NONE` personal close vs. `_session_user`:** Setting `custom_screen_permissions={"samples": "NONE"}` must NOT be silently overwritten back to `"READ"` in `/auth/login` or `/auth/me`.
4. **Secondary-endpoint redaction leaks & Step 04 non-deadlock:** Hiding `visibility.financials`, `visibility.customer_contact`, `visibility.commercial_docs`, or `visibility.sales_notes` must redact `/samples`, `/samples/{id}/sales-ops-workflow`, `/samples/{id}/shipment`, `/samples/export.xlsx`, `/documents`, `/studies`, and delegated `/audit-logs`, return `403` on protected downloads/writes, and allow Step 04 Istanbul arrival/photo saving when `visibility.financials=False` without erasing DB payment data.
5. **Cycle prevention & non-SYSADMIN escalation blocking:** Reject self-parenting or descendant-parenting cycles (`400`), reject deleting nodes with children or members (`400`), allow non-SYSADMIN `users: WRITE` profile updates when `custom_capability_permissions` is omitted/unchanged while returning `403` on any attempted change, and prevent `SYSADMIN` self-lockout of `users: WRITE` / `visibility.audit_logs`.

---

### Task 1: Single-Source Permission Catalog & Additive Data Model

**Files:**
- Create: `NanoGlp/backend/app/services/permission_catalog.py`
- Modify: `NanoGlp/backend/app/models/role_permission.py`
- Modify: `NanoGlp/backend/app/models/user.py`
- Modify: `NanoGlp/backend/app/schemas/user.py`
- Test: `NanoGlp/backend/tests/test_tree_authorization.py`

**Interfaces:**
- Produces (`permission_catalog.py`):
  - `CAPABILITY_CATEGORIES: list[dict]` (3 categories: `sales_workflow`, `planning_lab`, `data_visibility`)
  - `CAPABILITY_DEFINITIONS: list[dict]` (36 keys, each with `key`, `category`, `label`, `description`, `parent_screen`, `parent_screens` (optional tuple), `access_mode` (`"WRITE"|"READ"|"ANY_NON_NONE"`), `kind` (`"workflow"|"action"|"visibility"`), `default_roles: frozenset[str]`)
  - `CAPABILITY_BY_KEY: dict[str, dict]`
  - `VALID_CAPABILITY_KEYS: frozenset[str]`
  - `VALID_CAPABILITY_OVERRIDES = ("ALLOW", "DENY")`
  - `DEFAULT_DEPARTMENT_NODES: list[dict]` (`DEPT_MANAGEMENT`, `DEPT_SALES`, `DEPT_PLANNING_INTAKE`, `DEPT_LAB`, `DEPT_REPORTING`, `DEPT_SYSTEM`, `DEPT_LEGACY`)
  - `DEFAULT_ROLE_TREE_META: dict[str, dict]` (maps every default role code to `parent_role_code`, `node_type`, `sort_order`)
  - `default_capabilities_for_role(role_code: str) -> dict[str, bool]`
  - `normalize_role_capabilities(raw: dict | None, role_code: str) -> dict[str, bool]`
  - `normalize_custom_capabilities(raw: dict | None) -> dict[str, str]`
  - `get_permission_catalog_payload() -> dict`
- Produces (`models/role_permission.py`):
  - `RolePermission` columns: `parent_role_code`, `node_type`, `sort_order`, `capability_permissions`
  - `DEFAULT_ROLE_PERMISSIONS` includes `SALES_MANAGER` and `samples: "READ"` on `TECHNICIAN`/`TECH`/`VET`/`ANALYST`
  - `get_role_permission_map(db)` returns normalized tree metadata + capabilities for all DB rows + missing defaults (including `DEPT_*` and `SALES_MANAGER`) without writing to DB
  - `ensure_default_role_permissions(db)` inserts missing defaults and backfills `NULL` `parent_role_code`/`node_type`/`sort_order` only when `NULL`
- Produces (`models/user.py`, `schemas/user.py`):
  - `User.custom_capability_permissions` JSON column
  - `UserCreate`/`UserUpdate` accept `custom_capability_permissions: Optional[Dict[str, Literal["ALLOW", "DENY"]]]`
  - `UserOut` exposes `custom_capability_permissions`, `inherited_screen_permissions`, `inherited_capabilities`, `effective_capabilities`
  - `RolePermissionCreate`/`RolePermissionUpdate`/`RolePermissionOut` expose `parent_role_code`, `node_type`, `sort_order`, `capability_permissions`

- [ ] **Step 1: Write failing unit tests in `test_tree_authorization.py` for Task 1**
  - `test_01_catalog_integrity_and_backwards_compatible_defaults`: verifies 9 screens + 36 unique capability keys, all `parent_screen` values valid, `SALES_MANAGER` defaults, `GLP_LAB_MANAGER` excluded from `studies.raw_data_entry` & `studies.raw_data_verify`, `SYSADMIN`/`ADMIN` excluded from `glp.sd_sign` & `glp.qa_sign`, `ADMIN` excluded from `visibility.audit_logs`, and `normalize_role_capabilities(None, "GLPTOTLP")["sample.assign_study_code"] is True`.
  - `test_02_legacy_null_columns_upgrade_and_non_seeding_prod_map`: simulates a pre-upgrade SQLite DB row with `NULL` `parent_role_code`/`node_type`/`capability_permissions` and asserts `get_role_permission_map` returns full normalized defaults without mutating DB rows.
- [ ] **Step 2: Run test to verify RED**
  - Run: `python -m unittest tests.test_tree_authorization.TreeAuthorizationCatalogTests -v`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'app.services.permission_catalog'`).
- [ ] **Step 3: Implement `permission_catalog.py`, model columns, `role_permission.py` updates, and `schemas/user.py`**
- [ ] **Step 4: Run test to verify GREEN**
  - Expected: PASS (2/2).
- [ ] **Step 5: Commit**
  - `git commit -m "feat(auth): add single-source permission catalog and tree schema columns"`

---

### Task 2: Effective Permission Engine, `_session_user` Fix & Auth Tree API

**Files:**
- Modify: `NanoGlp/backend/app/utils/security.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/auth.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/users.py`
- Test: `NanoGlp/backend/tests/test_tree_authorization.py`

**Interfaces:**
- Consumes: `permission_catalog.py`, `models/role_permission.py`, `models/user.py`, `schemas/user.py`
- Produces (`utils/security.py`):
  - `enrich_user_with_permissions(user: User, db: Session) -> User`: sets `inherited_screen_permissions`, `screen_permissions`, `inherited_capabilities`, `effective_capabilities` (union across `user.roles` + `ALLOW`/`DENY` overrides where `DENY` beats all groups; `SYSADMIN` retains `users="WRITE"`, `visibility.audit_logs=True`, `sample.delete=True` without forcing `glp.sd_sign`/`glp.qa_sign`).
  - `has_capability(user: Optional[User], cap_key: str, *, require_screen: bool = True) -> bool`: evaluates `effective_capabilities[cap_key]` AND (when `require_screen=True`) screen precedence (`WRITE`, `READ`, `ANY_NON_NONE`, or `parent_screens` OR-check for `studies.raw_data_entry`/`visibility.audit_logs`).
  - `require_capability(cap_key: str)` FastAPI dependency factory returning `current_user` or raising `403`.
- Produces (`api/v1/endpoints/users.py`):
  - `GET /api/v1/users/permission-catalog` (any authenticated user)
  - `GET /api/v1/users/auth-tree` (`require_user_admin`) -> recursive tree (`DEPT_LEGACY` omitted unless it has assigned users or custom child groups), `catalog`, `users`
  - `POST/PUT/DELETE /api/v1/users/roles*` upgraded to `require_strict_sysadmin`, supporting `parent_role_code` cycle check (`400`), child/member delete guard (`400`), `node_type`, `sort_order`, `capability_permissions`, and full `AuditLog`
  - `POST/PUT /api/v1/users*` supporting `custom_capability_permissions` with strict `SYSADMIN` guard (non-SYSADMIN `users: WRITE` allowed when omitted/unchanged, `403` when modified) + `AuditLog` diff

- [ ] **Step 1: Write failing tests in `test_tree_authorization.py` for Task 2**
  - `test_03_multi_group_union_allow_and_deny_precedence`: Selin (`STUDY_DIRECTOR` + `QA`) union + personal `DENY` overriding both groups; Umut (`PLANNING_COORDINATOR` + `ALLOW sample.assign_study_code`) vs Anoop (`PLANNING_COORDINATOR` + `ALLOW planning.prepare_schedule` + `planning: WRITE`).
  - `test_04_samples_none_override_not_clobbered_by_session_user`: user with `custom_screen_permissions={"samples": "NONE"}` logs in and calls `/auth/me`; asserts `screen_permissions["samples"] == "NONE"` and `"samples" not in allowed_menus`.
  - `test_05_auth_tree_crud_cycle_guard_and_strict_sysadmin_boundary`: creates department/group, rejects self/descendant cycle (`400`), rejects deleting parent with children or members (`400`), verifies legacy `ADMIN` and non-SYSADMIN `users: WRITE` get `403` on `/users/roles` and on changing `custom_capability_permissions` while unchanged profile update succeeds, verifies `AuditLog` records diffs.
- [ ] **Step 2: Run tests to verify RED**
- [ ] **Step 3: Implement `security.py`, `auth.py`, and `users.py` changes**
- [ ] **Step 4: Run Task 2 tests + existing `test_multiple_user_roles.py` + `test_user_access_logs.py` to verify GREEN**
- [ ] **Step 5: Commit**
  - `git commit -m "feat(auth): implement capability engine, auth-tree endpoints, and strict SYSADMIN guards"`

---

### Task 3: Migrate Enforcement Gates Across Sample, Workflow, Planning, Lab & Audit Endpoints

**Files:**
- Modify: `NanoGlp/backend/app/services/sample_service.py`
- Modify: `NanoGlp/backend/app/services/sample_access.py`
- Modify: `NanoGlp/backend/app/services/sales_ops_workflow.py`
- Modify: `NanoGlp/backend/app/services/sample_shipment.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Modify: `NanoGlp/backend/app/api/v1/planning.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/studies.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/fm084.py`
- Modify: `NanoGlp/backend/app/services/fm092.py`
- Modify: `NanoGlp/backend/app/services/raw_data_verification.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/restrictions.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/equipment.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/capacity.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/audit_logs.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/access_logs.py`
- Test: `NanoGlp/backend/tests/test_tree_authorization.py`

**Interfaces:**
- Consumes: `has_capability`, `require_capability` from `app.utils.security`
- Produces:
  - `sample_service.sample_permissions(user)` & `sample_access.tracking_permissions(user)` compute all boolean flags (`can_create`, `can_edit_sales`, `can_edit_trm`, `can_delete`, `can_assign_study_code`, `can_edit_request_code`, `can_withdraw_test`, `can_add_quote_sample`, `can_edit_notes`, `can_cancel`, `can_export_excel`, `can_plan`, `can_preview`, `can_confirm_sales_delivery`, `can_confirm_sd_qa_delivery`) from `has_capability(user, ...)`.
  - `sales_ops_workflow.role_flags(user, sample_permissions)` maps each step `01`–`10` directly to `workflow.step_*`, `sample.cancel`, `sample.assign_study_code`.
  - `sample_service.py` splits `study_note` out of `SALES_FIELDS` to check `sample.edit_notes` + `visibility.sales_notes`.
  - `samples.py` gates `/export` on `sample.export_excel`, cancel/delete/tests/codes/steps on their exact capabilities.
  - `planning.py`, `restrictions.py`, `equipment.py`, `capacity.py`, `studies.py`, `fm084.py`, `fm092.py`, `raw_data_verification.py` use capability checks while preserving GLP role-separation invariants (`raw_data_entry` vs `raw_data_verify`, `CY != KG`, `_owns_director_assignment`, `not has_role(user, "TFM")`, `require_yigit_kadir` on `/studies/reset-all-data` and `DELETE /studies/{id}`, and `User.with_role(...)` scheduling pools).
  - `audit_logs.py` & `access_logs.py` gate on `require_capability("visibility.audit_logs")`.

- [ ] **Step 1: Write failing integration tests in `test_tree_authorization.py` for Task 3**
  - `test_06_per_user_capability_allow_and_deny_enforced_end_to_end`:
    - `PLANNING_COORDINATOR` user Umut with `ALLOW sample.assign_study_code` can assign official study code; sibling `PLANNING_COORDINATOR` user Anoop without it gets `403`.
    - Anoop with `ALLOW planning.prepare_schedule` + `planning: WRITE` can preview/plan; Umut gets `403`.
    - `SALES` user Esra with `DENY sample.cancel` gets `403` on cancel while `SALES` user İlknur succeeds; `SALES_SUPPORT` can edit `study_note` via `sample.edit_notes`.
    - `SALES` user with `DENY sample.export_excel` gets `403` on `/samples/export`.
    - `QA` (`studies: READ`) with `studies.report_export` can access report export without `403` from `require_management_write`, while `GLP_LAB_MANAGER` stays blocked from raw-data entry & review unless explicitly overridden, and `require_yigit_kadir` still blocks another `SYSADMIN` on `POST /studies/reset-all-data`.
- [ ] **Step 2: Run test to verify RED**
- [ ] **Step 3: Refactor enforcement gates cleanly across listed backend modules**
- [ ] **Step 4: Run Task 3 tests + existing backend regression suite (`test_sales_ops_workflow_rev01`, `test_quote_samples_hierarchy`, `test_raw_data_verification`, `test_study_approvals`, `test_system_audit_trail`, `test_fm084`, `test_fm092_intake`) to verify GREEN**
- [ ] **Step 5: Commit**
  - `git commit -m "feat(auth): route backend endpoint and workflow gates through capability engine"`

---

### Task 4: Defense-in-Depth Server-Side Data Redaction (`visibility.*`)

**Files:**
- Create: `NanoGlp/backend/app/services/permission_redaction.py`
- Modify: `NanoGlp/backend/app/services/sample_access.py`
- Modify: `NanoGlp/backend/app/services/sales_ops_workflow.py`
- Modify: `NanoGlp/backend/app/services/sample_shipment.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/documents.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/studies.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/audit_logs.py`
- Test: `NanoGlp/backend/tests/test_tree_authorization.py`

**Interfaces:**
- Produces (`services/permission_redaction.py`):
  - `visibility_flags(user: User) -> dict[str, bool]` (`financials`, `customer_contact`, `commercial_docs`, `sales_notes`, `audit_logs`)
  - `COMMERCIAL_DOC_CATEGORIES = frozenset({"PRICE_OFFER", "QUOTE_PDF", "CUSTOMER_APPROVAL", "SPONSOR_AGREEMENT", "SIGNED_AGREEMENT"})`
  - `FINANCIAL_DOC_CATEGORIES = frozenset({"INVOICE", "INVOICE_FILE"})`
  - `redact_sample_payload(payload: dict, user: User) -> dict` (mutates/returns payload with `redacted_groups: list[str]`; clears financial/contact/commercial/note keys in root, `quote_summary`, `document_autofill`, `report_delivery`, `test_records`, `documents`)
  - `redact_workflow_payload(payload: dict, user: User) -> dict` (redacts `rev01.steps["01"/"02"/"04"/"06"/"09"/"10"]`, `rev01.files`, `fm060_defaults`, `redacted_groups`)
  - `redact_shipment_payload(payload: dict, user: User) -> dict`
  - `redact_document_payload(doc_dict: dict, user: User) -> dict | None` (returns `None` to hide entire doc if category is blocked; else strips contact/financial keys from `extracted_data`)
  - `redact_study_payload(study_dict: dict, user: User) -> dict` (strips `sponsor_contact` if `not customer_contact`)
  - `redact_audit_items(items: list[dict], user: User) -> list[dict]` (masks sensitive keys in `old_values`/`new_values`/`changes`/`summary` for delegated audit viewers lacking `visibility.*`)
  - `assert_document_download_allowed(category: str | None, slot: str | None, user: User) -> None` (raises `403`)
- Step 04 & Step 10 rules (`sales_ops_workflow.py`):
  - Step 04 save when `not visibility.financials`: bypass `payment_status`/`payment_amount` requirement and preserve existing DB payment values untouched; allow Istanbul arrival & sample photo upload.
  - Step 10 save when `not visibility.financials`: raise `403`.
  - Step 06/07 agreement generate/upload when `not visibility.commercial_docs`: raise `403`.
  - `study_note` edit when `not visibility.sales_notes`: raise `403`.

- [ ] **Step 1: Write failing tests in `test_tree_authorization.py` for Task 4**
  - `test_07_server_side_redaction_across_all_endpoints_and_excel`:
    - User with `DENY visibility.financials`: `/samples`, `/samples/{id}`, `/sales-ops-workflow`, `/shipment`, `/export.xlsx` all omit payment/invoice values; `invoice_file` download returns `403`; Step 10 save returns `403`; Step 04 Istanbul arrival save **succeeds** and preserves existing DB `payment_status`/`payment_amount` untouched!
    - User with `DENY visibility.customer_contact`: `/samples`, `/documents` (`extracted_data`), `/studies` (`sponsor_contact`), `fm060_defaults` all omit contact/address/billing.
    - User with `DENY visibility.commercial_docs`: `quote_pdf`/`customer_approval`/`signed_agreement` omitted from workflow & `/documents`, download & FM.060 generate return `403`.
    - User with `DENY visibility.sales_notes`: `study_note`/`supporting_note`/`cargo_note` omitted, editing `study_note` returns `403`, while `sample_note` remains intact for delivery logic.
    - Delegated non-SYSADMIN user granted `ALLOW visibility.audit_logs` + `DENY visibility.financials` can read `/api/v1/audit-logs` & `/api/v1/access-logs`, and financial keys inside `AuditLog` snapshots are masked!
- [ ] **Step 2: Run test to verify RED**
- [ ] **Step 3: Implement `permission_redaction.py` and wire across all 7 files**
- [ ] **Step 4: Run Task 4 tests + full backend regression tests to verify GREEN**
- [ ] **Step 5: Commit**
  - `git commit -m "feat(auth): add defense-in-depth server-side data redaction for visibility capabilities"`

---

### Task 5: Frontend `AuthContext`, Route Guards & App-Wide Capability/Redaction Gating

**Files:**
- Modify: `NanoGlp/frontend/src/services/api.js`
- Modify: `NanoGlp/frontend/src/state/AuthContext.jsx`
- Modify: `NanoGlp/frontend/src/App.jsx`
- Modify: `NanoGlp/frontend/src/components/UntitledShell.jsx` (or shell sidebar component — inspect exact path before editing)
- Modify: `NanoGlp/frontend/src/pages/SampleTracking.jsx`
- Modify: `NanoGlp/frontend/src/components/SalesOpsWorkflowDrawer.jsx`
- Modify: `NanoGlp/frontend/src/pages/Studies.jsx` / `StudyDetail` (if audit/export/contact gated)
- Test: `NanoGlp/frontend/tests/tree-authorization.test.mjs`

**Interfaces:**
- Produces (`services/api.js`): `getPermissionCatalog()`, `getAuthTree()`.
- Produces (`state/AuthContext.jsx`):
  - `effectiveCapabilities` (`user?.effective_capabilities || {}`)
  - `hasCapability(capKey)` helper (with backwards-safe fallback if old cached user object lacks `effective_capabilities`)
  - `SALES_MANAGER` added to `DEFAULT_ALLOWED_MENUS_BY_ROLE`, `MANAGEMENT_VIEW_ROLES`, and `getDefaultRouteForRole`
- Produces (`App.jsx` & sidebar):
  - `/audit-logs` & `/access-logs` route + nav items gated by `hasCapability('visibility.audit_logs')` (which stays SYSADMIN-only by default, and opens if explicitly delegated!)
  - `SampleTracking.jsx` & `SalesOpsWorkflowDrawer.jsx`: hide financials/contact/commercial docs/sales notes cleanly when corresponding `visibility.*` is false or `redacted_groups` includes them; gate Excel export, code assignment, cancel, delete, test manage, add sample, notes edit on capabilities.

- [ ] **Step 1: Write failing Node unit tests in `frontend/tests/tree-authorization.test.mjs` for `hasCapability` & gating logic**
- [ ] **Step 2: Run `node --test tests/tree-authorization.test.mjs` to verify RED**
- [ ] **Step 3: Implement `api.js`, `AuthContext.jsx`, `App.jsx`, sidebar, `SampleTracking.jsx`, `SalesOpsWorkflowDrawer.jsx` updates**
- [ ] **Step 4: Run `node --test` (all frontend tests) + `npm run build` to verify GREEN**
- [ ] **Step 5: Commit**
  - `git commit -m "feat(ui): expose capability checks and visibility hiding across frontend screens"`

---

### Task 6: Frontend Interactive `Yetki Ağacı` UI in `UserManagement.jsx`

**Files:**
- Create: `NanoGlp/frontend/src/components/AuthTreeSidebar.jsx`
- Create: `NanoGlp/frontend/src/components/AuthNodeEditor.jsx`
- Create: `NanoGlp/frontend/src/components/AuthUserOverrideEditor.jsx`
- Modify: `NanoGlp/frontend/src/pages/UserManagement.jsx`
- Modify: `NanoGlp/frontend/src/utils/format.js` (`ROLE_LABEL` for `SALES_MANAGER` & `DEPT_*`)
- Test: `NanoGlp/frontend/tests/tree-authorization.test.mjs`

**Interfaces:**
- Consumes: `getAuthTree()`, `getPermissionCatalog()`, `createRole`, `updateRole`, `deleteRole`, `createUser`, `updateUser`, `deleteUser` from `services/api.js`
- Produces:
  - 3 tabs in `UserManagement.jsx`: **`Yetki Ağacı`** (default tab), **`Kullanıcı Listesi`** (with `"Ağaçta Aç"` button on every row), **`Bildirimler`**.
  - `AuthTreeSidebar.jsx`: collapsible tree (`Departman → Alt Grup → Kişiler`), member counts, multi-group badge (`2 grup`), personal override counters (`+1 açık`, `-2 kapalı`), live search, `+ Yeni Dal / Grup`, `+ Yeni Kullanıcı`.
  - `AuthNodeEditor.jsx`: edit selected Department or Group (label, parent move dropdown with cycle-safe options, member quick add/remove, 9 screen permissions, dynamic catalog capability toggles with search, non-cascading department notice, Save/Delete).
  - `AuthUserOverrideEditor.jsx`: edit selected User's groups (multi-select pills) + per-screen 4-state (`Miras | Gizli | Salt Okunur | Tam Yetki`) + per-capability 3-state (`Miras | Özel Aç | Özel Kapat`) dynamically rendered from `catalog`, `Tümü | Sadece Özel Ayarlar (N)` filter, search, `Tüm Özel Ayarları Sıfırla`, inline 1-click `[Ekranı Tam Yetki Yap]` helper when a `WRITE` capability is enabled while its parent screen is `NONE`/`READ`, and Save (`refreshUser()` if self).

- [ ] **Step 1: Write failing tests in `frontend/tests/tree-authorization.test.mjs` verifying dynamic catalog rendering, 3-state override diff computation, cycle-safe parent filtering, and parent-screen promotion helper**
- [ ] **Step 2: Run `node --test tests/tree-authorization.test.mjs` to verify RED**
- [ ] **Step 3: Implement `AuthTreeSidebar.jsx`, `AuthNodeEditor.jsx`, `AuthUserOverrideEditor.jsx`, `UserManagement.jsx`, and `format.js`**
- [ ] **Step 4: Run ALL frontend tests (`node --test tests/*.test.mjs`) + `npm run build` to verify GREEN**
- [ ] **Step 5: Commit**
  - `git commit -m "feat(ui): add interactive Yetki Ağacı and per-user capability override panel"`

---

### Task 7: Permanent `AGENTS.md` Standard, Full Verification, Independent Code Review & Live Preview

**Files:**
- Modify: `c:\Users\Lenovo\Desktop\NanoGlp\AGENTS.md` (and repo copy if tracked) — add permanent Single-Source Permission Catalog rule
- Modify: `NanoGlp/docs/PROJECT_CONTEXT.md` — log decision, commit, and verification evidence

- [ ] **Step 1: Add the permanent Single-Source Permission Catalog standard to `AGENTS.md`**
- [ ] **Step 2: Run full backend test suite + full frontend test suite + `npm run build`**
- [ ] **Step 3: Dispatch independent `pro` Code Reviewer subagent (`requesting-code-review`) across the entire `origin/main..HEAD` diff; fix any Critical/Important findings and re-run tests**
- [ ] **Step 4: Start isolated preview server on a dedicated port (e.g. `http://127.0.0.1:8796`) using a fresh scratch SQLite DB seeded with the user's exact org-chart team (`Eda Aydın`, `Esra`, `İlknur`, `Büşra`, `Ceyhun`, `Özkan`, `Emine`, `Umut`, `Anoop`, `Ezgi Nur`, `Selin Balcan`, `Yiğit Kadir`)**
- [ ] **Step 5: Run live browser verification (`browser` subagent) checking tree UI, multi-branch Selin, Umut/Anoop per-user overrides, Esra `visibility.financials=DENY` live redaction, and `AuditLog` entries; keep `8796` running for user inspection**
- [ ] **Step 6: Update `PROJECT_CONTEXT.md` and commit final polish; report concisely to user (do NOT push to `main` without explicit approval)**
