export const DEFAULT_IDLE_TIMEOUT_MS = 120 * 60 * 1000;
export const TOUCH_THROTTLE_MS = 5 * 60 * 1000;
export const STORAGE_WRITE_THROTTLE_MS = 15 * 1000;
export const IDLE_CHECK_INTERVAL_MS = 30 * 1000;

export const LAST_ACTIVITY_STORAGE_KEY = 'nanolab_glp_last_activity';
export const AUTH_SYNC_STORAGE_KEY = 'nanolab_glp_auth_sync';
export const IDLE_NOTICE_STORAGE_KEY = 'nanolab_glp_idle_notice';

export const DEFAULT_IDLE_NOTICE =
  '2 saat hareketsizlik nedeniyle oturumunuz güvenlik amaçlı kapatıldı. Lütfen tekrar giriş yapın.';

export const INTERACTION_EVENTS = [
  'pointerdown',
  'keydown',
  'wheel',
  'touchstart',
  'input',
  'click',
];

function safeGet(storage, key) {
  try {
    return storage?.getItem?.(key) ?? null;
  } catch {
    return null;
  }
}

function safeSet(storage, key, value) {
  try {
    storage?.setItem?.(key, String(value));
  } catch {
    // Ignore storage errors (private browsing, quota, minimal test stubs).
  }
}

function safeRemove(storage, key) {
  try {
    storage?.removeItem?.(key);
  } catch {
    // Ignore storage errors.
  }
}

export function readLastActivity(storage = globalThis.localStorage) {
  const raw = safeGet(storage, LAST_ACTIVITY_STORAGE_KEY);
  if (!raw) return null;
  const parsed = Number(raw);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : null;
}

export function writeLastActivity(timestamp = Date.now(), storage = globalThis.localStorage) {
  if (!Number.isFinite(timestamp) || timestamp <= 0) return;
  safeSet(storage, LAST_ACTIVITY_STORAGE_KEY, String(Math.floor(timestamp)));
}

export function clearLastActivity(storage = globalThis.localStorage) {
  safeRemove(storage, LAST_ACTIVITY_STORAGE_KEY);
}

export function persistIdleNotice(message = DEFAULT_IDLE_NOTICE, storage = globalThis.sessionStorage) {
  const text = typeof message === 'string' && message.trim() ? message.trim() : DEFAULT_IDLE_NOTICE;
  safeSet(storage, IDLE_NOTICE_STORAGE_KEY, text);
}

export function readIdleNotice(storage = globalThis.sessionStorage) {
  const value = safeGet(storage, IDLE_NOTICE_STORAGE_KEY);
  return typeof value === 'string' && value.trim() ? value : null;
}

export function clearIdleNotice(storage = globalThis.sessionStorage) {
  safeRemove(storage, IDLE_NOTICE_STORAGE_KEY);
}

export function broadcastAuthSync(payload, storage = globalThis.localStorage) {
  try {
    safeSet(
      storage,
      AUTH_SYNC_STORAGE_KEY,
      JSON.stringify({
        ...payload,
        ts: Date.now(),
        nonce: Math.random().toString(36).slice(2, 8),
      }),
    );
  } catch {
    // Ignore serialization or storage issues.
  }
}

export function parseAuthSyncEvent(rawValue) {
  if (!rawValue || typeof rawValue !== 'string') return null;
  try {
    const parsed = JSON.parse(rawValue);
    if (!parsed || typeof parsed !== 'object' || typeof parsed.type !== 'string') return null;
    return parsed;
  } catch {
    return null;
  }
}

const sessionHeaderListeners = new Set();

function readHeader(headers, name) {
  if (!headers || typeof headers !== 'object') return null;
  if (typeof headers.get === 'function') {
    const viaGet = headers.get(name);
    if (viaGet !== undefined && viaGet !== null) return viaGet;
  }
  const lower = name.toLowerCase();
  if (headers[lower] !== undefined) return headers[lower];
  if (headers[name] !== undefined) return headers[name];
  const matchedKey = Object.keys(headers).find((k) => k.toLowerCase() === lower);
  return matchedKey ? headers[matchedKey] : null;
}

export function reportSessionHeaders(headers) {
  if (!headers || typeof headers !== 'object') return;
  const rawIdle = readHeader(headers, 'x-session-idle-timeout');
  const rawExpires = readHeader(headers, 'x-session-expires-at');
  const idleSeconds = Number(rawIdle);
  const payload = {
    idleTimeoutMs: Number.isFinite(idleSeconds) && idleSeconds > 0 ? idleSeconds * 1000 : null,
    expiresAt: typeof rawExpires === 'string' && rawExpires ? rawExpires : null,
  };
  if (payload.idleTimeoutMs === null && payload.expiresAt === null) return;
  sessionHeaderListeners.forEach((listener) => {
    try {
      listener(payload);
    } catch {
      // Ignore listener errors.
    }
  });
}

export function subscribeSessionHeaders(listener) {
  if (typeof listener !== 'function') return () => {};
  sessionHeaderListeners.add(listener);
  return () => {
    sessionHeaderListeners.delete(listener);
  };
}

export function startIdleMonitor({
  idleTimeoutMs = DEFAULT_IDLE_TIMEOUT_MS,
  touchThrottleMs = TOUCH_THROTTLE_MS,
  storageWriteThrottleMs = STORAGE_WRITE_THROTTLE_MS,
  checkIntervalMs = IDLE_CHECK_INTERVAL_MS,
  seedActivity = false,
  onIdle,
  onTouch,
  nowFn = () => Date.now(),
  storage = globalThis.localStorage,
  windowTarget = globalThis.window,
  documentTarget = globalThis.document,
  setIntervalFn = globalThis.setInterval,
  clearIntervalFn = globalThis.clearInterval,
} = {}) {
  let stopped = false;
  let idleTriggered = false;
  let currentIdleTimeoutMs =
    Number.isFinite(Number(idleTimeoutMs)) && Number(idleTimeoutMs) > 0
      ? Number(idleTimeoutMs)
      : DEFAULT_IDLE_TIMEOUT_MS;

  const initialNow = nowFn();
  const existingStored = readLastActivity(storage);
  let lastLocalActivity = seedActivity || !existingStored ? initialNow : existingStored;
  let lastStorageWriteAt = initialNow;
  let lastTouchAt = initialNow;
  let touchInFlight = false;
  let timer = null;

  if (seedActivity || !existingStored) {
    writeLastActivity(initialNow, storage);
  }

  function getEffectiveLastActivity() {
    const stored = readLastActivity(storage);
    if (stored && stored > lastLocalActivity) {
      lastLocalActivity = stored;
    }
    return lastLocalActivity;
  }

  function checkIdle() {
    if (stopped || idleTriggered) return idleTriggered;
    const now = nowFn();
    const effective = getEffectiveLastActivity();
    if (now - effective >= currentIdleTimeoutMs) {
      idleTriggered = true;
      stop();
      if (typeof onIdle === 'function') {
        onIdle();
      }
      return true;
    }
    return false;
  }

  function recordInteraction() {
    if (stopped || idleTriggered) return;
    // Check idle deadline FIRST so waking a slept laptop after >2h cannot resurrect an expired session.
    if (checkIdle()) return;

    const now = nowFn();
    lastLocalActivity = now;

    if (now - lastStorageWriteAt >= storageWriteThrottleMs) {
      writeLastActivity(now, storage);
      lastStorageWriteAt = now;
    }

    if (
      typeof onTouch === 'function' &&
      !touchInFlight &&
      now - lastTouchAt >= touchThrottleMs
    ) {
      touchInFlight = true;
      lastTouchAt = now;
      try {
        Promise.resolve(onTouch())
          .catch(() => {})
          .finally(() => {
            touchInFlight = false;
          });
      } catch {
        touchInFlight = false;
      }
    }
  }

  function onStorage(event) {
    if (stopped || idleTriggered) return;
    if (event?.key !== LAST_ACTIVITY_STORAGE_KEY) return;
    const incoming = Number(event?.newValue || readLastActivity(storage));
    if (Number.isFinite(incoming) && incoming > lastLocalActivity) {
      lastLocalActivity = incoming;
    }
  }

  function onWake() {
    checkIdle();
  }

  function onVisibilityChange() {
    if (!documentTarget || documentTarget.visibilityState === 'visible') {
      checkIdle();
    }
  }

  function stop() {
    if (stopped) return;
    stopped = true;
    if (timer !== null && typeof clearIntervalFn === 'function') {
      clearIntervalFn(timer);
      timer = null;
    }
    if (typeof windowTarget?.removeEventListener === 'function') {
      INTERACTION_EVENTS.forEach((evtName) => {
        windowTarget.removeEventListener(evtName, recordInteraction, true);
      });
      windowTarget.removeEventListener('focus', onWake);
      windowTarget.removeEventListener('pageshow', onWake);
      windowTarget.removeEventListener('storage', onStorage);
    }
    if (typeof documentTarget?.removeEventListener === 'function') {
      documentTarget.removeEventListener('visibilitychange', onVisibilityChange);
    }
  }

  if (typeof windowTarget?.addEventListener === 'function') {
    INTERACTION_EVENTS.forEach((evtName) => {
      try {
        windowTarget.addEventListener(evtName, recordInteraction, { capture: true, passive: true });
      } catch {
        windowTarget.addEventListener(evtName, recordInteraction, true);
      }
    });
    windowTarget.addEventListener('focus', onWake);
    windowTarget.addEventListener('pageshow', onWake);
    windowTarget.addEventListener('storage', onStorage);
  }
  if (typeof documentTarget?.addEventListener === 'function') {
    documentTarget.addEventListener('visibilitychange', onVisibilityChange);
  }
  if (typeof setIntervalFn === 'function') {
    timer = setIntervalFn(checkIdle, checkIntervalMs);
  }

  return {
    stop,
    checkIdle,
    recordInteraction,
    setIdleTimeoutMs(nextMs) {
      if (Number.isFinite(Number(nextMs)) && Number(nextMs) > 0) {
        currentIdleTimeoutMs = Number(nextMs);
      }
    },
  };
}
