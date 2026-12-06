// Tracks dirty long-running forms (e.g. FM.084 / SD Workspace) and persists recoverable session drafts.

const dirtyKeys = new Set();

export function setUnsavedWork(key, isDirty) {
  if (!key) return;
  if (isDirty) {
    dirtyKeys.add(String(key));
  } else {
    dirtyKeys.delete(String(key));
  }
}

export function hasUnsavedWork() {
  return dirtyKeys.size > 0;
}

export function decodeJwtPayload(token) {
  if (!token || typeof token !== 'string') return null;
  const parts = token.split('.');
  if (parts.length !== 3) return null;
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
    const json = typeof atob === 'function'
      ? atob(padded)
      : Buffer.from(padded, 'base64').toString('utf8');
    return JSON.parse(json);
  } catch {
    return null;
  }
}

export function saveSessionDraft(key, payload) {
  try {
    if (typeof sessionStorage === 'undefined') return;
    sessionStorage.setItem(key, JSON.stringify({ savedAt: Date.now(), payload }));
  } catch {
    // Storage unavailable or quota exceeded; fail silently.
  }
}

export function readSessionDraft(key, maxAgeMs = 12 * 60 * 60 * 1000) {
  try {
    if (typeof sessionStorage === 'undefined') return null;
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    if (parsed.savedAt && Date.now() - parsed.savedAt > maxAgeMs) {
      sessionStorage.removeItem(key);
      return null;
    }
    return parsed.payload ?? null;
  } catch {
    return null;
  }
}

export function clearSessionDraft(key) {
  try {
    if (typeof sessionStorage === 'undefined') return;
    sessionStorage.removeItem(key);
  } catch {
    // Ignore storage errors.
  }
}
