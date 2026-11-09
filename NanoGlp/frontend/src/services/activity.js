// Observation only: stopping a timer never logs out or revokes authentication.
export const ACTIVITY_STORAGE_KEY = 'nanolab_glp_activity_session';
export const HEARTBEAT_MS = 60_000;

export function activityId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  const bytes = new Uint8Array(16);
  globalThis.crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

export function readActivitySession(storage = globalThis.localStorage) {
  try {
    const value = JSON.parse(storage.getItem(ACTIVITY_STORAGE_KEY) || 'null');
    return value && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value.id)
      && value.userId != null ? value : null;
  } catch {
    return null;
  }
}

export function newActivitySession(userId, storage = globalThis.localStorage, makeId = activityId) {
  const value = { id: makeId(), userId: String(userId) };
  storage.setItem(ACTIVITY_STORAGE_KEY, JSON.stringify(value));
  return value;
}

export function ensureActivitySession(userId, storage = globalThis.localStorage, makeId = activityId) {
  const current = readActivitySession(storage);
  return current && current.userId === String(userId)
    ? current : newActivitySession(userId, storage, makeId);
}

export function startActivityTracker({
  sessionId, openingId, open, heartbeat, isCurrent,
  events = globalThis.window, makeId = activityId,
  setIntervalFn = globalThis.setInterval, clearIntervalFn = globalThis.clearInterval,
}) {
  let stopped = false;
  let registered = false;
  let pending = null;
  let currentOpeningId = openingId;
  let timer;

  function stop() {
    if (stopped) return;
    stopped = true;
    clearIntervalFn(timer);
    events?.removeEventListener('focus', wake);
    events?.removeEventListener('online', wake);
    events?.removeEventListener('pageshow', show);
  }

  function pulse() {
    if (stopped) return Promise.resolve();
    if (!isCurrent()) { stop(); return Promise.resolve(); }
    if (pending) return pending;
    const requestOpening = currentOpeningId;
    pending = Promise.resolve()
      .then(() => {
        if (stopped || !isCurrent()) return;
        return registered ? heartbeat(sessionId) : open(sessionId, requestOpening);
      })
      .then(() => {
        if (currentOpeningId === requestOpening) registered = true;
      })
      .catch(error => {
        // A closed/foreign session stays closed. Network failures retry later.
        if ([403, 409].includes(error?.response?.status)) stop();
      })
      .finally(() => {
        pending = null;
        if (!stopped && currentOpeningId !== requestOpening) pulse();
      });
    return pending;
  }

  function wake() { pulse(); }
  function show(event) {
    if (event.persisted) {
      // Returning from back/forward cache is another observed app opening.
      currentOpeningId = makeId();
      registered = false;
    }
    pulse();
  }
  timer = setIntervalFn(pulse, HEARTBEAT_MS);
  events?.addEventListener('focus', wake);
  events?.addEventListener('online', wake);
  events?.addEventListener('pageshow', show);
  pulse();
  return { stop, pulse };
}
