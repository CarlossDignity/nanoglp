import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  ACTIVITY_STORAGE_KEY, ensureActivitySession, newActivitySession,
  readActivitySession, startActivityTracker,
} from '../src/services/activity.js';

const id = n => '00000000-0000-4000-8000-' + String(n).padStart(12, '0');
function storage() {
  const values = new Map();
  return {
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key),
  };
}
function fixture(overrides = {}) {
  const f = { opens: [], beats: [], clears: 0, current: true, events: new EventTarget() };
  const tracker = startActivityTracker({
    sessionId: id(1), openingId: id(2),
    open: async (...args) => { f.opens.push(args); },
    heartbeat: async (...args) => { f.beats.push(args); },
    isCurrent: () => f.current, events: f.events, makeId: () => id(3),
    setIntervalFn: (callback, ms) => {
      assert.equal(ms, 60_000); f.tick = callback; return 1;
    },
    clearIntervalFn: () => { f.clears++; },
    ...overrides,
  });
  f.tracker = tracker;
  return f;
}

test('same browser tabs/reload share a session; login/user change starts a new one', () => {
  const s = storage();
  const first = ensureActivitySession(1, s, () => id(1));
  assert.deepEqual(ensureActivitySession(1, s, () => id(2)), first);
  assert.equal(newActivitySession(1, s, () => id(2)).id, id(2));
  assert.equal(ensureActivitySession(2, s, () => id(3)).id, id(3));
  s.setItem(ACTIVITY_STORAGE_KEY, 'invalid JSON');
  assert.equal(readActivitySession(s), null);
  s.setItem(ACTIVITY_STORAGE_KEY, JSON.stringify({ id: 'bad', userId: '1' }));
  assert.equal(readActivitySession(s), null);
});

test('open occurs once; 60 second heartbeats do not create more openings', async () => {
  const f = fixture();
  try {
    await f.tracker.pulse();
    assert.deepEqual(f.opens, [[id(1), id(2)]]);
    await f.tick(); await f.tick(); await f.tick();
    assert.equal(f.opens.length, 1);
    assert.equal(f.beats.length, 3);
  } finally { f.tracker.stop(); }
});

test('document refresh reuses session but has a separate opening; cleanup never logs out', async () => {
  const first = fixture();
  await first.tracker.pulse();
  first.tracker.stop();
  const second = fixture({ openingId: id(4) });
  try {
    await second.tracker.pulse();
    assert.deepEqual(first.opens, [[id(1), id(2)]]);
    assert.deepEqual(second.opens, [[id(1), id(4)]]);
    await first.tick();
    assert.equal(first.beats.length, 0);
  } finally { second.tracker.stop(); }
});

test('closing one tab leaves another tab sending signals for the same session', async () => {
  const a = fixture();
  const b = fixture({ openingId: id(4) });
  try {
    await Promise.all([a.tracker.pulse(), b.tracker.pulse()]);
    a.tracker.stop();
    await b.tick();
    assert.deepEqual(b.beats, [[id(1)]]);
    assert.equal(a.beats.length, 0);
  } finally { a.tracker.stop(); b.tracker.stop(); }
});

test('tab hiding does not close a session; focus and online update the signal', async () => {
  const f = fixture();
  try {
    await f.tracker.pulse();
    f.events.dispatchEvent(new Event('visibilitychange'));
    assert.equal(f.clears, 0);
    assert.equal(f.opens.length, 1);
    f.events.dispatchEvent(new Event('focus'));
    await f.tracker.pulse();
    f.events.dispatchEvent(new Event('online'));
    await f.tracker.pulse();
    assert.equal(f.beats.length, 2);
    assert.equal(f.opens.length, 1);
  } finally { f.tracker.stop(); }
});

test('a back/forward cache restore records a new opening, not a LOGIN', async () => {
  const f = fixture();
  try {
    await f.tracker.pulse();
    const event = new Event('pageshow');
    Object.defineProperty(event, 'persisted', { value: true });
    f.events.dispatchEvent(event);
    await f.tracker.pulse();
    assert.deepEqual(f.opens, [[id(1), id(2)], [id(1), id(3)]]);
  } finally { f.tracker.stop(); }
});

test('a network error retries the same opening ID and never clears credentials', async () => {
  let attempts = 0;
  const f = fixture({ open: async () => { attempts++; if (attempts === 1) throw new Error('offline'); } });
  try {
    await f.tracker.pulse();
    assert.equal(f.clears, 0);
    await f.tick();
    assert.equal(attempts, 2);
    await f.tick();
    assert.equal(f.beats.length, 1);
  } finally { f.tracker.stop(); }
});

test('closed session response stops tracking; stale tabs do not reopen it', async () => {
  let calls = 0;
  const f = fixture({ open: async () => { calls++; throw { response: { status: 409 } }; } });
  await f.tracker.pulse();
  await f.tick();
  assert.equal(calls, 1);
  assert.equal(f.clears, 1);
});

test('storage logout/token change stops signals and removes wake listeners', async () => {
  const f = fixture();
  await f.tracker.pulse();
  f.current = false;
  await f.tick();
  f.events.dispatchEvent(new Event('online'));
  await f.tracker.pulse();
  assert.equal(f.beats.length, 0);
  assert.equal(f.clears, 1);
});

test('overlapping timer/focus events share one request', async () => {
  let complete;
  let calls = 0;
  const f = fixture({ open: () => { calls++; return new Promise(resolve => { complete = resolve; }); } });
  await Promise.resolve();
  const a = f.tracker.pulse();
  const b = f.tick();
  f.events.dispatchEvent(new Event('focus'));
  assert.equal(a, b);
  assert.equal(calls, 1);
  complete();
  await a;
  assert.equal(f.clears, 0);
  f.tracker.stop();
});
