import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  ArrowRight,
  Calendar,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Code2,
  FlaskConical,
  History,
  Layers,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Tag,
  User,
  X,
} from 'lucide-react';
import FilterDropdown from '../components/FilterDropdown';
import { extractError, getAuditLogFilters, getAuditLogs } from '../services/api';
import { useAuth } from '../state/AuthContext';

const ISTANBUL_TZ = 'Europe/Istanbul';

function istanbulDateIso(offsetDays = 0) {
  const d = new Date(Date.now() + offsetDays * 86_400_000);
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: ISTANBUL_TZ,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(d);
}

export function formatAuditTimestamp(value) {
  if (!value) return '—';
  const dt = new Date(value);
  if (Number.isNaN(dt.getTime())) return String(value);
  return new Intl.DateTimeFormat('tr-TR', {
    timeZone: ISTANBUL_TZ,
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(dt);
}

const CATEGORY_STYLES = {
  CREATE: 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800',
  UPDATE: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/50 dark:text-blue-300 dark:border-blue-800',
  DELETE: 'bg-red-50 text-red-700 border-red-200 dark:bg-red-950/50 dark:text-red-300 dark:border-red-800',
  CANCEL: 'bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:border-rose-800',
  WORKFLOW: 'bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/50 dark:text-indigo-300 dark:border-indigo-800',
  DOCUMENT: 'bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-950/50 dark:text-sky-300 dark:border-sky-800',
  EXPORT: 'bg-purple-50 text-purple-700 border-purple-200 dark:bg-purple-950/50 dark:text-purple-300 dark:border-purple-800',
  APPROVAL: 'bg-teal-50 text-teal-700 border-teal-200 dark:bg-teal-950/50 dark:text-teal-300 dark:border-teal-800',
  AUTH: 'bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700',
  SYSTEM: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800',
};

const DATE_PRESETS = [
  { key: 'ALL', label: 'Tümü' },
  { key: 'TODAY', label: 'Bugün' },
  { key: '7D', label: 'Son 7 Gün' },
  { key: '30D', label: 'Son 30 Gün' },
];

const INITIAL_DIFF_LIMIT = 4;

function AuditLogCard({ item, onPickStudy, onPickActor }) {
  const [showAllChanges, setShowAllChanges] = useState(false);
  const [showTech, setShowTech] = useState(false);

  const changes = item.changes || [];
  const visibleChanges = showAllChanges ? changes : changes.slice(0, INITIAL_DIFF_LIMIT);
  const hiddenCount = Math.max(0, changes.length - INITIAL_DIFF_LIMIT);
  const badgeStyle = CATEGORY_STYLES[item.category] || CATEGORY_STYLES.AUTH;
  const primaryCode = item.study_code || item.request_code || null;
  const secondaryCode =
    item.request_code && item.study_code && item.request_code !== item.study_code
      ? item.request_code
      : null;
  const trimmedReason = (item.reason || '').trim();
  const isRedundantUpdateReason =
    item.category === 'UPDATE' &&
    changes.length > 0 &&
    /numune kaydı güncellendi\.?$/i.test(trimmedReason);
  const showReason = Boolean(trimmedReason && trimmedReason !== item.summary && !isRedundantUpdateReason);

  return (
    <article
      data-testid={`audit-card-${item.id}`}
      className="rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#161B26] p-4 shadow-[0_1px_2px_rgba(16,24,40,0.04)] transition hover:border-[#D0D5DD] dark:hover:border-[#333741]"
    >
      {/* Top metadata row */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <span
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${badgeStyle}`}
          >
            {item.category_label || item.category}
          </span>

          <span className="inline-flex items-center rounded-md bg-slate-100 dark:bg-slate-800 px-2 py-0.5 text-[11px] font-medium text-slate-600 dark:text-slate-300">
            {item.module_label || item.module}
          </span>

          {primaryCode && (
            <button
              type="button"
              data-testid={`audit-study-pill-${item.id}`}
              onClick={() => onPickStudy(primaryCode)}
              title="Bu çalışmanın tüm kayıtlarını filtrele"
              className="inline-flex items-center gap-1 rounded-md border border-purple-200 dark:border-purple-800 bg-purple-50 dark:bg-purple-950/40 px-2 py-0.5 font-mono text-[11px] font-semibold text-purple-800 dark:text-purple-200 hover:bg-purple-100 dark:hover:bg-purple-900/50 transition"
            >
              <FlaskConical className="w-3 h-3 shrink-0" />
              <span>{primaryCode}</span>
              {secondaryCode && <span className="text-purple-500 font-normal">({secondaryCode})</span>}
            </button>
          )}

          {item.actor?.full_name && (
            <button
              type="button"
              data-testid={`audit-actor-pill-${item.id}`}
              onClick={() => onPickActor(item.actor)}
              title="Bu kişinin tüm işlemlerini filtrele"
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800/70 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:text-slate-200 hover:border-purple-300 hover:bg-purple-50 hover:text-purple-800 transition"
            >
              <User className="w-3 h-3 text-slate-400 shrink-0" />
              <span>{item.actor.full_name}</span>
              {item.actor.username && item.actor.username !== item.actor.full_name && (
                <span className="text-[10px] text-slate-400 font-mono">@{item.actor.username}</span>
              )}
            </button>
          )}
        </div>

        <time
          dateTime={item.timestamp || undefined}
          className="font-mono text-[11px] text-slate-500 dark:text-slate-400 tabular-nums shrink-0"
        >
          {formatAuditTimestamp(item.timestamp)}
        </time>
      </div>

      {/* Plain Turkish Summary */}
      <p className="mt-2.5 text-[13.5px] font-medium text-slate-900 dark:text-slate-100 leading-snug">
        {item.summary}
      </p>

      {showReason && (
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          <span className="font-medium text-slate-600 dark:text-slate-300">Not / Gerekçe:</span> {item.reason}
        </p>
      )}

      {/* Clean Eski -> Yeni Diff Table */}
      {changes.length > 0 && (
        <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-900/40">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/70 text-[11px] text-slate-500 dark:text-slate-400">
                <th className="px-3 py-1.5 text-left font-semibold w-[28%]">Alan</th>
                <th className="px-3 py-1.5 text-left font-semibold w-[34%]">Eski Değer</th>
                <th className="px-2 py-1.5 text-center w-6" aria-hidden="true" />
                <th className="px-3 py-1.5 text-left font-semibold w-[34%]">Yeni Değer</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800/70">
              {visibleChanges.map((ch, idx) => (
                <tr key={`${ch.field}-${idx}`} className="bg-white/80 dark:bg-slate-900/20">
                  <td className="px-3 py-1.5 font-medium text-slate-700 dark:text-slate-300 align-top">
                    {ch.label}
                  </td>
                  <td className="px-3 py-1.5 text-slate-500 dark:text-slate-400 align-top break-words">
                    {ch.old === 'Boş' ? (
                      <span className="italic text-slate-400">Boş</span>
                    ) : (
                      <span className="rounded bg-rose-50/80 dark:bg-rose-950/30 px-1.5 py-0.5 text-rose-800 dark:text-rose-300">
                        {ch.old}
                      </span>
                    )}
                  </td>
                  <td className="px-1 py-1.5 text-center text-slate-400 align-top">
                    <ArrowRight className="w-3 h-3 inline" />
                  </td>
                  <td className="px-3 py-1.5 text-slate-900 dark:text-slate-100 align-top break-words">
                    {ch.new === 'Boş' ? (
                      <span className="italic text-slate-400">Boş</span>
                    ) : (
                      <span className="rounded bg-emerald-50/80 dark:bg-emerald-950/30 px-1.5 py-0.5 font-medium text-emerald-900 dark:text-emerald-200">
                        {ch.new}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {hiddenCount > 0 && (
            <div className="border-t border-slate-200 dark:border-slate-800 px-3 py-1.5 bg-slate-50/70 dark:bg-slate-900/50">
              <button
                type="button"
                onClick={() => setShowAllChanges((prev) => !prev)}
                className="inline-flex items-center gap-1 text-[11px] font-semibold text-purple-700 dark:text-purple-300 hover:underline"
              >
                {showAllChanges ? (
                  <>
                    <ChevronUp className="w-3 h-3" /> Daha az alan göster
                  </>
                ) : (
                  <>
                    <ChevronDown className="w-3 h-3" /> +{hiddenCount} alanı daha göster
                  </>
                )}
              </button>
            </div>
          )}
        </div>
      )}

      {/* Optional expandable technical details */}
      <div className="mt-2.5 flex items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-slate-800/80">
        <span className="text-[11px] text-slate-400">
          {item.action_label}
        </span>
        <button
          type="button"
          data-testid={`audit-tech-toggle-${item.id}`}
          onClick={() => setShowTech((prev) => !prev)}
          className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200 transition"
        >
          <Code2 className="w-3 h-3" />
          <span>{showTech ? 'Teknik detayı gizle' : 'Teknik detay'}</span>
        </button>
      </div>

      {showTech && (
        <div
          data-testid={`audit-tech-panel-${item.id}`}
          className="mt-2 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-950 text-slate-100 p-3 text-[11px] font-mono overflow-x-auto space-y-2"
        >
          <div className="text-slate-400">
            İşlem: <span className="text-slate-200">{item.action}</span> · Nesne:{' '}
            <span className="text-slate-200">
              {item.entity_name}#{item.entity_id ?? '—'}
            </span>
          </div>
          {item.raw_old_values != null && (
            <div>
              <div className="text-rose-300 mb-0.5">old_values:</div>
              <pre className="whitespace-pre-wrap break-all text-slate-200">
                {JSON.stringify(item.raw_old_values, null, 2)}
              </pre>
            </div>
          )}
          {item.raw_new_values != null && (
            <div>
              <div className="text-emerald-300 mb-0.5">new_values:</div>
              <pre className="whitespace-pre-wrap break-all text-slate-200">
                {JSON.stringify(item.raw_new_values, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export default function AuditLogs() {
  const { isStrictSysAdmin, hasCapability } = useAuth();
  const canAccessAudit = typeof hasCapability === 'function' ? hasCapability('visibility.audit_logs') : Boolean(isStrictSysAdmin);
  const [searchParams, setSearchParams] = useSearchParams();
  const initialStudyFromUrl = (searchParams.get('study_code') || '').trim();

  const [person, setPerson] = useState('ALL');
  const [studyCode, setStudyCode] = useState(initialStudyFromUrl || 'ALL');
  const [category, setCategory] = useState('ALL');
  const [moduleKey, setModuleKey] = useState('ALL');
  const [datePreset, setDatePreset] = useState('ALL');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [searchDraft, setSearchDraft] = useState('');
  const [appliedQ, setAppliedQ] = useState('');
  const [includeAuth, setIncludeAuth] = useState(false);
  const [page, setPage] = useState(1);
  const [refreshTick, setRefreshTick] = useState(0);

  const [filtersMeta, setFiltersMeta] = useState({
    users: [],
    studies: [],
    categories: [],
    modules: [],
  });
  const [data, setData] = useState({ items: [], total: 0, page: 1, page_size: 50 });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const urlStudyCode = (searchParams.get('study_code') || '').trim();
  const lastSyncedUrlStudyRef = useRef(urlStudyCode);

  // Sync studyCode with URL query changes (including browser Back/Forward clearing ?study_code=)
  useEffect(() => {
    if (urlStudyCode !== lastSyncedUrlStudyRef.current) {
      lastSyncedUrlStudyRef.current = urlStudyCode;
      setStudyCode(urlStudyCode || 'ALL');
      setPage(1);
    }
  }, [urlStudyCode]);

  // Load filter dropdown metadata once for authorized audit viewers
  useEffect(() => {
    if (!canAccessAudit) return;
    let active = true;
    getAuditLogFilters()
      .then((res) => {
        if (active && res?.data) setFiltersMeta(res.data);
      })
      .catch(() => {
        // Non-blocking: timeline can still load even if filter metadata fails
      });
    return () => {
      active = false;
    };
  }, [canAccessAudit, refreshTick]);

  // Load audit logs whenever filters or page change
  useEffect(() => {
    if (!canAccessAudit) return;
    let active = true;
    setLoading(true);
    setError('');

    const params = {
      page,
      page_size: 50,
    };
    if (person !== 'ALL') {
      if (person.startsWith('id:')) {
        const parsedId = Number(person.slice(3));
        if (!Number.isNaN(parsedId)) params.user_id = parsedId;
      } else if (person.startsWith('actor:')) {
        params.actor = person.slice(6);
      }
    }
    if (studyCode !== 'ALL') params.study_code = studyCode;
    if (category !== 'ALL') params.category = category;
    if (moduleKey !== 'ALL') params.module = moduleKey;
    if (dateFrom) params.date_from = dateFrom;
    if (dateTo) params.date_to = dateTo;
    if (appliedQ.trim()) params.q = appliedQ.trim();
    if (includeAuth) params.include_auth = true;

    getAuditLogs(params)
      .then((res) => {
        if (active) {
          setData(res.data || { items: [], total: 0, page, page_size: 50 });
          setError('');
        }
      })
      .catch((err) => {
        if (active) setError(extractError(err, 'Denetim izi kayıtları alınamadı.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [isStrictSysAdmin, person, studyCode, category, moduleKey, dateFrom, dateTo, appliedQ, includeAuth, page, refreshTick]);

  const syncStudyUrl = useCallback(
    (nextCode) => {
      const normalized = nextCode && nextCode !== 'ALL' ? nextCode : '';
      lastSyncedUrlStudyRef.current = normalized;
      const next = new URLSearchParams(searchParams);
      if (normalized) {
        next.set('study_code', normalized);
      } else {
        next.delete('study_code');
      }
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams]
  );

  const handleSelectStudy = useCallback(
    (nextCode) => {
      const val = nextCode || 'ALL';
      setStudyCode(val);
      setPage(1);
      syncStudyUrl(val);
    },
    [syncStudyUrl]
  );

  const handleSelectPerson = useCallback((nextPerson) => {
    setPerson(nextPerson || 'ALL');
    setPage(1);
  }, []);

  const handlePickActorFromCard = useCallback((actor) => {
    if (!actor) return;
    if (actor.id != null) {
      setPerson(`id:${actor.id}`);
    } else if (actor.username) {
      setPerson(`actor:${actor.username}`);
    } else if (actor.full_name) {
      setPerson(`actor:${actor.full_name}`);
    }
    setPage(1);
  }, []);

  const applyDatePreset = (presetKey) => {
    setDatePreset(presetKey);
    if (presetKey === 'ALL') {
      setDateFrom('');
      setDateTo('');
    } else if (presetKey === 'TODAY') {
      const today = istanbulDateIso(0);
      setDateFrom(today);
      setDateTo(today);
    } else if (presetKey === '7D') {
      setDateFrom(istanbulDateIso(-6));
      setDateTo(istanbulDateIso(0));
    } else if (presetKey === '30D') {
      setDateFrom(istanbulDateIso(-29));
      setDateTo(istanbulDateIso(0));
    }
    setPage(1);
  };

  const resetAllFilters = () => {
    setPerson('ALL');
    setStudyCode('ALL');
    setCategory('ALL');
    setModuleKey('ALL');
    setDatePreset('ALL');
    setDateFrom('');
    setDateTo('');
    setSearchDraft('');
    setAppliedQ('');
    setIncludeAuth(false);
    setPage(1);
    syncStudyUrl('ALL');
  };

  const personOptions = useMemo(() => {
    const opts = [{ key: 'ALL', label: 'Tüm Kişiler' }];
    const seen = new Set(['ALL']);
    for (const u of filtersMeta.users || []) {
      const key = u.id != null ? `id:${u.id}` : `actor:${u.username || u.full_name}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const base = u.full_name || u.username || u.email || 'Bilinmeyen';
      const label = u.is_active === false ? `${base} (Pasif / Eski)` : base;
      opts.push({ key, label });
    }
    if (person !== 'ALL' && !seen.has(person)) {
      const fallbackLabel = person.startsWith('actor:') ? person.slice(6) : `Kullanıcı #${person.slice(3)}`;
      opts.push({ key: person, label: fallbackLabel });
    }
    return opts;
  }, [filtersMeta.users, person]);

  const studyOptions = useMemo(() => {
    const opts = [{ key: 'ALL', label: 'Tüm Çalışmalar' }];
    const seen = new Set(['ALL']);
    for (const s of filtersMeta.studies || []) {
      if (!s.code || seen.has(s.code)) continue;
      seen.add(s.code);
      opts.push({ key: s.code, label: s.label || s.code });
    }
    if (studyCode !== 'ALL' && !seen.has(studyCode)) {
      opts.push({ key: studyCode, label: studyCode });
    }
    return opts;
  }, [filtersMeta.studies, studyCode]);

  const categoryOptions = useMemo(() => {
    const opts = [{ key: 'ALL', label: 'Tüm İşlemler' }];
    for (const c of filtersMeta.categories || []) {
      opts.push({ key: c.key, label: c.label });
    }
    return opts;
  }, [filtersMeta.categories]);

  const moduleOptions = useMemo(() => {
    const opts = [{ key: 'ALL', label: 'Tüm Modüller' }];
    for (const m of filtersMeta.modules || []) {
      opts.push({ key: m.key, label: m.label });
    }
    return opts;
  }, [filtersMeta.modules]);

  if (!isStrictSysAdmin) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
        Erişim yalnız sistem yöneticisine açıktır.
      </div>
    );
  }

  const hasActiveFilter =
    person !== 'ALL' ||
    studyCode !== 'ALL' ||
    category !== 'ALL' ||
    moduleKey !== 'ALL' ||
    Boolean(dateFrom) ||
    Boolean(dateTo) ||
    Boolean(appliedQ.trim()) ||
    includeAuth;

  const totalPages = Math.max(1, Math.ceil((data.total || 0) / (data.page_size || 50)));
  const activePersonLabel = personOptions.find((o) => o.key === person)?.label;
  const activeStudyLabel = studyOptions.find((o) => o.key === studyCode)?.label;

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
              <History className="w-5 h-5 text-purple-600" />
              <span>Denetim İzi</span>
            </h1>
            <span className="inline-flex items-center gap-1 rounded-full border border-purple-200 bg-purple-50 px-2.5 py-0.5 text-[11px] font-semibold text-purple-700 dark:border-purple-800 dark:bg-purple-950/40 dark:text-purple-300">
              <ShieldCheck className="w-3 h-3" />
              {isStrictSysAdmin ? 'Yalnızca Sistem Yöneticisi' : 'Özel Denetim İzi Yetkisi'}
            </span>
            <span className="font-mono text-xs text-slate-500 tabular-nums">
              {data.total} kayıt
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Sistem genelinde kimin, hangi çalışmada, hangi alanı nasıl değiştirdiğini, belge yükleme ve dışa aktarım işlemlerini takip edin.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setRefreshTick((v) => v + 1)}
          disabled={loading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-[#161B26] px-3 py-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-800 transition disabled:opacity-60"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>Yenile</span>
        </button>
      </div>

      {/* Unified Filter Card */}
      <section className="rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#161B26] p-3.5 shadow-[0_1px_2px_rgba(16,24,40,0.04)] space-y-3">
        {/* Primary filter bar */}
        <div className="flex flex-wrap items-center gap-2">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setAppliedQ(searchDraft);
              setPage(1);
            }}
            className="relative flex-1 min-w-[220px] max-w-sm"
          >
            <Search className="w-3.5 h-3.5 text-slate-400 pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              data-testid="audit-search-input"
              aria-label="Denetim izinde ara"
              value={searchDraft}
              onChange={(e) => {
                setSearchDraft(e.target.value);
                if (!e.target.value && appliedQ) {
                  setAppliedQ('');
                  setPage(1);
                }
              }}
              placeholder="Çalışma kodu, kişi, alan veya açıklama ara…"
              className="w-full h-8 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 pl-8 pr-14 text-xs text-slate-800 dark:text-slate-100 placeholder:text-slate-400 focus:border-purple-400 focus:outline-none focus:ring-2 focus:ring-purple-500/20"
            />
            <button
              type="submit"
              className="absolute right-1 top-1/2 -translate-y-1/2 rounded px-2 py-0.5 text-[11px] font-semibold text-purple-700 hover:bg-purple-50 dark:text-purple-300 dark:hover:bg-purple-950/50"
            >
              Ara
            </button>
          </form>

          <FilterDropdown
            testId="audit-person-filter"
            clearTestId="audit-person-filter-clear"
            icon={User}
            prefix="Kişi:"
            ariaLabel="Kişi filtresi"
            value={person}
            emptyValue="ALL"
            onChange={handleSelectPerson}
            options={personOptions}
            searchable={true}
            searchPlaceholder="Kişi ara…"
          />

          <FilterDropdown
            testId="audit-study-filter"
            clearTestId="audit-study-filter-clear"
            icon={FlaskConical}
            prefix="Çalışma:"
            ariaLabel="Çalışma filtresi"
            value={studyCode}
            emptyValue="ALL"
            onChange={handleSelectStudy}
            options={studyOptions}
            searchable={true}
            searchPlaceholder="GLP / TLP kodu veya sponsor ara…"
          />

          <FilterDropdown
            testId="audit-category-filter"
            clearTestId="audit-category-filter-clear"
            icon={Tag}
            prefix="İşlem:"
            ariaLabel="İşlem türü filtresi"
            value={category}
            emptyValue="ALL"
            onChange={(next) => {
              setCategory(next);
              setPage(1);
            }}
            options={categoryOptions}
          />

          <FilterDropdown
            testId="audit-module-filter"
            clearTestId="audit-module-filter-clear"
            icon={Layers}
            prefix="Modül:"
            ariaLabel="Modül filtresi"
            value={moduleKey}
            emptyValue="ALL"
            onChange={(next) => {
              setModuleKey(next);
              setPage(1);
            }}
            options={moduleOptions}
          />
        </div>

        {/* Secondary row: date presets, custom dates, auth toggle, reset */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 pt-2 border-t border-slate-100 dark:border-slate-800">
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900 p-0.5">
              {DATE_PRESETS.map((preset) => {
                const active = datePreset === preset.key;
                return (
                  <button
                    key={preset.key}
                    type="button"
                    data-testid={`audit-date-preset-${preset.key}`}
                    onClick={() => applyDatePreset(preset.key)}
                    className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition ${
                      active
                        ? 'bg-purple-600 text-white shadow-2xs'
                        : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
                    }`}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>

            <div className="inline-flex items-center gap-1.5 text-xs text-slate-500">
              <Calendar className="w-3.5 h-3.5 text-slate-400" />
              <input
                type="date"
                aria-label="Başlangıç tarihi"
                value={dateFrom}
                onChange={(e) => {
                  setDateFrom(e.target.value);
                  setDatePreset('CUSTOM');
                  setPage(1);
                }}
                className="h-7 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px] text-slate-700 dark:text-slate-200"
              />
              <span>–</span>
              <input
                type="date"
                aria-label="Bitiş tarihi"
                value={dateTo}
                onChange={(e) => {
                  setDateTo(e.target.value);
                  setDatePreset('CUSTOM');
                  setPage(1);
                }}
                className="h-7 rounded-md border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 text-[11px] text-slate-700 dark:text-slate-200"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer select-none">
              <input
                type="checkbox"
                data-testid="audit-include-auth-toggle"
                checked={includeAuth}
                onChange={(e) => {
                  setIncludeAuth(Boolean(e.target.checked));
                  setPage(1);
                }}
                className="rounded border-slate-300 text-purple-600 focus:ring-purple-500"
              />
              <span>Oturum olaylarını göster</span>
            </label>

            {hasActiveFilter && (
              <button
                type="button"
                data-testid="audit-clear-filters"
                onClick={resetAllFilters}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 dark:border-slate-700 px-2.5 py-1 text-[11px] font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition"
              >
                <RotateCcw className="w-3 h-3" />
                <span>Filtreleri Temizle</span>
              </button>
            )}
          </div>
        </div>
      </section>

      {/* Active Study / Person Focus Banner */}
      {(studyCode !== 'ALL' || person !== 'ALL') && (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {studyCode !== 'ALL' && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-purple-200 bg-purple-50 px-3 py-1 font-medium text-purple-900">
              <FlaskConical className="w-3.5 h-3.5 text-purple-600" />
              <span>Çalışma: {activeStudyLabel || studyCode}</span>
              <button
                type="button"
                aria-label="Çalışma filtresini kaldır"
                onClick={() => handleSelectStudy('ALL')}
                className="text-purple-500 hover:text-purple-900"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </span>
          )}
          {person !== 'ALL' && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 font-medium text-blue-900">
              <User className="w-3.5 h-3.5 text-blue-600" />
              <span>Kişi: {activePersonLabel || person}</span>
              <button
                type="button"
                aria-label="Kişi filtresini kaldır"
                onClick={() => handleSelectPerson('ALL')}
                className="text-blue-500 hover:text-blue-900"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </span>
          )}
        </div>
      )}

      {/* Error Alert */}
      {error && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-800">
          {error}
        </div>
      )}

      {/* Chronological Timeline */}
      {loading && data.items.length === 0 ? (
        <div className="rounded-xl border border-[#EAECF0] bg-white p-10 text-center text-xs text-slate-400">
          Denetim izi kayıtları yükleniyor…
        </div>
      ) : data.items.length === 0 ? (
        <div className="rounded-xl border border-[#EAECF0] bg-white p-10 text-center space-y-2">
          <p className="text-sm font-medium text-slate-600">Seçilen filtrelere uygun denetim kaydı bulunamadı.</p>
          {hasActiveFilter && (
            <button
              type="button"
              onClick={resetAllFilters}
              className="text-xs font-semibold text-purple-700 hover:underline"
            >
              Tüm filtreleri temizle
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-2.5">
          {data.items.map((item) => (
            <AuditLogCard
              key={item.id}
              item={item}
              onPickStudy={handleSelectStudy}
              onPickActor={handlePickActorFromCard}
            />
          ))}
        </div>
      )}

      {/* Pagination */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#161B26] px-4 py-2.5 text-xs">
        <span className="text-slate-500 dark:text-slate-400 tabular-nums">
          Sayfa <strong className="text-slate-800 dark:text-slate-200">{page}</strong> / {totalPages} · Toplam{' '}
          <strong className="text-slate-800 dark:text-slate-200">{data.total}</strong> kayıt
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            data-testid="audit-prev-page"
            disabled={loading || page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-1.5 font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 disabled:opacity-40"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
            <span>Önceki</span>
          </button>
          <button
            type="button"
            data-testid="audit-next-page"
            disabled={loading || page * (data.page_size || 50) >= (data.total || 0)}
            onClick={() => setPage((p) => p + 1)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-1.5 font-semibold text-slate-700 dark:text-slate-200 hover:bg-slate-50 disabled:opacity-40"
          >
            <span>Sonraki</span>
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
