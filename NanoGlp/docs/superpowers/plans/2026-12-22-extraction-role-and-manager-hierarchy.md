# Teknisyen (Ekstraksiyon) Rolü & Bağlı Yönetici Hiyerarşisi Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (Native execution approved) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add `users.manager_id` cycle-safe reporting/escalation hierarchy and the `EXTRACTION_TECHNICIAN` (`Teknisyen (Ekstraksiyon)`) role routing all GLP extraction steps across planning, scheduling, authorization tree, and UI.

**Architecture:** Extend existing `User` (`manager_id`), `UserRole` (`EXTRACTION_TECHNICIAN`), `permission_catalog.py`, `role_permission.py`, `templates.py`, and `scheduling_engine.py` additively with zero live-DB destructive changes, then surface manager selection, live escalation chain preview, and the new role across `AuthUserOverrideEditor`, `AuthTreeSidebar`, `UserManagement`, `Personnel`, and `format.js`.

**Tech Stack:** FastAPI, SQLAlchemy (SQLite additive migration), Pydantic v2, React 18, Tailwind CSS, `unittest`, `node --test`, Vite.

**Spec:** `NanoGlp/docs/superpowers/specs/2026-12-22-extraction-role-and-manager-hierarchy-design.md`

## Global Constraints

- Additive SQLite schema only (`_ensure_sqlite_columns` + `CREATE INDEX IF NOT EXISTS`); never touch real `nanolab_glp.db` or mutate existing live accounts on startup.
- Changing `manager_id` requires strict `SYSADMIN` and writes `old_values`/`new_values` to `AuditLog`.
- Koray (`TRM_KABUL` + `EXTRACTION_TECHNICIAN`) MUST be assigned ONLY to extraction steps and NEVER to non-extraction `TECHNICIAN` steps (application/observation/scoring).
- Do NOT push or merge to `main` until user reviews `http://127.0.0.1:8796`.

## Review Focus

1. **Multi-hop manager cycles (`A -> B -> C -> A`) & self-assignment (`A -> A`)**: must return HTTP `400` on both `POST /users` and `PUT /users/{id}`, and frontend dropdown must exclude self and all descendants.
2. **Manager deletion orphan safety**: deleting a user who is another user's manager must clear subordinate `manager_id = None` without FK errors or broken escalation chains.
3. **Dual-role Koray isolation (`TRM_KABUL` + `EXTRACTION_TECHNICIAN`)**: Koray passes `is_eligible_lab_personnel`, receives ALL extraction steps across Irritation/Sensitization/Acute/etc., and NEVER receives Uygulama/Gözlem/Terminasyon steps or non-extraction backup-tech swaps.
4. **Zero-extraction-tech fallback & pre-existing live study safety**: when 0 active `EXTRACTION_TECHNICIAN` exist, scheduling falls back cleanly to `TECHNICIAN`; when ≥1 active `EXTRACTION_TECHNICIAN` exist, new plans lock strictly to `EXTRACTION_TECHNICIAN` while pre-existing in-flight studies with `TECHNICIAN` on step 2 do not trigger spurious `CRITICAL` conflicts.
5. **Non-SYSADMIN tampering**: non-SYSADMIN with `users: WRITE` or legacy `ADMIN` sending changed `manager_id` must receive HTTP `403`, while sending unchanged/omitted `manager_id` during profile edit remains allowed.

---

### Task 1: Add `users.manager_id`, Escalation Chain Builder, and Cycle-Safe APIs

**Files:**
- Modify: `NanoGlp/backend/app/models/user.py`
- Modify: `NanoGlp/backend/app/main.py`
- Modify: `NanoGlp/backend/app/schemas/user.py`
- Modify: `NanoGlp/backend/app/utils/security.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/users.py`
- Test: `NanoGlp/backend/tests/test_tree_authorization.py`

**Interfaces:**
- Produces: `User.manager_id`, `UserOut.manager_id`, `UserOut.manager_name`, `UserOut.escalation_chain`, `build_escalation_chain(user, users_by_id, role_labels)`, `_validate_manager_no_cycle(db, user_id, manager_id)`.

- [ ] **Step 1: Write failing backend test `test_09_manager_hierarchy_cycle_guard_delete_cleanup_and_audit` in `test_tree_authorization.py`**
  - Verify `SYSADMIN` sets `Teknisyen -> Ezgi -> Emine` (`manager_id`), `GET /api/v1/users/auth-tree` & `GET /api/v1/users` return `manager_id`, `manager_name`, and `escalation_chain` (`Ezgi -> Emine -> Yiğit (is_auto_fallback=True)`).
  - Verify self-manager (`400`), 3-hop cycle `Emine -> Teknisyen` (`400`), inactive manager (`400`), non-SYSADMIN changing `manager_id` (`403`), clearing `manager_id: null` (`200`), AuditLog diff recorded, and deleting a manager clears subordinate `manager_id = None`.
- [ ] **Step 2: Run `test_tree_authorization.py -k test_09` and verify RED.**
- [ ] **Step 3: Implement `User.manager_id`, SQLite index in `main.py`, schema fields in `schemas/user.py`, escalation chain enrichment in `security.py`, and validation + delete cleanup + audit diffs in `users.py`.**
- [ ] **Step 4: Run `test_tree_authorization.py` and verify GREEN (9/9).**
- [ ] **Step 5: Commit Task 1.**

---

### Task 2: Add `EXTRACTION_TECHNICIAN` Role & Route All GLP Extraction Steps in Scheduling Engine

**Files:**
- Modify: `NanoGlp/backend/app/models/user.py` (`UserRole.EXTRACTION_TECHNICIAN`)
- Modify: `NanoGlp/backend/app/services/permission_catalog.py`
- Modify: `NanoGlp/backend/app/models/role_permission.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/auth.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/samples.py`
- Modify: `NanoGlp/backend/app/services/templates.py`
- Modify: `NanoGlp/backend/app/services/scheduling_engine.py`
- Test: `NanoGlp/backend/tests/test_tree_authorization.py`

**Interfaces:**
- Consumes: `UserRole.EXTRACTION_TECHNICIAN`, `is_eligible_lab_personnel`, `_assign_roles`.
- Produces: Role `EXTRACTION_TECHNICIAN` under `DEPT_LAB`, template extraction step routing, strict pool isolation with zero-candidate fallback, and role-aware backup technician swap.

- [ ] **Step 1: Write failing backend test `test_10_extraction_technician_role_scheduling_and_dual_role_koray_isolation` in `test_tree_authorization.py`**
  - Verify `EXTRACTION_TECHNICIAN` appears under `DEPT_LAB` in `/api/v1/users/auth-tree` with `my_tasks: WRITE`, `studies.raw_data_entry: True`.
  - Verify Koray (`TRM_KABUL` + `EXTRACTION_TECHNICIAN`) passes `is_eligible_lab_personnel(koray) == True`, appears in `/api/v1/personnel`, and gets assigned to ALL `Ekstraksiyon` steps across `ISO_10993_23_IC`, `ISO_10993_10_SENS` (all 3 phases), and `ISO_10993_11_ACUTE` while regular `TECHNICIAN` (`tek_a`) gets Uygulama/Gözlem/Terminasyon (Koray NEVER assigned to non-extraction steps; `tek_a` NEVER assigned to extraction steps when Koray is active).
  - Verify fallback: when Koray is deactivated (0 active `EXTRACTION_TECHNICIAN`), scheduling falls back cleanly to `tek_a` (`TECHNICIAN`) with 0 `QUALIFICATION_MISMATCH` conflicts.
  - Verify backup technician swap on an extraction step picks another `EXTRACTION_TECHNICIAN` (not a regular `TECHNICIAN`) and on an observation step picks a regular `TECHNICIAN` (never Koray).
- [ ] **Step 2: Run `test_tree_authorization.py -k test_10` and verify RED.**
- [ ] **Step 3: Implement `EXTRACTION_TECHNICIAN` across `user.py`, `permission_catalog.py`, `role_permission.py`, `auth.py`, `samples.py`, `templates.py`, and `scheduling_engine.py`.**
- [ ] **Step 4: Run `test_tree_authorization.py`, `test_scheduling_engine` / `test_acute_e2e` / `test_sensitization_e2e` / `test_sample_shipment` / `test_raw_data_verification` and verify GREEN.**
- [ ] **Step 5: Commit Task 2.**

---

### Task 3: Surface Manager Selector, Escalation Chain Preview, and `Teknisyen (Ekstraksiyon)` in Frontend UI

**Files:**
- Modify: `NanoGlp/frontend/src/utils/format.js`
- Modify: `NanoGlp/frontend/src/state/AuthContext.jsx`
- Modify: `NanoGlp/frontend/src/utils/authTreeHelpers.js`
- Modify: `NanoGlp/frontend/src/components/AuthUserOverrideEditor.jsx`
- Modify: `NanoGlp/frontend/src/components/AuthTreeSidebar.jsx`
- Modify: `NanoGlp/frontend/src/pages/UserManagement.jsx`
- Modify: `NanoGlp/frontend/src/pages/Personnel.jsx`
- Test: `NanoGlp/frontend/tests/tree-authorization.test.mjs`

**Interfaces:**
- Consumes: `UserOut.manager_id`, `UserOut.manager_name`, `UserOut.escalation_chain`, `EXTRACTION_TECHNICIAN`.
- Produces: `getCycleSafeManagerOptions(users, targetUserId)`, `buildLocalEscalationChain(user, selectedManagerId, users, roleLabelMap)`, live manager selector + escalation chain UI in `AuthUserOverrideEditor` and `UserManagement` modal.

- [ ] **Step 1: Write failing frontend tests in `frontend/tests/tree-authorization.test.mjs`**
  - Test `getCycleSafeManagerOptions` excludes self and transitive subordinates (`Teknisyen -> Ezgi -> Emine` prevents setting `Emine`'s manager to `Teknisyen` or `Ezgi`).
  - Test `buildLocalEscalationChain` builds `Teknisyen -> Ezgi -> Emine -> Yiğit (SYSADMIN)` live.
  - Test `AuthUserOverrideEditor` renders manager dropdown (`data-testid="auth-user-manager-select"`), updates live escalation chain preview on change, and submits `manager_id` in `onSaveUserOverrides`.
- [ ] **Step 2: Run `node --test tests/tree-authorization.test.mjs` and verify RED.**
- [ ] **Step 3: Implement helpers and UI changes across all 7 frontend files.**
- [ ] **Step 4: Run ALL frontend tests (`node --test tests/*.test.mjs`) and `npm.cmd run build` and verify GREEN.**
- [ ] **Step 5: Commit Task 3.**

---

### Task 4: Independent Whole-Branch Code Review, 8796 Preview Reseed, Browser E2E & `PROJECT_CONTEXT.md` Log

- [ ] **Step 1: Dispatch fresh independent `pro` Code Reviewer over new commits (`eb07056..HEAD`); fix any Critical/Important findings via TDD.**
- [ ] **Step 2: Update `seed_8796.py` (with Koray holding `TRM_KABUL` + `EXTRACTION_TECHNICIAN`, 2 clean `Teknisyen` accounts, and sample reporting chain `Teknisyen -> Ezgi Nur Akın -> Emine -> Yiğit Kadir` + preserving `GLP2026-DEMO` full chain), rebuild `frontend/dist`, restart `http://127.0.0.1:8796`.**
- [ ] **Step 3: Run `browser` subagent (`Model: "flash"`) E2E verification on `http://127.0.0.1:8796`: verify `Teknisyen (Ekstraksiyon)` under `Laboratuvar` with Koray, set/persist manager & live escalation chain in Yetki Ağacı, verify `AuditLog`, and verify planning preview assigns Koray strictly to Extraction and regular `Teknisyen` to Uygulama/Gözlem.**
- [ ] **Step 4: Update `NanoGlp/docs/PROJECT_CONTEXT.md` (including explicit note of the future 24h in-app + email escalation notification roadmap) and commit.**
