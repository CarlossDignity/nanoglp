import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Calendar,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  FileDown,
  FileText,
  FlaskConical,
  Loader2,
  Lock,
  Send,
  ShieldCheck,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react';
import * as api from '../services/api';

const ACCEPT_DOCS = '.pdf,.png,.jpg,.jpeg,.webp';
const inputCls =
  'w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:outline-none focus:ring-1 focus:ring-blue-600 disabled:bg-slate-100 disabled:text-slate-500';
const btnCls =
  'inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40';
const primaryCls =
  'inline-flex items-center gap-1.5 rounded bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-40';
const greenCls =
  'inline-flex items-center gap-1.5 rounded bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-40';
const dangerCls =
  'inline-flex items-center gap-1.5 rounded border border-red-300 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-800 hover:bg-red-100 disabled:opacity-40';

function fmtDate(val) {
  if (!val) return '—';
  const s = String(val).slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s.split('-').reverse().join('.');
  return s;
}

function todayIsoLocal() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export default function LabOpsWorkflow({
  sample,
  t = (s) => s,
  client = api,
  onSampleRefresh,
  onOpenChildTest,
  onOpenPlanning,
  onDownloadStudyPlan,
  studyDirectors = [],
  canAssignStudyDirector = false,
  onAssignStudyDirector,
  onStateChange,
  onLegacyWorkflowAction,
}) {
  const [state, setState] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [expanded, setExpanded] = useState({});
  const [preview, setPreview] = useState(null);

  // Step 11 (TRM) form
  const [s11Form, setS11Form] = useState({});
  // Step 12 (Ethics) form
  const [s12Title, setS12Title] = useState('');
  const [s12CommitteeRef, setS12CommitteeRef] = useState('');
  // Step 13 (Animal Order & Delivery — Emine only)
  const [s13Order, setS13Order] = useState({ order_date: todayIsoLocal(), estimated_delivery_days: '14' });
  const [s13Delivery, setS13Delivery] = useState({
    received_date: todayIsoLocal(),
    issue_status: 'NO_ISSUE',
    issue_note: '',
  });
  // Step 14 (Study Director inline assignment)
  const [s14EditingSd, setS14EditingSd] = useState(false);
  const [s14SdVal, setS14SdVal] = useState('');
  // Step 15 (Draft Report — Koray)
  const [s15SendDate, setS15SendDate] = useState(todayIsoLocal());
  const [s15Approve, setS15Approve] = useState({
    approved_date: todayIsoLocal(),
    customer_approver_name: '',
    customer_approval_ref: '',
  });
  // Step 16B (Final Report Dispatch — Koray)
  const [s16SendDate, setS16SendDate] = useState(todayIsoLocal());

  const hydrateForms = (next) => {
    const byKey = Object.fromEntries((next?.steps || []).map((st) => [st.key, st]));
    const d11 = byKey['11']?.data || {};
    setS11Form({
      test_item_code: d11.test_item_code || '',
      received_quantity: d11.received_quantity || '',
      lot_no: d11.lot_no || '',
      manufacture_date: d11.manufacture_date || '',
      expiry_date: d11.expiry_date || '',
      storage_condition: d11.storage_condition || '',
      extraction_polar: d11.extraction_polar ?? false,
      extraction_polar_solvent: d11.extraction_polar_solvent || '',
      extraction_non_polar: d11.extraction_non_polar ?? false,
      extraction_non_polar_solvent: d11.extraction_non_polar_solvent || '',
      sample_note: d11.sample_note || '',
    });
    const serverToday = next?.facility_today || todayIsoLocal();
    const d12 = byKey['12']?.data || {};
    setS12Title(d12.study_title || '');
    setS12CommitteeRef(d12.committee_ref || '');
    const d13 = byKey['13']?.data || {};
    setS13Order({
      order_date: d13.order_date || serverToday,
      estimated_delivery_days: d13.estimated_delivery_days != null ? String(d13.estimated_delivery_days) : '14',
    });
    setS13Delivery({
      received_date: d13.received_date || serverToday,
      issue_status: d13.issue_status || 'NO_ISSUE',
      issue_note: d13.issue_note || '',
    });
    const d15 = byKey['15']?.data || {};
    setS15SendDate(d15.sent_date || serverToday);
    setS15Approve({
      approved_date: d15.customer_approved_date || serverToday,
      customer_approver_name: d15.customer_approver_name || sample?.sponsor_name || '',
      customer_approval_ref: d15.customer_approval_ref || '',
    });
    const d16 = byKey['16']?.data || {};
    setS16SendDate(d16.sent_date || serverToday);
  };

  const loadState = async () => {
    if (typeof client.getSampleLabOps !== 'function') {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const { data } = await client.getSampleLabOps(sample.id);
      setState(data);
      hydrateForms(data);
      onStateChange?.(data);
    } catch (err) {
      setError(client.extractError(err, t('Laboratuvar iş akışı yüklenemedi.')));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setPreview(null);
    setNotice('');
    loadState();
  }, [sample.id]);

  useEffect(() => () => {
    if (preview?.url) URL.revokeObjectURL(preview.url);
  }, [preview]);

  const runAction = async (key, fn, okMsg = '') => {
    setBusyKey(key);
    setError('');
    setNotice('');
    try {
      const res = await fn();
      if (res?.data && Array.isArray(res.data.steps)) {
        setState(res.data);
        hydrateForms(res.data);
        onStateChange?.(res.data);
      } else {
        await loadState();
      }
      if (okMsg) setNotice(okMsg);
      if (onSampleRefresh) await onSampleRefresh();
      return true;
    } catch (err) {
      setError(client.extractError(err, t('İşlem tamamlanamadı.')));
      if (err?.response?.status === 409) {
        await loadState();
      }
      return false;
    } finally {
      setBusyKey('');
    }
  };

  const openFilePreview = async (kind, label, filename) => {
    setBusyKey(`file-${kind}`);
    setError('');
    try {
      const { data: blob } = await client.getLabOpsFile(sample.id, kind);
      const url = URL.createObjectURL(blob);
      const ext = String(filename || '').split('.').pop()?.toLowerCase() || '';
      const mime =
        blob.type ||
        (ext === 'pdf'
          ? 'application/pdf'
          : ['png', 'jpg', 'jpeg', 'webp'].includes(ext)
          ? `image/${ext === 'jpg' ? 'jpeg' : ext}`
          : '');
      setPreview({ label, filename: filename || kind, type: mime, url });
    } catch (err) {
      const msg =
        typeof client.extractBlobError === 'function'
          ? await client.extractBlobError(err, t('Belge açılamadı.'))
          : client.extractError(err, t('Belge açılamadı.'));
      setError(msg);
    } finally {
      setBusyKey('');
    }
  };

  if (loading && !state) {
    return (
      <section className="px-6 py-5" data-testid="lab-ops-workflow">
        <p className="text-xs text-slate-400">{t('Laboratuvar iş akışı yükleniyor…')}</p>
      </section>
    );
  }

  if (!state) {
    return (
      <section className="px-6 py-5" data-testid="lab-ops-workflow">
        {error && (
          <p role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
            {error}
          </p>
        )}
      </section>
    );
  }

  const isBusy = Boolean(busyKey);
  const canManageAnimalOrder = Boolean(state.permissions?.can_manage_animal_order);
  const isSysAdmin = Boolean(state.permissions?.is_sysadmin);

  const renderDocSlot = (stepKey, kind, label, fileObj, canUpload) => {
    const stepObj = (state.steps || []).find((st) => st.key === stepKey);
    const stepDone =
      stepKey === '12'
        ? Boolean(stepObj?.done)
        : stepKey === '13'
        ? Boolean(stepObj?.data?.delivery_done)
        : Boolean(stepObj?.data?.customer_approved);
    const canDeleteDoc =
      typeof client.deleteLabOpsFile === 'function' &&
      Boolean(fileObj) &&
      (isSysAdmin || (!stepDone && canUpload && !state.cancelled));
    return (
      <div
        data-testid={`lab-ops-upload-${kind}`}
        className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-white px-2.5 py-2"
      >
        <div className="min-w-0 flex-1 space-y-0.5">
          <p className="text-xs font-medium text-slate-800">{label}</p>
          {fileObj ? (
            <button
              type="button"
              disabled={isBusy}
              onClick={() => openFilePreview(kind, label, fileObj.filename)}
              className="inline-flex items-center gap-1 rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700 hover:bg-blue-100"
            >
              <Eye className="w-3 h-3" />
              <span className="max-w-[200px] truncate">{fileObj.filename}</span>
            </button>
          ) : (
            <span className="text-[11px] text-slate-400">Henüz yüklenmedi</span>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {canDeleteDoc && (
            <button
              type="button"
              data-testid={`lab-ops-delete-${kind}`}
              disabled={isBusy}
              title={`${label} sil`}
              onClick={() =>
                runAction(
                  `del-${kind}`,
                  () => client.deleteLabOpsFile(sample.id, stepKey, kind, state.revision),
                  `${label} silindi.`,
                )
              }
              className="inline-flex items-center gap-1 rounded border border-red-200 bg-red-50 px-2 py-1.5 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-40"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Sil</span>
            </button>
          )}
          {canUpload && (
            <label className={`${btnCls} cursor-pointer shrink-0`}>
              {busyKey === `up-${kind}` ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <UploadCloud className="w-3.5 h-3.5" />
              )}
              <span>{fileObj ? 'Değiştir' : 'Yükle'}</span>
              <input
                type="file"
                accept={ACCEPT_DOCS}
                aria-label={label}
                disabled={isBusy}
                className="sr-only"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = '';
                  if (!f) return;
                  runAction(
                    `up-${kind}`,
                    () => client.uploadSampleLabOpsFile(sample.id, stepKey, kind, state.revision, f),
                    `${label} yüklendi.`,
                  );
                }}
              />
            </label>
          )}
        </div>
      </div>
    );
  };

  const toggleExpand = (key) => setExpanded((prev) => ({ ...prev, [key]: !prev[key] }));

  return (
    <section className="px-6 py-5 space-y-4" data-testid="lab-ops-workflow">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FlaskConical className="w-4 h-4 text-purple-700" />
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-800">
            {t('Edirne Laboratuvar & Raporlama İş Akışı (11–16)')}
          </h4>
        </div>
        <span className="font-mono text-[11px] text-slate-500">
          {state.completed_steps}/{state.total_steps}
        </span>
      </div>

      {state.is_container_only && state.child_tests?.length > 0 && (
        <div
          data-testid="lab-ops-child-test-picker"
          className="rounded-lg border border-purple-200 bg-purple-50/50 p-3 space-y-2 text-xs"
        >
          <p className="font-semibold text-purple-950">
            Adım 11 (TRM Teknik Kabul) bu ana numunede tek kez yapılır; Adım 12–16 her test için kendi kaydında yürütülür:
          </p>
          <div className="space-y-1.5">
            {state.child_tests.map((ch) => (
              <div
                key={ch.id}
                className="flex items-center justify-between gap-2 rounded border border-purple-200 bg-white px-3 py-1.5"
              >
                <div className="min-w-0">
                  <p className="font-semibold text-slate-900 truncate">
                    {ch.requested_test_label}{' '}
                    <span className="font-mono text-[11px] text-slate-500">({ch.display_study_code})</span>
                  </p>
                  {ch.study_director_name && (
                    <p className="text-[11px] text-slate-500">ÇY: {ch.study_director_name}</p>
                  )}
                </div>
                {onOpenChildTest && (
                  <button
                    type="button"
                    data-testid={`lab-ops-open-child-${ch.id}`}
                    className={btnCls}
                    onClick={() => onOpenChildTest(ch.id)}
                  >
                    Testi Aç →
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {error && (
        <div role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
          {notice}
        </div>
      )}

      <ol className="space-y-2.5">
        {(state.steps || []).map((step) => {
          // Defense-in-depth UI gate: Step 13 NEVER renders unless can_manage_animal_order === true
          if (step.key === '13' && !canManageAnimalOrder) return null;

          const isCurrent = step.state === 'active';
          const isOpen = expanded[step.key] ?? (isCurrent && !step.requires_test_selection);
          const borderCls = step.not_applicable
            ? 'border-slate-200 bg-slate-50/60'
            : step.done
            ? 'border-emerald-200 bg-emerald-50/30'
            : isCurrent
            ? 'border-purple-300 bg-white shadow-xs'
            : 'border-slate-200 bg-slate-50/70';

          return (
            <li
              key={step.key}
              data-testid={`lab-ops-step-${step.key}`}
              data-step-state={step.state}
              className={`rounded-lg border ${borderCls} transition`}
            >
              <button
                type="button"
                onClick={() => toggleExpand(step.key)}
                className="w-full px-3.5 py-2.5 flex items-center justify-between gap-3 text-left"
              >
                <div className="flex items-start gap-2.5 min-w-0">
                  <span
                    className={`mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${
                      step.not_applicable
                        ? 'bg-slate-200 text-slate-500'
                        : step.done
                        ? 'bg-emerald-600 text-white'
                        : step.locked
                        ? 'bg-slate-200 text-slate-500'
                        : 'bg-purple-700 text-white'
                    }`}
                  >
                    {step.done && !step.not_applicable ? (
                      <Check className="w-3 h-3" />
                    ) : step.locked && !step.not_applicable ? (
                      <Lock className="w-2.5 h-2.5" />
                    ) : (
                      step.no
                    )}
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11px] font-bold text-slate-700">{step.no}</span>
                      <span className={`text-xs font-semibold ${step.locked || step.not_applicable ? 'text-slate-500' : 'text-slate-900'}`}>
                        {step.title}
                      </span>
                      {step.not_applicable && (
                        <span className="rounded border border-slate-200 bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                          Uygulanmaz
                        </span>
                      )}
                      {step.key === '15' && !step.payment_completed && !step.done && !step.requires_test_selection && (
                        <span
                          data-testid="lab-ops-payment-locked-badge"
                          className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900"
                        >
                          <Lock className="w-2.5 h-2.5" /> Ödeme Bekleniyor (Adım 10)
                        </span>
                      )}
                      {step.key === '16' && step.data?.status === 'READY_FOR_DISPATCH' && (
                        <span className="rounded border border-blue-200 bg-blue-50 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800">
                          Gönderime Hazır (Koray)
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-500">{step.role_label}</p>
                  </div>
                </div>
                {isOpen ? (
                  <ChevronUp className="w-4 h-4 text-slate-400 shrink-0" />
                ) : (
                  <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />
                )}
              </button>

              {isOpen && (
                <div className="border-t border-slate-200/80 px-3.5 py-3 text-xs space-y-3">
                  {step.not_applicable ? (
                    <p className="text-[11px] text-slate-500">
                      {step.not_applicable_reason || 'Bu test türü için bu adım uygulanmaz.'}
                    </p>
                  ) : step.locked ? (
                    <div className="flex items-center gap-2 rounded border border-slate-200 bg-slate-100/70 px-3 py-2 text-[11px] text-slate-600">
                      <Lock className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                      <span>{step.lock_reason || 'Önceki adım tamamlanmadan bu adıma geçilemez.'}</span>
                    </div>
                  ) : (
                    <>
                      {/* ==================== STEP 11: TRM TECHNICAL ACCEPTANCE ==================== */}
                      {step.key === '11' && (
                        <div className="space-y-3">
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Test Madde Kodu *</span>
                              <input
                                data-testid="lab-ops-step-11-test-item-code"
                                className={`${inputCls} font-mono`}
                                disabled={!step.can_act}
                                placeholder="Örn. TM-2026-045"
                                value={s11Form.test_item_code || ''}
                                onChange={(e) => setS11Form({ ...s11Form, test_item_code: e.target.value })}
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Teslim Alınan Miktar</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s11Form.received_quantity || ''}
                                onChange={(e) => setS11Form({ ...s11Form, received_quantity: e.target.value })}
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Lot / Seri No (TIIS)</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s11Form.lot_no || ''}
                                onChange={(e) => setS11Form({ ...s11Form, lot_no: e.target.value })}
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Son Kullanma Tarihi (TIIS)</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s11Form.expiry_date || ''}
                                onChange={(e) => setS11Form({ ...s11Form, expiry_date: e.target.value })}
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Üretim Tarihi (TIIS)</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s11Form.manufacture_date || ''}
                                onChange={(e) => setS11Form({ ...s11Form, manufacture_date: e.target.value })}
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Saklama Koşulu (TIIS)</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s11Form.storage_condition || ''}
                                onChange={(e) => setS11Form({ ...s11Form, storage_condition: e.target.value })}
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Polar Ekstraksiyon Çözücüsü</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                placeholder="Örn. %0.9 NaCl"
                                value={s11Form.extraction_polar_solvent || ''}
                                onChange={(e) =>
                                  setS11Form({
                                    ...s11Form,
                                    extraction_polar_solvent: e.target.value,
                                    extraction_polar: Boolean(e.target.value.trim()),
                                  })
                                }
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Apolar Ekstraksiyon Çözücüsü</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                placeholder="Örn. Susam Yağı"
                                value={s11Form.extraction_non_polar_solvent || ''}
                                onChange={(e) =>
                                  setS11Form({
                                    ...s11Form,
                                    extraction_non_polar_solvent: e.target.value,
                                    extraction_non_polar: Boolean(e.target.value.trim()),
                                  })
                                }
                              />
                            </label>
                            <label className="block sm:col-span-2">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Numune Kabul Notu</span>
                              <input
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s11Form.sample_note || ''}
                                onChange={(e) => setS11Form({ ...s11Form, sample_note: e.target.value })}
                              />
                            </label>
                          </div>
                          {step.data?.accepted_at && (
                            <p className="text-[11px] text-emerald-800">
                              Kabul edildi · {step.data.accepted_by} · {fmtDate(step.data.accepted_at)}
                            </p>
                          )}
                          {step.can_act && (
                            <div className="flex flex-wrap gap-2">
                              <button
                                type="button"
                                disabled={isBusy}
                                className={btnCls}
                                onClick={() =>
                                  runAction(
                                    's11-draft',
                                    () =>
                                      client.submitSampleLabOpsStep(sample.id, '11', {
                                        revision: state.revision,
                                        ...s11Form,
                                        complete: false,
                                      }),
                                    'TRM teknik kabul bilgileri taslak kaydedildi.',
                                  )
                                }
                              >
                                Taslak Kaydet
                              </button>
                              <button
                                type="button"
                                data-testid="lab-ops-complete-11"
                                disabled={isBusy || !String(s11Form.test_item_code || '').trim()}
                                className={greenCls}
                                onClick={() =>
                                  runAction(
                                    's11-done',
                                    () =>
                                      client.submitSampleLabOpsStep(sample.id, '11', {
                                        revision: state.revision,
                                        ...s11Form,
                                        complete: true,
                                      }),
                                    'Adım 11 tamamlandı — Numune "Kabul edildi" statüsüne alındı.',
                                  )
                                }
                              >
                                TRM Teknik Kabulü Tamamla →
                              </button>
                            </div>
                          )}
                        </div>
                      )}

                      {/* ==================== STEP 12: STUDY TITLE & ETHICS APPROVAL ==================== */}
                      {step.key === '12' && (
                        <div className="space-y-3">
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                            <label className="block sm:col-span-2">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Resmî Çalışma Adı *</span>
                              <input
                                data-testid="lab-ops-step-12-title"
                                className={inputCls}
                                disabled={!step.can_act || step.done}
                                placeholder="Etik kurul belgesinde yer alan çalışma başlığı (en az 5 karakter)"
                                value={s12Title}
                                onChange={(e) => setS12Title(e.target.value)}
                              />
                            </label>
                            <label className="block">
                              <span className="block text-[11px] text-slate-500 mb-0.5">Etik Kurul Karar No (Opsiyonel)</span>
                              <input
                                data-testid="lab-ops-step-12-committee-ref"
                                className={inputCls}
                                disabled={!step.can_act || step.done}
                                placeholder="Örn: 2026/14-03"
                                value={s12CommitteeRef}
                                onChange={(e) => setS12CommitteeRef(e.target.value)}
                              />
                            </label>
                          </div>
                          {renderDocSlot(
                            '12',
                            'ethics_approval_doc',
                            'Islak İmzalı Etik Kurul Onay Belgesi (PDF / Görsel) *',
                            step.data?.file,
                            step.can_act && !step.done,
                          )}
                          {step.data?.completed_at && (
                            <p className="text-[11px] text-emerald-800">
                              Tamamlandı · {step.data.completed_by} · {fmtDate(step.data.completed_at)}
                            </p>
                          )}
                          {step.can_act && !step.done && (
                            <div className="flex flex-wrap gap-2">
                              <button
                                type="button"
                                disabled={isBusy}
                                className={btnCls}
                                onClick={() =>
                                  runAction(
                                    's12-draft',
                                    () =>
                                      client.submitSampleLabOpsStep(sample.id, '12', {
                                        revision: state.revision,
                                        study_title: s12Title,
                                        committee_ref: s12CommitteeRef || undefined,
                                        complete: false,
                                      }),
                                    'Çalışma adı taslak kaydedildi.',
                                  )
                                }
                              >
                                Taslak Kaydet
                              </button>
                              <button
                                type="button"
                                data-testid="lab-ops-complete-12"
                                disabled={isBusy || s12Title.trim().length < 5 || !step.data?.file}
                                className={greenCls}
                                onClick={() =>
                                  runAction(
                                    's12-done',
                                    () =>
                                      client.submitSampleLabOpsStep(sample.id, '12', {
                                        revision: state.revision,
                                        study_title: s12Title,
                                        committee_ref: s12CommitteeRef || undefined,
                                        complete: true,
                                      }),
                                    'Adım 12 (Etik Kurul Onayı) tamamlandı.',
                                  )
                                }
                              >
                                Etik Kurul Onayını Tamamla →
                              </button>
                            </div>
                          )}
                        </div>
                      )}

                      {/* ==================== STEP 13: EMINE-ONLY ANIMAL ORDER & 3+1 DOCS ==================== */}
                      {step.key === '13' && canManageAnimalOrder && (
                        <div className="space-y-3" data-testid="lab-ops-animal-panel">
                          {/* 13A Order */}
                          <div className="rounded border border-slate-200 bg-slate-50/70 p-3 space-y-2.5">
                            <p className="text-xs font-semibold text-slate-800">13A · Hayvan Siparişi</p>
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                              <label className="block">
                                <span className="block text-[11px] text-slate-500 mb-0.5">Sipariş Tarihi *</span>
                                <input
                                  type="date"
                                  data-testid="lab-ops-animal-order-date"
                                  className={inputCls}
                                  disabled={!step.can_act || Boolean(step.data?.delivery_done)}
                                  value={s13Order.order_date}
                                  onChange={(e) => setS13Order({ ...s13Order, order_date: e.target.value })}
                                />
                              </label>
                              <label className="block">
                                <span className="block text-[11px] text-slate-500 mb-0.5">Tahmini Teslim Süresi (Gün)</span>
                                <input
                                  type="number"
                                  min="0"
                                  max="365"
                                  className={inputCls}
                                  disabled={!step.can_act || Boolean(step.data?.delivery_done)}
                                  value={s13Order.estimated_delivery_days}
                                  onChange={(e) => setS13Order({ ...s13Order, estimated_delivery_days: e.target.value })}
                                />
                              </label>
                            </div>
                            {step.data?.order_done && (
                              <p className="text-[11px] text-emerald-800">
                                Sipariş verildi: {fmtDate(step.data.order_date)} · Tahmini teslim:{' '}
                                {fmtDate(step.data.expected_delivery_date)}
                              </p>
                            )}
                            {step.can_act && !step.data?.delivery_done && (
                              <button
                                type="button"
                                data-testid="lab-ops-animal-order-btn"
                                disabled={isBusy || !s13Order.order_date}
                                className={primaryCls}
                                onClick={() =>
                                  runAction(
                                    's13-order',
                                    () =>
                                      client.submitSampleLabOpsStep(sample.id, '13', {
                                        revision: state.revision,
                                        phase: 'order',
                                        order_date: s13Order.order_date,
                                        estimated_delivery_days: Number(s13Order.estimated_delivery_days || 0),
                                      }),
                                    'Hayvan siparişi kaydedildi; teslimat belgeleri açıldı.',
                                  )
                                }
                              >
                                Hayvan Siparişini Kaydet
                              </button>
                            )}
                          </div>

                          {/* 13B Delivery + 3+1 Docs */}
                          {step.data?.order_done && (
                            <div className="rounded border border-slate-200 bg-white p-3 space-y-2.5">
                              <p className="text-xs font-semibold text-slate-800">13B · Hayvan Teslimatı ve Zorunlu Belgeler (3+1)</p>
                              <label className="block max-w-xs">
                                <span className="block text-[11px] text-slate-500 mb-0.5">Teslim Alınma Tarihi *</span>
                                <input
                                  type="date"
                                  data-testid="lab-ops-animal-received-date"
                                  className={inputCls}
                                  disabled={!step.can_act}
                                  value={s13Delivery.received_date}
                                  onChange={(e) => setS13Delivery({ ...s13Delivery, received_date: e.target.value })}
                                />
                              </label>

                              <div className="space-y-1.5">
                                {renderDocSlot('13', 'animal_delivery_doc', '1. Hayvan Teslim Belgesi *', step.data?.files?.animal_delivery_doc, step.can_act && !step.data?.delivery_done)}
                                {renderDocSlot('13', 'animal_suitability_doc', '2. Hayvan Uygunluk Belgesi *', step.data?.files?.animal_suitability_doc, step.can_act && !step.data?.delivery_done)}
                                {renderDocSlot('13', 'animal_disinfection_doc', '3. Dezenfeksiyon Belgesi *', step.data?.files?.animal_disinfection_doc, step.can_act && !step.data?.delivery_done)}
                              </div>

                              <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 space-y-2" data-testid="lab-ops-animal-issue-toggle">
                                <span className="block text-[11px] font-semibold text-slate-700">Hayvan Teslim Durumu *</span>
                                <div className="flex flex-wrap gap-4">
                                  <label className="inline-flex items-center gap-1.5 cursor-pointer">
                                    <input
                                      type="radio"
                                      name={`animal-issue-${sample.id}`}
                                      disabled={!step.can_act}
                                      checked={s13Delivery.issue_status === 'NO_ISSUE'}
                                      onChange={() => setS13Delivery({ ...s13Delivery, issue_status: 'NO_ISSUE' })}
                                    />
                                    <span>Hayvanlarda sorun yok</span>
                                  </label>
                                  <label className="inline-flex items-center gap-1.5 cursor-pointer">
                                    <input
                                      type="radio"
                                      data-testid="lab-ops-animal-has-issue-radio"
                                      name={`animal-issue-${sample.id}`}
                                      disabled={!step.can_act}
                                      checked={s13Delivery.issue_status === 'HAS_ISSUE'}
                                      onChange={() => setS13Delivery({ ...s13Delivery, issue_status: 'HAS_ISSUE' })}
                                    />
                                    <span className="text-red-800 font-medium">Hayvanlarda sorun var</span>
                                  </label>
                                </div>
                              </div>

                              {s13Delivery.issue_status === 'HAS_ISSUE' && (
                                <div className="space-y-2 rounded border border-red-200 bg-red-50/50 p-2.5">
                                  {renderDocSlot(
                                    '13',
                                    'animal_issue_report_doc',
                                    '4. Sorun / Hasar Tutanağı (Zorunlu) *',
                                    step.data?.files?.animal_issue_report_doc,
                                    step.can_act && !step.data?.delivery_done,
                                  )}
                                  <label className="block">
                                    <span className="block text-[11px] text-red-900 mb-0.5">Sorun Açıklaması / Not</span>
                                    <textarea
                                      rows={2}
                                      className={inputCls}
                                      disabled={!step.can_act}
                                      placeholder="Yolda oluşan hasar / teslim tutanağı özeti…"
                                      value={s13Delivery.issue_note}
                                      onChange={(e) => setS13Delivery({ ...s13Delivery, issue_note: e.target.value })}
                                    />
                                  </label>
                                </div>
                              )}

                              {step.data?.delivery_done && (
                                <p className="text-[11px] text-emerald-800">
                                  Teslimat tamamlandı · {fmtDate(step.data.received_date)} ·{' '}
                                  {step.data.issue_status === 'HAS_ISSUE' ? 'Sorunlu (Tutanaklı)' : 'Sorunsuz'}
                                </p>
                              )}

                              {step.can_act && !step.data?.delivery_done && (
                                <button
                                  type="button"
                                  data-testid="lab-ops-animal-delivery-btn"
                                  disabled={
                                    isBusy ||
                                    !s13Delivery.received_date ||
                                    !step.data?.files?.animal_delivery_doc ||
                                    !step.data?.files?.animal_suitability_doc ||
                                    !step.data?.files?.animal_disinfection_doc ||
                                    (s13Delivery.issue_status === 'HAS_ISSUE' && !step.data?.files?.animal_issue_report_doc)
                                  }
                                  className={greenCls}
                                  onClick={() =>
                                    runAction(
                                      's13-delivery',
                                      () =>
                                        client.submitSampleLabOpsStep(sample.id, '13', {
                                          revision: state.revision,
                                          phase: 'delivery',
                                          received_date: s13Delivery.received_date,
                                          issue_status: s13Delivery.issue_status,
                                          issue_note: s13Delivery.issue_note,
                                        }),
                                      'Hayvan teslimatı ve belgeleri tamamlandı.',
                                    )
                                  }
                                >
                                  Hayvan Teslimatını ve Belgeleri Tamamla →
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      )}

                      {/* ==================== STEP 14: PLANNING (SD -> EMINE) + OFFICIAL PLAN SIGNATURES ==================== */}
                      {step.key === '14' && (
                        <div className="space-y-3">
                          <div className="grid grid-cols-2 gap-2 rounded border border-slate-200 bg-slate-50/70 p-2.5 text-[11px]">
                            <div>
                              <span className="text-slate-500">Çalışma Durumu:</span>{' '}
                              <strong className="text-slate-900">{step.data?.study_status || 'Henüz planlanmadı'}</strong>
                            </div>
                            <div>
                              <span className="text-slate-500">Takvim Aralığı:</span>{' '}
                              <strong className="font-mono text-slate-900">
                                {step.data?.planned_start ? `${fmtDate(step.data.planned_start)} – ${fmtDate(step.data.planned_end)}` : '—'}
                              </strong>
                            </div>
                            <div className="col-span-2 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2">
                              <div>
                                <span className="text-slate-500">Çalışma Yöneticisi:</span>{' '}
                                <strong className="text-slate-900">
                                  {step.data?.study_director_name || sample?.study_director_name || 'Atanmadı'}
                                </strong>
                              </div>
                              {canAssignStudyDirector && onAssignStudyDirector && studyDirectors.length > 0 && !s14EditingSd && (
                                <button
                                  type="button"
                                  data-testid="lab-ops-step-14-assign-sd-btn"
                                  disabled={isBusy}
                                  className="text-[11px] font-semibold text-purple-700 hover:underline"
                                  onClick={() => {
                                    setS14SdVal(step.data?.study_director_name || sample?.study_director_name || '');
                                    setS14EditingSd(true);
                                  }}
                                >
                                  ÇY ata
                                </button>
                              )}
                            </div>
                            {s14EditingSd && (
                              <div className="col-span-2 flex flex-wrap items-center gap-2 pt-1">
                                <select
                                  data-testid="lab-ops-step-14-sd-select"
                                  className={`${inputCls} max-w-[240px]`}
                                  value={s14SdVal}
                                  onChange={(e) => setS14SdVal(e.target.value)}
                                >
                                  <option value="">— Çalışma Yöneticisi seçin —</option>
                                  {studyDirectors.map((name) => (
                                    <option key={name} value={name}>
                                      {name}
                                    </option>
                                  ))}
                                </select>
                                <button
                                  type="button"
                                  data-testid="lab-ops-step-14-sd-save"
                                  disabled={isBusy}
                                  className={primaryCls}
                                  onClick={async () => {
                                    const ok = await runAction(
                                      's14-sd',
                                      () => onAssignStudyDirector(s14SdVal),
                                      'Çalışma yöneticisi güncellendi.',
                                    );
                                    if (ok) setS14EditingSd(false);
                                  }}
                                >
                                  Kaydet
                                </button>
                                <button
                                  type="button"
                                  className={btnCls}
                                  onClick={() => setS14EditingSd(false)}
                                >
                                  Vazgeç
                                </button>
                              </div>
                            )}
                            {sample?.template_resolution && sample.template_resolution.status && sample.template_resolution.status !== 'UNSET' && (
                              <div data-testid="lab-ops-step-14-template-info" className="col-span-2 border-t border-slate-200/70 pt-2">
                                <span className="text-slate-500">Test Şablonu:</span>{' '}
                                <span className="font-medium text-slate-800">
                                  {sample.template_resolution.matched_test_label
                                    ? `${sample.template_resolution.matched_test_label} · ${sample.template_resolution.label}`
                                    : sample.template_resolution.label}
                                </span>
                              </div>
                            )}
                          </div>

                          {step.data?.schedule_review?.status === 'REVISION_REQUESTED' && (
                            <div
                              data-testid="lab-ops-step-14-revision-banner"
                              className="rounded border border-orange-300 bg-orange-50 px-3 py-2 text-[11px] text-orange-950 space-y-0.5"
                            >
                              <p className="font-semibold">GLP Lab Müdürü Tarih Revizyonu İstedi:</p>
                              <p>{step.data.schedule_review.reason}</p>
                              <p className="text-orange-700">
                                {step.data.schedule_review.requested_by} · {fmtDate(step.data.schedule_review.requested_at)}
                              </p>
                            </div>
                          )}

                          <div className="flex flex-wrap items-center gap-2">
                            {onOpenPlanning && (
                              <button
                                type="button"
                                data-testid="lab-ops-open-planning-btn"
                                className={primaryCls}
                                onClick={() => onOpenPlanning(step.data?.study_id)}
                              >
                                <Calendar className="w-3.5 h-3.5" />
                                {step.data?.study_id ? 'Planlama Ekranında Aç' : 'Gerçek Çalışma Planı Oluştur →'}
                              </button>
                            )}
                            {onDownloadStudyPlan && step.data?.study_id && (
                              <button
                                type="button"
                                data-testid="lab-ops-download-study-plan-btn"
                                disabled={isBusy}
                                className={btnCls}
                                onClick={() => onDownloadStudyPlan(step.data.study_id)}
                              >
                                <FileDown className="w-3.5 h-3.5" /> Study Plan İndir (.docx)
                              </button>
                            )}
                            {step.data?.can_approve_schedule && step.data?.study_id && (
                              <button
                                type="button"
                                data-testid="lab-ops-step-14-approve"
                                disabled={isBusy}
                                className={greenCls}
                                onClick={() =>
                                  runAction(
                                    's14-approve',
                                    () => client.approveStudyPlan(step.data.study_id),
                                    'Çalışma planı GLP Lab Müdürü tarafından onaylandı (APPROVED).',
                                  )
                                }
                              >
                                <CheckCircle2 className="w-3.5 h-3.5" /> Çalışma Planını Onayla
                              </button>
                            )}
                          </div>

                          {/* Official Study Plan Signatures (CY + QA) */}
                          <div className="rounded border border-slate-200 bg-white p-2.5 space-y-1.5">
                            <p className="text-[11px] font-semibold text-slate-700">
                              Resmî Study Plan Belge İmzaları (ÇY + QA)
                            </p>
                            <div className="flex flex-wrap gap-2">
                              {['CY', 'KG'].map((sigKey) => {
                                const sig = step.data?.official_plan_signatures?.[sigKey];
                                const lbl = sigKey === 'CY' ? 'ÇY (SD)' : 'QA (KG)';
                                const canSignSlot = sigKey === 'CY' ? Boolean(step.data?.can_sign_official_cy) : Boolean(step.data?.can_sign_official_kg);
                                return (
                                  <span
                                    key={sigKey}
                                    className="inline-flex items-center gap-1.5 rounded border border-slate-200 bg-slate-50 px-2 py-1 text-[11px]"
                                  >
                                    <strong>{lbl}</strong>
                                    {sig ? (
                                      <span className="text-emerald-700">
                                        ✓ {sig.by} · {fmtDate(sig.at)}
                                      </span>
                                    ) : (
                                      <>
                                        <span className="text-slate-400">Bekleniyor</span>
                                        {onLegacyWorkflowAction && canSignSlot && (
                                          <button
                                            type="button"
                                            disabled={isBusy}
                                            className="font-semibold text-blue-700 hover:underline"
                                            onClick={() =>
                                              runAction(
                                                `s14-sig-${sigKey}`,
                                                () => onLegacyWorkflowAction(6, { action: 'sign', approver: sigKey }),
                                                `${lbl} Study Plan imzası kaydedildi.`,
                                              )
                                            }
                                          >
                                            İmzala
                                          </button>
                                        )}
                                      </>
                                    )}
                                  </span>
                                );
                              })}
                            </div>
                          </div>
                        </div>
                      )}

                      {/* ==================== STEP 15: DRAFT REPORT & CUSTOMER APPROVAL (KORAY) ==================== */}
                      {step.key === '15' && (
                        <div className="space-y-3">
                          {!step.payment_completed && (
                            <div className="flex items-center gap-2 rounded border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] text-amber-950">
                              <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                              <span>{step.payment_block_reason || 'Adım 10 ödeme tamamlanmadan taslak rapor gönderilemez.'}</span>
                            </div>
                          )}

                          {/* 15A Send */}
                          <div className="rounded border border-slate-200 bg-slate-50/70 p-3 space-y-2">
                            <p className="font-semibold text-slate-800">15A · Taslak Rapor Gönderimi (Koray)</p>
                            {sample?.report_status?.draft_due_date && (
                              <p className="text-[11px] text-slate-600">
                                Planlanan taslak hedefi:{' '}
                                <span className="font-mono font-medium text-slate-800">
                                  {fmtDate(sample.report_status.draft_due_date)}
                                </span>
                                {sample.report_status.draft_delivery_variance_label && (
                                  <span className="ml-2 rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-slate-700">
                                    {sample.report_status.draft_delivery_variance_label}
                                  </span>
                                )}
                              </p>
                            )}
                            {step.data?.sent ? (
                              <p className="text-[11px] text-emerald-800">
                                ✓ Taslak Rapor gönderildi · {fmtDate(step.data.sent_date)} ({step.data.sent_by})
                              </p>
                            ) : step.can_send_draft ? (
                              <div className="flex flex-wrap items-center gap-2">
                                <input
                                  type="date"
                                  className={`${inputCls} max-w-[170px]`}
                                  value={s15SendDate}
                                  onChange={(e) => setS15SendDate(e.target.value)}
                                />
                                <button
                                  type="button"
                                  data-testid="lab-ops-step-15-send"
                                  disabled={isBusy || !s15SendDate}
                                  className={primaryCls}
                                  onClick={() =>
                                    runAction(
                                      's15-send',
                                      () =>
                                        client.submitSampleLabOpsStep(sample.id, '15', {
                                          revision: state.revision,
                                          phase: 'send',
                                          sent_date: s15SendDate,
                                        }),
                                      'Taslak Rapor gönderildi olarak kaydedildi.',
                                    )
                                  }
                                >
                                  <Send className="w-3.5 h-3.5" /> Taslak Rapor Gönderildi
                                </button>
                              </div>
                            ) : (
                              <p className="text-[11px] text-slate-500">Koray (Numune Kabul) gönderimi bekleniyor.</p>
                            )}
                          </div>

                          {/* 15B Customer Approval */}
                          {step.data?.sent && (
                            <div className="rounded border border-slate-200 bg-white p-3 space-y-2.5">
                              <p className="font-semibold text-slate-800">15B · Müşteri Taslak Rapor Onayı (Koray)</p>
                              {renderDocSlot(
                                '15',
                                'draft_customer_approval_doc',
                                'Müşteri Onay Maili / Beyan Görseli (Zorunlu) *',
                                step.data?.file,
                                step.can_approve_customer && !step.data?.customer_approved,
                              )}
                              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                                <label className="block">
                                  <span className="block text-[11px] text-slate-500 mb-0.5">Onay Tarihi</span>
                                  <input
                                    type="date"
                                    className={inputCls}
                                    disabled={!step.can_approve_customer}
                                    value={s15Approve.approved_date}
                                    onChange={(e) => setS15Approve({ ...s15Approve, approved_date: e.target.value })}
                                  />
                                </label>
                                <label className="block">
                                  <span className="block text-[11px] text-slate-500 mb-0.5">Onaylayan Kişi</span>
                                  <input
                                    className={inputCls}
                                    disabled={!step.can_approve_customer}
                                    value={s15Approve.customer_approver_name}
                                    onChange={(e) => setS15Approve({ ...s15Approve, customer_approver_name: e.target.value })}
                                  />
                                </label>
                                <label className="block">
                                  <span className="block text-[11px] text-slate-500 mb-0.5">Referans / Mail Konusu</span>
                                  <input
                                    className={inputCls}
                                    disabled={!step.can_approve_customer}
                                    value={s15Approve.customer_approval_ref}
                                    onChange={(e) => setS15Approve({ ...s15Approve, customer_approval_ref: e.target.value })}
                                  />
                                </label>
                              </div>
                              {step.data?.customer_approved ? (
                                <p className="text-[11px] text-emerald-800">
                                  ✓ Müşteri taslak raporu onayladı · {fmtDate(step.data.customer_approved_date)} ({step.data.customer_approved_by})
                                </p>
                              ) : step.can_approve_customer ? (
                                <button
                                  type="button"
                                  data-testid="lab-ops-step-15-approve"
                                  disabled={isBusy || !step.data?.file}
                                  className={greenCls}
                                  onClick={() =>
                                    runAction(
                                      's15-approve',
                                      () =>
                                        client.submitSampleLabOpsStep(sample.id, '15', {
                                          revision: state.revision,
                                          phase: 'customer_approve',
                                          approved_date: s15Approve.approved_date || null,
                                          customer_approver_name: s15Approve.customer_approver_name || null,
                                          customer_approval_ref: s15Approve.customer_approval_ref || null,
                                        }),
                                      'Müşteri taslak rapor onayı kaydedildi; Adım 16 (Final Rapor) açıldı.',
                                    )
                                  }
                                >
                                  <Check className="w-3.5 h-3.5" /> Taslak Rapor Onaylandı
                                </button>
                              ) : null}
                            </div>
                          )}
                        </div>
                      )}

                      {/* ==================== STEP 16: FINAL REPORT SIGNATURES & KORAY DISPATCH ==================== */}
                      {step.key === '16' && (
                        <div className="space-y-3">
                          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                            {[
                              ['CY', 'SD / ÇY Onayı', step.can_sign_cy],
                              ['TBY', 'TBY Onayı', step.can_sign_tby],
                              ['KG', 'QA / KG Onayı', step.can_sign_kg],
                            ].map(([slot, lbl, canSign]) => {
                              const sig = step.data?.signatures?.[slot];
                              return (
                                <div
                                  key={slot}
                                  data-testid={`lab-ops-step-16-sig-${slot}`}
                                  className={`rounded border p-2.5 space-y-1.5 ${
                                    sig ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-white'
                                  }`}
                                >
                                  <p className="font-semibold text-slate-800">{lbl}</p>
                                  {sig ? (
                                    <>
                                      <p className="text-[11px] text-emerald-800">
                                        ✓ {sig.by} · {fmtDate(sig.date || sig.at)}
                                      </p>
                                      {canSign && !step.data?.sent && (
                                        <button
                                          type="button"
                                          disabled={isBusy}
                                          className="text-[11px] text-slate-500 hover:text-red-700"
                                          onClick={() =>
                                            runAction(
                                              `s16-rev-${slot}`,
                                              () =>
                                                client.submitSampleLabOpsStep(sample.id, '16', {
                                                  revision: state.revision,
                                                  phase: 'revoke',
                                                  approver: slot,
                                                }),
                                              `${lbl} geri alındı.`,
                                            )
                                          }
                                        >
                                          Geri al
                                        </button>
                                      )}
                                    </>
                                  ) : canSign ? (
                                    <button
                                      type="button"
                                      data-testid={`lab-ops-step-16-sign-${slot}`}
                                      disabled={isBusy}
                                      className={greenCls}
                                      onClick={() =>
                                        runAction(
                                          `s16-sign-${slot}`,
                                          () =>
                                            client.submitSampleLabOpsStep(sample.id, '16', {
                                              revision: state.revision,
                                              phase: 'sign',
                                              approver: slot,
                                            }),
                                          `${lbl} kaydedildi.`,
                                        )
                                      }
                                    >
                                      <ShieldCheck className="w-3.5 h-3.5" /> Onayla
                                    </button>
                                  ) : (
                                    <p className="text-[11px] text-slate-400">Onay bekleniyor</p>
                                  )}
                                </div>
                              );
                            })}
                          </div>

                          <div className="rounded border border-slate-200 bg-slate-50/70 p-3 space-y-2">
                            <p className="font-semibold text-slate-800">16B · Final Rapor Gönderimi (Koray)</p>
                            {step.data?.sent ? (
                              <p className="text-[11px] font-semibold text-emerald-800">
                                ✓ Final Rapor gönderildi ve çalışma 'Tamamlandı' olarak kapatıldı · {fmtDate(step.data.sent_date)} ({step.data.sent_by})
                              </p>
                            ) : step.data?.ready_for_dispatch ? (
                              step.can_dispatch_final ? (
                                <div className="flex flex-wrap items-center gap-2">
                                  <input
                                    type="date"
                                    className={`${inputCls} max-w-[170px]`}
                                    value={s16SendDate}
                                    onChange={(e) => setS16SendDate(e.target.value)}
                                  />
                                  <button
                                    type="button"
                                    data-testid="lab-ops-step-16-dispatch"
                                    disabled={isBusy || !s16SendDate}
                                    className={greenCls}
                                    onClick={() =>
                                      runAction(
                                        's16-dispatch',
                                        () =>
                                          client.submitSampleLabOpsStep(sample.id, '16', {
                                            revision: state.revision,
                                            phase: 'dispatch',
                                            sent_date: s16SendDate,
                                          }),
                                        'Final Rapor gönderildi — Çalışma "Tamamlandı" (COMPLETED) statüsüne alındı.',
                                      )
                                    }
                                  >
                                    <Send className="w-3.5 h-3.5" /> Final Rapor Gönderildi (Çalışmayı Bitir)
                                  </button>
                                </div>
                              ) : (
                                <p className="text-[11px] text-blue-800">
                                  3 onay tamamlandı (Gönderime Hazır) — Koray’ın "Final Rapor Gönderildi" onayı bekleniyor.
                                </p>
                              )
                            ) : (
                              <p className="text-[11px] text-slate-500">
                                Final rapor gönderimi için SD, TBY ve QA onaylarının tamamı verilmelidir.
                              </p>
                            )}
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>

      {preview && (
        <div
          data-testid="lab-ops-file-preview-modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4"
          onClick={() => setPreview(null)}
        >
          <div
            className="w-full max-w-4xl max-h-[90vh] flex flex-col rounded-xl border border-slate-200 bg-white shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-slate-900 truncate">{preview.label}</p>
                <p className="text-[11px] font-mono text-slate-500 truncate">{preview.filename}</p>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                <a className={btnCls} href={preview.url} download={preview.filename}>
                  <FileDown className="w-3.5 h-3.5" /> İndir
                </a>
                <button type="button" className={btnCls} onClick={() => setPreview(null)}>
                  <X className="w-3.5 h-3.5" /> Kapat
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-auto bg-slate-100/70 p-4">
              {preview.type.startsWith('image/') ? (
                <img
                  src={preview.url}
                  alt={preview.label}
                  className="mx-auto max-h-[75vh] max-w-full object-contain rounded border border-slate-200 bg-white"
                />
              ) : preview.type === 'application/pdf' || /\.pdf$/i.test(preview.filename || '') ? (
                <iframe
                  src={preview.url}
                  title={preview.filename || preview.label}
                  className="h-[75vh] w-full rounded border border-slate-200 bg-white"
                />
              ) : (
                <div className="rounded-lg border border-slate-200 bg-white p-6 text-center space-y-2">
                  <p className="text-xs text-slate-700">Bu dosya tarayıcıda doğrudan önizlenemiyor; indirerek görüntüleyebilirsiniz.</p>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
