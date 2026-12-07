import React, { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ShieldAlert,
  Lock,
  AlertTriangle,
  CheckCircle2,
  CalendarClock,
  UserCheck,
  Loader2,
  Wrench,
  Users,
  Clock,
  FileUp,
  ExternalLink,
  Info,
} from 'lucide-react';
import { conflictTypeLabel, fmtDateWeekday } from '../utils/format';
import { usePreferences } from '../state/PreferencesContext';


const categoryLabel = (type, severity) => {
  if (type === 'EQUIPMENT_OVERLAP') return 'CİHAZ KAPASİTE KİLİDİ';
  if (type === 'BIOLOGICAL_TIME_VIOLATION') {
    return severity === 'WARNING' ? 'HAFTA SONU NÖBET ONAYI GEREKLİ' : 'BİYOLOJİK ZAMAN KİLİDİ İHLALİ';
  }
  if (type === 'PERSONNEL_OVERLAP') return 'PERSONEL İŞ YÜKÜ / ÇAKIŞMA';
  if (type === 'QUALIFICATION_MISMATCH') return 'ATANACAK PERSONEL YOK';
  return (conflictTypeLabel[type] || type || 'ÇAKIŞMA').toUpperCase();
};


const iconFor = (type, severity) => {
  if (severity === 'WARNING') return CalendarClock;
  if (type === 'EQUIPMENT_OVERLAP') return Wrench;
  if (type === 'BIOLOGICAL_TIME_VIOLATION') return Lock;
  if (type === 'PERSONNEL_OVERLAP') return Users;
  return Clock;
};

const actionIconFor = (action) => {
  if (action === 'APPROVE_WEEKEND_DUTY') return CheckCircle2;
  if (action === 'ALIGN_EXTRACTION_TO_FRIDAY') return CalendarClock;
  if (action === 'REASSIGN_TO_BACKUP_TECHNICIAN') return UserCheck;
  if (action === 'SHIFT_TO_NEXT_AVAILABLE_EQUIPMENT_DATE') return CalendarClock;
  if (action === 'SHIFT_TO_NEXT_AVAILABLE_CAPACITY_DATE') return CalendarClock;
  return Wrench;
};


export default function ConflictAlert({
  conflicts = [],
  title,
  onApplyResolution,
  isReadOnly = false,
  canDraftPlan = false,
  suggestedCleanDate = null,
  onTryCleanDate = null,
  steps = [],
  showNavigationLinks = false,
  canOpenPlanning = true,
  canEditSamples = true,
}) {
  const navigate = useNavigate();
  const { t, lang, formatStatusBadge } = usePreferences();
  const [busyKey, setBusyKey] = useState(null);
  const stepMap = useMemo(() => new Map((steps || []).map((s) => [s.id, s])), [steps]);

  if (!conflicts.length) return null;
  const criticalCount = conflicts.filter((c) => c.severity === 'CRITICAL').length;
  const warningCount = conflicts.filter((c) => c.severity === 'WARNING').length;
  const hasCritical = criticalCount > 0;
  const hasAnyResolutions = conflicts.some((c) => Array.isArray(c.resolutions) && c.resolutions.length > 0);
  const canApplyAnyAction = !isReadOnly && Boolean(onApplyResolution) && hasAnyResolutions;
  const subtitleText = canApplyAnyAction
    ? t('Takvim kendiliğinden kaydırılmadı; kararınızı aşağıdaki tek tık çözüm seçenekleriyle uygulayın.')
    : canDraftPlan
      ? t(
          'Takvim kendiliğinden kaydırılmadı. Plan Hazırlayan olarak farklı bir başlangıç tarihi seçip taslağı güncelleyebilir veya çakışma/hafta sonu onayı için Tesis Yöneticisine (TY) iletebilirsiniz.',
          'Schedule was not shifted automatically. As Plan Preparer, you can select another start date and update the draft, or escalate to the Test Facility Manager (TFM) for conflict/weekend approval.'
        )
      : t(
          'Takvim kendiliğinden kaydırılmadı; çakışma çözümü Tesis Yöneticisi (TY) yetkisindedir.',
          'Schedule was not shifted automatically; conflict resolution requires Test Facility Manager (TFM) authorization.'
        );

  const handleAction = async (conflictId, resolution) => {
    if (!onApplyResolution || isReadOnly) return;
    const key = `${conflictId}-${resolution.action}`;
    setBusyKey(key);
    try {
      await onApplyResolution(conflictId, resolution);
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div
      role="alert"
      className={`rounded-lg border bg-white shadow-xs overflow-hidden ${
        hasCritical ? 'border-red-300 dark:border-red-900' : 'border-amber-300 dark:border-amber-800'
      }`}
    >

      <div
        className={`px-5 py-3.5 flex flex-wrap items-center justify-between gap-3 border-b ${
          hasCritical
            ? 'nl-conflict-banner bg-[#fef2f2] border-[#fecaca]'
            : 'bg-amber-50 border-amber-200'
        }`}
      >
        <div className="flex items-center gap-3">
          <span className={hasCritical ? 'text-red-700 dark:text-red-300' : 'text-amber-600'}>
            {hasCritical ? <ShieldAlert className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
          </span>
          <div>
            <p className={`text-sm font-semibold tracking-tight ${hasCritical ? 'nl-conflict-title text-[#991b1b]' : 'text-amber-900'}`}>
              {title ? t(title) : hasCritical ? t('GLP kritik çakışması tespit edildi') : t('GLP hafta sonu / mesai uyarısı — karar destek seçenekleri')}
            </p>
            <p className={`text-xs ${hasCritical ? 'nl-conflict-subtitle text-[#7f1d1d]' : 'text-amber-800'}`}>
              {subtitleText}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-[11px] font-semibold">
          {criticalCount > 0 && (
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded border border-red-200 bg-white text-red-800">
              <span className="w-1.5 h-1.5 rounded-full bg-red-500" />
              <span className="font-mono">{criticalCount}</span> {formatStatusBadge('CRITICAL')}
            </span>
          )}
          {warningCount > 0 && (
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded border border-amber-200 bg-white text-amber-800">
              <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
              <span className="font-mono">{warningCount}</span> {formatStatusBadge('WARNING')}
            </span>
          )}
        </div>
      </div>


      <ul className="p-3 space-y-3 bg-slate-50/50">
        {conflicts.map((c) => {
          const type = c.type || c.conflict_type;
          const isWarn = c.severity === 'WARNING';
          const isMissingInfo = c.conflict_category === 'MISSING_INFO';
          const missingBadges = c.missing_info_badges || [];
          const missingTags = c.missing_info_tags || [];
          const Icon = iconFor(type, c.severity);
          const resolutions = c.resolutions || [];
          const stepIds = c.step_ids && c.step_ids.length ? c.step_ids : c.step_id ? [c.step_id] : [];
          const affected = stepIds.map((id) => stepMap.get(id)).filter(Boolean);
          const showActions = !isReadOnly && onApplyResolution && resolutions.length > 0;

          return (
            <li
              key={c.id}
              className={`bg-white rounded-lg border shadow-xs p-4 flex gap-3 border-l-2 ${
                isMissingInfo
                  ? 'border-slate-200 border-l-amber-500'
                  : isWarn
                    ? 'border-slate-200 border-l-amber-400'
                    : 'border-slate-200 border-l-red-500'
              }`}
            >
              <span className={`shrink-0 mt-0.5 ${isMissingInfo || isWarn ? 'text-amber-600' : 'text-red-600'}`}>
                <Icon className="w-4 h-4" />
              </span>

              <div className="flex-1 min-w-0 space-y-2.5">

                <div className="flex flex-wrap items-center gap-1.5">
                  {c.study_code && (
                    <span className="inline-flex items-center gap-1 font-mono text-[11px] font-bold px-2 py-0.5 rounded bg-slate-900 text-white">
                      {c.study_code}
                      {c.related_study_code ? ` ↔ ${c.related_study_code}` : ''}
                    </span>
                  )}
                  <span className="inline-flex items-center gap-1.5 text-[11px] font-medium tracking-wide text-slate-700">
                    <span className={`w-1.5 h-1.5 rounded-full ${isWarn ? 'bg-amber-400' : 'bg-red-500'}`} />
                    {c.severity}
                  </span>
                  <span
                    className={`text-[11px] font-semibold tracking-wide px-2 py-0.5 rounded-md border ${
                      isWarn
                        ? 'bg-amber-50 text-amber-800 border-amber-200'
                        : 'bg-red-50 text-red-800 border-red-200'
                    }`}
                  >
                    {categoryLabel(type, c.severity)}
                  </span>
                  {missingBadges.map((b) => (
                    <span
                      key={b}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded-md bg-amber-50 text-amber-900 border border-amber-300"
                    >
                      <Info className="w-3 h-3 text-amber-600" />
                      {t(b)}
                    </span>
                  ))}
                  {affected.map((s) => (
                    <span
                      key={s.id}
                      className="text-[11px] font-mono font-medium px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 border border-slate-200"
                    >
                      G{s.study_day} • {fmtDateWeekday(s.planned_start)}
                    </span>
                  ))}
                  {!affected.length && c.planned_start && (
                    <span className="text-[11px] font-mono font-medium px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 border border-slate-200">
                      {fmtDateWeekday(c.planned_start)}
                    </span>
                  )}
                </div>

                <div>
                  <p className="text-sm font-semibold text-slate-900 leading-snug">{c.title}</p>
                  <p className="text-xs text-slate-600 leading-relaxed mt-1">{c.description}</p>
                </div>

                {missingTags.length > 0 && (
                  <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 space-y-1">
                    {missingTags.map((tag) => (
                      <p key={tag} className="text-xs font-medium text-amber-900 flex items-center gap-1.5">
                        <span className="w-1.5 h-1.5 rounded-full bg-amber-500 shrink-0" />
                        <span>{t(tag)}</span>
                      </p>
                    ))}
                  </div>
                )}

                {(showNavigationLinks || isMissingInfo) && (c.study_code || (c.study_id && canOpenPlanning)) && (
                  <div className="flex flex-wrap items-center gap-2 pt-0.5">
                    {c.study_code && (
                      <button
                        type="button"
                        onClick={() => navigate('/samples', { state: { highlightStudyCode: c.study_code } })}
                        className="inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 transition"
                      >
                        <FileUp className="w-3.5 h-3.5 text-slate-500" />
                        <span>
                          {canEditSamples
                            ? t(
                                'Numune & Çalışma Takip’te Düzenle / PDF Yükle',
                                'Edit / Upload PDF in Sample & Study Tracking'
                              )
                            : t('Numune & Çalışma Takip’te Görüntüle', 'View in Sample & Study Tracking')}
                        </span>
                      </button>
                    )}
                    {c.study_id && canOpenPlanning && (
                      <button
                        type="button"
                        onClick={() => navigate('/planning', { state: { selectedStudyId: c.study_id } })}
                        className="inline-flex items-center gap-1.5 text-xs font-semibold px-2.5 py-1 rounded border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 transition"
                      >
                        <ExternalLink className="w-3.5 h-3.5 text-slate-500" />
                        <span>{t('Planlama & Takvimde Aç', 'Open in Planning & Calendar')}</span>
                      </button>
                    )}
                  </div>
                )}

                {!showActions && canDraftPlan && onTryCleanDate && (
                  <div className="pt-1 flex flex-wrap items-center gap-2">
                    {suggestedCleanDate && (
                      <button
                        type="button"
                        onClick={() => onTryCleanDate(suggestedCleanDate)}
                        className="inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded-md bg-slate-900 text-white hover:bg-slate-800 transition"
                      >
                        <CalendarClock className="w-3.5 h-3.5" />
                        <span>
                          {t(
                            `Temiz Tarihi Formda Dene (${suggestedCleanDate})`,
                            `Try Clean Date in Form (${suggestedCleanDate})`
                          )}
                        </span>
                      </button>
                    )}
                    <span className="text-[11px] text-slate-500">
                      {t(
                        'Tek tık hafta sonu/çakışma onayı Tesis Yöneticisi (TY) yetkisindedir.',
                        'One-click weekend/conflict approval requires Test Facility Manager (TFM) permission.'
                      )}
                    </span>
                  </div>
                )}

                {showActions && (
                  <div className="pt-1">
                    <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                      Tek tık çözüm seçenekleri
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                      {resolutions.map((res, idx) => {
                        const ActionIcon = actionIconFor(res.action);
                        const key = `${c.id}-${res.action}`;
                        const isBusy = busyKey === key;
                        const primary = idx === 0;
                        const tone = primary
                          ? res.style === 'emerald'
                            ? 'bg-slate-900 hover:bg-slate-800 text-white border-slate-900'
                            : 'bg-slate-900 hover:bg-slate-800 text-white border-slate-900'
                          : 'bg-white hover:bg-slate-50 text-slate-700 border-slate-300';

                        return (
                          <button
                            key={res.action}
                            type="button"
                            disabled={Boolean(busyKey)}
                            onClick={() => handleAction(c.id, res)}
                            title={res.description}
                            className={`inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1.5 rounded border transition disabled:opacity-50 ${tone}`}
                          >
                            {isBusy ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <ActionIcon className="w-3.5 h-3.5" />
                            )}
                            <span>{res.label}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
