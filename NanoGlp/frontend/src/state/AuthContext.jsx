import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import * as apiModule from '../services/api';
import {
  getMe,
  loginApi,
  logoutApi,
  openActivityApi,
  heartbeatActivityApi,
  TOKEN_STORAGE_KEY,
  USER_STORAGE_KEY,
} from '../services/api';
import {
  clearAllSessionDrafts,
  clearAllUnsavedWork,
  clearOtherUserSessionDrafts,
  decodeJwtPayload,
  getTokenUserId,
} from '../utils/unsavedWorkGuard';

import {
  ACTIVITY_STORAGE_KEY, activityId, ensureActivitySession,
  newActivitySession, readActivitySession, startActivityTracker,
} from '../services/activity';

const AuthContext = createContext(null);

export const USER_ADMIN_ROLES = ['SYSADMIN', 'ADMIN'];
export const MANAGEMENT_WRITE_ROLES = ['SYSADMIN', 'TFM', 'STUDY_DIRECTOR', 'PLANNING_COORDINATOR', 'ADMIN'];
export const MANAGEMENT_VIEW_ROLES = [...MANAGEMENT_WRITE_ROLES, 'QA', 'EXECUTIVE'];

export const DEFAULT_ALLOWED_MENUS_BY_ROLE = {
  EXECUTIVE: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts'],
  SALES: ['samples'],
  TRM_KABUL: ['samples'],
  TRM_ACCEPTANCE: ['samples'],
  SYSADMIN: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts', 'my_tasks', 'users', 'settings'],
  ADMIN: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts', 'my_tasks', 'users', 'settings'],
  TFM: ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts'],
  STUDY_DIRECTOR: ['samples', 'planning', 'studies', 'conflicts', 'my_tasks'],
  PLANNING_COORDINATOR: ['samples', 'planning', 'personnel', 'studies', 'conflicts'],
  QA: ['samples', 'planning', 'studies', 'conflicts'],
  TECHNICIAN: ['my_tasks'],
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
  if (p.startsWith('/planning')) return 'planning';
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

export function buildClientScreenPermissions(userObj) {
  const role = userObj?.role || null;
  const fallbackMenus =
    Array.isArray(userObj?.allowed_menus) && userObj.allowed_menus.length > 0
      ? userObj.allowed_menus
      : DEFAULT_ALLOWED_MENUS_BY_ROLE[role] || ['dashboard'];
  const fallbackRo =
    userObj?.is_read_only !== undefined && userObj?.is_read_only !== null
      ? Boolean(userObj.is_read_only)
      : role === 'QA' || role === 'EXECUTIVE';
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
  if (['TECHNICIAN', 'TECH', 'VET', 'ANALYST'].includes(r)) {
    return '/my-tasks';
  }
  if (['STUDY_DIRECTOR', 'PLANNING_COORDINATOR', 'SALES', 'TRM_KABUL', 'TRM_ACCEPTANCE', 'QA'].includes(r)) {
    return '/samples';
  }
  if (Array.isArray(allowedMenus) && allowedMenus.includes('dashboard')) return '/';
  if (Array.isArray(allowedMenus) && allowedMenus.includes('samples')) return '/samples';
  if (Array.isArray(allowedMenus) && allowedMenus.includes('my_tasks')) return '/my-tasks';
  return '/samples';
}

function readStoredUser() {
  try {
    const raw = localStorage.getItem(USER_STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }) {
  const location = useLocation();
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_STORAGE_KEY));
  const [user, setUser] = useState(() => readStoredUser());
  const [authChecking, setAuthChecking] = useState(() => Boolean(localStorage.getItem(TOKEN_STORAGE_KEY)));
  const [sessionExpiredOverlay, setSessionExpiredOverlay] = useState(false);
  const [sessionEpoch, setSessionEpoch] = useState(0);
  const [reauthMeta, setReauthMeta] = useState({
    sso_start_url: '/nanoglp/sso/start',
    local_login_enabled: true,
    enabled: false,
  });

  const activityTracker = useRef(null);
  const activityOpening = useRef(null);
  const silentRefreshedTokenRef = useRef(null);
  const sessionUserIdRef = useRef(
    (() => {
      const initTok = localStorage.getItem(TOKEN_STORAGE_KEY);
      const tokSub = getTokenUserId(initTok);
      if (tokSub) return tokSub;
      const initUser = readStoredUser();
      return initUser?.id != null ? String(initUser.id) : null;
    })()
  );

  const clearSession = useCallback(() => {
    activityTracker.current?.stop();
    clearAllUnsavedWork();
    clearAllSessionDrafts();
    sessionUserIdRef.current = null;
    localStorage.removeItem(ACTIVITY_STORAGE_KEY);
    localStorage.removeItem(TOKEN_STORAGE_KEY);
    localStorage.removeItem(USER_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setAuthChecking(false);
    setSessionExpiredOverlay(false);
  }, []);

  useEffect(() => {
    const onUnauthorized = () => clearSession();
    const onTokenRefreshed = (ev) => {
      const nextToken = ev?.detail?.token || localStorage.getItem(TOKEN_STORAGE_KEY);
      const nextUser = ev?.detail?.user;
      if (!nextToken || localStorage.getItem(TOKEN_STORAGE_KEY) !== nextToken) return;
      const ownerId = sessionUserIdRef.current;
      const nextSub = getTokenUserId(nextToken);
      const nextUid = nextUser?.id != null ? String(nextUser.id) : nextSub;
      if (ownerId && ((nextSub && nextSub !== ownerId) || (nextUid && nextUid !== ownerId))) {
        return;
      }
      silentRefreshedTokenRef.current = nextToken;
      setToken(nextToken);
      if (nextUser) setUser(nextUser);
      setSessionExpiredOverlay(false);
      setAuthChecking(false);
    };
    const onSessionExpiredPreserve = () => {
      setSessionExpiredOverlay(true);
      apiModule.getOdooSsoStatus?.()
        ?.then((res) => {
          const d = res?.data || {};
          setReauthMeta({
            sso_start_url: d.sso_start_url || '/nanoglp/sso/start',
            local_login_enabled: d.local_login_enabled !== false,
            enabled: Boolean(d.enabled),
          });
        })
        ?.catch(() => {});
    };
    window.addEventListener('nanolab:unauthorized', onUnauthorized);
    window.addEventListener('nanolab:token-refreshed', onTokenRefreshed);
    window.addEventListener('nanolab:session-expired-preserve', onSessionExpiredPreserve);
    return () => {
      window.removeEventListener('nanolab:unauthorized', onUnauthorized);
      window.removeEventListener('nanolab:token-refreshed', onTokenRefreshed);
      window.removeEventListener('nanolab:session-expired-preserve', onSessionExpiredPreserve);
    };
  }, [clearSession]);

  useEffect(() => {
    const syncAuth = (event) => {
      if (event.key !== TOKEN_STORAGE_KEY && event.key !== null) return;
      const nextToken = localStorage.getItem(TOKEN_STORAGE_KEY);
      if (nextToken === token) return;
      const ownerId = sessionUserIdRef.current;
      const stored = nextToken ? readStoredUser() : null;
      const storedId = stored?.id != null ? String(stored.id) : null;
      const nextSub = getTokenUserId(nextToken);
      const resolvedNextId = nextSub || storedId;
      const isSameUser = Boolean(
        nextToken
        && ownerId
        && resolvedNextId
        && resolvedNextId === ownerId
        && (!nextSub || !storedId || nextSub === storedId)
      );

      if (nextToken && sessionExpiredOverlay && isSameUser) {
        silentRefreshedTokenRef.current = nextToken;
        setToken(nextToken);
        if (stored && storedId === ownerId) setUser(stored);
        setSessionExpiredOverlay(false);
        setAuthChecking(false);
        // Arka planda sunucudan kullanıcı kimliğini teyit et; uyuşmazsa eski formu kapat.
        getMe()
          .then((res) => {
            if (localStorage.getItem(TOKEN_STORAGE_KEY) !== nextToken) return;
            const serverId = res?.data?.id != null ? String(res.data.id) : null;
            if (serverId && serverId !== ownerId) {
              clearAllUnsavedWork();
              clearOtherUserSessionDrafts(serverId);
              sessionUserIdRef.current = serverId;
              setSessionEpoch((e) => e + 1);
              setUser(res.data);
              localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(res.data));
              return;
            }
            setUser(res.data);
            localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(res.data));
          })
          .catch(() => {});
        return;
      }

      activityTracker.current?.stop();
      setSessionExpiredOverlay(false);

      if (!nextToken) {
        clearAllUnsavedWork();
        sessionUserIdRef.current = null;
        setAuthChecking(false);
        setUser(null);
        setToken(null);
        return;
      }

      if (ownerId && resolvedNextId !== ownerId) {
        // Farklı kullanıcı oturum açtı: açık formları güvenli şekilde kapat ve eski taslakları temizle.
        clearAllUnsavedWork();
        clearOtherUserSessionDrafts(resolvedNextId);
        setSessionEpoch((e) => e + 1);
      } else if (resolvedNextId) {
        clearOtherUserSessionDrafts(resolvedNextId);
      }
      sessionUserIdRef.current = resolvedNextId;
      setAuthChecking(true);
      setUser(stored && (!nextSub || storedId === nextSub) ? stored : null);
      setToken(nextToken);
    };
    window.addEventListener('storage', syncAuth);
    return () => window.removeEventListener('storage', syncAuth);
  }, [token, sessionExpiredOverlay]);

  useEffect(() => {
    if (!token || sessionExpiredOverlay) return;
    const claims = decodeJwtPayload(token);
    if (claims?.auth_source !== 'odoo_sso') return;
    const ownerId = sessionUserIdRef.current;
    const checkAndRefresh = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      apiModule.ensureFreshSsoToken?.(600, ownerId);
    };
    const timer = window.setInterval(checkAndRefresh, 60000);
    window.addEventListener('focus', checkAndRefresh);
    document.addEventListener('visibilitychange', checkAndRefresh);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', checkAndRefresh);
      document.removeEventListener('visibilitychange', checkAndRefresh);
    };
  }, [token, sessionExpiredOverlay]);

  const logoutRequest = useRef(null);
  const logout = useCallback(async () => {
    if (logoutRequest.current) return logoutRequest.current;
    activityTracker.current?.stop();
    const session = readActivitySession();
    const request = (async () => {
      try {
        if (localStorage.getItem(TOKEN_STORAGE_KEY)) await logoutApi(session?.id);
      } catch {

      } finally {
        clearSession();
      }
    })();
    logoutRequest.current = request;
    try { await request; } finally { logoutRequest.current = null; }
  }, [clearSession]);

  const refreshUser = useCallback(async () => {
    if (!token) return null;
    try {
      const res = await getMe();
      setUser(res.data);
      localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(res.data));
      return res.data;
    } catch {
      return null;
    }
  }, [token]);

  useEffect(() => {
    if (!token) {
      setAuthChecking(false);
      return;
    }
    if (silentRefreshedTokenRef.current === token) {
      silentRefreshedTokenRef.current = null;
      setAuthChecking(false);
      return;
    }
    let active = true;
    const requestToken = token;
    getMe()
      .then((res) => {
        if (!active || localStorage.getItem(TOKEN_STORAGE_KEY) !== requestToken) return;
        const verifiedId = res?.data?.id != null ? String(res.data.id) : null;
        if (verifiedId) {
          if (sessionUserIdRef.current && sessionUserIdRef.current !== verifiedId) {
            clearAllUnsavedWork();
            setSessionEpoch((e) => e + 1);
          }
          clearOtherUserSessionDrafts(verifiedId);
          sessionUserIdRef.current = verifiedId;
        }
        setUser(res.data);
        localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(res.data));
      })
      .catch(() => {
        if (!active || localStorage.getItem(TOKEN_STORAGE_KEY) !== requestToken) return;
        clearSession();
      })
      .finally(() => {
        if (active) setAuthChecking(false);
      });
    return () => {
      active = false;
    };
  }, [token, clearSession]);

  const loginWithSession = useCallback((newToken, loggedUser) => {
    const nextUid = loggedUser?.id != null ? String(loggedUser.id) : getTokenUserId(newToken);
    if (sessionUserIdRef.current && nextUid && sessionUserIdRef.current !== nextUid) {
      clearAllUnsavedWork();
      setSessionEpoch((e) => e + 1);
    }
    if (nextUid) {
      clearOtherUserSessionDrafts(nextUid);
      sessionUserIdRef.current = nextUid;
    }
    newActivitySession(loggedUser.id);
    localStorage.setItem(TOKEN_STORAGE_KEY, newToken);
    localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(loggedUser));
    setToken(newToken);
    setUser(loggedUser);
    setSessionExpiredOverlay(false);
    setAuthChecking(false);
    return loggedUser;
  }, []);

  const login = useCallback(async (username, password) => {
    const res = await loginApi(username, password);
    const { access_token: newToken, user: loggedUser } = res.data;
    return loginWithSession(newToken, loggedUser);
  }, [loginWithSession]);

  const activityUserId = user?.id;
  useEffect(() => {
    if (!token || !activityUserId || authChecking) return;
    const session = ensureActivitySession(activityUserId);
    if (activityOpening.current?.sessionId !== session.id) {
      activityOpening.current = { sessionId: session.id, id: activityId() };
    }
    const tracker = startActivityTracker({
      sessionId: session.id,
      openingId: activityOpening.current.id,
      open: openActivityApi,
      heartbeat: heartbeatActivityApi,
      isCurrent: () => localStorage.getItem(TOKEN_STORAGE_KEY) === token
        && readActivitySession()?.id === session.id,
    });
    activityTracker.current = tracker;
    return () => {
      tracker.stop();
      if (activityTracker.current === tracker) activityTracker.current = null;
    };
  }, [token, activityUserId, authChecking]);

  const value = useMemo(() => {
    const role = user?.role || null;
    const roles = getUserRoles(user);
    const hasRole = (...codes) => codes.some((code) => roles.includes(code));
    const isAuthenticated = Boolean(token && user);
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
    const isTechnician = (roles.length === 1 && hasRole('TECHNICIAN', 'TECH', 'VET', 'ANALYST'))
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
      token,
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
      isTechnician,
      canWriteManagement,
      canViewManagement,
      canManageUsers,
      login,
      loginWithSession,
      logout,
      refreshUser,
    };
  }, [token, user, authChecking, location?.pathname, login, loginWithSession, logout, refreshUser]);

  const baseLoginUrl = `${import.meta.env?.BASE_URL || '/'}login`;
  const reauthUrl = reauthMeta.enabled || !reauthMeta.local_login_enabled
    ? reauthMeta.sso_start_url
    : baseLoginUrl;

  return (
    <AuthContext.Provider value={value}>
      <React.Fragment key={sessionEpoch}>{children}</React.Fragment>
      {sessionExpiredOverlay && (
        <div
          role="dialog"
          aria-modal="true"
          data-testid="session-expired-preserve-overlay"
          className="fixed inset-0 z-[100] flex items-center justify-center bg-slate-900/60 backdrop-blur-xs p-4"
        >
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-[#161B26] border border-[#EAECF0] dark:border-[#333741] shadow-2xl p-6 space-y-4 text-[#101828] dark:text-[#F5F5F6]">
            <h2 className="text-lg font-semibold">Oturum Süresi Doldu — Verileriniz Korundu</h2>
            <p className="text-sm text-[#475467] dark:text-[#94969C] leading-relaxed">
              Güvenlik nedeniyle SSO oturum süreniz doldu; ancak açık ekrandaki kaydedilmemiş FM.084 / ham veri
              girişleriniz silinmedi ve tarayıcı taslağına yedeklendi. Aşağıdaki düğmeyle yeni sekmede oturumunuzu
              yenilediğinizde bu ekran otomatik olarak açılır ve kaldığınız yerden kaydedebilirsiniz.
            </p>
            <div className="flex flex-wrap items-center justify-end gap-2.5 pt-2">
              <button
                type="button"
                onClick={clearSession}
                className="px-3.5 py-2 rounded-lg border border-[#D0D5DD] dark:border-[#333741] text-xs font-semibold text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]"
              >
                Taslağı Bırak ve Çık
              </button>
              <a
                href={reauthUrl}
                target="_blank"
                rel="noopener noreferrer"
                data-testid="reauth-new-tab-link"
                className="px-4 py-2 rounded-lg bg-[#7F56D9] hover:bg-[#6941C6] text-white text-xs font-semibold shadow-xs"
              >
                Yeni Sekmede Oturumu Yenile
              </a>
            </div>
          </div>
        </div>
      )}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}

export function useOptionalAuth() {
  return useContext(AuthContext);
}
