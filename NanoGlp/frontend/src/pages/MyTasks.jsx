import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ClipboardList,
  Clock,
  Lock,
  CheckCircle2,
  Play,
  Calendar,
  RefreshCw,
  AlertTriangle,
  FlaskConical,
  Save,
} from 'lucide-react';
import {
  getMyTasks,
  updateStepStatus,
  extractError,
} from '../services/api';
import FormManualEntrySheet from '../components/FormManualEntrySheet';
import { useAuth } from '../state/AuthContext';
import { usePreferences } from '../state/PreferencesContext';
import { fmtDateTime, fmtTime, fmtMinutes, todayISO, ROLE_LABEL } from '../utils/format';

const STATUS_BADGE = {
  PENDING: { label: 'Bekliyor', cls: 'bg-slate-100 text-slate-700 border-slate-200' },
  IN_PROGRESS: { label: 'Devam Ediyor', cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  COMPLETED: { label: 'Tamamlandı', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  DELAYED: { label: 'Gecikti', cls: 'bg-red-50 text-red-700 border-red-200' },
};

// Missing/unknown study statuses are previews too: only explicit approval permits execution.
function canExecuteTask(task) {
  return task?.study_status === 'APPROVED' || task?.study_status === 'IN_PROGRESS';
}

function executionRestriction(task) {
  return task.study_status === 'DRAFT'
    ? 'Plan onayı bekleniyor'
    : 'Çalışma durumu görev yürütmeye uygun değil';
}

function toLocalInputValue(isoStr) {
  if (!isoStr) return '';
  return String(isoStr).slice(0, 16);
}

export default function MyTasks() {
  const { user, isReadOnly } = useAuth();
  const { t, tr, lang, formatStatusBadge } = usePreferences();
  const [targetDate, setTargetDate] = useState(todayISO());
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [updatingId, setUpdatingId] = useState(null);
  const [error, setError] = useState(null);
  const [refInputs, setRefInputs] = useState({});
  const [startInputs, setStartInputs] = useState({});
  const [endInputs, setEndInputs] = useState({});
  const [preserveMissingInputs, setPreserveMissingInputs] = useState({});
  const [latePanelOpen, setLatePanelOpen] = useState({});
  const [taskGuidance, setTaskGuidance] = useState({});
  const [noteInputs, setNoteInputs] = useState({});
  const [savedNoticeId, setSavedNoticeId] = useState(null);
  const [activeEntrySheet, setActiveEntrySheet] = useState(null); // { task, formInstance }

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await getMyTasks(targetDate);
      const payload = res.data;
      setData(payload);
      const all = payload?.all_assigned_tasks || [];
      setRefInputs((prev) => {
        const next = { ...prev };
        for (const step of all) {
          next[step.id] = step.actual_reference_time
            ? toLocalInputValue(step.actual_reference_time)
            : '';
        }
        return next;
      });
      setStartInputs((prev) => {
        const next = { ...prev };
        for (const step of all) {
          next[step.id] = step.actual_start
            ? toLocalInputValue(step.actual_start)
            : '';
        }
        return next;
      });
      setEndInputs((prev) => {
        const next = { ...prev };
        for (const step of all) {
          next[step.id] = step.actual_end
            ? toLocalInputValue(step.actual_end)
            : '';
        }
        return next;
      });
      setNoteInputs((prev) => {
        const next = { ...prev };
        for (const step of all) {
          if (step.deviation_notes != null) {
            next[step.id] = step.deviation_notes;
          }
        }
        return next;
      });
    } catch (err) {
      setError(extractError(err, 'Görev listesi alınamadı.'));
    } finally {
      setLoading(false);
    }
  }, [targetDate]);

  useEffect(() => {
    load();
  }, [load]);

  const handleStatusChange = async (taskOrId, nextStatus) => {
    if (isReadOnly) return;
    const taskObj =
      typeof taskOrId === 'object' && taskOrId !== null
        ? taskOrId
        : (data?.all_assigned_tasks || []).find((x) => x.id === taskOrId) || { id: taskOrId };
    if (!canExecuteTask(taskObj)) return;
    const stepId = taskObj.id;
    const startVal = (startInputs[stepId] || '').trim();
    const endVal = (endInputs[stepId] || '').trim();
    const refVal = (refInputs[stepId] || '').trim();
    const preserveMissing = Boolean(preserveMissingInputs[stepId]);

    setUpdatingId(stepId);
    setError(null);
    setTaskGuidance((prev) => ({ ...prev, [stepId]: null }));
    try {
      const body = { status: nextStatus };
      if (startVal) {
        body.actual_start = startVal.length === 16 ? `${startVal}:00` : startVal;
      }
      if (nextStatus === 'COMPLETED' && endVal) {
        body.actual_end = endVal.length === 16 ? `${endVal}:00` : endVal;
      }
      if (preserveMissing) {
        body.preserve_missing_actuals = true;
        if (!startVal) body.actual_start_unknown = true;
        if (nextStatus === 'COMPLETED' && !endVal) body.actual_end_unknown = true;
      }
      if (
        nextStatus === 'COMPLETED' &&
        refVal &&
        refVal !== toLocalInputValue(taskObj.actual_reference_time)
      ) {
        body.actual_reference_time = refVal.length === 16 ? `${refVal}:00` : refVal;
      }
      const noteVal = (noteInputs[stepId] || '').trim();
      if (noteVal) {
        body.deviation_notes = noteVal;
      }
      await updateStepStatus(stepId, body);
      setSavedNoticeId(stepId);
      await load();
    } catch (err) {
      const msg = extractError(err, 'Görev durumu güncellenemedi.');
      if (err?.response?.status === 422 && !startVal && !preserveMissing) {
        setLatePanelOpen((prev) => ({ ...prev, [stepId]: true }));
        setTaskGuidance((prev) => ({
          ...prev,
          [stepId]:
            nextStatus === 'IN_PROGRESS'
              ? 'Kaydedilen referans saati mevcut saatten önce olduğu için görev geçmişte başlamıştır. Lütfen Gerçekleşen Başlangıç saatini girin veya saat bilinmiyorsa "Gerçek başlangıç/bitiş saati bilinmiyor (eksik bilgi olarak koru)" seçeneğini işaretleyip tekrar Başlat butonuna tıklayın.'
              : 'Geçmişte gerçekleşen veya henüz başlatılmamış görevi tamamlamak için lütfen Gerçekleşen Başlangıç / Bitiş saatlerini girin veya saatler bilinmiyorsa "Gerçek başlangıç/bitiş saati bilinmiyor (eksik bilgi olarak koru)" seçeneğini işaretleyip tekrar Tamamla butonuna tıklayın.',
        }));
      } else {
        setError(msg);
      }
    } finally {
      setUpdatingId(null);
    }
  };

  const handleSaveReferenceTime = async (task) => {
    if (isReadOnly || !canExecuteTask(task)) return;
    const stepId = task.id;
    const refVal = (refInputs[stepId] || '').trim();
    if (!refVal) {
      setError('Lütfen geçerli bir biyolojik referans / gözlem saati girin.');
      return;
    }
    setUpdatingId(stepId);
    setError(null);
    try {
      const refIso = refVal.length === 16 ? `${refVal}:00` : refVal;
      const body = {
        actual_reference_time: refIso,
      };
      const noteVal = (noteInputs[stepId] || '').trim();
      if (noteVal) {
        body.deviation_notes = noteVal;
      }
      await updateStepStatus(stepId, body);
      setSavedNoticeId(stepId);
      await load();
    } catch (err) {
      setError(extractError(err, 'Biyolojik referans saati kaydedilemedi.'));
    } finally {
      setUpdatingId(null);
    }
  };

  const todaysTasks = data?.todays_tasks || [];
  const allAssignedTasks = data?.all_assigned_tasks || [];
  const todayExpectedManual = data?.today_expected_manual_entries || [];
  const overdueManual = data?.overdue_manual_entries || [];
  const workload = data?.today_workload || { total_minutes: 0, limit_minutes: 540, exceeds_limit: false };

  const renderManualDataPanel = (task) => {
    const rds = task.raw_data_summary;
    if (!rds || !rds.has_expected_entries) return null;
    const instances = rds.form_instances || [];
    if (instances.length === 0) return null;

    const pillClsMap = {
      Planlandı: 'bg-[#F9FAFB] text-[#475467] border-[#EAECF0]',
      'Giriş Bekliyor': 'bg-[#EFF8FF] text-[#175CD3] border-[#B2DDFF]',
      Gecikti: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA]',
      'Tarama Bekliyor': 'bg-[#F9FAFB] text-[#344054] border-[#D0D5DD]',
      'İnceleme Bekliyor': 'bg-[#F9F5FF] text-[#6941C6] border-[#D6BBFB]',
      'Düzeltmeye İade Edildi': 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA]',
      Doğrulandı: 'bg-[#ECFDF3] text-[#027A48] border-[#ABEFC6]',
    };

    return (
      <div className="mt-2.5 space-y-2">
        {instances.map((inst) => {
          const isActive =
            activeEntrySheet &&
            activeEntrySheet.task.id === task.id &&
            activeEntrySheet.formInstance.form_code === inst.form_code &&
            activeEntrySheet.formInstance.page_key === inst.page_key;
          const pillCls = pillClsMap[inst.ui_status] || pillClsMap['Giriş Bekliyor'];
          return (
            <div key={`${inst.form_code}-${inst.page_key}`} className="space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#EAECF0] bg-[#F9FAFB] px-3.5 py-2.5 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-[#101828]">{inst.form_title}</span>
                  <span className="text-[#475467]">· {inst.page_label}</span>
                  <span className="rounded bg-white border border-[#EAECF0] px-2 py-0.5 text-[11px] font-medium text-[#344054]">
                    {inst.completed_count} / {inst.expected_count} beklenen kayıt
                  </span>
                  <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${pillCls}`}>
                    {inst.ui_status}
                  </span>
                </div>
                {!isReadOnly && (
                  <button
                    type="button"
                    data-testid={`open-veri-gir-${task.id}-${inst.form_code}`}
                    disabled={!canExecuteTask(task) || !inst.can_enter_today}
                    onClick={() =>
                      setActiveEntrySheet(isActive ? null : { task, formInstance: inst })
                    }
                    className="rounded-lg bg-[#7F56D9] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-45"
                  >
                    {isActive ? 'Kapat' : 'Veri Gir'}
                  </button>
                )}
              </div>

              {isActive && (
                <FormManualEntrySheet
                  studyId={task.study_id}
                  studyCode={task.study_code}
                  formCode={inst.form_code}
                  formTitle={inst.form_title}
                  pageKey={inst.page_key}
                  pageLabel={inst.page_label}
                  stepId={task.id}
                  plannedDate={inst.planned_date}
                  slots={inst.slots}
                  onSaved={() => {
                    load();
                  }}
                  onClose={() => setActiveEntrySheet(null)}
                />
              )}
            </div>
          );
        })}
      </div>
    );
  };
  const limit = workload.limit_minutes || 540;
  const barPct = Math.min((workload.total_minutes / limit) * 100, 100);

  // Atanmış görevlerin bulunduğu benzersiz tarihler (hızlı geçiş için)
  const scheduledDates = useMemo(() => {
    const set = new Set(allAssignedTasks.map((t) => t.planned_start.slice(0, 10)));
    return Array.from(set).sort();
  }, [allAssignedTasks]);

  const lockedCount = allAssignedTasks.filter((t) => t.is_biological_fixed_time).length;

  const renderActualTimesPanel = (task) => {
    if (isReadOnly) return null;
    const isVisible =
      Boolean(latePanelOpen[task.id]) ||
      Boolean(taskGuidance[task.id]) ||
      Boolean(task.actual_reference_time && !task.actual_start && task.status !== 'COMPLETED');
    if (!isVisible) return null;

    return (
      <div
        data-testid={`actual-times-panel-${task.id}`}
        className="mt-2.5 p-3 rounded-md bg-amber-50/60 border border-amber-200 space-y-2 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-semibold text-slate-800">
            Geç Gerçekleşme / Gerçekleşen Başlangıç & Bitiş Saatleri
          </span>
          <span className="text-[11px] text-slate-500">
            Planlanan: <strong className="font-mono text-slate-700">{fmtDateTime(task.planned_start)} – {fmtTime(task.planned_end)}</strong>
          </span>
        </div>

        {taskGuidance[task.id] && (
          <p
            data-testid={`task-guidance-${task.id}`}
            className="text-xs font-medium text-amber-900 bg-amber-100/80 px-2.5 py-1.5 rounded border border-amber-300"
          >
            {taskGuidance[task.id]}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <label className="text-[11px] font-medium text-slate-700">
            Gerçekleşen Başlangıç:
            <input
              type="datetime-local"
              data-testid={`actual-start-input-${task.id}`}
              disabled={!canExecuteTask(task)}
              value={startInputs[task.id] || ''}
              onChange={(e) =>
                setStartInputs((prev) => ({
                  ...prev,
                  [task.id]: e.target.value,
                }))
              }
              className="ml-1.5 border border-slate-300 rounded px-2 py-1 text-xs font-mono bg-white"
            />
          </label>

          <label className="text-[11px] font-medium text-slate-700">
            Gerçekleşen Bitiş:
            <input
              type="datetime-local"
              data-testid={`actual-end-input-${task.id}`}
              disabled={!canExecuteTask(task)}
              value={endInputs[task.id] || ''}
              onChange={(e) =>
                setEndInputs((prev) => ({
                  ...prev,
                  [task.id]: e.target.value,
                }))
              }
              className="ml-1.5 border border-slate-300 rounded px-2 py-1 text-xs font-mono bg-white"
            />
          </label>

          <label className="inline-flex items-center gap-1.5 text-[11px] font-medium text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              data-testid={`preserve-missing-actuals-${task.id}`}
              disabled={!canExecuteTask(task)}
              checked={Boolean(preserveMissingInputs[task.id])}
              onChange={(e) =>
                setPreserveMissingInputs((prev) => ({
                  ...prev,
                  [task.id]: e.target.checked,
                }))
              }
              className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
            />
            Gerçek başlangıç/bitiş saati bilinmiyor (eksik bilgi olarak koru)
          </label>
        </div>
      </div>
    );
  };

  const renderReferenceTimePanel = (task) => {
    if (!task.requires_reference_time) return null;
    const busy = updatingId === task.id;
    const devMin = task.deviation_minutes ?? task.reference_deviation_minutes ?? 0;
    const exceedsTol = Boolean(task.exceeds_biological_tolerance);
    const roleLabel =
      task.reference_time_label ||
      (task.reference_time_role === 'SOURCE'
        ? 'Uygulama / Enjeksiyon Referans Saati'
        : 'Gerçekleşen Gözlem / Ölçüm Saati');

    return (
      <div
        data-testid={`ref-time-panel-${task.id}`}
        className="mt-2.5 p-3 rounded-md bg-slate-50 border border-slate-200 space-y-2 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-slate-800">{roleLabel}</span>
            {task.planned_reference_time && (
              <span className="text-slate-500" data-testid={`planned-ref-time-${task.id}`}>
                Planlanan: <strong className="font-mono text-slate-700">{fmtDateTime(task.planned_reference_time)}</strong>
              </span>
            )}
            {task.expected_reference_time && task.expected_reference_time !== task.planned_reference_time && (
              <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 font-medium" data-testid={`expected-ref-time-${task.id}`}>
                Beklenen Referans: {fmtDateTime(task.expected_reference_time)}
              </span>
            )}
            {task.expected_start && task.expected_start !== task.planned_start && (
              <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200 font-medium" data-testid={`expected-window-${task.id}`}>
                Beklenen Pencere: {fmtDateTime(task.expected_start)} – {fmtTime(task.expected_end)}
              </span>
            )}
          </div>

          {task.actual_reference_time ? (
            <div className="flex flex-wrap items-center gap-1.5" data-testid={`recorded-ref-time-${task.id}`}>
              <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-800 border border-emerald-200 font-mono font-semibold">
                Kaydedilen: {fmtDateTime(task.actual_reference_time)}
              </span>
              <span
                data-testid={`ref-deviation-badge-${task.id}`}
                className={`px-2 py-0.5 rounded font-semibold border ${
                  exceedsTol
                    ? 'bg-red-50 text-red-700 border-red-200'
                    : devMin !== 0
                    ? 'bg-amber-50 text-amber-800 border-amber-200'
                    : 'bg-blue-50 text-blue-700 border-blue-200'
                }`}
              >
                Sapma: {devMin > 0 ? `+${devMin}` : devMin} dk{' '}
                {exceedsTol ? '(Tolerans Aşımı!)' : `(±${task.biological_tolerance_minutes} dk içinde)`}
              </span>
            </div>
          ) : (
            <span className="text-amber-700 font-medium">
              Henüz gerçekleşen biyolojik referans / gözlem saati girilmedi
            </span>
          )}
        </div>

        {task.deviation_notes && (
          <p className="text-[11px] text-slate-600">
            <strong>Sapma / GLP Notu:</strong> {task.deviation_notes}
          </p>
        )}

        {task.revision_suggestion && (
          <p className="text-[11px] text-amber-800 bg-amber-50/70 px-2 py-1 rounded border border-amber-200">
            {task.revision_suggestion}
          </p>
        )}

        {!isReadOnly && (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <label className="text-[11px] font-medium text-slate-600">
              Gerçekleşen Saat:
              <input
                type="datetime-local"
                data-testid={`ref-time-input-${task.id}`}
                disabled={!canExecuteTask(task)}
                value={refInputs[task.id] || ''}
                onChange={(e) =>
                  setRefInputs((prev) => ({
                    ...prev,
                    [task.id]: e.target.value,
                  }))
                }
                className="ml-1.5 border border-slate-300 rounded px-2 py-1 text-xs font-mono bg-white"
              />
            </label>
            <input
              type="text"
              data-testid={`deviation-note-input-${task.id}`}
              disabled={!canExecuteTask(task)}
              placeholder="Sapma / GLP açıklama notu (opsiyonel)"
              value={noteInputs[task.id] || ''}
              onChange={(e) =>
                setNoteInputs((prev) => ({
                  ...prev,
                  [task.id]: e.target.value,
                }))
              }
              className="border border-slate-300 rounded px-2.5 py-1 text-xs bg-white min-w-[220px] flex-1"
            />
            <button
              type="button"
              disabled={busy || !canExecuteTask(task)}
              data-testid={`save-ref-time-btn-${task.id}`}
              onClick={() => handleSaveReferenceTime(task)}
              className="inline-flex items-center gap-1 text-xs font-semibold px-3 py-1.5 rounded bg-blue-600 hover:bg-blue-700 text-white disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" /> Referans Saatini Kaydet
            </button>
            {savedNoticeId === task.id && (
              <span className="text-[11px] font-semibold text-emerald-700">✓ Kaydedildi</span>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-xl font-semibold text-slate-900">Bugünkü Görevlerim</h2>
            <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-blue-50 text-blue-800 border border-blue-200">
              {user?.full_name} · {String(ROLE_LABEL[user?.role] || user?.role || '').replace(/\s*\([^)]*\)\s*$/, '')}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={targetDate}
            onChange={(e) => setTargetDate(e.target.value)}
            className="border border-slate-300 rounded-md px-3 py-2 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-blue-600"
          />
          <button
            type="button"
            onClick={() => setTargetDate(todayISO())}
            className="text-xs font-medium text-slate-700 border border-slate-300 bg-white rounded-md px-3 py-2 hover:bg-slate-50"
          >
            Bugün
          </button>
          <button
            type="button"
            onClick={load}
            className="flex items-center gap-1.5 text-xs font-medium text-slate-600 border border-slate-300 bg-white rounded-md px-3 py-2 hover:bg-slate-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} /> Yenile
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-md bg-red-50 border border-red-200 text-sm text-red-700">{error}</div>
      )}

      {(overdueManual.length > 0 || todayExpectedManual.length > 0) && (
        <div className="rounded-xl border border-[#EAECF0] bg-white p-4 shadow-xs space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#101828]">
              Günlük Beklenen Manuel Ham Veri Girişleri ({targetDate})
            </span>
            <div className="flex items-center gap-2 text-xs">
              <span className="rounded-full border border-[#B2DDFF] bg-[#EFF8FF] px-2.5 py-0.5 font-medium text-[#175CD3]">
                Bugün Beklenen: {todayExpectedManual.length}
              </span>
              {overdueManual.length > 0 && (
                <span className="rounded-full border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-0.5 font-semibold text-[#B42318]">
                  Gecikmiş Giriş: {overdueManual.length}
                </span>
              )}
            </div>
          </div>
          {overdueManual.length > 0 && (
            <p className="text-xs text-[#B42318]">
              Gün sonunda girilmemiş {overdueManual.length} beklenen manuel kayıt gecikmiş olarak işaretlendi. Geç yapılan girişlerde ölçüm tarihi ve sistem kayıt zamanı ayrı saklanır.
            </p>
          )}
        </div>
      )}

      {/* Özet Kartları */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white border border-slate-200 rounded-lg p-5 shadow-xs flex items-start justify-between">
          <div>
            <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">
              Seçilen Gün Görevleri ({targetDate})
            </p>
            <p className="text-2xl font-bold text-slate-900 mt-1">{todaysTasks.length}</p>
            <p className="text-xs text-slate-500 mt-1">
              Toplam {allAssignedTasks.length} atanmış çalışma adımı
            </p>
          </div>
          <div className="text-slate-400">
            <ClipboardList className="w-5 h-5" />
          </div>
        </div>

        <div
          className={`bg-white border rounded-lg p-5 shadow-xs ${
            workload.exceeds_limit ? 'border-red-500 bg-red-50/40' : 'border-slate-200'
          }`}
        >
          <div className="flex items-start justify-between">
            <div>
              <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Günlük İş Yükü (9 Saat Sınırı)</p>
              <p className={`text-2xl font-bold mt-1 ${workload.exceeds_limit ? 'text-red-700' : 'text-slate-900'}`}>
                {fmtMinutes(workload.total_minutes)}{' '}
                <span className="text-xs font-normal text-slate-500">/ {fmtMinutes(limit)}</span>
              </p>
            </div>
            <div className={workload.exceeds_limit ? 'text-red-600' : 'text-slate-400'}>
              <Clock className="w-5 h-5" />
            </div>
          </div>
          <div className="mt-3 h-2 bg-slate-100 rounded-full overflow-hidden">
            <div
              className={`h-full ${workload.exceeds_limit ? 'bg-red-600' : 'bg-blue-600'}`}
              style={{ width: `${barPct}%` }}
            />
          </div>
          {workload.exceeds_limit && (
            <p className="mt-1.5 text-[11px] font-semibold text-red-700 flex items-center gap-1">
              <AlertTriangle className="w-3.5 h-3.5" /> 9 saatlik GLP üst sınırı aşıldı!
            </p>
          )}
        </div>

        <div className="bg-white border border-slate-200 rounded-lg p-5 shadow-xs flex items-start justify-between">
          <div>
            <p className="text-xs font-medium text-slate-500 uppercase tracking-wider">Biyolojik Kilitli Adımlar</p>
            <p className="text-2xl font-bold text-blue-800 mt-1">{lockedCount}</p>
            <p className="text-xs text-slate-500 mt-1">Tolerans dışına çıkılamaz, saat kaydırılamaz</p>
          </div>
          <div className="text-slate-400">
            <Lock className="w-5 h-5" />
          </div>
        </div>
      </div>

      {/* Hızlı Tarih Geçiş Çubuğu (görev olan günler) */}
      {scheduledDates.length > 0 && (
        <div className="bg-white border border-slate-200 rounded-lg px-4 py-3 flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-500 font-medium flex items-center gap-1.5 mr-1">
            <Calendar className="w-3.5 h-3.5 text-slate-500" />
            Görev bulunan tarihler:
          </span>
          {scheduledDates.map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setTargetDate(d)}
              className={`px-2.5 py-1 rounded font-mono transition ${
                d === targetDate
                  ? 'bg-slate-900 text-white font-semibold'
                  : 'bg-slate-100 hover:bg-slate-200 text-slate-700'
              }`}
            >
              {d}
            </button>
          ))}
        </div>
      )}

      {/* Seçilen Günün Görevleri */}
      <section className="bg-white border border-slate-200 rounded-lg shadow-xs">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ClipboardList className="w-4 h-4 text-slate-500" />
            <h3 className="text-sm font-semibold text-slate-800">
              {targetDate === todayISO() ? 'Bugünkü Görev Programım' : `${targetDate} Tarihli Görev Programım`}
            </h3>
          </div>
          <span className="text-xs text-slate-500">{todaysTasks.length} görev</span>
        </div>

        {todaysTasks.length === 0 ? (
          <div className="p-8 text-center space-y-2">
            <p className="text-sm text-slate-500">
              {loading ? 'Görevler yükleniyor…' : `${targetDate} tarihinde şahsınıza atanmış görev bulunmuyor.`}
            </p>
            {!loading && scheduledDates.length > 0 && (
              <p className="text-xs text-blue-700">
                Yukarıdaki tarih kısayollarından veya aşağıdaki tüm görevler tablosundan planlı günlerinize geçebilirsiniz.
              </p>
            )}
          </div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {todaysTasks.map((task) => {
              const badge = STATUS_BADGE[task.status] || STATUS_BADGE.PENDING;
              const busy = updatingId === task.id;
              return (
                <li key={task.id} className="px-5 py-4 hover:bg-slate-50">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-bold px-2 py-0.5 rounded bg-blue-50 text-blue-800 border border-blue-200">
                          {task.study_code}
                        </span>
                        <span className="font-mono text-xs px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                          Gün {task.study_day}
                        </span>
                        {task.study_status === 'DRAFT' && (
                          <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200">
                            TASLAK PLAN
                          </span>
                        )}
                        {task.is_biological_fixed_time && (
                          <span className="inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-800 border border-indigo-200">
                            <Lock className="w-3 h-3" /> Biyolojik Kilitli (±{task.biological_tolerance_minutes} dk)
                          </span>
                        )}
                        <span
                          data-testid={`task-status-badge-${task.id}`}
                          className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${badge.cls}`}
                        >
                          {badge.label}
                        </span>
                      </div>
                      <p className="text-sm font-semibold text-slate-900">{task.step_name}</p>
                      <p className="text-xs text-slate-500">
                        Planlanan Saat: <strong className="text-slate-700">{fmtTime(task.planned_start)} – {fmtTime(task.planned_end)}</strong>
                        {(task.actual_start || task.actual_end) && (
                          <span data-testid={`task-actual-window-${task.id}`} className="ml-2 text-emerald-700 font-mono">
                            · Gerçekleşen: {task.actual_start ? fmtDateTime(task.actual_start) : '—'} – {task.actual_end ? fmtDateTime(task.actual_end) : '—'}
                          </span>
                        )}
                        {' · '}Süre: {fmtMinutes(task.duration_minutes)}
                        {' · '}Görevliler: {task.assignee_names?.join(', ')}
                      </p>
                    </div>

                    {!isReadOnly && (
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          disabled={busy || !canExecuteTask(task)}
                          data-testid={`toggle-actual-times-btn-${task.id}`}
                          onClick={() =>
                            setLatePanelOpen((prev) => ({
                              ...prev,
                              [task.id]: !prev[task.id],
                            }))
                          }
                          className="inline-flex items-center gap-1 text-xs font-medium px-2.5 py-1.5 rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 disabled:opacity-50"
                        >
                          <Clock className="w-3.5 h-3.5" /> Geç Kayıt / Saat Gir
                        </button>
                        {task.status === 'PENDING' && (
                          <button
                            type="button"
                            disabled={busy || !canExecuteTask(task)}
                            data-testid={`start-task-btn-${task.id}`}
                            onClick={() => handleStatusChange(task, 'IN_PROGRESS')}
                            className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-md bg-slate-900 hover:bg-slate-800 text-white disabled:opacity-50"
                          >
                            <Play className="w-3.5 h-3.5" /> Başlat
                          </button>
                        )}
                        {task.status !== 'COMPLETED' && (
                          <button
                            type="button"
                            disabled={busy || !canExecuteTask(task)}
                            data-testid={`complete-task-btn-${task.id}`}
                            onClick={() => handleStatusChange(task, 'COMPLETED')}
                            className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white disabled:opacity-50"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" /> Tamamla
                          </button>
                        )}
                      </div>
                    )}
                  </div>
                  {!canExecuteTask(task) && (
                    <p className="mt-2 text-xs text-amber-800">{executionRestriction(task)}</p>
                  )}
                  {renderActualTimesPanel(task)}
                  {renderReferenceTimePanel(task)}
                  {renderManualDataPanel(task)}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {/* Atanmış Tüm Çalışma Adımları */}
      <section className="bg-white border border-slate-200 rounded-lg shadow-xs">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FlaskConical className="w-4 h-4 text-slate-500" />
            <h3 className="text-sm font-semibold text-slate-800">Atandığım Tüm Çalışma Adımları (Takvim Özeti)</h3>
          </div>
          <span className="text-xs text-slate-500">{allAssignedTasks.length} adım</span>
        </div>

        {allAssignedTasks.length === 0 ? (
          <p className="p-8 text-center text-sm text-slate-400">
            Şu anda üzerinize atanmış aktif bir GLP çalışma adımı bulunmuyor.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="text-left px-5 py-3 font-semibold">Tarih / Saat</th>
                  <th className="text-left px-5 py-3 font-semibold">Çalışma</th>
                  <th className="text-left px-5 py-3 font-semibold">Gün / Adım</th>
                  <th className="text-left px-5 py-3 font-semibold">Süre & Kilit</th>
                  <th className="text-left px-5 py-3 font-semibold">Durum</th>
                  {!isReadOnly && <th className="text-right px-5 py-3 font-semibold">İşlem</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {allAssignedTasks.map((t) => {
                  const badge = STATUS_BADGE[t.status] || STATUS_BADGE.PENDING;
                  const busy = updatingId === t.id;
                  const stepDate = t.planned_start.slice(0, 10);
                  const devMin = t.deviation_minutes ?? t.reference_deviation_minutes ?? 0;
                  return (
                    <tr key={t.id} className="hover:bg-slate-50">
                      <td className="px-5 py-3 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => setTargetDate(stepDate)}
                          className="text-left font-medium text-blue-700 hover:underline"
                        >
                          {fmtDateTime(t.planned_start)}
                        </button>
                        {t.actual_reference_time && (
                          <div className="text-[11px] font-mono text-emerald-700 mt-0.5">
                            Ref: {fmtDateTime(t.actual_reference_time)} ({devMin > 0 ? `+${devMin}` : devMin} dk)
                          </div>
                        )}
                      </td>
                      <td className="px-5 py-3 font-mono text-xs text-slate-700">
                        {t.study_code}
                        {!canExecuteTask(t) && (
                          <p className="mt-1 font-sans text-xs text-amber-800">{executionRestriction(t)}</p>
                        )}
                        {t.study_status === 'DRAFT' && (
                          <span className="ml-1.5 font-sans text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-800 border border-amber-200">
                            TASLAK
                          </span>
                        )}
                      </td>
                      <td className="px-5 py-3 text-slate-800">
                        <span className="font-mono text-[10px] px-1.5 py-0.5 mr-1.5 rounded bg-slate-100 text-slate-600">
                          G{t.study_day}
                        </span>
                        {t.step_name}
                      </td>
                      <td className="px-5 py-3 text-xs text-slate-600 whitespace-nowrap">
                        {fmtMinutes(t.duration_minutes)}
                        {t.is_biological_fixed_time && (
                          <span className="ml-2 inline-flex items-center gap-1 text-blue-700 font-medium">
                            <Lock className="w-3 h-3" /> ±{t.biological_tolerance_minutes} dk
                          </span>
                        )}
                      </td>
                      <td className="px-5 py-3">
                        <span className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${badge.cls}`}>
                          {badge.label}
                        </span>
                      </td>
                      {!isReadOnly && (
                        <td className="px-5 py-3 text-right whitespace-nowrap">
                          {t.status !== 'COMPLETED' ? (
                            <button
                              type="button"
                              disabled={busy || !canExecuteTask(t)}
                              onClick={() =>
                                handleStatusChange(t, t.status === 'PENDING' ? 'IN_PROGRESS' : 'COMPLETED')
                              }
                              className="text-xs font-medium text-blue-700 hover:text-blue-900 disabled:opacity-40"
                            >
                              {t.status === 'PENDING' ? 'Başlat' : 'Tamamla'}
                            </button>
                          ) : (
                            <span className="text-xs text-emerald-600 font-medium">✓ Tamamlandı</span>
                          )}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
