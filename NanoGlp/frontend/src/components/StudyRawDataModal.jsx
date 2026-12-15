import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  FileUp,
  Eye,
  CheckCircle2,
  AlertTriangle,
  FileDown,
  ShieldCheck,
  Lock,
  Link2,
  Edit3,
  ChevronDown,
  ChevronUp,
  X,
  RefreshCw,
  FileText,
  ExternalLink,
  RotateCcw,
} from 'lucide-react';
import {
  getRawStudyOverview,
  getRawReviewQueue,
  getRawVerificationWorkspace,
  uploadRawScanBatch,
  getRawScanBatchPdf,
  retryRawScanBatchOcr,
  getRawScanPageImage,
  submitRawFieldReview,
  linkSharedRawSource,
  recordCustomerDraftApproval,
  approveFinalReportRawData,
  completeStudy,
  downloadUnifiedDraftReportDocx,
  uploadStudyRawForm,
  extractError,
  extractBlobError,
} from '../services/api';
import { useAuth } from '../state/AuthContext';
import FormManualEntrySheet from './FormManualEntrySheet';
import SdReportWorkspace from './SdReportWorkspace';
import CytotoxicityWorkspace from './CytotoxicityWorkspace';
import AcuteStudyForms from './AcuteStudyForms';
import SensitizationSourceCheck from './SensitizationSourceCheck';
import { usePreferences } from '../state/PreferencesContext';
import StudyApprovalsPanel from './StudyApprovalsPanel';
import { getActionAvailabilityList, getLifecycleBadge, hasProtocolCapability } from '../utils/protocolReadiness';

const STATUS_STYLE = {
  Planlandı: 'bg-[#F9FAFB] text-[#475467] border-[#EAECF0]',
  'Giriş Bekliyor': 'bg-[#EFF8FF] text-[#175CD3] border-[#B2DDFF]',
  Gecikti: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA]',
  'Tarama Bekliyor': 'bg-[#F9FAFB] text-[#344054] border-[#D0D5DD]',
  'İnceleme Bekliyor': 'bg-[#F9F5FF] text-[#6941C6] border-[#D6BBFB]',
  'Düzeltmeye İade Edildi': 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA]',
  Doğrulandı: 'bg-[#ECFDF3] text-[#027A48] border-[#ABEFC6]',
};

const COMP_LABEL = {
  MISMATCHED: 'Uyuşmazlık',
  UNREADABLE: 'Okunamadı / Belirsiz',
  OCR_ERROR: 'OCR Hatası',
  SOURCE_UNMATCHED: 'Kaynak Eşleştirilemedi',
  MATCHED: 'Eşleşti (İnceleme Bekler)',
  MANUAL_MISSING: 'Manuel Giriş Eksik',
  SCAN_MISSING: 'Tarama Eksik',
  BOTH_MISSING: 'Eksik Kayıt',
};

const REVIEW_ACTION_LABELS = {
  VERIFY: 'Doğrula',
  RETURN_TO_OPERATOR: 'Dijital Girişi Düzeltmeye İade Et',
  REQUEST_RESCAN: 'Yeni Tarama İste',
  PAPER_CORRECTION_REQUIRED: 'Kâğıt Düzeltmesi İste',
};

export default function StudyRawDataModal({ study, initialView = 'ham_veriler', onClose }) {
  const { t } = usePreferences();
  const { user, roles, hasRole, isReadOnly } = useAuth();
  const [activeView, setActiveView] = useState(initialView);
  const [overview, setOverview] = useState(null);
  const [queue, setQueue] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');


  const [entryFormWs, setEntryFormWs] = useState(null);
  const [selectedPageKey, setSelectedPageKey] = useState('');
  const [entrySheetDirty, setEntrySheetDirty] = useState(false);


  const [confirmCloseOpen, setConfirmCloseOpen] = useState(false);


  const [sharedModalForm, setSharedModalForm] = useState(null);
  const [sharedRef, setSharedRef] = useState('');


  const [selectedReviewItem, setSelectedReviewItem] = useState(null);
  const [selectedUnmatchedPage, setSelectedUnmatchedPage] = useState(null);
  const [reviewDecision, setReviewDecision] = useState(null);
  const [reviewReason, setReviewReason] = useState('');
  const [previewImg, setPreviewImg] = useState({ key: '', url: '', loading: false, error: '' });
  const [expandedDetailKey, setExpandedDetailKey] = useState('');


  const [custApprover, setCustApprover] = useState('');
  const [custRef, setCustRef] = useState('');
  const [custNotes, setCustNotes] = useState('');

  const canManageReport = !isReadOnly && (hasRole('TFM', 'SYSADMIN', 'ADMIN') ||
    (hasRole('STUDY_DIRECTOR') && study?.study_director_id === user?.id));
  const reviewerRoles = roles.filter((code) => !['PLAN_PREPARER', 'PLANNING_COORDINATOR', 'EXECUTIVE', 'SALES', 'SALES_SUPPORT', 'GLPTOTLP', 'GLP_LAB_MANAGER', 'TRM_KABUL', 'TRM_ACCEPTANCE'].includes(code));
  const canReview = reviewerRoles.length > 0;
  const canUploadOrEnter = !isReadOnly && reviewerRoles.some((code) => code !== 'QA');

  const loadAll = useCallback(async () => {
    if (!study?.id) return;
    setLoading(true);
    setError('');
    try {
      const [ovRes, qRes] = await Promise.all([
        getRawStudyOverview(study.id, { include_supporting_check: true }),
        canReview ? getRawReviewQueue(study.id).catch(() => ({ data: null })) : Promise.resolve({ data: null }),
      ]);
      setOverview(ovRes.data);
      if (qRes?.data) {
        setQueue(qRes.data);
        if (qRes.data.unmatched_pages?.length > 0 && !selectedReviewItem && !selectedUnmatchedPage) {
          setSelectedUnmatchedPage(qRes.data.unmatched_pages[0]);
        } else if (qRes.data.items?.length > 0 && !selectedReviewItem && !selectedUnmatchedPage) {
          setSelectedReviewItem(qRes.data.items[0]);
        }
      }
    } catch (err) {
      setError(extractError(err, 'Çalışma ham verileri yüklenemedi.'));
    } finally {
      setLoading(false);
    }
  }, [study?.id, canReview]);

  useEffect(() => {
    setReviewDecision(null);
    setReviewReason('');
  }, [selectedReviewItem]);

  const hasUnsavedChanges = Boolean(
    entrySheetDirty ||
      reviewReason.trim().length > 0 ||
      (sharedModalForm && sharedRef.trim() !== String(sharedModalForm.shared_source_link?.source_reference || '').trim()) ||
      custApprover.trim().length > 0 ||
      custRef.trim().length > 0 ||
      custNotes.trim().length > 0
  );

  const requestClose = useCallback(() => {
    if (hasUnsavedChanges) {
      setConfirmCloseOpen(true);
      return;
    }
    onClose();
  }, [hasUnsavedChanges, onClose]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      if (confirmCloseOpen) {
        setConfirmCloseOpen(false);
        return;
      }
      if (sharedModalForm) {
        if (sharedRef.trim() !== String(sharedModalForm.shared_source_link?.source_reference || '').trim()) {
          setConfirmCloseOpen(true);
        } else {
          setSharedModalForm(null);
        }
        return;
      }
      requestClose();
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [confirmCloseOpen, sharedModalForm, sharedRef, requestClose]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    return () => {
      if (previewImg.url) URL.revokeObjectURL(previewImg.url);
    };
  }, [previewImg.url]);


  useEffect(() => {
    const batchId = selectedUnmatchedPage
      ? selectedUnmatchedPage.batch_id
      : selectedReviewItem?.ocr_reading?.scan_batch_id;
    const pageNo = selectedUnmatchedPage
      ? selectedUnmatchedPage.pdf_page_number
      : selectedReviewItem?.ocr_reading?.pdf_page_number;

    if (!batchId || !pageNo) {
      setPreviewImg((prev) => {
        if (prev.url) URL.revokeObjectURL(prev.url);
        return { key: '', url: '', loading: false, error: '' };
      });
      return;
    }
    const targetKey = `${batchId}-${pageNo}`;
    let active = true;
    setPreviewImg((prev) => ({ ...prev, key: targetKey, loading: true, error: '' }));
    getRawScanPageImage(study.id, batchId, pageNo)
      .then((res) => {
        if (!active) return;
        const url = URL.createObjectURL(new Blob([res.data], { type: 'image/png' }));
        setPreviewImg((prev) => {
          if (prev.url) URL.revokeObjectURL(prev.url);
          return { key: targetKey, url, loading: false, error: '' };
        });
      })
      .catch((err) => {
        if (!active) return;
        setPreviewImg({ key: targetKey, url: '', loading: false, error: extractError(err, 'Sayfa görüntüsü yüklenemedi.') });
      });
    return () => {
      active = false;
    };
  }, [selectedReviewItem, selectedUnmatchedPage, study?.id]);

  const openFormEntry = async (formCode) => {
    setBusy(`${formCode} formu açılıyor…`);
    setError('');
    try {
      const { data } = await getRawVerificationWorkspace(study.id, { form_code: formCode });
      setEntryFormWs(data);
      const pages = Array.from(new Set((data.rows || []).map((r) => r.page_key)));
      setSelectedPageKey(pages[0] || '');
    } catch (err) {
      setError(extractError(err, 'Form verileri alınamadı.'));
    } finally {
      setBusy('');
    }
  };

  const handleUploadScanForForm = async (formCode, file) => {
    if (!file || busy) return;
    setBusy(`${formCode} taraması yükleniyor…`);
    setError('');
    setNotice('');
    try {
      const { data } = await uploadRawScanBatch(study.id, file, formCode);
      if (data.ocr_status === 'OCR_ERROR') {
        setError(
          `${formCode} Sürüm ${data.scan_version} (${data.filename || file.name}) yüklendi ancak OCR başarısız oldu: ${
            data.ocr_error_message || 'OCR servisi yanıt vermedi.'
          }`
        );
      } else {
        setNotice(
          data.idempotent_replay
            ? `${formCode}: Aynı tarama dosyası zaten kayıtlı (Sürüm ${data.scan_version}); kopya oluşturulmadı.`
            : `${formCode}: Tarama Sürüm ${data.scan_version} (${data.page_count} sayfa) eklendi; önceki geçerli sayfalar korundu.`
        );
      }
      await loadAll();
    } catch (err) {
      setError(extractError(err, 'Tarama yüklenemedi.'));
    } finally {
      setBusy('');
    }
  };

  const handleOpenScanPdf = async (batch) => {
    if (!batch?.id) return;
    setError('');
    try {
      const res = await getRawScanBatchPdf(study.id, batch.id);
      const blob = new Blob([res.data], { type: 'application/pdf' });
      const url = window.URL.createObjectURL(blob);
      const popup = window.open(url, '_blank', 'noopener,noreferrer');
      if (!popup) {
        const a = document.createElement('a');
        a.href = url;
        a.download = batch.filename || `tarama_v${batch.scan_version || 1}.pdf`;
        document.body.appendChild(a);
        a.click();
        a.remove();
      }
      setTimeout(() => window.URL.revokeObjectURL(url), 300000);
    } catch (err) {
      setError(await extractBlobError(err, 'Kayıtlı PDF açılamadı.'));
    }
  };

  const handleRetryScanOcr = async (formCode, batch) => {
    if (!batch?.id || busy) return;
    setBusy(`${formCode} Sürüm ${batch.scan_version} OCR yeniden deneniyor…`);
    setError('');
    setNotice('');
    try {
      const { data } = await retryRawScanBatchOcr(study.id, batch.id);
      if (data.ocr_status === 'OCR_ERROR') {
        setError(
          `${formCode} Sürüm ${data.scan_version} (${data.filename}) OCR yeniden denemesi başarısız: ${
            data.ocr_error_message || 'OCR servisi yanıt vermedi.'
          }`
        );
      } else {
        const wsBatch = (data.workspace?.scan_batches || []).find((sb) => sb.id === data.batch_id);
        const batchPages = wsBatch?.pages || [];
        const unmatched = batchPages.filter((p) => p.match_status !== 'MATCHED_UNIQUE');
        const matched = batchPages.filter((p) => p.match_status === 'MATCHED_UNIQUE');
        if (unmatched.length > 0 && matched.length === 0) {
          const firstWarn = unmatched[0]?.warning_label || unmatched[0]?.match_detail || 'Sayfa eşleştirilemedi';
          setError(
            `${formCode} Sürüm ${data.scan_version} (${data.filename}) yeniden işlendi ancak karşılaştırmaya bağlanmadı — ${firstWarn}.`
          );
        } else if (unmatched.length > 0) {
          setNotice(
            `${formCode} Sürüm ${data.scan_version} yeniden işlendi: ${matched.length} sayfa eşleşti, ${unmatched.length} sayfa eşleştirilemedi.`
          );
        } else {
          setNotice(
            `${formCode} Sürüm ${data.scan_version} (${data.filename}) aynı dosya üzerinden yeniden işlendi; karşılaştırma güncellendi.`
          );
        }
      }
      await loadAll();
    } catch (err) {
      setError(extractError(err, 'OCR yeniden denemesi başlatılamadı.'));
    } finally {
      setBusy('');
    }
  };

  const openUnmatchedPagePreview = (formCode, formTitle, batch, page) => {
    setSelectedReviewItem(null);
    setSelectedUnmatchedPage({
      form_code: formCode,
      form_title: formTitle,
      batch_id: batch.id,
      scan_version: batch.scan_version,
      filename: batch.filename,
      page_id: page.id,
      pdf_page_number: page.pdf_page_number,
      detected_study_code: page.detected_study_code,
      detected_page_key: page.detected_page_key,
      match_status: page.match_status,
      warning_label: page.warning_label,
      match_detail: page.match_detail,
    });
    setActiveView('inceleme');
  };

  const saveReviewDecision = async (decision, reason = '') => {
    if (!selectedReviewItem || busy) return;
    setBusy('İnceleme kararı kaydediliyor…');
    setError('');
    setNotice('');
    try {
      await submitRawFieldReview(study.id, {
        form_code: selectedReviewItem.form_code,
        page_key: selectedReviewItem.page_key,
        row_key: selectedReviewItem.row_key,
        field_key: selectedReviewItem.field_key,
        decision,
        reason,
        expected_manual_version_id: selectedReviewItem.manual_entry?.current_version_id ?? null,
        expected_scan_page_id: selectedReviewItem.ocr_reading?.scan_page_id ?? null,
      });
      setReviewDecision(null);
      setReviewReason('');
      setNotice('İnceleme kararı kaydedildi.');
      const qRes = await getRawReviewQueue(study.id);
      setQueue(qRes.data);
      setSelectedReviewItem(qRes.data.items?.[0] || null);
      await loadAll();
    } catch (err) {
      setError(extractError(err, 'İnceleme kararı kaydedilemedi.'));
    } finally {
      setBusy('');
    }
  };

  const handleReviewDecision = (decision) => {
    if (!selectedReviewItem || busy) return;
    if (decision === 'VERIFY' && selectedReviewItem.comparison_status === 'MATCHED') {
      return saveReviewDecision(decision);
    }
    setError('');
    setReviewReason('');
    setReviewDecision(decision);
  };

  const submitReviewReason = (event) => {
    event.preventDefault();
    const reason = reviewReason.trim();
    if (reason.length < 3) {
      setError('Lütfen inceleme kararı için en az 3 karakterlik gerekçe yazın.');
      return;
    }
    return saveReviewDecision(reviewDecision, reason);
  };

  const cancelReviewReason = () => {
    setReviewDecision(null);
    setReviewReason('');
    setError('');
  };

  const handleLinkShared = async (e) => {
    e.preventDefault();
    if (!sharedModalForm || !sharedRef.trim()) return;
    setBusy('Ortak kaynak bağlanıyor…');
    setError('');
    try {
      await linkSharedRawSource(study.id, {
        form_code: sharedModalForm.form_code,
        source_scope: sharedModalForm.shared_scope || 'ROOM',
        source_reference: sharedRef.trim(),
      });
      setSharedModalForm(null);
      setSharedRef('');
      setNotice(`${sharedModalForm.short_name} ortak kaynağı çalışmaya bağlandı.`);
      await loadAll();
    } catch (err) {
      setError(extractError(err, 'Ortak kaynak bağlanamadı.'));
    } finally {
      setBusy('');
    }
  };

  const handleRecordCustomerApproval = async (e) => {
    e.preventDefault();
    setBusy('Müşteri taslak onayı kaydediliyor…');
    setError('');
    setNotice('');
    try {
      const { data } = await recordCustomerDraftApproval(study.id, {
        customer_approver_name: custApprover,
        customer_approval_ref: custRef,
        notes: custNotes,
      });
      setOverview(data.overview);
      setCustApprover('');
      setCustRef('');
      setCustNotes('');
      setNotice(`Taslak v${data.draft_version} için müşteri onayı kaydedildi.`);
    } catch (err) {
      setError(extractError(err, 'Müşteri taslak onayı kaydedilemedi.'));
    } finally {
      setBusy('');
    }
  };

  const handleFinalRelease = async () => {
    setBusy('Nihai rapor serbest bırakma kontrol ediliyor…');
    setError('');
    setNotice('');
    try {
      const { data } = await approveFinalReportRawData(study.id, {
        reason: 'Tüm uygulanabilir formlar, belgeler ve müşteri taslak onayı doğrulandı.',
        require_customer_approval: true,
        include_supporting_check: true,
      });
      setNotice(`Nihai rapor serbest bırakıldı (Taslak v${data.draft_version} · ${data.approved_by_name}).`);
      await loadAll();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      if (detail && typeof detail === 'object' && Array.isArray(detail.blocking_reasons)) {
        setError(`${detail.message} — ${detail.blocking_reasons.slice(0, 3).join(' | ')}`);
      } else {
        setError(extractError(err, 'Nihai rapor serbest bırakılamadı.'));
      }
    } finally {
      setBusy('');
    }
  };

  const handleDownloadDraft = async () => {
    setBusy('Taslak rapor hazırlanıyor…');
    setError('');
    try {
      await downloadUnifiedDraftReportDocx(study.id, study.export_study_code || study.study_code);
    } catch (err) {
      setError(await extractBlobError(err, 'Eksik ham veri veya tarama olduğu için taslak rapor indirilemedi.'));
    } finally {
      setBusy('');
    }
  };

  const handleCompleteStudy = async () => {
    setBusy('Çalışma sonlandırılıyor…');
    setError('');
    setNotice('');
    try {
      await completeStudy(study.id);
      setNotice(`'${study.display_study_code || study.study_code}' çalışması tüm ham veri ve taramalar tamamlanarak sonlandırıldı.`);
      await loadAll();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      if (detail && typeof detail === 'object' && Array.isArray(detail.blocking_reasons)) {
        setError(`${detail.message} — ${detail.blocking_reasons.slice(0, 3).join(' | ')}`);
      } else {
        setError(extractError(err, 'Çalışma sonlandırılamadı.'));
      }
    } finally {
      setBusy('');
    }
  };

  const forms = overview?.forms || [];
  const formCodesSet = useMemo(() => new Set(forms.map((f) => f.form_code)), [forms]);
  const reviewItems = queue?.items || [];
  const readiness = overview?.protocol_readiness || study?.protocol_readiness || null;
  const lifecycleBadge = getLifecycleBadge(readiness || study);
  const protocolCode = readiness?.template_code || study.template_code;
  const acute = protocolCode === 'ISO_10993_11_ACUTE';
  const sens = protocolCode === 'ISO_10993_10_SENS';
  const hasSourceForms = acute || sens;
  const sourceView = hasSourceForms && (activeView === 'ham_veriler' || activeView === 'belgeler');
  const actionList = getActionAvailabilityList(readiness);
  const isCyto = Boolean(readiness?.capabilities?.cytotoxicity_mtt_workspace);
  const hasSdIcWorkspace = hasProtocolCapability(readiness, 'sd_ic_workspace', true);
  const hasApprovalsWorkflow = hasProtocolCapability(readiness, 'uses_study_approval_workflow', true);
  const canExportDraftWord = hasProtocolCapability(readiness, 'draft_report_docx', true);
  const canReleaseFinal = hasProtocolCapability(readiness, 'final_report_release', true);
  const canRecordCustomerApproval = hasProtocolCapability(readiness, 'customer_draft_approval', true);
  const pilotProtocolUnavailable =
    overview?.pilot_protocol_supported === false || readiness?.lifecycle_status === 'NOT_READY';

  const activePageSlots = useMemo(() => {
    if (!entryFormWs || !selectedPageKey) return [];
    return (entryFormWs.rows || []).filter((r) => r.page_key === selectedPageKey);
  }, [entryFormWs, selectedPageKey]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-3 sm:p-5 font-['Inter',sans-serif]">
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-xl border border-[#EAECF0] bg-[#F9FAFB] shadow-2xl">

        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#EAECF0] bg-white px-5 py-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-md border border-[#D6BBFB] bg-[#F9F5FF] px-2 py-0.5 font-mono text-xs font-semibold text-[#6941C6]">
                {study.display_study_code || study.study_code}
              </span>
              {(readiness?.template_code || study.template_code) && (
                <span
                  data-testid="study-modal-protocol-badge"
                  className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${lifecycleBadge.cls}`}
                >
                  {readiness?.template_code || study.template_code}
                  {(readiness?.template_version || study.template_version) ? ` · ${readiness?.template_version || study.template_version}` : ''}
                  {' · '}
                  {lifecycleBadge.shortLabel}
                </span>
              )}
              <h2 className="text-base font-semibold text-[#101828]">{study.title}</h2>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="inline-flex rounded-lg border border-[#D0D5DD] bg-[#F9FAFB] p-0.5">
              <button
                type="button"
                data-testid="study-tab-ham-veriler"
                onClick={() => {
                  setActiveView('ham_veriler');
                  setEntryFormWs(null);
                }}
                className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                  activeView === 'ham_veriler' ? 'bg-white text-[#101828] shadow-xs' : 'text-[#475467] hover:text-[#101828]'
                }`}
              >
                Ham Veriler
              </button>
              {hasSourceForms && (
                <button type="button" data-testid="study-tab-documents" onClick={() => setActiveView('belgeler')}
                  aria-pressed={activeView === 'belgeler'}
                  className={`rounded-md px-3 py-1.5 text-xs font-semibold ${activeView === 'belgeler' ? 'bg-white shadow-xs' : 'text-[#475467]'}`}>
                  {t('Çalışma Belgeleri', 'Study Documents')}
                </button>
              )}
              {canReview && !hasSourceForms && !pilotProtocolUnavailable && (
                <button
                  type="button"
                  data-testid="study-tab-inceleme"
                  onClick={() => setActiveView('inceleme')}
                  className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                    activeView === 'inceleme' ? 'bg-white text-[#101828] shadow-xs' : 'text-[#475467] hover:text-[#101828]'
                  }`}
                >
                  <span>İnceleme Bekleyenler</span>
                  {reviewItems.length > 0 && (
                    <span className="rounded-full bg-[#FEF3F2] px-1.5 py-0.5 text-[10px] font-bold text-[#B42318]">
                      {reviewItems.length}
                    </span>
                  )}
                </button>
              )}
              {canManageReport && hasSdIcWorkspace && !pilotProtocolUnavailable && (
                <button
                  type="button"
                  data-testid="study-tab-sd-alanlari"
                  onClick={() => setActiveView('sd_alanlari')}
                  className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                    activeView === 'sd_alanlari' ? 'bg-white text-[#101828] shadow-xs' : 'text-[#475467] hover:text-[#101828]'
                  }`}
                >
                  SD Rapor Alanları
                </button>
              )}
              {hasApprovalsWorkflow && !pilotProtocolUnavailable && (
                <button
                  type="button"
                  data-testid="study-tab-onaylar"
                  onClick={() => setActiveView('onaylar')}
                  className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                    activeView === 'onaylar' ? 'bg-white text-[#101828] shadow-xs' : 'text-[#475467] hover:text-[#101828]'
                  }`}
                >
                  Onaylar
                </button>
              )}
              {(canManageReport || activeView === 'rapor') && !pilotProtocolUnavailable && (
                <button
                  type="button"
                  data-testid="study-tab-rapor"
                  onClick={() => setActiveView('rapor')}
                  className={`rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                    activeView === 'rapor' ? 'bg-white text-[#101828] shadow-xs' : 'text-[#475467] hover:text-[#101828]'
                  }`}
                >
                  Rapor
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={loadAll}
              className="rounded-lg border border-[#D0D5DD] bg-white p-1.5 text-[#475467] hover:bg-[#F9FAFB]"
              title="Yenile"
            >
              <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={requestClose}
              className="rounded-lg border border-[#D0D5DD] bg-white p-1.5 text-[#475467] hover:bg-[#F9FAFB]"
              title="Kapat (Esc)"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>


        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {busy && <div className="rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] px-3.5 py-2 text-xs font-medium text-[#6941C6]">{busy}</div>}
          {error && <div className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2.5 text-xs font-medium text-[#B42318]">{error}</div>}
          {notice && <div className="rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] px-3.5 py-2.5 text-xs font-medium text-[#027A48]">{notice}</div>}


          {sourceView && overview && (overview.linked_sample_id ? (
            acute ? <>
              <div hidden={activeView !== 'ham_veriler'}>
                <AcuteStudyForms key={'raw-' + overview.linked_sample_id} sampleId={overview.linked_sample_id} t={t} onUpdated={loadAll} />
              </div>
              <div hidden={activeView !== 'belgeler'}>
                <AcuteStudyForms key={'docs-' + overview.linked_sample_id} sampleId={overview.linked_sample_id} documents t={t} onUpdated={loadAll} />
              </div>
            </> : <>
              <div hidden={activeView !== 'ham_veriler'}>
                <SensitizationSourceCheck key={'raw-' + overview.linked_sample_id} sampleId={overview.linked_sample_id} t={t} onUpdated={loadAll} />
              </div>
              <div hidden={activeView !== 'belgeler'}>
                <SensitizationSourceCheck key={'docs-' + overview.linked_sample_id} sampleId={overview.linked_sample_id} documents t={t} onUpdated={loadAll} />
              </div>
            </>
          ) : <p role="status">{t('Bu çalışmaya bağlı numune takip kaydı bulunamadı.', 'No linked sample tracking record was found for this study.')}</p>)}

          {pilotProtocolUnavailable && !sourceView && (
            <div
              role="status"
              data-testid="protocol-not-ready-banner"
              className="rounded-xl border border-[#FEDF89] bg-[#FFFAEB] p-4 text-xs text-[#93370D] space-y-2.5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-semibold text-sm text-[#7A2E0E] flex items-center gap-1.5">
                  <Lock className="w-4 h-4 shrink-0" />
                  <span>
                    {readiness?.standard
                      ? `${readiness.standard} — ${readiness.title} (${readiness.template_code}) henüz yürütme ve raporlama için hazır değildir.`
                      : 'Bu test için pilot ham veri ve taslak rapor akışı açılmamıştır.'}
                  </span>
                </div>
                {readiness?.readiness_status && (
                  <span className="rounded-full border border-[#FEDF89] bg-white px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#B54708]">
                    {readiness.readiness_status}
                  </span>
                )}
              </div>
              {actionList.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {actionList.map((act) => (
                    <span
                      key={act.key}
                      title={act.reason}
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                        act.available
                          ? 'border-emerald-300 bg-emerald-50 text-emerald-800'
                          : 'border-amber-300 bg-white text-[#93370D]'
                      }`}
                    >
                      {act.label}: {act.statusLabel}
                    </span>
                  ))}
                </div>
              )}
              {readiness?.blocking_reasons?.length > 0 && (
                <ul className="list-disc pl-5 space-y-1 text-[#7A2E0E]">
                  {readiness.blocking_reasons.map((reason, idx) => (
                    <li key={idx}>{reason}</li>
                  ))}
                </ul>
              )}
              {readiness?.pending_confirmations?.length > 0 && (
                <div className="rounded-lg border border-[#FEDF89]/80 bg-white/80 p-3 space-y-1">
                  <div className="font-semibold text-[11px] text-[#7A2E0E]">Teyit / Kurulum Bekleyen Maddeler</div>
                  <ul className="space-y-1 text-[11px] text-[#93370D]">
                    {readiness.pending_confirmations.map((pc) => (
                      <li key={pc.key || pc.title}>
                        <strong>{pc.title}</strong>
                        {pc.owner ? ` (${pc.owner})` : ''}: {pc.description}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <p className="text-[11px] text-[#7A2E0E]">
                Bu test için pilot ham veri ve taslak rapor akışı açılmamıştır; FM.084 veya İntrakütanöz Word şablonlarına düşülmez.
              </p>
            </div>
          )}

          {!pilotProtocolUnavailable && !sourceView && activeView === 'ham_veriler' && (
            entryFormWs ? (
              <div className="space-y-3">
                <div className="flex flex-wrap items-center gap-2">
                  {Array.from(new Set((entryFormWs.rows || []).map((r) => r.page_key))).map((pk) => {
                    const pRow = entryFormWs.rows.find((r) => r.page_key === pk);
                    return (
                      <button
                        key={pk}
                        type="button"
                        onClick={() => setSelectedPageKey(pk)}
                        className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                          selectedPageKey === pk
                            ? 'border-[#7F56D9] bg-[#7F56D9] text-white'
                            : 'border-[#D0D5DD] bg-white text-[#344054]'
                        }`}
                      >
                        {pRow?.page_label || pk}
                      </button>
                    );
                  })}
                </div>
                {selectedPageKey && activePageSlots.length > 0 && (
                    <FormManualEntrySheet
                      key={`${entryFormWs.form_template.form_code}-${selectedPageKey}`}
                      studyId={study.id}
                      studyCode={study.display_study_code || study.study_code}
                      formCode={entryFormWs.form_template.form_code}
                      formTitle={entryFormWs.form_template.title}
                      pageKey={selectedPageKey}
                      pageLabel={activePageSlots[0]?.page_label || selectedPageKey}
                      stepId={activePageSlots[0]?.step_id || null}
                      plannedDate={activePageSlots[0]?.planned_date || null}
                      slots={activePageSlots}
                      readOnly={!canUploadOrEnter}
                      onDirtyChange={setEntrySheetDirty}
                      onSaved={() => {
                        setEntrySheetDirty(false);
                        openFormEntry(entryFormWs.form_template.form_code);
                        loadAll();
                      }}
                      onClose={() => {
                        setEntrySheetDirty(false);
                        setEntryFormWs(null);
                      }}
                    />
                )}
              </div>
            ) : (
              <div className="space-y-4">
                {isCyto && (
                  <CytotoxicityWorkspace
                    study={study}
                    overview={overview}
                    canEdit={canUploadOrEnter}
                    onSaved={loadAll}
                  />
                )}
                {isCyto && forms.length > 0 && (
                  <div className="pt-1">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-[#475467]">
                      FM.244 / FM.245 / FM.246 Tarama &amp; OCR Karşılaştırma Kartları
                    </h4>
                    <p className="text-[11px] text-[#667085] mt-0.5">
                      Yukarıdaki elektronik kayıtlar rapor verisini besler; bu kartlardan taranmış FM PDF’lerini yükleyip OCR ile çapraz doğrulama yapabilirsiniz.
                    </p>
                  </div>
                )}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                  {forms.map((f) => {
                    const pillCls = STATUS_STYLE[f.ui_status] || STATUS_STYLE['Giriş Bekliyor'];
                    return (
                      <div key={f.form_code} className="rounded-xl border border-[#EAECF0] bg-white p-4 shadow-xs space-y-3">
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <h3 className="text-sm font-semibold text-[#101828]">{f.title}</h3>
                            <p className="text-xs text-[#667085] mt-0.5">
                              {f.shared_source_link
                                ? `Bağlı ortak kaynak: ${f.shared_source_link.source_reference}`
                                : `Girilen: ${f.counts.manual_completed}/${f.counts.required_total} · Doğrulanan: ${f.counts.verified}/${f.counts.required_total}`}
                            </p>
                          </div>
                          <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${pillCls}`}>
                            {f.ui_status}
                          </span>
                        </div>


                        {f.scan_batches?.length > 0 && (
                          <div className="space-y-1.5">
                            {f.scan_batches.map((b) => {
                              const isOcrError = b.ocr_status === 'OCR_ERROR';
                              const isCompleted = b.ocr_status === 'COMPLETED';
                              const batchPages = b.pages || [];
                              const matchedPages = batchPages.filter((p) => p.match_status === 'MATCHED_UNIQUE');
                              const unmatchedPages = batchPages.filter((p) => p.match_status !== 'MATCHED_UNIQUE');
                              const wrongStudyPage = unmatchedPages.find((p) => p.match_status === 'WRONG_STUDY');
                              const unreadableCodePage = unmatchedPages.find(
                                (p) => p.match_status === 'STUDY_CODE_UNREADABLE'
                              );
                              const hasUnmatchedOnly = !isOcrError && unmatchedPages.length > 0 && matchedPages.length === 0;
                              const hasPartial = !isOcrError && unmatchedPages.length > 0 && matchedPages.length > 0;

                              let badgeText = 'Yüklendi';
                              let badgeCls = 'border-[#D0D5DD] bg-white text-[#344054]';
                              if (isOcrError) {
                                badgeText = 'Yüklendi · OCR başarısız';
                                badgeCls = 'border-[#FECDCA] bg-white text-[#B42318]';
                              } else if (hasUnmatchedOnly && wrongStudyPage) {
                                badgeText = wrongStudyPage.warning_label || 'Yanlış çalışma';
                                badgeCls = 'border-[#FECDCA] bg-white text-[#B42318]';
                              } else if (hasUnmatchedOnly && unreadableCodePage) {
                                badgeText = 'Çalışma kodu okunamadı';
                                badgeCls = 'border-[#FEDF89] bg-white text-[#B54708]';
                              } else if (hasUnmatchedOnly) {
                                badgeText = `Yüklendi · Eşleştirilemedi (${unmatchedPages.length} sayfa)`;
                                badgeCls = 'border-[#FEDF89] bg-white text-[#B54708]';
                              } else if (hasPartial) {
                                badgeText = `Kısmi eşleşme (${matchedPages.length}/${batchPages.length} sayfa)`;
                                badgeCls = 'border-[#FEDF89] bg-white text-[#B54708]';
                              } else if (isCompleted) {
                                badgeText = 'Yüklendi · OCR tamamlandı';
                                badgeCls = 'border-[#ABEFC6] bg-[#ECFDF3] text-[#027A48]';
                              }

                              const boxCls =
                                isOcrError || (hasUnmatchedOnly && wrongStudyPage)
                                  ? 'border-[#FECDCA] bg-[#FEF3F2]/70'
                                  : unmatchedPages.length > 0
                                    ? 'border-[#FEDF89] bg-[#FFFAEB]/75'
                                    : 'border-[#EAECF0] bg-[#F9FAFB]';

                              return (
                                <div
                                  key={b.id}
                                  data-testid={`scan-batch-card-${f.form_code}-v${b.scan_version}`}
                                  className={`rounded-lg border px-2.5 py-2 text-xs space-y-1.5 ${boxCls}`}
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                                      <FileText
                                        className={`h-3.5 w-3.5 shrink-0 ${
                                          isOcrError || wrongStudyPage
                                            ? 'text-[#B42318]'
                                            : unmatchedPages.length > 0
                                              ? 'text-[#B54708]'
                                              : 'text-[#667085]'
                                        }`}
                                      />
                                      <span className="font-medium text-[#101828] truncate max-w-[180px]" title={b.filename}>
                                        {b.filename}
                                      </span>
                                      <span className="text-[11px] text-[#667085]">
                                        Sürüm {b.scan_version} · {b.page_count} sayfa
                                      </span>
                                    </div>
                                    <span
                                      data-testid={`scan-batch-status-${b.id}`}
                                      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badgeCls}`}
                                    >
                                      {badgeText}
                                    </span>
                                  </div>

                                  {isOcrError && b.ocr_error_message && (
                                    <p className="text-[11px] text-[#B42318] leading-snug">
                                      {b.ocr_error_message}
                                    </p>
                                  )}

                                  {!isOcrError && unmatchedPages.length > 0 && (
                                    <div className="space-y-1 pt-0.5">
                                      {unmatchedPages.map((pg) => (
                                        <div
                                          key={pg.id}
                                          data-testid={`unmatched-page-alert-${b.id}-${pg.pdf_page_number}`}
                                          className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[#FECDCA]/80 bg-white/90 px-2 py-1 text-[11px]"
                                        >
                                          <span className="text-[#B42318] font-medium">
                                            Sayfa {pg.pdf_page_number}:{' '}
                                            <strong>{pg.warning_label || pg.match_status}</strong>
                                          </span>
                                          <button
                                            type="button"
                                            data-testid={`preview-unmatched-page-${b.id}-${pg.pdf_page_number}`}
                                            onClick={() => openUnmatchedPagePreview(f.form_code, f.title, b, pg)}
                                            className="inline-flex items-center gap-1 rounded border border-[#D0D5DD] bg-white px-2 py-0.5 text-[10px] font-semibold text-[#344054] hover:bg-[#F9FAFB]"
                                          >
                                            <Eye className="h-3 w-3" /> Sayfa Önizleme
                                          </button>
                                        </div>
                                      ))}
                                      <p className="text-[10px] text-[#667085]">
                                        Eşleşmeyen sayfaların değerleri seçili çalışmanın karşılaştırmasına bağlanmadı.
                                      </p>
                                    </div>
                                  )}

                                  <div className="flex flex-wrap items-center gap-2 pt-0.5">
                                    <button
                                      type="button"
                                      data-testid={`open-scan-pdf-${b.id}`}
                                      onClick={() => handleOpenScanPdf(b)}
                                      className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#344054] hover:bg-[#F9FAFB]"
                                    >
                                      <ExternalLink className="h-3 w-3" /> PDF’yi Aç
                                    </button>
                                    {canUploadOrEnter && (isOcrError || unmatchedPages.length > 0 || !batchPages.length) && (
                                      <button
                                        type="button"
                                        data-testid={`retry-scan-ocr-${b.id}`}
                                        disabled={Boolean(busy)}
                                        onClick={() => handleRetryScanOcr(f.form_code, b)}
                                        className="inline-flex items-center gap-1 rounded-md border border-[#FECDCA] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#B42318] hover:bg-[#FEE4E2] disabled:opacity-50"
                                      >
                                        <RotateCcw className="h-3 w-3" /> OCR’ı Yeniden Dene
                                      </button>
                                    )}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}


                        {f.accumulated_pages?.length > 0 && (
                          <div className="flex flex-wrap gap-1.5">
                            {f.accumulated_pages.map((pg) => (
                              <span
                                key={pg.page_key}
                                className="inline-flex items-center gap-1 rounded-md border border-[#EAECF0] bg-[#F9FAFB] px-2 py-0.5 text-[11px] text-[#344054]"
                              >
                                <CheckCircle2 className="h-3 w-3 text-[#12B76A]" />
                                {pg.page_key} (s.{pg.pdf_page_number})
                              </span>
                            ))}
                          </div>
                        )}

                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          {canUploadOrEnter && !f.shared_source_link && !isCyto && (
                            <button
                              type="button"
                              onClick={() => openFormEntry(f.form_code)}
                              className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#6941C6]"
                            >
                              <Edit3 className="h-3.5 w-3.5" /> Veri Gir
                            </button>
                          )}

                          {canUploadOrEnter && !f.shared_source_link && (
                            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB]">
                              <FileUp className="h-3.5 w-3.5 text-[#6941C6]" />
                              <span>Tarama Yükle</span>
                              <input
                                type="file"
                                accept=".pdf,application/pdf"
                                className="hidden"
                                onChange={(e) => {
                                  const file = e.target.files?.[0];
                                  if (file) handleUploadScanForForm(f.form_code, file);
                                  e.target.value = '';
                                }}
                              />
                            </label>
                          )}

                          {canManageReport && f.entry_mode === 'SHARED_OR_MANUAL' && (
                            <button
                              type="button"
                              onClick={() => {
                                setSharedModalForm(f);
                                setSharedRef(f.shared_source_link?.source_reference || '');
                              }}
                              className="inline-flex items-center gap-1 rounded-lg border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-xs font-medium text-[#344054] hover:bg-[#F9FAFB]"
                            >
                              <Link2 className="h-3.5 w-3.5" /> Ortak Kaynak Bağla
                            </button>
                          )}

                          {canReview && f.counts.pending_review > 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                const first = reviewItems.find((it) => it.form_code === f.form_code);
                                if (first) setSelectedReviewItem(first);
                                setActiveView('inceleme');
                              }}
                              className="inline-flex items-center gap-1 rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] px-2.5 py-1.5 text-xs font-semibold text-[#6941C6]"
                            >
                              <Eye className="h-3.5 w-3.5" /> İncele ({f.counts.pending_review})
                            </button>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>


                {overview?.fm177 && !isCyto && (
                  <div className="rounded-xl border border-[#EAECF0] bg-white p-4 flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <h4 className="text-sm font-semibold text-[#101828]">{overview.fm177.title}</h4>
                      <p className="text-xs text-[#475467] mt-0.5">
                        Doğrulanmış FM.180 verilerinden onaylı ISO 10993-23 kuralıyla türetilir.
                        {overview.fm177.discrepancy_note && (
                          <span className="ml-1 font-semibold text-[#B42318]">{overview.fm177.discrepancy_note}</span>
                        )}
                      </p>
                    </div>
                    <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${overview.fm177.reconciled ? STATUS_STYLE.Doğrulandı : STATUS_STYLE['Giriş Bekliyor']}`}>
                      {overview.fm177.reconciled ? 'Mutabakat Tamam' : 'FM.180 Doğrulaması Bekleniyor'}
                    </span>
                  </div>
                )}

                {!isCyto && overview?.reference_forms_pending_confirmation?.length > 0 && (
                  <div
                    data-testid="cyto-reference-forms-pending"
                    className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <h4 className="text-xs font-semibold text-[#101828]">
                        Teyit Bekleyen Referans / Çevre Formları (Bloklamayan Takip)
                      </h4>
                      <span className="rounded-full border border-[#FEDF89] bg-[#FFFAEB] px-2 py-0.5 text-[10px] font-semibold text-[#B54708]">
                        Teyit Bekliyor
                      </span>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      {overview.reference_forms_pending_confirmation.map((rf) => (
                        <div key={rf.form_code} className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] px-3 py-2 text-[11px]">
                          <div className="font-semibold text-[#101828]">
                            {rf.label || rf.title || rf.form_code}
                          </div>
                          {rf.note && <div className="text-[#475467] mt-0.5">{rf.note}</div>}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )
          )}


          {!pilotProtocolUnavailable && activeView === 'inceleme' && (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
              <div className="lg:col-span-5 space-y-2 max-h-[68vh] overflow-y-auto pr-1">
                {queue?.unmatched_pages?.length > 0 && (
                  <div className="space-y-1.5 pb-2 border-b border-[#EAECF0]">
                    <div className="text-[11px] font-semibold uppercase tracking-wide text-[#B42318] px-1">
                      Eşleştirilemeyen Tarama Sayfaları ({queue.unmatched_pages.length})
                    </div>
                    {queue.unmatched_pages.map((upg) => {
                      const isSel =
                        selectedUnmatchedPage &&
                        selectedUnmatchedPage.batch_id === upg.batch_id &&
                        selectedUnmatchedPage.pdf_page_number === upg.pdf_page_number;
                      const isWrong = upg.match_status === 'WRONG_STUDY';
                      return (
                        <button
                          key={`upg-${upg.batch_id}-${upg.pdf_page_number}`}
                          type="button"
                          data-testid={`queue-unmatched-${upg.batch_id}-${upg.pdf_page_number}`}
                          onClick={() => {
                            setSelectedReviewItem(null);
                            setSelectedUnmatchedPage(upg);
                            setReviewReason('');
                          }}
                          className={`w-full text-left rounded-xl border p-3 transition ${
                            isSel
                              ? 'border-[#D92D20] bg-[#FEF3F2] ring-2 ring-[#D92D20]/15'
                              : 'border-[#FECDCA] bg-[#FEF3F2]/50 hover:bg-[#FEF3F2]'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-[#101828]">
                              {upg.form_code} · {upg.filename} (Sayfa {upg.pdf_page_number})
                            </span>
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                                isWrong
                                  ? 'border-[#FECDCA] bg-white text-[#B42318]'
                                  : 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708]'
                              }`}
                            >
                              {upg.warning_label || upg.match_status}
                            </span>
                          </div>
                          <p className="mt-1 text-[11px] text-[#7A271A] line-clamp-2">{upg.match_detail}</p>
                        </button>
                      );
                    })}
                  </div>
                )}

                {reviewItems.length === 0 && !(queue?.unmatched_pages?.length > 0) ? (
                  <div className="rounded-xl border border-[#EAECF0] bg-white p-8 text-center text-sm text-[#475467]">
                    İnceleme bekleyen kayıt bulunmuyor.
                  </div>
                ) : (
                  reviewItems.map((item) => {
                    const key = `${item.form_code}-${item.page_key}-${item.row_key}-${item.field_key}`;
                    const isSelected =
                      !selectedUnmatchedPage &&
                      selectedReviewItem &&
                      selectedReviewItem.form_code === item.form_code &&
                      selectedReviewItem.page_key === item.page_key &&
                      selectedReviewItem.row_key === item.row_key &&
                      selectedReviewItem.field_key === item.field_key;
                    const isMismatch = item.comparison_status === 'MISMATCHED';
                    const isUncertain = item.comparison_status === 'UNREADABLE';
                    return (
                      <button
                        key={key}
                        type="button"
                        onClick={() => {
                          setSelectedUnmatchedPage(null);
                          setSelectedReviewItem(item);
                          setReviewReason('');
                        }}
                        className={`w-full text-left rounded-xl border p-3.5 transition ${
                          isSelected
                            ? 'border-[#7F56D9] bg-[#F9F5FF]/60 ring-2 ring-[#7F56D9]/15'
                            : 'border-[#EAECF0] bg-white hover:bg-[#F9FAFB]'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-[#101828]">
                            {item.form_code} · {item.page_key} · {item.row_label}
                          </span>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                              isMismatch
                                ? 'border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]'
                                : isUncertain
                                  ? 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708]'
                                  : 'border-[#D0D5DD] bg-[#F9FAFB] text-[#344054]'
                            }`}
                          >
                            {COMP_LABEL[item.comparison_status] || item.ui_status}
                          </span>
                        </div>
                        <div className="mt-1.5 flex items-center justify-between text-xs text-[#475467]">
                          <span>
                            {item.field_label}: <strong>{item.manual_entry?.value ?? '—'}</strong> {item.unit || ''}
                          </span>
                          <span>
                            OCR: <strong>{item.ocr_reading?.ocr_value ?? '—'}</strong>
                          </span>
                        </div>
                      </button>
                    );
                  })
                )}
              </div>

              <div className="lg:col-span-7">
                {selectedUnmatchedPage ? (
                  <div
                    data-testid="unmatched-page-detail-panel"
                    className="rounded-xl border border-[#FECDCA] bg-white p-4 space-y-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[#EAECF0] pb-3">
                      <div>
                        <div className="inline-flex items-center gap-1.5 rounded-full border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-0.5 text-xs font-semibold text-[#B42318]">
                          <AlertTriangle className="h-3.5 w-3.5" />
                          {selectedUnmatchedPage.warning_label || selectedUnmatchedPage.match_status}
                        </div>
                        <h3 className="mt-2 text-sm font-semibold text-[#101828]">
                          {selectedUnmatchedPage.form_title || selectedUnmatchedPage.form_code} — {selectedUnmatchedPage.filename} (Sayfa {selectedUnmatchedPage.pdf_page_number})
                        </h3>
                        <p className="text-xs text-[#7A271A] mt-1">{selectedUnmatchedPage.match_detail}</p>
                        <p className="text-[11px] text-[#667085] mt-1">
                          Bu sayfadaki değerler seçili çalışmanın ({study.display_study_code || study.study_code}) manuel kayıtlarıyla karşılaştırmaya bağlanmadı.
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          handleOpenScanPdf({
                            id: selectedUnmatchedPage.batch_id,
                            filename: selectedUnmatchedPage.filename,
                            scan_version: selectedUnmatchedPage.scan_version,
                          })
                        }
                        className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB]"
                      >
                        <ExternalLink className="h-3.5 w-3.5" /> PDF’yi Aç
                      </button>
                    </div>

                    <div className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-3">
                      <div className="text-xs font-semibold text-[#344054] mb-2">
                        Kaynak PDF Sayfa Önizlemesi (Sayfa {selectedUnmatchedPage.pdf_page_number})
                      </div>
                      {previewImg.loading && <div className="py-8 text-center text-xs text-[#667085]">Kaynak sayfa yükleniyor…</div>}
                      {previewImg.error && <div className="py-4 text-xs text-[#B42318]">{previewImg.error}</div>}
                      {previewImg.url && (
                        <img
                          src={previewImg.url}
                          alt={`Eşleştirilemeyen sayfa ${selectedUnmatchedPage.pdf_page_number}`}
                          className="max-h-[460px] w-full rounded-lg border border-[#EAECF0] object-contain bg-white"
                        />
                      )}
                    </div>
                  </div>
                ) : selectedReviewItem ? (
                  <div className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-4">
                    <div className="flex flex-wrap items-start justify-between gap-2 border-b border-[#EAECF0] pb-3">
                      <div>
                        <h3 className="text-sm font-semibold text-[#101828]">
                          {selectedReviewItem.form_title} — {selectedReviewItem.page_label}
                        </h3>
                        <p className="text-xs text-[#475467] mt-0.5">
                          {selectedReviewItem.row_label} · {selectedReviewItem.field_label}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          const k = `${selectedReviewItem.form_code}-${selectedReviewItem.page_key}-${selectedReviewItem.row_key}-${selectedReviewItem.field_key}`;
                          setExpandedDetailKey(expandedDetailKey === k ? '' : k);
                        }}
                        className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] px-2.5 py-1 text-xs font-medium text-[#344054]"
                      >
                        Denetim Detayı {expandedDetailKey ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                      </button>
                    </div>


                    <div className="grid grid-cols-2 gap-3">
                      <div className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-3">
                        <div className="text-[11px] text-[#667085]">Manuel Değer</div>
                        <div className="mt-0.5 font-mono text-lg font-bold text-[#101828]">
                          {selectedReviewItem.manual_entry?.value ?? 'Girilmedi'} {selectedReviewItem.unit || ''}
                        </div>
                        {selectedReviewItem.manual_entry && (
                          <div className="mt-1 text-[11px] text-[#475467]">
                            {selectedReviewItem.manual_entry.entered_by_name} · Sisteme kayıt:{' '}
                            {selectedReviewItem.manual_entry.recorded_at_facility_display || selectedReviewItem.manual_entry.facility_recorded_date}
                            {selectedReviewItem.manual_entry.is_late && (
                              <span className="ml-1 font-semibold text-[#B54708]">
                                (+{selectedReviewItem.manual_entry.delay_days} gün geç)
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                      <div className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-3">
                        <div className="text-[11px] text-[#667085]">OCR Değeri (Karşılaştırma Girdisi)</div>
                        <div className="mt-0.5 font-mono text-lg font-bold text-[#101828]">
                          {selectedReviewItem.ocr_reading?.ocr_value ?? '—'} {selectedReviewItem.ocr_reading?.ocr_unit || ''}
                        </div>
                        {selectedReviewItem.ocr_reading?.ocr_raw_text && (
                          <div className="mt-0.5 text-[11px] text-[#475467]">
                            Ham OCR metni: <span className="font-mono font-semibold text-[#101828]">{selectedReviewItem.ocr_reading.ocr_raw_text}</span>
                          </div>
                        )}
                        <div className="mt-1 text-[11px] text-[#475467]">
                          {selectedReviewItem.ocr_reading?.pdf_page_number
                            ? `PDF Sayfa ${selectedReviewItem.ocr_reading.pdf_page_number}`
                            : 'Eşleşen kaynak sayfa yok'}
                        </div>
                      </div>
                    </div>

                    {selectedReviewItem.comparison_detail &&
                      ['MISMATCHED', 'UNREADABLE', 'SOURCE_UNMATCHED', 'OCR_ERROR'].includes(selectedReviewItem.comparison_status) && (
                        <div className="rounded-lg border border-[#FEDF89] bg-[#FFFAEB] px-3 py-2 text-xs text-[#B54708]">
                          {selectedReviewItem.comparison_detail}
                        </div>
                      )}


                    <div className="space-y-2.5 rounded-lg border border-[#EAECF0] bg-[#FCFCFD] p-3.5">
                      {reviewDecision ? (
                        <form className="space-y-2.5" onSubmit={submitReviewReason}>
                          <div className="text-xs font-semibold text-[#101828]">
                            {REVIEW_ACTION_LABELS[reviewDecision]}
                          </div>
                          <label className="block text-xs font-medium text-[#344054]">
                            İnceleme Gerekçesi (Zorunlu)
                            <input
                              type="text"
                              value={reviewReason}
                              onChange={(e) => setReviewReason(e.target.value)}
                              maxLength={1000}
                              className="mt-1 w-full rounded-lg border border-[#D0D5DD] bg-white px-3 py-2 text-xs focus:border-[#7F56D9] focus:outline-none"
                            />
                          </label>
                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="submit"
                              disabled={Boolean(busy)}
                              className="rounded-lg bg-[#6941C6] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#53389E] disabled:opacity-50"
                            >
                              Kararı Kaydet
                            </button>
                            <button
                              type="button"
                              disabled={Boolean(busy)}
                              onClick={cancelReviewReason}
                              className="rounded-lg border border-[#D0D5DD] bg-white px-3.5 py-2 text-xs text-[#344054] hover:bg-[#F9FAFB]"
                            >
                              Vazgeç
                            </button>
                          </div>
                        </form>
                      ) : (
                        <>
                          {selectedReviewItem.can_verify && selectedReviewItem.comparison_status === 'MATCHED' && (
                            <p className="text-xs text-[#475467]">Kaynak PDF’deki değeri kontrol edip doğrulayın.</p>
                          )}
                          <div className="flex flex-wrap items-center gap-2">
                            {selectedReviewItem.can_verify ? (
                              <button
                                type="button"
                                disabled={Boolean(busy)}
                                onClick={() => handleReviewDecision('VERIFY')}
                                className="inline-flex items-center gap-1.5 rounded-lg bg-[#027A48] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#05603A] disabled:opacity-50"
                              >
                                <CheckCircle2 className="h-3.5 w-3.5" /> {REVIEW_ACTION_LABELS.VERIFY}
                              </button>
                            ) : (
                              <span className="text-xs font-medium text-[#B54708]">
                                Eşleşen kaynak tarama sayfası olmadan doğrulama yapılamaz.
                              </span>
                            )}
                            {selectedReviewItem.manual_entry && (
                              <button
                                type="button"
                                disabled={Boolean(busy)}
                                onClick={() => handleReviewDecision('RETURN_TO_OPERATOR')}
                                className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3 py-2 text-xs font-semibold text-[#B42318] hover:bg-[#FEE4E2]"
                              >
                                {REVIEW_ACTION_LABELS.RETURN_TO_OPERATOR}
                              </button>
                            )}
                            <button
                              type="button"
                              disabled={Boolean(busy)}
                              onClick={() => handleReviewDecision('REQUEST_RESCAN')}
                              className="rounded-lg border border-[#FEDF89] bg-[#FFFAEB] px-3 py-2 text-xs font-semibold text-[#B54708]"
                            >
                              {REVIEW_ACTION_LABELS.REQUEST_RESCAN}
                            </button>
                            <button
                              type="button"
                              disabled={Boolean(busy)}
                              onClick={() => handleReviewDecision('PAPER_CORRECTION_REQUIRED')}
                              className="rounded-lg border border-[#D0D5DD] bg-white px-3 py-2 text-xs font-medium text-[#344054]"
                            >
                              {REVIEW_ACTION_LABELS.PAPER_CORRECTION_REQUIRED}
                            </button>
                          </div>
                        </>
                      )}
                    </div>

                    <div className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-3">
                      <div className="text-xs font-semibold text-[#344054] mb-2">Kaynak PDF Sayfası</div>
                      {previewImg.loading && <div className="py-8 text-center text-xs text-[#667085]">Kaynak sayfa yükleniyor…</div>}
                      {previewImg.error && <div className="py-4 text-xs text-[#B42318]">{previewImg.error}</div>}
                      {!previewImg.loading && !previewImg.url && !previewImg.error && (
                        <div className="py-8 text-center text-xs text-[#667085]">Bu kayıt için henüz eşleşen tarama sayfası yüklenmedi.</div>
                      )}
                      {previewImg.url && (
                        <img
                          src={previewImg.url}
                          alt="Taranmış kaynak sayfa"
                          className="max-h-[420px] w-full rounded-lg border border-[#EAECF0] object-contain bg-white"
                        />
                      )}
                    </div>


                    {expandedDetailKey && (
                      <div className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-3 text-xs space-y-1.5 text-[#475467]">
                        <div>
                          <strong>Tarama Dosyası:</strong> {selectedReviewItem.ocr_reading?.scan_filename || '—'} ·{' '}
                          <strong>SHA-256:</strong> <span className="font-mono">{selectedReviewItem.ocr_reading?.scan_sha256 || '—'}</span>
                        </div>
                        <div>
                          <strong>OCR Güven Skoru:</strong>{' '}
                          {selectedReviewItem.ocr_reading?.confidence != null
                            ? `%${Math.round(selectedReviewItem.ocr_reading.confidence * 100)}`
                            : 'Bilinmiyor (sağlayıcı alan skoru döndürmedi)'}
                        </div>
                        <div>
                          <strong>Manuel Sürümler:</strong>{' '}
                          {(selectedReviewItem.manual_entry?.versions || [])
                            .map((v) => `v${v.version}=${v.value} (${v.entered_by_name})`)
                            .join(' → ') || '—'}
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="rounded-xl border border-[#EAECF0] bg-white p-8 text-center text-sm text-[#667085]">
                    Soldan bir kayıt seçin.
                  </div>
                )}
              </div>
            </div>
          )}


          {!pilotProtocolUnavailable && activeView === 'sd_alanlari' && canManageReport && hasSdIcWorkspace && (
            <SdReportWorkspace
              study={study}
              onGoToReport={() => setActiveView('rapor')}
              onSaved={loadAll}
            />
          )}

          {!pilotProtocolUnavailable && activeView === 'onaylar' && hasApprovalsWorkflow && (
            <StudyApprovalsPanel study={study} onChanged={loadAll} />
          )}

          {!pilotProtocolUnavailable && activeView === 'rapor' && overview && (
            <div className="space-y-4">
              {!canExportDraftWord && readiness && (
                <div
                  data-testid="protocol-draft-report-gate"
                  className="rounded-xl border border-[#FEDF89] bg-[#FFFAEB] p-4 space-y-2.5 text-xs text-[#93370D]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-semibold text-sm text-[#7A2E0E] flex items-center gap-1.5">
                      <Lock className="w-4 h-4 shrink-0" />
                      <span>
                        {readiness.standard} — Resmî Word Rapor Üretimi ve Serbest Bırakma Taslak Modunda Kapalıdır
                      </span>
                    </div>
                    <span className="rounded-full border border-[#FEDF89] bg-white px-2.5 py-0.5 font-mono text-[10px] font-semibold text-[#B54708]">
                      {readiness.readiness_status}
                    </span>
                  </div>
                  {readiness.blocking_reasons?.length > 0 && (
                    <ul className="list-disc pl-5 space-y-1">
                      {readiness.blocking_reasons.map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  )}
                  {readiness.pending_confirmations?.length > 0 && (
                    <div className="rounded-lg border border-[#FEDF89]/80 bg-white/80 p-3 space-y-1">
                      <div className="font-semibold text-[11px] text-[#7A2E0E]">
                        Resmî Üretim İçin Teyit Bekleyen Maddeler ({readiness.pending_confirmations.length})
                      </div>
                      <ul className="space-y-1 text-[11px]">
                        {readiness.pending_confirmations.map((pc) => (
                          <li key={pc.key || pc.title}>
                            <strong>{pc.title}</strong>
                            {pc.owner ? ` (${pc.owner})` : ''}: {pc.description}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {hasApprovalsWorkflow && (
                    <div>
                      <button
                        type="button"
                        onClick={() => setActiveView('onaylar')}
                        className="rounded-lg border border-[#F79009] bg-white px-3 py-1.5 text-xs font-semibold text-[#B54708] hover:bg-[#FFFAEB]"
                      >
                        Plan / Rapor Onay Akışını Aç (Onaylar Sekmesi) →
                      </button>
                    </div>
                  )}
                </div>
              )}

              <div className="rounded-xl border border-[#EAECF0] bg-white p-4 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-[#101828]">Çalışma Raporu, Destek Belgeleri ve Serbest Bırakma</h3>
                  <p className="text-xs text-[#475467] mt-0.5">
                    İç veri doğrulaması: <strong>{overview.internal_verification_ready ? 'Tamamlandı' : 'Eksikler var'}</strong> ·
                    Müşteri taslak onayı: <strong>{overview.customer_approval_valid ? 'Onaylı' : 'Bekleniyor'}</strong>
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    data-testid="download-draft-report-btn"
                    onClick={handleDownloadDraft}
                    disabled={!canExportDraftWord || !overview.raw_data_and_scans_complete || Boolean(busy)}
                    title={
                      !canExportDraftWord
                        ? readiness?.action_availability?.draft_report_docx?.reason || 'Bu test şablonu için resmî Word taslak rapor üretimi teyit beklediği için kapalıdır.'
                        : overview.raw_data_and_scans_complete
                        ? 'Taslak Rapor İndir (.docx)'
                        : (overview.missing_raw_or_scan_reasons?.[0] || 'Eksik ham veri veya doğrulanmamış kayıt nedeniyle taslak rapor alınamaz.')
                    }
                    className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold ${
                      canExportDraftWord && overview.raw_data_and_scans_complete
                        ? 'border border-[#D0D5DD] bg-white text-[#344054] hover:bg-[#F9FAFB]'
                        : 'border border-[#FEDF89] bg-[#FFFAEB] text-[#B54708] opacity-80 cursor-not-allowed'
                    }`}
                  >
                    {canExportDraftWord && overview.raw_data_and_scans_complete ? <FileDown className="h-3.5 w-3.5" /> : <Lock className="h-3.5 w-3.5" />}
                    Taslak Rapor İndir (.docx)
                  </button>
                  {(!canExportDraftWord || !overview.raw_data_and_scans_complete) && (
                    <span className="text-[11px] font-medium text-[#B54708] max-w-xs">
                      {!canExportDraftWord
                        ? (readiness?.action_availability?.draft_report_docx?.reason || 'Taslak rapor şablonu teyit bekliyor.')
                        : (overview.missing_raw_or_scan_reasons?.[0] || 'Doğrulanmış ham veri bekleniyor.')}
                    </span>
                  )}
                  {canManageReport && (
                    <>
                      <button
                        type="button"
                        data-testid="complete-study-btn"
                        onClick={handleCompleteStudy}
                        disabled={!canReleaseFinal || !overview.raw_data_and_scans_complete || Boolean(busy) || study.status === 'COMPLETED'}
                        title={
                          !canReleaseFinal
                            ? 'Bu test şablonu taslak modunda olduğu için çalışma sonlandırma kapalıdır.'
                            : overview.raw_data_and_scans_complete
                            ? 'Çalışmayı Sonlandır'
                            : 'Eksik ham veri veya yüklenmemiş tarama (PDF) varken çalışma sonlandırılamaz.'
                        }
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold ${
                          canReleaseFinal && overview.raw_data_and_scans_complete
                            ? 'bg-[#027A48] text-white hover:bg-[#05603A]'
                            : 'border border-[#FECDCA] bg-[#FEF3F2] text-[#B42318] opacity-70 cursor-not-allowed'
                        }`}
                      >
                        {canReleaseFinal && overview.raw_data_and_scans_complete ? <CheckCircle2 className="h-3.5 w-3.5" /> : <Lock className="h-3.5 w-3.5" />}
                        {study.status === 'COMPLETED' ? 'Çalışma Tamamlandı' : 'Çalışmayı Sonlandır'}
                      </button>
                      <button
                        type="button"
                        onClick={handleFinalRelease}
                        disabled={!canReleaseFinal || Boolean(busy)}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold ${
                          canReleaseFinal && overview.can_release_final_report
                            ? 'bg-[#7F56D9] text-white hover:bg-[#6941C6]'
                            : 'border border-[#FECDCA] bg-[#FEF3F2] text-[#B42318] opacity-70 cursor-not-allowed'
                        }`}
                      >
                        {canReleaseFinal && overview.can_release_final_report ? <ShieldCheck className="h-3.5 w-3.5" /> : <Lock className="h-3.5 w-3.5" />}
                        Nihai Raporu Serbest Bırak
                      </button>
                    </>
                  )}
                </div>
              </div>

              {!overview.raw_data_and_scans_complete && (
                <div
                  data-testid="missing-raw-or-scan-gate-banner"
                  className="rounded-xl border border-[#FECDCA] bg-[#FEF3F2] px-4 py-3 text-xs text-[#B42318] flex items-start gap-2.5"
                >
                  <Lock className="h-4 w-4 shrink-0 mt-0.5" />
                  <div>
                    <div className="font-semibold">
                      Eksik ham veri veya yüklenmemiş tarama (PDF) nedeniyle çalışma sonlandırılamaz ve Draft Report alınamaz.
                    </div>
                    {overview.missing_raw_or_scan_reasons?.length > 0 && (
                      <div className="mt-1 text-[11px] text-[#7A271A]">
                        {overview.missing_raw_or_scan_reasons.slice(0, 3).join(' · ')}
                      </div>
                    )}
                  </div>
                </div>
              )}


              {overview.blocking_items?.length > 0 && (
                <div className="rounded-xl border border-[#FEDF89] bg-[#FFFAEB] p-4 space-y-2">
                  <div className="text-xs font-semibold text-[#B54708]">
                    Kalan Engeller ({overview.blocking_items.length})
                  </div>
                  <ul className="space-y-1.5 text-xs text-[#93370D]">
                    {overview.blocking_items.map((b, i) => (
                      <li key={i} className="flex flex-wrap items-center justify-between gap-2">
                        <span>{b.message}</span>
                        {b.form_code && formCodesSet.has(b.form_code) && (
                          <button
                            type="button"
                            onClick={() => {
                              setActiveView('ham_veriler');
                              if (!isCyto) openFormEntry(b.form_code);
                            }}
                            className="rounded border border-[#F79009] bg-white px-2 py-0.5 text-[11px] font-semibold text-[#B54708]"
                          >
                            {b.form_code} Formuna Git →
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}


              {overview.supporting_docs?.length > 0 && hasSdIcWorkspace && (
                <div className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-2.5">
                  <h4 className="text-xs font-semibold text-[#101828]">Destek Belgeleri</h4>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                    {overview.supporting_docs.map((doc) => (
                      <div key={doc.form_code} className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-3 flex items-center justify-between gap-2">
                        <div>
                          <div className="text-xs font-semibold text-[#101828]">{doc.label}</div>
                          <div className="text-[11px] text-[#667085]">{doc.verified ? doc.filename : 'Yüklenmedi'}</div>
                        </div>
                        {canManageReport && (
                          <label className="cursor-pointer rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#344054]">
                            Yükle
                            <input
                              type="file"
                              accept=".pdf,.doc,.docx"
                              className="hidden"
                              onChange={async (e) => {
                                const f = e.target.files?.[0];
                                if (!f) return;
                                setBusy(`${doc.form_code} yükleniyor…`);
                                try {
                                  await uploadStudyRawForm(study.id, doc.form_code, f);
                                  setNotice(`${doc.label} yüklendi.`);
                                  await loadAll();
                                } catch (err) {
                                  setError(extractError(err, 'Destek belgesi yüklenemedi.'));
                                } finally {
                                  setBusy('');
                                  e.target.value = '';
                                }
                              }}
                            />
                          </label>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}


              {canRecordCustomerApproval && (
              <form onSubmit={handleRecordCustomerApproval} className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-semibold text-[#101828]">Müşteri / Sponsor Taslak Onayı</h4>
                  {overview.latest_draft_approval && (
                    <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${overview.customer_approval_valid ? STATUS_STYLE.Doğrulandı : STATUS_STYLE.Gecikti}`}>
                      {overview.customer_approval_valid
                        ? `Taslak v${overview.latest_draft_approval.draft_version} Onaylı (${overview.latest_draft_approval.customer_approver_name})`
                        : 'Önceki onay veri değişikliği nedeniyle geçersiz'}
                    </span>
                  )}
                </div>
                {canManageReport ? (
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                    <input
                      type="text"
                      required
                      placeholder="Müşteri Onaylayan Adı"
                      value={custApprover}
                      onChange={(e) => setCustApprover(e.target.value)}
                      className="rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs"
                    />
                    <input
                      type="text"
                      required
                      placeholder="Onay Referansı (E-posta / Belge No)"
                      value={custRef}
                      onChange={(e) => setCustRef(e.target.value)}
                      className="rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs"
                    />
                    <button
                      type="submit"
                      disabled={!overview.internal_verification_ready || Boolean(busy)}
                      className="rounded-lg bg-[#101828] px-3 py-2 text-xs font-semibold text-white hover:bg-[#1D2939] disabled:opacity-40"
                    >
                      Müşteri Taslak Onayını Kaydet
                    </button>
                  </div>
                ) : (
                  <p className="text-xs text-[#667085]">
                    Bu ekran salt okunur olarak görüntülenmektedir; müşteri taslak onayı ve rapor serbest bırakma işlemleri yetkili Çalışma Yöneticisi veya Tesis Yöneticisi tarafından yapılır.
                  </p>
                )}
              </form>
              )}
            </div>
          )}
        </div>
      </div>


      {sharedModalForm && (
        <div className="fixed inset-0 z-60 flex items-center justify-center bg-[#101828]/50 p-4">
          <form onSubmit={handleLinkShared} className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-3">
            <h4 className="text-sm font-semibold text-[#101828]">
              {sharedModalForm.short_name} — Doğrulanmış Ortak Kaynak Bağla
            </h4>
            <p className="text-xs text-[#475467]">
              Hâlihazırda doğrulanmış ortak {sharedModalForm.shared_scope === 'ROOM' ? 'oda sıcaklık/nem' : 'hayvan kabul'} kaydının referans kodunu bağlayın; aynı kayıt bu çalışma için yeniden yazılmaz.
            </p>
            <input
              type="text"
              required
              placeholder="Örn: RABBIT_ROOM-2026-11 veya KABUL-2026-014"
              value={sharedRef}
              onChange={(e) => setSharedRef(e.target.value)}
              className="w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setSharedModalForm(null)} className="rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs font-medium">
                Vazgeç
              </button>
              <button type="submit" className="rounded-lg bg-[#7F56D9] px-3.5 py-1.5 text-xs font-semibold text-white">
                Bağla
              </button>
            </div>
          </form>
        </div>
      )}


      {confirmCloseOpen && (
        <div
          data-testid="unsaved-exit-confirm-modal"
          className="fixed inset-0 z-70 flex items-center justify-center bg-[#101828]/55 p-4"
        >
          <div className="w-full max-w-sm rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4">
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#FFFAEB] text-[#B54708] border border-[#FEDF89]">
                <AlertTriangle className="h-4 w-4" />
              </div>
              <div>
                <h4 className="text-sm font-semibold text-[#101828]">Kaydedilmemiş veriler var</h4>
                <p className="mt-1 text-xs text-[#475467]">
                  Kaydetmediğiniz değişiklikler kaybolacak. Çıkmak istediğinizden emin misiniz?
                </p>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmCloseOpen(false)}
                className="rounded-lg border border-[#D0D5DD] bg-white px-3.5 py-2 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB]"
              >
                Vazgeç
              </button>
              <button
                type="button"
                data-testid="confirm-discard-exit-btn"
                onClick={() => {
                  setConfirmCloseOpen(false);
                  setEntrySheetDirty(false);
                  onClose();
                }}
                className="rounded-lg bg-[#D92D20] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#B42318]"
              >
                Kaydetmeden Çık
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
