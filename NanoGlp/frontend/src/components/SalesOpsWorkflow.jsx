import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Ban,
  Check,
  ChevronDown,
  ChevronUp,
  Eye,
  FileDown,
  FileText,
  Loader2,
  Lock,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react';
import * as api from '../services/api';

const ACCEPT_ALL = '.pdf,.png,.jpg,.jpeg,.xlsx,.xls,.doc,.docx,.txt,.csv';
const ACCEPT_OCR = '.pdf,.png,.jpg,.jpeg,.xlsx,.txt,.csv';
const inputCls = 'w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:outline-none focus:ring-1 focus:ring-blue-600 disabled:bg-slate-100 disabled:text-slate-500';
const btnCls = 'inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40';
const primaryCls = 'inline-flex items-center gap-1.5 rounded bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-40';
const greenCls = 'inline-flex items-center gap-1.5 rounded bg-emerald-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-40';
const dangerCls = 'inline-flex items-center gap-1.5 rounded border border-red-300 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-800 hover:bg-red-100 disabled:opacity-40';

function fmtDate(val) {
  if (!val) return '—';
  const s = String(val).slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s.split('-').reverse().join('.');
  return s;
}

function fmtAudit(entry) {
  if (!entry) return '—';
  const who = entry.actor_name || entry.actor_username || '—';
  const when = entry.facility_date || entry.date || entry.at;
  return `${who} · ${fmtDate(when)}`;
}

const FM060_FIELD_SPECS = [
  ['sponsor_name', 'Sponsor Adı *', 'text'],
  ['sponsor_address', 'Sponsor Adresi *', 'text'],
  ['authorized_person', 'Yetkili Kişi *', 'text'],
  ['phone', 'Telefon', 'text'],
  ['email', 'E-posta', 'email'],
  ['tax_office_no', 'Vergi Dairesi / No *', 'text'],
  ['agreement_note', 'Mutabakat / Fatura Firması', 'text'],
  ['studies_included', 'Sözleşmeye Dahil Çalışmalar *', 'text'],
  ['tentative_start', 'Tahmini Başlangıç Tarihi *', 'text'],
  ['tentative_end', 'Tahmini Bitiş Tarihi *', 'text'],
  ['tests_to_perform', 'Gerçekleştirilecek Testler *', 'textarea'],
  ['product_name', 'Ürün / Cihaz Adı *', 'text'],
  ['lot_no', 'LOT Numarası', 'text'],
  ['required_quantity', 'Gereken Test Maddesi Miktarı *', 'text'],
  ['planned_send_date', 'Planlanan Gönderim Tarihi', 'text'],
  ['manufacture_date', 'Üretim Tarihi', 'text'],
  ['expiry_date', 'Son Kullanma Tarihi', 'text'],
  ['storage_condition', 'Depolama Koşulları', 'text'],
  ['quote_no', 'Teklif No *', 'text'],
  ['quote_date', 'Teklif Tarihi *', 'text'],
];

export default function SalesOpsWorkflow({
  sample,
  t = (s) => s,
  client = api,
  onSampleRefresh,
  onOcrStepUpload,
  ocrBusy = false,
  ocrResult = null,
  canApplyDiff = false,
  onApplyDiff = null,
  salesManagers = [],
  onStateChange = null,
}) {
  const [state, setState] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [expanded, setExpanded] = useState({});
  const [preview, setPreview] = useState(null);
  const [earlyCancelOpen, setEarlyCancelOpen] = useState(false);
  const [earlyCancelReason, setEarlyCancelReason] = useState('');

  // Per-step local draft states
  const [s01Form, setS01Form] = useState({});
  const [s02Form, setS02Form] = useState({
    test_item_name: '',
    sponsor_name: '',
    sponsor_address: '',
    billing_company: '',
    requested_analysis: '',
    contacts: [],
    supporting_note: '',
  });
  const [s03Form, setS03Form] = useState({ area_calculation: '', required_quantity: '', reason: '' });
  const [s04Form, setS04Form] = useState({ payment_status: '', payment_amount: '', payment_currency: 'EUR', arrived_istanbul: null, istanbul_arrival_date: '' });
  const [s05Form, setS05Form] = useState({ analysis_start_date: '', analysis_end_date: '' });
  const [s05Drafts, setS05Drafts] = useState({});
  const [s06Form, setS06Form] = useState({});
  const [s08Form, setS08Form] = useState({ reason: '' });
  const [s09Form, setS09Form] = useState({ cargo_note: '' });
  const [s10Form, setS10Form] = useState({ payment_status: '', invoice_no: '', final_payment_amount: '' });

  const hydrateForms = (next) => {
    const byKey = Object.fromEntries((next?.steps || []).map((st) => [st.key, st]));
    const snap = next?.sample_snapshot || {};
    const d01 = byKey['01']?.data || {};
    setS01Form({
      glp_type: d01.glp_type || snap.glp_type || 'GLP',
      quote_no: d01.quote_no ?? snap.quote_no ?? '',
      quote_date: d01.quote_date || '',
      sales_manager: d01.sales_manager ?? snap.sales_manager ?? sample?.sales_manager ?? '',
    });
    const d02 = byKey['02']?.data || {};
    setS02Form({
      test_item_name: snap.test_item_name ?? d02.test_item_name ?? '',
      sponsor_name: snap.sponsor_name ?? d02.sponsor_name ?? '',
      sponsor_address: snap.sponsor_address ?? d02.sponsor_address ?? sample?.sponsor_address ?? '',
      billing_company: snap.billing_company ?? d02.billing_company ?? '',
      requested_analysis: snap.requested_analysis ?? d02.requested_analysis ?? '',
      contacts: Array.isArray(snap.contacts)
        ? snap.contacts
        : Array.isArray(d02.contacts)
        ? d02.contacts
        : Array.isArray(sample?.contacts)
        ? sample.contacts
        : [],
      supporting_note: d02.supporting_note || '',
    });
    const d03 = byKey['03']?.data || {};
    setS03Form({
      area_calculation: d03.area_calculation || '',
      required_quantity: d03.required_quantity || '',
      reason: '',
    });
    const d04 = byKey['04']?.data || {};
    setS04Form({
      payment_status: d04.payment_status || snap.payment_status || '',
      payment_amount: d04.payment_amount || '',
      payment_currency: d04.payment_currency || 'EUR',
      arrived_istanbul: d04.arrived_istanbul ?? null,
      istanbul_arrival_date: d04.istanbul_arrival_date || snap.istanbul_arrival_date || '',
    });
    const d05 = byKey['05']?.data || {};
    setS05Form({
      analysis_start_date: d05.analysis_start_date || snap.planned_start || '',
      analysis_end_date: d05.analysis_end_date || snap.planned_end || '',
    });
    const nextDrafts = {};
    for (const tp of d05.test_periods || []) {
      nextDrafts[String(tp.sample_id)] = {
        assigned_sd_id: tp.assigned_sd_id ? String(tp.assigned_sd_id) : '',
        tentative_start_month: tp.tentative_start_month || '',
        tentative_end_month: tp.tentative_end_month || '',
        return_reason: '',
      };
    }
    setS05Drafts(nextDrafts);
    const d06 = byKey['06']?.data || {};
    setS06Form(d06.fm060_defaults || {});
    setS08Form({ reason: '' });
    const d09 = byKey['09']?.data || {};
    setS09Form({
      cargo_note: d09.cargo_note || '',
    });
    const d10 = byKey['10']?.data || {};
    setS10Form({
      payment_status: d10.payment_status || snap.payment_status || '',
      invoice_no: d10.invoice_no || '',
      final_payment_amount: d10.final_payment_amount || '',
    });
  };

  const loadState = async () => {
    if (typeof client.getSampleSalesOps !== 'function') {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const { data } = await client.getSampleSalesOps(sample.id);
      if (data && Array.isArray(data.steps)) {
        setState(data);
        hydrateForms(data);
        onStateChange?.(data);
      } else {
        setState(null);
      }
    } catch (err) {
      setError(client.extractError(err, t('Satış ve operasyon iş akışı yüklenemedi.')));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setPreview(null);
    setNotice('');
    setEarlyCancelOpen(false);
    setEarlyCancelReason('');
    loadState();
  }, [sample.id]);

  useEffect(() => () => {
    if (preview?.url) URL.revokeObjectURL(preview.url);
  }, [preview]);

  useEffect(() => {
    if (!preview || typeof window === 'undefined') return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setPreview(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [preview]);

  const runAction = async (key, fn, okMsg = '') => {
    setBusyKey(key);
    setError('');
    setNotice('');
    try {
      const res = await fn();
      if (res?.data) {
        setState(res.data);
        hydrateForms(res.data);
        onStateChange?.(res.data);
      }
      if (okMsg) setNotice(okMsg);
      if (onSampleRefresh) await onSampleRefresh();
      return true;
    } catch (err) {
      setError(client.extractError(err, t('İşlem tamamlanamadı.')));
      if (err?.response?.status === 409) {
        try {
          const latest = await client.getSampleSalesOps(sample.id);
          setState(latest.data);
          hydrateForms(latest.data);
        } catch {
          // keep original 409 message
        }
      }
      return false;
    } finally {
      setBusyKey('');
    }
  };

  const _showBlobPreview = (blob, label, filename, downloadOnly = false) => {
    const url = URL.createObjectURL(blob);
    const ext = String(filename || '').split('.').pop()?.toLowerCase() || '';
    const mime = blob.type || (ext === 'pdf' ? 'application/pdf' : ['png', 'jpg', 'jpeg', 'webp'].includes(ext) ? `image/${ext === 'jpg' ? 'jpeg' : ext}` : '');
    if (downloadOnly || mime.includes('wordprocessingml') || ext === 'docx' || ext === 'doc') {
      const a = document.createElement('a');
      a.href = url;
      a.download = filename || 'belge';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } else {
      setPreview({ label, filename, type: mime, url });
    }
  };

  const openFilePreview = async (kind, label, filename, index = 0, downloadOnly = false) => {
    setBusyKey(`file-${kind}-${index}`);
    setError('');
    try {
      const { data: blob } = await client.getSalesOpsFile(sample.id, kind, index);
      _showBlobPreview(blob, label, filename || `${kind}.bin`, downloadOnly);
    } catch (err) {
      const msg = typeof client.extractBlobError === 'function'
        ? await client.extractBlobError(err, t('Dosya açılamadı.'))
        : client.extractError(err, t('Dosya açılamadı.'));
      setError(msg);
    } finally {
      setBusyKey('');
    }
  };

  const openOcrDocPreview = async (doc) => {
    if (typeof client.getShipmentCustomerDocument !== 'function') return;
    setBusyKey(`ocr-doc-${doc.id}`);
    setError('');
    try {
      const { data: blob } = await client.getShipmentCustomerDocument(sample.id, doc.id);
      _showBlobPreview(blob, doc.category_label || 'Yüklenen Belge', doc.filename, false);
    } catch (err) {
      const msg = typeof client.extractBlobError === 'function'
        ? await client.extractBlobError(err, t('Belge önizlenemedi.'))
        : client.extractError(err, t('Belge önizlenemedi.'));
      setError(msg);
    } finally {
      setBusyKey('');
    }
  };

  if (loading && !state) {
    return (
      <section className="border-b border-slate-200 px-6 py-5" data-testid="sales-ops-workflow">
        <p className="text-xs text-slate-400">{t('Satış ve operasyon iş akışı yükleniyor…')}</p>
      </section>
    );
  }

  if (!state) {
    if (!error) return null;
    return (
      <section className="border-b border-slate-200 px-6 py-5" data-testid="sales-ops-workflow">
        <p role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{error}</p>
      </section>
    );
  }

  const files = state.files || {};
  const isBusy = Boolean(busyKey) || ocrBusy;
  const isSysAdmin = Boolean(state.permissions?.is_sysadmin);

  const handleDeleteSlotFile = (stepKey, kind, label, index = 0) => {
    if (typeof client.deleteSalesOpsFile !== 'function') return;
    runAction(
      `del-${kind}-${index}`,
      () => client.deleteSalesOpsFile(sample.id, stepKey, kind, state.revision, index),
      `${label} silindi.`,
    );
  };

  const renderFileBadge = (kind, label, fileObj, index = 0, downloadOnly = false, onDeleteItem = null) => {
    if (!fileObj) return <span className="text-[11px] text-slate-400">Yüklenmedi</span>;
    return (
      <span className="inline-flex items-center rounded border border-slate-200 bg-slate-50 overflow-hidden">
        <button
          type="button"
          disabled={isBusy}
          onClick={() => openFilePreview(kind, label, fileObj.filename, index, downloadOnly)}
          className="inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-medium text-blue-700 hover:bg-blue-50"
        >
          <FileText className="w-3 h-3" />
          <span className="max-w-[180px] truncate">{fileObj.filename}</span>
        </button>
        {onDeleteItem && (
          <button
            type="button"
            data-testid={`sales-ops-delete-${kind}-${index}`}
            disabled={isBusy}
            title={`${label} sil`}
            aria-label={`${label} sil`}
            onClick={onDeleteItem}
            className="border-l border-slate-200 px-1.5 py-0.5 text-slate-400 hover:bg-red-50 hover:text-red-700 disabled:opacity-40"
          >
            <X className="w-3 h-3" />
          </button>
        )}
      </span>
    );
  };

  const renderUploadSlot = (stepKey, kind, label, canUpload, multiple = false) => {
    const existing = kind === 'sample_photos' ? (files.sample_photos || []) : files[kind];
    const hasFile = kind === 'sample_photos' ? existing.length > 0 : Boolean(existing);
    const previewTarget = kind === 'sample_photos' ? existing[existing.length - 1] : existing;
    const previewIndex = kind === 'sample_photos' ? Math.max(0, existing.length - 1) : 0;
    const previewLabel = kind === 'sample_photos' ? `${label} #${previewIndex + 1}` : label;
    const stepObj = (state.steps || []).find((st) => st.key === stepKey);
    const step08Obj = (state.steps || []).find((st) => st.key === '08');
    const stepDone =
      kind === 'sample_photos'
        ? Boolean(step08Obj?.done || (step08Obj?.data?.approvals && Object.keys(step08Obj.data.approvals).length > 0))
        : Boolean(stepObj?.done);
    const canDeleteSlot =
      typeof client.deleteSalesOpsFile === 'function' &&
      hasFile &&
      (isSysAdmin || (!stepDone && canUpload && !state.cancelled));
    return (
      <div className="flex items-center justify-between gap-3 rounded border border-slate-200 bg-slate-50/60 px-3 py-2">
        <div className="min-w-0 flex-1 space-y-1">
          <div className="text-xs font-medium text-slate-800">{label}</div>
          <div className="flex flex-wrap items-center gap-1.5">
            {kind === 'sample_photos' ? (
              existing.length ? (
                existing.map((ph, idx) => (
                  <React.Fragment key={`${ph.filename}-${idx}`}>
                    {renderFileBadge(
                      'sample_photos',
                      `${label} #${idx + 1}`,
                      ph,
                      idx,
                      false,
                      canDeleteSlot ? () => handleDeleteSlotFile(stepKey, 'sample_photos', `${label} #${idx + 1}`, idx) : null,
                    )}
                  </React.Fragment>
                ))
              ) : (
                <span className="text-[11px] text-slate-400">Henüz fotoğraf yüklenmedi</span>
              )
            ) : (
              renderFileBadge(kind, label, existing)
            )}
          </div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <button
            type="button"
            data-testid={`sales-ops-preview-${kind}`}
            disabled={isBusy || !hasFile}
            title={hasFile ? `${label} önizle` : 'Önizlemek için önce dosya yükleyin'}
            onClick={() => previewTarget && openFilePreview(kind, previewLabel, previewTarget.filename, previewIndex, false)}
            className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1.5 text-xs font-medium transition disabled:opacity-40 disabled:cursor-not-allowed ${
              hasFile
                ? 'border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100'
                : 'border-slate-200 bg-white text-slate-500'
            }`}
          >
            <Eye className="w-3.5 h-3.5" />
            <span>Önizle</span>
          </button>
          {canDeleteSlot && kind !== 'sample_photos' && (
            <button
              type="button"
              data-testid={`sales-ops-delete-${kind}`}
              disabled={isBusy}
              title={`${label} sil`}
              onClick={() => handleDeleteSlotFile(stepKey, kind, label, 0)}
              className="inline-flex items-center gap-1 rounded border border-red-200 bg-red-50 px-2 py-1.5 text-xs font-medium text-red-700 hover:bg-red-100 disabled:opacity-40"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Sil</span>
            </button>
          )}
          {canUpload && (
            <label className={`${btnCls} cursor-pointer shrink-0`}>
              <UploadCloud className="w-3.5 h-3.5 text-slate-500" />
              <span>{hasFile ? (multiple ? 'Fotoğraf Ekle' : 'Yeni Sürüm') : 'Dosya Seç'}</span>
              <input
                type="file"
                aria-label={label}
                accept={ACCEPT_ALL}
                disabled={isBusy}
                className="sr-only"
                onChange={(e) => {
                  const picked = e.target.files?.[0];
                  e.target.value = '';
                  if (!picked) return;
                  runAction(
                    `up-${kind}`,
                    () => client.uploadSalesOpsFile(sample.id, stepKey, kind, state.revision, picked),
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
  const redactedGroups = Array.isArray(state?.redacted_groups) ? state.redacted_groups : [];
  const financialsHidden = redactedGroups.includes('financials');
  const contactHidden = redactedGroups.includes('customer_contact');
  const commercialHidden = redactedGroups.includes('commercial_docs');
  const notesHidden = redactedGroups.includes('sales_notes');

  return (
    <section className="border-b border-slate-200 px-6 py-5 space-y-4" data-testid="sales-ops-workflow">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-800">
              {t('GLP Satış ve Operasyon İş Akışı (Rev.01)')}
            </h4>
            {state.cancelled ? (
              <span data-testid="sales-ops-cancelled-badge" className="inline-flex items-center gap-1 rounded-full border border-red-300 bg-red-50 px-2 py-0.5 text-[10px] font-semibold text-red-800">
                <Ban className="w-3 h-3" /> İptal Edildi
              </span>
            ) : null}
          </div>
        </div>

        {state.can_early_cancel && (
          <button
            type="button"
            data-testid="sales-ops-early-cancel-toggle"
            className={dangerCls}
            onClick={() => setEarlyCancelOpen((o) => !o)}
          >
            <Ban className="w-3.5 h-3.5" /> Çalışmayı İptal Et
          </button>
        )}
      </div>

      {earlyCancelOpen && state.can_early_cancel && (
        <div className="rounded-lg border border-red-300 bg-red-50/70 p-3 space-y-2 text-xs" data-testid="sales-ops-early-cancel-box">
          <p className="font-semibold text-red-900">Sevkiyat öncesi erken iptal (tarih ve personel otomatik kaydedilir)</p>
          <textarea
            rows={2}
            className={inputCls}
            placeholder="İptal sebebini yazın (zorunlu)…"
            value={earlyCancelReason}
            onChange={(e) => setEarlyCancelReason(e.target.value)}
          />
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={isBusy || earlyCancelReason.trim().length < 3}
              className="rounded bg-red-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-800 disabled:opacity-40"
              onClick={() =>
                runAction(
                  'early-cancel',
                  () => client.cancelSalesOps(sample.id, { revision: state.revision, cancel_reason: earlyCancelReason.trim() }),
                  'Çalışma iptal edildi; sevkiyat ve analiz kilitlendi.',
                ).then((ok) => {
                  if (ok) setEarlyCancelOpen(false);
                })
              }
            >
              İptali Onayla ve Süreci Kapat
            </button>
            <button type="button" className={btnCls} onClick={() => setEarlyCancelOpen(false)}>Vazgeç</button>
          </div>
        </div>
      )}

      {state.cancelled && (
        <div className="rounded-lg border border-red-300 bg-red-50 px-3.5 py-2.5 text-xs text-red-900 space-y-1">
          <p className="font-semibold">Çalışma iptal edildi (Adım {state.cancelled.at_step || '08'}) — Sevkiyat ve analiz başlatılmaz.</p>
          <p><span className="font-medium">İptal sebebi:</span> {state.cancelled.reason}</p>
          <p className="text-[11px] text-red-700">İşlemi yapan: {fmtAudit(state.cancelled)}</p>
        </div>
      )}

      {error && <div role="alert" className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{error}</div>}
      {notice && <div className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">{notice}</div>}

      <ol className="space-y-2.5">
        {(state.steps || []).filter((step) => step.visible_in_stepper !== false).map((step) => {
          const isCurrent = step.status === 'active' || step.status === 'returned' || step.status === 'waiting_istanbul';
          const isOpen = expanded[step.key] ?? isCurrent;
          const borderCls = step.done
            ? 'border-emerald-200 bg-emerald-50/30'
            : step.status === 'returned'
            ? 'border-orange-300 bg-orange-50/50'
            : step.status === 'waiting_istanbul'
            ? 'border-amber-300 bg-amber-50/50'
            : isCurrent
            ? 'border-blue-300 bg-white shadow-xs'
            : 'border-slate-200 bg-slate-50/70';

          return (
            <li
              key={step.key}
              data-testid={`sales-ops-step-${step.key}`}
              data-step-status={step.status}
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
                      step.done
                        ? 'bg-emerald-600 text-white'
                        : step.locked
                        ? 'bg-slate-200 text-slate-500'
                        : step.status === 'returned'
                        ? 'bg-orange-600 text-white'
                        : 'bg-blue-700 text-white'
                    }`}
                  >
                    {step.done ? <Check className="w-3 h-3" /> : step.locked ? <Lock className="w-2.5 h-2.5" /> : step.no}
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11px] font-bold text-slate-700">{step.no}</span>
                      <span className={`text-xs font-semibold ${step.locked ? 'text-slate-500' : 'text-slate-900'}`}>
                        {step.title}
                      </span>
                      {step.status === 'returned' && (
                        <span className="rounded border border-orange-300 bg-orange-100 px-1.5 py-0.5 text-[10px] font-semibold text-orange-900">
                          {step.key === '07' ? '08. Adımdan İade Edildi' : '03. Adımdan İade Edildi'}
                        </span>
                      )}
                      {step.status === 'waiting_istanbul' && (
                        <span className="rounded border border-amber-300 bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                          İstanbul’a Geliş Bekleniyor (05 Kilitli)
                        </span>
                      )}
                      {step.key === '10' && step.data?.invoice_reminder_due && (
                        <span
                          data-testid="sales-ops-invoice-reminder"
                          className="inline-flex items-center gap-1 rounded border border-red-300 bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-800"
                        >
                          <AlertTriangle className="w-3 h-3" />
                          {step.data.days_until_analysis_end < 0
                            ? `Bitiş ${Math.abs(step.data.days_until_analysis_end)} gün geçti — Fatura yüklenmeli`
                            : step.data.days_until_analysis_end === 0
                            ? 'Bugün analiz bitiş günü — Fatura yüklenmeli'
                            : `Bitişe ${step.data.days_until_analysis_end} gün — Fatura yüklenmeli`}
                        </span>
                      )}
                    </div>
                    {step.done && step.data?.completed && (
                      <p className="text-[11px] text-emerald-800 mt-0.5">Tamamlandı · {fmtAudit(step.data.completed)}</p>
                    )}
                  </div>
                </div>
                {isOpen ? <ChevronUp className="w-4 h-4 text-slate-400 shrink-0" /> : <ChevronDown className="w-4 h-4 text-slate-400 shrink-0" />}
              </button>

              {isOpen && (
                <div className="border-t border-slate-200/80 px-3.5 py-3 space-y-3 text-xs">
                  {step.locked && (
                    <div className="rounded border border-slate-200 bg-slate-100/80 px-3 py-2 text-[11px] text-slate-600 flex items-center gap-2">
                      <Lock className="w-3.5 h-3.5 shrink-0" />
                      <span>{step.lock_reason || 'Önceki adım tamamlanmadan bu adıma geçilemez.'}</span>
                    </div>
                  )}

                  {/* ==================== STEP 01 ==================== */}
                  {step.key === '01' && (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">GLP / Non-GLP Türü *</span>
                          <select className={inputCls} disabled={!step.can_act} value={s01Form.glp_type || 'GLP'}
                            onChange={(e) => setS01Form({ ...s01Form, glp_type: e.target.value })}>
                            <option value="GLP">GLP</option>
                            <option value="NON-GLP">Non-GLP</option>
                          </select>
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Teklif No</span>
                          <input className={`${inputCls} font-mono`} disabled={!step.can_act} value={s01Form.quote_no || ''}
                            onChange={(e) => setS01Form({ ...s01Form, quote_no: e.target.value })} />
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Teklif Tarihi</span>
                          <input type="date" className={inputCls} disabled={!step.can_act} value={s01Form.quote_date || ''}
                            onChange={(e) => setS01Form({ ...s01Form, quote_date: e.target.value })} />
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Satış Sorumlusu</span>
                          <input
                            className={inputCls}
                            list="sales-ops-managers-datalist"
                            disabled={!step.can_act}
                            value={s01Form.sales_manager || ''}
                            onChange={(e) => setS01Form({ ...s01Form, sales_manager: e.target.value })}
                            placeholder="Satış sorumlusu adı"
                          />
                          {salesManagers.length > 0 && (
                            <datalist id="sales-ops-managers-datalist">
                              {salesManagers.map((name) => (
                                <option key={name} value={name} />
                              ))}
                            </datalist>
                          )}
                        </label>
                      </div>

                      {!commercialHidden && (
                      <div className="space-y-2">
                        <p className="text-[11px] font-semibold text-slate-600">Teklif ve Müşteri Onay Beyanı</p>
                        {renderUploadSlot('01', 'quote_pdf', 'Teklif PDF’i *', step.can_act)}
                        {renderUploadSlot('01', 'customer_approval', 'Müşteri Onay Beyanı (Sözleşme / Mail Görüntüsü) *', step.can_act)}
                      </div>
                      )}

                      {step.can_act && (
                        <div className="flex flex-wrap gap-2">
                          {!step.done ? (
                            <>
                              <button
                                type="button"
                                disabled={isBusy}
                                className={btnCls}
                                onClick={() =>
                                  runAction(
                                    's01-draft',
                                    () => client.submitSalesOpsStep(sample.id, '01', {
                                      revision: state.revision,
                                      ...s01Form,
                                      quote_date: s01Form.quote_date || null,
                                      complete: false,
                                    }),
                                    '01. adım taslak olarak kaydedildi.',
                                  )
                                }
                              >
                                Taslak Kaydet
                              </button>
                              <button
                                type="button"
                                data-testid="sales-ops-complete-01"
                                disabled={isBusy}
                                className={primaryCls}
                                onClick={() =>
                                  runAction(
                                    's01-done',
                                    () => client.submitSalesOpsStep(sample.id, '01', {
                                      revision: state.revision,
                                      ...s01Form,
                                      quote_date: s01Form.quote_date || null,
                                      complete: true,
                                    }),
                                    '01. adım tamamlandı; 02. adım açıldı.',
                                  )
                                }
                              >
                                Kaydet ve 01. Adımı Tamamla →
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              data-testid="sales-ops-complete-01"
                              disabled={isBusy}
                              className={primaryCls}
                              onClick={() =>
                                runAction(
                                  's01-update',
                                  () => client.submitSalesOpsStep(sample.id, '01', {
                                    revision: state.revision,
                                    ...s01Form,
                                    quote_date: s01Form.quote_date || null,
                                    complete: false,
                                  }),
                                  '01. adım bilgileri güncellendi.',
                                )
                              }
                            >
                              Değişiklikleri Kaydet
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  )}

                  {/* ==================== STEP 02 (OCR + POST-OCR TIIS FIELDS) ==================== */}
                  {step.key === '02' && !step.locked && (() => {
                    const showTiisFields =
                      (state.ocr_documents?.length > 0) ||
                      Boolean(
                        s02Form.test_item_name ||
                        s02Form.sponsor_name ||
                        s02Form.sponsor_address ||
                        s02Form.requested_analysis ||
                        (s02Form.contacts && s02Form.contacts.length > 0)
                      );
                    return (
                    <div className="space-y-3">
                      {step.data?.returned_from_03 && (
                        <div className="rounded border border-orange-300 bg-orange-50 px-3 py-2 text-orange-950 space-y-0.5">
                          <p className="font-semibold">03. Adımdan (GLP TBY) Revizyona İade Edildi</p>
                          <p>Gerekçe: {step.data.returned_from_03.reason}</p>
                          <p className="text-[11px] text-orange-700">{fmtAudit(step.data.returned_from_03)}</p>
                        </div>
                      )}

                      {step.can_act && (
                        <div className="rounded-lg border border-dashed border-blue-300 bg-blue-50/40 p-3 flex flex-wrap items-center justify-between gap-2">
                          <div className="min-w-0">
                            <p className="font-semibold text-slate-900">TIIS, CoA, MSDS/SDS ve Destekleyici Belgeleri Yükle</p>
                          </div>
                          <label className={`${primaryCls} cursor-pointer shrink-0`}>
                            {ocrBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <UploadCloud className="w-3.5 h-3.5" />}
                            <span>{ocrBusy ? 'Belgeler Yükleniyor…' : 'Belge Seç'}</span>
                            <input
                              type="file"
                              multiple
                              aria-label="TIIS CoA MSDS OCR Yükle"
                              accept={ACCEPT_OCR}
                              disabled={isBusy}
                              className="sr-only"
                              onChange={async (e) => {
                                const picked = Array.from(e.target.files || []);
                                e.target.value = '';
                                if (!picked.length || !onOcrStepUpload) return;
                                await onOcrStepUpload(picked);
                                await loadState();
                              }}
                            />
                          </label>
                        </div>
                      )}

                      {state.ocr_documents?.length > 0 ? (
                        <ul className="divide-y divide-slate-100 rounded border border-slate-200 bg-white px-2.5 py-1">
                          {state.ocr_documents.map((doc) => (
                            <li key={doc.id} className="flex items-center justify-between gap-3 py-1.5 text-[11px]">
                              <div className="min-w-0 flex-1">
                                <p className="font-mono text-slate-800 truncate" title={doc.filename}>
                                  {doc.filename}
                                </p>
                                <p className="text-[10px] text-slate-500 truncate">
                                  {doc.category_label || doc.status}
                                </p>
                              </div>
                              <div className="flex items-center gap-1.5 shrink-0">
                                {typeof client.getShipmentCustomerDocument === 'function' && (
                                  <button
                                    type="button"
                                    data-testid={`sales-ops-ocr-preview-${doc.id}`}
                                    disabled={isBusy}
                                    onClick={() => openOcrDocPreview(doc)}
                                    className="inline-flex items-center gap-1 rounded border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-100 disabled:opacity-40 shrink-0 whitespace-nowrap"
                                  >
                                    <Eye className="w-3 h-3" />
                                    <span>Önizle</span>
                                  </button>
                                )}
                                {typeof client.deleteSampleDocument === 'function' &&
                                  (isSysAdmin || (step.can_act && !step.done && !state.cancelled)) && (
                                    <button
                                      type="button"
                                      data-testid={`sales-ops-delete-ocr-doc-${doc.id}`}
                                      disabled={isBusy}
                                      title={`${doc.filename} belgesini sil`}
                                      onClick={() =>
                                        runAction(
                                          `del-ocr-${doc.id}`,
                                          async () => {
                                            await client.deleteSampleDocument(sample.id, doc.id);
                                            return typeof client.getSampleSalesOps === 'function'
                                              ? client.getSampleSalesOps(sample.id)
                                              : null;
                                          },
                                          `'${doc.filename}' belgesi silindi.`,
                                        )
                                      }
                                      className="inline-flex items-center gap-1 rounded border border-red-200 bg-red-50 px-2 py-1 text-[11px] font-medium text-red-700 hover:bg-red-100 disabled:opacity-40 shrink-0 whitespace-nowrap"
                                    >
                                      <Trash2 className="w-3 h-3" />
                                      <span>Sil</span>
                                    </button>
                                  )}
                              </div>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <p className="text-[11px] text-slate-500">Henüz 02. adım belgesi yüklenmedi.</p>
                      )}

                      {ocrResult?.applied?.length > 0 && (
                        <div className="rounded border border-emerald-200 bg-emerald-50 px-2.5 py-2 text-[11px] text-emerald-900">
                          Belgeden {ocrResult.applied.length} boş alan otomatik dolduruldu:{' '}
                          {ocrResult.applied.map((a) => `${a.label}=${a.value}`).join(', ')}
                        </div>
                      )}
                      {ocrResult?.differences?.length > 0 && (
                        <div className="rounded border border-amber-200 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-950 space-y-1.5">
                          <p className="font-semibold">Mevcut kayıtla belgedeki değerler arasında fark tespit edildi:</p>
                          <ul className="space-y-1">
                            {ocrResult.differences.map((d) => (
                              <li key={d.field} className="flex flex-wrap items-center gap-2">
                                <span>
                                  <strong>{d.label}:</strong> mevcut <code>{d.current || '—'}</code> ↔ belge <strong>{d.document_value}</strong>
                                </span>
                                {canApplyDiff && (typeof canApplyDiff === 'function' ? canApplyDiff(d.field) : true) && onApplyDiff && (
                                  <button type="button" disabled={isBusy} className="text-blue-700 font-medium hover:underline" onClick={async () => { await onApplyDiff(d); await loadState(); }}>
                                    Belgedeki değeri uygula
                                  </button>
                                )}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {showTiisFields && (
                        <div data-testid="sales-ops-step-02-tiis-fields" className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 rounded border border-slate-200 bg-white p-3">
                          <label className="block sm:col-span-2">
                            <span className="block text-[11px] text-slate-500 mb-0.5">Test Maddesi Adı</span>
                            <input className={inputCls} disabled={!step.can_act} value={s02Form.test_item_name || ''}
                              onChange={(e) => setS02Form({ ...s02Form, test_item_name: e.target.value })} />
                          </label>
                          <label className="block">
                            <span className="block text-[11px] text-slate-500 mb-0.5">Sponsor Adı *</span>
                            <input className={inputCls} disabled={!step.can_act} value={s02Form.sponsor_name || ''}
                              onChange={(e) => setS02Form({ ...s02Form, sponsor_name: e.target.value })} />
                          </label>
                          {!contactHidden && (
                          <>
                          <label className="block">
                            <span className="block text-[11px] text-slate-500 mb-0.5">Fatura Edilecek Firma</span>
                            <input className={inputCls} disabled={!step.can_act} value={s02Form.billing_company || ''}
                              onChange={(e) => setS02Form({ ...s02Form, billing_company: e.target.value })} />
                          </label>
                          <label className="block sm:col-span-2">
                            <span className="block text-[11px] text-slate-500 mb-0.5">Müşteri / Sponsor Adresi</span>
                            <input className={inputCls} disabled={!step.can_act} value={s02Form.sponsor_address || ''}
                              onChange={(e) => setS02Form({ ...s02Form, sponsor_address: e.target.value })} />
                          </label>
                          </>
                          )}
                          <label className="block sm:col-span-2">
                            <span className="block text-[11px] text-slate-500 mb-0.5">Talep Edilen Analizler *</span>
                            <input className={inputCls} disabled={!step.can_act} value={s02Form.requested_analysis || ''}
                              onChange={(e) => setS02Form({ ...s02Form, requested_analysis: e.target.value })} />
                          </label>
                          {!contactHidden && (
                          <div className="sm:col-span-2 space-y-1.5">
                            <span className="block text-[11px] text-slate-500">İlgili Kişiler (yetkili, telefon, e-posta)</span>
                            {(s02Form.contacts || []).length === 0 && !step.can_act ? (
                              <p className="text-[11px] text-slate-400">—</p>
                            ) : (
                              <div className="space-y-1.5">
                                {(s02Form.contacts || []).map((c, idx) => (
                                  <div key={idx} className="flex items-center gap-1.5">
                                    <input
                                      className={inputCls}
                                      disabled={!step.can_act}
                                      placeholder="Yetkili / Ad Soyad"
                                      value={c.name || ''}
                                      onChange={(e) => {
                                        const next = [...(s02Form.contacts || [])];
                                        next[idx] = { ...next[idx], name: e.target.value };
                                        setS02Form({ ...s02Form, contacts: next });
                                      }}
                                    />
                                    <input
                                      className={inputCls}
                                      disabled={!step.can_act}
                                      placeholder="Telefon"
                                      value={c.phone || ''}
                                      onChange={(e) => {
                                        const next = [...(s02Form.contacts || [])];
                                        next[idx] = { ...next[idx], phone: e.target.value };
                                        setS02Form({ ...s02Form, contacts: next });
                                      }}
                                    />
                                    <input
                                      className={inputCls}
                                      disabled={!step.can_act}
                                      placeholder="E-Posta"
                                      value={c.email || ''}
                                      onChange={(e) => {
                                        const next = [...(s02Form.contacts || [])];
                                        next[idx] = { ...next[idx], email: e.target.value };
                                        setS02Form({ ...s02Form, contacts: next });
                                      }}
                                    />
                                    {step.can_act && (
                                      <button
                                        type="button"
                                        className="rounded border border-slate-200 px-2 py-1 text-[11px] text-slate-500 hover:border-red-300 hover:text-red-700"
                                        onClick={() => setS02Form({ ...s02Form, contacts: (s02Form.contacts || []).filter((_, i) => i !== idx) })}
                                      >
                                        ×
                                      </button>
                                    )}
                                  </div>
                                ))}
                              </div>
                            )}
                            {step.can_act && (
                              <button
                                type="button"
                                className="text-[11px] font-medium text-blue-700 hover:underline"
                                onClick={() => setS02Form({ ...s02Form, contacts: [...(s02Form.contacts || []), { name: '', phone: '', email: '' }] })}
                              >
                                + İlgili kişi ekle
                              </button>
                            )}
                          </div>
                          )}
                        </div>
                      )}

                      {step.can_act && (
                        <div className="space-y-2">
                          {!notesHidden && (
                          <input
                            className={inputCls}
                            placeholder="Destekleyici belge notu (opsiyonel)"
                            value={s02Form.supporting_note || ''}
                            onChange={(e) => setS02Form({ ...s02Form, supporting_note: e.target.value })}
                          />
                          )}
                          <div className="flex flex-wrap gap-2">
                            {!step.done ? (
                              <>
                                {showTiisFields && (
                                  <button
                                    type="button"
                                    disabled={isBusy}
                                    className={btnCls}
                                    onClick={() => {
                                      const s02Payload = {
                                        revision: state.revision,
                                        sponsor_name: s02Form.sponsor_name,
                                        requested_analysis: s02Form.requested_analysis,
                                        test_item_name: s02Form.test_item_name,
                                        ...(!contactHidden ? {
                                          sponsor_address: s02Form.sponsor_address,
                                          billing_company: s02Form.billing_company,
                                          contacts: s02Form.contacts,
                                        } : {}),
                                        ...(!notesHidden ? { supporting_note: s02Form.supporting_note } : {}),
                                        complete: false,
                                      };
                                      runAction(
                                        's02-draft',
                                        () => client.submitSalesOpsStep(sample.id, '02', s02Payload),
                                        '02. adım taslak olarak kaydedildi.',
                                      );
                                    }}
                                  >
                                    Taslak Kaydet
                                  </button>
                                )}
                                <button
                                  type="button"
                                  data-testid="sales-ops-complete-02"
                                  disabled={isBusy || !(state.ocr_documents?.length > 0)}
                                  className={primaryCls}
                                  onClick={() => {
                                    const s02Payload = {
                                      revision: state.revision,
                                      sponsor_name: s02Form.sponsor_name,
                                      requested_analysis: s02Form.requested_analysis,
                                      test_item_name: s02Form.test_item_name,
                                      ...(!contactHidden ? {
                                        sponsor_address: s02Form.sponsor_address,
                                        billing_company: s02Form.billing_company,
                                        contacts: s02Form.contacts,
                                      } : {}),
                                      ...(!notesHidden ? { supporting_note: s02Form.supporting_note } : {}),
                                      complete: true,
                                    };
                                    runAction(
                                      's02-done',
                                      () => client.submitSalesOpsStep(sample.id, '02', s02Payload),
                                      '02. adım tamamlandı; 03. adım (GLP TBY incelemesi) açıldı.',
                                    );
                                  }}
                                >
                                  Kaydet ve TBY İncelemesine Gönder →
                                </button>
                              </>
                            ) : (
                              <button
                                type="button"
                                data-testid="sales-ops-complete-02"
                                disabled={isBusy}
                                className={primaryCls}
                                onClick={() => {
                                  const s02Payload = {
                                    revision: state.revision,
                                    sponsor_name: s02Form.sponsor_name,
                                    requested_analysis: s02Form.requested_analysis,
                                    test_item_name: s02Form.test_item_name,
                                    ...(!contactHidden ? {
                                      sponsor_address: s02Form.sponsor_address,
                                      billing_company: s02Form.billing_company,
                                      contacts: s02Form.contacts,
                                    } : {}),
                                    ...(!notesHidden ? { supporting_note: s02Form.supporting_note } : {}),
                                    complete: false,
                                  };
                                  runAction(
                                    's02-update',
                                    () => client.submitSalesOpsStep(sample.id, '02', s02Payload),
                                    '02. adım bilgileri güncellendi.',
                                  );
                                }}
                              >
                                Değişiklikleri Kaydet
                              </button>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                    );
                  })()}

                  {/* ==================== STEP 03 (GLP TBY) ==================== */}
                  {step.key === '03' && !step.locked && (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Alan Hesabı (Yüzey Alanı / Ağırlık) *</span>
                          <input
                            className={inputCls}
                            disabled={!step.can_act}
                            placeholder="Örn. 120 cm² (6 cm²/mL oranıyla 20 mL)"
                            value={s03Form.area_calculation}
                            onChange={(e) => setS03Form({ ...s03Form, area_calculation: e.target.value })}
                          />
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Gerekli Numune Miktarı *</span>
                          <input
                            className={inputCls}
                            disabled={!step.can_act}
                            placeholder="Örn. 24 adet (yedek dahil)"
                            value={s03Form.required_quantity}
                            onChange={(e) => setS03Form({ ...s03Form, required_quantity: e.target.value })}
                          />
                        </label>
                      </div>
                      {step.can_act && (
                        <>
                          <label className="block">
                            <span className="block text-[11px] text-slate-500 mb-0.5">İnceleme Notu / İade Gerekçesi (Red için zorunlu)</span>
                            <input
                              className={inputCls}
                              placeholder="Eksik belge veya onay notu…"
                              value={s03Form.reason}
                              onChange={(e) => setS03Form({ ...s03Form, reason: e.target.value })}
                            />
                          </label>
                          <div className="flex flex-wrap gap-2">
                            <button
                              type="button"
                              data-testid="sales-ops-approve-03"
                              disabled={isBusy || !s03Form.area_calculation.trim() || !s03Form.required_quantity.trim()}
                              className={greenCls}
                              onClick={() =>
                                runAction(
                                  's03-approve',
                                  () => client.submitSalesOpsStep(sample.id, '03', {
                                    revision: state.revision,
                                    decision: 'APPROVE',
                                    area_calculation: s03Form.area_calculation,
                                    required_quantity: s03Form.required_quantity,
                                    reason: s03Form.reason,
                                  }),
                                  '03. adım onaylandı; 04. adım (Satış Destek) açıldı.',
                                )
                              }
                            >
                              Belgeleri Onayla ve 04. Adıma Geç →
                            </button>
                            <button
                              type="button"
                              data-testid="sales-ops-reject-03"
                              disabled={isBusy || s03Form.reason.trim().length < 3}
                              className={dangerCls}
                              onClick={() =>
                                runAction(
                                  's03-reject',
                                  () => client.submitSalesOpsStep(sample.id, '03', {
                                    revision: state.revision,
                                    decision: 'REJECT',
                                    reason: s03Form.reason,
                                  }),
                                  'Belgeler 02. adıma (Satış Sorumlusu) iade edildi.',
                                )
                              }
                            >
                              Reddet → 02. Adıma Döndür
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  )}

                  {/* ==================== STEP 04 (SATIŞ DESTEK) ==================== */}
                  {step.key === '04' && !step.locked && (
                    <div className="space-y-3">
                      {!financialsHidden && (
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5" data-testid="sales-ops-step-04-financials">
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Ödeme Durumu *</span>
                          <select className={inputCls} disabled={!step.can_act} value={s04Form.payment_status}
                            onChange={(e) => setS04Form({ ...s04Form, payment_status: e.target.value })}>
                            <option value="">Seçiniz</option>
                            <option value="Ön ödeme alındı">Ön ödeme alındı</option>
                            <option value="Ödeme yapıldı.">Ödeme yapıldı.</option>
                            <option value="Ödeme yapılmadı.">Ödeme yapılmadı.</option>
                          </select>
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Ödeme Tutarı *</span>
                          <input className={`${inputCls} font-mono`} disabled={!step.can_act} placeholder="Örn. 5640"
                            value={s04Form.payment_amount}
                            onChange={(e) => setS04Form({ ...s04Form, payment_amount: e.target.value })} />
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Para Birimi</span>
                          <select className={inputCls} disabled={!step.can_act} value={s04Form.payment_currency}
                            onChange={(e) => setS04Form({ ...s04Form, payment_currency: e.target.value })}>
                            <option value="EUR">EUR</option>
                            <option value="USD">USD</option>
                            <option value="TRY">TRY</option>
                          </select>
                        </label>
                      </div>
                      )}

                      <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2.5 space-y-2">
                        <span className="block text-xs font-semibold text-slate-800">Numune İstanbul’a geldi mi? *</span>
                        <div className="flex flex-wrap items-center gap-4">
                          <label className="inline-flex items-center gap-1.5 cursor-pointer">
                            <input type="radio" name={`ist-${sample.id}`} disabled={!step.can_act}
                              checked={s04Form.arrived_istanbul === true}
                              onChange={() => setS04Form({ ...s04Form, arrived_istanbul: true })} />
                            <span>Evet (İstanbul’a ulaştı)</span>
                          </label>
                          <label className="inline-flex items-center gap-1.5 cursor-pointer">
                            <input type="radio" name={`ist-${sample.id}`} disabled={!step.can_act}
                              checked={s04Form.arrived_istanbul === false}
                              onChange={() => setS04Form({ ...s04Form, arrived_istanbul: false, istanbul_arrival_date: '' })} />
                            <span>Hayır (Henüz gelmedi — 05. adım kilitli kalır)</span>
                          </label>
                        </div>
                        {s04Form.arrived_istanbul === true && (
                          <label className="block max-w-xs">
                            <span className="block text-[11px] text-slate-500 mb-0.5">İstanbul’a Geliş Tarihi</span>
                            <input type="date" className={inputCls} disabled={!step.can_act} value={s04Form.istanbul_arrival_date}
                              onChange={(e) => setS04Form({ ...s04Form, istanbul_arrival_date: e.target.value })} />
                          </label>
                        )}
                      </div>

                      {step.data?.arrived_istanbul === true ? (
                        <div className="space-y-1.5" data-testid="sales-ops-step-04-sample-photos">
                          {renderUploadSlot('04', 'sample_photos', 'Numune Fotoğrafları (İstanbul’a ulaştıktan sonra)', Boolean(step.can_upload_sample_photos), true)}
                        </div>
                      ) : (
                        <p className="text-[11px] text-slate-500">
                          Numune fotoğrafları, numune İstanbul’a ulaştıktan sonra (“Evet” kaydedildiğinde) burada eklenebilir.
                        </p>
                      )}

                      {step.can_act && (
                        <button
                          type="button"
                          data-testid="sales-ops-submit-04"
                          disabled={isBusy || (!financialsHidden && (!s04Form.payment_status || !s04Form.payment_amount.trim())) || s04Form.arrived_istanbul === null}
                          className={primaryCls}
                          onClick={() =>
                            runAction(
                              's04-save',
                              () => client.submitSalesOpsStep(sample.id, '04', {
                                revision: state.revision,
                                ...(financialsHidden ? {} : {
                                  payment_status: s04Form.payment_status,
                                  payment_amount: s04Form.payment_amount,
                                  payment_currency: s04Form.payment_currency,
                                }),
                                arrived_istanbul: s04Form.arrived_istanbul,
                                istanbul_arrival_date: s04Form.arrived_istanbul ? (s04Form.istanbul_arrival_date || null) : null,
                              }),
                              s04Form.arrived_istanbul
                                ? '04. adım tamamlandı; 05. adım (GLP Laboratuvar Müdürü) açıldı.'
                                : '04. adım kaydedildi; numune İstanbul’a gelene kadar 05. adım kilitli kalır.',
                            )
                          }
                        >
                          {s04Form.arrived_istanbul ? '04. Adımı Tamamla →' : 'Durumu Kaydet (Beklemede)'}
                        </button>
                      )}
                    </div>
                  )}

                  {/* ==================== STEP 05 (REV.02 PER-TEST MONTHLY PERIOD: EMINE <-> SD) ==================== */}
                  {step.key === '05' && !step.locked && (
                    Array.isArray(step.data?.test_periods) && step.data.test_periods.length > 0 ? (
                      <div className="space-y-3" data-testid="sales-ops-step-05-monthly">
                        {step.data?.tentative_start_month && (
                          <div className="rounded border border-purple-200 bg-purple-50/60 px-3 py-2 text-[11px] text-purple-950 flex flex-wrap items-center justify-between gap-2">
                            <span>
                              <strong>Sponsor Sözleşmesi (FM.060) Ortak Dönemi:</strong>{' '}
                              <span className="font-mono font-semibold">
                                {step.data.tentative_start_month_tr || step.data.tentative_start_month}
                                {step.data.tentative_end_month_tr && step.data.tentative_end_month_tr !== step.data.tentative_start_month_tr
                                  ? ` – ${step.data.tentative_end_month_tr}`
                                  : ''}
                              </span>
                            </span>
                            <span className="text-[10px] text-purple-700">Yalnızca FM.060 ve Draft Study Plan özetinde kullanılır</span>
                          </div>
                        )}
                        <div className="space-y-2.5">
                          {step.data.test_periods.map((tp) => {
                            const tid = String(tp.sample_id);
                            const draft = s05Drafts[tid] || {
                              assigned_sd_id: tp.assigned_sd_id ? String(tp.assigned_sd_id) : '',
                              tentative_start_month: tp.tentative_start_month || '',
                              tentative_end_month: tp.tentative_end_month || '',
                              return_reason: '',
                            };
                            const setDraft = (patch) =>
                              setS05Drafts((prev) => ({ ...prev, [tid]: { ...draft, ...patch } }));
                            const statusBadge =
                              tp.status === 'APPROVED'
                                ? { cls: 'border-emerald-200 bg-emerald-50 text-emerald-800', label: 'Onaylandı' }
                                : tp.status === 'RETURNED'
                                ? { cls: 'border-orange-300 bg-orange-50 text-orange-900', label: 'Revizyona İade Edildi' }
                                : tp.status === 'PENDING_APPROVAL'
                                ? { cls: 'border-blue-200 bg-blue-50 text-blue-800', label: 'Lab Müdürü Onayı Bekliyor' }
                                : (tp.status === 'AWAITING_SD_DATES' || tp.status === 'PENDING_MONTHS')
                                ? { cls: 'border-amber-200 bg-amber-50 text-amber-900', label: 'ÇY Ay Girişi Bekliyor' }
                                : { cls: 'border-slate-200 bg-slate-100 text-slate-600', label: 'ÇY Ataması Bekliyor' };
                            return (
                              <div
                                key={tid}
                                data-testid={`sales-ops-step-05-test-${tid}`}
                                className="rounded-lg border border-slate-200 bg-white p-3 space-y-2.5"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="min-w-0">
                                    <p className="text-xs font-semibold text-slate-900 truncate">
                                      {tp.test_label || `Test #${tid}`}
                                    </p>
                                    {tp.assigned_sd_name && (
                                      <p className="text-[11px] text-slate-500">Atanan ÇY: {tp.assigned_sd_name}</p>
                                    )}
                                  </div>
                                  <span className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${statusBadge.cls}`}>
                                    {statusBadge.label}
                                  </span>
                                </div>

                                {tp.status === 'RETURNED' && tp.return_reason && (
                                  <div className="rounded border border-orange-200 bg-orange-50 px-2.5 py-1.5 text-[11px] text-orange-950">
                                    <strong>İade Gerekçesi:</strong> {tp.return_reason}
                                  </div>
                                )}

                                {/* 05A: Emine assigns SD */}
                                {step.can_assign_sd && (
                                  <div className="flex flex-wrap items-end gap-2">
                                    <label className="block flex-1 min-w-[180px]">
                                      <span className="block text-[11px] text-slate-500 mb-0.5">Çalışma Yöneticisi (ÇY)</span>
                                      <select
                                        className={inputCls}
                                        value={draft.assigned_sd_id}
                                        onChange={(e) => setDraft({ assigned_sd_id: e.target.value })}
                                      >
                                        <option value="">ÇY Seçiniz</option>
                                        {(step.data?.available_study_directors || state.available_study_directors || []).map((sd) => (
                                          <option key={sd.id} value={String(sd.id)}>
                                            {sd.full_name}
                                          </option>
                                        ))}
                                      </select>
                                    </label>
                                    <button
                                      type="button"
                                      data-testid={`sales-ops-step-05-assign-${tid}`}
                                      disabled={isBusy || !draft.assigned_sd_id}
                                      className={btnCls}
                                      onClick={() =>
                                        runAction(
                                          `s05-assign-${tid}`,
                                          () =>
                                            client.submitSalesOpsStep(sample.id, '05', {
                                              revision: state.revision,
                                              step05_action: 'assign_sd',
                                              target_sample_id: tp.sample_id,
                                              assigned_sd_id: Number(draft.assigned_sd_id),
                                            }),
                                          'Çalışma Yöneticisi atandı.',
                                        )
                                      }
                                    >
                                      ÇY Ata
                                    </button>
                                  </div>
                                )}

                                {/* 05B: Assigned SD enters YYYY-MM */}
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                                  <label className="block">
                                    <span className="block text-[11px] text-slate-500 mb-0.5">Tahmini Başlangıç Ayı (AA.YYYY)</span>
                                    <input
                                      type="month"
                                      data-testid={`sales-ops-step-05-start-${tid}`}
                                      className={`${inputCls} font-mono`}
                                      disabled={!tp.can_submit_months}
                                      value={draft.tentative_start_month}
                                      onChange={(e) => setDraft({ tentative_start_month: e.target.value })}
                                    />
                                  </label>
                                  <label className="block">
                                    <span className="block text-[11px] text-slate-500 mb-0.5">Tahmini Bitiş Ayı (AA.YYYY)</span>
                                    <input
                                      type="month"
                                      data-testid={`sales-ops-step-05-end-${tid}`}
                                      className={`${inputCls} font-mono`}
                                      disabled={!tp.can_submit_months}
                                      value={draft.tentative_end_month}
                                      onChange={(e) => setDraft({ tentative_end_month: e.target.value })}
                                    />
                                  </label>
                                </div>

                                {tp.can_submit_months && (
                                  <button
                                    type="button"
                                    data-testid={`sales-ops-step-05-submit-${tid}`}
                                    disabled={isBusy || !draft.tentative_start_month || !draft.tentative_end_month}
                                    className={primaryCls}
                                    onClick={() =>
                                      runAction(
                                        `s05-months-${tid}`,
                                        () =>
                                          client.submitSalesOpsStep(sample.id, '05', {
                                            revision: state.revision,
                                            step05_action: 'submit_months',
                                            target_sample_id: tp.sample_id,
                                            tentative_start_month: draft.tentative_start_month,
                                            tentative_end_month: draft.tentative_end_month,
                                          }),
                                        'Ay bazlı tahmini analiz dönemi Lab Müdürü onayına gönderildi.',
                                      )
                                    }
                                  >
                                    Tahmini Dönemi Kaydet → Onaya Gönder
                                  </button>
                                )}

                                {/* 05C: Emine approves or returns */}
                                {tp.can_approve && (
                                  <div className="flex flex-wrap items-center gap-2 pt-1 border-t border-slate-100">
                                    <button
                                      type="button"
                                      data-testid={`sales-ops-step-05-approve-${tid}`}
                                      disabled={isBusy}
                                      className={greenCls}
                                      onClick={() =>
                                        runAction(
                                          `s05-approve-${tid}`,
                                          () =>
                                            client.submitSalesOpsStep(sample.id, '05', {
                                              revision: state.revision,
                                              step05_action: 'approve',
                                              target_sample_id: tp.sample_id,
                                            }),
                                          'Tahmini analiz dönemi onaylandı.',
                                        )
                                      }
                                    >
                                      Onayla
                                    </button>
                                    <input
                                      className={`${inputCls} flex-1 min-w-[160px]`}
                                      placeholder="Revizyon gerekçesi…"
                                      value={draft.return_reason}
                                      onChange={(e) => setDraft({ return_reason: e.target.value })}
                                    />
                                    <button
                                      type="button"
                                      data-testid={`sales-ops-step-05-return-${tid}`}
                                      disabled={isBusy || draft.return_reason.trim().length < 3}
                                      className={dangerCls}
                                      onClick={() =>
                                        runAction(
                                          `s05-return-${tid}`,
                                          () =>
                                            client.submitSalesOpsStep(sample.id, '05', {
                                              revision: state.revision,
                                              step05_action: 'return',
                                              target_sample_id: tp.sample_id,
                                              reason: draft.return_reason.trim(),
                                            }),
                                          'Tahmini dönem Çalışma Yöneticisine iade edildi.',
                                        )
                                      }
                                    >
                                      İade Et
                                    </button>
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                        {step.data?.actual_completed_date && (
                          <p className="text-[11px] font-medium text-emerald-800">
                            Çalışma bitişi (ÇY "Çalışmayı Bitir" ile otomatik yazıldı): {fmtDate(step.data.actual_completed_date)} ({step.data.actual_completed_by})
                          </p>
                        )}
                      </div>
                    ) : (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Analiz Başlangıç Tarihi *</span>
                          <input type="date" className={inputCls} disabled={!step.can_act} value={s05Form.analysis_start_date}
                            onChange={(e) => setS05Form({ ...s05Form, analysis_start_date: e.target.value })} />
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Analiz Bitiş Tarihi (Manuel veya Otomatik) *</span>
                          <input type="date" className={inputCls} disabled={!step.can_act} value={s05Form.analysis_end_date}
                            onChange={(e) => setS05Form({ ...s05Form, analysis_end_date: e.target.value })} />
                        </label>
                      </div>
                      {step.data?.calc_note && (
                        <p className="text-[11px] text-blue-800">Protokol hesabı: {step.data.calc_note}</p>
                      )}
                      {step.can_act && (
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            data-testid="sales-ops-submit-05"
                            disabled={isBusy || !s05Form.analysis_start_date || !s05Form.analysis_end_date}
                            className={primaryCls}
                            onClick={() =>
                              runAction(
                                's05-manual',
                                () => client.submitSalesOpsStep(sample.id, '05', {
                                  revision: state.revision,
                                  analysis_start_date: s05Form.analysis_start_date,
                                  analysis_end_date: s05Form.analysis_end_date,
                                  auto_calculate_end: false,
                                }),
                                '05. adım tamamlandı; 06. adım (FM.060 Sponsor Sözleşmesi) açıldı.',
                              )
                            }
                          >
                            Tarihleri Kaydet ve 06. Adıma Geç →
                          </button>
                        </div>
                      )}
                    </div>
                    )
                  )}

                  {/* ==================== STEP 06 (FM.060 GENERATOR) ==================== */}
                  {step.key === '06' && !step.locked && (
                    <div className="space-y-3">
                      {(sample?.contract_commitment_date || sample?.contract_commitment_excluded) && (
                        <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-700 flex flex-wrap items-center gap-2">
                          <span className="font-semibold">Müşteri taahhüt tarihi:</span>
                          {sample.contract_commitment_date ? (
                            <span className="font-mono">{fmtDate(sample.contract_commitment_date)}</span>
                          ) : (
                            <span>Kapsam dışı · {sample.contract_commitment_note}</span>
                          )}
                          {sample.is_contract_deadline_exceeded && (
                            <span className="rounded border border-red-200 bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-700">
                              Sözleşme Termini Aşılıyor
                            </span>
                          )}
                          {sample.contract_deadline_passed_while_payment_hold && (
                            <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
                              Tarih geçti · Final ödeme bekleniyor
                            </span>
                          )}
                        </div>
                      )}
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        {FM060_FIELD_SPECS.map(([key, lbl, kind]) => (
                          <label key={key} className={`block ${kind === 'textarea' || key === 'sponsor_address' || key === 'studies_included' ? 'sm:col-span-2' : ''}`}>
                            <span className="block text-[11px] text-slate-500 mb-0.5">{lbl}</span>
                            {kind === 'textarea' ? (
                              <textarea
                                rows={2}
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s06Form[key] || ''}
                                onChange={(e) => setS06Form({ ...s06Form, [key]: e.target.value })}
                              />
                            ) : (
                              <input
                                type={kind}
                                className={inputCls}
                                disabled={!step.can_act}
                                value={s06Form[key] || ''}
                                onChange={(e) => setS06Form({ ...s06Form, [key]: e.target.value })}
                              />
                            )}
                          </label>
                        ))}
                        <label className="block sm:col-span-2">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Çalışma Plan / Rapor Dili</span>
                          <select
                            className={inputCls}
                            disabled={!step.can_act}
                            value={s06Form.report_language || 'English'}
                            onChange={(e) => setS06Form({ ...s06Form, report_language: e.target.value })}
                          >
                            <option value="English">English</option>
                            <option value="Turkish">Turkish</option>
                            <option value="Both Language">Both Language</option>
                          </select>
                        </label>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        {step.can_act && (
                          <button
                            type="button"
                            data-testid="sales-ops-generate-fm060"
                            disabled={isBusy}
                            className={primaryCls}
                            onClick={() =>
                              runAction(
                                's06-gen',
                                () => client.generateSalesOpsAgreement(sample.id, { revision: state.revision, fields: s06Form }),
                                'FM.060 Sponsor Sözleşmesi (.docx) oluşturuldu; indirip ıslak imzalattıktan sonra 07. adıma yükleyin.',
                              )
                            }
                          >
                            <FileDown className="w-3.5 h-3.5" />
                            Sponsor Sözleşmesi Oluştur (.docx)
                          </button>
                        )}
                        {files.generated_agreement && (
                          <>
                            <button
                              type="button"
                              data-testid="sales-ops-download-fm060"
                              disabled={isBusy}
                              className={greenCls}
                              onClick={() =>
                                openFilePreview('generated_agreement', 'FM.060 Sponsor Sözleşmesi', files.generated_agreement.filename, 0, true)
                              }
                            >
                              <FileDown className="w-3.5 h-3.5" />
                              Oluşturulan FM.060 İndir ({files.generated_agreement.filename})
                            </button>
                            {typeof client.deleteSalesOpsFile === 'function' &&
                              (isSysAdmin || (step.can_act && !step.done && !state.cancelled)) && (
                                <button
                                  type="button"
                                  data-testid="sales-ops-delete-generated_agreement"
                                  disabled={isBusy}
                                  onClick={() => handleDeleteSlotFile('06', 'generated_agreement', 'FM.060 Sponsor Sözleşmesi', 0)}
                                  className={dangerCls}
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                  Sil
                                </button>
                              )}
                          </>
                        )}
                      </div>
                    </div>
                  )}

                  {/* ==================== STEP 07 (SIGNED AGREEMENT) ==================== */}
                  {step.key === '07' && !step.locked && (
                    <div className="space-y-2.5">
                      {step.data?.returned_from_08 && (
                        <div
                          data-testid="sales-ops-step-07-returned-banner"
                          className="rounded border border-orange-300 bg-orange-50 px-3 py-2 text-[11px] text-orange-950 space-y-0.5"
                        >
                          <p className="font-semibold">08. adımdan (Çift Sevkiyat Onayı) düzeltmeye iade edildi:</p>
                          <p>{step.data.returned_from_08.reason}</p>
                          <p className="text-orange-700">{fmtAudit(step.data.returned_from_08)}</p>
                        </div>
                      )}
                      {renderUploadSlot('07', 'signed_agreement', 'İmzalı Sponsor Sözleşmesi (PDF / Görüntü) *', step.can_act)}
                      {step.can_act && files.signed_agreement && step.data?.returned_from_08 && (
                        <button
                          type="button"
                          disabled={isBusy}
                          className={primaryCls}
                          onClick={() =>
                            runAction(
                              's07-resubmit',
                              () => client.submitSalesOpsStep(sample.id, '07', { revision: state.revision }),
                              '07. adım güncellendi; 08. adım (Çift Sevkiyat Onayı) tekrar açıldı.',
                            )
                          }
                        >
                          Düzeltildi — 07. Adımı Yeniden Tamamla →
                        </button>
                      )}
                    </div>
                  )}

                  {/* ==================== STEP 08 (DUAL SHIPMENT APPROVAL) ==================== */}
                  {step.key === '08' && !step.locked && (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        {[
                          ['receiving', 'GLP Numune Kabul Sorumlusu', step.can_sign_receiving],
                          ['tby', 'GLP Test Birim Yöneticisi', step.can_sign_tby],
                        ].map(([slot, lbl, canSign]) => {
                          const signed = step.data?.approvals?.[slot];
                          return (
                            <div key={slot} className={`rounded border p-2.5 space-y-1.5 ${signed ? 'border-emerald-200 bg-emerald-50/50' : 'border-slate-200 bg-white'}`}>
                              <div className="font-semibold text-slate-800">{lbl}</div>
                              {signed ? (
                                <p className="text-[11px] text-emerald-800">✓ Onaylandı · {fmtAudit(signed)}</p>
                              ) : (
                                <p className="text-[11px] text-slate-500">Onay bekleniyor</p>
                              )}
                              {canSign && (
                                <button
                                  type="button"
                                  data-testid={`sales-ops-approve-08-${slot}`}
                                  disabled={isBusy}
                                  className={greenCls}
                                  onClick={() =>
                                    runAction(
                                      `s08-${slot}`,
                                      () => client.submitSalesOpsStep(sample.id, '08', {
                                        revision: state.revision,
                                        approval_slot: slot,
                                        reason: s08Form.reason,
                                      }),
                                      `${lbl} sevkiyat onayı kaydedildi.`,
                                    )
                                  }
                                >
                                  Sevkiyatı Onayla
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      {step.can_return && (
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            className={`${inputCls} flex-1`}
                            placeholder="Onay notu veya 07. adıma iade gerekçesi…"
                            value={s08Form.reason}
                            onChange={(e) => setS08Form({ ...s08Form, reason: e.target.value })}
                          />
                          <button
                            type="button"
                            disabled={isBusy || s08Form.reason.trim().length < 3}
                            className={dangerCls}
                            onClick={() =>
                              runAction(
                                's08-return',
                                () => client.submitSalesOpsStep(sample.id, '08', {
                                  revision: state.revision,
                                  decision: 'RETURN',
                                  reason: s08Form.reason,
                                }),
                                'Sevkiyat dosyası 07. adıma iade edildi.',
                              )
                            }
                          >
                            Düzeltmeye İade Et
                          </button>
                        </div>
                      )}
                    </div>
                  )}

                  {/* ==================== STEP 09 (SPLIT CARGO PHOTOS & AUTO-DATED EDIRNE RECEIPT) ==================== */}
                  {step.key === '09' && !step.locked && (
                    <div className="space-y-3">
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                        {renderUploadSlot('09', 'shipment_photo_inside', 'Kargo İç Görsel *', step.can_act && !step.done && !step.data?.edirne_receipt)}
                        {renderUploadSlot('09', 'shipment_photo_outside', 'Kargo Dış Görsel *', step.can_act && !step.done && !step.data?.edirne_receipt)}
                      </div>
                      {files.shipment_photo && (
                        <div className="text-[11px] text-slate-500 flex items-center gap-2">
                          <span>Önceki tekli kargo fotoğrafı:</span>
                          {renderFileBadge(
                            'shipment_photo',
                            'Kargo Fotoğrafı',
                            files.shipment_photo,
                            0,
                            false,
                            typeof client.deleteSalesOpsFile === 'function' &&
                              (isSysAdmin || (step.can_act && !step.done && !step.data?.edirne_receipt && !state.cancelled))
                              ? () => handleDeleteSlotFile('09', 'shipment_photo', 'Kargo Fotoğrafı', 0)
                              : null,
                          )}
                        </div>
                      )}
                      {step.can_act && (files.shipment_photo_inside || files.shipment_photo_outside || files.shipment_photo) && !notesHidden && (
                        <div className="flex flex-wrap items-center gap-2">
                          <input className={`${inputCls} flex-1`} placeholder="Kargo takip / paket notu (opsiyonel)"
                            value={s09Form.cargo_note} onChange={(e) => setS09Form({ ...s09Form, cargo_note: e.target.value })} />
                          <button type="button" disabled={isBusy} className={btnCls}
                            onClick={() => runAction('s09-note', () => client.submitSalesOpsStep(sample.id, '09', { revision: state.revision, cargo_note: s09Form.cargo_note }), '09. adım kargo notu kaydedildi.')}>
                            Notu Kaydet
                          </button>
                        </div>
                      )}

                      <div className="rounded border border-slate-200 bg-slate-50 px-3 py-2 space-y-1.5">
                        <p className="text-[11px] font-semibold text-slate-700">Edirne Fiziksel Teslim Kaydı (GLP Numune Kabul)</p>
                        {step.data?.edirne_receipt ? (
                          <p className="text-[11px] text-emerald-800">Teslim alındı · {fmtAudit(step.data.edirne_receipt)}</p>
                        ) : step.can_record_edirne_receipt ? (
                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              data-testid="sales-ops-edirne-receipt-btn"
                              disabled={isBusy}
                              className={greenCls}
                              onClick={() =>
                                runAction(
                                  's09-edirne',
                                  () => client.submitSalesOpsStep(sample.id, '09', {
                                    revision: state.revision,
                                    approval_slot: 'edirne_receipt',
                                  }),
                                  'Edirne fiziksel teslimi bugünün tarihiyle otomatik kaydedildi; Adım 11 (TRM Teknik Kabul) açıldı.',
                                )
                              }
                            >
                              Edirne’de Teslim Aldım
                            </button>
                            <span className="text-[11px] text-slate-500">Tarih tıklandığı anda sistem tarafından otomatik kaydedilir.</span>
                          </div>
                        ) : (
                          <p className="text-[11px] text-slate-500">Henüz Edirne teslim kaydı girilmedi.</p>
                        )}
                      </div>
                    </div>
                  )}

                  {/* ==================== STEP 10 (INVOICE & FINAL PAYMENT GATE) ==================== */}
                  {step.key === '10' && !step.locked && (
                    financialsHidden ? (
                      <p className="text-[11px] text-slate-500" data-testid="sales-ops-step-10-redacted">
                        Ödeme ve fatura bilgileri yetki kapsamınız gereği gizlidir.
                      </p>
                    ) : (
                    <div className="space-y-3">
                      {step.data?.payment_completed && (
                        <div className="rounded border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-[11px] font-semibold text-emerald-800">
                          ✓ Tam ödeme tamamlandı — Laboratuvar sekmesinde Taslak Rapor (Adım 15) gönderimine açık.
                        </div>
                      )}
                      {renderUploadSlot('10', 'invoice_file', 'Fatura Dosyası (PDF / Görüntü — Tam Ödeme İçin Zorunlu) *', step.can_act)}
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Güncel Ödeme Durumu *</span>
                          <select className={inputCls} disabled={!step.can_act} value={s10Form.payment_status}
                            onChange={(e) => setS10Form({ ...s10Form, payment_status: e.target.value })}>
                            <option value="">Seçiniz</option>
                            <option value="Ödeme yapıldı.">Ödeme yapıldı.</option>
                            <option value="Ön ödeme alındı">Ön ödeme alındı</option>
                            <option value="Ödeme yapılmadı.">Ödeme yapılmadı.</option>
                          </select>
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Fatura No (opsiyonel)</span>
                          <input className={`${inputCls} font-mono`} disabled={!step.can_act} value={s10Form.invoice_no}
                            onChange={(e) => setS10Form({ ...s10Form, invoice_no: e.target.value })} />
                        </label>
                        <label className="block">
                          <span className="block text-[11px] text-slate-500 mb-0.5">Toplam / Kalan Tutar</span>
                          <input className={`${inputCls} font-mono`} disabled={!step.can_act} value={s10Form.final_payment_amount}
                            onChange={(e) => setS10Form({ ...s10Form, final_payment_amount: e.target.value })} />
                        </label>
                      </div>
                      {step.can_act && (
                        <div className="flex flex-wrap gap-2">
                          <button
                            type="button"
                            disabled={isBusy}
                            className={btnCls}
                            onClick={() =>
                              runAction(
                                's10-partial',
                                () => client.submitSalesOpsStep(sample.id, '10', {
                                  revision: state.revision,
                                  ...s10Form,
                                  payment_completed: false,
                                }),
                                'Kısmi ödeme / fatura taslağı kaydedildi.',
                              )
                            }
                          >
                            Taslak / Kısmi Ödeme Kaydet
                          </button>
                          <button
                            type="button"
                            data-testid="sales-ops-submit-10"
                            disabled={isBusy || !files.invoice_file}
                            className={greenCls}
                            onClick={() =>
                              runAction(
                                's10-done',
                                () => client.submitSalesOpsStep(sample.id, '10', {
                                  revision: state.revision,
                                  ...s10Form,
                                  payment_status: s10Form.payment_status || 'Ödeme yapıldı.',
                                  payment_completed: true,
                                }),
                                'Ödeme Tamamlandı işaretlendi — Koray Taslak Rapor (Adım 15) gönderimi açıldı.',
                              )
                            }
                          >
                            Ödeme Tamamlandı (Taslak Raporu Aç)
                          </button>
                        </div>
                      )}
                    </div>
                    )
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ol>

      {preview && (
        <div
          data-testid="sales-ops-file-preview-modal"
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
                {(preview.type === 'application/pdf' || preview.type.startsWith('image/')) && (
                  <a className={btnCls} href={preview.url} target="_blank" rel="noopener noreferrer">
                    Yeni Sekmede Aç
                  </a>
                )}
                <a className={btnCls} href={preview.url} download={preview.filename}>
                  <FileDown className="w-3.5 h-3.5" /> İndir
                </a>
                <button
                  type="button"
                  data-testid="sales-ops-preview-close"
                  className={btnCls}
                  onClick={() => setPreview(null)}
                >
                  <X className="w-3.5 h-3.5" /> Kapat
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-auto bg-slate-100/70 p-4">
              {preview.type.startsWith('image/') ? (
                <img
                  src={preview.url}
                  alt={preview.label}
                  className="mx-auto max-h-[75vh] max-w-full object-contain rounded border border-slate-200 bg-white shadow-xs"
                />
              ) : preview.type === 'application/pdf' || /\.pdf$/i.test(preview.filename || '') ? (
                <iframe
                  src={preview.url}
                  title={preview.filename || preview.label}
                  className="h-[75vh] w-full rounded border border-slate-200 bg-white"
                />
              ) : (
                <div className="rounded-lg border border-slate-200 bg-white p-6 text-center space-y-2">
                  <p className="text-xs text-slate-700">
                    Bu dosya türü tarayıcı içinde doğrudan önizlenemiyor; indirerek görüntüleyebilirsiniz.
                  </p>
                  <a className={primaryCls} href={preview.url} download={preview.filename}>
                    <FileDown className="w-3.5 h-3.5" /> Dosyayı İndir
                  </a>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
