export const CURRENT_BUILD_ID =
  typeof __APP_BUILD_ID__ !== 'undefined' && __APP_BUILD_ID__
    ? String(__APP_BUILD_ID__)
    : 'dev';

export const RELOAD_GUARD_STORAGE_KEY = 'nanolab_glp_reload_for_build';
export const VERSION_CHECK_INTERVAL_MS = 5 * 60 * 1000;
export const HEALTH_CHECK_MIN_GAP_MS = 30 * 1000;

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
    // Ignore storage errors (private mode / test stubs).
  }
}

function defaultReloadFn(targetPath) {
  const loc = globalThis.window?.location;
  if (!loc) return;
  const currentHref = `${loc.pathname || '/'}${loc.search || ''}${loc.hash || ''}`;
  if (!targetPath || targetPath === currentHref) {
    if (typeof loc.reload === 'function') {
      loc.reload();
      return;
    }
  }
  if (typeof loc.assign === 'function') {
    loc.assign(targetPath || currentHref);
    return;
  }
  if (typeof loc.reload === 'function') {
    loc.reload();
  }
}

export function createAppVersionStore({
  currentBuildId = CURRENT_BUILD_ID,
  storage = globalThis.sessionStorage,
  fetchFn = (...args) => globalThis.fetch?.(...args),
  reloadFn = defaultReloadFn,
  nowFn = () => Date.now(),
  healthUrl = '/api/v1/health',
} = {}) {
  const normalizedCurrent = String(currentBuildId || 'dev').trim() || 'dev';
  let state = {
    currentBuildId: normalizedCurrent,
    latestBuildId: normalizedCurrent,
    updateAvailable: false,
  };
  const listeners = new Set();
  let lastCheckAt = 0;
  let checkInFlight = null;

  function notify() {
    const snapshot = { ...state };
    listeners.forEach((listener) => {
      try {
        listener(snapshot);
      } catch {
        // Ignore subscriber failures.
      }
    });
  }

  function isDevBuild(buildId) {
    return !buildId || buildId === 'dev';
  }

  function reportServerBuildId(rawBuildId) {
    if (isDevBuild(normalizedCurrent)) return false;
    const incoming = typeof rawBuildId === 'string' ? rawBuildId.trim() : '';
    if (isDevBuild(incoming) || incoming === normalizedCurrent) return false;
    if (state.updateAvailable && state.latestBuildId === incoming) return true;
    state = {
      currentBuildId: normalizedCurrent,
      latestBuildId: incoming,
      updateAvailable: true,
    };
    notify();
    return true;
  }

  async function checkForAppUpdate({ force = false } = {}) {
    if (isDevBuild(normalizedCurrent)) return false;
    const now = nowFn();
    if (!force && lastCheckAt > 0 && now - lastCheckAt < HEALTH_CHECK_MIN_GAP_MS) {
      return state.updateAvailable;
    }
    if (checkInFlight) return checkInFlight;

    lastCheckAt = now;
    checkInFlight = (async () => {
      try {
        const res = await fetchFn(healthUrl, {
          method: 'GET',
          cache: 'no-store',
          credentials: 'same-origin',
          headers: {
            'X-Background-Poll': '1',
          },
        });
        if (!res || !res.ok) return state.updateAvailable;
        const headerBuild = res.headers?.get?.('x-app-build-id') || null;
        if (headerBuild) {
          reportServerBuildId(headerBuild);
          return state.updateAvailable;
        }
        const body = await res.json?.();
        if (body?.build_id) {
          reportServerBuildId(body.build_id);
        }
      } catch {
        // Silent network failure — keep current state unchanged.
      } finally {
        checkInFlight = null;
      }
      return state.updateAvailable;
    })();
    return checkInFlight;
  }

  function triggerCleanReload({ manual = false, targetPath = null, guardToken = null } = {}) {
    const token = String(
      guardToken || (state.latestBuildId && state.latestBuildId !== normalizedCurrent ? state.latestBuildId : 'preload-error')
    );
    if (!manual) {
      const alreadyTried = safeGet(storage, RELOAD_GUARD_STORAGE_KEY);
      if (alreadyTried === token) {
        return false;
      }
      safeSet(storage, RELOAD_GUARD_STORAGE_KEY, token);
    } else {
      safeSet(storage, RELOAD_GUARD_STORAGE_KEY, token);
    }
    reloadFn(targetPath);
    return true;
  }

  function subscribe(listener) {
    if (typeof listener !== 'function') return () => {};
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  }

  function startVersionPolling({
    windowTarget = globalThis.window,
    documentTarget = globalThis.document,
    setIntervalFn = globalThis.setInterval,
    clearIntervalFn = globalThis.clearInterval,
    intervalMs = VERSION_CHECK_INTERVAL_MS,
  } = {}) {
    if (isDevBuild(normalizedCurrent)) {
      return () => {};
    }
    const onWake = () => {
      checkForAppUpdate();
    };
    const onVisibility = () => {
      if (!documentTarget || documentTarget.visibilityState === 'visible') {
        checkForAppUpdate();
      }
    };
    let timer = null;
    if (typeof windowTarget?.addEventListener === 'function') {
      windowTarget.addEventListener('focus', onWake);
      windowTarget.addEventListener('online', onWake);
    }
    if (typeof documentTarget?.addEventListener === 'function') {
      documentTarget.addEventListener('visibilitychange', onVisibility);
    }
    if (typeof setIntervalFn === 'function') {
      timer = setIntervalFn(() => {
        checkForAppUpdate();
      }, intervalMs);
    }
    return () => {
      if (timer !== null && typeof clearIntervalFn === 'function') {
        clearIntervalFn(timer);
      }
      if (typeof windowTarget?.removeEventListener === 'function') {
        windowTarget.removeEventListener('focus', onWake);
        windowTarget.removeEventListener('online', onWake);
      }
      if (typeof documentTarget?.removeEventListener === 'function') {
        documentTarget.removeEventListener('visibilitychange', onVisibility);
      }
    };
  }

  function installPreloadErrorRecovery(windowTarget = globalThis.window) {
    if (isDevBuild(normalizedCurrent)) return () => {};
    if (typeof windowTarget?.addEventListener !== 'function') return () => {};
    const onPreloadError = (event) => {
      if (typeof event?.preventDefault === 'function') {
        event.preventDefault();
      }
      triggerCleanReload({ manual: false, guardToken: `preload:${state.latestBuildId || normalizedCurrent}` });
    };
    windowTarget.addEventListener('vite:preloadError', onPreloadError);
    return () => {
      windowTarget.removeEventListener('vite:preloadError', onPreloadError);
    };
  }

  return {
    getState: () => ({ ...state }),
    reportServerBuildId,
    checkForAppUpdate,
    triggerCleanReload,
    subscribe,
    startVersionPolling,
    installPreloadErrorRecovery,
  };
}

export const appVersionStore = createAppVersionStore();
export const reportServerBuildId = (buildId) => appVersionStore.reportServerBuildId(buildId);
export const getAppVersionState = () => appVersionStore.getState();
export const subscribeAppVersion = (listener) => appVersionStore.subscribe(listener);
export const checkForAppUpdate = (options) => appVersionStore.checkForAppUpdate(options);
export const triggerCleanReload = (options) => appVersionStore.triggerCleanReload(options);
export const startVersionPolling = (options) => appVersionStore.startVersionPolling(options);
export const installPreloadErrorRecovery = (windowTarget) => appVersionStore.installPreloadErrorRecovery(windowTarget);
