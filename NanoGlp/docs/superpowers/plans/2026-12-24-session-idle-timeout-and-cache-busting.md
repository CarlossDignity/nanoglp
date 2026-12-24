# Session Idle Timeout & Live Cache-Busting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or subagent-driven-development) to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace 12-hour `localStorage` JWT persistence with `HttpOnly` browser session cookies backed by a 2-hour sliding server+client idle timeout (no 8-hour shift cap), and eliminate stale post-deploy SPA caching via `no-store` `index.html` headers + live `build_id` update banner with route-change auto-reload.

**Architecture:** Backend persists `auth_sessions` in SQLite (`id`, `user_id`, `last_activity_at`, `revoked_at`), mints `sid`-backed JWTs with a 15-minute `exp` buffer beyond the 2-hour idle window, enforces idle expiration in `get_current_user` (exempting passive background pollers), and rotates the `HttpOnly; SameSite=Lax` session cookie in middleware. Vite embeds `__APP_BUILD_ID__` and emits `dist/version.json`; FastAPI serves `X-App-Build-Id` + `Cache-Control` rules, and the React frontend manages multi-tab idle tracking, `AppVersionBanner`, and zero-data-loss route-change reload.

**Tech Stack:** FastAPI, SQLAlchemy 2.0 (SQLite WAL), python-jose, React 18, Vite 5, Axios, Node `node:test` + `esbuild`.

**Spec:** `NanoGlp/docs/superpowers/specs/2026-12-24-session-idle-timeout-and-cache-busting-design.md`

## Global Constraints

- Zero new pip or npm dependencies (`requirements.txt`, `package.json`, `package-lock.json`, `Dockerfile`, `docker-compose.yml` stay untouched).
- `auth_sessions` table must be 100% additive on live SQLite (`PRAGMA integrity_check = ok`, zero existing data/password/calibration loss, `"auth_sessions"` excluded from `audit_trail.EXCLUDED_TABLES`).
- `SESSION_IDLE_TIMEOUT_MINUTES = 120` (2 hours), NO fixed 8-hour cap; sliding renewal keeps active users logged in seamlessly.
- `Secure` cookie flag must NOT break plain HTTP localhost/LAN (auto-detect via `request.url.scheme == "https"` or trusted-proxy `X-Forwarded-Proto`, overridable via `SESSION_COOKIE_SECURE`).
- Passive pollers (`/auth/activity/heartbeat`, `/auth/activity/open`, `/notifications/my`, `/health`, `X-Background-Poll: 1`) must NEVER reset `last_activity_at` or renew the cookie.
- Existing `Cache-Control: private, no-store` headers on export/file download endpoints must NOT be overwritten by middleware.
- Never push/merge to `main` or modify real `nanolab_glp.db` / live uploads without explicit user approval.

## Review Focus

1. **JWT `exp` vs 2h idle collision:** Active request at `T+4m` followed by request at `T+121m` (only 1h57m idle) must succeed (not expire early), while request at `T+125m` (2h01m idle) must return `401` with `X-Auth-Reason: SESSION_IDLE_EXPIRED`, Turkish message, and `Set-Cookie` clearing the session cookie (pinned in Task 1).
2. **Logout middleware cookie-overwrite race:** Calling `POST /api/v1/auth/logout` on a session >5m old must revoke `AuthSession` AND emit a `delete_cookie` header — never a refreshed `Set-Cookie` (pinned in Task 1).
3. **Passive background pollers vs idle expiration:** Repeated calls to `/auth/activity/heartbeat`, `/notifications/my`, and `X-Background-Poll: 1` requests must NOT prevent `AuthSession` from expiring after 2 hours of inactivity (pinned in Task 1).
4. **CSRF on cookie-only unsafe methods + admin password reset revocation:** Cookie-authenticated `POST`/`PUT`/`DELETE` without `X-Requested-With: XMLHttpRequest` (or same-origin header) returns `403`; admin password reset (`PUT /users/{id}`) and deactivation immediately revoke target user's active sessions (pinned in Task 1).
5. **Vite dev-mode safety & zero-data-loss update reload:** `CURRENT_BUILD_ID === 'dev'` never triggers update banner/reload; in production build mismatch shows banner without reloading the active form page, reloads automatically once on route change, and loop-guards repeated reloads for the same `build_id` (pinned in Task 2 & Task 4).

---

### Task 1: Backend `AuthSession`, Cookie Auth, 2-Hour Sliding Idle & Revocation

**Files:**
- Create: `NanoGlp/backend/app/models/auth_session.py`
- Modify: `NanoGlp/backend/app/models/__init__.py`
- Modify: `NanoGlp/backend/app/config.py`
- Modify: `NanoGlp/backend/app/utils/client_ip.py`
- Modify: `NanoGlp/backend/app/services/audit_trail.py`
- Modify: `NanoGlp/backend/app/utils/security.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/auth.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/users.py`
- Modify: `NanoGlp/backend/app/main.py`
- Create: `NanoGlp/backend/tests/test_session_idle_and_cache.py`
- Modify: `NanoGlp/backend/tests/test_user_access_logs.py`
- Modify: `NanoGlp/backend/tests/test_sample_study_sync.py`
- Modify: `NanoGlp/backend/tests/test_operation_plan_xlsx.py`

**Interfaces:**
- Produces: `AuthSession` ORM model; `create_auth_session(db, user)`, `revoke_auth_session(db, sid, reason)`, `revoke_user_sessions(db, user_id, reason, exclude_sid=None)`, `set_session_cookie(response, request, token)`, `clear_session_cookie(response, request)`, `is_passive_poll(request)` in `security.py`; `POST /api/v1/auth/touch`; `X-Session-Expires-At`, `X-Session-Idle-Timeout`, `X-Auth-Reason` headers; `TokenResponse.idle_timeout_seconds`, `TokenResponse.session_expires_at`.

- [ ] **Step 1: Write failing backend tests in `tests/test_session_idle_and_cache.py`** covering:
  - `test_01_login_sets_httponly_session_cookie_without_max_age_and_csrf_guard` (login sets `HttpOnly; SameSite=Lax`, no `Max-Age`/`Expires`; cookie auth works on `GET /auth/me`; unsafe cookie-only `POST` without `X-Requested-With` returns `403`, with `X-Requested-With: XMLHttpRequest` succeeds).
  - `test_02_two_hour_sliding_idle_and_passive_poll_exemption` (active request at `T+4m` + request at `T+121m` succeeds without early `exp` logout; active `GET` persists `last_activity_at`; `/auth/touch` slides cookie; passive `/auth/activity/heartbeat`, `/notifications/my`, and `X-Background-Poll: 1` do NOT reset `last_activity_at`; after >120m idle returns `401` + `X-Auth-Reason: SESSION_IDLE_EXPIRED` + Turkish detail + clears cookie; `audit_logs` has ZERO `auth_sessions` ORM spam).
  - `test_03_logout_password_reset_deactivation_revoke_without_cookie_overwrite` (logout on session >5m old revokes `AuthSession` AND clears cookie without re-setting `Set-Cookie`; subsequent `/auth/me` returns `401 SESSION_REVOKED`; self `change-password`, admin `PUT /users/{id}` password reset, and `is_active=False` immediately revoke active sessions).
- [ ] **Step 2: Run test to verify it fails.**
  - Run: `python -m unittest tests.test_session_idle_and_cache -v` -> FAIL (`ModuleNotFoundError: app.models.auth_session`).
- [ ] **Step 3: Implement `AuthSession`, config, trusted-proxy HTTPS helper, audit exclusion, `security.py` sliding idle engine, `auth.py` (`login`, `touch`, `logout`, `change-password`), `users.py` revocations, and `main.py` CORS/cookie middleware.**
- [ ] **Step 4: Update `test_user_access_logs.py` (expect `401` after logout) and cookie-jar cleanup in `test_sample_study_sync.py` / `test_operation_plan_xlsx.py`.**
- [ ] **Step 5: Run tests to verify PASS and commit.**
  - Run: `python -m unittest tests.test_session_idle_and_cache tests.test_user_access_logs tests.test_clean_pilot_startup -v` -> OK.

---

### Task 2: Backend HTTP Cache-Control, `build_version.py`, `/health` `build_id` & Vite Build Plugin

**Files:**
- Create: `NanoGlp/backend/app/utils/build_version.py`
- Modify: `NanoGlp/backend/app/main.py`
- Modify: `NanoGlp/backend/app/api/v1/endpoints/health.py`
- Modify: `NanoGlp/frontend/vite.config.js`
- Test: `NanoGlp/backend/tests/test_session_idle_and_cache.py` (add `test_04_cache_control_headers_and_build_id_detection`)

**Interfaces:**
- Produces: `get_frontend_build_id(dist_dir: Path) -> str`; `X-App-Build-Id` header on all responses; `GET /api/v1/health` JSON field `build_id`; Vite `__APP_BUILD_ID__` define + `dist/version.json`.

- [ ] **Step 1: Add failing `test_04_cache_control_headers_and_build_id_detection`** asserting:
  - `/` and deep SPA route `/samples` return `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`, `Pragma: no-cache`, `Expires: 0`, and `X-App-Build-Id`.
  - `/version.json` returns `no-store`; `/assets/...` returns `public, max-age=31536000, immutable`.
  - `/api/v1/health` returns `no-store` and `build_id` matching `version.json`; modifying `version.json` updates `X-App-Build-Id` immediately (via `mtime_ns` cache invalidation).
  - Existing export endpoint `Cache-Control: private, no-store` is preserved verbatim.
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `build_version.py`, update `main.py` middleware & `health.py`, and add the build-only version plugin in `vite.config.js` (`command === 'build'` emits `version.json` & unique `__APP_BUILD_ID__`, `serve` defines `'dev'`).**
- [ ] **Step 4: Run `test_session_idle_and_cache` + `npm.cmd run build` (confirm `dist/version.json` exists with non-empty `build_id`) and commit.**

---

### Task 3: Frontend Cookie-First Auth, Multi-Tab 2-Hour Idle Guard & Legacy Token Purge

**Files:**
- Create: `NanoGlp/frontend/src/services/sessionIdle.js`
- Modify: `NanoGlp/frontend/src/services/api.js`
- Modify: `NanoGlp/frontend/src/state/AuthContext.jsx`
- Modify: `NanoGlp/frontend/src/pages/Login.jsx`
- Modify: `NanoGlp/frontend/src/pages/AccessLogs.jsx`
- Create: `NanoGlp/frontend/tests/session-idle-and-version.test.mjs`
- Modify: `NanoGlp/frontend/tests/access-logs.test.mjs`
- Modify: `NanoGlp/frontend/tests/audit-logs.test.mjs`
- Modify: `NanoGlp/frontend/tests/tree-authorization.test.mjs`
- Modify: `NanoGlp/frontend/tests/planning-export.test.mjs`

**Interfaces:**
- Consumes: `POST /auth/login`, `GET /auth/me`, `POST /auth/touch`, `POST /auth/logout` (`{ session_id, reason }`), `X-Session-Expires-At`, `X-Session-Idle-Timeout`, `X-Auth-Reason`.
- Produces: `startIdleMonitor`, `recordUserInteraction`, `readIdleNotice`, `clearIdleNotice`, `AUTH_SYNC_STORAGE_KEY`, `LAST_ACTIVITY_STORAGE_KEY` in `sessionIdle.js`; `touchSessionApi`, `getAccessPresence(params, config)`, `getAccessLogs(params, config)` in `api.js`; `idleNotice` banner in `Login.jsx`.

- [ ] **Step 1: Write failing frontend tests in `tests/session-idle-and-version.test.mjs`** covering:
  - Legacy `nanolab_glp_jwt` & `nanolab_glp_user` purged from `localStorage` on boot without storing JWT back on login.
  - `startIdleMonitor`: triggers `onIdle()` after 2h inactivity (including laptop sleep/wake clock jump), stays alive when another tab updates `nanolab_glp_last_activity`, throttles `touchSessionApi` to 5m only on real interaction, ignores passive background timers.
  - `AuthContext` + `Login`: idle expiration persists amber notice and displays `"2 saat hareketsizlik"` on `Login.jsx`; cross-tab `LOGOUT` / `LOGIN` sync works via `nanolab_glp_auth_sync` without duplicate `POST /auth/logout`.
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `sessionIdle.js`, update `api.js`, `AuthContext.jsx`, `Login.jsx`, `AccessLogs.jsx` (`X-Background-Poll: 1` on 30s `setInterval` ticks), and align existing frontend unit test stubs.**
- [ ] **Step 4: Run `node --test tests\*.test.mjs` (100% PASS) and commit.**

---

### Task 4: Frontend Live `AppVersionBanner`, Route-Change Auto-Reload & Chunk-Error Recovery

**Files:**
- Create: `NanoGlp/frontend/src/services/appVersion.js`
- Create: `NanoGlp/frontend/src/components/AppVersionBanner.jsx`
- Modify: `NanoGlp/frontend/src/services/api.js` (wire `X-App-Build-Id` header listener)
- Modify: `NanoGlp/frontend/src/App.jsx` (mount `AppVersionBanner` above `/login` short-circuit)
- Modify: `NanoGlp/frontend/src/main.jsx` (register `vite:preloadError` one-shot recovery)
- Modify: `NanoGlp/frontend/tests/session-idle-and-version.test.mjs` (add version banner, dev-mode no-op, route-change auto-reload, manual button bypass, and loop-guard tests)

**Interfaces:**
- Consumes: `__APP_BUILD_ID__`, `X-App-Build-Id` header, `GET /api/v1/health` (`build_id`).
- Produces: `reportServerBuildId`, `subscribeAppVersion`, `checkForAppUpdate`, `triggerCleanReload`, `installPreloadErrorRecovery` in `appVersion.js`; `<AppVersionBanner />`.

- [ ] **Step 1: Add failing tests in `tests/session-idle-and-version.test.mjs`** for:
  - `'dev'` build ignores mismatches.
  - Production build mismatch shows banner (`data-testid="app-version-update-banner"`) WITHOUT reloading current page.
  - Navigating to a different route automatically invokes clean hard reload (`window.location.assign(...)`), guarded against repeat loops for the same `build_id`.
  - Clicking **"Şimdi Yenile"** bypasses the auto-reload loop guard and reloads immediately.
- [ ] **Step 2: Run test to verify failure.**
- [ ] **Step 3: Implement `appVersion.js`, `AppVersionBanner.jsx`, wire `api.js`, `App.jsx`, `main.jsx`.**
- [ ] **Step 4: Run full frontend tests (`node --test tests\*.test.mjs`) + `npm.cmd run build` and commit.**

---

### Task 5: Independent `pro` Adversarial Review, Full Regression Sweep, Live Browser E2E & `PROJECT_CONTEXT.md`

- [ ] **Step 1:** Dispatch fresh `research` (`Model: "pro"`) adversarial code review of `origin/main..HEAD`; fix every Critical and Important finding with regression tests.
- [ ] **Step 2:** Run full backend regression suite (including `test_session_idle_and_cache`, `test_user_access_logs`, `test_clean_pilot_startup`, `test_tree_authorization`, `test_status_doc_delete_storage`, `test_lab_rev02_workflow`, `test_sales_ops_workflow_rev01`, `test_system_audit_trail`, `test_sample_shipment` standalone) + full frontend test suite + `npm.cmd run build` + Linux case-sensitivity import check + authentic pre-upgrade live SQLite simulation.
- [ ] **Step 3:** Start isolated preview server on `http://127.0.0.1:8797` (scratch DB) and dispatch `browser` (`Model: "flash"`) E2E verifier to confirm:
  - Login sets `HttpOnly` session cookie (zero JWT in `localStorage`) and survives page reload.
  - `/` and `/samples` carry `Cache-Control: no-store` and `X-App-Build-Id`.
  - Updating `dist/version.json` in scratch preview triggers the **"Yeni sürüm yüklendi"** banner on an open tab without losing current page state, and clicking another menu item reloads cleanly to the new build!
- [ ] **Step 4:** Update `NanoGlp/docs/PROJECT_CONTEXT.md` with exact commit hash, test results, and next step (do NOT push/merge to `main` until user approves).
