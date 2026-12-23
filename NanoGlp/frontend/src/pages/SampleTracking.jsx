import AnimalOrder from '../components/AnimalOrder';
import SalesOpsWorkflow from '../components/SalesOpsWorkflow';
import LabOpsWorkflow from '../components/LabOpsWorkflow';
import AcuteStudyForms from '../components/AcuteStudyForms';
import FilterDropdown from '../components/FilterDropdown';
import DateRangeFilter from '../components/DateRangeFilter';
import { AddQuoteSampleModal, AddRequestedTestModal, WithdrawTestModal } from '../components/QuoteHierarchyModals';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowLeft, ArrowUpDown, Briefcase, Building2, Calendar, Check, ChevronDown, ChevronRight, CornerDownRight, Eye, FileDown, FileText, History, Loader2, Lock, MinusCircle, MoreHorizontal, Plus, Trash2, UploadCloud, UserCheck, X } from 'lucide-react';
import * as sampleApi from '../services/api';
import {
  getSamples,
  getSample,
  createSample,
  updateSample,
  deleteSample,
  resetAllOperationalData,
  planSample,
  sampleWorkflowAction,
  downloadSampleStudyPlan,
  getSampleDocuments,
  uploadSampleDocuments,
  downloadTiisTestSource,
  reviewTiisTestMark,
  extractError,
  extractBlobError,
} from '../services/api';
import { getUserRoles, useAuth } from '../state/AuthContext';
import { usePreferences } from '../state/PreferencesContext';
import {
  defaultDraftEntryType,
  formatDraftVariance,
  getFacilityTodayIso,
  isFutureDraftDate,
  isPastDraftDate,
  isTodayDraftDate,
} from '../utils/draftReportDate';
import { getLifecycleBadge, hasProtocolCapability } from '../utils/protocolReadiness';
import {
  buildSalesManagerOptions,
  buildStudyDirectorOptions,
  normalizePersonKey,
  normalizeSalesManagerKey,
} from '../utils/salesManagerFilter';
import {
  DATE_FILTER_MODES,
  buildSponsorOptions,
  compareSamplesByQuoteGroup,
  formatQuotePillLabel,
  getSampleSponsorName,
  matchesDateRange,
  matchesQuoteFilter,
  normalizeSearchText,
  normalizeSponsorKey,
} from '../utils/sampleTrackingFilters';
import { formatTentativeMonthRange, getDefaultDrawerTab } from '../utils/labDrawerHelpers';


const fmtD = (iso) => {
  if (!iso) return '—';
  const [y, m, d] = String(iso).slice(0, 10).split('-');
  return d && m && y ? `${d}.${m}.${y}` : '—';
};

const STATUS_META = {
  EXPECTED: { label: 'Beklenen', dot: 'bg-amber-400' },
  PLANNED: { label: 'Planlanan', dot: 'bg-blue-500' },
  ONGOING: { label: 'Devam eden', dot: 'bg-emerald-500' },
  COMPLETED: { label: 'Biten', dot: 'bg-slate-400' },
  CANCELLED: { label: 'İptal', dot: 'bg-red-400' },
};
const STATUS_ORDER = ['ONGOING', 'PLANNED', 'EXPECTED', 'COMPLETED', 'CANCELLED'];

function trackingTestNames(sample) {
  const confirmed = [
    sample.requested_test_label,
    ...(sample.test_records || []).map((test) => test.requested_test_label),
  ].filter(Boolean);
  const readFromDocument = (sample.document_requested_tests || [])
    .filter((test) => test.mark_status === 'CHECKED')
    .map((test) => test.display_label || test.raw_label || test.name)
    .filter(Boolean);
  const names = confirmed.length ? confirmed : readFromDocument;
  return [...new Set(names.length ? names : [sample.requested_analysis].filter(Boolean))];
}


const OPERATIONAL_STATUS_LABELS = new Map([
  ['DRAFT', 'Taslak — plan onayı bekleniyor'],
  ['APPROVED', 'Onaylı'],
  ['IN_PROGRESS', 'Devam ediyor'],
  ['REPORTING', 'Raporlama'],
  ['COMPLETED', 'Tamamlandı'],
  ['CANCELLED', 'İptal edildi'],
]);

function OperationalStudyStatus({ study }) {
  const label = !study?.id
    ? 'Bağlı çalışma bulunmuyor'
    : OPERATIONAL_STATUS_LABELS.get(study.status) || `Bilinmeyen durum${study.status ? ` (${study.status})` : ''}`;
  return (
    <div data-testid="operational-study-status" className="mt-2 text-xs text-slate-700">
      <p>Operasyonel plan / çalışma durumu: <strong>{label}</strong></p>
      {study?.id && (
        <p className="mt-0.5 text-[11px] text-slate-500">
          {study.has_schedule === true ? 'Takvim oluşturulmuş' : study.has_schedule === false ? 'Takvim oluşturulmamış' : 'Takvim bilgisi bulunmuyor'}
        </p>
      )}
    </div>
  );
}

const Dot = ({ cls }) => <span className={`inline-block w-1.5 h-1.5 rounded-full shrink-0 ${cls}`} />;

const inputCls =
  'w-full border border-slate-300 rounded px-2 py-1.5 text-xs bg-white focus:outline-none focus:ring-1 focus:ring-blue-600 disabled:bg-slate-50';

const ghostBtn =
  'inline-flex items-center gap-1.5 border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-40 disabled:hover:bg-white rounded px-2.5 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap';

const blankToNull = (v) => (v === '' || v === undefined ? null : v);


const DOC_ACCEPT = ['pdf', 'png', 'jpg', 'jpeg', 'xlsx', 'txt', 'csv'];

function UnifiedStepCard({ stepNo, title, roleLabel, done = false, actions = null, testId, children }) {
  const borderCls = done ? 'border-emerald-200 bg-emerald-50/25' : 'border-slate-200 bg-white';
  const badgeCls = done ? 'bg-emerald-600 text-white' : 'bg-slate-800 text-white';
  return (
    <li data-testid={testId} className={`rounded-lg border ${borderCls} transition`}>
      <div className="px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/80">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${badgeCls}`}>
            {done ? <Check className="w-3 h-3" /> : stepNo}
          </span>
          <div className="flex flex-wrap items-center gap-1.5 min-w-0">
            <span className="font-mono text-[11px] font-bold text-slate-700">{stepNo}</span>
            <h4 className="text-xs font-semibold text-slate-900">{title}</h4>
          </div>
        </div>
        {actions && <div className="flex items-center gap-2 shrink-0">{actions}</div>}
      </div>
      <div className="px-3.5 py-3 space-y-3 text-xs">{children}</div>
    </li>
  );
}

function RequestCodeEditor({ sample, t, onSaved }) {
  const [code, setCode] = useState(sample.request_code || '');
  const [savingCode, setSavingCode] = useState(false);
  const [error, setError] = useState('');
  const canEdit = Boolean(sample.sample_permissions?.can_edit_request_code) && !sample.parent_sample_id;

  useEffect(() => {
    setCode(sample.request_code || '');
  }, [sample.id, sample.request_code]);

  async function save(event) {
    event.preventDefault();
    setSavingCode(true);
    setError('');
    try {
      const { data } = await sampleApi.updateSampleRequestCode(sample.id, code.trim());
      setCode(data.request_code || '');
      onSaved(data);
    } catch (err) {
      setError(extractError(err, t('Talep kodu kaydedilemedi.', 'Could not save the request code.')));
    } finally {
      setSavingCode(false);
    }
  }

  if (!canEdit || !sample.request_code) return null;
  return (
    <Section title={t('Talep kodu', 'Request code')}>
      <form onSubmit={save} className="flex flex-wrap items-end gap-2">
        <label className="space-y-1 text-xs text-slate-600">
          <span>{t('Talep kodu (ör. TLP2026-095)', 'Request code (e.g. TLP2026-095)')}</span>
          <input className={`${inputCls} font-mono`} value={code} maxLength={100}
            onChange={(event) => setCode(event.target.value.toUpperCase())} required />
        </label>
        <button type="submit" className={ghostBtn}
          disabled={savingCode || !code.trim() || code.trim() === sample.request_code}>
          {t('Talep kodunu kaydet', 'Save request code')}
        </button>
      </form>
      {error && <p role="alert" className="mt-2 text-xs text-red-700">{error}</p>}
    </Section>
  );
}

function StudyCodeAssignment({ sample, t, onSaved }) {
  const [code, setCode] = useState(sample.official_study_code || '');
  const [savingCode, setSavingCode] = useState(false);
  const [error, setError] = useState('');
  const canAssign = Boolean(sample.sample_permissions?.can_assign_study_code);

  async function save(event) {
    event.preventDefault();
    setSavingCode(true);
    setError('');
    try {
      const { data } = await sampleApi.assignSampleStudyCode(sample.id, code.trim());
      setCode(data.official_study_code);
      onSaved(data);
    } catch (err) {
      setError(extractError(err, t('Çalışma kodu kaydedilemedi.', 'Could not save the study code.')));
    } finally {
      setSavingCode(false);
    }
  }

  if (!sample.request_code || sample.request_only) return null;
  return (
    <Section title={t('Çalışma kodu', 'Study code')}>
      {canAssign ? (
        <form onSubmit={save} className="flex flex-wrap items-end gap-2">
          <label className="space-y-1 text-xs text-slate-600">
            <span>{t('Resmî çalışma kodu', 'Official study code')}</span>
            <input className={`${inputCls} font-mono`} value={code} maxLength={100}
              onChange={(event) => setCode(event.target.value.toUpperCase())} required />
          </label>
          <button type="submit" className={ghostBtn}
            disabled={savingCode || !code.trim() || code.trim() === sample.official_study_code}>
            {t('Çalışma kodunu kaydet', 'Save study code')}
          </button>
        </form>
      ) : <p className="font-mono text-xs text-slate-800">{sample.official_study_code || '—'}</p>}
      {sample.study_code_pending && <p className="mt-2 text-xs text-amber-800">
        {t('Planlama ve belge üretimi için GLPtoTLP yetkili kullanıcı (veya Sistem Yöneticisi) çalışma kodunu atamalıdır.',
          'An authorized GLPtoTLP user (or System Admin) must assign a study code before planning and document generation.')}
      </p>}
      {error && <p role="alert" className="mt-2 text-xs text-red-700">{error}</p>}
    </Section>
  );
}


function DocUpload({
  busy,
  onFiles,
  compact = false,
  result,
  docs,
  canApplyDiff,
  onApplyDiff,
  draftMode = false,
  draftResult = null,
  onRemoveDraftFile = null,
  draftConflicts = [],
  onApplyDraftConflict = null,
  draftDocRole = 'quote_pdf',
  onDraftDocRoleChange = null,
  draftPreviews = {},
  onPreviewDraftFile = null,
}) {
  const { t } = usePreferences();
  const inputRef = useRef(null);
  const quoteInputRef = useRef(null);
  const approvalInputRef = useRef(null);
  const [drag, setDrag] = useState(false);
  const pick = (list, roleOverride = null) => {
    const files = Array.from(list || []);
    if (files.length) onFiles(files, roleOverride);
  };

  if (draftMode) {
    const allDocs = draftResult?.documents || [];
    const draftSlots = [
      {
        role: 'quote_pdf',
        label: t('Teklif Formu / PDF’i', 'Quotation Form / PDF'),
        ref: quoteInputRef,
      },
      {
        role: 'customer_approval',
        label: t('Müşteri Onay Beyanı (Sözleşme / Mail Görüntüsü)', 'Customer Approval (Contract / Email Screenshot)'),
        ref: approvalInputRef,
      },
    ];
    return (
      <div className="mb-4 space-y-2" data-testid="new-record-quote-upload">
        <p className="text-xs font-medium text-slate-900">
          {t('Teklif PDF’i ve Müşteri Onay Beyanını Yükleyin', 'Upload Quotation PDF and Customer Approval')}
        </p>
        {draftSlots.map((slot) => {
          const slotDocs = allDocs.filter((d) => d.doc_role === slot.role || (!d.doc_role && slot.role === 'quote_pdf'));
          const latestOk = [...slotDocs].reverse().find((d) => d.ok);
          const hasPreview = Boolean(latestOk && onPreviewDraftFile && draftPreviews?.[latestOk.file_id]);
          return (
            <div
              key={slot.role}
              data-testid={`draft-slot-${slot.role}`}
              className="rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2.5 space-y-1.5"
            >
              <input
                ref={slot.ref}
                type="file"
                multiple
                data-testid={`draft-upload-${slot.role}`}
                aria-label={slot.label}
                accept=".pdf,.png,.jpg,.jpeg,.xlsx,.txt,.csv"
                className="hidden"
                onChange={(e) => {
                  pick(e.target.files, slot.role);
                  e.target.value = '';
                }}
              />
              <div className="flex items-center justify-between gap-3">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="text-xs font-medium text-slate-800">{slot.label}</div>
                  {slotDocs.length === 0 ? (
                    <span className="block text-[11px] text-slate-400">{t('Yüklenmedi', 'Not uploaded')}</span>
                  ) : (
                    <div className="space-y-1">
                      {slotDocs.map((d) => (
                        <div key={`${d.filename}-${d.file_id}`} className="flex items-center gap-2 text-[11px] min-w-0">
                          <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${d.ok ? 'bg-emerald-500' : 'bg-red-500'}`} />
                          <span className="font-mono text-slate-900 truncate min-w-0" title={d.filename}>{d.filename}</span>
                          {!d.ok && d.error && <span className="text-red-700 shrink-0">{d.error}</span>}
                          {onRemoveDraftFile && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => onRemoveDraftFile(d.file_id)}
                              className="text-[11px] text-slate-500 hover:text-red-700 disabled:opacity-40 shrink-0"
                            >
                              {t('Kaldır', 'Remove')}
                            </button>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    type="button"
                    data-testid={latestOk ? `draft-doc-preview-${latestOk.file_id}` : `draft-slot-preview-${slot.role}`}
                    disabled={busy || !hasPreview}
                    title={hasPreview ? `${slot.label} önizle` : 'Önizlemek için önce dosya yükleyin'}
                    onClick={() => latestOk && onPreviewDraftFile && onPreviewDraftFile(latestOk.file_id, slot.label)}
                    className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1.5 text-xs font-medium transition disabled:opacity-40 disabled:cursor-not-allowed ${
                      hasPreview
                        ? 'border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100'
                        : 'border-slate-200 bg-white text-slate-500'
                    }`}
                  >
                    <Eye className="w-3.5 h-3.5" />
                    <span>{t('Önizle', 'Preview')}</span>
                  </button>
                  <button
                    type="button"
                    data-testid={`draft-select-btn-${slot.role}`}
                    disabled={busy}
                    onClick={() => slot.ref.current?.click()}
                    className="inline-flex items-center gap-1.5 border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-50 rounded px-2.5 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap"
                  >
                    {busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <UploadCloud className="w-3.5 h-3.5 text-slate-500" />}
                    <span>{latestOk ? t('Yeni Sürüm', 'Replace') : t('Dosya Seç', 'Choose File')}</span>
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className={compact ? 'mb-4' : 'px-6 py-4 border-b border-slate-200 bg-slate-50/60'} data-testid="sample-doc-upload">
      <input
        ref={inputRef}
        type="file"
        multiple
        accept=".pdf,.png,.jpg,.jpeg,.xlsx,.txt,.csv"
        className="hidden"
        onChange={(e) => {
          pick(e.target.files);
          e.target.value = '';
        }}
      />
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          pick(e.dataTransfer.files);
        }}
        className={`border border-dashed rounded-lg px-4 ${compact ? 'py-2.5' : 'py-3.5'} flex flex-wrap items-center justify-between gap-3 ${
          drag ? 'border-slate-900 bg-white' : 'border-slate-300 bg-white'
        }`}
      >
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium text-slate-900">
            {draftMode
              ? 'Teklif PDF’i ve Müşteri Onay Beyanını Yükleyin'
              : compact
              ? 'Belgeden Doldur (TIIS / CoA / MSDS PDF)'
              : 'TIIS / CoA / MSDS Belgelerini Yükle'}
          </p>
          <p className="text-[11px] text-slate-500 mt-0.5">
            {draftMode
              ? 'Teklif PDF’i ve müşteri onayını içeren sözleşme veya mail görüntüsünü seçin.'
              : 'Lot / Seri No, SKT, Üretim Tarihi, Saklama Koşulu, Sponsor, Test Maddesi ve çözücüler belgeden otomatik okunarak boş alanlara yazılır.'}
          </p>
          {draftMode && onDraftDocRoleChange && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <span className="text-[11px] text-slate-600 font-medium">Yüklenecek belge türü:</span>
              <select
                aria-label="Yüklenecek belge türü"
                className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
                value={draftDocRole}
                onChange={(e) => onDraftDocRoleChange(e.target.value)}
              >
                <option value="quote_pdf">Teklif PDF’i</option>
                <option value="customer_approval">Müşteri Onay Beyanı (Sözleşme / Mail Görüntüsü)</option>
              </select>
            </div>
          )}
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => inputRef.current?.click()}
          className="inline-flex items-center gap-1.5 border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-50 rounded px-2.5 py-1.5 text-xs font-medium text-slate-700 whitespace-nowrap"
        >
          {busy ? <Loader2 className="w-3 h-3 animate-spin" /> : <UploadCloud className="w-3.5 h-3.5 text-slate-500" />}
          {busy ? (draftMode ? 'Dosya ekleniyor…' : 'Belge okunuyor…') : 'Belge Seç'}
        </button>
      </div>

      {draftMode && draftResult && (draftResult.documents?.length > 0) && (
        <div className="mt-3 border border-slate-200 bg-white rounded-lg text-xs divide-y divide-slate-100">
          {draftResult.documents.map((d) => (
            <div key={`${d.filename}-${d.file_id}`} className="px-3 py-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-x-2 min-w-0">
                <span className={`w-1.5 h-1.5 rounded-full ${d.ok ? 'bg-emerald-500' : 'bg-red-500'}`} />
                <span className="font-mono text-slate-900">{d.filename}</span>
                {d.ok ? <span className="text-slate-500">{d.category_label || 'GLP belgesi'}</span> : <span className="text-red-700">{d.error}</span>}
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {onPreviewDraftFile && draftPreviews?.[d.file_id] && (
                  <button
                    type="button"
                    data-testid={`draft-doc-preview-${d.file_id}`}
                    disabled={busy}
                    onClick={() => onPreviewDraftFile(d.file_id, d.category_label || d.filename)}
                    className="inline-flex items-center gap-1 rounded border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700 hover:bg-blue-100 disabled:opacity-40"
                  >
                    <Eye className="w-3 h-3" />
                    <span>{t('Önizle', 'Preview')}</span>
                  </button>
                )}
                {onRemoveDraftFile && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => onRemoveDraftFile(d.file_id)}
                    className="text-[11px] text-slate-500 hover:text-red-700 disabled:opacity-40"
                  >
                    {t('Kaldır', 'Remove')}
                  </button>
                )}
              </div>
            </div>
          ))}
          {draftResult.extracted_fields?.length > 0 && (
            <div className="px-3 py-2">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500 mb-1">
                {t('Belgeden okunan alanlar', 'Fields read from documents')}
              </p>
              <ul className="space-y-0.5">
                {draftResult.extracted_fields.map((item) => (
                  <li key={`${item.field}-${item.source_filename || ''}`} className="flex flex-wrap items-center gap-x-2 text-slate-700">
                    <span className="text-slate-500">{item.label}:</span>
                    <span className="font-mono text-slate-900">{String(item.value)}</span>
                    {item.source_filename && <span className="text-[11px] text-slate-400">← {item.source_filename}</span>}
                    {item.section === 'trm' && (
                      <span className="text-[10px] rounded border border-slate-200 bg-slate-50 px-1 py-0.5 text-slate-500">
                        {t('Kaydet ile eklenecek', 'Attached on save')}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {draftResult.requested_tests?.length > 0 && (
            <div className="px-3 py-2">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500 mb-1">
                {t('Belgeden okunan testler')} ({draftResult.requested_tests.length})
              </p>
              <ul className="space-y-0.5">
                {draftResult.requested_tests.map((rt, idx) => (
                  <li key={`${rt.display_label || idx}-${idx}`} className="flex flex-wrap items-center gap-x-2 text-slate-700">
                    <span className="font-medium text-slate-900">{rt.display_label || rt.name}</span>
                    {rt.source_page && <span className="font-mono text-[10px] text-slate-400">Sayfa {rt.source_page}</span>}
                    {rt.mark_status === 'UNCLEAR' && (
                      <span className="text-[10px] font-semibold text-orange-700">İşaret okunamadı · Teyit bekliyor</span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {draftConflicts?.length > 0 && (
            <div className="px-3 py-2">
              <p className="text-[11px] font-medium uppercase tracking-wider text-amber-700 mb-1">
                {t('Formdaki manuel değer korundu — belge farklı', 'Manual form value kept — document differs')}
              </p>
              <ul className="space-y-1">
                {draftConflicts.map((c) => (
                  <li key={c.field} className="flex flex-wrap items-center gap-x-2 text-slate-700">
                    <span className="text-slate-500">{c.label}:</span>
                    <span className="font-mono">{String(c.current)}</span>
                    <span className="text-slate-400">→ belge:</span>
                    <span className="font-mono text-slate-900">{String(c.document_value)}</span>
                    {onApplyDraftConflict && (
                      <button type="button" onClick={() => onApplyDraftConflict(c)} className="text-blue-700 hover:underline">
                        Belgedeki değeri uygula
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {draftResult.ok_count > 0 && !(draftResult.extracted_fields?.length) && !(draftResult.requested_tests?.length) && (
            <p className="px-3 py-2 text-slate-500">
              {t('Belgelerden otomatik doldurulacak yapılandırılmış alan okunamadı; Kaydet ile belgeler yine de kayda eklenecektir.',
                'No structured fields were extracted; documents will still be attached on save.')}
            </p>
          )}
          <p className="px-3 py-2 text-[11px] text-slate-500 bg-slate-50/70">
            {t('Doldurulan alanları aşağıda kontrol edip düzenleyebilirsiniz; Kaydet’e bastığınızda kayıt ve belgeler birlikte kaydedilir.',
              'Review and edit the filled fields below; clicking Save stores the record and documents together.')}
          </p>
        </div>
      )}

      {!compact && docs?.length > 0 && !result && (
        <ul className="mt-2.5 space-y-1">
          {docs.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-x-2 text-[11px] text-slate-600">
              <span className={`w-1.5 h-1.5 rounded-full ${d.status === 'FAILED' ? 'bg-red-500' : d.status === 'NEEDS_REVIEW' ? 'bg-amber-400' : 'bg-emerald-500'}`} />
              <span className="font-mono text-slate-800">{d.filename}</span>
              <span>{d.category_label || '—'}</span>
            </li>
          ))}
        </ul>
      )}

      {result && (
        <div className="mt-3 border border-slate-200 bg-white rounded-lg text-xs divide-y divide-slate-100">
          {result.documents.map((d) => (
            <div key={`${d.filename}-${d.id || 'x'}`} className="px-3 py-2 flex flex-wrap items-center gap-x-2">
              <span className={`w-1.5 h-1.5 rounded-full ${d.ok ? 'bg-emerald-500' : 'bg-red-500'}`} />
              <span className="font-mono text-slate-900">{d.filename}</span>
              {d.ok ? <span className="text-slate-500">{d.category_label || 'GLP belgesi'}</span> : <span className="text-red-700">{d.error}</span>}
            </div>
          ))}
          {result.applied.length > 0 && (
            <div className="px-3 py-2">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500 mb-1">Otomatik doldurulan alanlar</p>
              <ul className="space-y-0.5">
                {result.applied.map((a) => (
                  <li key={a.field} className="flex flex-wrap gap-x-2 text-slate-700">
                    <span className="text-slate-500">{a.label}:</span>
                    <span className="font-mono text-slate-900">{String(a.value)}</span>
                    <span className="text-[11px] text-slate-400">← {a.source_filename}</span>
                  </li>
                ))}
              </ul>
              {result.propagated_to?.length > 0 && (
                <p className="mt-1 text-[11px] text-slate-500">
                  {t(
                    `Ortak numune: ${result.propagated_to.join(', ')} kayıtlarının boş alanlarına da yayıldı.`,
                    `Shared sample: empty fields were also filled in ${result.propagated_to.join(', ')}.`,
                  )}
                </p>
              )}
            </div>
          )}
          {result.requested_tests?.length > 0 && (
            <div className="px-3 py-2">
              <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500 mb-1">
                {t('Belgeden okunan testler')} ({result.requested_tests.length})
              </p>
              <ul className="space-y-0.5">
                {result.requested_tests.map((rt, idx) => (
                  <li key={`${rt.display_label || idx}-${idx}`} className="flex flex-wrap items-center gap-x-2 text-slate-700">
                    <span className="font-medium text-slate-900">{rt.display_label || rt.name}</span>
                    {rt.source_page && <span className="font-mono text-[10px] text-slate-400">Sayfa {rt.source_page}</span>}
                    {rt.mark_status === 'UNCLEAR' && (
                      <span className="text-[10px] font-semibold text-orange-700">İşaret okunamadı · Teyit bekliyor</span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {result.applied.length === 0 && result.differences.length === 0 && !(result.requested_tests?.length > 0) && result.ok_count > 0 && (
            <p className="px-3 py-2 text-slate-500">Belgelerden doldurulacak yeni bir alan bulunamadı (alanlar zaten dolu veya belgede yok).</p>
          )}
          {result.differences.length > 0 && (
            <div className="px-3 py-2">
              <p className="text-[11px] font-medium uppercase tracking-wider text-amber-700 mb-1">Kayıt ile belge farklı — ezilmedi</p>
              <ul className="space-y-1">
                {result.differences.map((d) => (
                  <li key={d.field} className="flex flex-wrap items-center gap-x-2 text-slate-700">
                    <span className="text-slate-500">{d.label}:</span>
                    <span className="font-mono">{String(d.current)}</span>
                    <span className="text-slate-400">→ belge:</span>
                    <span className="font-mono text-slate-900">{String(d.document_value)}</span>
                    {canApplyDiff(d.field) && (
                      <button type="button" onClick={() => onApplyDiff(d)} className="text-blue-700 hover:underline">
                        Belgedeki değeri uygula
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Section({ title, hint, children, actions }) {
  const { t } = usePreferences();
  return (
    <section className="border-b border-slate-200 px-6 py-5">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div>
          <h4 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{t(title)}</h4>
          {hint && <p className="text-[11px] text-slate-400 mt-0.5">{t(hint)}</p>}
        </div>
        <div className="flex items-center gap-2 shrink-0">{actions}</div>
      </div>
      {children}
    </section>
  );
}

function Field({ label, value, mono = false, wide = false }) {
  const { t } = usePreferences();
  return (
    <div className={wide ? 'col-span-2' : ''}>
      <dt className="text-[11px] text-slate-500">{t(label)}</dt>
      <dd className={`text-xs text-slate-900 mt-0.5 break-words ${mono ? 'font-mono tabular-nums' : ''}`}>
        {value === null || value === undefined || value === '' ? <span className="text-slate-300">—</span> : typeof value === 'string' ? t(value) : value}
      </dd>
    </div>
  );
}

function FormField({ label, children, wide = false }) {
  const { t } = usePreferences();
  return (
    <label className={`block ${wide ? 'col-span-2' : ''}`}>
      <span className="block text-[11px] text-slate-500 mb-1">{t(label)}</span>
      {children}
    </label>
  );
}

const LinkBtn = ({ onClick, children, disabled, strong }) => {
  const { t } = usePreferences();
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`text-xs disabled:opacity-40 ${strong ? 'font-semibold text-blue-700 hover:text-blue-900' : 'text-slate-600 hover:text-slate-900'}`}
    >
      {typeof children === 'string' ? t(children) : children}
    </button>
  );
};

/* ------------------------------------------------------------------ */
/* Sayfa                                                                */
/* ------------------------------------------------------------------ */
export default function SampleTracking() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, allowedMenus, isReadOnly, hasCapability } = useAuth();
  const { t } = usePreferences();
  const canOpenPlanning = allowedMenus.includes('planning');
  const isStrictSysAdmin = Boolean(user && getUserRoles(user).includes('SYSADMIN'));
  const canSeeFinancials = typeof hasCapability === 'function' ? hasCapability('visibility.financials') : true;
  const canSeeContact = typeof hasCapability === 'function' ? hasCapability('visibility.customer_contact') : true;
  const canSeeSalesNotes = typeof hasCapability === 'function' ? hasCapability('visibility.sales_notes') : true;
  const canSeeAuditLogs = typeof hasCapability === 'function' ? hasCapability('visibility.audit_logs') : isStrictSysAdmin;
  const canExportExcel = typeof hasCapability === 'function' ? hasCapability('sample.export_excel') : true;
  const isYigit =
    ['yigit', 'yigit.kadir'].includes(String(user?.username || '').trim().toLowerCase()) &&
    isStrictSysAdmin;
  const [deletingRow, setDeletingRow] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);
  const [collapsedRequestIds, setCollapsedRequestIds] = useState({});
  const toggleExpandRequest = (id) =>
    setCollapsedRequestIds((prev) => ({ ...prev, [id]: !prev[id] }));
  const [bulkDeleteOpen, setBulkDeleteOpen] = useState(false);
  const [resetAllOpen, setResetAllOpen] = useState(false);
  const [studyNoteDraft, setStudyNoteDraft] = useState('');
  const [studyNoteSaving, setStudyNoteSaving] = useState(false);
  const [studyNoteSaved, setStudyNoteSaved] = useState(false);

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState({});
  const [filter, setFilter] = useState({
    status: 'ALL',
    glp: 'ALL',
    q: '',
    sd: 'ALL',
    sales: 'ALL',
    sponsor: 'ALL',
    dateMode: 'opened',
    dateFrom: '',
    dateTo: '',
    quoteFilter: null,
    openOnly: false,
    overdue: false,
    subPhase: 'ALL',
    pendingAction: 'ALL',
  });
  const [openedSort, setOpenedSort] = useState('');
  const [addQuoteSampleTarget, setAddQuoteSampleTarget] = useState(null);
  const [withdrawTestTarget, setWithdrawTestTarget] = useState(null);
  const [addTestModalOpen, setAddTestModalOpen] = useState(false);

  const [drawerId, setDrawerId] = useState(null); // number | 'new' | null
  const [detail, setDetail] = useState(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [editing, setEditing] = useState(null); // 'sales' | 'trm' | 'plan' | null
  const [form, setForm] = useState({});
  const [applyRelated, setApplyRelated] = useState(true);
  const [saving, setSaving] = useState(false);
  const [drawerError, setDrawerError] = useState(null);
  const [lastPlan, setLastPlan] = useState(null);
  const [planStartDate, setPlanStartDate] = useState('');
  const [docBusy, setDocBusy] = useState(false);
  const [docResult, setDocResult] = useState(null);
  const [docList, setDocList] = useState([]);
  const [draftDocToken, setDraftDocToken] = useState(null);
  const [draftDocResult, setDraftDocResult] = useState(null);
  const [draftDocConflicts, setDraftDocConflicts] = useState([]);
  const [draftDocRole, setDraftDocRole] = useState('quote_pdf');
  const [draftDocPreviews, setDraftDocPreviews] = useState({});
  const [draftPreviewModal, setDraftPreviewModal] = useState(null);
  const [openRowMenu, setOpenRowMenu] = useState(null); // { id, isChild, row, parentRow, top, right }
  const [drawerTab, setDrawerTab] = useState('sales');
  const [drawerTabUserPicked, setDrawerTabUserPicked] = useState(false);
  const [salesOpsMeta, setSalesOpsMeta] = useState(null);
  const [labOpsMeta, setLabOpsMeta] = useState(null);
  const draftDocPreviewsRef = useRef({});
  draftDocPreviewsRef.current = draftDocPreviews;

  useEffect(() => {
    if (!openRowMenu || typeof window === 'undefined') return undefined;
    const close = () => setOpenRowMenu(null);
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    window.addEventListener('click', close);
    window.addEventListener('scroll', close, true);
    window.addEventListener('resize', close);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('click', close);
      window.removeEventListener('scroll', close, true);
      window.removeEventListener('resize', close);
      window.removeEventListener('keydown', onKey);
    };
  }, [openRowMenu]);

  const toggleRowActionMenu = (e, payload) => {
    e.stopPropagation();
    if (openRowMenu && openRowMenu.id === payload.id) {
      setOpenRowMenu(null);
      return;
    }
    const rect = e.currentTarget?.getBoundingClientRect?.();
    const vw = typeof window !== 'undefined' ? window.innerWidth : 1280;
    const vh = typeof window !== 'undefined' ? window.innerHeight : 800;
    const estHeight = 148;
    const top = rect
      ? (rect.bottom + estHeight > vh ? Math.max(8, rect.top - estHeight) : rect.bottom + 4)
      : 120;
    const right = rect ? Math.max(12, vw - rect.right) : 24;
    setOpenRowMenu({ ...payload, top, right });
  };

  const clearDraftPreviews = useCallback(() => {
    const cur = draftDocPreviewsRef.current || {};
    Object.values(cur).forEach((entry) => {
      if (entry?.url) URL.revokeObjectURL(entry.url);
    });
    setDraftDocPreviews({});
    setDraftPreviewModal(null);
  }, []);

  useEffect(() => () => {
    const cur = draftDocPreviewsRef.current || {};
    Object.values(cur).forEach((entry) => {
      if (entry?.url) URL.revokeObjectURL(entry.url);
    });
  }, []);

  const perms = data?.permissions || {};

  const load = useCallback(async () => {
    try {
      const res = await getSamples();
      setData(res.data);
      setError(null);
    } catch (err) {
      setError(extractError(err, 'Numune ve çalışma kayıtları alınamadı.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const setBusyKey = (k, v) => setBusy((b) => ({ ...b, [k]: v }));

  /* ---------------- Liste hesapları ---------------- */
  const allItems = data?.items;
  const items = useMemo(() => allItems || [], [allItems]);
  const summary = data?.summary;

  const matchesSubPhase = (i, subPhase) => {
    if (subPhase === 'IN_EXPERIMENT') return i.status === 'ONGOING' && i.ongoing_phase === 'IN_EXPERIMENT';
    if (subPhase === 'IN_REPORTING_QA') return i.status === 'ONGOING' && i.ongoing_phase === 'IN_REPORTING_QA';
    if (subPhase === 'CUSTOMER_REVIEW') {
      return i.status === 'ONGOING' && (i.ongoing_phase === 'CUSTOMER_REVIEW' || i.ongoing_phase === 'CUSTOMER_APPROVED');
    }
    if (subPhase === 'CONFIRMATION_PENDING') return i.status === 'ONGOING' && i.ongoing_phase === 'CONFIRMATION_PENDING';
    if (subPhase === 'OVERDUE_DRAFT') return i.is_draft_report_overdue === true;
    return true;
  };

  const matchesSearch = useCallback((i, query) => {
    const q = normalizeSearchText(query);
    if (!q) return true;
    const testNames = trackingTestNames(i);
    return [
      i.request_code || i.study_code,
      i.official_study_code,
      ...(i.test_records || []).map((test) => test.official_study_code),
      i.requested_analysis,
      ...testNames,
      ...testNames.map((name) => t(name)),
      i.test_item_name,
      i.sponsor_name,
      i.billing_company,
      i.test_item_code,
      i.study_director_name,
      i.sales_manager,
      i.study_note,
      i.quote_no,
      i.quote_summary?.quote_no,
      i.animal_consumable_status,
      i.payment_status,
    ]
      .filter(Boolean)
      .some((s) => normalizeSearchText(s).includes(q));
  }, [t]);

  const isOpenRecord = (i) => i.status !== 'COMPLETED' && i.status !== 'CANCELLED';

  const matchesPendingAction = (i, pendingAction) => {
    if (pendingAction === 'STUDY_CODE_PENDING') {
      return isOpenRecord(i) && Boolean(i.study_code_pending) && !i.request_only;
    }
    if (pendingAction === 'SHIPMENT_APPROVAL') {
      return isOpenRecord(i) && Boolean(i.sales_ops_summary?.awaiting_shipment_approval);
    }
    if (pendingAction === 'INVOICE_REMINDER') {
      return isOpenRecord(i) && Boolean(i.sales_ops_summary?.invoice_reminder_due);
    }
    if (pendingAction === 'OVERDUE_DRAFT') {
      return matchesSubPhase(i, 'OVERDUE_DRAFT');
    }
    if (pendingAction === 'FINAL_PAYMENT_HOLD') {
      return isOpenRecord(i) && Boolean(i.report_status?.final_payment_hold);
    }
    return true;
  };

  const applyFilter = useCallback(
    (
      source,
      {
        glp = 'ALL',
        status = 'ALL',
        sd = 'ALL',
        sales = 'ALL',
        sponsor = 'ALL',
        dateMode = 'opened',
        dateFrom = '',
        dateTo = '',
        quoteFilter = null,
        openOnly = false,
        overdue = false,
        subPhase = 'ALL',
        pendingAction = 'ALL',
        q = '',
      } = {}
    ) =>
      source
        .filter((i) => (glp === 'ALL' ? true : (i.glp_type || 'GLP') === glp))
        .filter((i) => (status === 'ALL' ? true : i.status === status))
        .filter((i) => (openOnly ? isOpenRecord(i) : true))
        .filter((i) => (sd === 'ALL' ? true : normalizePersonKey(i.study_director_name) === sd))
        .filter((i) => (sales === 'ALL' ? true : normalizeSalesManagerKey(i.sales_manager) === sales))
        .filter((i) => (sponsor === 'ALL' ? true : normalizeSponsorKey(getSampleSponsorName(i)) === sponsor))
        .filter((i) => matchesDateRange(i, dateMode, dateFrom, dateTo))
        .filter((i) => matchesQuoteFilter(i, quoteFilter))
        .filter((i) => (overdue ? i.is_overdue : true))
        .filter((i) => matchesSubPhase(i, subPhase))
        .filter((i) => matchesPendingAction(i, pendingAction))
        .filter((i) => matchesSearch(i, q)),
    [matchesSearch]
  );

  // KPI cards: match current glp + sd + sales + sponsor + date + quote + q so clicking any card produces exact row count
  const cardUniverse = useMemo(
    () =>
      applyFilter(items, {
        glp: filter.glp,
        sd: filter.sd,
        sales: filter.sales,
        sponsor: filter.sponsor,
        dateMode: filter.dateMode,
        dateFrom: filter.dateFrom,
        dateTo: filter.dateTo,
        quoteFilter: filter.quoteFilter,
        q: filter.q,
      }),
    [items, applyFilter, filter.glp, filter.sd, filter.sales, filter.sponsor, filter.dateMode, filter.dateFrom, filter.dateTo, filter.quoteFilter, filter.q]
  );
  const cardCounts = useMemo(
    () => ({
      expected: cardUniverse.filter((i) => i.status === 'EXPECTED').length,
      planned: cardUniverse.filter((i) => i.status === 'PLANNED').length,
      planned_unscheduled: cardUniverse.filter((i) => i.status === 'PLANNED' && !i.scheduled).length,
      ongoing: cardUniverse.filter((i) => i.status === 'ONGOING').length,
      ongoing_in_experiment: cardUniverse.filter((i) => matchesSubPhase(i, 'IN_EXPERIMENT')).length,
      ongoing_in_reporting: cardUniverse.filter((i) => matchesSubPhase(i, 'IN_REPORTING_QA')).length,
      ongoing_in_customer_review: cardUniverse.filter((i) => matchesSubPhase(i, 'CUSTOMER_REVIEW')).length,
      ongoing_confirmation_pending: cardUniverse.filter((i) => matchesSubPhase(i, 'CONFIRMATION_PENDING')).length,
      overdue: cardUniverse.filter((i) => i.is_overdue).length,
    }),
    [cardUniverse]
  );

  // Pending actions (5th card): computed from current glp + sd + sales + q so clicking any row yields exact count
  const pendingActionCounts = useMemo(
    () => ({
      STUDY_CODE_PENDING: cardUniverse.filter((i) => matchesPendingAction(i, 'STUDY_CODE_PENDING')).length,
      SHIPMENT_APPROVAL: cardUniverse.filter((i) => matchesPendingAction(i, 'SHIPMENT_APPROVAL')).length,
      INVOICE_REMINDER: cardUniverse.filter((i) => matchesPendingAction(i, 'INVOICE_REMINDER')).length,
      OVERDUE_DRAFT: cardUniverse.filter((i) => matchesPendingAction(i, 'OVERDUE_DRAFT')).length,
      FINAL_PAYMENT_HOLD: cardUniverse.filter((i) => matchesPendingAction(i, 'FINAL_PAYMENT_HOLD')).length,
    }),
    [cardUniverse]
  );

  const sdUniverse = useMemo(
    () =>
      applyFilter(items, {
        glp: filter.glp,
        status: filter.status,
        sales: filter.sales,
        sponsor: filter.sponsor,
        dateMode: filter.dateMode,
        dateFrom: filter.dateFrom,
        dateTo: filter.dateTo,
        quoteFilter: filter.quoteFilter,
        openOnly: filter.openOnly,
        overdue: filter.overdue,
        subPhase: filter.subPhase,
        pendingAction: filter.pendingAction,
        q: filter.q,
      }),
    [items, applyFilter, filter.glp, filter.status, filter.sales, filter.sponsor, filter.dateMode, filter.dateFrom, filter.dateTo, filter.quoteFilter, filter.openOnly, filter.overdue, filter.subPhase, filter.pendingAction, filter.q]
  );
  const studyDirectorOptions = useMemo(
    () => buildStudyDirectorOptions(sdUniverse, items, t('Atanmamış', 'Unassigned'), filter.sd),
    [sdUniverse, items, t, filter.sd]
  );
  const activeSdLabel = useMemo(() => {
    if (filter.sd === 'ALL') return '';
    return studyDirectorOptions.find((opt) => opt.key === filter.sd)?.label || filter.sd;
  }, [filter.sd, studyDirectorOptions]);

  // Sub-phase pills: match current glp + status + sd + sales + sponsor + date + quote + openOnly + pendingAction + q
  const baseFilteredItems = useMemo(
    () =>
      applyFilter(items, {
        glp: filter.glp,
        status: filter.status,
        sd: filter.sd,
        sales: filter.sales,
        sponsor: filter.sponsor,
        dateMode: filter.dateMode,
        dateFrom: filter.dateFrom,
        dateTo: filter.dateTo,
        quoteFilter: filter.quoteFilter,
        openOnly: filter.openOnly,
        pendingAction: filter.pendingAction,
        q: filter.q,
      }),
    [items, applyFilter, filter.glp, filter.status, filter.sd, filter.sales, filter.sponsor, filter.dateMode, filter.dateFrom, filter.dateTo, filter.quoteFilter, filter.openOnly, filter.pendingAction, filter.q]
  );

  const subPhaseCounts = useMemo(
    () => ({
      IN_EXPERIMENT: baseFilteredItems.filter((i) => matchesSubPhase(i, 'IN_EXPERIMENT')).length,
      IN_REPORTING_QA: baseFilteredItems.filter((i) => matchesSubPhase(i, 'IN_REPORTING_QA')).length,
      CUSTOMER_REVIEW: baseFilteredItems.filter((i) => matchesSubPhase(i, 'CUSTOMER_REVIEW')).length,
      CONFIRMATION_PENDING: baseFilteredItems.filter((i) => matchesSubPhase(i, 'CONFIRMATION_PENDING')).length,
      OVERDUE_DRAFT: baseFilteredItems.filter((i) => matchesSubPhase(i, 'OVERDUE_DRAFT')).length,
    }),
    [baseFilteredItems]
  );

  const filtered = useMemo(() => {
    return applyFilter(items, filter)
      .sort((a, b) => {
        if (openedSort === 'quote_group') {
          return compareSamplesByQuoteGroup(a, b);
        }
        if (openedSort) {
          if (!a.created_on || !b.created_on) return Number(!a.created_on) - Number(!b.created_on);
          const byDate = a.created_on.localeCompare(b.created_on) || a.id - b.id;
          return openedSort === 'oldest' ? byDate : -byDate;
        }
        if ((a.glp_type || 'GLP') !== (b.glp_type || 'GLP')) {
          return (a.glp_type || 'GLP') === 'GLP' ? -1 : 1;
        }
        if (a.serial_no != null && b.serial_no != null && a.serial_no !== b.serial_no) {
          return a.serial_no - b.serial_no;
        }
        return STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status) || (b.request_code || b.study_code).localeCompare(a.request_code || a.study_code);
      });
  }, [items, applyFilter, filter, openedSort]);

  const typeUniverse = useMemo(
    () =>
      applyFilter(items, {
        status: filter.status,
        sd: filter.sd,
        sales: filter.sales,
        sponsor: filter.sponsor,
        dateMode: filter.dateMode,
        dateFrom: filter.dateFrom,
        dateTo: filter.dateTo,
        quoteFilter: filter.quoteFilter,
        openOnly: filter.openOnly,
        overdue: filter.overdue,
        subPhase: filter.subPhase,
        pendingAction: filter.pendingAction,
        q: filter.q,
      }),
    [items, applyFilter, filter.status, filter.sd, filter.sales, filter.sponsor, filter.dateMode, filter.dateFrom, filter.dateTo, filter.quoteFilter, filter.openOnly, filter.overdue, filter.subPhase, filter.pendingAction, filter.q]
  );
  const glpFilteredItems = useMemo(
    () =>
      applyFilter(items, {
        glp: filter.glp,
        sd: filter.sd,
        sales: filter.sales,
        sponsor: filter.sponsor,
        dateMode: filter.dateMode,
        dateFrom: filter.dateFrom,
        dateTo: filter.dateTo,
        quoteFilter: filter.quoteFilter,
        overdue: filter.overdue,
        pendingAction: filter.pendingAction,
        q: filter.q,
      }),
    [items, applyFilter, filter.glp, filter.sd, filter.sales, filter.sponsor, filter.dateMode, filter.dateFrom, filter.dateTo, filter.quoteFilter, filter.overdue, filter.pendingAction, filter.q]
  );
  const salesUniverse = useMemo(
    () =>
      applyFilter(items, {
        glp: filter.glp,
        status: filter.status,
        sd: filter.sd,
        sponsor: filter.sponsor,
        dateMode: filter.dateMode,
        dateFrom: filter.dateFrom,
        dateTo: filter.dateTo,
        quoteFilter: filter.quoteFilter,
        openOnly: filter.openOnly,
        overdue: filter.overdue,
        subPhase: filter.subPhase,
        pendingAction: filter.pendingAction,
        q: filter.q,
      }),
    [items, applyFilter, filter.glp, filter.status, filter.sd, filter.sponsor, filter.dateMode, filter.dateFrom, filter.dateTo, filter.quoteFilter, filter.openOnly, filter.overdue, filter.subPhase, filter.pendingAction, filter.q]
  );
  const salesManagerOptions = useMemo(
    () => buildSalesManagerOptions(salesUniverse, items, t('Atanmamış', 'Unassigned'), filter.sales),
    [salesUniverse, items, t, filter.sales]
  );
  const activeSalesLabel = useMemo(() => {
    if (filter.sales === 'ALL') return '';
    return salesManagerOptions.find((opt) => opt.key === filter.sales)?.label || filter.sales;
  }, [filter.sales, salesManagerOptions]);
  const sponsorUniverse = useMemo(
    () =>
      applyFilter(items, {
        glp: filter.glp,
        status: filter.status,
        sd: filter.sd,
        sales: filter.sales,
        dateMode: filter.dateMode,
        dateFrom: filter.dateFrom,
        dateTo: filter.dateTo,
        quoteFilter: filter.quoteFilter,
        openOnly: filter.openOnly,
        overdue: filter.overdue,
        subPhase: filter.subPhase,
        pendingAction: filter.pendingAction,
        q: filter.q,
      }),
    [items, applyFilter, filter.glp, filter.status, filter.sd, filter.sales, filter.dateMode, filter.dateFrom, filter.dateTo, filter.quoteFilter, filter.openOnly, filter.overdue, filter.subPhase, filter.pendingAction, filter.q]
  );
  const sponsorOptions = useMemo(
    () => buildSponsorOptions(sponsorUniverse, items, t('Belirtilmemiş', 'Unspecified'), filter.sponsor),
    [sponsorUniverse, items, t, filter.sponsor]
  );
  const activeSponsorLabel = useMemo(() => {
    if (filter.sponsor === 'ALL') return '';
    return sponsorOptions.find((opt) => opt.key === filter.sponsor)?.label || filter.sponsor;
  }, [filter.sponsor, sponsorOptions]);

  const toggleQuoteFilterFromSample = useCallback((row) => {
    const qId = row?.quote_id ?? null;
    const qNo = String(row?.quote_summary?.quote_no || row?.quote_no || '').trim() || null;
    if (qId == null && !qNo) return;
    setFilter((prev) => {
      const same =
        prev.quoteFilter &&
        ((qId != null && prev.quoteFilter.quoteId === qId) ||
          (qId == null && qNo && prev.quoteFilter.quoteNo?.toLowerCase() === qNo.toLowerCase()));
      return {
        ...prev,
        quoteFilter: same ? null : { quoteId: qId, quoteNo: qNo },
      };
    });
  }, []);

  const activeQuoteInfo = useMemo(() => {
    if (!filter.quoteFilter) return null;
    const matching = items.filter((i) => matchesQuoteFilter(i, filter.quoteFilter));
    if (matching.length === 0) return null;
    const lead = matching[0];
    const qs = lead?.quote_summary || null;
    return {
      quoteNo: qs?.quote_no || filter.quoteFilter.quoteNo || (qs?.id ? `Teklif #${qs.id}` : 'Teklif'),
      quoteDate: qs?.quote_date || null,
      validUntil: qs?.valid_until || null,
      sponsorName: qs?.sponsor_name || lead?.sponsor_name || lead?.billing_company || '',
      sampleCount: qs?.sample_count || matching.length,
      sourceSample: lead,
      quoteSummary: qs,
    };
  }, [filter.quoteFilter, items]);
  const salesManagerSuggestions = useMemo(() => {
    const seen = new Set();
    const out = [];
    for (const raw of [...(data?.sales_managers || []), ...salesManagerOptions.map((o) => o.label)]) {
      const clean = String(raw || '').trim();
      if (!clean || clean === t('Atanmamış', 'Unassigned')) continue;
      const key = normalizeSalesManagerKey(clean);
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(clean);
    }
    return out.sort((a, b) => a.localeCompare(b, 'tr'));
  }, [data?.sales_managers, salesManagerOptions, t]);
  const countBy = (s) => glpFilteredItems.filter((i) => i.status === s).length;
  const countByGlp = (g) => typeUniverse.filter((i) => (i.glp_type || 'GLP') === g).length;

  useEffect(() => {
    const code = location.state?.highlightStudyCode;
    if (!code || !allItems?.length) return;
    const match = allItems.find((i) => i.study_code === code || i.official_study_code === code);
    if (match) {
      setFilter((f) => ({ ...f, q: code }));
      openDrawer(match.id);
    }
  }, [location.state?.highlightStudyCode, allItems?.length]);

  /* ---------------- Çekmece ---------------- */
  const discardPendingDraft = (token = draftDocToken) => {
    if (token && typeof sampleApi.discardDraftSampleDocuments === 'function') {
      Promise.resolve(sampleApi.discardDraftSampleDocuments(token)).catch(() => {});
    }
    setDraftDocToken(null);
    setDraftDocResult(null);
    setDraftDocConflicts([]);
    clearDraftPreviews();
  };

  const drawerReqRef = useRef(0);

  const openDrawer = async (id) => {
    const reqId = ++drawerReqRef.current;
    discardPendingDraft();
    setPlanStartDate('');
    setDrawerId(id);
    setEditing(null);
    setDrawerError(null);
    setLastPlan(null);
    setDocResult(null);
    setDocList([]);
    if (id !== 'new' && perms.can_upload_documents) {
      getSampleDocuments(id)
        .then((r) => {
          if (drawerReqRef.current === reqId) setDocList(r.data?.documents || []);
        })
        .catch(() => {});
    }
    if (id === 'new') {
      setDetail({ contacts: [], related: [], workflow: [], dates: {}, status: 'EXPECTED' });
      setEditing('sales');
      setForm({
        glp_type: 'GLP',
        contacts: [{ name: '', email: '' }],
      });
      return;
    }
    setDrawerLoading(true);
    setDrawerTabUserPicked(false);
    setSalesOpsMeta(null);
    setLabOpsMeta(null);
    try {
      const res = await getSample(id);
      if (drawerReqRef.current !== reqId) return;
      setDetail(res.data);
      const baseTab = getDefaultDrawerTab({ user, sample: res.data });
      setDrawerTab(baseTab);
      const rootIdForSales = res.data?.parent_sample_id || res.data?.id;
      if (rootIdForSales && typeof sampleApi.getSampleSalesOps === 'function') {
        sampleApi.getSampleSalesOps(rootIdForSales)
          .then((r) => {
            if (drawerReqRef.current === reqId) setSalesOpsMeta(r.data || null);
          })
          .catch(() => {});
      }
      if (res.data?.id && typeof sampleApi.getSampleLabOps === 'function') {
        sampleApi.getSampleLabOps(res.data.id)
          .then((r) => {
            if (drawerReqRef.current === reqId) setLabOpsMeta(r.data || null);
          })
          .catch(() => {});
      }
    } catch (err) {
      if (drawerReqRef.current === reqId) {
        setDrawerError(extractError(err, 'Detay alınamadı.'));
      }
    } finally {
      if (drawerReqRef.current === reqId) {
        setDrawerLoading(false);
      }
    }
  };

  useEffect(() => {
    if (!detail || drawerId === 'new' || drawerTabUserPicked) return;
    if (!salesOpsMeta && !labOpsMeta) return;
    setDrawerTab(
      getDefaultDrawerTab({
        user,
        sample: detail,
        salesOps: salesOpsMeta,
        labOps: labOpsMeta,
      })
    );
  }, [detail, drawerId, drawerTabUserPicked, salesOpsMeta, labOpsMeta, user]);

  const closeDrawer = () => {
    discardPendingDraft();
    setDrawerId(null);
    setDetail(null);
    setEditing(null);
    setSalesOpsMeta(null);
    setLabOpsMeta(null);
  };

  const refreshAll = async (id = drawerId) => {
    await load();
    if (id && id !== 'new') {
      try {
        const res = await getSample(id);
        setDetail(res.data);
      } catch {
        /* yut */
      }
    }
  };

  const startEdit = (section) => {
    const d = detail || {};
    setDrawerError(null);
    setEditing(section);
    setApplyRelated(true);
    if (section === 'sales') {
      setForm({
        requested_analysis: d.requested_analysis || '',
        test_item_name: d.test_item_name || '',
        billing_company: d.billing_company || '',
        sponsor_name: d.sponsor_name || '',
        contacts: (d.contacts?.length ? d.contacts : [{ name: '', email: '' }]).map((c) => ({ ...c })),
        quote_no: d.quote_no || '',
        sales_manager: d.sales_manager || '',
        study_agreement_date: d.study_agreement_date || '',
        payment_status: d.payment_status || '',
        expected_arrival_date: d.expected_arrival_date || '',
      });
    } else if (section === 'trm') {
      setForm({
        sample_status: d.sample_status || 'Bekleniyor',
        test_item_code: d.test_item_code || '',
        istanbul_arrival_date: d.istanbul_arrival_date || '',
        lab_arrival_date: d.lab_arrival_date || '',
        received_quantity: d.received_quantity || '',
        animal_consumable_status: d.animal_consumable_status || '',
        animal_procurement_date: d.animal_procurement_date || '',
        lot_no: d.lot_no || '',
        expiry_date: d.expiry_date || '',
        storage_condition: d.storage_condition || '',
        sample_note: d.sample_note || '',
        manufacture_date: d.manufacture_date || '',
        extraction_polar: d.extraction_polar ?? null,
        extraction_polar_solvent: d.extraction_polar_solvent || '',
        extraction_non_polar: d.extraction_non_polar ?? null,
        extraction_non_polar_solvent: d.extraction_non_polar_solvent || '',
      });
    } else if (section === 'plan') {
      setForm({ study_director_name: d.study_director_name || '' });
    } else if (section === 'draft_date') {
      setForm({ draft_report_entry_date: '', draft_report_entry_type: '' });
    }
  };

  const saveEdit = async () => {
    setSaving(true);
    setDrawerError(null);
    try {
      let payload;
      if (editing === 'sales') {
        const cleanedContacts = (form.contacts || [])
          .map((c) => ({
            name: String(c?.name || '').trim(),
            email: String(c?.email || '').trim(),
            ...(String(c?.phone || '').trim() ? { phone: String(c.phone).trim() } : {}),
          }))
          .filter((c) => c.name || c.email || c.phone);
        payload = {
          requested_analysis: form.requested_analysis,
          test_item_name: form.test_item_name,
          sponsor_name: form.sponsor_name,
          quote_no: form.quote_no,
          sales_manager: form.sales_manager,
          study_agreement_date: blankToNull(form.study_agreement_date),
          expected_arrival_date: blankToNull(form.expected_arrival_date),
          ...(canSeeContact
            ? {
                billing_company: form.billing_company,
                ...(form.sponsor_address !== undefined ? { sponsor_address: form.sponsor_address } : {}),
                contacts: cleanedContacts,
              }
            : {}),
          ...(canSeeFinancials ? { payment_status: blankToNull(form.payment_status) } : {}),
        };
      } else if (editing === 'trm') {
        payload = {
          sample_status: form.sample_status,
          test_item_code: form.test_item_code,
          istanbul_arrival_date: blankToNull(form.istanbul_arrival_date),
          lab_arrival_date: blankToNull(form.lab_arrival_date),
          received_quantity: form.received_quantity,
          animal_consumable_status: blankToNull(form.animal_consumable_status),
          animal_procurement_date: blankToNull(form.animal_procurement_date),
          lot_no: form.lot_no,
          expiry_date: form.expiry_date,
          storage_condition: form.storage_condition,
          sample_note: form.sample_note,
          manufacture_date: form.manufacture_date,
          ...(form.extraction_polar !== null && form.extraction_polar !== undefined
            ? { extraction_polar: Boolean(form.extraction_polar) }
            : {}),
          extraction_polar_solvent: form.extraction_polar_solvent,
          ...(form.extraction_non_polar !== null && form.extraction_non_polar !== undefined
            ? { extraction_non_polar: Boolean(form.extraction_non_polar) }
            : {}),
          extraction_non_polar_solvent: form.extraction_non_polar_solvent,
          apply_to_related: Boolean(applyRelated && detail?.related?.length),
        };
        if (detail?.parent_sample_id || detail?.request_only) {
          const testFields = new Set([
            'animal_consumable_status', 'animal_procurement_date', 'extraction_polar',
            'extraction_polar_solvent', 'extraction_non_polar', 'extraction_non_polar_solvent',
          ]);
          payload = Object.fromEntries(Object.entries(payload).filter(([key]) =>
            detail.parent_sample_id ? testFields.has(key) : !testFields.has(key),
          ));
        }
      } else if (editing === 'draft_date') {
        const entryDate = (form.draft_report_entry_date || '').trim();
        const entryType = (form.draft_report_entry_type || '').trim();
        const todayIso = getFacilityTodayIso(detail?.reference_today || data?.reference_today);
        if (!entryDate) {
          setDrawerError(t('Lütfen bir taslak rapor tarihi seçin.', 'Please choose a draft report date.'));
          setSaving(false);
          return;
        }
        if (entryType !== 'planned' && entryType !== 'actual') {
          setDrawerError(
            isTodayDraftDate(entryDate, todayIso)
              ? t(
                  'Bugünün tarihi için "Planlanan gönderim" veya "Gerçekleşen gönderim" seçimi yapılmalıdır.',
                  'For today’s date, you must choose either "Planned submission" or "Actual submission".'
                )
              : t(
                  'Taslak rapor tarihi için "Planlanan gönderim" veya "Gerçekleşen gönderim" seçimi yapılmalıdır.',
                  'Please choose either "Planned submission" or "Actual submission".'
                )
          );
          setSaving(false);
          return;
        }
        if (entryType === 'actual' && isFutureDraftDate(entryDate, todayIso)) {
          setDrawerError(
            t(
              'İleri bir tarih gerçekleşen gönderim olarak kaydedilemez; lütfen "Planlanan gönderim" seçin.',
              'A future date cannot be saved as actual submission; please select "Planned submission".'
            )
          );
          setSaving(false);
          return;
        }
        payload = {
          draft_report_entry_date: entryDate,
          draft_report_entry_type: entryType,
        };
      } else {
        payload = { study_director_name: form.study_director_name };
      }

      if (drawerId === 'new') {
        const cleanQuoteAnalyses = (form.quote_analyses || [])
          .map((a) => ({
            analysis: String(a?.analysis || '').trim(),
            method: String(a?.method || '').trim(),
          }))
          .filter((a) => a.analysis);
        const primaryContact = {
          name: String(form.customer_authorized || '').trim(),
          phone: String(form.customer_phone || '').trim(),
          email: String(form.customer_email || '').trim(),
        };
        const mergedContacts =
          primaryContact.name || primaryContact.phone || primaryContact.email
            ? [
                {
                  name: primaryContact.name,
                  email: primaryContact.email,
                  ...(primaryContact.phone ? { phone: primaryContact.phone } : {}),
                },
              ]
            : payload.contacts || [];
        const createPayload = {
          ...payload,
          glp_type: form.glp_type || 'GLP',
          contacts: mergedContacts,
          ...(form.quote_date ? { quote_date: form.quote_date } : {}),
          ...(form.quote_valid_until ? { quote_valid_until: form.quote_valid_until } : {}),
          ...(cleanQuoteAnalyses.length ? { quote_analyses: cleanQuoteAnalyses } : {}),
          ...(draftDocToken ? { draft_token: draftDocToken } : {}),
        };
        const res = await createSample(createPayload);
        const attachRes = res.data.draft_documents_result || null;
        setDraftDocToken(null);
        setDraftDocResult(null);
        setDraftDocConflicts([]);
        clearDraftPreviews();
        setDocResult(attachRes);
        setDocList(attachRes?.documents || []);
        const attachedCount = attachRes?.documents?.length || 0;
        setNotice(
          attachedCount
            ? `${res.data.request_code || res.data.study_code} talebi oluşturuldu (${attachedCount} belge eklendi).`
            : `${res.data.request_code || res.data.study_code} talebi oluşturuldu.`
        );
        await load();
        setDrawerId(res.data.id);
        setDetail(res.data);
        setEditing(null);
      } else {
        const res = await updateSample(drawerId, payload);
        const prop = res.data.propagated_to || [];
        setNotice(
          prop.length
            ? `${res.data.study_code} güncellendi; ortak numuneyi kullanan ${prop.join(', ')} kayıtları da güncellendi.`
            : `${res.data.study_code} güncellendi.`
        );
        setDetail(res.data);
        setEditing(null);
        await load();
      }
    } catch (err) {
      setDrawerError(extractError(err, 'Kayıt kaydedilemedi.'));
    } finally {
      setSaving(false);
    }
  };

  const DRAFT_FIELD_LABELS = {
    requested_analysis: 'Talep edilen analiz',
    test_item_name: 'Test maddesinin adı',
    sponsor_name: 'Sponsor',
  };

  const mergeDraftSuggestions = (suggested, currentForm) => {
    const nextForm = { ...currentForm };
    const conflicts = [];
    for (const [key, label] of Object.entries(DRAFT_FIELD_LABELS)) {
      const incoming = suggested?.[key];
      if (!incoming || !String(incoming).trim()) continue;
      const current = String(currentForm?.[key] || '').trim();
      const normalizedIncoming = String(incoming).trim();
      if (!current) {
        nextForm[key] = normalizedIncoming;
      } else if (current.toLowerCase() !== normalizedIncoming.toLowerCase()) {
        conflicts.push({ field: key, label, current, document_value: normalizedIncoming });
      }
    }
    if (Array.isArray(suggested?.contacts) && suggested.contacts.length > 0) {
      const hasTypedContact = (currentForm?.contacts || []).some(
        (c) => (c.name || '').trim() || (c.email || '').trim()
      );
      if (!hasTypedContact) {
        nextForm.contacts = suggested.contacts.map((c) => ({
          name: c.name || '',
          email: c.email || '',
        }));
      }
    }
    return { nextForm, conflicts };
  };

  const handleDraftDocFiles = async (files, roleOverride = null) => {
    const targetRole = roleOverride || draftDocRole;
    const shouldRunOcr = targetRole === 'quote_pdf';
    const bad = files.filter((f) => !DOC_ACCEPT.includes((f.name.split('.').pop() || '').toLowerCase()));
    if (bad.length) {
      setDrawerError(`Desteklenmeyen dosya türü: ${bad.map((b) => b.name).join(', ')} (PDF, PNG, JPG, XLSX, TXT, CSV).`);
      return;
    }
    setDocBusy(true);
    setDrawerError(null);
    try {
      const prevIds = new Set((draftDocResult?.documents || []).map((d) => d.file_id));
      const prevHadQuote = (draftDocResult?.documents || []).some((d) => d.doc_role === 'quote_pdf');
      const res = await sampleApi.uploadDraftSampleDocuments(files, draftDocToken, {
        runOcr: shouldRunOcr,
        docRole: targetRole,
      });
      const dataOut = res.data || {};
      setDraftDocToken(dataOut.draft_token || null);
      setDraftDocResult(dataOut);
      setDraftDocConflicts([]);

      if (shouldRunOcr && dataOut.suggested_fields) {
        const sf = dataOut.suggested_fields;
        const firstContact = Array.isArray(sf.contacts) && sf.contacts[0] ? sf.contacts[0] : null;
        const isReplacingQuote = targetRole === 'quote_pdf' && prevHadQuote;
        setForm((prev) => ({
          ...prev,
          quote_no: sf.quote_no || (isReplacingQuote ? '' : prev.quote_no),
          quote_date: sf.quote_date || (isReplacingQuote ? '' : prev.quote_date),
          quote_valid_until: sf.quote_valid_until || (isReplacingQuote ? '' : prev.quote_valid_until),
          sales_manager: sf.sales_manager || (isReplacingQuote ? '' : prev.sales_manager),
          sponsor_name: sf.sponsor_name || (isReplacingQuote ? '' : prev.sponsor_name),
          sponsor_address: sf.sponsor_address || (isReplacingQuote ? '' : prev.sponsor_address),
          customer_authorized: firstContact?.name || (isReplacingQuote ? '' : prev.customer_authorized),
          customer_phone: firstContact?.phone || (isReplacingQuote ? '' : prev.customer_phone),
          customer_email: firstContact?.email || (isReplacingQuote ? '' : prev.customer_email),
          quote_analyses:
            Array.isArray(sf.quote_analyses) && sf.quote_analyses.length > 0
              ? sf.quote_analyses.map((a) => ({
                  analysis: a.analysis || '',
                  method: a.method || '',
                }))
              : isReplacingQuote
              ? []
              : prev.quote_analyses,
        }));
      }

      const addedDocs = (dataOut.documents || []).filter((d) => d.file_id && !prevIds.has(d.file_id));
      if (addedDocs.length > 0 && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function' && typeof Blob !== 'undefined') {
        const nextEntries = {};
        addedDocs.forEach((doc, idx) => {
          const pickedFile = files[idx];
          if (!(pickedFile instanceof Blob)) return;
          try {
            const ext = String(pickedFile.name || doc.filename || '').split('.').pop()?.toLowerCase() || '';
            const mime = pickedFile.type || (ext === 'pdf' ? 'application/pdf' : ['png', 'jpg', 'jpeg', 'webp'].includes(ext) ? `image/${ext === 'jpg' ? 'jpeg' : ext}` : '');
            nextEntries[doc.file_id] = {
              url: URL.createObjectURL(pickedFile),
              filename: doc.filename || pickedFile.name,
              type: mime,
            };
          } catch {
            // ignore non-blob test doubles
          }
        });
        if (Object.keys(nextEntries).length > 0) {
          setDraftDocPreviews((prev) => ({ ...prev, ...nextEntries }));
        }
      }
      if (shouldRunOcr) {
        const extractedCount = (dataOut.extracted_fields || []).length;
        setNotice(
          extractedCount > 0
            ? `Teklif formu okundu (${extractedCount} bilgi dolduruldu). Aşağıdaki alanları kontrol edip düzenleyebilirsiniz.`
            : 'Teklif formu eklendi. Okunamayan alanları aşağıdan elle girebilirsiniz.'
        );
      } else {
        setNotice(
          `Onay belgesi eklendi: ${dataOut.ok_count || 0} dosya hazır` +
            (dataOut.failed_count ? `, ${dataOut.failed_count} dosya eklenemedi.` : '. Kaydet’e bastığınızda 01. adıma bağlanır.')
        );
      }
    } catch (err) {
      setDrawerError(extractError(err, 'Belgeler eklenemedi.'));
    } finally {
      setDocBusy(false);
    }
  };

  const handleRemoveDraftFile = async (fileId) => {
    if (!draftDocToken) return;
    setDocBusy(true);
    setDrawerError(null);
    try {
      const res = await sampleApi.deleteDraftSampleDocument(draftDocToken, fileId);
      const dataOut = res.data || {};
      setDraftDocToken(dataOut.draft_token || null);
      setDraftDocResult(dataOut.documents?.length ? dataOut : null);
      setDraftDocPreviews((prev) => {
        const entry = prev[fileId];
        if (entry?.url) URL.revokeObjectURL(entry.url);
        const next = { ...prev };
        delete next[fileId];
        return next;
      });
      setDraftPreviewModal((cur) => (cur?.fileId === fileId ? null : cur));
      if (!dataOut.documents?.length) {
        setDraftDocConflicts([]);
      }
    } catch (err) {
      setDrawerError(extractError(err, 'Belge taslaktan kaldırılamadı.'));
    } finally {
      setDocBusy(false);
    }
  };

  const applyDraftConflict = (conflict) => {
    setForm((prev) => ({ ...prev, [conflict.field]: conflict.document_value }));
    setDraftDocConflicts((prev) => prev.filter((item) => item.field !== conflict.field));
  };

  const handleDocFiles = async (files, stepKey = null) => {
    const bad = files.filter((f) => !DOC_ACCEPT.includes((f.name.split('.').pop() || '').toLowerCase()));
    if (bad.length) {
      setDrawerError(`Desteklenmeyen dosya türü: ${bad.map((b) => b.name).join(', ')} (PDF, PNG, JPG, XLSX, TXT, CSV).`);
      return;
    }
    setDocBusy(true);
    setDrawerError(null);
    setDocResult(null);
    try {
      const res = await uploadSampleDocuments(drawerId, files, false, stepKey);
      setDocResult(res.data);
      setDetail(res.data.sample);
      setNotice(
        `${res.data.sample.study_code}: ${res.data.ok_count} belge okundu, ${res.data.applied.length} alan otomatik dolduruldu` +
          (res.data.requested_tests?.length ? `, ${res.data.requested_tests.length} test okundu` : '') +
          (res.data.failed_count ? `, ${res.data.failed_count} belge okunamadı.` : '.')
      );
      const lst = await getSampleDocuments(drawerId);
      setDocList(lst.data?.documents || []);
      await load();
    } catch (err) {
      setDrawerError(extractError(err, 'Belgeler yüklenemedi veya okunamadı.'));
    } finally {
      setDocBusy(false);
    }
  };

  const openTiisSource = async (test) => {
    try {
      const res = await downloadTiisTestSource(drawerId, test.source_doc_id);
      const href = URL.createObjectURL(res.data);
      const link = document.createElement('a');
      link.href = href;
      link.download = test.source_filename || 'TIIS';
      link.click();
      setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (error) {
      setDrawerError(await extractBlobError(error, 'Kaynak belge indirilemedi.'));
    }
  };

  const confirmTiisMark = async (event, test) => {
    event.preventDefault();
    const reason = String(new FormData(event.currentTarget).get('reason') || '').trim();
    const markStatus = event.nativeEvent.submitter?.value;
    if (!reason || !markStatus) return;
    setDocBusy(true);
    setDrawerError(null);
    try {
      const res = await reviewTiisTestMark(drawerId, test.source_doc_id, {
        review_id: test.review_id,
        mark_status: markStatus,
        reason,
      });
      setDetail((current) => current?.id === res.data.id ? res.data : current);
      await load();
    } catch (error) {
      setDrawerError(extractError(error, 'Teyit kaydedilemedi.'));
    } finally {
      setDocBusy(false);
    }
  };

  const SALES_ATTRS = ['sponsor_name', 'test_item_name'];
  const TRM_ATTRS = ['lot_no', 'expiry_date', 'manufacture_date', 'storage_condition', 'extraction_polar_solvent', 'extraction_non_polar_solvent'];
  const canApplyDiff = (field) =>
    (SALES_ATTRS.includes(field) && perms.can_edit_sales) || (TRM_ATTRS.includes(field) && perms.can_edit_trm);
  const applyDiff = async (d) => {
    try {
      const res = await updateSample(drawerId, { [d.field]: d.document_value });
      setDetail(res.data);
      setDocResult((r) => (r ? { ...r, differences: r.differences.filter((x) => x.field !== d.field) } : r));
      await load();
    } catch (err) {
      setDrawerError(extractError(err, 'Alan güncellenemedi.'));
    }
  };

  const doSalesDeliveryConfirmation = async (confirmation) => {
    setBusyKey('sales-confirm', true);
    setDrawerError(null);
    const entryDate = detail?.report_status?.draft_delivered_date || detail?.report_status?.excel_unconfirmed_draft_date;
    try {
      const res = await updateSample(drawerId, {
        sales_delivery_confirmation: confirmation,
        ...(confirmation !== 'draft_not_sent' && entryDate ? { draft_report_entry_date: entryDate } : {}),
      });
      setDetail(res.data);
      setNotice(`${res.data.study_code}: Teslimat teyidi kaydedildi.`);
      await load();
    } catch (err) {
      setDrawerError(extractError(err, 'Teyit kaydedilemedi.'));
    } finally {
      setBusyKey('sales-confirm', false);
    }
  };

  const doWorkflow = async (step, body, { rethrow = false } = {}) => {
    setBusyKey(`wf-${step}`, true);
    setDrawerError(null);
    try {
      const res = await sampleWorkflowAction(drawerId, step, body);
      setDetail(res.data);
      await load();
      return res;
    } catch (err) {
      setDrawerError(extractError(err, 'İş akışı adımı güncellenemedi.'));
      if (rethrow) throw err;
    } finally {
      setBusyKey(`wf-${step}`, false);
    }
  };

  /* ---------------- Satır aksiyonları ---------------- */
  const handleWorkflowOrPlan = async (row) => {
    setError(null);
    setNotice(null);
    if (row.request_only || row.study_code_pending) {
      await openDrawer(row.id);
      return;
    }
    if (row.scheduled && row.study?.id) {
      if (canOpenPlanning) navigate('/planning', { state: { selectedStudyId: row.study.id } });
      else openDrawer(row.id);
      return;
    }
    if (!perms.can_plan) {
      openDrawer(row.id);
      setNotice('Bu çalışmanın takvimi henüz oluşturulmadı; yetkili bir Çalışma Yöneticisi / Planlama Koordinatörü planlamalıdır.');
      return;
    }
    await openDrawer(row.id);
    setNotice('Deney başlangıcını seçip çalışma planını oluşturun. Uygulama ve bitiş tarihleri protokolden hesaplanır.');
  };

  const handleDocx = async (row) => {
    setError(null);
    setBusyKey(`docx-${row.id}`, true);
    try {
      const filenameCode = row.study?.export_study_code || (row.parent_sample_id
        ? `${row.display_study_code}_${row.template_code}_${row.study?.id || row.id}`
        : row.official_study_code || row.study_code);
      await downloadSampleStudyPlan(row.id, filenameCode);
      await load();
    } catch (err) {
      setError(await extractBlobError(err, 'Study Plan indirilemedi.'));
    } finally {
      setBusyKey(`docx-${row.id}`, false);
    }
  };

  const canDelete = Boolean(perms.can_delete) && !isReadOnly;

  const deletableFilteredIds = useMemo(
    () => filtered.map((r) => r.id),
    [filtered]
  );

  useEffect(() => {
    setSelectedIds((prev) => {
      if (!prev.length) return prev;
      const visible = new Set(deletableFilteredIds);
      const next = prev.filter((id) => visible.has(id));
      return next.length === prev.length ? prev : next;
    });
  }, [deletableFilteredIds]);

  useEffect(() => {
    setStudyNoteDraft(detail?.study_note || '');
    setStudyNoteSaved(false);
  }, [detail?.id, detail?.study_note]);

  const allVisibleSelected =
    deletableFilteredIds.length > 0 && deletableFilteredIds.every((id) => selectedIds.includes(id));

  const toggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(deletableFilteredIds);
    }
  };

  const toggleSelectRow = (id) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const saveStudyNote = async () => {
    if (!detail?.id) return;
    setStudyNoteSaving(true);
    setStudyNoteSaved(false);
    setDrawerError(null);
    try {
      const { data: updated } = await updateSample(detail.id, { study_note: studyNoteDraft });
      setDetail(updated);
      setStudyNoteDraft(updated?.study_note || '');
      setStudyNoteSaved(true);
      await load();
    } catch (err) {
      setDrawerError(extractError(err, 'Çalışma notu kaydedilemedi.'));
    } finally {
      setStudyNoteSaving(false);
    }
  };

  const handleConfirmBulkDelete = async () => {
    if (!selectedIds.length) return;
    setError(null);
    setNotice(null);
    setBusyKey('bulk-del', true);
    try {
      const { data: res } = await sampleApi.bulkDeleteSamples(selectedIds, true);
      if (drawerId && (res.deleted_ids?.includes(drawerId) || res.deleted_child_ids?.includes(drawerId))) closeDrawer();
      setSelectedIds([]);
      setBulkDeleteOpen(false);
      const childText = res.deleted_children_count ? `, ${res.deleted_children_count} alt çalışma` : '';
      const skippedText = res.skipped?.length ? ` (${res.skipped.length} kayıt atlandı)` : '';
      setNotice(`${res.deleted_count} kayıt${childText} ve bağlı ${res.deleted_studies_count || 0} GLP çalışması silindi.${skippedText}`);
      await load();
    } catch (err) {
      setError(extractError(err, 'Seçili kayıtlar silinemedi.'));
    } finally {
      setBusyKey('bulk-del', false);
    }
  };

  const handleConfirmDeleteRow = async () => {
    if (!deletingRow) return;
    setError(null);
    setNotice(null);
    setBusyKey(`del-${deletingRow.id}`, true);
    try {
      const { data: res } = await deleteSample(deletingRow.id, true);
      if (drawerId === deletingRow.id || res?.deleted_child_ids?.includes(drawerId)) closeDrawer();
      const label = deletingRow.parent_sample_id
        ? (deletingRow.official_study_code || deletingRow.requested_test_label || deletingRow.requested_analysis || deletingRow.study_code)
        : (deletingRow.official_study_code || deletingRow.request_code || deletingRow.requested_test_label || deletingRow.study_code);
      const childSuffix = res?.deleted_children_count
        ? ` ve bağlı ${res.deleted_children_count} alt çalışma`
        : '';
      setNotice(`'${label}'${childSuffix} kalıcı olarak silindi.`);
      setDeletingRow(null);
      await load();
    } catch (err) {
      setError(extractError(err, 'Kayıt silinemedi.'));
    } finally {
      setBusyKey(`del-${deletingRow.id}`, false);
    }
  };

  const handleConfirmResetAll = async () => {
    setError(null);
    setNotice(null);
    setBusyKey('reset-all', true);
    try {
      const { data: resData } = await resetAllOperationalData();
      closeDrawer();
      setResetAllOpen(false);
      setNotice(
        `Tüm veriler sıfırlandı (${resData.studies_deleted} GLP çalışması, ${resData.samples_deleted} numune kaydı, ${resData.documents_deleted} belge silindi).`
      );
      await load();
    } catch (err) {
      setError(extractError(err, 'Veriler sıfırlanamadı.'));
    } finally {
      setBusyKey('reset-all', false);
    }
  };

  /* ---------------- Render ---------------- */
  const solidBtn =
    'inline-flex items-center gap-1.5 bg-slate-900 hover:bg-slate-800 disabled:opacity-40 rounded px-3 py-1.5 text-xs font-medium text-white whitespace-nowrap';

  const PENDING_ACTION_ROWS = [
    { key: 'STUDY_CODE_PENDING', label: t('Çalışma kodu bekleyen', 'Awaiting study code'), dot: 'bg-amber-400', count: pendingActionCounts.STUDY_CODE_PENDING },
    { key: 'SHIPMENT_APPROVAL', label: t('Sevkiyat onayı bekleyen', 'Awaiting shipment approval'), dot: 'bg-indigo-500', count: pendingActionCounts.SHIPMENT_APPROVAL },
    ...(canSeeFinancials ? [{ key: 'INVOICE_REMINDER', label: t('Fatura hatırlatması', 'Invoice reminder'), dot: 'bg-rose-500', count: pendingActionCounts.INVOICE_REMINDER }] : []),
    { key: 'OVERDUE_DRAFT', label: t('Taslak raporu geciken', 'Overdue draft report'), dot: 'bg-red-600', count: pendingActionCounts.OVERDUE_DRAFT },
    ...(canSeeFinancials ? [{ key: 'FINAL_PAYMENT_HOLD', label: t('Final ödeme bekleyen', 'Final awaiting payment'), dot: 'bg-orange-500', count: pendingActionCounts.FINAL_PAYMENT_HOLD }] : []),
  ];

  return (
    <div className="space-y-5">
      {/* Başlık + üst aksiyonlar */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold tracking-tight text-slate-900">Numune &amp; Çalışma Takip</h2>
          <p className="text-sm text-slate-500">
            Tüm çalışmalar
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canExportExcel && perms.can_export_excel !== false && (
          <button
            type="button"
            className={ghostBtn}
            disabled={busy['tracking-excel']}
            onClick={async () => {
              setBusyKey('tracking-excel', true);
              setError(null);
              try {
                await sampleApi.downloadSampleTrackingExcel();
              } catch (err) {
                setError(await extractBlobError(err, 'Çalışma listesi indirilirken hata oluştu.'));
              } finally {
                setBusyKey('tracking-excel', false);
              }
            }}
          >
            {busy['tracking-excel'] ? <Loader2 className="w-3 h-3 animate-spin" /> : <FileDown className="w-3 h-3" />}
            {t('Tüm Çalışmaları Excel İndir')}
          </button>
          )}
          {isYigit && (
            <button
              type="button"
              data-testid="samples-reset-all-btn"
              onClick={() => setResetAllOpen(true)}
              className="inline-flex items-center gap-1.5 border border-[#FECDCA] bg-[#FEF3F2] hover:bg-[#FEE4E2] rounded px-2.5 py-1.5 text-xs font-semibold text-[#B42318] whitespace-nowrap"
            >
              <Trash2 className="w-3.5 h-3.5" /> Tüm Verileri Sıfırla
            </button>
          )}
          {perms.can_create && !isReadOnly && (
            <button type="button" className={ghostBtn} onClick={() => openDrawer('new')}>
              <Plus className="w-3 h-3" /> Yeni Kayıt
            </button>
          )}
        </div>
      </div>

      {error && <div className="border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 rounded">{t(error)}</div>}
      {notice && (
        <div className="border border-slate-200 bg-white text-slate-700 px-3 py-2 text-xs rounded flex items-start justify-between gap-3">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)} className="text-slate-400 hover:text-slate-700" aria-label="Kapat">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Özet şeridi */}
      <div className="grid grid-cols-1 lg:grid-cols-[1fr_auto] border border-slate-200 bg-white rounded-lg overflow-hidden">
        <div className="grid grid-cols-2 md:grid-cols-4 divide-x divide-slate-200">
          {[
            { key: 'expected', label: 'Beklenen Numune', dot: STATUS_META.EXPECTED.dot },
            { key: 'planned', label: 'Planlanan Çalışma', dot: STATUS_META.PLANNED.dot },
            { key: 'ongoing', label: 'Devam Eden Çalışma', dot: STATUS_META.ONGOING.dot },
            { key: 'overdue', label: 'Gecikmiş İş', dot: 'bg-red-500', alert: true },
          ].map((cardItem) => (
            <button
              key={cardItem.key}
              type="button"
              data-testid={`kpi-card-${cardItem.key}`}
              onClick={() =>
                cardItem.key === 'overdue'
                  ? setFilter((f) => ({ ...f, status: 'ALL', openOnly: false, subPhase: 'ALL', pendingAction: 'ALL', overdue: !f.overdue }))
                  : setFilter((f) => ({
                      ...f,
                      overdue: false,
                      openOnly: false,
                      subPhase: 'ALL',
                      pendingAction: 'ALL',
                      status: f.status === cardItem.key.toUpperCase() && !f.openOnly ? 'ALL' : cardItem.key.toUpperCase(),
                    }))
              }
              className="flex flex-col justify-center text-left px-5 py-4 hover:bg-slate-50"
            >
              <span className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wider text-slate-500">
                <Dot cls={cardItem.dot} /> {cardItem.label}
              </span>
              <span className={`block mt-1.5 text-2xl font-semibold tabular-nums ${cardItem.alert && cardCounts.overdue ? 'text-red-700' : 'text-slate-900'}`}>
                {summary ? cardCounts[cardItem.key] : '—'}
              </span>
            </button>
          ))}
        </div>
        <div
          data-testid="pending-actions-card"
          className="border-t lg:border-t-0 lg:border-l border-slate-200 px-4 py-3.5 min-w-[270px]"
        >
          <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500 px-1.5">
            {t('Bekleyen Aksiyonlar', 'Pending Actions')}
          </p>
          <ul className="mt-1.5 space-y-0.5">
            {PENDING_ACTION_ROWS.map((act) => {
              const active = filter.pendingAction === act.key;
              return (
                <li key={act.key}>
                  <button
                    type="button"
                    data-testid={`pending-action-${act.key}`}
                    onClick={() =>
                      setFilter((f) => ({
                        ...f,
                        status: 'ALL',
                        openOnly: false,
                        overdue: false,
                        subPhase: 'ALL',
                        pendingAction: active ? 'ALL' : act.key,
                      }))
                    }
                    className={`w-full flex items-center justify-between gap-4 rounded-md px-1.5 py-1 text-xs transition ${
                      active
                        ? 'bg-blue-50 text-blue-800 font-semibold'
                        : 'text-slate-700 hover:bg-slate-50 hover:text-slate-900'
                    }`}
                  >
                    <span className="inline-flex items-center gap-2 min-w-0 truncate">
                      <Dot cls={act.dot} />
                      <span className="truncate">{act.label}</span>
                    </span>
                    <span
                      className={`font-mono tabular-nums rounded-full px-1.5 py-0.2 text-[11px] ${
                        active
                          ? 'bg-blue-600 text-white'
                          : act.count > 0
                          ? 'bg-slate-100 text-slate-800 font-semibold'
                          : 'text-slate-400'
                      }`}
                    >
                      {act.count}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      </div>

      {/* Filtre ve kontrol çubuğu — Satır 1: Arama + GLP + ÇY + Satış + Sıralama */}
      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          value={filter.q}
          onChange={(e) => setFilter({ ...filter, q: e.target.value })}
          placeholder={t('GLP no, test adı, numune veya sponsor ara…', 'Search GLP number, test, sample or sponsor…')}
          className="h-8 flex-1 min-w-[180px] max-w-[235px] border border-slate-300 rounded-lg px-2.5 text-xs focus:outline-none focus:ring-1 focus:ring-purple-600"
        />
        <div className="inline-flex h-8 shrink-0 items-center border border-slate-200 bg-white rounded-lg p-0.5 text-xs">
          {[
            { key: 'ALL', label: 'Tümü', n: typeUniverse.length },
            { key: 'GLP', label: 'GLP', n: countByGlp('GLP') },
            { key: 'NON-GLP', label: 'Non-GLP', n: countByGlp('NON-GLP') },
          ].map((g) => (
            <button
              key={g.key}
              type="button"
              onClick={() => setFilter({ ...filter, glp: g.key })}
              className={`inline-flex h-full items-center gap-1 rounded-md px-2 text-xs font-medium ${
                filter.glp === g.key ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              {g.label}
              <span className={`font-mono tabular-nums ${filter.glp === g.key ? 'text-slate-300' : 'text-slate-400'}`}>{g.n}</span>
            </button>
          ))}
        </div>

        <FilterDropdown
          testId="sponsor-filter"
          clearTestId="clear-sponsor-filter"
          icon={Building2}
          prefix={t('Firma:', 'Sponsor:')}
          ariaLabel={t('Firma / Sponsor filtresi', 'Sponsor filter')}
          clearAriaLabel={t('Firma filtresini temizle', 'Clear Sponsor filter')}
          value={filter.sponsor}
          emptyValue="ALL"
          onChange={(nextVal) => setFilter({ ...filter, sponsor: nextVal })}
          options={[
            { key: 'ALL', label: t('Tümü', 'All'), count: sponsorUniverse.length },
            ...sponsorOptions,
          ]}
          searchable
          searchPlaceholder={t('Firma / sponsor ara…', 'Search sponsor…')}
          emptyText={t('Eşleşen firma yok', 'No matching sponsor')}
        />

        <FilterDropdown
          testId="study-director-filter"
          clearTestId="clear-study-director-filter"
          icon={UserCheck}
          prefix={t('ÇY:', 'SD:')}
          ariaLabel={t('Çalışma Yöneticisi filtresi', 'Study Director filter')}
          clearAriaLabel={t('Çalışma Yöneticisi filtresini temizle', 'Clear Study Director filter')}
          value={filter.sd}
          emptyValue="ALL"
          onChange={(nextVal) => setFilter({ ...filter, sd: nextVal, openOnly: false })}
          options={[
            { key: 'ALL', label: t('Tümü', 'All'), count: sdUniverse.length },
            ...studyDirectorOptions,
          ]}
          searchable
          searchPlaceholder={t('Çalışma yöneticisi ara…', 'Search study director…')}
          emptyText={t('Eşleşen kişi yok', 'No match')}
        />

        <FilterDropdown
          testId="sales-manager-filter"
          clearTestId="clear-sales-manager-filter"
          icon={Briefcase}
          prefix={t('Satış:', 'Sales:')}
          ariaLabel={t('Satış Sorumlusu filtresi', 'Sales Manager filter')}
          clearAriaLabel={t('Satış Sorumlusu filtresini temizle', 'Clear Sales Manager filter')}
          value={filter.sales}
          emptyValue="ALL"
          onChange={(nextVal) => setFilter({ ...filter, sales: nextVal })}
          options={[
            { key: 'ALL', label: t('Tümü', 'All'), count: salesUniverse.length },
            ...salesManagerOptions,
          ]}
          searchable
          searchPlaceholder={t('Satış sorumlusu ara…', 'Search sales manager…')}
          emptyText={t('Eşleşen kişi yok', 'No match')}
        />

        <DateRangeFilter
          mode={filter.dateMode}
          from={filter.dateFrom}
          to={filter.dateTo}
          onChange={({ dateMode, dateFrom, dateTo }) =>
            setFilter((prev) => ({ ...prev, dateMode, dateFrom, dateTo }))
          }
          align="right"
        />

        <FilterDropdown
          testId="sort-order-filter"
          clearTestId="clear-sort-order-filter"
          icon={ArrowUpDown}
          prefix={t('Sıra:', 'Sort:')}
          ariaLabel={t('Sıralama', 'Sort by')}
          clearAriaLabel={t('Sıralamayı sıfırla', 'Reset sort')}
          value={openedSort}
          emptyValue=""
          onChange={(nextVal) => setOpenedSort(nextVal)}
          options={[
            { key: '', label: t('Varsayılan', 'Default') },
            { key: 'quote_group', label: t('Teklife Göre Grupla', 'Group by Quote') },
            { key: 'newest', label: t('Açılış · Yeniden eskiye', 'Opened · Newest') },
            { key: 'oldest', label: t('Açılış · Eskiden yeniye', 'Opened · Oldest') },
          ]}
          align="right"
        />
      </div>

      {/* Satır 2: Durum sekmeleri + (Devam eden seçiliyse) alt aşama hapları */}
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <div className="flex flex-wrap items-center gap-1">
          {[{ key: 'ALL', label: 'Tüm Durumlar', n: glpFilteredItems.length }, ...STATUS_ORDER.map((s) => ({ key: s, label: STATUS_META[s].label, n: countBy(s) }))].map((c) => (
            <button
              key={c.key}
              type="button"
              onClick={() => setFilter({ ...filter, status: c.key, openOnly: false, subPhase: 'ALL', pendingAction: 'ALL' })}
              className={`inline-flex items-center gap-1.5 rounded px-2 py-1 text-xs ${
                filter.status === c.key && !filter.openOnly && filter.subPhase === 'ALL' && filter.pendingAction === 'ALL' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
              }`}
            >
              {c.key !== 'ALL' && <Dot cls={STATUS_META[c.key].dot} />}
              {c.label}
              <span className={`font-mono tabular-nums ${filter.status === c.key && !filter.openOnly && filter.subPhase === 'ALL' && filter.pendingAction === 'ALL' ? 'text-slate-300' : 'text-slate-400'}`}>{c.n}</span>
            </button>
          ))}
        </div>

        {(filter.status === 'ONGOING' || ['IN_EXPERIMENT', 'IN_REPORTING_QA', 'CUSTOMER_REVIEW', 'CONFIRMATION_PENDING'].includes(filter.subPhase)) && (
          <div className="flex flex-wrap items-center gap-1.5 border-l border-slate-200 pl-3">
            {[
              {
                key: 'IN_EXPERIMENT',
                label: t('Sahada Deneyde', 'In Experiment'),
                count: subPhaseCounts.IN_EXPERIMENT,
                activeCls: 'bg-emerald-600 text-white border-emerald-600',
                idleCls: 'border-emerald-200 bg-emerald-50/70 text-emerald-800 hover:bg-emerald-100',
              },
              {
                key: 'IN_REPORTING_QA',
                label: t('Rapor / QA Aşamasında', 'In Reporting / QA'),
                count: subPhaseCounts.IN_REPORTING_QA,
                activeCls: 'bg-blue-600 text-white border-blue-600',
                idleCls: 'border-blue-200 bg-blue-50/70 text-blue-800 hover:bg-blue-100',
              },
              {
                key: 'CUSTOMER_REVIEW',
                label: t('Müşteri İncelemesinde', 'In Customer Review'),
                count: subPhaseCounts.CUSTOMER_REVIEW,
                activeCls: 'bg-violet-600 text-white border-violet-600',
                idleCls: 'border-violet-200 bg-violet-50/70 text-violet-800 hover:bg-violet-100',
              },
              {
                key: 'CONFIRMATION_PENDING',
                label: t('Teyit Bekleyen', 'Confirmation Pending'),
                count: subPhaseCounts.CONFIRMATION_PENDING,
                activeCls: 'bg-orange-600 text-white border-orange-600',
                idleCls: 'border-orange-200 bg-orange-50/70 text-orange-800 hover:bg-orange-100',
              },
            ].map((p) => {
              const active = filter.subPhase === p.key;
              return (
                <button
                  key={p.key}
                  type="button"
                  data-testid={`subphase-pill-${p.key}`}
                  onClick={() =>
                    setFilter((f) => ({
                      ...f,
                      overdue: false,
                      subPhase: active ? 'ALL' : p.key,
                    }))
                  }
                  className={`inline-flex items-center gap-1.5 border rounded-full px-2.5 py-0.5 text-[11px] font-medium transition ${
                    active ? p.activeCls : p.idleCls
                  }`}
                >
                  <span>{p.label}</span>
                  <span className="font-mono font-semibold tabular-nums">({p.count})</span>
                </button>
              );
            })}
          </div>
        )}

        {(filter.sd !== 'ALL' ||
          filter.sales !== 'ALL' ||
          filter.sponsor !== 'ALL' ||
          Boolean(filter.dateFrom || filter.dateTo) ||
          Boolean(filter.quoteFilter) ||
          filter.openOnly ||
          filter.overdue ||
          filter.subPhase !== 'ALL' ||
          filter.pendingAction !== 'ALL') && (
          <button
            type="button"
            data-testid="clear-active-filters"
            onClick={() =>
              setFilter({
                ...filter,
                sd: 'ALL',
                sales: 'ALL',
                sponsor: 'ALL',
                dateFrom: '',
                dateTo: '',
                quoteFilter: null,
                openOnly: false,
                overdue: false,
                subPhase: 'ALL',
                pendingAction: 'ALL',
              })
            }
            className="text-xs text-purple-700 hover:underline font-medium"
          >
            {[
              filter.sponsor !== 'ALL' ? t(`Firma: ${activeSponsorLabel}`, `Sponsor: ${activeSponsorLabel}`) : '',
              filter.sd !== 'ALL' ? t(`ÇY: ${activeSdLabel}`, `SD: ${activeSdLabel}`) : '',
              filter.sales !== 'ALL' ? t(`Satış: ${activeSalesLabel}`, `Sales: ${activeSalesLabel}`) : '',
              filter.dateFrom || filter.dateTo
                ? `${DATE_FILTER_MODES.find((m) => m.key === filter.dateMode)?.shortLabel || 'Tarih'}: ${fmtD(filter.dateFrom)}–${fmtD(filter.dateTo)}`
                : '',
              filter.quoteFilter ? `Teklif: ${activeQuoteInfo?.quoteNo || filter.quoteFilter.quoteNo || ''}` : '',
              filter.overdue ? t('Gecikmiş', 'Overdue') : '',
              filter.pendingAction !== 'ALL'
                ? (PENDING_ACTION_ROWS.find((r) => r.key === filter.pendingAction)?.label || filter.pendingAction)
                : '',
              filter.subPhase !== 'ALL' ? filter.subPhase : '',
            ]
              .filter(Boolean)
              .join(' · ')}
            {t(' — filtreyi temizle', ' — clear filter')}
          </button>
        )}
      </div>

      {/* Seçili Teklif Odak Şeridi */}
      {activeQuoteInfo && (
        <div
          data-testid="active-quote-banner"
          className="mb-2 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-purple-200 bg-purple-50/70 px-4 py-2 text-xs text-purple-950"
        >
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <FileText className="w-3.5 h-3.5 text-purple-600 shrink-0" />
            <span className="font-semibold">Teklif:</span>
            <span className="font-mono font-semibold text-purple-900">{activeQuoteInfo.quoteNo}</span>
            {(activeQuoteInfo.quoteDate || activeQuoteInfo.validUntil) && (
              <span className="font-mono text-[11px] text-purple-700">
                ({fmtD(activeQuoteInfo.quoteDate)} – {fmtD(activeQuoteInfo.validUntil)})
              </span>
            )}
            <span className="rounded-full bg-purple-200/70 px-2 py-0.5 text-[10px] font-semibold text-purple-900">
              {activeQuoteInfo.sampleCount} Numune
            </span>
            {activeQuoteInfo.sponsorName && (
              <span className="text-slate-600 truncate max-w-[260px]">· {activeQuoteInfo.sponsorName}</span>
            )}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {(perms.can_add_quote_sample || perms.can_create) && !isReadOnly && activeQuoteInfo.sourceSample && (
              <button
                type="button"
                data-testid="banner-add-quote-sample-btn"
                onClick={() =>
                  setAddQuoteSampleTarget({
                    sourceSample: activeQuoteInfo.sourceSample,
                    quoteSummary: activeQuoteInfo.quoteSummary,
                  })
                }
                className="inline-flex items-center gap-1 rounded-md bg-purple-700 hover:bg-purple-800 px-2.5 py-1 text-[11px] font-semibold text-white"
              >
                <Plus className="w-3 h-3" /> Bu Teklife Numune Ekle
              </button>
            )}
            <button
              type="button"
              data-testid="banner-clear-quote-filter-btn"
              onClick={() => setFilter((prev) => ({ ...prev, quoteFilter: null }))}
              className="rounded-md border border-purple-200 bg-white hover:bg-purple-50 px-2.5 py-1 text-[11px] font-medium text-purple-800"
            >
              Tümünü Göster
            </button>
          </div>
        </div>
      )}

      {/* Toplu silme seçim çubuğu (yalnızca SYSADMIN) */}
      {canDelete && selectedIds.length > 0 && (
        <div
          data-testid="bulk-delete-bar"
          className="mb-2 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-4 py-2 text-xs text-[#912018]"
        >
          <span className="font-semibold">
            {selectedIds.length} {t('kayıt seçildi', 'records selected')}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setSelectedIds([])}
              className="rounded-md border border-[#FECDCA] bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              {t('Seçimi Temizle', 'Clear Selection')}
            </button>
            <button
              type="button"
              data-testid="bulk-delete-btn"
              onClick={() => setBulkDeleteOpen(true)}
              disabled={busy['bulk-del']}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#D92D20] px-3 py-1 text-xs font-semibold text-white hover:bg-[#B42318] disabled:opacity-50"
            >
              <Trash2 className="w-3.5 h-3.5" />
              {t(`Seçilenleri Sil (${selectedIds.length})`, `Delete Selected (${selectedIds.length})`)}
            </button>
          </div>
        </div>
      )}

      {/* Tablo — table-fixed ile masaüstü ekranlarda sıfır yatay taşma */}
      <div className="border border-slate-200 bg-white rounded-lg overflow-x-auto">
        <table className="w-full min-w-[960px] table-fixed text-xs">
          <thead className="border-b border-slate-200 text-[10px] uppercase tracking-wider text-slate-500 bg-slate-50/60">
            <tr>
              {canDelete && (
                <th className="w-8 px-1.5 py-2.5 text-center">
                  <input
                    type="checkbox"
                    data-testid="select-all-samples-checkbox"
                    aria-label={t('Görünür kayıtların tümünü seç', 'Select all visible records')}
                    checked={allVisibleSelected}
                    disabled={deletableFilteredIds.length === 0}
                    onChange={toggleSelectAll}
                    className="h-3.5 w-3.5 rounded border-slate-300 accent-purple-600 cursor-pointer"
                  />
                </th>
              )}
              <th className="w-[18%] text-left px-2 py-2.5 font-medium">{t('Talep / Çalışma', 'Request / Study')}</th>
              <th className="w-[7%] text-left px-1.5 py-2.5 font-medium whitespace-nowrap">{t('Açılış', 'Opened')}</th>
              <th className="w-[17%] text-left px-2 py-2.5 font-medium">Test maddesi / Sponsor</th>
              <th className="w-[10%] text-left px-1.5 py-2.5 font-medium">Numune</th>
              <th className="w-[10%] text-left px-1.5 py-2 font-medium leading-tight">{t('Çalışma Yöneticisi', 'Study Director')}</th>
              <th className="w-[9%] text-left px-1.5 py-2 font-medium leading-tight">{t('Satış Sorumlusu', 'Sales Manager')}</th>
              <th className="w-[10%] text-left px-1.5 py-2.5 font-medium">Takvim</th>
              <th className="w-[11%] text-left px-1.5 py-2.5 font-medium">Durum</th>
              <th className="w-[5.5%] text-left px-1.5 py-2 font-medium leading-tight">İş akışı</th>
              <th className="w-9 px-1.5 py-2.5 text-right font-medium" aria-label="Aksiyonlar"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr>
                <td colSpan={canDelete ? 11 : 10} className="px-4 py-10 text-center text-slate-400">
                  Yükleniyor…
                </td>
              </tr>
            ) : filtered.length === 0 ? (
              <tr>
                <td colSpan={canDelete ? 11 : 10} className="px-4 py-10 text-center text-slate-400">
                  Filtreye uyan numune / çalışma kaydı yok.
                </td>
              </tr>
            ) : (
              filtered.map((r) => {
                const sm = STATUS_META[r.status] || STATUS_META.EXPECTED;
                const prog = r.workflow_progress || { done: r.progress || 0, total: 11 };
                const testNames = trackingTestNames(r);
                const childTests = Array.isArray(r.test_records) ? r.test_records : [];
                const hasChildTests = childTests.length > 0;
                const isExpanded = hasChildTests && !collapsedRequestIds[r.id];
                const rowSelected = selectedIds.includes(r.id);
                return (
                  <React.Fragment key={r.id}>
                  <tr
                    data-testid={`sample-row-${r.id}`}
                    onClick={() => openDrawer(r.id)}
                    className={`hover:bg-slate-50/80 cursor-pointer ${rowSelected ? 'bg-purple-50/40' : ''} ${isExpanded ? 'bg-white' : ''}`}
                  >
                    {canDelete && (
                      <td className="px-1.5 py-2.5 align-top text-center" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          data-testid={`select-sample-checkbox-${r.id}`}
                          aria-label={`${r.request_code || r.study_code} seç`}
                          checked={rowSelected}
                          onChange={() => toggleSelectRow(r.id)}
                          className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 accent-purple-600 cursor-pointer"
                        />
                      </td>
                    )}
                    <td className="px-2 py-2.5 align-top overflow-hidden">
                      <div className="flex items-center gap-1 flex-wrap">
                        {hasChildTests && (
                          <button
                            type="button"
                            data-testid={`toggle-subrows-${r.id}`}
                            aria-expanded={isExpanded}
                            aria-label={isExpanded ? 'Bağlı çalışmaları gizle' : 'Bağlı çalışmaları göster'}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleExpandRequest(r.id);
                            }}
                            className="inline-flex items-center gap-0.5 rounded-md border border-purple-200 bg-purple-50 hover:bg-purple-100 px-1.5 py-0.5 text-[10px] font-semibold text-purple-800 transition"
                            title={isExpanded ? 'Bağlı çalışmaları daralt' : 'Bağlı çalışmaları genişlet'}
                          >
                            {isExpanded ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                            <span>{childTests.length} çalışma</span>
                          </button>
                        )}
                        {r.serial_no != null && (
                          <span className="font-mono text-[10px] text-slate-400 tabular-nums">#{r.serial_no}</span>
                        )}
                        <span className="font-mono text-[11px] font-semibold text-slate-900 break-all">{r.request_code || r.study_code}</span>
                        {(r.glp_type || 'GLP') === 'NON-GLP' && (
                          <span className="border border-slate-300 bg-slate-50 rounded px-1 py-0.5 text-[9px] font-mono text-slate-600">
                            NON-GLP
                          </span>
                        )}
                        {r.legacy_archive && (
                          <span className="border border-slate-200 bg-slate-100 rounded px-1 py-0.5 text-[9px] font-medium text-slate-500">
                            Excel Arşiv
                          </span>
                        )}
                      </div>
                      {(() => {
                        const qLabel = formatQuotePillLabel(r);
                        if (!qLabel) return null;
                        const isMulti = (r.quote_summary?.sample_count || 0) > 1;
                        const isFilteredQuote = Boolean(filter.quoteFilter && matchesQuoteFilter(r, filter.quoteFilter));
                        return (
                          <button
                            type="button"
                            data-testid={`quote-pill-${r.id}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggleQuoteFilterFromSample(r);
                            }}
                            title={
                              isFilteredQuote
                                ? 'Teklif filtresini kaldır'
                                : 'Bu teklife bağlı numuneleri filtrele'
                            }
                            className={`mt-1 inline-flex max-w-full items-center gap-1 rounded border px-1.5 py-0.5 font-mono text-[10px] transition truncate ${
                              isFilteredQuote
                                ? 'border-purple-500 bg-purple-600 text-white font-semibold'
                                : isMulti
                                ? 'border-indigo-200 bg-indigo-50 text-indigo-800 font-semibold hover:bg-indigo-100'
                                : 'border-slate-200 bg-slate-50 text-slate-600 hover:border-purple-300 hover:bg-purple-50 hover:text-purple-800'
                            }`}
                          >
                            <span className="truncate">{qLabel}</span>
                          </button>
                        );
                      })()}
                      {r.official_study_code && r.official_study_code !== r.request_code && (
                        <p className="mt-0.5 text-[11px] text-slate-700 truncate" title={r.official_study_code}>{t('Çalışma', 'Study')} · <span className="font-mono">{r.official_study_code}</span></p>
                      )}
                      {r.study_code_pending && !r.request_only && <p className="mt-0.5 text-[11px] text-amber-800">
                        {t('Çalışma kodu bekleniyor', 'Awaiting study code')}
                      </p>}
                      {!isExpanded && (
                        <div
                          className="mt-0.5 flex items-center gap-1.5 text-[11px] text-slate-500 min-w-0"
                          title={testNames.length ? testNames.map((n) => t(n)).join('\n') : undefined}
                        >
                          {testNames.length ? (
                            <>
                              <p className="truncate min-w-0 flex-1">{t(testNames[0])}</p>
                              {testNames.length > 1 && (
                                <span
                                  data-testid={`collapsed-extra-tests-${r.id}`}
                                  className="shrink-0 rounded bg-slate-100 border border-slate-200 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-600"
                                >
                                  {`+${testNames.length - 1}`}
                                </span>
                              )}
                            </>
                          ) : (
                            <p>—</p>
                          )}
                        </div>
                      )}
                      {isExpanded && (
                        <p className="mt-0.5 text-[10px] text-slate-400 truncate">
                          {t('Ana talep · bağlı çalışmalar aşağıda', 'Parent request · linked studies below')}
                        </p>
                      )}
                    </td>
                    <td className="px-1.5 py-2.5 align-top whitespace-nowrap font-mono text-[11px] text-slate-700">{r.created_on ? fmtD(r.created_on) : '—'}</td>
                    <td className="px-2 py-2.5 align-top overflow-hidden">
                      <p className="text-slate-900 break-words leading-snug text-[11px] font-medium" title={r.test_item_name || ''}>{r.test_item_name || '—'}</p>
                      <p className="text-slate-500 mt-0.5 break-words leading-snug text-[11px]" title={r.sponsor_name || r.billing_company || ''}>{r.sponsor_name || r.billing_company || (r.quote_no ? `Teklif: ${r.quote_no}` : '—')}</p>
                    </td>
                    <td className="px-1.5 py-2.5 align-top overflow-hidden">
                      <span className="block font-mono text-[11px] text-slate-800 truncate" title={r.test_item_code || ''}>{r.test_item_code || '—'}</span>
                      <p className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500">
                        <Dot cls={(r.sample_status || '').toLowerCase().startsWith('kabul') ? 'bg-emerald-500' : 'bg-amber-400'} />
                        <span className="truncate">{r.sample_status || 'Bekleniyor'}</span>
                      </p>
                      {r.animal_status_code === 'CONSUMABLES_PENDING' && (
                        <span className="mt-1 inline-flex items-center rounded border border-amber-300 bg-amber-50 px-1 py-0.5 text-[9px] font-semibold text-amber-800 leading-tight">
                          {t('Sarf Bekleniyor', 'Consumables Pending')}
                        </span>
                      )}
                      {r.animal_status_code === 'QUARANTINE' && (
                        <span className="mt-1 inline-flex items-center rounded border border-indigo-200 bg-indigo-50 px-1 py-0.5 text-[9px] font-medium text-indigo-700">
                          {t('Karantina (+7g)', 'Quarantine (+7d)')}
                        </span>
                      )}
                      {r.animal_status_code === 'REUSE' && (
                        <span className="mt-1 inline-flex items-center rounded border border-purple-200 bg-purple-50 px-1 py-0.5 text-[9px] font-medium text-purple-700 leading-tight">
                          {t('Tekrar Kullanım', 'Animal Reuse')}
                        </span>
                      )}
                    </td>
                    <td className="px-1.5 py-2.5 align-top text-[11px] text-slate-800 truncate" title={r.test_records?.length ? t('Test bazında') : (r.study_director_name || 'Atanmamış')}>
                      {r.test_records?.length
                        ? <span className="text-slate-600">{t('Test bazında')}</span>
                        : r.study_director_name || <span className="text-slate-400 italic">Atanmamış</span>}
                    </td>
                    <td className="px-1.5 py-2.5 align-top text-[11px] text-slate-800 truncate" data-testid="row-sales-manager" title={r.sales_manager || t('Atanmamış', 'Unassigned')}>
                      {r.sales_manager ? r.sales_manager : <span className="text-slate-400 italic">{t('Atanmamış', 'Unassigned')}</span>}
                    </td>
                    <td className="px-1.5 py-2.5 align-top font-mono tabular-nums text-[11px] text-slate-700 leading-tight">
                      {r.test_records?.length ? (
                        <span className="font-sans text-[11px] text-slate-600">{t('Test bazında')}</span>
                      ) : r.dates.start ? (
                        <>
                          <span className="block whitespace-nowrap">{fmtD(r.dates.start)}</span>
                          <span className="block whitespace-nowrap text-slate-500">→ {fmtD(r.dates.end)}</span>
                          {!r.scheduled && <p className="font-sans text-[9px] text-slate-400 truncate">elle girilmiş</p>}
                          {r.date_inconsistency_warnings?.length > 0 && (
                            <span
                              className="mt-0.5 inline-flex items-center rounded border border-amber-300 bg-amber-50 px-1 py-0.5 font-sans text-[9px] font-semibold text-amber-800"
                              title={r.date_inconsistency_warnings.join('\n')}
                            >
                              {t('Tarih tutarsız', 'Date conflict')}
                            </span>
                          )}
                        </>
                      ) : (
                        <span className="font-sans text-[11px] text-slate-400">Takvim yok</span>
                      )}
                    </td>
                    <td className="px-1.5 py-2.5 align-top overflow-hidden">
                      <span className="inline-flex items-center gap-1 text-[11px] text-slate-800">
                        <Dot cls={sm.dot} />
                        <span className="truncate">{sm.label}</span>
                      </span>
                      {r.status === 'ONGOING' && (
                        <div className="mt-1 flex flex-wrap gap-1">
                          {r.ongoing_phase === 'CONFIRMATION_PENDING' ? (
                            <span className="inline-flex items-center rounded border border-orange-300 bg-orange-50 px-1 py-0.5 text-[9px] font-semibold text-orange-800 leading-tight">
                              {t(
                                r.ongoing_phase_label || 'Teyit bekleniyor',
                                r.report_status?.delivery_note_conflict_owner === 'SD_QA'
                                  ? 'SD / QA Pending'
                                  : 'Sales Pending'
                              )}
                            </span>
                          ) : r.ongoing_phase === 'CUSTOMER_REVIEW' ? (
                            <span className="inline-flex items-center rounded border border-violet-200 bg-violet-50 px-1 py-0.5 text-[9px] font-semibold text-violet-800 leading-tight">
                              {t('Müşteri incelemesinde', 'In Customer Review')}
                            </span>
                          ) : r.ongoing_phase === 'CUSTOMER_APPROVED' ? (
                            <span className="inline-flex items-center rounded border border-teal-200 bg-teal-50 px-1 py-0.5 text-[9px] font-semibold text-teal-800 leading-tight">
                              {t('Müşteri onayladı', 'Customer Approved')}
                            </span>
                          ) : r.ongoing_phase === 'IN_REPORTING_QA' ? (
                            <span className="inline-flex items-center rounded border border-blue-200 bg-blue-50 px-1 py-0.5 text-[9px] font-semibold text-blue-700 leading-tight">
                              {t('Rapor / QA Bekliyor', 'Reporting / QA')}
                            </span>
                          ) : (
                            <span className="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1 py-0.5 text-[9px] font-semibold text-emerald-700 leading-tight">
                              {t('Deney Sürüyor', 'Experiment Active')}
                            </span>
                          )}
                          {r.report_status?.final_payment_hold && (
                            <span className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-1 py-0.5 text-[9px] font-semibold text-amber-800 leading-tight">
                              {t('Final ödeme bekliyor', 'Awaiting Payment')}
                            </span>
                          )}
                          {r.contract_deadline_passed_while_payment_hold && (
                            <span
                              className="inline-flex items-center rounded border border-amber-300 bg-amber-50/70 px-1 py-0.5 text-[9px] font-semibold text-amber-900 leading-tight"
                              title={`Müşteri Taahhüt Tarihi: ${fmtD(r.contract_commitment_date)}`}
                            >
                              {t('Sözleşme geçti (Ödeme)', 'Contract Passed (Pay)')}
                            </span>
                          )}
                        </div>
                      )}
                      {r.is_overdue && (
                        <p className="mt-0.5 text-[10px] font-medium text-red-700" title={r.overdue_reasons.join('\n')}>
                          Gecikmiş
                        </p>
                      )}
                      {r.is_contract_deadline_exceeded && (
                        <span
                          className="mt-0.5 inline-flex items-center rounded border border-red-200 bg-red-50 px-1 py-0.5 text-[9px] font-semibold text-red-700 leading-tight"
                          title={`Müşteri Taahhüt Tarihi: ${fmtD(r.contract_commitment_date)}`}
                        >
                          {t('Termin Aşılıyor', 'Deadline Exceeded')}
                        </span>
                      )}
                    </td>
                    <td className="px-1.5 py-2.5 align-top whitespace-nowrap">
                      <div className="flex items-center gap-1">
                        <span className="font-mono text-[11px] tabular-nums text-slate-600">
                          {prog.done}/{prog.total}
                        </span>
                      </div>
                      <div className="mt-1 h-0.5 w-10 bg-slate-100">
                        <div className="h-full bg-slate-700" style={{ width: `${(prog.done / prog.total) * 100}%` }} />
                      </div>
                    </td>
                    <td className="px-1.5 py-2.5 align-top text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        data-testid={`row-actions-menu-${r.id}`}
                        aria-label={`${r.request_code || r.study_code} aksiyonları`}
                        aria-expanded={openRowMenu?.id === r.id}
                        onClick={(e) => toggleRowActionMenu(e, { id: r.id, isChild: false, row: r, parentRow: null, hasChildTests, childCount: childTests.length })}
                        className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition"
                        title={t('İşlemler', 'Actions')}
                      >
                        {busy[`plan-${r.id}`] || busy[`docx-${r.id}`] || busy[`del-${r.id}`]
                          ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          : <MoreHorizontal className="w-4 h-4" />}
                      </button>
                    </td>
                  </tr>
                  {isExpanded && childTests.map((child, childIdx) => {
                    const cSm = STATUS_META[child.status] || STATUS_META.EXPECTED;
                    const cProg = child.workflow_progress || { done: child.progress || 0, total: 11 };
                    const cLabel = child.requested_test_label || child.requested_analysis || '—';
                    const cTemplateReady = child.template_resolution?.can_plan !== false;
                    const cOfficialCode = child.official_study_code || null;
                    const cDates = child.dates || {};
                    const isLastChild = childIdx === childTests.length - 1;
                    return (
                      <tr
                        key={`child-${r.id}-${child.id}`}
                        data-testid={`child-sample-row-${child.id}`}
                        onClick={() => openDrawer(child.id)}
                        className={`bg-[#F8FAFC] hover:bg-purple-50/45 cursor-pointer transition-colors ${isLastChild ? 'border-b-2 border-b-slate-200/80' : ''}`}
                      >
                        {canDelete && (
                          <td className="px-1.5 py-2 align-middle text-center border-l-[3px] border-l-purple-400/80" onClick={(e) => e.stopPropagation()} />
                        )}
                        <td className={`py-2 pr-1.5 align-top overflow-hidden ${canDelete ? 'pl-2' : 'pl-3 border-l-[3px] border-l-purple-400/80'}`}>
                          <div className="flex items-start gap-1">
                            <CornerDownRight className="w-3 h-3 text-purple-400 shrink-0 mt-0.5" />
                            <div className="min-w-0 space-y-0.5">
                              <div className="flex items-center gap-1 flex-wrap">
                                {cOfficialCode ? (
                                  <span className="inline-flex items-center whitespace-nowrap rounded border border-purple-200 bg-purple-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-purple-900">
                                    {cOfficialCode}
                                  </span>
                                ) : (
                                  <span className="inline-flex items-center whitespace-nowrap rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
                                    {t('Kod bekleniyor', 'Code pending')}
                                  </span>
                                )}
                              </div>
                              <p className="text-[11px] font-medium text-slate-800 break-words leading-snug" title={cLabel}>
                                {t(cLabel)}
                              </p>
                            </div>
                          </div>
                        </td>
                        <td className="px-1.5 py-2 align-top whitespace-nowrap font-mono text-[11px] text-slate-400">
                          {child.created_on ? fmtD(child.created_on) : '—'}
                        </td>
                        <td className="px-2 py-2 align-top truncate">
                          <span className="text-[11px] text-slate-400">
                            ↳ {r.request_code || r.study_code}
                          </span>
                        </td>
                        <td className="px-1.5 py-2 align-top overflow-hidden">
                          <span className="inline-flex items-center gap-1 text-[11px] text-slate-500">
                            <Dot cls={(child.sample_status || r.sample_status || '').toLowerCase().startsWith('kabul') ? 'bg-emerald-500' : 'bg-amber-400'} />
                            <span className="truncate">{child.sample_status || r.sample_status || 'Bekleniyor'}</span>
                          </span>
                        </td>
                        <td className="px-1.5 py-2 align-top text-[11px] text-slate-800 truncate" title={child.study_director_name || 'Atanmamış'}>
                          {child.study_director_name || <span className="text-slate-400 italic">Atanmamış</span>}
                        </td>
                        <td className="px-1.5 py-2 align-top text-[11px] text-slate-400 whitespace-nowrap">
                          ↳
                        </td>
                        <td className="px-1.5 py-2 align-top font-mono tabular-nums text-[11px] text-slate-700 leading-tight">
                          {cDates.start ? (
                            <>
                              <span className="block whitespace-nowrap">{fmtD(cDates.start)}</span>
                              <span className="block whitespace-nowrap text-slate-500">→ {fmtD(cDates.end)}</span>
                              {!child.scheduled && <p className="font-sans text-[9px] text-slate-400 truncate">elle girilmiş</p>}
                            </>
                          ) : (
                            <span className="font-sans text-[11px] text-slate-400">Takvim yok</span>
                          )}
                        </td>
                        <td className="px-1.5 py-2 align-top overflow-hidden">
                          <span className="inline-flex items-center gap-1 text-[11px] text-slate-800">
                            <Dot cls={cSm.dot} />
                            <span className="truncate">{cSm.label}</span>
                          </span>
                          {child.status === 'ONGOING' && child.ongoing_phase && (
                            <div className="mt-1 flex flex-wrap gap-1">
                              {child.ongoing_phase === 'CONFIRMATION_PENDING' ? (
                                <span className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-1 py-0.5 text-[9px] font-semibold text-amber-800 leading-tight">
                                  {t('Satış teyidi bekliyor', 'Sales Pending')}
                                </span>
                              ) : child.ongoing_phase === 'CUSTOMER_APPROVED' ? (
                                <span className="inline-flex items-center rounded border border-indigo-200 bg-indigo-50 px-1 py-0.5 text-[9px] font-semibold text-indigo-700 leading-tight">
                                  {t('Müşteri Onayladı', 'Customer Approved')}
                                </span>
                              ) : (
                                <span className="inline-flex items-center rounded border border-emerald-200 bg-emerald-50 px-1 py-0.5 text-[9px] font-semibold text-emerald-700 leading-tight">
                                  {child.ongoing_phase === 'CUSTOMER_REVIEW'
                                    ? t('Müşteri incelemesinde', 'In Customer Review')
                                    : child.ongoing_phase === 'IN_REPORTING_QA'
                                    ? t('Rapor / QA Bekliyor', 'Reporting / QA')
                                    : t('Deney Sürüyor', 'Experiment Active')}
                                </span>
                              )}
                            </div>
                          )}
                          {child.is_overdue && (
                            <p className="mt-0.5 text-[10px] font-medium text-red-700" title={(child.overdue_reasons || []).join('\n')}>
                              Gecikmiş
                            </p>
                          )}
                        </td>
                        <td className="px-1.5 py-2 align-top whitespace-nowrap">
                          <div className="flex items-center gap-1">
                            <span className="font-mono text-[11px] tabular-nums text-slate-600">
                              {cProg.done}/{cProg.total}
                            </span>
                          </div>
                          <div className="mt-1 h-0.5 w-10 bg-slate-200/80">
                            <div className="h-full bg-purple-600" style={{ width: `${Math.min(100, (cProg.done / (cProg.total || 11)) * 100)}%` }} />
                          </div>
                        </td>
                        <td className="px-1.5 py-2 align-top text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                          <button
                            type="button"
                            data-testid={`row-actions-menu-${child.id}`}
                            aria-label={`${cOfficialCode || cLabel} aksiyonları`}
                            aria-expanded={openRowMenu?.id === child.id}
                            onClick={(e) => toggleRowActionMenu(e, { id: child.id, isChild: true, row: child, parentRow: r, cTemplateReady, cOfficialCode })}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition"
                            title={t('İşlemler', 'Actions')}
                          >
                            {busy[`plan-${child.id}`] || busy[`docx-${child.id}`] || busy[`del-${child.id}`]
                              ? <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              : <MoreHorizontal className="w-4 h-4" />}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                  </React.Fragment>
                );
              })
            )}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-slate-400">
        {filtered.length} / {items.length} {t('kayıt', 'records')}
      </p>

      {/* Satır Aksiyon Popover Menüsü (⋯) — sabit konumlu olduğu için tablo taşmasında kırpılmaz */}
      {openRowMenu && (() => {
        const mRow = openRowMenu.row;
        const isChild = openRowMenu.isChild;
        const canDocx = isChild
          ? Boolean(perms.can_export_study_plan && openRowMenu.cOfficialCode)
          : Boolean(!mRow.request_only && perms.can_export_study_plan);
        const docxReady = hasProtocolCapability(mRow.protocol_readiness, 'study_plan_docx', true);
        return (
          <div
            data-testid={`row-actions-popover-${mRow.id}`}
            onClick={(e) => e.stopPropagation()}
            style={{ top: openRowMenu.top, right: openRowMenu.right }}
            className="fixed z-50 w-56 rounded-lg border border-slate-200 bg-white py-1 shadow-xl text-xs"
          >
            <button
              type="button"
              data-testid={isChild ? `child-open-btn-${mRow.id}` : `row-open-btn-${mRow.id}`}
              disabled={busy[`plan-${mRow.id}`]}
              onClick={() => {
                setOpenRowMenu(null);
                if (isChild) {
                  if (openRowMenu.cTemplateReady) handleWorkflowOrPlan(mRow);
                  else openDrawer(mRow.id);
                } else {
                  handleWorkflowOrPlan(mRow);
                }
              }}
              className="flex w-full items-center gap-2 px-3 py-2 text-left text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              <Calendar className="w-3.5 h-3.5 text-slate-500 shrink-0" />
              <span>
                {isChild
                  ? (openRowMenu.cTemplateReady ? t('Takvim / Detay', 'Schedule / Detail') : t('Detayı Gör', 'View Detail'))
                  : t('İş Akışı & Takvimi Gör / Planla', 'View Workflow & Schedule / Plan')}
              </span>
            </button>
            {!isChild && (perms.can_add_quote_sample || perms.can_create) && !isReadOnly && (
              <button
                type="button"
                data-testid={`row-add-quote-sample-btn-${mRow.id}`}
                onClick={() => {
                  setOpenRowMenu(null);
                  setAddQuoteSampleTarget({ sourceSample: mRow, quoteSummary: mRow.quote_summary || null });
                }}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-purple-700 hover:bg-purple-50 font-medium"
              >
                <Plus className="w-3.5 h-3.5 text-purple-600 shrink-0" />
                <span>{t('Bu Teklife Numune Ekle', 'Add Sample to Quote')}</span>
              </button>
            )}
            {canDocx && (
              <button
                type="button"
                disabled={busy[`docx-${mRow.id}`] || !docxReady}
                title={!docxReady ? 'Bu test şablonu için Study Plan Word çıktısı henüz açılmamıştır.' : undefined}
                onClick={() => {
                  setOpenRowMenu(null);
                  handleDocx(mRow);
                }}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                {!docxReady ? <Lock className="w-3.5 h-3.5 text-slate-400 shrink-0" /> : <FileDown className="w-3.5 h-3.5 text-slate-500 shrink-0" />}
                <span>Study Plan İndir (.docx)</span>
              </button>
            )}
            {canDelete && (
              <>
                <div className="my-1 border-t border-slate-100" />
                <button
                  type="button"
                  data-testid={`delete-sample-btn-${mRow.id}`}
                  disabled={busy[`del-${mRow.id}`]}
                  onClick={() => {
                    setOpenRowMenu(null);
                    setDeletingRow(
                      isChild
                        ? { ...mRow, parent_request_code: openRowMenu.parentRow?.request_code || openRowMenu.parentRow?.study_code }
                        : mRow
                    );
                  }}
                  className="flex w-full items-center gap-2 px-3 py-2 text-left font-medium text-[#B42318] hover:bg-[#FEF3F2] disabled:opacity-40"
                >
                  <Trash2 className="w-3.5 h-3.5 shrink-0" />
                  <span>
                    {isChild
                      ? t('Alt Çalışmayı Sil', 'Delete Sub-Study')
                      : openRowMenu.hasChildTests
                      ? t(`Talebi ve ${openRowMenu.childCount} Çalışmayı Sil`, `Delete Request & ${openRowMenu.childCount} Studies`)
                      : t('Kaydı Sil', 'Delete Record')}
                  </span>
                </button>
              </>
            )}
          </div>
        );
      })()}

      {/* ============================================================= */}
      {/* SAĞDAN KAYAN ÇEKMECE                                            */}
      {/* ============================================================= */}
      {drawerId !== null && (
        <>
          <div className="fixed inset-0 bg-slate-900/20 z-40" onClick={closeDrawer} />
          <aside className="fixed top-0 right-0 bottom-0 z-50 w-full max-w-[640px] bg-white border-l border-slate-200 shadow-2xl flex flex-col">
            <header className="px-6 py-4 border-b border-slate-200 flex items-start justify-between gap-4">
              <div className="flex items-start gap-2.5 min-w-0">
                {drawerId !== 'new' && detail?.parent_sample_id && (
                  <button
                    type="button"
                    data-testid="drawer-back-to-parent-btn"
                    onClick={() => openDrawer(detail.parent_sample_id)}
                    aria-label="Ana numune kaydına dön"
                    title="Ana numune kaydına dön"
                    className="mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition"
                  >
                    <ArrowLeft className="w-4 h-4" />
                    <span className="sr-only">Ana numune kaydına dön</span>
                  </button>
                )}
                <div className="min-w-0">
                {drawerId === 'new' ? (
                  <h3 className="text-sm font-semibold text-slate-900">Yeni numune / çalışma kaydı</h3>
                ) : (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold text-slate-900">{detail?.request_code || detail?.display_study_code || detail?.study_code}</span>
                      {detail?.official_study_code && detail.official_study_code !== (detail.request_code || detail.study_code) && (
                        <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-xs text-slate-700">
                          {t('Çalışma', 'Study')} · {detail.official_study_code}
                        </span>
                      )}
                      {detail?.created_on && <span className="text-xs text-slate-500">
                        {t('Açılış', 'Opened')} · {fmtD(detail.created_on)}
                      </span>}
                      {detail?.status && (
                        <span className="inline-flex items-center gap-1.5 text-xs text-slate-700">
                          <Dot cls={STATUS_META[detail.status].dot} />
                          {STATUS_META[detail.status].label}
                        </span>
                      )}
                      {detail?.status === 'ONGOING' && detail?.ongoing_phase_label && (
                        <span
                          data-testid="drawer-ongoing-phase"
                          className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                            detail.ongoing_phase === 'CONFIRMATION_PENDING'
                              ? 'border-orange-300 bg-orange-50 text-orange-800'
                              : detail.ongoing_phase === 'CUSTOMER_REVIEW'
                              ? 'border-violet-200 bg-violet-50 text-violet-800'
                              : detail.ongoing_phase === 'CUSTOMER_APPROVED'
                              ? 'border-teal-200 bg-teal-50 text-teal-800'
                              : detail.ongoing_phase === 'IN_REPORTING_QA'
                              ? 'border-blue-200 bg-blue-50 text-blue-700'
                              : 'border-emerald-200 bg-emerald-50 text-emerald-700'
                          }`}
                        >
                          {t(
                            detail.ongoing_phase_label,
                            detail.ongoing_phase === 'CONFIRMATION_PENDING'
                              ? detail.report_status?.delivery_note_conflict_owner === 'SD_QA'
                                ? 'SD / QA Confirmation Pending'
                                : 'Sales Confirmation Pending'
                              : detail.ongoing_phase === 'CUSTOMER_REVIEW'
                              ? 'In Customer Review'
                              : detail.ongoing_phase === 'CUSTOMER_APPROVED'
                              ? 'Customer Approved · Final Pending'
                              : detail.ongoing_phase === 'IN_REPORTING_QA'
                              ? 'Reporting / QA Pending'
                              : 'Experiment Active'
                          )}
                        </span>
                      )}
                      {detail?.report_status?.final_payment_hold && (
                        <span
                          data-testid="drawer-payment-hold-badge"
                          className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800"
                        >
                          {t('Final ödeme bekliyor', 'Final Awaiting Payment')}
                        </span>
                      )}
                      {detail?.contract_deadline_passed_while_payment_hold && (
                        <span
                          data-testid="drawer-contract-passed-payment-badge"
                          className="inline-flex items-center rounded border border-amber-300 bg-amber-50/70 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900"
                        >
                          {t('Sözleşme tarihi geçti (Ödeme bekleniyor)', 'Contract Date Passed (Awaiting Payment)')}
                        </span>
                      )}
                      {detail?.animal_status_badge && (
                        <span
                          className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                            detail.animal_status_code === 'CONSUMABLES_PENDING'
                              ? 'border-amber-300 bg-amber-50 text-amber-800'
                              : detail.animal_status_code === 'QUARANTINE'
                              ? 'border-indigo-200 bg-indigo-50 text-indigo-700'
                              : 'border-purple-200 bg-purple-50 text-purple-700'
                          }`}
                        >
                          {t(detail.animal_status_badge)}
                        </span>
                      )}
                      {detail?.is_contract_deadline_exceeded && (
                        <span className="inline-flex items-center rounded border border-red-200 bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-red-700">
                          {t('Sözleşme Termini Aşılıyor', 'Contract Deadline Exceeded')}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5 truncate">
                      {detail?.requested_analysis || '—'} · {detail?.test_item_name || '—'}
                    </p>
                    {!drawerLoading && detail && <OperationalStudyStatus study={detail.study} />}
                    {detail?.overdue_reasons?.length > 0 && (
                      <p className="text-[11px] text-red-700 mt-1">{detail.overdue_reasons.join(' · ')}</p>
                    )}
                    {detail?.date_inconsistency_warnings?.length > 0 && (
                      <div
                        data-testid="drawer-date-inconsistency-warning"
                        className="mt-1.5 rounded border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-900"
                      >
                        {detail.date_inconsistency_warnings.join(' · ')}
                      </div>
                    )}
                  </>
                )}
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {canSeeAuditLogs && drawerId !== 'new' && detail && (
                  <button
                    type="button"
                    data-testid="drawer-audit-trail-btn"
                    onClick={() => {
                      const code = detail.official_study_code || detail.request_code || detail.study_code || '';
                      navigate(code ? `/audit-logs?study_code=${encodeURIComponent(code)}` : '/audit-logs');
                    }}
                    className="inline-flex items-center gap-1 border border-purple-200 bg-purple-50 hover:bg-purple-100 rounded px-2 py-1 text-[11px] font-semibold text-purple-700"
                    title="Bu çalışmanın tüm denetim izi geçmişini gör"
                  >
                    <History className="w-3 h-3" /> Denetim İzi
                  </button>
                )}
                {canDelete && drawerId !== 'new' && detail && (
                  <button
                    type="button"
                    data-testid="drawer-delete-sample-btn"
                    onClick={() => setDeletingRow(detail)}
                    className="inline-flex items-center gap-1 border border-[#FECDCA] bg-[#FEF3F2] hover:bg-[#FEE4E2] rounded px-2 py-1 text-[11px] font-semibold text-[#B42318]"
                    title={detail.test_records?.length ? `Talebi ve bağlı ${detail.test_records.length} alt çalışmayı sil` : 'Kaydı ve bağlı çalışmayı sil'}
                  >
                    <Trash2 className="w-3 h-3" /> Sil
                  </button>
                )}
                <button type="button" onClick={closeDrawer} className="text-slate-400 hover:text-slate-800" aria-label="Kapat">
                  <X className="w-4 h-4" />
                </button>
              </div>
            </header>

            <div className="flex-1 overflow-y-auto">
              {drawerError && (
                <div className="mx-6 mt-4 border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 rounded">{drawerError}</div>
              )}
              {drawerLoading || !detail ? (
                <p className="p-8 text-center text-xs text-slate-400">Yükleniyor…</p>
              ) : (
                <>
                  {drawerId !== 'new' && !detail.parent_sample_id && (detail.quote_summary || detail.quote_no || detail.sample_permissions?.can_add_quote_sample) && (
                    <div
                      data-testid="quote-siblings-strip"
                      className="border-b border-slate-200 bg-slate-50/70 px-6 py-3 space-y-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2 min-w-0 text-xs">
                          <FileText className="w-3.5 h-3.5 text-purple-600 shrink-0" />
                          <span className="font-semibold text-slate-700">Teklif:</span>
                          <span className="font-mono font-semibold text-slate-900">
                            {detail.quote_summary?.quote_no || detail.quote_no || (detail.quote_id ? `Teklif #${detail.quote_id}` : 'Henüz teklif no yok')}
                          </span>
                          {(detail.quote_summary?.quote_date || detail.quote_summary?.valid_until) && (
                            <span className="font-mono text-[11px] text-slate-500">
                              {fmtD(detail.quote_summary?.quote_date)} – {fmtD(detail.quote_summary?.valid_until)}
                            </span>
                          )}
                          {(detail.quote_summary?.sample_count || 1) > 1 && (
                            <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-800">
                              {detail.quote_summary.sample_count} Numune
                            </span>
                          )}
                        </div>
                        {(detail.sample_permissions?.can_add_quote_sample || perms.can_add_quote_sample || perms.can_create) && !isReadOnly && (
                          <button
                            type="button"
                            data-testid="drawer-add-quote-sample-btn"
                            onClick={() =>
                              setAddQuoteSampleTarget({
                                sourceSample: detail,
                                quoteSummary: detail.quote_summary || null,
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-md border border-purple-300 bg-purple-50 hover:bg-purple-100 px-2.5 py-1 text-[11px] font-semibold text-purple-800 whitespace-nowrap"
                          >
                            <Plus className="w-3 h-3" /> Yeni Numune Ekle
                          </button>
                        )}
                      </div>
                      {detail.quote_summary?.siblings?.length > 1 && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          {detail.quote_summary.siblings.map((sib) => {
                            const isCurrent = sib.id === detail.id;
                            const arrDt = sib.istanbul_arrival_date || sib.lab_arrival_date || sib.expected_arrival_date;
                            return (
                              <button
                                key={sib.id}
                                type="button"
                                data-testid={`quote-sibling-pill-${sib.id}`}
                                onClick={() => !isCurrent && openDrawer(sib.id)}
                                className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] transition max-w-full ${
                                  isCurrent
                                    ? 'border-purple-400 bg-purple-600 text-white font-semibold cursor-default'
                                    : 'border-slate-200 bg-white text-slate-700 hover:border-purple-300 hover:bg-purple-50'
                                }`}
                              >
                                <span className="font-mono">
                                  #{sib.position} · {sib.request_code}
                                </span>
                                {sib.test_item_name && (
                                  <span className={`truncate max-w-[130px] ${isCurrent ? 'text-purple-100' : 'text-slate-500'}`}>
                                    {sib.test_item_name}
                                  </span>
                                )}
                                {arrDt && (
                                  <span className={`font-mono text-[10px] ${isCurrent ? 'text-purple-200' : 'text-slate-400'}`}>
                                    ({fmtD(arrDt)})
                                  </span>
                                )}
                              </button>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  )}

                  {detail.parent_sample_id && (detail.study?.id || (detail.sample_permissions?.can_withdraw_test && !isReadOnly)) && (
                    <Section
                      title={detail.requested_test_label}
                      actions={
                        detail.sample_permissions?.can_withdraw_test && !isReadOnly ? (
                          <button
                            type="button"
                            data-testid="drawer-withdraw-this-test-btn"
                            onClick={() =>
                              setWithdrawTestTarget({
                                target: detail,
                                parentRequestCode: detail.request_code,
                                wasInsideChild: true,
                              })
                            }
                            className="inline-flex items-center gap-1 rounded border border-amber-300 bg-amber-50 hover:bg-amber-100 px-2 py-1 text-[11px] font-semibold text-amber-900"
                          >
                            <MinusCircle className="w-3 h-3" /> Testi Çıkar
                          </button>
                        ) : null
                      }
                    >
                      {detail.study?.id && (
                        <div className="flex flex-wrap items-center gap-3">
                          <LinkBtn onClick={() => navigate(`/studies?study_id=${detail.study.id}`)}>
                            GLP çalışmalarını aç
                          </LinkBtn>
                        </div>
                      )}
                    </Section>
                  )}

                  {(detail.test_records?.length > 0 || detail.requested_tests_confirmation_token) && (
                    <Section
                      title="Talep Edilen Testler"
                      hint="Her testin takvimi, veri girişleri ve raporları kendi kaydında izlenir."
                      actions={
                        detail.sample_permissions?.can_add_requested_test && !isReadOnly ? (
                          <button
                            type="button"
                            data-testid="drawer-add-test-btn"
                            onClick={() => setAddTestModalOpen(true)}
                            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white hover:bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-700"
                          >
                            <Plus className="w-3 h-3" /> Test Ekle
                          </button>
                        ) : null
                      }
                    >
                      {detail.test_records?.map((test) => (
                        <div
                          key={test.id}
                          className="mb-2 flex w-full items-center justify-between gap-2 rounded-md border border-slate-200 bg-white px-3 py-2 text-xs hover:bg-slate-50"
                        >
                          <button
                            type="button"
                            className="flex flex-1 min-w-0 items-center justify-between gap-3 text-left"
                            onClick={() => openDrawer(test.id)}
                          >
                            <span className="font-semibold text-slate-900 truncate">
                              {test.requested_test_label}{test.official_study_code ? ` · ${test.official_study_code}` : ''}
                            </span>
                            <span className="text-slate-600 shrink-0">
                              {test.status_label}
                            </span>
                          </button>
                          {test.can_withdraw_test && !isReadOnly && (
                            <button
                              type="button"
                              data-testid={`withdraw-test-btn-${test.id}`}
                              title="Müşteri vazgeçtiyse başlanmamış bu testi gerekçeyle çıkar"
                              onClick={(e) => {
                                e.stopPropagation();
                                setWithdrawTestTarget({
                                  target: test,
                                  parentRequestCode: detail.request_code || detail.study_code,
                                  wasInsideChild: false,
                                });
                              }}
                              className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 hover:bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900 shrink-0"
                            >
                              <MinusCircle className="w-3 h-3" /> Çıkar
                            </button>
                          )}
                        </div>
                      ))}
                      {detail.test_records?.length > 0 && detail.requested_test_label && (
                        <p className="mb-2 text-xs text-slate-600">
                          {t('Bu ekranda açık olan mevcut test', 'Test open in this panel')} · {t(detail.requested_test_label)}
                        </p>
                      )}
                      {detail.requested_tests_confirmation_token && (
                        <LinkBtn strong disabled={docBusy} onClick={async () => {
                          setDocBusy(true);
                          setDrawerError(null);
                          try {
                            const res = await sampleApi.confirmRequestedTests(detail.id, detail.requested_tests_confirmation_token);
                            setDetail(res.data);
                            await load();
                          } catch (err) {
                            setDrawerError(extractError(err, 'Talep edilen testler onaylanamadı.'));
                          } finally {
                            setDocBusy(false);
                          }
                        }}>
                          Talep edilen testleri onayla
                        </LinkBtn>
                      )}
                    </Section>
                  )}

                  {drawerId !== 'new' && (
                    <Section
                      title="Çalışma Bilgileri"
                      actions={
                        !detail.parent_sample_id &&
                        !(detail.test_records?.length > 0) &&
                        detail.sample_permissions?.can_add_requested_test &&
                        !isReadOnly ? (
                          <button
                            type="button"
                            data-testid="drawer-add-test-btn"
                            onClick={() => setAddTestModalOpen(true)}
                            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white hover:bg-slate-50 px-2 py-1 text-[11px] font-semibold text-slate-700"
                          >
                            <Plus className="w-3 h-3" /> Test Ekle
                          </button>
                        ) : null
                      }
                    >
                      <dl className="grid grid-cols-2 gap-x-6 gap-y-3">
                        {(detail.document_requested_tests?.length > 0 || (!(detail.test_records?.length > 0) && !detail.parent_sample_id)) && (
                        <Field
                          label="Belgeden Okunan Testler"
                          wide
                          value={
                            detail.document_requested_tests?.length > 0 ? (
                              <ul data-testid="document-requested-tests" className="mt-1 space-y-1.5">
                                {detail.document_requested_tests.map((rt, idx) => {
                                  const isUnclear = rt.mark_status === 'UNCLEAR';
                                  const isReady = !isUnclear && Boolean(rt.template_ready);
                                  const isDraft = isReady && data?.templates?.some((tpl) =>
                                    tpl.code === rt.catalog_template_code && tpl.lifecycle_status === 'DRAFT_TEST_MODE');
                                  return (
                                    <li
                                      key={`${rt.test_key || rt.display_label || idx}-${rt.source_page || ''}-${idx}`}
                                      data-testid="document-requested-test-row"
                                      className={`flex flex-wrap items-center justify-between gap-2 rounded border px-2.5 py-1.5 text-xs ${
                                        isUnclear
                                          ? 'border-orange-300 bg-orange-50/80 text-orange-950'
                                          : isReady
                                          ? 'border-emerald-200 bg-emerald-50/60 text-slate-900'
                                          : 'border-slate-200 bg-slate-50/70 text-slate-900'
                                      }`}
                                    >
                                      <span className="font-medium break-words">
                                        {rt.display_label || rt.raw_label || rt.name}
                                      </span>
                                      <span className="inline-flex flex-wrap items-center gap-1.5 shrink-0">
                                        {rt.source_page && (
                                          <span className="font-mono text-[10px] rounded border border-slate-200 bg-white px-1.5 py-0.5 text-slate-600">
                                            {t('Sayfa', 'Page')} {rt.source_page}
                                          </span>
                                        )}
                                        {isUnclear && (
                                          <span className="rounded border border-orange-300 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-orange-800">
                                            {t('İşaret okunamadı · Teyit bekliyor', 'Mark unreadable · Confirmation pending')}
                                          </span>
                                        )}
                                        {isReady && (
                                          <span className="rounded border border-emerald-300 bg-white px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                                            {isDraft ? t('Taslak / Test Modu', 'Draft / Test Mode') : t('Şablon hazır', 'Template ready')}
                                          </span>
                                        )}
                                      </span>
                                      {isUnclear && rt.review_id && perms.can_upload_documents && (
                                        <details className="basis-full">
                                          <summary className="cursor-pointer font-medium">
                                            {t('Kutucuğu teyit et', 'Confirm checkbox')}
                                          </summary>
                                          <button type="button" onClick={() => openTiisSource(rt)} className="text-blue-700 underline">
                                            {t('Kaynak belgeyi indir', 'Download source document')}
                                          </button>
                                          <form className="mt-2 flex flex-wrap gap-2" onSubmit={(event) => confirmTiisMark(event, rt)}>
                                            <input name="reason" required maxLength={500} aria-label={t('Teyit gerekçesi', 'Reason for confirmation')}
                                              placeholder={t('Teyit gerekçesi', 'Reason for confirmation')}
                                              className="rounded border border-slate-300 px-2 py-1" />
                                            <button type="submit" value="CHECKED" disabled={docBusy} className="rounded border px-2 py-1">
                                              {t('İşaretli', 'Checked')}
                                            </button>
                                            <button type="submit" value="UNCHECKED" disabled={docBusy} className="rounded border px-2 py-1">
                                              {t('Boş', 'Unchecked')}
                                            </button>
                                          </form>
                                        </details>
                                      )}
                                    </li>
                                  );
                                })}
                              </ul>
                            ) : (
                              <span data-testid="document-requested-tests" className="text-slate-400">
                                {detail.template_resolution?.match_basis?.startsWith('TIIS_SELECTION_')
                                  ? detail.template_resolution.reason
                                  : t('Henüz belgeden okunan test yok', 'No tests extracted from documents yet')}
                              </span>
                            )
                          }
                        />
                        )}
                        {canSeeSalesNotes && !(detail?.redacted_groups || []).includes('sales_notes') && (
                        <Field
                          label={t('Çalışma Notu', 'Study Note')}
                          wide
                          value={
                            <div data-testid="study-note-section" className="mt-1">
                              {(perms.can_edit_notes ?? perms.can_edit_sales) && !isReadOnly ? (
                                <div className="space-y-1.5">
                                  <textarea
                                    data-testid="study-note-input"
                                    rows={3}
                                    maxLength={4000}
                                    value={studyNoteDraft}
                                    onChange={(e) => {
                                      setStudyNoteDraft(e.target.value);
                                      if (studyNoteSaved) setStudyNoteSaved(false);
                                    }}
                                    placeholder={t('Çalışma ile ilgili satış notu ekleyin…', 'Add a sales note about this study…')}
                                    className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-purple-400 focus:outline-none"
                                  />
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="text-[11px] text-emerald-700 font-medium">
                                      {studyNoteSaved ? t('Not kaydedildi.', 'Note saved.') : ''}
                                    </span>
                                    <button
                                      type="button"
                                      data-testid="study-note-save-btn"
                                      disabled={studyNoteSaving || studyNoteDraft.trim() === String(detail.study_note || '').trim()}
                                      onClick={saveStudyNote}
                                      className="inline-flex items-center gap-1 rounded-md bg-slate-900 hover:bg-slate-800 disabled:opacity-40 px-2.5 py-1 text-[11px] font-medium text-white"
                                    >
                                      {studyNoteSaving ? t('Kaydediliyor…', 'Saving…') : t('Notu Kaydet', 'Save Note')}
                                    </button>
                                  </div>
                                </div>
                              ) : detail.study_note ? (
                                <div
                                  data-testid="study-note-readonly"
                                  className="rounded-lg border border-amber-200/80 bg-amber-50/50 px-3 py-2 text-xs text-slate-800 whitespace-pre-wrap break-words"
                                >
                                  {detail.study_note}
                                </div>
                              ) : (
                                <span data-testid="study-note-readonly" className="text-slate-400">
                                  {t('Henüz çalışma notu eklenmedi', 'No study note yet')}
                                </span>
                              )}
                            </div>
                          }
                        />
                        )}
                        {detail.document_conflicts?.length > 0 && (
                          <div
                            data-testid="sample-document-conflicts"
                            className="col-span-full rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950 space-y-1.5"
                          >
                            <div className="font-semibold text-amber-900">
                              {t('Yüklenen Belgeler Arasında Çelişen Bilgiler', 'Conflicting Values Across Uploaded Documents')} ({detail.document_conflicts.length})
                            </div>
                            <ul className="space-y-1">
                              {detail.document_conflicts.map((conf) => (
                                <li key={conf.field} className="rounded border border-amber-200 bg-white px-2.5 py-1.5">
                                  <span className="font-semibold">{conf.label}:</span>{' '}
                                  {(conf.values || []).map((v, vi) => (
                                    <span key={vi} className="inline-block mr-2">
                                      <strong>{v.value}</strong>{' '}
                                      <span className="text-slate-500">
                                        ({v.source_doc}{v.source_page ? `, s.${v.source_page}` : ''})
                                      </span>
                                      {vi < conf.values.length - 1 ? ' ↔' : ''}
                                    </span>
                                  ))}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                      </dl>
                      {!detail.request_only && !detail.study?.id && detail.protocol_readiness?.template_code === 'ISO_10993_11_ACUTE' && (
                        <AcuteStudyForms key={detail.id} sampleId={detail.id} documents t={t} />
                      )}
                      {!detail.request_only && detail.study?.id && allowedMenus.includes('studies') &&
                        ['ISO_10993_11_ACUTE', 'ISO_10993_10_SENS'].includes(detail.protocol_readiness?.template_code) && (
                        <LinkBtn onClick={() => navigate('/studies?study_id=' + detail.study.id)}>
                          {t('GLP çalışma kartına git', 'Open GLP study card')}
                        </LinkBtn>
                      )}
                    </Section>
                  )}

                  {/* Rev.02 Persistent Top Read-Only Tahmini Analiz Dönemi Pill + Two-Tab Switcher */}
                  {drawerId !== 'new' && detail && (() => {
                    const tpSum = salesOpsMeta?.tentative_period_summary || detail.tentative_period_summary || null;
                    const rangeText = formatTentativeMonthRange(tpSum?.start_month, tpSum?.end_month);
                    const salesBadge = Number(salesOpsMeta?.pending_action_count || 0);
                    const labBadge = Number(labOpsMeta?.pending_action_count || 0);
                    const tpStatusMeta =
                      tpSum?.status === 'APPROVED'
                        ? { cls: 'border-emerald-200 bg-emerald-50 text-emerald-800', label: 'Onaylı' }
                        : tpSum?.status === 'RETURNED'
                        ? { cls: 'border-orange-200 bg-orange-50 text-orange-800', label: 'Revizyonda' }
                        : tpSum?.status === 'PENDING_APPROVAL'
                        ? { cls: 'border-blue-200 bg-blue-50 text-blue-800', label: 'Lab Müdürü Onayında' }
                        : { cls: 'border-slate-200 bg-slate-100 text-slate-600', label: 'Bekleniyor' };
                    return (
                      <div className="border-b border-slate-200 bg-white px-6 py-3 space-y-2.5 sticky top-0 z-10">
                        <div
                          data-testid="drawer-tentative-period-pill"
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50/90 px-3 py-1.5 text-[11px]"
                        >
                          <div className="flex items-center gap-1.5 min-w-0">
                            <Calendar className="w-3.5 h-3.5 text-purple-600 shrink-0" />
                            <span className="font-semibold text-slate-700">Tahmini Analiz Dönemi:</span>
                            <span className="font-mono font-semibold text-slate-900">
                              {rangeText || 'Henüz belirlenmedi'}
                            </span>
                          </div>
                          <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${tpStatusMeta.cls}`}>
                            {tpStatusMeta.label}
                          </span>
                        </div>

                        <div
                          data-testid="drawer-workflow-tabs"
                          role="tablist"
                          className="grid grid-cols-2 gap-1.5 rounded-lg bg-slate-100 p-1"
                        >
                          <button
                            type="button"
                            role="tab"
                            aria-selected={drawerTab === 'sales'}
                            data-testid="drawer-tab-sales"
                            onClick={() => {
                              setDrawerTabUserPicked(true);
                              setDrawerTab('sales');
                            }}
                            className={`flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                              drawerTab === 'sales'
                                ? 'bg-white text-slate-900 shadow-xs'
                                : 'text-slate-600 hover:text-slate-900'
                            }`}
                          >
                            <span>Satış & Sevkiyat (01–10)</span>
                            {salesBadge > 0 && (
                              <span
                                data-testid="drawer-tab-sales-badge"
                                className="rounded-full bg-amber-100 px-1.5 py-0.2 text-[10px] font-bold text-amber-900"
                              >
                                {salesBadge}
                              </span>
                            )}
                          </button>
                          <button
                            type="button"
                            role="tab"
                            aria-selected={drawerTab === 'lab'}
                            data-testid="drawer-tab-lab"
                            onClick={() => {
                              setDrawerTabUserPicked(true);
                              setDrawerTab('lab');
                            }}
                            className={`flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                              drawerTab === 'lab'
                                ? 'bg-white text-purple-900 shadow-xs'
                                : 'text-slate-600 hover:text-slate-900'
                            }`}
                          >
                            <span>Laboratuvar & Raporlama (11–16)</span>
                            {labBadge > 0 && (
                              <span
                                data-testid="drawer-tab-lab-badge"
                                className="rounded-full bg-purple-100 px-1.5 py-0.2 text-[10px] font-bold text-purple-900"
                              >
                                {labBadge}
                              </span>
                            )}
                          </button>
                        </div>
                      </div>
                    );
                  })()}

                  {/* Ana Satış & Operasyon Sıralı İş Akışı (Sekme 1: Adım 01 -> 10) */}
                  {drawerId !== 'new' && drawerTab === 'sales' && (
                    <SalesOpsWorkflow
                      key={`sales-ops-${detail.parent_sample_id || detail.id}`}
                      sample={detail.parent_sample_id ? { ...detail, id: detail.parent_sample_id } : detail}
                      t={t}
                      onOcrStepUpload={(files) => handleDocFiles(files, '02')}
                      ocrBusy={docBusy}
                      ocrResult={docResult}
                      canApplyDiff={canApplyDiff}
                      onApplyDiff={applyDiff}
                      salesManagers={salesManagerSuggestions}
                      onStateChange={setSalesOpsMeta}
                      onSampleRefresh={async () => {
                        try {
                          const refreshed = await getSample(detail.id);
                          setDetail(refreshed.data);
                        } catch {
                          // ignore if closed
                        }
                        await load();
                      }}
                    />
                  )}

                  {/* Edirne Laboratuvar & Raporlama İş Akışı (Sekme 2: Adım 11 -> 16) */}
                  {drawerId !== 'new' && drawerTab === 'lab' && (
                    <LabOpsWorkflow
                      key={`lab-ops-${detail.id}`}
                      sample={detail}
                      t={t}
                      onStateChange={setLabOpsMeta}
                      onOpenChildTest={(childId) => openDrawer(childId)}
                      onOpenPlanning={(studyId) =>
                        navigate(studyId ? `/planning?study_id=${studyId}` : '/planning', {
                          state: { sampleToPlan: detail },
                        })
                      }
                      onLegacyWorkflowAction={async (stepNo, body) => {
                        await doWorkflow(stepNo, body, { rethrow: true });
                      }}
                      onSampleRefresh={async () => {
                        try {
                          const refreshed = await getSample(detail.id);
                          setDetail(refreshed.data);
                        } catch {
                          // ignore if closed
                        }
                        await load();
                      }}
                    />
                  )}

                  {/* Yeni Kayıt formu (drawerId === 'new') */}
                  {drawerId === 'new' && (
                  <Section
                    title={t('01) Yeni Talep — Teklif ve Müşteri Onayı', '01) New Request — Quotation and Customer Approval')}
                    actions={
                      <LinkBtn strong onClick={saveEdit} disabled={saving || docBusy}>
                        {docBusy ? 'Dosyalar ekleniyor…' : saving ? 'Kaydediliyor…' : 'Kaydet'}
                      </LinkBtn>
                    }
                  >
                    {perms.can_upload_documents && (
                      <DocUpload
                        draftMode
                        busy={docBusy}
                        onFiles={handleDraftDocFiles}
                        draftResult={draftDocResult}
                        onRemoveDraftFile={handleRemoveDraftFile}
                        draftConflicts={draftDocConflicts}
                        onApplyDraftConflict={applyDraftConflict}
                        draftDocRole={draftDocRole}
                        onDraftDocRoleChange={setDraftDocRole}
                        draftPreviews={draftDocPreviews}
                        onPreviewDraftFile={(fileId, label) => {
                          const entry = draftDocPreviews[fileId];
                          if (entry) setDraftPreviewModal({ ...entry, fileId, label });
                        }}
                      />
                    )}
                    <div className="grid grid-cols-2 gap-3">
                      <FormField label={t('Talep türü (GLP / Non-GLP)', 'Request type (GLP / Non-GLP)')} wide>
                        <select className={inputCls} value={form.glp_type || 'GLP'}
                          onChange={(event) => setForm({ ...form, glp_type: event.target.value })}>
                          <option value="GLP">GLP</option>
                          <option value="NON-GLP">Non-GLP</option>
                        </select>
                      </FormField>
                      <FormField label="Teklif no">
                        <input className={`${inputCls} font-mono`} value={form.quote_no || ''} onChange={(e) => setForm({ ...form, quote_no: e.target.value })} />
                      </FormField>
                      <FormField label="Satış Sorumlusu">
                        <input
                          className={inputCls}
                          list="new-sample-sales-managers"
                          value={form.sales_manager || ''}
                          onChange={(e) => setForm({ ...form, sales_manager: e.target.value })}
                        />
                        {salesManagerSuggestions.length > 0 && (
                          <datalist id="new-sample-sales-managers">
                            {salesManagerSuggestions.map((name) => (
                              <option key={name} value={name} />
                            ))}
                          </datalist>
                        )}
                      </FormField>
                      <FormField label="Teklif tarihi">
                        <input type="date" className={inputCls} value={form.quote_date || ''} onChange={(e) => setForm({ ...form, quote_date: e.target.value })} />
                      </FormField>
                      <FormField label="Geçerlilik tarihi">
                        <input
                          type="date"
                          data-testid="new-quote-valid-until"
                          className={inputCls}
                          value={form.quote_valid_until || ''}
                          onChange={(e) => setForm({ ...form, quote_valid_until: e.target.value })}
                        />
                      </FormField>

                      {/* Müşteri ve Yetkili Bilgileri */}
                      <div className="col-span-2 mt-1 rounded-lg border border-slate-200 bg-slate-50/50 p-3 space-y-2.5" data-testid="new-record-customer-info">
                        <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                          {t('Müşteri ve Yetkili Bilgileri', 'Customer & Contact Info')}
                        </p>
                        <div className="grid grid-cols-2 gap-2.5">
                          <FormField label={t('Müşteri Adı', 'Customer Name')} wide>
                            <input
                              data-testid="new-customer-name"
                              className={inputCls}
                              value={form.sponsor_name || ''}
                              onChange={(e) => setForm({ ...form, sponsor_name: e.target.value })}
                            />
                          </FormField>
                          <FormField label={t('Müşteri Adresi', 'Customer Address')} wide>
                            <input
                              data-testid="new-customer-address"
                              className={inputCls}
                              value={form.sponsor_address || ''}
                              onChange={(e) => setForm({ ...form, sponsor_address: e.target.value })}
                            />
                          </FormField>
                          <FormField label={t('Yetkili Kişi', 'Authorized')}>
                            <input
                              data-testid="new-customer-authorized"
                              className={inputCls}
                              value={form.customer_authorized || ''}
                              onChange={(e) => setForm({ ...form, customer_authorized: e.target.value })}
                            />
                          </FormField>
                          <FormField label={t('Telefon', 'Phone')}>
                            <input
                              data-testid="new-customer-phone"
                              className={inputCls}
                              value={form.customer_phone || ''}
                              onChange={(e) => setForm({ ...form, customer_phone: e.target.value })}
                            />
                          </FormField>
                          <FormField label={t('E-Posta', 'E-Mail')} wide>
                            <input
                              type="email"
                              data-testid="new-customer-email"
                              className={inputCls}
                              value={form.customer_email || ''}
                              onChange={(e) => setForm({ ...form, customer_email: e.target.value })}
                            />
                          </FormField>
                        </div>
                      </div>

                      {/* Analiz ve Metot Bilgileri (alt alta, geniş okunaklı yerleşim) */}
                      <div className="col-span-2 rounded-lg border border-slate-200 bg-slate-50/50 p-3 space-y-2" data-testid="quote-analyses-editor">
                        <div className="flex items-center justify-between gap-2">
                          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                            {t('Analiz ve Metot Bilgileri', 'Requested Analyses & Methods')}
                          </p>
                          <button
                            type="button"
                            data-testid="add-quote-analysis-btn"
                            onClick={() =>
                              setForm({
                                ...form,
                                quote_analyses: [...(form.quote_analyses || []), { analysis: '', method: '' }],
                              })
                            }
                            className="text-[11px] font-semibold text-purple-700 hover:underline"
                          >
                            + {t('Analiz Ekle', 'Add Analysis')}
                          </button>
                        </div>
                        {(form.quote_analyses || []).length === 0 ? (
                          <p className="text-[11px] text-slate-400">
                            {t('Henüz analiz eklenmedi.', 'No analyses added yet.')}
                          </p>
                        ) : (
                          <div className="space-y-2">
                            {(form.quote_analyses || []).map((row, idx) => (
                              <div key={idx} className="rounded-md border border-slate-200 bg-white p-2.5 space-y-2">
                                <div className="flex items-center justify-between gap-2">
                                  <span className="text-[11px] font-semibold text-slate-500">
                                    {t(`Analiz #${idx + 1}`, `Analysis #${idx + 1}`)}
                                  </span>
                                  <button
                                    type="button"
                                    aria-label="Analizi kaldır"
                                    onClick={() =>
                                      setForm({
                                        ...form,
                                        quote_analyses: (form.quote_analyses || []).filter((_, i) => i !== idx),
                                      })
                                    }
                                    className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[11px] text-slate-500 hover:border-red-300 hover:text-red-700"
                                  >
                                    ×
                                  </button>
                                </div>
                                <div className="space-y-1.5">
                                  <div>
                                    <label className="block text-[10px] font-medium text-slate-500 mb-0.5">
                                      {t('Talep Edilen Analiz', 'Requested Analysis')}
                                    </label>
                                    <input
                                      data-testid={`quote-analysis-name-${idx}`}
                                      className={inputCls}
                                      placeholder={t('Talep Edilen Analiz', 'Requested Analysis')}
                                      value={row.analysis || ''}
                                      onChange={(e) => {
                                        const next = [...(form.quote_analyses || [])];
                                        next[idx] = { ...next[idx], analysis: e.target.value };
                                        setForm({ ...form, quote_analyses: next });
                                      }}
                                    />
                                  </div>
                                  <div>
                                    <label className="block text-[10px] font-medium text-slate-500 mb-0.5">
                                      {t('Analiz Metodu', 'Analysis Method')}
                                    </label>
                                    <input
                                      data-testid={`quote-analysis-method-${idx}`}
                                      className={`${inputCls} font-mono text-xs`}
                                      placeholder={t('Analiz Metodu (ISO/OECD)', 'Analysis Method')}
                                      value={row.method || ''}
                                      onChange={(e) => {
                                        const next = [...(form.quote_analyses || [])];
                                        next[idx] = { ...next[idx], method: e.target.value };
                                        setForm({ ...form, quote_analyses: next });
                                      }}
                                    />
                                  </div>
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </Section>
                  )}

                  {/* Eski (Pre-Rev.02) Kayıtlar için Geriye Dönük Laboratuvar Paneli (Sadece Rev.02 dışı kayıtlarda Sekme 2 altında) */}
                  {drawerId !== 'new' && drawerTab === 'lab' && !detail.lab_rev02_enforced && (() => {
                    const wfByNo = Object.fromEntries((detail.workflow || []).map((step) => [step.no, step]));
                    const wf3 = wfByNo[3];
                    const wf6 = wfByNo[6];
                    const wf9 = wfByNo[9];
                    const wf11 = wfByNo[11];
                    const todayIso = getFacilityTodayIso(detail.reference_today || data?.reference_today);
                    const canEditDraftDates = Boolean(
                      detail.sample_permissions?.can_edit_draft_report_dates ??
                        perms.can_edit_draft_report_dates ??
                        perms.can_assign_planning
                    );
                    const variance = formatDraftVariance(detail.report_status?.draft_delivery_variance_days, t);
                    const varianceCls =
                      variance?.tone === 'late'
                        ? 'border-red-200 bg-red-50 text-red-700'
                        : variance?.tone === 'early'
                        ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                        : 'border-blue-200 bg-blue-50 text-blue-700';
                    const draftDateVal = form.draft_report_entry_date || '';
                    const draftTypeVal = form.draft_report_entry_type || '';
                    const draftSaveDisabled =
                      saving ||
                      (editing === 'draft_date' &&
                        (!draftDateVal ||
                          (draftTypeVal !== 'planned' && draftTypeVal !== 'actual') ||
                          (draftTypeVal === 'actual' && isFutureDraftDate(draftDateVal, todayIso))));

                    const renderApprovalRow = (wfStep) => {
                      if (!wfStep) return null;
                      return (
                        <div data-testid={`workflow-step-${wfStep.no}`} className="rounded-md border border-slate-200 bg-slate-50/70 p-2.5 space-y-1.5">
                          <div className="flex flex-wrap items-baseline justify-between gap-2">
                            <p className="text-xs font-semibold text-slate-900">
                              {wfStep.title}
                              {wfStep.done && (
                                <span className="ml-2 rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                                  Tamamlandı
                                </span>
                              )}
                            </p>
                            <span className="text-[11px] text-slate-500">{wfStep.owner}</span>
                          </div>
                          {wfStep.no === 6 && !wfStep.traceable_plan_approval && (
                            <p className="text-[11px] text-slate-600">
                              Resmî çalışma planı, Çalışma Yöneticisi ve Kalite Güvence imzaladığında tamamlanır. Bu adım operasyonel takvim onayından ayrıdır (Draft Report Study Initiation Date buradan alınır).
                              {detail.study?.status === 'DRAFT' && ' Görevleri yürütmek için Çalışma Planlama & Takvim ekranında operasyonel takvim onayı gerekir.'}
                            </p>
                          )}
                          {wfStep.no === 6 && wfStep.previous_approvals?.map((a) => (
                            <p key={a.key} className="text-[11px] text-slate-500">
                              {t(`Önceki ${a.label} imzası`, `Previous ${t(a.label)} signature`)} · {a.by} · {fmtD(a.at)}
                            </p>
                          ))}
                          {wfStep.kind === 'approval' ? (
                            <div className="flex flex-wrap gap-1.5 pt-0.5">
                              {(wfStep.approvals || []).map((a) => (
                                <span key={a.key} className="inline-flex items-center gap-1.5 border border-slate-200 bg-white rounded px-2 py-1 text-[11px]">
                                  <span className="font-semibold text-slate-700">{a.label}</span>
                                  {a.signed ? (
                                    <>
                                      <Check className="w-3 h-3 text-emerald-700" />
                                      <span className="text-slate-600">
                                        {a.by} · <span className="font-mono">{fmtD(a.signed_on === undefined ? a.at : a.signed_on)}</span>
                                      </span>
                                      {a.can_sign && (
                                        <button
                                          type="button"
                                          className="text-slate-400 hover:text-red-700"
                                          onClick={() => doWorkflow(wfStep.no, { action: 'revoke', approver: a.key })}
                                        >
                                          geri al
                                        </button>
                                      )}
                                    </>
                                  ) : a.can_sign ? (
                                    <button
                                      type="button"
                                      disabled={busy[`wf-${wfStep.no}`]}
                                      className="font-semibold text-blue-700 hover:text-blue-900 disabled:opacity-40"
                                      onClick={() => doWorkflow(wfStep.no, { action: 'sign', approver: a.key })}
                                    >
                                      {a.label} Onayla
                                    </button>
                                  ) : (
                                    <span className="text-slate-400">{a.status === 'REJECTED' ? 'Reddedildi' : a.status === 'REVOKED' ? 'Geri alındı' : `${a.full} bekleniyor`}</span>
                                  )}
                                </span>
                              ))}
                            </div>
                          ) : wfStep.can_edit ? (
                            <div className="pt-0.5">
                              {wfStep.done ? (
                                <LinkBtn onClick={() => doWorkflow(wfStep.no, { action: 'undo' })} disabled={busy[`wf-${wfStep.no}`]}>
                                  Geri al
                                </LinkBtn>
                              ) : (
                                <button
                                  type="button"
                                  disabled={busy[`wf-${wfStep.no}`]}
                                  onClick={() => doWorkflow(wfStep.no, { action: 'complete' })}
                                  className="border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-40 rounded px-2 py-0.5 text-[11px] font-medium text-slate-700"
                                >
                                  Tamamlandı olarak işaretle
                                </button>
                              )}
                            </div>
                          ) : null}
                          {wfStep.no === 9 && wfStep.done && detail.report_status?.draft_due_date && (() => {
                            const stepVar = formatDraftVariance(detail.report_status?.draft_delivery_variance_days, t);
                            return (
                              <p className="text-[11px] text-slate-500">
                                {t('Planlanan hedef:', 'Planned target:')}{' '}
                                <span className="font-mono">{fmtD(detail.report_status.draft_due_date)}</span>
                                {stepVar ? ` · ${stepVar.text}` : ''}
                              </p>
                            );
                          })()}
                          {wfStep.done && (wfStep.done_by || wfStep.done_at) && (
                            <p className="text-[11px] text-slate-500 font-mono">
                              {wfStep.done_by ? `${wfStep.done_by} · ` : ''}{wfStep.done_at ? fmtD(wfStep.done_at) : ''}
                            </p>
                          )}
                          {!wfStep.done && wfStep.status_note && (
                            <p className="text-[11px] text-orange-800 font-medium">{wfStep.status_note}</p>
                          )}
                        </div>
                      );
                    };

                    return (
                      <section data-testid="lab-lifecycle-steps" className="px-6 py-5 space-y-3 border-b border-slate-200">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-800">
                            {t('Laboratuvar Teknik Kabul, Planlama ve Raporlama', 'Laboratory Acceptance, Planning and Reporting')}
                          </h4>
                        </div>
                        <ol className="space-y-2.5">
                          {/* 11) TRM Teknik Kabul, Ekstraksiyon & Hayvan/Sarf */}
                          {perms.can_view_trm && (
                            <UnifiedStepCard
                              stepNo="11"
                              testId="unified-step-11"
                              title={t('Laboratuvar Teknik Kabul, Ekstraksiyon ve Hayvan / Sarf', 'Laboratory Technical Acceptance, Extraction & Animal / Consumables')}
                              roleLabel={t('GLP Numune Kabul (TRM)', 'GLP Sample Receiving (TRM)')}
                              done={Boolean((detail.sample_status || '').toLowerCase().startsWith('kabul'))}
                              actions={
                                editing === 'trm' ? (
                                  <>
                                    <LinkBtn onClick={() => setEditing(null)}>Vazgeç</LinkBtn>
                                    <LinkBtn strong onClick={saveEdit} disabled={saving}>
                                      {saving ? 'Kaydediliyor…' : 'Kaydet'}
                                    </LinkBtn>
                                  </>
                                ) : (
                                  perms.can_edit_trm && <LinkBtn onClick={() => startEdit('trm')}>Düzenle</LinkBtn>
                                )
                              }
                            >
                              {editing === 'trm' ? (
                                <div className="grid grid-cols-2 gap-3">
                                  {!detail.parent_sample_id && (
                                    <>
                                      <FormField label="Numune durumu">
                                        <select className={inputCls} value={form.sample_status || ''} onChange={(e) => setForm({ ...form, sample_status: e.target.value })}>
                                          <option value="Bekleniyor">Bekleniyor</option>
                                          <option value="Kabul edildi">Kabul edildi</option>
                                        </select>
                                      </FormField>
                                      <FormField label="Test madde kodu">
                                        <input className={`${inputCls} font-mono`} value={form.test_item_code || ''} onChange={(e) => setForm({ ...form, test_item_code: e.target.value.toUpperCase() })} placeholder="TI-2026-0016" />
                                      </FormField>
                                      <FormField label="Laboratuvara (Edirne) geliş tarihi">
                                        <input type="date" className={inputCls} value={form.lab_arrival_date || ''} onChange={(e) => setForm({ ...form, lab_arrival_date: e.target.value })} />
                                      </FormField>
                                      <FormField label="Lot / seri no">
                                        <input className={`${inputCls} font-mono`} value={form.lot_no || ''} onChange={(e) => setForm({ ...form, lot_no: e.target.value })} />
                                      </FormField>
                                      <FormField label="SKT">
                                        <input className={inputCls} value={form.expiry_date || ''} onChange={(e) => setForm({ ...form, expiry_date: e.target.value })} placeholder="GG.AA.YYYY veya AA.YYYY" />
                                      </FormField>
                                      <FormField label="Saklama koşulu">
                                        <input className={inputCls} value={form.storage_condition || ''} onChange={(e) => setForm({ ...form, storage_condition: e.target.value })} />
                                      </FormField>
                                      <FormField label="Üretim tarihi">
                                        <input className={inputCls} value={form.manufacture_date || ''} onChange={(e) => setForm({ ...form, manufacture_date: e.target.value })} placeholder="GG.AA.YYYY veya AA.YYYY" />
                                      </FormField>
                                    </>
                                  )}
                                  {!detail.request_only && (
                                    <>
                                      <FormField label="Hayvan / sarf malzeme durumu">
                                        <select className={inputCls} value={form.animal_consumable_status || ''} onChange={(e) => setForm({ ...form, animal_consumable_status: e.target.value })}>
                                          <option value="">Belirtilmedi</option>
                                          <option value="Mevcut">Mevcut</option>
                                          <option value="Mevcut (Karantina)">Mevcut (Karantina)</option>
                                          <option value="Mevcut (Tekrar kullanım)">Mevcut (Tekrar kullanım)</option>
                                          <option value="Sarf malzemeler bekleniyor.">Sarf malzemeler bekleniyor.</option>
                                        </select>
                                      </FormField>
                                      <FormField label="Hayvan / sarf temin tarihi">
                                        <input type="date" className={inputCls} value={form.animal_procurement_date || ''} onChange={(e) => setForm({ ...form, animal_procurement_date: e.target.value })} />
                                      </FormField>
                                      <FormField label="Polar ekstraksiyon çözücüsü">
                                        <div className="space-y-1">
                                          <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600">
                                            <input
                                              type="checkbox"
                                              checked={form.extraction_polar === true}
                                              onChange={(e) => {
                                                const checked = e.target.checked;
                                                setForm({
                                                  ...form,
                                                  extraction_polar: checked,
                                                  ...(checked ? {} : { extraction_polar_solvent: '' }),
                                                });
                                              }}
                                            />
                                            <span>Polar ekstraksiyon kullanılacak</span>
                                          </label>
                                          <input
                                            className={inputCls}
                                            disabled={form.extraction_polar === false}
                                            value={form.extraction_polar_solvent || ''}
                                            onChange={(e) => {
                                              const val = e.target.value;
                                              setForm({
                                                ...form,
                                                extraction_polar_solvent: val,
                                                ...(val.trim() ? { extraction_polar: true } : {}),
                                              });
                                            }}
                                            placeholder="0.9% NaCl"
                                          />
                                        </div>
                                      </FormField>
                                      <FormField label="Apolar ekstraksiyon çözücüsü">
                                        <div className="space-y-1">
                                          <label className="inline-flex items-center gap-1.5 text-[11px] text-slate-600">
                                            <input
                                              type="checkbox"
                                              checked={form.extraction_non_polar === true}
                                              onChange={(e) => {
                                                const checked = e.target.checked;
                                                setForm({
                                                  ...form,
                                                  extraction_non_polar: checked,
                                                  ...(checked ? {} : { extraction_non_polar_solvent: '' }),
                                                });
                                              }}
                                            />
                                            <span>Apolar ekstraksiyon kullanılacak</span>
                                          </label>
                                          <input
                                            className={inputCls}
                                            disabled={form.extraction_non_polar === false}
                                            value={form.extraction_non_polar_solvent || ''}
                                            onChange={(e) => {
                                              const val = e.target.value;
                                              setForm({
                                                ...form,
                                                extraction_non_polar_solvent: val,
                                                ...(val.trim() ? { extraction_non_polar: true } : {}),
                                              });
                                            }}
                                            placeholder="Cottonseed Oil / Sesame Oil"
                                          />
                                        </div>
                                      </FormField>
                                    </>
                                  )}
                                  {!detail.parent_sample_id && (
                                    <>
                                      <FormField label="Numune notu" wide>
                                        <textarea rows={2} className={inputCls} value={form.sample_note || ''} onChange={(e) => setForm({ ...form, sample_note: e.target.value })} />
                                      </FormField>
                                      {detail.related?.length > 0 && (
                                        <label className="col-span-2 flex items-start gap-2 text-xs text-slate-700">
                                          <input type="checkbox" className="mt-0.5" checked={applyRelated} onChange={(e) => setApplyRelated(e.target.checked)} />
                                          <span>
                                            Aynı numuneyi kullanan diğer çalışmalarda da güncelle (
                                            <span className="font-mono">{detail.related.map((r) => r.study_code).join(', ')}</span>)
                                          </span>
                                        </label>
                                      )}
                                    </>
                                  )}
                                </div>
                              ) : (
                                <dl className="grid grid-cols-2 gap-x-6 gap-y-2.5">
                                  <Field
                                    label="Numune durumu"
                                    value={
                                      <span className="inline-flex items-center gap-1.5">
                                        <Dot cls={(detail.sample_status || '').toLowerCase().startsWith('kabul') ? 'bg-emerald-500' : 'bg-amber-400'} />
                                        {detail.sample_status || 'Bekleniyor'}
                                      </span>
                                    }
                                  />
                                  <Field label="Test madde kodu" value={detail.test_item_code} mono />
                                  <Field label="Laboratuvara (Edirne) geliş" value={detail.lab_arrival_date && fmtD(detail.lab_arrival_date)} mono />
                                  <Field label="Lot / seri no" value={detail.lot_no} mono />
                                  <Field label="Üretim tarihi" value={detail.manufacture_date} />
                                  <Field label="SKT" value={detail.expiry_date} />
                                  <Field label="Saklama koşulu" value={detail.storage_condition} wide />
                                  <Field
                                    label="Polar ekstraksiyon çözücüsü"
                                    value={
                                      detail.extraction_polar === false
                                        ? 'Kullanılmayacak'
                                        : detail.extraction_polar_solvent || (detail.extraction_polar === true ? 'Kullanılacak (çözücü TBD)' : null)
                                    }
                                  />
                                  <Field
                                    label="Apolar ekstraksiyon çözücüsü"
                                    value={
                                      detail.extraction_non_polar === false
                                        ? 'Kullanılmayacak'
                                        : detail.extraction_non_polar_solvent || (detail.extraction_non_polar === true ? 'Kullanılacak (çözücü TBD)' : null)
                                    }
                                  />
                                  <Field
                                    label="Hayvan / sarf malzeme durumu"
                                    value={
                                      detail.animal_consumable_status ? (
                                        <span className="inline-flex flex-wrap items-center gap-1.5">
                                          <span>{t(detail.animal_consumable_status)}</span>
                                          {detail.animal_status_badge && (
                                            <span
                                              className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                                                detail.animal_status_code === 'CONSUMABLES_PENDING'
                                                  ? 'border-amber-300 bg-amber-50 text-amber-800'
                                                  : detail.animal_status_code === 'QUARANTINE'
                                                  ? 'border-indigo-200 bg-indigo-50 text-indigo-700'
                                                  : 'border-purple-200 bg-purple-50 text-purple-700'
                                              }`}
                                            >
                                              {t(detail.animal_status_badge)}
                                            </span>
                                          )}
                                        </span>
                                      ) : null
                                    }
                                  />
                                  <Field label="Hayvan / sarf temin tarihi" value={detail.animal_procurement_date && fmtD(detail.animal_procurement_date)} mono />
                                  <Field label="Numune notu" value={detail.sample_note} wide />
                                  {detail.related?.length > 0 && (
                                    <div className="col-span-2">
                                      <dt className="text-[11px] text-slate-500">Aynı numuneyi kullanan diğer çalışmalar</dt>
                                      <dd className="mt-1 flex flex-wrap gap-1.5">
                                        {detail.related.map((r) => (
                                          <button
                                            key={r.id}
                                            type="button"
                                            onClick={() => openDrawer(r.id)}
                                            className="font-mono text-[11px] border border-slate-200 hover:border-slate-400 rounded px-1.5 py-0.5 text-slate-700"
                                            title={r.requested_analysis}
                                          >
                                            {r.study_code}
                                          </button>
                                        ))}
                                      </dd>
                                    </div>
                                  )}
                                </dl>
                              )}
                            </UnifiedStepCard>
                          )}

                          {/* 12) Planlama, ÇY Atama ve Resmî Çalışma Planı Onayı */}
                          {!detail.request_only && perms.can_view_planning && (
                            <UnifiedStepCard
                              stepNo="12"
                              testId="unified-step-12"
                              title={t('Planlama, Takvim ve Resmî Çalışma Planı Onayı', 'Planning, Schedule and Official Study Plan Approval')}
                              roleLabel={t('Plan Hazırlayan · ÇY · KG', 'Plan Preparer · SD · QA')}
                              done={Boolean(wf6?.done)}
                              actions={
                                editing === 'plan' ? (
                                  <>
                                    <LinkBtn onClick={() => setEditing(null)}>Vazgeç</LinkBtn>
                                    <LinkBtn strong onClick={saveEdit} disabled={saving}>
                                      {saving ? 'Kaydediliyor…' : 'Kaydet'}
                                    </LinkBtn>
                                  </>
                                ) : (
                                  perms.can_assign_planning && <LinkBtn onClick={() => startEdit('plan')}>ÇY ata</LinkBtn>
                                )
                              }
                            >
                              {editing === 'plan' && (
                                <div className="grid grid-cols-1 gap-3">
                                  <FormField label="Çalışma Yöneticisi">
                                    <select className={inputCls} value={form.study_director_name || ''} onChange={(e) => setForm({ ...form, study_director_name: e.target.value })}>
                                      <option value="">Atanmamış</option>
                                      {(data?.study_directors || []).map((n) => (
                                        <option key={n} value={n}>
                                          {n}
                                        </option>
                                      ))}
                                    </select>
                                  </FormField>
                                </div>
                              )}
                              <dl className="grid grid-cols-2 gap-x-6 gap-y-2.5">
                                <Field label="Çalışma başlangıç (Gün 0)" value={detail.dates?.start && fmtD(detail.dates.start)} mono />
                                <Field label="Test bitiş tarihi" value={detail.dates?.end && fmtD(detail.dates.end)} mono />
                                <Field label="Çalışma Yöneticisi" value={detail.study_director_name} />
                                <Field
                                  label="Standart TAT süresi"
                                  value={
                                    detail.effective_tat_days
                                      ? `${detail.effective_tat_days} ${t('gün', 'days')}${detail.requires_quarantine ? ` (${t('Karantina +7g dahil', 'Incl. +7d Quarantine')})` : ''}`
                                      : null
                                  }
                                />
                                <Field
                                  label="Test şablonu"
                                  wide
                                  value={(() => {
                                    const res = detail.template_resolution;
                                    if (res?.status === 'MATCHED_ACTIVE' && res.matched_template_code) {
                                      return (
                                        <span data-testid="section-c-template-readonly" className="inline-flex flex-wrap items-center gap-1.5">
                                          <span className="font-medium text-slate-900">{res.matched_template_label || res.label}</span>
                                          <span className="font-mono text-[11px] rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-emerald-800">
                                            {res.matched_template_code}
                                          </span>
                                        </span>
                                      );
                                    }
                                    if (res?.status === 'CONFIRMATION_REQUIRED') {
                                      return (
                                        <div data-testid="section-c-template-readonly" className="space-y-1">
                                          <span className="inline-flex items-center rounded border border-orange-300 bg-orange-50 px-2 py-0.5 text-[11px] font-semibold text-orange-900">
                                            {t('Çalışma eşleşmesi teyit bekliyor', 'Study match pending confirmation')}
                                          </span>
                                          {res.reason && <p className="text-[11px] text-slate-600">{res.reason}</p>}
                                        </div>
                                      );
                                    }
                                    if (res?.status === 'TEMPLATE_NOT_READY') {
                                      return (
                                        <div data-testid="section-c-template-readonly" className="flex flex-wrap items-center gap-1.5">
                                          {res.matched_test_label && (
                                            <span className="font-medium text-slate-900">{res.matched_test_label}</span>
                                          )}
                                          <span className="inline-flex items-center rounded border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-900">
                                            {t('Planlama şablonu hazır değil', 'Planning template not ready')}
                                          </span>
                                        </div>
                                      );
                                    }
                                    if (detail.template_code) {
                                      return (
                                        <span data-testid="section-c-template-readonly" className="font-mono text-slate-900">
                                          {detail.template_code}
                                        </span>
                                      );
                                    }
                                    return (
                                      <span data-testid="section-c-template-readonly" className="text-slate-400">
                                        {t('Belirlenmedi', 'Not matched')}
                                      </span>
                                    );
                                  })()}
                                />
                              </dl>

                              {detail.protocol_readiness && detail.protocol_readiness.lifecycle_status !== 'PRODUCTION' && (
                                <div
                                  data-testid="sample-protocol-readiness-box"
                                  className="rounded-lg border border-amber-200 bg-amber-50/75 px-3 py-2 text-xs text-amber-950 space-y-1"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                                    <span>
                                      {detail.protocol_readiness.standard} — {getLifecycleBadge(detail.protocol_readiness).label} ({detail.protocol_readiness.template_version})
                                    </span>
                                    <span className="font-mono text-[10px] rounded border border-amber-300 bg-white px-1.5 py-0.5 text-amber-900">
                                      {detail.protocol_readiness.readiness_status}
                                    </span>
                                  </div>
                                  {detail.protocol_readiness.blocking_reasons?.[0] && (
                                    <p className="text-[11px] leading-relaxed">{detail.protocol_readiness.blocking_reasons[0]}</p>
                                  )}
                                </div>
                              )}
                              {detail.auto_schedule_notice && (
                                <p className="border-l-2 border-amber-500 pl-3 text-xs text-slate-800">{detail.auto_schedule_notice}</p>
                              )}
                              {lastPlan?.capacity_info?.cage && (
                                <p className="text-xs text-slate-600 flex items-center gap-1.5">
                                  <Dot cls={{ OK: 'bg-emerald-500', FLEX: 'bg-amber-400', EXCEEDED: 'bg-red-500' }[lastPlan.capacity_info.cage.level]} />
                                  {lastPlan.capacity_info.cage.message}
                                </p>
                              )}

                              <div className="flex flex-wrap items-center gap-2 pt-1">
                                {!detail.study_code_pending && (perms.can_preview || perms.can_plan) && canOpenPlanning && detail.template_resolution?.status !== 'TEMPLATE_NOT_READY' && detail.study?.status !== 'APPROVED' && detail.study?.status !== 'IN_PROGRESS' && (
                                  <button
                                    type="button"
                                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] hover:bg-[#6941C6] text-white text-xs font-semibold px-3.5 py-2 shadow-xs transition"
                                    onClick={() =>
                                      navigate('/planning', {
                                        state: {
                                          sampleToPlan: detail,
                                          ...(detail.study?.id ? { selectedStudyId: detail.study.id } : {}),
                                        },
                                      })
                                    }
                                  >
                                    <Calendar className="w-3.5 h-3.5" />
                                    {perms.can_plan ? (detail.scheduled ? 'Takvimde Yeniden Önizle & Planla →' : 'Takvimde Önizle & Planla →') : 'Takvimde Önizle →'}
                                  </button>
                                )}
                                {detail.scheduled && detail.study?.id && canOpenPlanning && (
                                  <button
                                    type="button"
                                    className={ghostBtn}
                                    onClick={() => navigate('/planning', { state: { selectedStudyId: detail.study.id } })}
                                  >
                                    Operasyonel Takvimi Aç →
                                  </button>
                                )}
                                {perms.can_export_study_plan && (() => {
                                  const detailCanDocx = !detail.study_code_pending && (!detail.parent_sample_id || Boolean(detail.study?.id))
                                    && hasProtocolCapability(detail.protocol_readiness, 'study_plan_docx', true);
                                  return (
                                    <button
                                      type="button"
                                      className={ghostBtn}
                                      onClick={() => handleDocx(detail)}
                                      disabled={busy[`docx-${detail.id}`] || !detailCanDocx}
                                      title={!detailCanDocx ? 'Bu test şablonu için temiz Word Study Plan şablonu henüz doğrulanmadığından indirme kapalıdır.' : undefined}
                                    >
                                      {busy[`docx-${detail.id}`] ? <Loader2 className="w-3 h-3 animate-spin" /> : !detailCanDocx ? <Lock className="w-3 h-3" /> : <FileDown className="w-3 h-3" />}
                                      Study Plan İndir (.docx)
                                    </button>
                                  );
                                })()}
                              </div>

                              {wf3 && !wf3.not_applicable && (
                                <div data-testid="workflow-step-3" className="rounded-md border border-slate-200 bg-slate-50/70 p-2.5 space-y-1">
                                  <p className="text-xs font-semibold text-slate-900">{wf3.title}</p>
                                  <AnimalOrder key={detail.id} step={wf3} busy={busy['wf-3']} onAction={(body) => doWorkflow(3, body)} />
                                </div>
                              )}
                              {renderApprovalRow(wf6)}
                            </UnifiedStepCard>
                          )}

                          {/* 13) Taslak & Final Raporlama */}
                          {!detail.request_only && perms.can_view_planning && (
                            <UnifiedStepCard
                              stepNo="13"
                              testId="unified-step-13"
                              title={t('Taslak ve Final Raporlama', 'Draft and Final Reporting')}
                              roleLabel={t('ÇY · KG · TBY · Satış', 'SD · QA · TBY · Sales')}
                              done={Boolean(wf11?.done || detail.report_status?.final_sent_date)}
                              actions={
                                editing === 'draft_date' ? (
                                  <>
                                    <LinkBtn onClick={() => setEditing(null)}>Vazgeç</LinkBtn>
                                    <LinkBtn strong onClick={saveEdit} disabled={draftSaveDisabled}>
                                      {saving ? 'Kaydediliyor…' : 'Kaydet'}
                                    </LinkBtn>
                                  </>
                                ) : (
                                  canEditDraftDates && (
                                    <LinkBtn onClick={() => startEdit('draft_date')}>
                                      {t('Taslak tarihi gir', 'Enter draft date')}
                                    </LinkBtn>
                                  )
                                )
                              }
                            >
                              {editing === 'draft_date' && (
                                <div
                                  data-testid="draft-date-editor"
                                  className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 space-y-3"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                                    <span>
                                      {t('Mevcut planlanan gönderim:', 'Current planned submission:')}{' '}
                                      <strong className="font-mono text-slate-900">
                                        {detail.dates?.draft_due ? fmtD(detail.dates.draft_due) : '—'}
                                      </strong>
                                    </span>
                                    <span>
                                      {t('Mevcut gerçekleşen gönderim:', 'Current actual submission:')}{' '}
                                      <strong className="font-mono text-slate-900">
                                        {detail.report_status?.draft_delivered_date ? fmtD(detail.report_status.draft_delivered_date) : '—'}
                                      </strong>
                                    </span>
                                  </div>
                                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-start">
                                    <FormField label={t('Taslak rapor tarihi', 'Draft report date')}>
                                      <input
                                        type="date"
                                        data-testid="draft-report-date-input"
                                        className={inputCls}
                                        value={draftDateVal}
                                        onChange={(e) => {
                                          const nextDate = e.target.value;
                                          setForm({
                                            ...form,
                                            draft_report_entry_date: nextDate,
                                            draft_report_entry_type: defaultDraftEntryType(nextDate, todayIso),
                                          });
                                        }}
                                      />
                                    </FormField>
                                    <div className="space-y-1.5">
                                      <span className="block text-[11px] text-slate-500">
                                        {t('Tarih türü (kaydetmeden önce seçimi kontrol edin)', 'Date type (review before saving)')}
                                      </span>
                                      <div className="flex flex-col gap-1.5">
                                        <label
                                          className={`flex items-center gap-2 rounded border px-2.5 py-1.5 text-xs cursor-pointer ${
                                            draftTypeVal === 'planned'
                                              ? 'border-blue-400 bg-blue-50 text-blue-900 font-medium'
                                              : 'border-slate-200 bg-white text-slate-700'
                                          }`}
                                        >
                                          <input
                                            type="radio"
                                            name="draft_report_entry_type"
                                            data-testid="draft-type-planned"
                                            value="planned"
                                            checked={draftTypeVal === 'planned'}
                                            onChange={() => setForm({ ...form, draft_report_entry_type: 'planned' })}
                                          />
                                          <span>{t('Planlanan gönderim', 'Planned submission')}</span>
                                        </label>
                                        <label
                                          className={`flex items-center gap-2 rounded border px-2.5 py-1.5 text-xs ${
                                            isFutureDraftDate(draftDateVal, todayIso)
                                              ? 'border-slate-200 bg-slate-100 text-slate-400 cursor-not-allowed'
                                              : draftTypeVal === 'actual'
                                              ? 'border-emerald-400 bg-emerald-50 text-emerald-900 font-medium cursor-pointer'
                                              : 'border-slate-200 bg-white text-slate-700 cursor-pointer'
                                          }`}
                                        >
                                          <input
                                            type="radio"
                                            name="draft_report_entry_type"
                                            data-testid="draft-type-actual"
                                            value="actual"
                                            disabled={isFutureDraftDate(draftDateVal, todayIso)}
                                            checked={draftTypeVal === 'actual'}
                                            onChange={() => setForm({ ...form, draft_report_entry_type: 'actual' })}
                                          />
                                          <span>{t('Gerçekleşen gönderim', 'Actual submission')}</span>
                                        </label>
                                      </div>
                                    </div>
                                  </div>
                                  {draftDateVal && isTodayDraftDate(draftDateVal, todayIso) && !draftTypeVal && (
                                    <p data-testid="draft-today-prompt" className="rounded border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-medium text-amber-800">
                                      {t(
                                        'Bugünün tarihi seçildi. Kaydetmeden önce "Planlanan gönderim" veya "Gerçekleşen gönderim" seçimi yapmalısınız.',
                                        'Today’s date was entered. Please choose "Planned submission" or "Actual submission" before saving.'
                                      )}
                                    </p>
                                  )}
                                  {draftDateVal && isFutureDraftDate(draftDateVal, todayIso) && (
                                    <p className="text-[11px] text-blue-700">
                                      {t(
                                        'İleri tarih girildiği için "Planlanan gönderim" otomatik seçildi. Takvim ilerlediğinde otomatik teslimata dönüşmez.',
                                        'Future date defaults to "Planned submission". It will never auto-convert to delivered as the calendar advances.'
                                      )}
                                    </p>
                                  )}
                                  {draftDateVal && isPastDraftDate(draftDateVal, todayIso) && (
                                    <p className="text-[11px] text-slate-600">
                                      {t(
                                        'Geçmiş tarih girildiği için "Gerçekleşen gönderim" otomatik seçildi; isterseniz "Planlanan gönderim" seçerek geçmiş bir tarihi hedef olarak da kaydedebilirsiniz.',
                                        'Past date defaults to "Actual submission"; you may switch to "Planned submission" to save a past date as a target.'
                                      )}
                                    </p>
                                  )}
                                  {draftDateVal && draftTypeVal && (
                                    <p data-testid="draft-entry-preview" className="text-[11px] text-slate-700 font-medium">
                                      {draftTypeVal === 'planned'
                                        ? t(
                                            `Kaydedilecek: ${fmtD(draftDateVal)} → Planlanan gönderim (hedef)`,
                                            `Will save: ${fmtD(draftDateVal)} → Planned submission (target)`
                                          )
                                        : detail.dates?.draft_due
                                        ? t(
                                            `Kaydedilecek: ${fmtD(draftDateVal)} → Gerçekleşen gönderim (hedef ${fmtD(detail.dates.draft_due)} korunur)`,
                                            `Will save: ${fmtD(draftDateVal)} → Actual submission (target ${fmtD(detail.dates.draft_due)} preserved)`
                                          )
                                        : t(
                                            `Kaydedilecek: ${fmtD(draftDateVal)} → Gerçekleşen gönderim`,
                                            `Will save: ${fmtD(draftDateVal)} → Actual submission`
                                          )}
                                    </p>
                                  )}
                                </div>
                              )}

                              <dl className="grid grid-cols-2 gap-x-6 gap-y-2.5">
                                <Field
                                  label={t('Planlanan gönderim (Taslak hedef)', 'Planned submission (Draft target)')}
                                  value={detail.dates?.draft_due ? fmtD(detail.dates.draft_due) : null}
                                  mono
                                />
                                <Field
                                  label={t('Gerçekleşen gönderim (Taslak teslimi)', 'Actual submission (Draft delivery)')}
                                  value={
                                    detail.report_status?.delivery_note_conflict ? (
                                      <span className="inline-flex flex-wrap items-center gap-1.5 text-orange-800">
                                        <span className="font-semibold">{t('Teyit bekliyor', 'Confirmation pending')}</span>
                                        {detail.report_status.excel_unconfirmed_draft_date && (
                                          <span className="font-mono text-[11px] text-slate-600">
                                            (Excel U: {fmtD(detail.report_status.excel_unconfirmed_draft_date)})
                                          </span>
                                        )}
                                      </span>
                                    ) : detail.report_status?.draft_delivered_date ? (
                                      <span className="inline-flex flex-wrap items-center gap-1.5">
                                        <span className="font-mono tabular-nums">
                                          {fmtD(detail.report_status.draft_delivered_date)} · {t('Teslim edildi', 'Delivered')}
                                        </span>
                                        {(detail.report_status.draft_delivery_source_label || detail.report_status.draft_delivery_source === 'user_confirmed') && (
                                          <span
                                            className={`rounded border px-1.5 py-0.5 text-[10px] font-sans font-semibold ${
                                              detail.report_status.draft_delivery_source === 'user_confirmed'
                                                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                                                : 'border-slate-200 bg-slate-50 text-slate-700'
                                            }`}
                                          >
                                            {t(detail.report_status.draft_delivery_source_label || 'Kullanıcı teyidi')}
                                          </span>
                                        )}
                                        {variance && (
                                          <span
                                            data-testid="draft-variance-badge"
                                            className={`rounded border px-1.5 py-0.5 text-[10px] font-sans font-semibold ${varianceCls}`}
                                          >
                                            {variance.text}
                                          </span>
                                        )}
                                      </span>
                                    ) : null
                                  }
                                />
                                <Field
                                  label="Müşteri taslak onayı"
                                  value={
                                    detail.report_status?.delivery_note_conflict
                                      ? t('Taslak teyidi bekleniyor', 'Draft confirmation pending')
                                      : detail.report_status?.customer_approved
                                      ? `${t('Onaylandı', 'Approved')}${detail.report_status.customer_approved_at ? ` · ${fmtD(detail.report_status.customer_approved_at)}` : ''}`
                                      : detail.report_status?.draft_delivered
                                      ? t('Müşteri incelemesinde', 'In Customer Review')
                                      : t('Bekleniyor', 'Pending')
                                  }
                                />
                                <Field
                                  label={t('Final ödeme bekleme durumu', 'Final payment hold status')}
                                  value={
                                    detail.report_status?.final_payment_hold ? (
                                      <span className="inline-flex flex-wrap items-center gap-1.5">
                                        <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[11px] font-semibold text-amber-900">
                                          {t('Ödeme nedeniyle bekliyor', 'Pending payment')}
                                        </span>
                                        <span className="text-[11px] text-slate-500">
                                          {detail.report_status.final_payment_hold_source === 'source_note'
                                            ? t('(Kaynak notu — yalnız final rapora ilişkin)', '(Source note — final report only)')
                                            : t('(Kullanıcı / Satış teyidi)', '(User / Sales confirmed)')}
                                        </span>
                                      </span>
                                    ) : null
                                  }
                                />
                                <Field
                                  label="Final rapor gönderimi (gerçekleşen)"
                                  value={
                                    detail.report_status?.final_sent_date
                                      ? `${fmtD(detail.report_status.final_sent_date)} · ${t('Gönderildi', 'Sent')}`
                                      : null
                                  }
                                  mono
                                />
                              </dl>

                              {detail.report_status?.delivery_note_conflict && (() => {
                                const isSdQaConflict = detail.report_status.delivery_note_conflict_owner === 'SD_QA';
                                const canConfirmConflict = isSdQaConflict
                                  ? Boolean(detail.sample_permissions?.can_confirm_sd_qa_delivery ?? perms.can_confirm_sd_qa_delivery)
                                  : Boolean(detail.sample_permissions?.can_confirm_sales_delivery ?? perms.can_edit_sales);
                                return (
                                  <div
                                    data-testid="delivery-note-conflict-box"
                                    className="rounded-lg border border-orange-300 bg-orange-50/80 p-3 space-y-2 text-xs"
                                  >
                                    <p className="font-semibold text-orange-900">
                                      {isSdQaConflict
                                        ? t(
                                            'Ödeme yapılmış — Açık konu teknik revizyon ve taslak teslimi (ÇY / QA teyidi bekleniyor)',
                                            'Payment completed — Open item is technical revision & draft delivery (SD / QA confirmation pending)'
                                          )
                                        : t(
                                            'Tarih ile kaynak notu çelişiyor — Satış teyidi bekleniyor',
                                            'Date conflicts with source note — Sales confirmation pending'
                                          )}
                                    </p>
                                    {detail.report_status.excel_unconfirmed_draft_date && (
                                      <p className="text-[11px] text-orange-900">
                                        <span className="font-semibold">{t('Excel U tarihi (teyit bekliyor):', 'Excel Col U date (pending confirmation):')}</span>{' '}
                                        <span className="font-mono">{fmtD(detail.report_status.excel_unconfirmed_draft_date)}</span>
                                      </p>
                                    )}
                                    {detail.report_status.source_note_excerpt && (
                                      <p className="text-[11px] text-orange-950/90 leading-relaxed">
                                        <span className="font-semibold">{t('Ham kaynak notu:', 'Raw source note:')}</span>{' '}
                                        {detail.report_status.source_note_excerpt}
                                      </p>
                                    )}
                                    {canConfirmConflict && (
                                      <div className="flex flex-wrap gap-1.5 pt-1">
                                        {!isSdQaConflict && (
                                          <button
                                            type="button"
                                            disabled={busy['sales-confirm']}
                                            onClick={() => doSalesDeliveryConfirmation('draft_sent_final_payment_hold')}
                                            className="rounded border border-amber-400 bg-white hover:bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-900 disabled:opacity-40"
                                          >
                                            {t('Taslak gönderildi · Final ödeme bekliyor', 'Draft sent · Final awaits payment')}
                                          </button>
                                        )}
                                        <button
                                          type="button"
                                          disabled={busy['sales-confirm']}
                                          onClick={() => doSalesDeliveryConfirmation('draft_sent_no_payment_hold')}
                                          className="rounded border border-emerald-300 bg-white hover:bg-emerald-50 px-2 py-1 text-[11px] font-semibold text-emerald-800 disabled:opacity-40"
                                        >
                                          {isSdQaConflict
                                            ? t('Taslak gönderildi (revizyon tamamlandı)', 'Draft sent (revision completed)')
                                            : t('Taslak gönderildi (ödeme beklemiyor)', 'Draft sent (no payment hold)')}
                                        </button>
                                        <button
                                          type="button"
                                          disabled={busy['sales-confirm']}
                                          onClick={() => doSalesDeliveryConfirmation('draft_not_sent')}
                                          className="rounded border border-slate-300 bg-white hover:bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-700 disabled:opacity-40"
                                        >
                                          {isSdQaConflict
                                            ? t('Taslak henüz gönderilmedi (revizyon sürüyor)', 'Draft not sent yet (revision ongoing)')
                                            : t('Taslak henüz gönderilmedi', 'Draft not sent yet')}
                                        </button>
                                      </div>
                                    )}
                                  </div>
                                );
                              })()}

                              {!detail.report_status?.delivery_note_conflict && detail.report_status?.final_payment_hold && (
                                <div
                                  data-testid="final-payment-hold-box"
                                  className="rounded-lg border border-amber-200 bg-amber-50/70 p-3 space-y-1 text-xs"
                                >
                                  <p className="font-semibold text-amber-900">
                                    {t('Final rapor ödeme nedeniyle bekliyor', 'Final report awaiting payment')}
                                    {detail.report_status.final_payment_hold_source === 'source_note'
                                      ? ` · ${t('Kaynak notundan doğrulandı (yalnız final rapor)', 'From source note (final report only)')}`
                                      : detail.report_status.note_conflict_confirmed_by
                                      ? ` · ${t('Teyit:', 'Confirmed by:')} ${detail.report_status.note_conflict_confirmed_by}`
                                      : ''}
                                  </p>
                                  {detail.report_status.final_payment_hold_note && (
                                    <p className="text-[11px] text-amber-950">{detail.report_status.final_payment_hold_note}</p>
                                  )}
                                  {detail.report_status.source_note_excerpt && (
                                    <p className="text-[11px] text-slate-700 leading-relaxed">
                                      <span className="font-semibold">{t('Ham kaynak notu (korunur):', 'Raw source note (preserved):')}</span>{' '}
                                      {detail.report_status.source_note_excerpt}
                                    </p>
                                  )}
                                </div>
                              )}

                              {renderApprovalRow(wf9)}
                              {renderApprovalRow(wf11)}
                            </UnifiedStepCard>
                          )}
                        </ol>
                      </section>
                    );
                  })()}

                  {/* Çekmecenin EN ALTI: TLP Talep Kodu ve GLP Çalışma Kodu (Yalnız GLPtoTLP + SYSADMIN) */}
                  {drawerId !== 'new' && (
                    <div data-testid="drawer-code-management-bottom" className="border-t-2 border-slate-200 bg-slate-50/70">
                      <RequestCodeEditor key={`req-${detail.id}`} sample={detail} t={t} onSaved={(updated) => {
                        setDetail(updated);
                        load();
                      }} />
                      <StudyCodeAssignment key={detail.id} sample={detail} t={t} onSaved={(updated) => {
                        setDetail(updated);
                        load();
                      }} />
                    </div>
                  )}
                </>
              )}
            </div>
          </aside>
        </>
      )}

      {draftPreviewModal && (
        <div
          data-testid="draft-file-preview-modal"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4"
          onClick={() => setDraftPreviewModal(null)}
        >
          <div
            className="w-full max-w-4xl max-h-[90vh] flex flex-col rounded-xl border border-slate-200 bg-white shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold text-slate-900 truncate">{draftPreviewModal.label}</p>
                <p className="text-[11px] font-mono text-slate-500 truncate">{draftPreviewModal.filename}</p>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {(draftPreviewModal.type === 'application/pdf' || draftPreviewModal.type.startsWith('image/')) && (
                  <a
                    className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                    href={draftPreviewModal.url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    Yeni Sekmede Aç
                  </a>
                )}
                <a
                  className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  href={draftPreviewModal.url}
                  download={draftPreviewModal.filename}
                >
                  <FileDown className="w-3.5 h-3.5" /> İndir
                </a>
                <button
                  type="button"
                  className="inline-flex items-center gap-1.5 rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                  onClick={() => setDraftPreviewModal(null)}
                >
                  <X className="w-3.5 h-3.5" /> Kapat
                </button>
              </div>
            </div>
            <div className="flex-1 overflow-auto bg-slate-100/70 p-4">
              {draftPreviewModal.type.startsWith('image/') ? (
                <img
                  src={draftPreviewModal.url}
                  alt={draftPreviewModal.label}
                  className="mx-auto max-h-[75vh] max-w-full object-contain rounded border border-slate-200 bg-white"
                />
              ) : draftPreviewModal.type === 'application/pdf' || /\.pdf$/i.test(draftPreviewModal.filename || '') ? (
                <iframe
                  src={draftPreviewModal.url}
                  title={draftPreviewModal.filename}
                  className="h-[75vh] w-full rounded border border-slate-200 bg-white"
                />
              ) : (
                <div className="rounded-lg border border-slate-200 bg-white p-6 text-center space-y-2">
                  <p className="text-xs text-slate-700">
                    Bu dosya türü tarayıcı içinde doğrudan önizlenemiyor; indirerek görüntüleyebilirsiniz.
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {bulkDeleteOpen && selectedIds.length > 0 && (
        <div data-testid="bulk-delete-modal" className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
          <div className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4">
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#FECDCA] bg-[#FEF3F2] text-[#D92D20]">
                <Trash2 className="h-4 w-4" />
              </div>
              <div>
                <h4 className="text-sm font-semibold text-[#101828]">
                  {t(`Seçili ${selectedIds.length} Kaydı Sil`, `Delete ${selectedIds.length} Selected Records`)}
                </h4>
                {(() => {
                  const linkedChildrenTotal = items
                    .filter((item) => selectedIds.includes(item.id))
                    .reduce((acc, item) => acc + (item.test_records?.length || 0), 0);
                  return (
                    <p className="mt-1 text-xs text-[#475467]">
                      Seçilen <strong>{selectedIds.length}</strong> Numune Takip kaydı
                      {linkedChildrenTotal > 0 ? (
                        <> ve bağlı <strong>{linkedChildrenTotal}</strong> alt çalışma</>
                      ) : null}{' '}
                      (varsa GLP çalışmaları, takvim, çakışmalar, ham veriler, taramalar ve belgeler dahil) kalıcı olarak silinecek. Emin misiniz?
                    </p>
                  );
                })()}
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={busy['bulk-del']}
                onClick={() => setBulkDeleteOpen(false)}
                className="rounded-lg border border-[#D0D5DD] bg-white px-3.5 py-2 text-xs font-semibold text-[#344054]"
              >
                Vazgeç
              </button>
              <button
                type="button"
                data-testid="confirm-bulk-delete-btn"
                disabled={busy['bulk-del']}
                onClick={handleConfirmBulkDelete}
                className="rounded-lg bg-[#D92D20] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#B42318] disabled:opacity-50"
              >
                {busy['bulk-del'] ? 'Siliniyor…' : `${selectedIds.length} Kaydı Kalıcı Sil`}
              </button>
            </div>
          </div>
        </div>
      )}

      {deletingRow && (
        <div data-testid="delete-sample-modal" className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
          <div className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4">
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#FECDCA] bg-[#FEF3F2] text-[#D92D20]">
                <Trash2 className="h-4 w-4" />
              </div>
              <div className="min-w-0">
                <h4 className="text-sm font-semibold text-[#101828]">
                  {deletingRow.parent_sample_id
                    ? `${t('Alt Çalışmayı Sil', 'Delete Sub-Study')} — ${deletingRow.official_study_code || deletingRow.requested_test_label || deletingRow.requested_analysis || ''}`
                    : `${t('Kaydı Sil', 'Delete Record')} — ${deletingRow.request_code || deletingRow.official_study_code || deletingRow.study_code}`}
                </h4>
                {deletingRow.test_records?.length > 0 ? (
                  <div className="mt-1 space-y-1.5 text-xs text-[#475467]">
                    <p>
                      Bu talep (<strong>{deletingRow.request_code || deletingRow.study_code}</strong>) ve bağlı{' '}
                      <strong className="text-[#B42318]">{deletingRow.test_records.length} alt çalışma</strong> (varsa GLP çalışmaları, takvim, ham veriler ve belgeler dahil) kalıcı olarak silinecek.
                    </p>
                    <ul className="rounded-lg border border-red-100 bg-red-50/50 px-2.5 py-1.5 text-[11px] text-slate-700 space-y-0.5">
                      {deletingRow.test_records.map((ch) => (
                        <li key={ch.id} className="truncate">
                          • {ch.official_study_code ? `${ch.official_study_code} — ` : ''}
                          {ch.requested_test_label || ch.requested_analysis}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : deletingRow.parent_sample_id ? (
                  <p className="mt-1 text-xs text-[#475467]">
                    Yalnızca bu alt çalışma (<strong>{deletingRow.requested_test_label || deletingRow.requested_analysis}</strong>) ve varsa bağlı GLP çalışması kalıcı olarak silinecek; ana talep ve diğer bağlı testler korunacak.
                  </p>
                ) : (
                  <p className="mt-1 text-xs text-[#475467]">
                    Bu Numune Takip kaydı ve bağlı GLP çalışması (takvim, çakışmalar, ham veriler, taramalar ve belgeler dahil) kalıcı olarak silinecek. Emin misiniz?
                  </p>
                )}
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={busy[`del-${deletingRow.id}`]}
                onClick={() => setDeletingRow(null)}
                className="rounded-lg border border-[#D0D5DD] bg-white px-3.5 py-2 text-xs font-semibold text-[#344054]"
              >
                Vazgeç
              </button>
              <button
                type="button"
                data-testid="confirm-delete-sample-btn"
                disabled={busy[`del-${deletingRow.id}`]}
                onClick={handleConfirmDeleteRow}
                className="rounded-lg bg-[#D92D20] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#B42318] disabled:opacity-50"
              >
                {busy[`del-${deletingRow.id}`]
                  ? 'Siliniyor…'
                  : deletingRow.test_records?.length > 0
                  ? `Talebi ve ${deletingRow.test_records.length} Alt Çalışmayı Sil`
                  : 'Kalıcı Olarak Sil'}
              </button>
            </div>
          </div>
        </div>
      )}

      <AddQuoteSampleModal
        open={Boolean(addQuoteSampleTarget)}
        sourceSample={addQuoteSampleTarget?.sourceSample || null}
        quoteSummary={addQuoteSampleTarget?.quoteSummary || null}
        catalogOptions={data?.analysis_catalog || data?.catalog_templates || data?.templates || []}
        onClose={() => setAddQuoteSampleTarget(null)}
        onCreated={async (createdSample) => {
          setAddQuoteSampleTarget(null);
          setEditing(null);
          setDrawerError(null);
          setLastPlan(null);
          setPlanStartDate('');
          setDocResult(null);
          setDocList([]);
          setNotice(
            `${createdSample.request_code || createdSample.study_code} (Numune #${createdSample.quote_sample_index || ''}) teklife eklendi.`
          );
          await load();
          setDrawerId(createdSample.id);
          setDetail(createdSample);
          if (perms.can_upload_documents) {
            getSampleDocuments(createdSample.id).then((r) => setDocList(r.data?.documents || [])).catch(() => {});
          }
        }}
      />

      <WithdrawTestModal
        target={withdrawTestTarget?.target || null}
        parentRequestCode={withdrawTestTarget?.parentRequestCode || ''}
        onClose={() => setWithdrawTestTarget(null)}
        onWithdrawn={async (updatedParent, removedLabel) => {
          setWithdrawTestTarget(null);
          setEditing(null);
          setDrawerError(null);
          setLastPlan(null);
          setPlanStartDate('');
          setDocResult(null);
          setDocList([]);
          setNotice(`'${removedLabel}' testi talepten çıkarıldı ve Denetim İzine kaydedildi.`);
          setDrawerId(updatedParent.id);
          setDetail(updatedParent);
          if (perms.can_upload_documents) {
            getSampleDocuments(updatedParent.id).then((r) => setDocList(r.data?.documents || [])).catch(() => {});
          }
          await load();
        }}
      />

      <AddRequestedTestModal
        open={addTestModalOpen}
        sample={detail}
        quoteAnalyses={detail?.quote_summary?.quote_analyses || []}
        catalogOptions={data?.analysis_catalog || data?.catalog_templates || data?.templates || []}
        onClose={() => setAddTestModalOpen(false)}
        onAdded={async (updatedParent, addedLabel) => {
          setAddTestModalOpen(false);
          setNotice(`'${addedLabel}' testi numuneye eklendi.`);
          setDetail(updatedParent);
          await load();
        }}
      />

      {resetAllOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
          <div className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4">
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#FECDCA] bg-[#FEF3F2] text-[#D92D20]">
                <Trash2 className="h-4 w-4" />
              </div>
              <div>
                <h4 className="text-sm font-semibold text-[#101828]">Tüm Çalışma ve Numune Verilerini Sıfırla</h4>
                <p className="mt-1 text-xs text-[#475467]">
                  Sistemdeki <strong>tüm GLP çalışmaları, Numune Takip kayıtları, takvim adımları, çakışmalar, ham veriler, taramalar ve yüklenen belgeler</strong> kalıcı olarak silinecektir. Kullanıcılar, roller, cihazlar, odalar ve ayarlar korunur.
                </p>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={busy['reset-all']}
                onClick={() => setResetAllOpen(false)}
                className="rounded-lg border border-[#D0D5DD] bg-white px-3.5 py-2 text-xs font-semibold text-[#344054]"
              >
                Vazgeç
              </button>
              <button
                type="button"
                disabled={busy['reset-all']}
                onClick={handleConfirmResetAll}
                className="rounded-lg bg-[#D92D20] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#B42318] disabled:opacity-50"
              >
                {busy['reset-all'] ? 'Sıfırlanıyor…' : 'Evet, Tüm Verileri Sıfırla'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
