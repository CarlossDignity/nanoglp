// Tracks dirty long-running forms (e.g. FM.084 / SD Workspace) and persists user-isolated session drafts.

const dirtyKeys = new Set();
const DRAFT_PREFIXES = ['nanoglp_draft_manual:', 'nanoglp_draft_sd:'];

function normalizeUserId(userId) {
  if (userId === null || userId === undefined) return null;
  const s = String(userId).trim();
  return /^\d+$/.test(s) ? s : null;
}

export function setUnsavedWork(key, isDirty) {
  if (!key) return;
  if (isDirty) {
    dirtyKeys.add(String(key));
  } else {
    dirtyKeys.delete(String(key));
  }
}

export function clearAllUnsavedWork() {
  dirtyKeys.clear();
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

export function getTokenUserId(token) {
  const claims = decodeJwtPayload(token);
  return normalizeUserId(claims?.sub);
}

export function saveSessionDraft(key, payload, userId) {
  const uid = normalizeUserId(userId);
  if (!key || !uid) return;
  try {
    if (typeof sessionStorage === 'undefined') return;
    sessionStorage.setItem(key, JSON.stringify({ savedAt: Date.now(), userId: uid, payload }));
  } catch {
    // Storage unavailable or quota exceeded; fail silently.
  }
}

export function readSessionDraft(key, expectedUserId, maxAgeMs = 12 * 60 * 60 * 1000) {
  const uid = normalizeUserId(expectedUserId);
  if (!key || !uid) return null;
  try {
    if (typeof sessionStorage === 'undefined') return null;
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    const storedUid = normalizeUserId(parsed.userId);
    // Reject legacy unscoped drafts or drafts belonging to a different user.
    if (!storedUid) {
      sessionStorage.removeItem(key);
      return null;
    }
    if (storedUid !== uid) {
      return null;
    }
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
  if (!key) return;
  try {
    if (typeof sessionStorage === 'undefined') return;
    sessionStorage.removeItem(key);
  } catch {
    // Ignore storage errors.
  }
}

export function clearOtherUserSessionDrafts(activeUserId) {
  const uid = normalizeUserId(activeUserId);
  try {
    if (typeof sessionStorage === 'undefined') return;
    const keysToRemove = [];
    for (let i = 0; i < sessionStorage.length; i += 1) {
      const k = sessionStorage.key(i);
      if (!k || !DRAFT_PREFIXES.some((p) => k.startsWith(p))) continue;
      if (!uid) {
        keysToRemove.push(k);
        continue;
      }
      const matchesPrefix =
        k.startsWith(`nanoglp_draft_manual:u${uid}:`) || k.startsWith(`nanoglp_draft_sd:u${uid}:`);
      if (!matchesPrefix) {
        keysToRemove.push(k);
        continue;
      }
      try {
        const parsed = JSON.parse(sessionStorage.getItem(k) || 'null');
        if (normalizeUserId(parsed?.userId) !== uid) {
          keysToRemove.push(k);
        }
      } catch {
        keysToRemove.push(k);
      }
    }
    keysToRemove.forEach((k) => sessionStorage.removeItem(k));
  } catch {
    // Ignore storage errors.
  }
}

export function clearAllSessionDrafts() {
  clearOtherUserSessionDrafts(null);
}
