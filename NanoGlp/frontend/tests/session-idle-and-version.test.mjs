import { webcrypto } from 'node:crypto';
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

if (!globalThis.crypto) Object.defineProperty(globalThis, 'crypto', { value: webcrypto, configurable: true });
const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.session-idle-'));
after(() => rm(temp, { recursive: true, force: true }));

function makeStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => { map.set(k, String(v)); },
    removeItem: (k) => { map.delete(k); },
    clear: () => { map.clear(); },
    _map: map,
  };
}

function nodeText(node) {
  if (!node) return '';
  if (typeof node === 'string') return node;
  if (Array.isArray(node)) return node.map(nodeText).join('');
  if (node.children) return node.children.map(nodeText).join('');
  return '';
}

test('Task 3.1: api.js purges legacy localStorage JWT, uses cookie credentials + CSRF header, and propagates idle 401 reason', async () => {
  const ls = makeStorage({
    nanolab_glp_jwt: 'old-jwt-token',
    nanolab_glp_user: '{"id":1}',
    nanolab_theme: 'dark',
  });
  globalThis.localStorage = ls;
  const win = new EventTarget();
  globalThis.window = win;

  const entry = join(temp, 'api-check.mjs');
  await build({
    stdin: {
      resolveDir: root,
      contents: `
        export { default as api, TOKEN_STORAGE_KEY, USER_STORAGE_KEY, touchSessionApi, logoutApi, getAccessPresence, getAccessLogs } from '../src/services/api.js';
      `,
    },
    outfile: entry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    define: { 'import.meta.env': '{}' },
  });

  const mod = await import(pathToFileURL(entry));
  assert.equal(ls.getItem('nanolab_glp_jwt'), null, 'Legacy JWT must be purged on boot');
  assert.equal(ls.getItem('nanolab_glp_user'), null, 'Legacy user JSON must be purged on boot');
  assert.equal(ls.getItem('nanolab_theme'), 'dark', 'Non-auth preferences must remain intact');

  const captured = [];
  mod.api.defaults.adapter = async (config) => {
    captured.push(config);
    if (config.url === '/auth/me') {
      const err = new Error('Unauthorized');
      err.config = config;
      err.response = {
        status: 401,
        headers: { 'x-auth-reason': 'SESSION_IDLE_EXPIRED' },
        data: { detail: '2 saat hareketsizlik nedeniyle oturumunuz güvenlik amaçlı kapatıldı. Lütfen tekrar giriş yapın.' },
      };
      throw err;
    }
    return { status: 200, statusText: 'OK', headers: {}, data: { status: 'ok' }, config };
  };

  await mod.touchSessionApi();
  assert.equal(captured[0].url, '/auth/touch');
  assert.equal(captured[0].withCredentials, true);
  assert.equal(captured[0].headers['X-Requested-With'], 'XMLHttpRequest');
  assert.equal(captured[0].headers.Authorization, undefined);

  await mod.getAccessPresence({ page: 1 }, { headers: { 'X-Background-Poll': '1' } });
  assert.equal(captured[1].headers['X-Background-Poll'], '1');
  assert.deepEqual(captured[1].params, { page: 1 });

  await mod.logoutApi('sess-1', 'IDLE_TIMEOUT');
  assert.equal(captured[2].url, '/auth/logout');
  assert.deepEqual(JSON.parse(captured[2].data), { session_id: 'sess-1', reason: 'IDLE_TIMEOUT' });

  const unauthEvents = [];
  win.addEventListener('nanolab:unauthorized', (e) => unauthEvents.push(e.detail));
  await assert.rejects(() => mod.api.get('/auth/me'));
  assert.equal(unauthEvents.length, 1);
  assert.equal(unauthEvents[0]?.reason, 'SESSION_IDLE_EXPIRED');
  assert.match(unauthEvents[0]?.message || '', /2 saat hareketsizlik/i);
});

test('Task 3.2: startIdleMonitor enforces 2h idle, sleep/wake expiry, multi-tab activity sharing, and 5m throttled touch', async () => {
  const entry = join(temp, 'idle-monitor.mjs');
  await build({
    stdin: {
      resolveDir: root,
      contents: `export * from '../src/services/sessionIdle.js';`,
    },
    outfile: entry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
  });
  const idleMod = await import(pathToFileURL(entry));

  const ls = makeStorage();
  const win = new EventTarget();
  const doc = new EventTarget();
  doc.visibilityState = 'visible';

  let now = 1_700_000_000_000;
  let timerCb = null;
  let idleCount = 0;
  let touchCount = 0;

  const monitor = idleMod.startIdleMonitor({
    idleTimeoutMs: 120 * 60 * 1000,
    touchThrottleMs: 5 * 60 * 1000,
    storageWriteThrottleMs: 15 * 1000,
    checkIntervalMs: 30 * 1000,
    nowFn: () => now,
    storage: ls,
    windowTarget: win,
    documentTarget: doc,
    setIntervalFn: (cb) => { timerCb = cb; return 1; },
    clearIntervalFn: () => { timerCb = null; },
    onIdle: () => { idleCount += 1; },
    onTouch: async () => { touchCount += 1; },
  });

  // Passive timer ticks without user interaction must NOT call touch
  now += 10 * 60 * 1000; // T+10m
  timerCb();
  assert.equal(touchCount, 0, 'Passive check timer must never call touch');
  assert.equal(idleCount, 0);

  // Real interaction at T+10m triggers touch (>5m since boot)
  win.dispatchEvent(new Event('pointerdown'));
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(touchCount, 1);

  // Another interaction 2 minutes later is throttled (no second touch)
  now += 2 * 60 * 1000; // T+12m
  win.dispatchEvent(new Event('keydown'));
  await Promise.resolve();
  assert.equal(touchCount, 1);

  // Interaction 6 minutes after last touch triggers second touch
  now += 6 * 60 * 1000; // T+18m
  win.dispatchEvent(new Event('click'));
  await Promise.resolve();
  await Promise.resolve();
  assert.equal(touchCount, 2);

  // Another tab updates localStorage at T+110m -> current tab must NOT expire at T+140m (only 30m idle)
  now += 92 * 60 * 1000; // T+110m
  ls.setItem(idleMod.LAST_ACTIVITY_STORAGE_KEY, String(now));
  now += 30 * 60 * 1000; // T+140m (122m since local interaction, only 30m since Tab B interaction)
  timerCb();
  assert.equal(idleCount, 0, 'Activity in another tab must keep this tab alive');

  // Laptop sleeps 125m (no interaction in any tab), wakes up and user clicks -> MUST expire instead of resurrecting!
  now += 125 * 60 * 1000; // T+265m (155m since Tab B activity)
  win.dispatchEvent(new Event('pointerdown'));
  assert.equal(idleCount, 1, 'Wake-up interaction after >2h idle must trigger idle logout, not extend session');
  assert.equal(touchCount, 2, 'Expired wake-up interaction must not call touch');
  monitor.stop();
});

test('Task 3.3: AuthContext + Login cookie-first lifecycle, idle notice banner, and cross-tab auth sync', async () => {
  const entry = join(temp, 'auth-login.mjs');
  await build({
    stdin: {
      resolveDir: root,
      contents: `
        export { AuthProvider, useAuth } from '../src/state/AuthContext.jsx';
        export { default as Login } from '../src/pages/Login.jsx';
        export { AUTH_SYNC_STORAGE_KEY, IDLE_NOTICE_STORAGE_KEY, readIdleNotice } from '../src/services/sessionIdle.js';
      `,
    },
    outfile: entry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    define: { 'import.meta.env': '{}' },
    plugins: [{
      name: 'auth-login-stubs',
      setup(b) {
        b.onResolve({ filter: /services\/api$|state\/PreferencesContext$|^react-router-dom$/ }, (a) => ({
          path: a.path,
          namespace: 'stub',
        }));
        b.onLoad({ filter: /.*/, namespace: 'stub' }, ({ path }) => {
          if (path === 'react-router-dom') {
            return {
              resolveDir: root,
              contents: `
                import React from 'react';
                export const useLocation = () => ({ pathname: '/login', state: null });
                export const useNavigate = () => () => {};
                export const Navigate = ({ to }) => React.createElement('span', null, 'NAV:' + to);
              `,
            };
          }
          if (path.endsWith('PreferencesContext')) {
            return {
              resolveDir: root,
              contents: `
                export const usePreferences = () => ({ theme: 'light', lang: 'tr', t: (tr) => tr, syncUserLanguagePreference: () => {} });
                export const ThemeLanguageControls = () => null;
              `,
            };
          }
          return {
            resolveDir: root,
            contents: `
              export const TOKEN_STORAGE_KEY = 'nanolab_glp_jwt';
              export const USER_STORAGE_KEY = 'nanolab_glp_user';
              export const purgeLegacyAuthStorage = (s = globalThis.localStorage) => { try { s?.removeItem?.(TOKEN_STORAGE_KEY); s?.removeItem?.(USER_STORAGE_KEY); } catch {} };
              export const getMe = () => globalThis.sessionFixture.getMe();
              export const loginApi = (u, p) => globalThis.sessionFixture.loginApi(u, p);
              export const logoutApi = (...a) => globalThis.sessionFixture.logoutApi(...a);
              export const touchSessionApi = () => globalThis.sessionFixture.touchSessionApi();
              export const openActivityApi = async () => ({ data: {} });
              export const heartbeatActivityApi = async () => ({ data: {} });
              export const extractError = (_, fb) => fb;
            `,
          };
        });
      },
    }],
  });

  const { AuthProvider, useAuth, Login, AUTH_SYNC_STORAGE_KEY, readIdleNotice } = await import(pathToFileURL(entry));
  const ls = makeStorage({ nanolab_glp_jwt: 'stale-jwt', nanolab_glp_user: '{"id":99}' });
  const ss = makeStorage();
  const win = new EventTarget();
  const doc = new EventTarget();
  doc.visibilityState = 'visible';
  globalThis.localStorage = ls;
  globalThis.sessionStorage = ss;
  globalThis.window = win;
  globalThis.document = doc;

  const user1 = { id: 10, username: 'esra', role: 'SALES', full_name: 'Esra', allowed_menus: ['samples'] };
  const user2 = { id: 20, username: 'koray', role: 'TRM_KABUL', full_name: 'Koray', allowed_menus: ['samples'] };
  let activeUser = null;
  const fx = (globalThis.sessionFixture = {
    logoutCalls: [],
    getMeCalls: 0,
    getMe: async () => {
      fx.getMeCalls += 1;
      if (!activeUser) throw { response: { status: 401 } };
      return { data: activeUser, headers: { 'x-session-idle-timeout': '7200' } };
    },
    loginApi: async (u) => {
      activeUser = u === 'koray' ? user2 : user1;
      return {
        data: {
          access_token: 'cookie-only-jwt',
          token_type: 'bearer',
          user: activeUser,
          idle_timeout_seconds: 7200,
        },
      };
    },
    logoutApi: async (...args) => {
      fx.logoutCalls.push(args);
      activeUser = null;
      return { data: { status: 'ok' } };
    },
    touchSessionApi: async () => ({ data: { status: 'ok' } }),
  });

  let authApi;
  function Harness() {
    authApi = useAuth();
    return React.createElement(
      'div',
      null,
      React.createElement('span', { 'data-testid': 'auth-state' }, authApi.isAuthenticated ? `IN:${authApi.user.username}` : 'OUT'),
      !authApi.isAuthenticated ? React.createElement(Login) : null,
    );
  }

  let view;
  await act(async () => {
    view = create(React.createElement(AuthProvider, null, React.createElement(Harness)));
  });

  try {
    assert.equal(ls.getItem('nanolab_glp_jwt'), null, 'AuthProvider boot must purge legacy JWT');
    assert.equal(nodeText(view.root.findByProps({ 'data-testid': 'auth-state' })), 'OUT');

    // Login: must NEVER store JWT or user JSON in localStorage
    await act(async () => {
      await authApi.login('esra', 'pass');
    });
    assert.equal(nodeText(view.root.findByProps({ 'data-testid': 'auth-state' })), 'IN:esra');
    assert.equal(ls.getItem('nanolab_glp_jwt'), null);
    assert.equal(ls.getItem('nanolab_glp_user'), null);

    // Server 401 SESSION_IDLE_EXPIRED -> logs out, persists idle notice, Login shows amber banner
    const EventCtor = globalThis.CustomEvent || globalThis.Event;
    const evt = globalThis.CustomEvent
      ? new EventCtor('nanolab:unauthorized', {
          detail: {
            reason: 'SESSION_IDLE_EXPIRED',
            message: '2 saat hareketsizlik nedeniyle oturumunuz güvenlik amaçlı kapatıldı. Lütfen tekrar giriş yapın.',
          },
        })
      : new EventCtor('nanolab:unauthorized');
    await act(async () => {
      win.dispatchEvent(evt);
    });
    assert.equal(nodeText(view.root.findByProps({ 'data-testid': 'auth-state' })), 'OUT');
    assert.match(readIdleNotice(ss) || '', /2 saat hareketsizlik/i);
    assert.match(nodeText(view.root), /2 saat hareketsizlik/i);

    // Sign in again -> clears idle notice
    await act(async () => {
      await authApi.login('esra', 'pass');
    });
    assert.equal(readIdleNotice(ss), null);

    // Cross-tab LOGIN with different userId re-syncs user via getMe()
    activeUser = user2;
    const loginSync = new Event('storage');
    Object.defineProperty(loginSync, 'key', { value: AUTH_SYNC_STORAGE_KEY });
    Object.defineProperty(loginSync, 'newValue', { value: JSON.stringify({ type: 'LOGIN', userId: 20, ts: Date.now() }) });
    await act(async () => {
      win.dispatchEvent(loginSync);
    });
    assert.equal(nodeText(view.root.findByProps({ 'data-testid': 'auth-state' })), 'IN:koray');

    // Cross-tab LOGOUT signs out without calling logoutApi again
    const prevLogoutCount = fx.logoutCalls.length;
    const logoutSync = new Event('storage');
    Object.defineProperty(logoutSync, 'key', { value: AUTH_SYNC_STORAGE_KEY });
    Object.defineProperty(logoutSync, 'newValue', { value: JSON.stringify({ type: 'LOGOUT', reason: 'LOGOUT', ts: Date.now() }) });
    await act(async () => {
      win.dispatchEvent(logoutSync);
    });
    assert.equal(nodeText(view.root.findByProps({ 'data-testid': 'auth-state' })), 'OUT');
    assert.equal(fx.logoutCalls.length, prevLogoutCount, 'Cross-tab logout must not send duplicate POST /auth/logout');
  } finally {
    await act(async () => { view.unmount(); });
  }
});

test('Task 4.1: appVersion store dev-mode safety, mismatch detection, single-shot loop guard, manual bypass, and preloadError recovery', async () => {
  const entry = join(temp, 'app-version-store.mjs');
  await build({
    stdin: {
      resolveDir: root,
      contents: `export * from '../src/services/appVersion.js';`,
    },
    outfile: entry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    define: { __APP_BUILD_ID__: JSON.stringify('dev') },
  });
  const mod = await import(pathToFileURL(entry));

  // 1) Dev mode ignores server build mismatches and never reloads
  const devReloads = [];
  const devStore = mod.createAppVersionStore({
    currentBuildId: 'dev',
    storage: makeStorage(),
    reloadFn: (href) => devReloads.push(href),
  });
  devStore.reportServerBuildId('prod-build-2');
  assert.equal(devStore.getState().updateAvailable, false);
  assert.equal(devReloads.length, 0);

  // 2) Production build detects mismatch from reportServerBuildId and health polling
  const ss = makeStorage();
  const reloads = [];
  const fetchCalls = [];
  const prodStore = mod.createAppVersionStore({
    currentBuildId: 'build-v1',
    storage: ss,
    reloadFn: (href) => reloads.push(href),
    fetchFn: async (url, opts) => {
      fetchCalls.push({ url, opts });
      return {
        ok: true,
        headers: { get: (k) => (k.toLowerCase() === 'x-app-build-id' ? 'build-v2' : null) },
        json: async () => ({ status: 'ok', build_id: 'build-v2' }),
      };
    },
  });

  // Server reporting 'dev' or same build is ignored
  prodStore.reportServerBuildId('dev');
  prodStore.reportServerBuildId('build-v1');
  assert.equal(prodStore.getState().updateAvailable, false);

  await prodStore.checkForAppUpdate({ force: true });
  assert.equal(fetchCalls.length, 1);
  assert.equal(fetchCalls[0].opts.cache, 'no-store');
  assert.equal(prodStore.getState().updateAvailable, true);
  assert.equal(prodStore.getState().latestBuildId, 'build-v2');

  // Auto reload is single-shot guarded per build_id
  assert.equal(prodStore.triggerCleanReload({ manual: false, targetPath: '/planning' }), true);
  assert.deepEqual(reloads, ['/planning']);
  assert.equal(prodStore.triggerCleanReload({ manual: false, targetPath: '/studies' }), false, 'Same build_id must not trigger infinite reload loop');
  assert.deepEqual(reloads, ['/planning']);

  // Manual click bypasses loop guard
  assert.equal(prodStore.triggerCleanReload({ manual: true }), true);
  assert.equal(reloads.length, 2);

  // A newer build_id resets eligibility for auto reload
  prodStore.reportServerBuildId('build-v3');
  assert.equal(prodStore.triggerCleanReload({ manual: false, targetPath: '/samples' }), true);
  assert.equal(reloads.at(-1), '/samples');

  // vite:preloadError calls preventDefault and triggers single-shot reload
  const win = new EventTarget();
  const preloadReloads = [];
  const preloadStore = mod.createAppVersionStore({
    currentBuildId: 'build-v1',
    storage: makeStorage(),
    reloadFn: (href) => preloadReloads.push(href),
  });
  const uninstall = preloadStore.installPreloadErrorRecovery(win);
  let prevented = false;
  const preloadEvent = new Event('vite:preloadError');
  preloadEvent.preventDefault = () => { prevented = true; };
  win.dispatchEvent(preloadEvent);
  assert.equal(prevented, true);
  assert.equal(preloadReloads.length, 1);
  // Second preload error for same build is loop-guarded
  win.dispatchEvent(preloadEvent);
  assert.equal(preloadReloads.length, 1);
  uninstall();
});

test('Task 4.2: AppVersionBanner preserves current page form state, auto-reloads on route change, and reloads immediately on manual click', async () => {
  const entry = join(temp, 'app-version-banner.mjs');
  await build({
    stdin: {
      resolveDir: root,
      contents: `
        export { default as AppVersionBanner } from '../src/components/AppVersionBanner.jsx';
        export { createAppVersionStore } from '../src/services/appVersion.js';
      `,
    },
    outfile: entry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    define: { __APP_BUILD_ID__: JSON.stringify('build-v1'), 'import.meta.env': '{}' },
    plugins: [{
      name: 'banner-stubs',
      setup(b) {
        b.onResolve({ filter: /state\/PreferencesContext$|^react-router-dom$/ }, (a) => ({
          path: a.path,
          namespace: 'stub',
        }));
        b.onLoad({ filter: /.*/, namespace: 'stub' }, ({ path }) => {
          if (path === 'react-router-dom') {
            return {
              resolveDir: root,
              contents: `export const useLocation = () => globalThis.bannerLocation;`,
            };
          }
          return {
            resolveDir: root,
            contents: `export const usePreferences = () => ({ lang: 'tr', t: (tr) => tr });`,
          };
        });
      },
    }],
  });

  const { AppVersionBanner, createAppVersionStore } = await import(pathToFileURL(entry));
  const ss = makeStorage();
  const reloads = [];
  const store = createAppVersionStore({
    currentBuildId: 'build-v1',
    storage: ss,
    reloadFn: (href) => reloads.push(href),
    fetchFn: async () => ({ ok: true, headers: { get: () => 'build-v1' }, json: async () => ({ build_id: 'build-v1' }) }),
  });

  globalThis.window = new EventTarget();
  globalThis.document = Object.assign(new EventTarget(), { visibilityState: 'visible' });
  globalThis.bannerLocation = { pathname: '/samples', search: '', hash: '' };

  let view;
  await act(async () => {
    view = create(React.createElement(AppVersionBanner, { store }));
  });

  try {
    // Up to date -> hidden
    assert.equal(view.toJSON(), null);

    // Server deploys build-v2 while user is editing on /samples -> show banner, DO NOT reload yet!
    await act(async () => {
      store.reportServerBuildId('build-v2');
    });
    const banner = view.root.findByProps({ 'data-testid': 'app-version-update-banner' });
    assert.match(nodeText(banner), /Yeni sürüm yüklendi/i);
    assert.equal(reloads.length, 0, 'Active page must NOT reload mid-edit');

    // User clicks another route (/planning) -> clean automatic reload to /planning!
    globalThis.bannerLocation = { pathname: '/planning', search: '?view=weekly', hash: '' };
    await act(async () => {
      view.update(React.createElement(AppVersionBanner, { store }));
    });
    assert.deepEqual(reloads, ['/planning?view=weekly']);

    // Manual button ("Şimdi Yenile") bypasses loop guard and triggers immediate reload
    const btn = view.root.findByProps({ 'data-testid': 'app-version-reload-btn' });
    await act(async () => {
      btn.props.onClick();
    });
    assert.equal(reloads.length, 2);
  } finally {
    await act(async () => { view.unmount(); });
  }
});

test('Task 4.3: api.js response and error interceptors feed X-App-Build-Id into appVersion store', async () => {
  const entry = join(temp, 'api-version-wire.mjs');
  await build({
    stdin: {
      resolveDir: root,
      contents: `
        export { default as api } from '../src/services/api.js';
        export { getAppVersionState } from '../src/services/appVersion.js';
      `,
    },
    outfile: entry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    define: { __APP_BUILD_ID__: JSON.stringify('build-100'), 'import.meta.env': '{}' },
  });

  globalThis.localStorage = makeStorage();
  globalThis.window = new EventTarget();
  const { api, getAppVersionState } = await import(pathToFileURL(entry));

  api.defaults.adapter = async (config) => ({
    status: 200,
    statusText: 'OK',
    headers: { 'x-app-build-id': 'build-200' },
    data: { ok: true },
    config,
  });

  assert.equal(getAppVersionState().updateAvailable, false);
  await api.get('/health');
  assert.equal(getAppVersionState().updateAvailable, true);
  assert.equal(getAppVersionState().latestBuildId, 'build-200');
});

test('Task 4.4: review regressions — #hash manual reload, direct /login reactive idle notice, stale mount getMe epoch guard, and idleTimeoutMs non-restart', async () => {
  // 1) #hash manual reload invokes location.reload() instead of same-document assign('/samples#details')
  const verEntry = join(temp, 'hash-reload.mjs');
  await build({
    stdin: { resolveDir: root, contents: `export * from '../src/services/appVersion.js';` },
    outfile: verEntry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    define: { __APP_BUILD_ID__: JSON.stringify('build-v1') },
  });
  const verMod = await import(pathToFileURL(verEntry));
  const locCalls = [];
  globalThis.window = {
    location: {
      pathname: '/samples',
      search: '',
      hash: '#details',
      assign: (u) => locCalls.push(['assign', u]),
      reload: () => locCalls.push(['reload']),
    },
  };
  const hashStore = verMod.createAppVersionStore({ currentBuildId: 'build-v1', storage: makeStorage() });
  hashStore.reportServerBuildId('build-v2');
  // Navigating to a different pathname uses assign()
  hashStore.triggerCleanReload({ manual: false, targetPath: '/planning' });
  // Manual reload on #hash URL bypasses loop guard and invokes location.reload()
  hashStore.triggerCleanReload({ manual: true });
  assert.deepEqual(locCalls, [['assign', '/planning'], ['reload']], 'Route change uses assign(), manual #hash reload uses location.reload()');

  // 2) Direct /login landing shows amber idle notice reactively when mount getMe() returns 401 SESSION_IDLE_EXPIRED,
  //    AND stale mount getMe() resolving after logout() cannot resurrect user
  const authEntry = join(temp, 'review-auth.mjs');
  await build({
    stdin: {
      resolveDir: root,
      contents: `
        export { AuthProvider, useAuth } from '../src/state/AuthContext.jsx';
        export { default as Login } from '../src/pages/Login.jsx';
        export { LAST_ACTIVITY_STORAGE_KEY, reportSessionHeaders } from '../src/services/sessionIdle.js';
      `,
    },
    outfile: authEntry,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
    define: { 'import.meta.env': '{}' },
    plugins: [{
      name: 'review-auth-stubs',
      setup(b) {
        b.onResolve({ filter: /services\/api$|state\/PreferencesContext$|^react-router-dom$/ }, (a) => ({
          path: a.path,
          namespace: 'stub',
        }));
        b.onLoad({ filter: /.*/, namespace: 'stub' }, ({ path }) => {
          if (path === 'react-router-dom') {
            return {
              resolveDir: root,
              contents: `
                import React from 'react';
                export const useLocation = () => ({ pathname: '/login', state: null });
                export const useNavigate = () => () => {};
                export const Navigate = ({ to }) => React.createElement('span', null, 'NAV:' + to);
              `,
            };
          }
          if (path.endsWith('PreferencesContext')) {
            return {
              resolveDir: root,
              contents: `
                export const usePreferences = () => ({ theme: 'light', lang: 'tr', t: (tr) => tr, syncUserLanguagePreference: () => {} });
                export const ThemeLanguageControls = () => null;
              `,
            };
          }
          return {
            resolveDir: root,
            contents: `
              export const TOKEN_STORAGE_KEY = 'nanolab_glp_jwt';
              export const USER_STORAGE_KEY = 'nanolab_glp_user';
              export const getMe = () => globalThis.revFx.getMe();
              export const loginApi = (u, p) => globalThis.revFx.loginApi(u, p);
              export const logoutApi = async () => ({ data: { status: 'ok' } });
              export const touchSessionApi = async () => ({ data: { status: 'ok' } });
              export const openActivityApi = async () => ({ data: {} });
              export const heartbeatActivityApi = async () => ({ data: {} });
              export const extractError = (_, fb) => fb;
            `,
          };
        });
      },
    }],
  });

  const { AuthProvider, useAuth, Login, LAST_ACTIVITY_STORAGE_KEY, reportSessionHeaders } = await import(pathToFileURL(authEntry));
  const ls = makeStorage();
  const ss = makeStorage();
  const win = new EventTarget();
  const doc = Object.assign(new EventTarget(), { visibilityState: 'visible' });
  globalThis.localStorage = ls;
  globalThis.sessionStorage = ss;
  globalThis.window = win;
  globalThis.document = doc;

  let resolveGetMe;
  let rejectGetMe;
  globalThis.revFx = {
    getMe: () => new Promise((res, rej) => { resolveGetMe = res; rejectGetMe = rej; }),
    loginApi: async () => ({
      data: { user: { id: 7, username: 'esra', role: 'SALES', allowed_menus: ['samples'] }, idle_timeout_seconds: 7200 },
    }),
  };

  let authHandle;
  function DirectLoginProbe() {
    authHandle = useAuth();
    return React.createElement('div', null, React.createElement(Login));
  }

  // Case A: User lands directly on /login while getMe() is still pending, then getMe() fails 401 SESSION_IDLE_EXPIRED
  let view;
  await act(async () => {
    view = create(React.createElement(AuthProvider, null, React.createElement(DirectLoginProbe)));
  });
  try {
    await act(async () => {
      win.dispatchEvent(new CustomEvent('nanolab:unauthorized', {
        detail: { reason: 'SESSION_IDLE_EXPIRED', message: '2 saat hareketsizlik nedeniyle oturum kapatıldı.' },
      }));
      rejectGetMe(new Error('401'));
      await Promise.resolve();
    });
    const noticeNode = view.root.findByProps({ 'data-testid': 'login-idle-notice' });
    assert.match(nodeText(noticeNode), /2 saat hareketsizlik/i, 'Direct /login must show idle notice reactively');
  } finally {
    await act(async () => { view.unmount(); });
  }

  // Case B: Stale mount getMe() resolving AFTER explicit logout / unauthorized event must NOT resurrect user,
  //         and dynamic idleTimeoutMs header update must NOT overwrite nanolab_glp_last_activity
  let view2;
  await act(async () => {
    view2 = create(React.createElement(AuthProvider, null, React.createElement(DirectLoginProbe)));
  });
  try {
    // Dispatch unauthorized BEFORE slow mount getMe() resolves
    await act(async () => {
      win.dispatchEvent(new CustomEvent('nanolab:unauthorized', { detail: { reason: 'SESSION_REVOKED' } }));
    });
    await act(async () => {
      resolveGetMe({ data: { id: 7, username: 'esra', role: 'SALES', allowed_menus: ['samples'] } });
      await Promise.resolve();
    });
    assert.equal(authHandle.isAuthenticated, false, 'Stale mount getMe must not resurrect logged-out user');

    // Login, backdate nanolab_glp_last_activity by 20m, then push a new X-Session-Idle-Timeout header -> timestamp must NOT reset!
    await act(async () => {
      await authHandle.login('esra', 'pass');
    });
    const backdated = String(Date.now() - 20 * 60 * 1000);
    ls.setItem(LAST_ACTIVITY_STORAGE_KEY, backdated);
    await act(async () => {
      reportSessionHeaders({ 'x-session-idle-timeout': '3600' });
    });
    assert.equal(ls.getItem(LAST_ACTIVITY_STORAGE_KEY), backdated, 'Updating idleTimeoutMs must NOT restart monitor or overwrite last_activity');
  } finally {
    await act(async () => { view2.unmount(); });
  }
});


