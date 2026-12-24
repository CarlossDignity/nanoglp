# Session Idle Timeout (`HttpOnly` Session Cookie) & Live Cache-Busting Design

**Date:** 2026-12-24 (Finalized after adversarial Builder Check)
**Branch:** `feat/session-idle-and-cache-control` (base: `origin/main` @ `7a6153d`)
**Mode:** `FULL MODE` (Authentication, Session Lifecycle, Security Headers, SPA Cache Control)

---

## 1. Intent & Why

Two production issues were reported:
1. **Sessions persist too long without re-authentication:** JWTs live for 12 hours (`ACCESS_TOKEN_EXPIRE_MINUTES=720`) inside persistent `localStorage`, so closing the browser or walking away for hours never prompts re-login.
2. **Users remain on stale frontend builds after deployment:** FastAPI serves `frontend/dist/index.html` without `Cache-Control: no-store`, and open SPA tabs never detect newly deployed builds until manual `Ctrl+F5`.

## 2. Locked User Decisions

- **Approach A:** `HttpOnly` browser session cookie (`SameSite=Lax`, no `Max-Age`/`Expires`) + server-side **2-hour (`120 min`) sliding idle timeout**.
- **No fixed 8-hour shift cap:** Actively working users stay logged in smoothly all day; only **2 hours of inactivity** (or closing the browser) requires re-login.
- **Dual client + server idle enforcement:** Passive background timers (`/auth/activity/heartbeat`, `/auth/activity/open`, `/notifications/my`, `/health`, and any request carrying `X-Background-Poll: 1`) NEVER extend the 2-hour idle clock.
- **Live update UX (Option A — Zero Data Loss):**
  - `index.html` (root & all deep SPA routes returning `text/html`) and `/version.json` always return `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`, `Pragma: no-cache`, `Expires: 0`.
  - `/assets/*` (Vite hashed bundles) return `Cache-Control: public, max-age=31536000, immutable`.
  - Open tabs detect a newer server `build_id`, show a persistent top **"Yeni sürüm yüklendi — Şimdi Yenile"** banner, and automatically reload cleanly on the next route change (so unsaved form edits are never lost).

## 3. Goals, Non-Goals & Anti-Goals

- **Goals:** Browser-close logout with multi-tab sharing; 2-hour sliding idle timeout enforced on both client and server (`401` + `X-Auth-Reason: SESSION_IDLE_EXPIRED`); immediate server revocation on logout, password change, admin password reset, and user deactivation; one-time purge of legacy `localStorage` JWTs on first boot; additive live SQLite migration (`auth_sessions` table, zero data loss, zero new pip/npm packages); Bearer-token API/Swagger compatibility.
- **Non-Goals:** No fixed 8-hour/24-hour shift cap; no separate refresh-token endpoint; no Service Worker offline caching.
- **Anti-Goals:** Never force `Secure=True` on plain HTTP; never allow passive pollers to extend idle time; never overwrite `delete_cookie` with sliding refresh on `/auth/logout`; never log `auth_sessions` touches into `audit_logs`; never trigger reload loops in Vite dev mode or when a deploy fails.

## 4. Approaches Considered

- **Approach A (Selected):** `HttpOnly` session cookie + `auth_sessions` server table + 2h sliding idle timeout. Shares session across tabs in the same browser, clears on browser exit, resists XSS token theft, and enforces 2h idle server-side even if Chrome "Continue where you left off" restores cookies.
- **Approach B (Rejected):** `sessionStorage` JWT. Forces re-login on every newly opened tab and keeps the token JS-readable.

## 5. Architecture & Builder-Check-Hardened Specification

### 5.1 Backend `AuthSession` & Cookie Lifecycle

- **Model (`NanoGlp/backend/app/models/auth_session.py`, exported in `app/models/__init__.py`):**
  - `AuthSession` (`__tablename__ = "auth_sessions"`): `id: String(64)` PK (UUID hex), `user_id: Integer` FK(`users.id`, `ondelete="CASCADE"`, indexed), `created_at: DateTime`, `last_activity_at: DateTime`, `revoked_at: DateTime` nullable, `revoke_reason: String(64)` nullable (`LOGOUT`, `IDLE_TIMEOUT`, `PASSWORD_CHANGED`, `USER_DEACTIVATED`).
  - **Audit exclusion:** Add `"auth_sessions"` to `EXCLUDED_TABLES` in `app/services/audit_trail.py` so 30s activity touches never pollute `audit_logs` or leak session IDs.
- **Config (`NanoGlp/backend/app/config.py`):**
  - `ACCESS_TOKEN_EXPIRE_MINUTES: int = 120`
  - `SESSION_IDLE_TIMEOUT_MINUTES: int = 120`
  - `SESSION_COOKIE_NAME: str = "nanolab_glp_session"`
  - `SESSION_COOKIE_SECURE: Optional[bool] = None` (`None` = auto-detect HTTPS from `request.url.scheme == "https"`, or `X-Forwarded-Proto` when peer matches `TRUSTED_PROXY_CIDRS` via shared helper in `client_ip.py`).
  - `allowed_origins_list`: when raw `ALLOWED_ORIGINS == "*"` and credentials are used, return safe explicit localhost defaults (`["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"]`) instead of wildcard `*` with credentials (same-origin production Docker requires no cross-origin CORS).
- **Cookie & CSRF helpers (`NanoGlp/backend/app/utils/security.py`):**
  - `set_session_cookie(response, request, token)` & `clear_session_cookie(response, request)` share identical attributes: `httponly=True, samesite="lax", secure=is_secure_request(request), path="/"`, with `max_age=None, expires=None` (true session cookie).
  - For cookie-authenticated unsafe methods (`POST`, `PUT`, `PATCH`, `DELETE` when `Authorization` header is absent), enforce `X-Requested-With == "XMLHttpRequest"` OR `Sec-Fetch-Site == "same-origin"` OR matching `Origin` host — otherwise raise `403` CSRF rejection.
- **JWT `exp` buffer + `ExpiredSignatureError` handling (fixes idle-vs-exp collision):**
  - `sid`-backed JWTs are minted with `exp = now + timedelta(minutes=idle_minutes + 15)` (15-minute buffer beyond the 2-hour `AuthSession.last_activity_at` gate so an active user is NEVER prematurely expired by `jwt.decode` before a sliding refresh runs). Non-`sid` legacy tokens keep strict `exp = now + ACCESS_TOKEN_EXPIRE_MINUTES`.
  - In `get_current_user`:
    1. Extract token: prefer explicit `Authorization: Bearer` header if present, else `request.cookies.get(settings.SESSION_COOKIE_NAME)`.
    2. Decode JWT. If `ExpiredSignatureError` occurs, re-decode with `options={"verify_exp": False}` (signature still verified!): if `sid` exists and the matching `AuthSession` row is idle-expired (`now - last_activity_at > idle_minutes`), atomically mark `revoked_at=now, revoke_reason="IDLE_TIMEOUT"` and raise `401` with `X-Auth-Reason: SESSION_IDLE_EXPIRED` + Turkish idle message (`"2 saat hareketsizlik nedeniyle oturumunuz güvenlik amaçlı kapatıldı. Lütfen tekrar giriş yapın."`).
    3. Load active `User`.
    4. If `sid` exists: fetch `AuthSession(id=sid, user_id=user.id)`. If missing or `revoked_at is not None` → `401` with `X-Auth-Reason: SESSION_REVOKED`. If idle > `idle_minutes` → atomically mark `IDLE_TIMEOUT`, commit, raise `401` with `X-Auth-Reason: SESSION_IDLE_EXPIRED`.
    5. Determine `is_logout = path.rstrip("/").endswith("/auth/logout")` and `is_passive = is_passive_poll(request)` (path ends with `/auth/activity/heartbeat`, `/auth/activity/open`, `/notifications/my`, `/health`, OR header `X-Background-Poll == "1"`).
    6. Always store `request.state.auth_session_id = session.id` and `request.state.auth_idle_seconds = idle_minutes * 60`.
    7. If NOT `is_logout` and NOT `is_passive`:
       - Compute `is_touch = path.rstrip("/").endswith("/auth/touch")`.
       - Perform atomic conditional SQL `UPDATE auth_sessions SET last_activity_at = :now WHERE id = :sid AND user_id = :uid AND revoked_at IS NULL` (plus `AND last_activity_at <= :throttle_cutoff` when not `is_touch`, 30s throttle) and `db.commit()` (so even read-only `GET` requests persist idle extension cleanly without race against concurrent logout; on `is_touch`, if `rowcount == 0`, raise `401 SESSION_REVOKED`).
       - Set `request.state.session_expires_at = (now + timedelta(minutes=idle_minutes))`.
       - If `is_touch` OR remaining JWT `exp` < `(idle_minutes + 10)` minutes (i.e., > 5m since mint), mint fresh sliding JWT (same `sid`, `exp = now + idle_minutes + 15`) onto `request.state.refreshed_token`.
    8. If `is_passive`: set `request.state.session_expires_at = session.last_activity_at + timedelta(minutes=idle_minutes)` without modifying `last_activity_at` or minting a token.
- **Endpoints (`auth.py`, `users.py`):**
  - `POST /api/v1/auth/login`: creates `AuthSession`, sets session cookie, returns `TokenResponse` with `access_token`, `token_type`, `user`, `idle_timeout_seconds`, `session_expires_at`.
  - `POST /api/v1/auth/touch`: active authenticated endpoint; returns `{ status: "ok", idle_timeout_seconds, session_expires_at }` (sliding cookie set by middleware).
  - `POST /api/v1/auth/logout`: extends `ActivityLogoutIn` with `reason: Optional[Literal["LOGOUT", "IDLE_TIMEOUT"]] = None`; revokes current `AuthSession`, records `UserAccessLog(event_type="LOGOUT")`, sets `request.state.refreshed_token = None` and `request.state.clear_session_cookie = True` (mutually exclusive with refresh in middleware!).
  - `POST /api/v1/auth/change-password`: accepts `request: Request`; revokes all other active `AuthSession` rows for `current_user.id` (guarding `if current_sid:`).
  - `PUT /api/v1/users/{user_id}`: revokes active `AuthSession` rows on `is_active=False` (`USER_DEACTIVATED`) OR admin password reset (`PASSWORD_CHANGED`, excluding `current_sid` only if editing self).
  - `DELETE /api/v1/users/{user_id}`: deletes `AuthSession` rows for that user before `db.delete(user)`.
- **Middleware (`main.py`):**
  - `CORSMiddleware` configured with `expose_headers=["X-App-Build-Id", "X-Session-Expires-At", "X-Session-Idle-Timeout", "X-Auth-Reason"]`.
  - In `add_security_headers`:
    - If `getattr(request.state, "clear_session_cookie", False)` OR (`response.status_code == 401` and `settings.SESSION_COOKIE_NAME in request.cookies` and not path.endswith("/auth/login")): call `clear_session_cookie(response, request)`.
    - Else if `getattr(request.state, "refreshed_token", None)`: call `set_session_cookie(response, request, refreshed_token)`.
    - If `getattr(request.state, "session_expires_at", None)`: set `X-Session-Expires-At` (ISO UTC) and `X-Session-Idle-Timeout`.

### 5.2 Cache-Control & Build Version Detection

- **`NanoGlp/frontend/vite.config.js`:** Custom plugin generates unique `buildId` ONLY when `command === 'build'` (`serve` uses `'dev'`), injects `define.__APP_BUILD_ID__`, and writes `dist/version.json`.
- **`NanoGlp/backend/app/utils/build_version.py`:** `get_frontend_build_id(dist_dir)` reads `version.json` cached by `mtime_ns` (fallback: 12-char SHA-256 of `index.html`, or `"dev"`).
- **`NanoGlp/backend/app/main.py` & `health.py`:**
  - Always set `X-App-Build-Id` header on every HTTP response.
  - Cache-Control in middleware (preserving any explicit `Cache-Control` already set by export/file endpoints):
    - `/assets/*` (status 200): `Cache-Control: public, max-age=31536000, immutable`
    - Response `content-type` starting with `text/html` OR path ending with `/version.json`: `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`, `Pragma: no-cache`, `Expires: 0`
    - `/api/v1/health`, `/api/health`, `/api/v1/auth/*`, `/api/auth/*`: `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`, `Pragma: no-cache`
  - `GET /api/v1/health` includes `"build_id": get_frontend_build_id(FRONTEND_DIST_DIR)`.

### 5.3 Frontend Auth, Idle Guard & `AppVersionBanner`

- **`api.js`:** `withCredentials: true`, default header `X-Requested-With: XMLHttpRequest`. One-time safe legacy cleanup (`try { localStorage?.removeItem?.(...) } catch {}`) removes `nanolab_glp_jwt` & `nanolab_glp_user`. Response & error interceptors call `reportServerBuildId(headers['x-app-build-id'])` and `reportSessionHeaders(headers)`. On `401` (excluding `/auth/login`), dispatches `CustomEvent('nanolab:unauthorized', { detail: { reason, message } })`. Adds `touchSessionApi()`, `logoutApi(sessionId, reason)`, and optional 2nd `config` param to `getAccessPresence(params, config)` & `getAccessLogs(params, config)`.
- **`sessionIdle.js` + `AuthContext.jsx` + `Login.jsx`:**
  - Cookie-first restore via `getMe()` on mount (tracks auth in-memory via `userRef`, NEVER stores JWT in `localStorage`).
  - Tracks real DOM interaction (`pointerdown`, `keydown`, `wheel`, `touchstart`, `input`, `click`), writing throttled `Date.now()` to `localStorage` key `nanolab_glp_last_activity` (multi-tab shared idle tracking). Sends throttled `touchSessionApi()` at most once every 5 minutes ONLY when DOM interaction occurred.
  - Checks idle deadline every 30s and on `focus`/`visibilitychange`/`pageshow` (handles laptop sleep/wake). At >= `idleTimeoutMs` (default 2h from `X-Session-Idle-Timeout` or 7,200,000 ms), calls `logout('IDLE_TIMEOUT')`, broadcasts `{ type: 'LOGOUT', reason: 'IDLE_TIMEOUT', ts }` via `nanolab_glp_auth_sync`, stores notice in `sessionStorage`, and `Login.jsx` displays the amber idle-logout notice.
  - Only broadcasts cross-tab logout when previously authenticated; also syncs `{ type: 'LOGIN', userId, ts }` across tabs so switching accounts in Tab B refreshes Tab A.
  - Guards `document`, `sessionStorage`, `window.location` for Node unit test environments.
- **`appVersion.js` + `AppVersionBanner.jsx` + `App.jsx`:**
  - Disabled automatically when `CURRENT_BUILD_ID === 'dev'` or `serverBuildId === 'dev'`.
  - Checks `/api/v1/health` (`cache: 'no-store'`) on `focus`, `visibilitychange` (visible), `online`, and every 5 minutes; also reacts instantly to `X-App-Build-Id` from any API response.
  - Mounted in `App.jsx` ABOVE the `/login` route short-circuit so idle `/login` tabs also get updates.
  - When mismatch detected: shows persistent top **"Yeni sürüm yüklendi — Şimdi Yenile"** banner (manual click bypasses loop guard) and automatically hard-reloads via `window.location.assign(location.pathname + location.search + location.hash)` as soon as `location.pathname` changes away from the pathname where the update was detected (protected by a single-shot `sessionStorage` loop guard per `build_id`).
  - Listens for `vite:preloadError`, calls `event.preventDefault()`, and performs single-shot clean reload.
