import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';
import {
  clearOtherUserSessionDrafts,
  clearSessionDraft,
  decodeJwtPayload,
  getTokenUserId,
  hasUnsavedWork,
  readSessionDraft,
  saveSessionDraft,
  setUnsavedWork,
} from '../src/utils/unsavedWorkGuard.js';

function createMemoryStorage() {
  const store = new Map();
  return {
    get length() { return store.size; },
    key: (i) => Array.from(store.keys())[i] ?? null,
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(String(k), String(v)); },
    removeItem: (k) => { store.delete(String(k)); },
    clear: () => { store.clear(); },
  };
}

function makeFakeJwt(sub, expOffsetSec = 3600, authSource = 'odoo_sso') {
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const exp = Math.floor(Date.now() / 1000) + expOffsetSec;
  const body = Buffer.from(JSON.stringify({ sub: String(sub), auth_source: authSource, exp })).toString('base64url');
  return `${header}.${body}.sig_${sub}_${exp}`;
}

test('unsavedWorkGuard tracks multiple dirty FM.084/SD forms accurately', () => {
  assert.equal(hasUnsavedWork(), false);
  setUnsavedWork('nanoglp_draft_manual:u10:12:FM084:p1', true);
  assert.equal(hasUnsavedWork(), true);
  setUnsavedWork('nanoglp_draft_sd:u10:12', true);
  setUnsavedWork('nanoglp_draft_manual:u10:12:FM084:p1', false);
  assert.equal(hasUnsavedWork(), true);
  setUnsavedWork('nanoglp_draft_sd:u10:12', false);
  assert.equal(hasUnsavedWork(), false);
});

test('Finding 1: sessionStorage draft backup strictly isolates drafts by GLP user ID and purges other users', () => {
  globalThis.sessionStorage = createMemoryStorage();
  const keyA = 'nanoglp_draft_manual:u10:42:FM084:day3';
  const keyB = 'nanoglp_draft_manual:u20:42:FM084:day3';
  const payloadA = { values: { 'animal_1::weight': '245.5' }, reasons: {} };
  const payloadB = { values: { 'animal_1::weight': '300.0' }, reasons: {} };

  saveSessionDraft(keyA, payloadA, 10);
  saveSessionDraft(keyB, payloadB, 20);
  assert.deepEqual(readSessionDraft(keyA, 10), payloadA);
  // Different user ID reading User A's key MUST get null
  assert.equal(readSessionDraft(keyA, 20), null);
  // Legacy unscoped draft without userId MUST be rejected and cleaned up
  globalThis.sessionStorage.setItem('nanoglp_draft_manual:42:FM084:day3', JSON.stringify({ savedAt: Date.now(), payload: payloadA }));
  assert.equal(readSessionDraft('nanoglp_draft_manual:42:FM084:day3', 20), null);
  assert.equal(globalThis.sessionStorage.getItem('nanoglp_draft_manual:42:FM084:day3'), null);

  // Switching to User 20 purges User 10's drafts while preserving User 20's draft
  clearOtherUserSessionDrafts(20);
  assert.equal(globalThis.sessionStorage.getItem(keyA), null);
  assert.deepEqual(readSessionDraft(keyB, 20), payloadB);

  clearSessionDraft(keyB);
  assert.equal(readSessionDraft(keyB, 20), null);
});

test('Finding 1: FormManualEntrySheet and SdReportWorkspace scope draft keys by authenticated user ID', () => {
  const root = path.resolve(import.meta.dirname, '..');
  const manualSrc = fs.readFileSync(path.join(root, 'src/components/FormManualEntrySheet.jsx'), 'utf8');
  const sdSrc = fs.readFileSync(path.join(root, 'src/components/SdReportWorkspace.jsx'), 'utf8');
  assert.match(manualSrc, /nanoglp_draft_manual:u\$\{/, 'FormManualEntrySheet draft key must include user ID');
  assert.match(sdSrc, /nanoglp_draft_sd:u\$\{/, 'SdReportWorkspace draft key must include user ID');
});

test('decodeJwtPayload and getTokenUserId extract auth_source, exp, and sub cleanly', () => {
  const tok = makeFakeJwt(7, 600, 'odoo_sso');
  const decoded = decodeJwtPayload(tok);
  assert.equal(decoded.auth_source, 'odoo_sso');
  assert.equal(getTokenUserId(tok), '7');
  assert.equal(decodeJwtPayload('malformed'), null);
  assert.equal(getTokenUserId('malformed'), null);
});

test('Finding 1 (behavioral): AuthProvider preserves open form for same-user re-auth, unmounts & purges on different-user takeover, and drops delayed refresh race', async () => {
  const root = path.resolve(import.meta.dirname, '..');
  const tmpDir = fs.mkdtempSync(path.join(import.meta.dirname, '.sso-race-'));
  const entryFile = path.join(tmpDir, 'bundle.mjs');

  try {
    await build({
      stdin: {
        resolveDir: root,
        contents: `
          export { AuthProvider, useAuth, useOptionalAuth } from './src/state/AuthContext.jsx';
          export { default as api, ensureFreshSsoToken, TOKEN_STORAGE_KEY, USER_STORAGE_KEY } from './src/services/api.js';
        `,
      },
      outfile: entryFile,
      bundle: true,
      platform: 'node',
      format: 'esm',
      packages: 'external',
      plugins: [
        {
          name: 'mock-router-and-activity',
          setup(b) {
            b.onResolve({ filter: /^react-router-dom$/ }, () => ({ path: 'router', namespace: 'mock' }));
            b.onLoad({ filter: /^router$/, namespace: 'mock' }, () => ({
              contents: `export const useLocation = () => ({ pathname: '/studies' });`,
            }));
            b.onResolve({ filter: /services\/activity(\.js)?$/ }, () => ({ path: 'activity', namespace: 'mock' }));
            b.onLoad({ filter: /^activity$/, namespace: 'mock' }, () => ({
              contents: `
                export const ACTIVITY_STORAGE_KEY = 'nanolab_glp_activity';
                export const activityId = () => 'act-1';
                export const readActivitySession = () => ({ id: 'sess-1' });
                export const newActivitySession = () => ({ id: 'sess-1' });
                export const ensureActivitySession = () => ({ id: 'sess-1' });
                export const startActivityTracker = () => ({ stop: () => {} });
              `,
            }));
          },
        },
      ],
    });

    const listeners = new Map();
    const docListeners = new Map();
    const local = createMemoryStorage();
    const sess = createMemoryStorage();

    globalThis.localStorage = local;
    globalThis.sessionStorage = sess;
    globalThis.Event = class SimpleEvent { constructor(type) { this.type = type; } };
    globalThis.CustomEvent = class SimpleCustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
    globalThis.document = {
      visibilityState: 'visible',
      addEventListener: (t, fn) => {
        if (!docListeners.has(t)) docListeners.set(t, new Set());
        docListeners.get(t).add(fn);
      },
      removeEventListener: (t, fn) => docListeners.get(t)?.delete(fn),
    };
    globalThis.window = {
      location: { href: 'http://localhost:8080/glp/studies', origin: 'http://localhost:8080' },
      addEventListener: (t, fn) => {
        if (!listeners.has(t)) listeners.set(t, new Set());
        listeners.get(t).add(fn);
      },
      removeEventListener: (t, fn) => listeners.get(t)?.delete(fn),
      dispatchEvent: (ev) => {
        for (const fn of Array.from(listeners.get(ev.type) || [])) fn(ev);
      },
      setInterval: () => 1,
      clearInterval: () => {},
    };

    const { AuthProvider, ensureFreshSsoToken, TOKEN_STORAGE_KEY, USER_STORAGE_KEY, api } = await import(
      pathToFileURL(entryFile).href
    );

    const userA = { id: 10, username: 'tech_a', full_name: 'Tech A', role: 'TECHNICIAN', roles: ['TECHNICIAN'], allowed_menus: ['my_tasks'] };
    const userB = { id: 20, username: 'sd_b', full_name: 'SD B', role: 'STUDY_DIRECTOR', roles: ['STUDY_DIRECTOR'], allowed_menus: ['studies'] };
    const tokA1 = makeFakeJwt(10, 300, 'odoo_sso');
    const tokA2 = makeFakeJwt(10, 3600, 'odoo_sso');
    const tokAStaleRefresh = makeFakeJwt(10, 3500, 'odoo_sso');
    const tokB1 = makeFakeJwt(20, 3600, 'odoo_sso');

    let resolveDelayedRefresh = null;
    let meCalls = 0;
    api.defaults.adapter = async (cfg) => {
      if (cfg.url.includes('/auth/me')) {
        meCalls += 1;
        const sub = getTokenUserId(local.getItem(TOKEN_STORAGE_KEY));
        return { data: sub === '20' ? userB : userA, status: 200, statusText: 'OK', headers: {}, config: cfg };
      }
      if (cfg.url.includes('/auth/sso/odoo/status')) {
        return { data: { enabled: true, local_login_enabled: false, sso_start_url: '/nanoglp/sso/start' }, status: 200, statusText: 'OK', headers: {}, config: cfg };
      }
      if (cfg.url.includes('/auth/sso/odoo/refresh')) {
        return new Promise((resolve) => {
          resolveDelayedRefresh = () => resolve({
            data: { access_token: tokAStaleRefresh, token_type: 'bearer', user: userA },
            status: 200,
            statusText: 'OK',
            headers: {},
            config: cfg,
          });
        });
      }
      return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config: cfg };
    };

    // 1) Mount AuthProvider with User A and a stateful child simulating an open FM.084 modal
    local.setItem(TOKEN_STORAGE_KEY, tokA1);
    local.setItem(USER_STORAGE_KEY, JSON.stringify(userA));
    let mountCount = 0;
    let childStateRef = { value: '' };
    function MockFm084Form() {
      const [val, setVal] = React.useState('initial');
      React.useEffect(() => {
        mountCount += 1;
        setVal('USER_A_UNSAVED_FM084_VALUE');
        saveSessionDraft('nanoglp_draft_manual:u10:42:FM084:p1', { values: { a: '245.5' } }, 10);
        setUnsavedWork('nanoglp_draft_manual:u10:42:FM084:p1', true);
      }, []);
      childStateRef.value = val;
      return React.createElement('div', { 'data-testid': 'mock-fm084' }, val);
    }

    let renderer;
    await act(async () => {
      renderer = create(React.createElement(AuthProvider, null, React.createElement(MockFm084Form)));
    });
    assert.equal(mountCount, 1);
    assert.equal(childStateRef.value, 'USER_A_UNSAVED_FM084_VALUE');

    // 2) Session expires while User A has unsaved FM.084 data -> overlay appears, form stays mounted!
    await act(async () => {
      local.removeItem(TOKEN_STORAGE_KEY);
      window.dispatchEvent(new Event('nanolab:session-expired-preserve'));
    });
    assert.equal(mountCount, 1, 'Open form must NOT unmount during session-expired-preserve');
    assert.ok(renderer.root.findByProps({ 'data-testid': 'session-expired-preserve-overlay' }));

    // 3) SAME USER A re-authenticates in a new tab -> overlay closes, open form stays mounted with unsaved state!
    await act(async () => {
      local.setItem(TOKEN_STORAGE_KEY, tokA2);
      local.setItem(USER_STORAGE_KEY, JSON.stringify(userA));
      window.dispatchEvent({ type: 'storage', key: TOKEN_STORAGE_KEY });
    });
    assert.equal(mountCount, 1, 'Same-user re-auth must preserve open form without remounting');
    assert.equal(childStateRef.value, 'USER_A_UNSAVED_FM084_VALUE');
    assert.equal(
      renderer.root.findAllByProps({ 'data-testid': 'session-expired-preserve-overlay' }).length,
      0
    );

    // 4) Start a refresh as User A (exp within 600s), then switch to User B while refresh is in-flight!
    local.setItem(TOKEN_STORAGE_KEY, tokA1); // 300s left -> triggers refresh
    const refreshPromise = ensureFreshSsoToken(600, 10);
    // Simulate User A expiring & DIFFERENT USER B logging in via storage event
    await act(async () => {
      local.removeItem(TOKEN_STORAGE_KEY);
      window.dispatchEvent(new Event('nanolab:session-expired-preserve'));
    });
    await act(async () => {
      local.setItem(TOKEN_STORAGE_KEY, tokB1);
      local.setItem(USER_STORAGE_KEY, JSON.stringify(userB));
      window.dispatchEvent({ type: 'storage', key: TOKEN_STORAGE_KEY });
    });

    // Open form MUST have unmounted & remounted cleanly (mountCount incremented) and User A's draft purged!
    assert.equal(mountCount, 2, 'Different-user login MUST unmount User A open form immediately');
    assert.equal(sess.getItem('nanoglp_draft_manual:u10:42:FM084:p1'), null, 'User A draft must be purged when User B logs in');

    // Now resolve User A's delayed refresh response -> MUST be discarded, NEVER overwrite User B's token!
    assert.ok(resolveDelayedRefresh, 'Delayed refresh should have been in flight');
    resolveDelayedRefresh();
    const refreshOutcome = await refreshPromise;
    assert.equal(refreshOutcome, null, 'Delayed refresh from User A must be discarded');
    assert.equal(local.getItem(TOKEN_STORAGE_KEY), tokB1, 'User B token must remain intact');

    // 5) In-flight save guard: submitting a save expected for User 10 while localStorage holds User 20 MUST abort before adapter!
    let adapterCalled = false;
    api.defaults.adapter = async () => {
      adapterCalled = true;
      return { data: {}, status: 200 };
    };
    await assert.rejects(
      () => api.post('/studies/42/raw-verification/manual-entries/batch', {}, { _expectedUserId: 10 }),
      (err) => err?.isUserChangedAbort === true && err?.response?.status === 409
    );
    assert.equal(adapterCalled, false, 'Mismatched-user save request must abort BEFORE reaching network');
    assert.ok(meCalls >= 1);
    await act(async () => {
      renderer?.unmount();
    });
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
