import test from 'node:test';
import assert from 'node:assert/strict';
import {
  clearSessionDraft,
  decodeJwtPayload,
  hasUnsavedWork,
  readSessionDraft,
  saveSessionDraft,
  setUnsavedWork,
} from '../src/utils/unsavedWorkGuard.js';

function createMemoryStorage() {
  const store = new Map();
  return {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(String(k), String(v)); },
    removeItem: (k) => { store.delete(String(k)); },
    clear: () => { store.clear(); },
  };
}

test('unsavedWorkGuard tracks multiple dirty FM.084/SD forms accurately', () => {
  assert.equal(hasUnsavedWork(), false);
  setUnsavedWork('nanoglp_draft_manual:12:FM084:p1', true);
  assert.equal(hasUnsavedWork(), true);
  setUnsavedWork('nanoglp_draft_sd:12', true);
  setUnsavedWork('nanoglp_draft_manual:12:FM084:p1', false);
  assert.equal(hasUnsavedWork(), true);
  setUnsavedWork('nanoglp_draft_sd:12', false);
  assert.equal(hasUnsavedWork(), false);
});

test('sessionStorage draft backup preserves FM.084 unsaved inputs and clears after save', () => {
  globalThis.sessionStorage = createMemoryStorage();
  const key = 'nanoglp_draft_manual:42:FM084:day3';
  const payload = { values: { 'animal_1::weight': '245.5', 'animal_1::score': '0' }, reasons: {} };

  saveSessionDraft(key, payload);
  assert.deepEqual(readSessionDraft(key), payload);

  clearSessionDraft(key);
  assert.equal(readSessionDraft(key), null);
});

test('decodeJwtPayload reads auth_source and exp for proactive SSO refresh scheduling', () => {
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const body = Buffer.from(JSON.stringify({ sub: '7', auth_source: 'odoo_sso', exp: 1999999999 })).toString('base64url');
  const decoded = decodeJwtPayload(`${header}.${body}.sig`);
  assert.equal(decoded.auth_source, 'odoo_sso');
  assert.equal(decoded.exp, 1999999999);
  assert.equal(decodeJwtPayload('malformed'), null);
});
