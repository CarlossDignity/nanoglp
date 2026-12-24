import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import {
  getMe,
  loginApi,
  logoutApi,
  touchSessionApi,
  openActivityApi,
  heartbeatActivityApi,
  TOKEN_STORAGE_KEY,
  USER_STORAGE_KEY,
} from '../services/api';

import {
  ACTIVITY_STORAGE_KEY, activityId, ensureActivitySession,
  newActivitySession, readActivitySession, startActivityTracker,
} from '../services/activity';

import {
  AUTH_SYNC_STORAGE_KEY,
  DEFAULT_IDLE_NOTICE,
  DEFAULT_IDLE_TIMEOUT_MS,
  broadcastAuthSync,
  clearIdleNotice,
  clearLastActivity,
  parseAuthSyncEvent,
  persistIdleNotice,
  readIdleNotice,
  startIdleMonitor,
  subscribeSessionHeaders,
  writeLastActivity,
} from '../services/sessionIdle';

const AuthContext = createContext(null);

export const USER_ADMIN_ROLES = ['SYSADMIN', 'ADMIN'];
export const MANAGEMENT_WRITE_ROLES = ['SYSADMIN', 'TFM', 'STUDY_DIRECTOR', 'PLAN_PREPARER', 'GLP_LAB_MANAGER', 'ADMIN'];
export const MANAGEMENT_VIEW_ROLES = [...MANAGEMENT_WRITE_ROLES, 'PLANNING_COORDINATOR', 'QA', 'EXECUTIVE', 'SALES_MANAGER'];

export const DEFAULT_ALLOWED_MENUS_BY_ROLE = {
  EXECUTIVE: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts'],
  SALES_MANAGER: ['dashboard', 'samples', 'planning', 'studies', 'conflicts'],
  SALES: ['samples'],
  SALES_SUPPORT: ['samples'],
  GLPTOTLP: ['samples'],
  TRM_KABUL: ['samples'],
  TRM_ACCEPTANCE: ['samples'],
  SYSADMIN: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts', 'my_tasks', 'users', 'settings'],
  ADMIN: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts', 'my_tasks', 'users', 'settings'],
  TFM: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts'],
  GLP_LAB_MANAGER: ['samples', 'planning', 'studies', 'conflicts'],
  STUDY_DIRECTOR: ['samples', 'planning', 'studies', 'conflicts', 'my_tasks'],
  PLANNING_COORDINATOR: ['samples', 'personnel', 'studies', 'conflicts'],
  PLAN_PREPARER: ['samples', 'planning'],
  QA: ['samples', 'planning', 'studies', 'conflicts'],
  TECHNICIAN: ['my_tasks'],
  EXTRACTION_TECHNICIAN: ['my_tasks'],
  TECH: ['my_tasks'],
  VET: ['my_tasks', 'studies'],
  ANALYST: ['my_tasks'],
};

export const ALL_SCREEN_KEYS = [
  'dashboard',
  'samples',
  'planning',
  'personnel',
  'studies',
  'conflicts',
  'my_tasks',
  'users',
  'settings',
];

export function resolveMenuKeyFromPath(pathname) {
  const p = String(pathname || '/').toLowerCase();
  if (p === '/' || p.startsWith('/dashboard')) return 'dashboard';
  if (p.startsWith('/samples')) return 'samples';
  if (p.startsWith('/planning') || p.startsWith('/calendar')) return 'planning';
  if (p.startsWith('/personnel')) return 'personnel';
  if (p.startsWith('/studies')) return 'studies';
  if (p.startsWith('/conflicts')) return 'conflicts';
  if (p.startsWith('/my-tasks')) return 'my_tasks';
  if (p.startsWith('/users')) return 'users';
  if (p.startsWith('/settings')) return 'settings';
  return null;
}

export function getUserRoles(user) {
  return user?.roles?.length ? user.roles : [user?.role].filter(Boolean);
}

export function hasUserCapability(userObj, capKey) {
  if (!userObj || !capKey) return false;
  const eff = userObj.effective_capabilities;
  if (eff && typeof eff === 'object' && Object.prototype.hasOwnProperty.call(eff, capKey)) {
    return Boolean(eff[capKey]);
  }
  const roles = getUserRoles(userObj);
  if (capKey === 'visibility.audit_logs' || capKey === 'sample.delete') {
    return roles.includes('SYSADMIN');
  }
  if (capKey.startsWith('visibility.')) {
    return true;
  }
  return roles.includes('SYSADMIN') || roles.includes('ADMIN');
}

export function buildClientScreenPermissions(userObj) {
  const role = userObj?.role || null;
  const fallbackMenus =
    Array.isArray(userObj?.allowed_menus) && userObj.allowed_menus.length > 0
      ? userObj.allowed_menus
      : DEFAULT_ALLOWED_MENUS_BY_ROLE[role] || ['dashboard'];
  const fallbackRo =
    userObj?.is_read_only !== undefined && userObj?.is_read_only !== null
      ? Boolean(userObj.is_read_only)
      : ['QA', 'EXECUTIVE'].includes(role);
  const rawSp = userObj?.screen_permissions && typeof userObj.screen_permissions === 'object'
    ? userObj.screen_permissions
    : {};
  const map = {};
  ALL_SCREEN_KEYS.forEach((k) => {
    const lvl = String(rawSp[k] || '').toUpperCase();
    if (lvl === 'NONE' || lvl === 'READ' || lvl === 'WRITE') {
      map[k] = lvl;
    } else if (fallbackMenus.includes(k)) {
      map[k] = fallbackRo ? 'READ' : 'WRITE';
    } else {
      map[k] = 'NONE';
    }
  });
  return map;
}

export function getDefaultRouteForRole(roleCode, allowedMenus = []) {
  const r = String(roleCode || '').toUpperCase();
  if (['SYSADMIN', 'ADMIN', 'EXECUTIVE', 'TFM'].includes(r) && (!Array.isArray(allowedMenus) || allowedMenus.includes('dashboard'))) {
    return '/';
  }
  if (['TECHNICIAN', 'EXTRACTION_TECHNICIAN', 'TECH', 'VET', 'ANALYST'].includes(r)) {
    return '/my-tasks';
  }
  if (['STUDY_DIRECTOR', 'PLANNING_COORDINATOR', 'GLP_LAB_MANAGER', 'SALES_MANAGER', 'SALES', 'SALES_SUPPORT', 'GLPTOTLP', 'TRM_KABUL', 'TRM_ACCEPTANCE', 'QA'].includes(r)) {
    return '/samples';
  }
  if (Array.isArray(allowedMenus) && allowedMenus.includes('dashboard')) return '/';
  if (Array.isArray(allowedMenus) && allowedMenus.includes('samples')) return '/samples';
  if (Array.isArray(allowedMenus) && allowedMenus.includes('my_tasks')) return '/my-tasks';
  return '/samples';
}

function purgeLegacyKeys() {
  try {
    globalThis.localStorage?.removeItem?.(TOKEN_STORAGE_KEY);
    globalThis.localStorage?.removeItem?.(USER_STORAGE_KEY);
  } catch {
    // Ignore storage errors or minimal test stubs.
  }
}

export function AuthProvider({ children }) {
  const location = useLocation();
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [idleNotice, setIdleNotice] = useState(() => readIdleNotice());

  const userRef = useRef(null);
  const sessionEpochRef = useRef(0);
  const idleTimeoutMsRef = useRef(DEFAULT_IDLE_TIMEOUT_MS);
  const activityTracker = useRef(null);
  const activityOpening = useRef(null);
  const idleMonitorRef = useRef(null);

  const dismissIdleNotice = useCallback(() => {
    clearIdleNotice();
    setIdleNotice(null);
  }, []);

  const clearSession = useCallback(({ broadcast = false, reason = null, idleMessage = null } = {}) => {
    sessionEpochRef.current += 1;
    activityTracker.current?.stop();
    idleMonitorRef.current?.stop();
    purgeLegacyKeys();
    clearLastActivity();
    try {
      globalThis.localStorage?.removeItem?.(ACTIVITY_STORAGE_KEY);
    } catch {
      // Ignore storage errors.
    }
    if (reason === 'SESSION_IDLE_EXPIRED' || reason === 'IDLE_TIMEOUT') {
      const msg = (typeof idleMessage === 'string' && idleMessage.trim()) ? idleMessage.trim() : DEFAULT_IDLE_NOTICE;
      persistIdleNotice(msg);
      setIdleNotice(msg);
    }
    const wasAuthenticated = Boolean(userRef.current);
    userRef.current = null;
    setUser(null);
    setAuthChecking(false);
    if (broadcast && wasAuthenticated) {
      broadcastAuthSync({ type: 'LOGOUT', reason: reason || 'LOGOUT' });
    }
    return wasAuthenticated;
  }, []);

  useEffect(() => {
    const unsubscribe = subscribeSessionHeaders(({ idleTimeoutMs: nextMs }) => {
      if (nextMs && nextMs > 0) {
        idleTimeoutMsRef.current = nextMs;
        idleMonitorRef.current?.setIdleTimeoutMs(nextMs);
      }
    });
    return unsubscribe;
  }, []);

  useEffect(() => {
    const onUnauthorized = (event) => {
      const detail = event?.detail || {};
      clearSession({
        broadcast: true,
        reason: detail.reason || null,
        idleMessage: detail.message || null,
      });
    };
    window.addEventListener('nanolab:unauthorized', onUnauthorized);
    return () => window.removeEventListener('nanolab:unauthorized', onUnauthorized);
  }, [clearSession]);

  useEffect(() => {
    let active = true;
    const bootEpoch = sessionEpochRef.current;
    purgeLegacyKeys();
    getMe()
      .then((res) => {
        if (!active || bootEpoch !== sessionEpochRef.current) return;
        const me = res?.data;
        if (!me || (me.id === undefined && !me.username)) {
          clearSession({ broadcast: false });
          return;
        }
        const headerIdle = Number(res?.headers?.['x-session-idle-timeout']);
        if (Number.isFinite(headerIdle) && headerIdle > 0) {
          idleTimeoutMsRef.current = headerIdle * 1000;
        }
        userRef.current = me;
        setUser(me);
        writeLastActivity(Date.now());
      })
      .catch(() => {
        if (!active || bootEpoch !== sessionEpochRef.current) return;
        clearSession({ broadcast: false });
      })
      .finally(() => {
        if (active && bootEpoch === sessionEpochRef.current) setAuthChecking(false);
      });
    return () => {
      active = false;
    };
  }, [clearSession]);

  useEffect(() => {
    const syncAuth = (event) => {
      if (event.key !== AUTH_SYNC_STORAGE_KEY && event.key !== null) return;
      if (event.key === null) {
        clearSession({ broadcast: false });
        return;
      }
      const raw = event.newValue ?? (() => {
        try { return globalThis.localStorage?.getItem?.(AUTH_SYNC_STORAGE_KEY); } catch { return null; }
      })();
      const payload = parseAuthSyncEvent(raw);
      if (!payload) return;
      if (payload.type === 'LOGOUT') {
        clearSession({ broadcast: false, reason: payload.reason || null });
        return;
      }
      if (payload.type === 'LOGIN') {
        const incomingId = payload.userId !== undefined && payload.userId !== null ? String(payload.userId) : null;
        const currentId = userRef.current?.id !== undefined && userRef.current?.id !== null ? String(userRef.current.id) : null;
        if (!incomingId || incomingId !== currentId) {
          const syncEpoch = sessionEpochRef.current;
          getMe()
            .then((res) => {
              if (syncEpoch !== sessionEpochRef.current) return;
              const me = res?.data;
              if (me && (me.id !== undefined || me.username)) {
                dismissIdleNotice();
                userRef.current = me;
                setUser(me);
                setAuthChecking(false);
                writeLastActivity(Date.now());
              }
            })
            .catch(() => {
              if (syncEpoch === sessionEpochRef.current) clearSession({ broadcast: false });
            });
        }
      }
    };
    window.addEventListener('storage', syncAuth);
    return () => window.removeEventListener('storage', syncAuth);
  }, [clearSession, dismissIdleNotice]);

  const logoutRequest = useRef(null);
  const logout = useCallback(async (reasonArg = 'LOGOUT') => {
    if (logoutRequest.current) return logoutRequest.current;
    const reason = reasonArg === 'IDLE_TIMEOUT' ? 'IDLE_TIMEOUT' : 'LOGOUT';
    activityTracker.current?.stop();
    idleMonitorRef.current?.stop();
    const wasAuthenticated = Boolean(userRef.current);
    const session = readActivitySession();
    const request = (async () => {
      try {
        if (wasAuthenticated) {
          await logoutApi(session?.id, reason);
        }
      } catch {
        // Always finish local cleanup even when the backend returns 401 or network error.
      } finally {
        // Note: if logoutApi triggered 401 -> nanolab:unauthorized already cleared & broadcast once;
        // still ensure IDLE_TIMEOUT notice is preserved even if server replied 401 SESSION_REVOKED.
        clearSession({ broadcast: true, reason });
      }
    })();
    logoutRequest.current = request;
    try { await request; } finally { logoutRequest.current = null; }
  }, [clearSession]);

  const refreshUser = useCallback(async () => {
    if (!userRef.current) return null;
    try {
      const res = await getMe();
      const me = res?.data;
      if (me) {
        userRef.current = me;
        setUser(me);
      }
      return me || null;
    } catch {
      return null;
    }
  }, []);

  const login = useCallback(async (username, password) => {
    const res = await loginApi(username, password);
    const { user: loggedUser, idle_timeout_seconds: idleSec } = res.data;
    sessionEpochRef.current += 1;
    purgeLegacyKeys();
    dismissIdleNotice();
    newActivitySession(loggedUser.id);
    writeLastActivity(Date.now());
    if (Number.isFinite(Number(idleSec)) && Number(idleSec) > 0) {
      idleTimeoutMsRef.current = Number(idleSec) * 1000;
    }
    userRef.current = loggedUser;
    setUser(loggedUser);
    setAuthChecking(false);
    broadcastAuthSync({ type: 'LOGIN', userId: loggedUser.id });
    return loggedUser;
  }, [dismissIdleNotice]);

  const activityUserId = user?.id;
  useEffect(() => {
    if (!activityUserId || authChecking) return;
    const session = ensureActivitySession(activityUserId);
    if (activityOpening.current?.sessionId !== session.id) {
      activityOpening.current = { sessionId: session.id, id: activityId() };
    }
    const tracker = startActivityTracker({
      sessionId: session.id,
      openingId: activityOpening.current.id,
      open: openActivityApi,
      heartbeat: heartbeatActivityApi,
      isCurrent: () => userRef.current?.id === activityUserId
        && readActivitySession()?.id === session.id,
    });
    activityTracker.current = tracker;
    return () => {
      tracker.stop();
      if (activityTracker.current === tracker) activityTracker.current = null;
    };
  }, [activityUserId, authChecking]);

  useEffect(() => {
    if (!activityUserId || authChecking) return;
    const monitor = startIdleMonitor({
      idleTimeoutMs: idleTimeoutMsRef.current,
      seedActivity: false,
      onIdle: () => {
        logout('IDLE_TIMEOUT');
      },
      onTouch: () => touchSessionApi(),
    });
    idleMonitorRef.current = monitor;
    return () => {
      monitor.stop();
      if (idleMonitorRef.current === monitor) idleMonitorRef.current = null;
    };
  }, [activityUserId, authChecking, logout]);

  const value = useMemo(() => {
    const role = user?.role || null;
    const roles = getUserRoles(user);
    const hasRole = (...codes) => codes.some((code) => roles.includes(code));
    const isAuthenticated = Boolean(user);
    const screenPermissions = buildClientScreenPermissions(user);
    const allowedMenus = ALL_SCREEN_KEYS.filter((k) => screenPermissions[k] === 'READ' || screenPermissions[k] === 'WRITE');
    const readOnlyMenus = ALL_SCREEN_KEYS.filter((k) => screenPermissions[k] === 'READ');
    const writeMenus = ALL_SCREEN_KEYS.filter((k) => screenPermissions[k] === 'WRITE');
    const globalIsReadOnly = allowedMenus.length > 0 && writeMenus.length === 0;

    const currentMenuKey = resolveMenuKeyFromPath(location?.pathname);
    const isReadOnly = currentMenuKey
      ? screenPermissions[currentMenuKey] !== 'WRITE'
      : globalIsReadOnly;

    const getScreenAccess = (menuKey) => screenPermissions[menuKey] || 'NONE';
    const isScreenReadOnly = (menuKey) => getScreenAccess(menuKey) === 'READ';
    const canWriteScreen = (menuKey) => getScreenAccess(menuKey) === 'WRITE';

    const isExecutive = hasRole('EXECUTIVE');
    const isSysAdmin = hasRole(...USER_ADMIN_ROLES);
    const isStrictSysAdmin = hasRole('SYSADMIN');
    const effectiveCapabilities = (user?.effective_capabilities && typeof user.effective_capabilities === 'object')
      ? user.effective_capabilities
      : {};
    const hasCapability = (capKey) => hasUserCapability(user, capKey);
    const canViewAuditLogs = hasCapability('visibility.audit_logs');
    const isTechnician = (roles.length === 1 && hasRole('TECHNICIAN', 'EXTRACTION_TECHNICIAN', 'TECH', 'VET', 'ANALYST'))
      || (allowedMenus.length === 1 && allowedMenus[0] === 'my_tasks');
    const defaultHomeRoute = getDefaultRouteForRole(role, allowedMenus);
    const hasManagementMenu = screenPermissions.samples === 'WRITE' || allowedMenus.some((m) =>
      ['dashboard', 'planning', 'personnel', 'studies', 'conflicts', 'settings'].includes(m)
    );
    const canWriteManagement = writeMenus.some((m) =>
      ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts', 'settings'].includes(m)
    );
    const canViewManagement = hasRole(...MANAGEMENT_VIEW_ROLES) || hasManagementMenu;
    const canManageUsers = isSysAdmin || allowedMenus.includes('users');

    return {
      token: null,
      user,
      role,
      roles,
      hasRole,
      roleLabel: user?.role_label || role,
      screenPermissions,
      allowedMenus,
      readOnlyMenus,
      writeMenus,
      getScreenAccess,
      isScreenReadOnly,
      canWriteScreen,
      defaultHomeRoute,
      isAuthenticated,
      authChecking,
      isReadOnly,
      globalIsReadOnly,
      isExecutive,
      isSysAdmin,
      isStrictSysAdmin,
      effectiveCapabilities,
      hasCapability,
      canViewAuditLogs,
      isTechnician,
      canWriteManagement,
      canViewManagement,
      canManageUsers,
      idleNotice,
      dismissIdleNotice,
      login,
      logout,
      refreshUser,
    };
  }, [user, authChecking, idleNotice, dismissIdleNotice, location?.pathname, login, logout, refreshUser]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}
