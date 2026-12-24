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
