import AccessLogs from './pages/AccessLogs';
import AuditLogs from './pages/AuditLogs';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { RefreshCw, ShieldAlert, AlertTriangle, CheckCircle2 } from 'lucide-react';
import UntitledShell from './components/UntitledShell';
import AppVersionBanner from './components/AppVersionBanner';
import ConflictAlert from './components/ConflictAlert';
import ProtectedRoute from './components/ProtectedRoute';
import Login from './pages/Login';
import UntitledDashboard from './pages/UntitledDashboard';
import Planning from './pages/Planning';
import Personnel from './pages/Personnel';
import Studies from './pages/Studies';
import Settings from './pages/Settings';
import MyTasks from './pages/MyTasks';
import UserManagement from './pages/UserManagement';
import SampleTracking from './pages/SampleTracking';
import { useAuth, MANAGEMENT_VIEW_ROLES, USER_ADMIN_ROLES } from './state/AuthContext';
import { usePreferences } from './state/PreferencesContext';
import {
  getHealth,
  getStudies,
  getPersonnel,
  getConflicts,
  recomputeConflicts,
  applyConflictResolution,
  extractError,
} from './services/api';

function ConflictsPage({ conflicts, onRefresh }) {
  const { t } = usePreferences();
  const { isReadOnly, hasRole, hasCapability, allowedMenus, canWriteScreen } = useAuth();
  const canResolveConflicts = typeof hasCapability === 'function'
    ? !isReadOnly && hasCapability('conflicts.resolve')
    : !isReadOnly && hasRole('SYSADMIN', 'ADMIN', 'TFM');
  const canOpenPlanning = allowedMenus.includes('planning');
  const canEditSamples = canWriteScreen('samples');
  const [activeTab, setActiveTab] = useState('CONFIRMED');
  const [reasonFilter, setReasonFilter] = useState('ALL');
  const [recomputing, setRecomputing] = useState(false);
  const [banner, setBanner] = useState(null);
  const [errMsg, setErrMsg] = useState(null);

  const confirmedConflicts = useMemo(
    () => (conflicts || []).filter((c) => c.conflict_category !== 'MISSING_INFO'),
    [conflicts]
  );
  const missingInfoConflicts = useMemo(
    () => (conflicts || []).filter((c) => c.conflict_category === 'MISSING_INFO'),
    [conflicts]
  );

  const filteredMissingConflicts = useMemo(() => {
    if (reasonFilter === 'ALL') return missingInfoConflicts;
    return missingInfoConflicts.filter((c) => (c.missing_info_codes || []).includes(reasonFilter));
  }, [missingInfoConflicts, reasonFilter]);

  const reasonCounts = useMemo(() => {
    const counts = {
      ALL: missingInfoConflicts.length,
      MISSING_START_DATE: 0,
      DEFAULT_TECHNICIAN: 0,
      MISSING_TIIS_OR_EQUIPMENT: 0,
    };
    missingInfoConflicts.forEach((c) => {
      (c.missing_info_codes || []).forEach((code) => {
        if (counts[code] !== undefined) counts[code] += 1;
      });
    });
    return counts;
  }, [missingInfoConflicts]);

  const handleRecompute = async () => {
    setRecomputing(true);
    setBanner(null);
    setErrMsg(null);
    try {
      const res = await recomputeConflicts();
      const d = res.data || {};
      await onRefresh?.();
      setBanner(
        t(
          `Çakışmalar yeniden hesaplandı: ${d.confirmed_conflicts ?? 0} gerçek çakışma, ${d.missing_info_conflicts ?? 0} eksik bilgi kaynaklı olası çakışma (${d.total_completed_steps ?? 0} geçmiş adım TAMAMLANDI olarak kapatıldı).`,
          `Conflicts recomputed: ${d.confirmed_conflicts ?? 0} confirmed conflicts, ${d.missing_info_conflicts ?? 0} potential conflicts due to missing info (${d.total_completed_steps ?? 0} past steps marked COMPLETED).`
        )
      );
    } catch (err) {
      setErrMsg(extractError(err, t('Çakışmalar yeniden hesaplanamadı.', 'Failed to recompute conflicts.')));
    } finally {
      setRecomputing(false);
    }
  };

  const handleApplyResolution = async (conflictId, resolution) => {
    setErrMsg(null);
    try {
      await applyConflictResolution(conflictId, {
        action: resolution.action,
        target_user_id: resolution.target_user_id || null,
      });
      await onRefresh?.();
      setBanner(
        t(
          'Çözüm uygulandı ve çalışma çakışmaları güncellendi.',
          'Resolution applied and study conflicts updated.'
        )
      );
    } catch (err) {
      setErrMsg(extractError(err, t('Çözüm uygulanamadı.', 'Failed to apply resolution.')));
    }
  };

  const displayedList = activeTab === 'CONFIRMED' ? confirmedConflicts : filteredMissingConflicts;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-900 dark:text-slate-100">
            {t('Açık Çakışmalar', 'Open Conflicts')}
          </h2>
        </div>

        {canResolveConflicts && (
          <button
            type="button"
            disabled={recomputing}
            onClick={handleRecompute}
            className="inline-flex items-center gap-2 text-xs font-semibold px-3.5 py-2 rounded-lg border border-slate-900 bg-slate-900 text-white hover:bg-slate-800 shadow-xs transition disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${recomputing ? 'animate-spin' : ''}`} />
            <span>{t('Çakışmaları Yeniden Hesapla', 'Recompute Conflicts')}</span>
          </button>
        )}
      </div>

      {banner && (
        <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs font-medium text-emerald-900 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          <span>{banner}</span>
        </div>
      )}
      {errMsg && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs font-medium text-red-800">
          {errMsg}
        </div>
      )}


      {confirmedConflicts.length ? (
        <ConflictAlert
          conflicts={confirmedConflicts}
          onApplyResolution={handleApplyResolution}
          isReadOnly={!canResolveConflicts}
          showNavigationLinks={true}
          canOpenPlanning={canOpenPlanning}
          canEditSamples={canEditSamples}
          title={t(
            `${confirmedConflicts.length} GERÇEK GLP ÇAKIŞMASI (ONAYLI BAŞLANGIÇ TARİHİ & ÇY)`,
            `${confirmedConflicts.length} CONFIRMED GLP CONFLICTS (CONFIRMED START DATE & SD)`
          )}
        />
      ) : (
        <p className="p-8 bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-lg text-center text-sm text-slate-400">
          {t('Açık çakışma kaydı bulunmuyor.', 'No open conflict records found.')}
        </p>
      )}
    </div>
  );
}

export default function App() {
  const navigate = useNavigate();
  const location = useLocation();
  const { isAuthenticated, canViewManagement, isTechnician, defaultHomeRoute } = useAuth();
  const { lang } = usePreferences();

  const [systemOnline, setSystemOnline] = useState(false);
  const [studies, setStudies] = useState([]);
  const [personnel, setPersonnel] = useState([]);
  const [conflicts, setConflicts] = useState([]);

  const refresh = useCallback(async () => {
    const h = await getHealth().then(() => true).catch(() => false);
    setSystemOnline(h);

    if (!isAuthenticated || !canViewManagement) {
      setStudies([]);
      setPersonnel([]);
      setConflicts([]);
      return;
    }

    const [s, p, c] = await Promise.allSettled([
      getStudies(),
      getPersonnel(),
      getConflicts({ unresolved_only: true }),
    ]);
    if (s.status === 'fulfilled') setStudies(s.value.data);
    if (p.status === 'fulfilled') setPersonnel(p.value.data);
    if (c.status === 'fulfilled') setConflicts(c.value.data);
  }, [isAuthenticated, canViewManagement]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const confirmedConflictsCount = useMemo(
    () => (conflicts || []).filter((c) => c.conflict_category !== 'MISSING_INFO').length,
    [conflicts]
  );

  const DashboardView = UntitledDashboard;

  const routesElement = (
    <Routes>
      <Route
        path="/"
        element={
          <ProtectedRoute menuKey="dashboard" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <DashboardView key={conflicts.length} onNavigate={(id) => navigate(`/${id}`)} />
          </ProtectedRoute>
        }
      />
      <Route
        path="/dashboard"
        element={
          <ProtectedRoute menuKey="dashboard" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <DashboardView key={conflicts.length} onNavigate={(id) => navigate(`/${id}`)} />
          </ProtectedRoute>
        }
      />
      <Route
        path="/samples"
        element={
          <ProtectedRoute menuKey="samples">
            <SampleTracking />
          </ProtectedRoute>
        }
      />
      <Route path="/upload" element={<Navigate to="/samples" replace />} />
      <Route
        path="/planning"
        element={
          <ProtectedRoute menuKey="planning" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <Planning onScheduled={refresh} mode="planning" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/calendar"
        element={
          <ProtectedRoute menuKey="planning" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <Planning onScheduled={refresh} mode="calendar" />
          </ProtectedRoute>
        }
      />
      <Route
        path="/personnel"
        element={
          <ProtectedRoute menuKey="personnel" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <Personnel onChanged={refresh} />
          </ProtectedRoute>
        }
      />
      <Route
        path="/studies"
        element={
          <ProtectedRoute menuKey="studies" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <Studies studies={studies} personnel={personnel} onRefresh={refresh} />
          </ProtectedRoute>
        }
      />
      <Route
        path="/conflicts"
        element={
          <ProtectedRoute menuKey="conflicts" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <ConflictsPage conflicts={conflicts} onRefresh={refresh} />
          </ProtectedRoute>
        }
      />
      <Route path="/audit-logs" element={<ProtectedRoute requiredCapability="visibility.audit_logs"><AuditLogs /></ProtectedRoute>} />
      <Route path="/access-logs" element={<ProtectedRoute requiredCapability="visibility.audit_logs"><AccessLogs /></ProtectedRoute>} />
      <Route
        path="/users"
        element={
          <ProtectedRoute menuKey="users" allowedRoles={USER_ADMIN_ROLES}>
            <UserManagement onChanged={refresh} />
          </ProtectedRoute>
        }
      />
      <Route
        path="/settings"
        element={
          <ProtectedRoute menuKey="settings" allowedRoles={MANAGEMENT_VIEW_ROLES}>
            <Settings personnel={personnel} />
          </ProtectedRoute>
        }
      />
      <Route
        path="/my-tasks"
        element={
          <ProtectedRoute menuKey="my_tasks">
            <MyTasks />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to={defaultHomeRoute || (isTechnician ? '/my-tasks' : '/samples')} replace />} />
    </Routes>
  );

  const pageContent = location.pathname === '/login' ? (
    <div key={lang}>
      <Routes>
        <Route path="/login" element={<Login />} />
      </Routes>
    </div>
  ) : (
    <ProtectedRoute>
      <div key={lang}>
        <UntitledShell badges={{ conflicts: confirmedConflictsCount }}>
          {routesElement}
        </UntitledShell>
      </div>
    </ProtectedRoute>
  );

  return (
    <>
      <AppVersionBanner />
      {pageContent}
    </>
  );
}
