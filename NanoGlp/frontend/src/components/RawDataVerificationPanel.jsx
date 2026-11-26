import React, { useCallback, useEffect, useState } from 'react';
import {
  CheckCircle2,
  AlertTriangle,
  FileUp,
  Eye,
  RotateCcw,
  ShieldCheck,
  Clock,
  FileCheck2,
  XCircle,
  Edit3,
  History,
  RefreshCw,
  FileText,
  Lock,
} from 'lucide-react';
import {
  getRawVerificationWorkspace,
  createManualRawEntry,
  correctManualRawEntry,
  uploadRawScanBatch,
  getRawScanPageImage,
  submitRawFieldReview,
  getRawReportTraceability,
  approveFinalReportRawData,
  extractError,
} from '../services/api';
import { useAuth } from '../state/AuthContext';

const COMP_STATUS_META = {
  VERIFIED_BY_REVIEWER: {
    label: 'İnceleyen doğruladı',
    dot: 'bg-[#12B76A]',
    cls: 'bg-[#ECFDF3] text-[#027A48] border-[#ABEFC6] dark:bg-[#053321] dark:text-[#75E0A7] dark:border-[#085D3A]',
  },
  MATCHED: {
    label: 'Eşleşti (İnceleme Bekler)',
    dot: 'bg-[#2E90FA]',
    cls: 'bg-[#EFF8FF] text-[#175CD3] border-[#B2DDFF] dark:bg-[#102A56] dark:text-[#84CAFF] dark:border-[#1849A9]',
  },
  MISMATCHED: {
    label: 'Uyuşmadı',
    dot: 'bg-[#F04438]',
    cls: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA] dark:bg-[#55160C] dark:text-[#FDA29B] dark:border-[#912018]',
  },
  UNREADABLE: {
    label: 'Okunamadı / Düşük Güven',
    dot: 'bg-[#F79009]',
    cls: 'bg-[#FFFAEB] text-[#B54708] border-[#FEDF89] dark:bg-[#4E1D09] dark:text-[#FEC84B] dark:border-[#93370D]',
  },
  OCR_ERROR: {
    label: 'OCR Hatası',
    dot: 'bg-[#F04438]',
    cls: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA] dark:bg-[#55160C] dark:text-[#FDA29B] dark:border-[#912018]',
  },
  MANUAL_MISSING: {
    label: 'Manuel Giriş Eksik',
    dot: 'bg-[#F79009]',
    cls: 'bg-[#FFFAEB] text-[#B54708] border-[#FEDF89] dark:bg-[#4E1D09] dark:text-[#FEC84B] dark:border-[#93370D]',
  },
  SCAN_MISSING: {
    label: 'Tarama Eksik',
    dot: 'bg-[#667085]',
    cls: 'bg-[#F9FAFB] text-[#344054] border-[#EAECF0] dark:bg-[#161B26] dark:text-[#CECFD2] dark:border-[#333741]',
  },
  BOTH_MISSING: {
    label: 'Eksik Kayıt (İki Tarafta Yok)',
    dot: 'bg-[#F04438]',
    cls: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA] dark:bg-[#55160C] dark:text-[#FDA29B] dark:border-[#912018]',
  },
  SOURCE_UNMATCHED: {
    label: 'Kaynak Eşleştirilemedi',
    dot: 'bg-[#F04438]',
    cls: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA] dark:bg-[#55160C] dark:text-[#FDA29B] dark:border-[#912018]',
  },
};

const VERIF_STATUS_LABEL = {
  VERIFIED_BY_REVIEWER: 'Doğrulandı',
  PENDING_SCAN: 'Tarama Bekleniyor',
  PENDING_REVIEW: 'İkinci Kişi Bekler',
  RETURNED_TO_OPERATOR: 'Operatöre İade Edildi',
  RESCAN_REQUESTED: 'Yeniden Tarama İstendi',
  PAPER_CORRECTION_REQUIRED: 'Kâğıt Düzeltme Süreci',
  STALE_REQUIRES_REVIEW: 'Sürüm Değişti — Yeniden İncele',
  MISSING_DATA: 'Eksik Veri',
};

function StatusPill({ statusKey }) {
  const meta = COMP_STATUS_META[statusKey] || COMP_STATUS_META.SCAN_MISSING;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${meta.cls}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} />
      {meta.label}
    </span>
  );
}

export default function RawDataVerificationPanel({ study, formCode = 'FM084' }) {
  const { user } = useAuth();
  const [workspace, setWorkspace] = useState(null);
  const [traceability, setTraceability] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pdfFile, setPdfFile] = useState(null);


  const [previewInfo, setPreviewInfo] = useState(null);


  const [manualModalRow, setManualModalRow] = useState(null);
  const [manualValue, setManualValue] = useState('');
  const [manualObservedDate, setManualObservedDate] = useState('');
  const [manualReason, setManualReason] = useState('');

  const [reviewModalRow, setReviewModalRow] = useState(null);
  const [reviewDecision, setReviewDecision] = useState('VERIFY');
  const [reviewReason, setReviewReason] = useState('');

  const [historyRow, setHistoryRow] = useState(null);
  const [showTraceability, setShowTraceability] = useState(false);

  const loadWorkspace = useCallback(async () => {
    if (!study?.id) return;
    setLoading(true);
    setError('');
    try {
      const [wsRes, trRes] = await Promise.all([
        getRawVerificationWorkspace(study.id, { form_code: formCode }),
        getRawReportTraceability(study.id, { form_code: formCode }),
      ]);
      setWorkspace(wsRes.data);
      setTraceability(trRes.data);
    } catch (err) {
      setError(extractError(err, 'Karşılaştırma verileri alınamadı.'));
    } finally {
      setLoading(false);
    }
  }, [study?.id, formCode]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  useEffect(() => {
    return () => {
      if (previewInfo?.imgUrl) URL.revokeObjectURL(previewInfo.imgUrl);
    };
  }, [previewInfo?.imgUrl]);

  const openPagePreview = async (batchId, pageNo, pageKey) => {
    if (!batchId || !pageNo) return;
    if (previewInfo?.imgUrl) URL.revokeObjectURL(previewInfo.imgUrl);
    setPreviewInfo({ batchId, pageNo, pageKey, imgUrl: '', loading: true, error: '' });
    try {
      const res = await getRawScanPageImage(study.id, batchId, pageNo);
      const url = URL.createObjectURL(new Blob([res.data], { type: 'image/png' }));
      setPreviewInfo({ batchId, pageNo, pageKey, imgUrl: url, loading: false, error: '' });
    } catch (err) {
      setPreviewInfo({
        batchId,
        pageNo,
        pageKey,
        imgUrl: '',
        loading: false,
        error: extractError(err, 'PDF sayfası önizlenemedi.'),
      });
    }
  };

  const handleUploadScan = async (e) => {
    e.preventDefault();
    if (!pdfFile || busy) return;
    setBusy('Çok sayfalı PDF yükleniyor ve sayfalar kimlikle eşleştiriliyor…');
    setError('');
    setNotice('');
    try {
      const { data } = await uploadRawScanBatch(study.id, pdfFile, formCode);
      setWorkspace(data.workspace);
      const trRes = await getRawReportTraceability(study.id, { form_code: formCode });
      setTraceability(trRes.data);
      setPdfFile(null);
      setNotice(
        data.idempotent_replay
          ? `Aynı PDF (SHA-256) daha önce Sürüm ${data.scan_version} olarak yüklendi; yinelenen kayıt oluşturulmadı.`
          : `PDF Sürüm ${data.scan_version} (${data.page_count} sayfa) yüklendi ve karşılaştırma güncellendi.`
      );
    } catch (err) {
      setError(extractError(err, 'PDF tarama yüklenemedi.'));
    } finally {
      setBusy('');
    }
  };

  const openManualModal = (row) => {
    setManualModalRow(row);
    setManualValue(row.manual_entry?.value || '');
    setManualObservedDate(row.manual_entry?.observed_date || row.expected_date || workspace?.as_of_date || '');
    setManualReason('');
    setError('');
  };

  const handleSaveManual = async (e) => {
    e.preventDefault();
    if (!manualModalRow || busy) return;
    setBusy('Manuel kayıt kaydediliyor…');
    setError('');
    setNotice('');
    try {
      const existing = manualModalRow.manual_entry;
      let res;
      if (existing) {
        res = await correctManualRawEntry(study.id, existing.id, {
          expected_version: existing.current_version,
          new_value: manualValue,
          new_unit: manualModalRow.unit,
          reason: manualReason,
          observed_date: manualObservedDate || null,
          source_scan_batch_id: manualModalRow.ocr_reading?.scan_batch_id || null,
          source_pdf_page: manualModalRow.ocr_reading?.pdf_page_number || null,
        });
        setNotice(`${manualModalRow.page_key} / ${manualModalRow.row_key} v${res.data.current_version} olarak düzeltildi; yeniden inceleme bekleniyor.`);
      } else {
        res = await createManualRawEntry(study.id, {
          form_code: formCode,
          page_key: manualModalRow.page_key,
          row_key: manualModalRow.row_key,
          field_key: manualModalRow.field_key,
          raw_value: manualValue,
          unit: manualModalRow.unit,
          step_id: manualModalRow.step_id || null,
          observed_date: manualObservedDate || null,
          expected_date: manualModalRow.expected_date || null,
        });
        setNotice(`${manualModalRow.page_key} / ${manualModalRow.row_key} manuel kaydı (v1) oluşturuldu.`);
      }
      setWorkspace(res.data.workspace);
      const trRes = await getRawReportTraceability(study.id, { form_code: formCode });
      setTraceability(trRes.data);
      setManualModalRow(null);
    } catch (err) {
      setError(extractError(err, 'Manuel giriş kaydedilemedi.'));
    } finally {
      setBusy('');
    }
  };

  const openReviewModal = (row, defaultDecision = 'VERIFY') => {
    setReviewModalRow(row);
    setReviewDecision(defaultDecision);
    setReviewReason('');
    setError('');
    if (row.ocr_reading?.scan_batch_id && row.ocr_reading?.pdf_page_number) {
      openPagePreview(row.ocr_reading.scan_batch_id, row.ocr_reading.pdf_page_number, row.page_key);
    }
  };

  const handleSubmitReview = async (e) => {
    e.preventDefault();
    if (!reviewModalRow || busy) return;
    setBusy('İnceleme kararı kaydediliyor…');
    setError('');
    setNotice('');
    try {
      const { data } = await submitRawFieldReview(study.id, {
        form_code: formCode,
        page_key: reviewModalRow.page_key,
        row_key: reviewModalRow.row_key,
        field_key: reviewModalRow.field_key,
        decision: reviewDecision,
        reason: reviewReason,
      });
      setWorkspace(data.workspace);
      const trRes = await getRawReportTraceability(study.id, { form_code: formCode });
      setTraceability(trRes.data);
      setReviewModalRow(null);
      setNotice(`İnceleme kararı (${reviewDecision}) denetim izine kaydedildi.`);
    } catch (err) {
      setError(extractError(err, 'İnceleme kararı kaydedilemedi.'));
    } finally {
      setBusy('');
    }
  };

  const handleApproveFinalReport = async () => {
    if (busy) return;
    setBusy('Nihai rapor onay kapısı kontrol ediliyor…');
    setError('');
    setNotice('');
    try {
      const { data } = await approveFinalReportRawData(study.id, {
        form_code: formCode,
        reason: 'Tüm FM.084 manuel kayıtları taranmış kaynakla ikinci kişi tarafından doğrulandı.',
      });
      setNotice(`Nihai rapor onayı verildi (#${data.approval_id} — ${data.approved_by_name}).`);
      await loadWorkspace();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      if (detail && typeof detail === 'object' && Array.isArray(detail.blocking_reasons)) {
        setError(`${detail.message} (${detail.blocking_reasons.length} engel: ${detail.blocking_reasons.slice(0, 3).join(' | ')})`);
      } else {
        setError(extractError(err, 'Nihai rapor onayı engellendi.'));
      }
    } finally {
      setBusy('');
    }
  };

  if (loading && !workspace) {
    return (
      <div className="rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#0C111D] p-8 text-center text-sm text-[#667085]">
        Manuel veri & tarama karşılaştırma çalışma alanı yükleniyor…
      </div>
    );
  }

  const counts = workspace?.counts || {};
  const rows = workspace?.rows || [];
  const unmatchedPages = workspace?.unmatched_pages || [];
  const scanBatches = workspace?.scan_batches || [];

  return (
    <div className="space-y-4 font-['Inter',sans-serif]">

      <div className="rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#0C111D] p-4 shadow-xs space-y-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-semibold text-[#101828] dark:text-[#F5F5F6]">
                {workspace?.form_template?.title || 'FM.084 — Manuel Veri & Tarama Karşılaştırma'}
              </h3>
              <span className="rounded-full border border-[#D6BBFB] bg-[#F9F5FF] px-2.5 py-0.5 text-[11px] font-medium text-[#6941C6] dark:border-[#53389E] dark:bg-[#2C1C5F] dark:text-[#D6BBFB]">
                Bölüm {workspace?.form_template?.report_section || '22.4'}
              </span>
            </div>
            <p className="mt-1 text-xs text-[#475467] dark:text-[#94969C]">
              İlk kayıt kontrollü kâğıt formdur · Manuel giriş rapor kaynağıdır · OCR yalnızca karşılaştırma girdisidir (manuel alanı asla otomatik değiştirmez).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setShowTraceability((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] px-3 py-1.5 text-xs font-semibold text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB]"
            >
              <FileText className="h-3.5 w-3.5" />
              Rapor İzlenebilirliği
            </button>
            <button
              type="button"
              onClick={handleApproveFinalReport}
              disabled={Boolean(busy)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                workspace?.can_approve_final_report
                  ? 'bg-[#7F56D9] text-white hover:bg-[#6941C6]'
                  : 'border border-[#FECDCA] bg-[#FEF3F2] text-[#B42318] hover:bg-[#FEE4E2]'
              }`}
            >
              {workspace?.can_approve_final_report ? <ShieldCheck className="h-3.5 w-3.5" /> : <Lock className="h-3.5 w-3.5" />}
              Nihai Raporu Onayla
            </button>
            <button
              type="button"
              onClick={loadWorkspace}
              className="inline-flex items-center gap-1 rounded-lg border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] px-2.5 py-1.5 text-xs font-medium text-[#344054] dark:text-[#CECFD2]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>


        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-2.5">
          <div className="rounded-lg border border-[#EAECF0] dark:border-[#1F242F] bg-[#F9FAFB] dark:bg-[#161B26] px-3 py-2">
            <div className="text-[11px] text-[#667085]">Doğrulanan</div>
            <div className="text-base font-semibold text-[#027A48] dark:text-[#75E0A7]">
              {counts.verified || 0} / {counts.total || 0}
            </div>
          </div>
          <div className="rounded-lg border border-[#EAECF0] dark:border-[#1F242F] bg-[#F9FAFB] dark:bg-[#161B26] px-3 py-2">
            <div className="text-[11px] text-[#667085]">Eşleşti (Onay Bekler)</div>
            <div className="text-base font-semibold text-[#175CD3] dark:text-[#84CAFF]">{counts.matched_unverified || 0}</div>
          </div>
          <div className="rounded-lg border border-[#EAECF0] dark:border-[#1F242F] bg-[#F9FAFB] dark:bg-[#161B26] px-3 py-2">
            <div className="text-[11px] text-[#667085]">Uyuşmazlık</div>
            <div className="text-base font-semibold text-[#B42318] dark:text-[#FDA29B]">{counts.mismatched || 0}</div>
          </div>
          <div className="rounded-lg border border-[#EAECF0] dark:border-[#1F242F] bg-[#F9FAFB] dark:bg-[#161B26] px-3 py-2">
            <div className="text-[11px] text-[#667085]">Tarama / Kaynak Eksik</div>
            <div className="text-base font-semibold text-[#344054] dark:text-[#CECFD2]">
              {(counts.scan_missing || 0) + (counts.source_unmatched || 0) + (counts.unreadable || 0)}
            </div>
          </div>
          <div className="rounded-lg border border-[#EAECF0] dark:border-[#1F242F] bg-[#F9FAFB] dark:bg-[#161B26] px-3 py-2">
            <div className="text-[11px] text-[#667085]">Eksik (İki Tarafta Yok)</div>
            <div className="text-base font-semibold text-[#B54708] dark:text-[#FEC84B]">{counts.both_missing || 0}</div>
          </div>
          <div className="rounded-lg border border-[#EAECF0] dark:border-[#1F242F] bg-[#F9FAFB] dark:bg-[#161B26] px-3 py-2">
            <div className="text-[11px] text-[#667085]">Geciken / Geç Giriş</div>
            <div className="text-base font-semibold text-[#B54708] dark:text-[#FEC84B]">
              {counts.overdue || 0} / {counts.late_entries || 0}
            </div>
          </div>
        </div>


        <form onSubmit={handleUploadScan} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-dashed border-[#D0D5DD] dark:border-[#333741] bg-[#F9FAFB] dark:bg-[#161B26] px-3.5 py-2.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <FileUp className="h-4 w-4 text-[#7F56D9]" />
            <span className="text-xs font-medium text-[#344054] dark:text-[#CECFD2]">
              Çok Sayfalı Taranmış PDF Yükle (Manuel girişten bağımsız, SHA-256 sürümlü):
            </span>
            <input
              type="file"
              accept=".pdf,application/pdf"
              onChange={(e) => setPdfFile(e.target.files?.[0] || null)}
              className="text-xs text-[#475467] file:mr-2 file:rounded-md file:border file:border-[#D0D5DD] file:bg-white file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-[#344054]"
            />
          </div>
          <div className="flex items-center gap-2">
            {scanBatches.length > 0 && (
              <span className="text-[11px] text-[#667085]">
                Aktif Tarama: <strong>Sürüm {scanBatches[0].scan_version}</strong> ({scanBatches[0].filename})
              </span>
            )}
            <button
              type="submit"
              disabled={!pdfFile || Boolean(busy)}
              className="rounded-lg bg-[#7F56D9] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-50"
            >
              PDF Yükle & Karşılaştır
            </button>
          </div>
        </form>
      </div>

      {busy && (
        <div className="rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] px-3.5 py-2 text-xs font-medium text-[#6941C6]">
          {busy}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2.5 text-xs font-medium text-[#B42318]">
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] px-3.5 py-2.5 text-xs font-medium text-[#027A48]">
          {notice}
        </div>
      )}


      {unmatchedPages.length > 0 && (
        <div className="rounded-xl border border-[#FECDCA] bg-[#FEF3F2] p-3.5 space-y-1.5">
          <div className="flex items-center gap-2 text-xs font-semibold text-[#B42318]">
            <AlertTriangle className="h-4 w-4" />
            <span>İnceleme Gerektiren Tarama Sayfaları ({unmatchedPages.length}) — Konuma göre otomatik eşleştirme yapılmaz</span>
          </div>
          <ul className="space-y-1 text-xs text-[#912018]">
            {unmatchedPages.map((pg) => (
              <li key={pg.page_id} className="flex flex-wrap items-center justify-between gap-2">
                <span>
                  <strong>PDF s.{pg.pdf_page_number}</strong> [{pg.match_status}] — {pg.match_detail}
                </span>
                {workspace?.latest_scan_batch_id && (
                  <button
                    type="button"
                    onClick={() => openPagePreview(workspace.latest_scan_batch_id, pg.pdf_page_number, pg.detected_page_key || `s.${pg.pdf_page_number}`)}
                    className="inline-flex items-center gap-1 rounded border border-[#FDA29B] bg-white px-2 py-0.5 text-[11px] font-semibold text-[#B42318]"
                  >
                    <Eye className="h-3 w-3" /> Sayfayı Aç
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}


      {showTraceability && traceability && (
        <div className="rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#0C111D] p-4 space-y-2.5">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-[#475467]">
              Rapor Alanı → Doğrulanan Manuel Giriş Sürümü → Taranmış Form / Sayfa İzlenebilirliği
            </h4>
            <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${traceability.can_approve_final_report ? 'bg-[#ECFDF3] text-[#027A48]' : 'bg-[#FFFAEB] text-[#B54708]'}`}>
              {traceability.can_approve_final_report ? 'Nihai Onaya Hazır' : 'Erken Önizleme (Eksik/Doğrulanmamış Alanlar Var)'}
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                <tr>
                  <th className="py-1.5 pr-3">Rapor Alanı</th>
                  <th className="py-1.5 pr-3">Rapor Değeri</th>
                  <th className="py-1.5 pr-3">Doğrulanan Manuel Sürüm</th>
                  <th className="py-1.5 pr-3">Doğrulayan</th>
                  <th className="py-1.5">Tarama Kaynağı</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EAECF0]">
                {traceability.fields.map((tf) => (
                  <tr key={tf.report_field}>
                    <td className="py-1.5 pr-3 font-mono text-[11px]">{tf.report_field}</td>
                    <td className="py-1.5 pr-3 font-semibold">{tf.report_value}</td>
                    <td className="py-1.5 pr-3 font-mono text-[11px]">
                      {tf.manual_entry_id ? `Kayıt #${tf.manual_entry_id} · v${tf.manual_version} (id=${tf.manual_entry_version_id})` : '—'}
                    </td>
                    <td className="py-1.5 pr-3">{tf.verified_by || 'Doğrulanmadı'}</td>
                    <td className="py-1.5 font-mono text-[11px]">
                      {tf.scan_batch_id ? `Tarama v${tf.scan_version} · PDF s.${tf.pdf_page_number || '?'}` : 'Tarama yok'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}


      <div className={`grid gap-4 ${previewInfo ? 'lg:grid-cols-12' : 'grid-cols-1'}`}>
        <div className={`${previewInfo ? 'lg:col-span-8' : ''} rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#0C111D] overflow-hidden`}>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[#EAECF0] dark:border-[#1F242F] bg-[#F9FAFB] dark:bg-[#161B26] text-[11px] font-medium text-[#475467] dark:text-[#94969C]">
                <tr>
                  <th className="px-3.5 py-2.5">Form / Sayfa / Satır</th>
                  <th className="px-3.5 py-2.5">Manuel Değer & Sürüm</th>
                  <th className="px-3.5 py-2.5">OCR Çıktısı</th>
                  <th className="px-3.5 py-2.5">Karşılaştırma & Doğrulama</th>
                  <th className="px-3.5 py-2.5 text-right">İşlemler</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#EAECF0] dark:divide-[#1F242F]">
                {rows.map((row) => {
                  const me = row.manual_entry;
                  const ocr = row.ocr_reading;
                  const isSelfEntry = me && user?.id && Number(me.entered_by_id) === Number(user.id);
                  return (
                    <tr key={`${row.page_key}-${row.row_key}-${row.field_key}`} className="hover:bg-[#F9FAFB] dark:hover:bg-[#161B26]/60">
                      <td className="px-3.5 py-3 align-top">
                        <div className="font-semibold text-[#101828] dark:text-[#F5F5F6]">
                          {row.page_key} · {row.row_label}
                        </div>
                        <div className="text-[11px] text-[#667085]">
                          {row.field_label} ({row.unit || '—'}) · Gün {row.day}
                        </div>
                        {row.expected_date && (
                          <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-[#667085]">
                            <span>Beklenen: {row.expected_date}</span>
                            {row.overdue && (
                              <span className="inline-flex items-center gap-1 rounded-full border border-[#FEDF89] bg-[#FFFAEB] px-1.5 py-0.5 text-[10px] font-semibold text-[#B54708]">
                                <Clock className="h-2.5 w-2.5" /> {row.overdue_days} gün gecikmiş
                              </span>
                            )}
                          </div>
                        )}
                      </td>

                      <td className="px-3.5 py-3 align-top">
                        {me ? (
                          <div className="space-y-0.5">
                            <div className="flex items-center gap-1.5">
                              <span className="font-mono text-sm font-semibold text-[#101828] dark:text-[#F5F5F6]">
                                {me.value} {me.unit || ''}
                              </span>
                              <span className="rounded bg-[#F2F4F7] dark:bg-[#1F242F] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#344054] dark:text-[#CECFD2]">
                                v{me.current_version}
                              </span>
                            </div>
                            <div className="text-[11px] text-[#667085]">
                              {me.entered_by_name} · Ölçüm: {me.observed_date || '—'} · Kayıt: {me.facility_recorded_date || '—'}
                            </div>
                            {me.is_late && (
                              <span className="inline-flex items-center gap-1 rounded-full border border-[#FEDF89] bg-[#FFFAEB] px-2 py-0.5 text-[10px] font-semibold text-[#B54708]">
                                <Clock className="h-2.5 w-2.5" /> Geç Giriş (+{me.delay_days} gün)
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="text-xs italic text-[#98A2B3]">Henüz girilmedi</span>
                        )}
                      </td>

                      <td className="px-3.5 py-3 align-top">
                        {ocr && (ocr.ocr_value || ocr.pdf_page_number) ? (
                          <div className="space-y-1">
                            <div className="font-mono text-sm font-medium text-[#344054] dark:text-[#CECFD2]">
                              {ocr.ocr_value ? `${ocr.ocr_value} ${ocr.ocr_unit || ''}` : '—'}
                            </div>
                            <div className="text-[11px] text-[#667085]">
                              {ocr.confidence != null ? `Güven: %${Math.round(ocr.confidence * 100)}` : ocr.ocr_state || '—'}
                            </div>
                            {ocr.scan_batch_id && ocr.pdf_page_number && (
                              <button
                                type="button"
                                onClick={() => openPagePreview(ocr.scan_batch_id, ocr.pdf_page_number, row.page_key)}
                                className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#6941C6] hover:underline"
                              >
                                <Eye className="h-3 w-3" /> PDF s.{ocr.pdf_page_number}
                              </button>
                            )}
                          </div>
                        ) : (
                          <span className="text-xs italic text-[#98A2B3]">Tarama yok</span>
                        )}
                      </td>

                      <td className="px-3.5 py-3 align-top space-y-1">
                        <div>
                          <StatusPill statusKey={row.display_status} />
                        </div>
                        <div className="text-[11px] text-[#475467] dark:text-[#94969C]">
                          İnceleme: <strong>{VERIF_STATUS_LABEL[row.verification_status] || row.verification_status}</strong>
                        </div>
                        {row.active_verification && (
                          <div className="text-[10px] text-[#667085]">
                            {row.active_verification.reviewer_name}: “{row.active_verification.reason}”
                          </div>
                        )}
                        {!row.active_verification && row.last_invalidation_reason && (
                          <div className="text-[10px] font-medium text-[#B54708]">
                            Geçersiz kılındı: {row.last_invalidation_reason}
                          </div>
                        )}
                      </td>

                      <td className="px-3.5 py-3 align-top text-right">
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => openManualModal(row)}
                            className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] px-2 py-1 text-[11px] font-semibold text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB]"
                          >
                            <Edit3 className="h-3 w-3" />
                            {me ? 'Düzelt' : 'Manuel Gir'}
                          </button>
                          <button
                            type="button"
                            onClick={() => openReviewModal(row, isSelfEntry ? 'RETURN_TO_OPERATOR' : 'VERIFY')}
                            className="inline-flex items-center gap-1 rounded-md bg-[#7F56D9] px-2 py-1 text-[11px] font-semibold text-white hover:bg-[#6941C6]"
                            title={isSelfEntry ? 'Kendi girdiğiniz kaydı doğrulayamazsınız; iade/yeniden tarama seçebilirsiniz' : 'İkinci kişi inceleme kararı'}
                          >
                            <CheckCircle2 className="h-3 w-3" />
                            İncele
                          </button>
                          {((me?.versions?.length || 0) > 0 || (row.verification_history?.length || 0) > 0) && (
                            <button
                              type="button"
                              onClick={() => setHistoryRow(row)}
                              className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] px-2 py-1 text-[11px] font-medium text-[#475467]"
                              title="Sürüm ve doğrulama geçmişi"
                            >
                              <History className="h-3 w-3" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>


        {previewInfo && (
          <div className="lg:col-span-4 rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#0C111D] p-3 flex flex-col gap-2">
            <div className="flex items-center justify-between border-b border-[#EAECF0] pb-2">
              <div className="text-xs font-semibold text-[#101828] dark:text-[#F5F5F6]">
                Kaynak Tarama — {previewInfo.pageKey} (PDF s.{previewInfo.pageNo})
              </div>
              <button
                type="button"
                onClick={() => setPreviewInfo(null)}
                className="text-xs text-[#667085] hover:text-[#101828]"
              >
                Kapat
              </button>
            </div>
            {previewInfo.loading && <div className="p-6 text-center text-xs text-[#667085]">Sayfa yükleniyor…</div>}
            {previewInfo.error && <div className="p-4 text-xs text-[#B42318]">{previewInfo.error}</div>}
            {previewInfo.imgUrl && (
              <img
                src={previewInfo.imgUrl}
                alt={`PDF Sayfa ${previewInfo.pageNo}`}
                className="w-full rounded-lg border border-[#EAECF0] object-contain"
              />
            )}
          </div>
        )}
      </div>


      {manualModalRow && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/50 p-4">
          <form
            onSubmit={handleSaveManual}
            className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4"
          >
            <div>
              <h4 className="text-sm font-semibold text-[#101828]">
                {manualModalRow.manual_entry ? 'Gerekçeli Manuel Veri Düzeltmesi' : 'Manuel Ham Veri Girişi'}
              </h4>
              <p className="text-xs text-[#475467] mt-0.5">
                {manualModalRow.page_key} · {manualModalRow.row_label} · {manualModalRow.field_label}
                {manualModalRow.manual_entry && ` (Mevcut: v${manualModalRow.manual_entry.current_version} = ${manualModalRow.manual_entry.value})`}
              </p>
            </div>
            <div className="space-y-3">
              <label className="block text-xs font-medium text-[#344054]">
                Değer ({manualModalRow.unit || 'birimsiz'})
                <input
                  type="text"
                  required
                  value={manualValue}
                  onChange={(e) => setManualValue(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-sm font-mono focus:border-[#7F56D9] focus:outline-none"
                />
              </label>
              <label className="block text-xs font-medium text-[#344054]">
                Ölçüm / Gözlem Tarihi (Kâğıt Form Tarihi)
                <input
                  type="date"
                  value={manualObservedDate}
                  onChange={(e) => setManualObservedDate(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-sm focus:border-[#7F56D9] focus:outline-none"
                />
              </label>
              {manualModalRow.manual_entry && (
                <label className="block text-xs font-medium text-[#344054]">
                  Düzeltme Gerekçesi (Zorunlu — GLP Denetim İzi)
                  <textarea
                    required
                    minLength={3}
                    rows={2}
                    value={manualReason}
                    onChange={(e) => setManualReason(e.target.value)}
                    placeholder="Örn: Kâğıt formdaki 7 g değerine göre aktarım hatası düzeltildi."
                    className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs focus:border-[#7F56D9] focus:outline-none"
                  />
                </label>
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setManualModalRow(null)}
                className="rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs font-semibold text-[#344054]"
              >
                Vazgeç
              </button>
              <button
                type="submit"
                disabled={Boolean(busy)}
                className="rounded-lg bg-[#7F56D9] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#6941C6]"
              >
                Kaydet
              </button>
            </div>
          </form>
        </div>
      )}


      {reviewModalRow && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/50 p-4">
          <form
            onSubmit={handleSubmitReview}
            className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4"
          >
            <div>
              <h4 className="text-sm font-semibold text-[#101828]">İkinci Kişi İnceleme & Doğrulama</h4>
              <p className="text-xs text-[#475467] mt-0.5">
                {reviewModalRow.page_key} · {reviewModalRow.row_label} · Manuel:{' '}
                <strong>{reviewModalRow.manual_entry?.value ?? '—'}</strong> · OCR:{' '}
                <strong>{reviewModalRow.ocr_reading?.ocr_value ?? '—'}</strong>
              </p>
            </div>
            <div className="space-y-3">
              <label className="block text-xs font-medium text-[#344054]">
                Karar
                <select
                  value={reviewDecision}
                  onChange={(e) => setReviewDecision(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs font-medium focus:border-[#7F56D9] focus:outline-none"
                >
                  <option value="VERIFY">Kâğıt Taramadan Doğrula (VERIFY)</option>
                  <option value="RETURN_TO_OPERATOR">Operatöre İade Et (Düzeltme Gerekli)</option>
                  <option value="REQUEST_RESCAN">Yeniden Tarama İste (Okunaksız)</option>
                  <option value="PAPER_CORRECTION_REQUIRED">Kâğıt Kayıt Belirsiz — Laboratuvar Düzeltme Süreci</option>
                </select>
              </label>
              <label className="block text-xs font-medium text-[#344054]">
                İnceleme Gerekçesi (Zorunlu)
                <textarea
                  required
                  minLength={3}
                  rows={3}
                  value={reviewReason}
                  onChange={(e) => setReviewReason(e.target.value)}
                  placeholder="Örn: Kâğıt kaynak görüntüde değer 7 olarak teyit edildi; OCR 4 olarak hatalı okudu."
                  className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs focus:border-[#7F56D9] focus:outline-none"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setReviewModalRow(null)}
                className="rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs font-semibold text-[#344054]"
              >
                Vazgeç
              </button>
              <button
                type="submit"
                disabled={Boolean(busy)}
                className="rounded-lg bg-[#7F56D9] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#6941C6]"
              >
                Kararı Kaydet
              </button>
            </div>
          </form>
        </div>
      )}


      {historyRow && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/50 p-4">
          <div className="w-full max-w-2xl rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4 max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-[#101828]">
                Denetim & Sürüm Geçmişi — {historyRow.page_key} / {historyRow.row_label}
              </h4>
              <button type="button" onClick={() => setHistoryRow(null)} className="text-xs font-semibold text-[#667085]">
                Kapat
              </button>
            </div>
            <div>
              <h5 className="text-xs font-semibold text-[#344054] mb-1.5">Manuel Giriş Sürümleri</h5>
              <div className="space-y-1.5">
                {(historyRow.manual_entry?.versions || []).map((v) => (
                  <div key={v.id} className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-2.5 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">
                        v{v.version}: {v.previous_value ? `${v.previous_value} → ` : ''}{v.value} {v.unit || ''}
                      </span>
                      <span className="text-[11px] text-[#667085]">{v.entered_by_name} ({v.entered_by_role})</span>
                    </div>
                    <div className="text-[11px] text-[#475467] mt-0.5">
                      Ölçüm: {v.observed_date} · Dijital Kayıt: {v.facility_recorded_date} {v.is_late ? `(Gecikme: +${v.delay_days} gün)` : '(Aynı gün)'}
                    </div>
                    {v.reason && <div className="text-[11px] text-[#344054] mt-0.5">Gerekçe: {v.reason}</div>}
                  </div>
                ))}
              </div>
            </div>
            <div>
              <h5 className="text-xs font-semibold text-[#344054] mb-1.5">İkinci Kişi İnceleme Kararları</h5>
              <div className="space-y-1.5">
                {(historyRow.verification_history || []).length === 0 ? (
                  <div className="text-xs text-[#667085]">Henüz inceleme kararı yok.</div>
                ) : (
                  historyRow.verification_history.map((vh) => (
                    <div key={vh.id} className={`rounded-lg border p-2.5 text-xs ${vh.is_active ? 'border-[#ABEFC6] bg-[#ECFDF3]/50' : 'border-[#EAECF0] bg-[#F9FAFB]'}`}>
                      <div className="flex items-center justify-between">
                        <span className="font-semibold">
                          {vh.decision} {vh.is_active ? '(Aktif)' : '(Geçmiş / Geçersiz)'}
                        </span>
                        <span className="text-[11px] text-[#667085]">{vh.reviewer_name} ({vh.reviewer_role})</span>
                      </div>
                      <div className="text-[11px] text-[#475467] mt-0.5">
                        Karar Anı: Manuel={vh.manual_value_at_decision ?? '—'}, OCR={vh.ocr_value_at_decision ?? '—'}, Durum={vh.comparison_status_at_decision}, PDF s.{vh.pdf_page_number ?? '—'}
                      </div>
                      <div className="text-[11px] text-[#344054] mt-0.5">Gerekçe: {vh.reason}</div>
                      {vh.invalidated_reason && (
                        <div className="text-[11px] font-medium text-[#B54708] mt-0.5">
                          Geçersiz Kılma: {vh.invalidated_reason}
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
