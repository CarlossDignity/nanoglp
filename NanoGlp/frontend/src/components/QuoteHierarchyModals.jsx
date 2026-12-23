import React, { useEffect, useRef, useState } from 'react';
import { Eye, FileText, Loader2, MinusCircle, Plus, UploadCloud, X } from 'lucide-react';
import * as sampleApi from '../services/api';
import { extractError } from '../services/api';

const DOC_ACCEPT_EXTS = ['pdf', 'png', 'jpg', 'jpeg', 'webp', 'xlsx', 'txt', 'csv'];

const inputCls =
  'w-full border border-slate-300 rounded px-2.5 py-1.5 text-xs bg-white focus:outline-none focus:ring-1 focus:ring-purple-600 disabled:bg-slate-50';

function parseFallbackAnalyses(sample) {
  if (!sample) return [];
  const raw = [];
  if (Array.isArray(sample.test_records) && sample.test_records.length > 0) {
    for (const ch of sample.test_records) {
      const txt = String(ch.requested_test_label || ch.requested_analysis || '').trim();
      if (!txt) continue;
      const [a, m] = txt.includes(' · ') ? txt.split(' · ', 2) : [txt, ''];
      raw.push({ analysis: a.trim(), method: (m || '').trim() });
    }
  } else if (sample.requested_analysis) {
    for (const piece of String(sample.requested_analysis).split(';')) {
      const p = piece.trim();
      if (!p) continue;
      const [a, m] = p.includes(' · ') ? p.split(' · ', 2) : [p, ''];
      raw.push({ analysis: a.trim(), method: (m || '').trim() });
    }
  }
  return raw;
}

function normalizeCatalogItems(catalogOptions = []) {
  const out = [];
  const seen = new Set();
  for (const item of catalogOptions || []) {
    if (!item) continue;
    let analysis = String(item.analysis || item.title || '').trim();
    let method = String(item.method || item.standard || '').trim();
    if (!analysis && item.label) {
      const parts = String(item.label).split(/\s+[—–-]\s+/);
      if (parts.length >= 2) {
        method = method || parts[0].trim();
        analysis = parts.slice(1).join(' — ').trim();
      } else {
        analysis = String(item.label).trim();
      }
    }
    if (!analysis) continue;
    const key = `${analysis.toLowerCase()}|${method.toLowerCase()}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      code: item.code || key,
      analysis,
      method,
      lifecycle_status: item.lifecycle_status || 'NOT_READY',
      readiness_status: item.readiness_status || 'PROTOCOL_NOT_READY',
    });
  }
  return out;
}

export function AddQuoteSampleModal({ open, sourceSample, quoteSummary, catalogOptions = [], canUploadDocs = true, onClose, onCreated }) {
  const [testItemName, setTestItemName] = useState('');
  const [lotNo, setLotNo] = useState('');
  const [manufactureDate, setManufactureDate] = useState('');
  const [expiryDate, setExpiryDate] = useState('');
  const [storageCondition, setStorageCondition] = useState('');
  const [glpType, setGlpType] = useState('GLP');
  const [arrivalDate, setArrivalDate] = useState('');
  const [studyNote, setStudyNote] = useState('');
  const [pool, setPool] = useState([]);
  const [selectedIdx, setSelectedIdx] = useState(new Set());
  const [selectedCatalogCode, setSelectedCatalogCode] = useState('');
  const [selectedCatalogMethod, setSelectedCatalogMethod] = useState('');
  const [draftToken, setDraftToken] = useState(null);
  const [stagedDocs, setStagedDocs] = useState([]);
  const [docBusy, setDocBusy] = useState(false);
  const [docNotice, setDocNotice] = useState(null);
  const [docPreviews, setDocPreviews] = useState({});
  const [previewModal, setPreviewModal] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const previewsRef = useRef({});
  const draftTokenRef = useRef(null);

  const normalizedCatalog = normalizeCatalogItems(catalogOptions);
  const readyCatalog = normalizedCatalog.filter((c) => c.lifecycle_status !== 'NOT_READY');
  const unreadyCatalog = normalizedCatalog.filter((c) => c.lifecycle_status === 'NOT_READY');
  const methodOptions = [...new Set(normalizedCatalog.map((c) => c.method).filter(Boolean))];
  const chosenCatalogItem = normalizedCatalog.find((c) => c.code === selectedCatalogCode) || null;

  const revokeAllPreviews = () => {
    Object.values(previewsRef.current || {}).forEach((entry) => {
      if (entry?.url && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
        try { URL.revokeObjectURL(entry.url); } catch { /* ignore */ }
      }
    });
    previewsRef.current = {};
    setDocPreviews({});
    setPreviewModal(null);
  };

  const cleanupStagedDraft = (discardRemote = true) => {
    const tok = draftTokenRef.current;
    draftTokenRef.current = null;
    setDraftToken(null);
    setStagedDocs([]);
    setDocNotice(null);
    revokeAllPreviews();
    if (discardRemote && tok && typeof sampleApi.discardDraftSampleDocuments === 'function') {
      sampleApi.discardDraftSampleDocuments(tok).catch(() => {});
    }
  };

  useEffect(() => {
    if (!open) return;
    cleanupStagedDraft(true);
    const basePool =
      Array.isArray(quoteSummary?.quote_analyses) && quoteSummary.quote_analyses.length > 0
        ? quoteSummary.quote_analyses.map((a) => ({ analysis: a.analysis || '', method: a.method || '' }))
        : parseFallbackAnalyses(sourceSample);
    setPool(basePool);
    setSelectedIdx(new Set(basePool.map((_, i) => i)));
    setGlpType(quoteSummary?.glp_type || sourceSample?.glp_type || 'GLP');
    setTestItemName('');
    setLotNo('');
    setManufactureDate('');
    setExpiryDate('');
    setStorageCondition('');
    setArrivalDate('');
    setStudyNote('');
    setSelectedCatalogCode('');
    setSelectedCatalogMethod('');
    setErr(null);
  }, [open, sourceSample?.id, quoteSummary?.id]);

  useEffect(() => () => {
    cleanupStagedDraft(true);
  }, []);

  if (!open || !sourceSample) return null;

  const handleCancelClose = () => {
    cleanupStagedDraft(true);
    onClose();
  };

  const handleUploadSampleDocs = async (fileList) => {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const bad = files.filter((f) => !DOC_ACCEPT_EXTS.includes((String(f.name || '').split('.').pop() || '').toLowerCase()));
    if (bad.length) {
      setErr(`Desteklenmeyen dosya türü: ${bad.map((b) => b.name).join(', ')} (PDF, PNG, JPG, WEBP, XLSX, TXT, CSV).`);
      return;
    }
    if (typeof sampleApi.uploadDraftSampleDocuments !== 'function') return;
    setDocBusy(true);
    setErr(null);
    setDocNotice(null);
    try {
      const prevIds = new Set(stagedDocs.map((d) => d.file_id));
      const res = await sampleApi.uploadDraftSampleDocuments(files, draftTokenRef.current, { runOcr: true });
      const dataOut = res.data || {};
      const nextTok = dataOut.draft_token || draftTokenRef.current;
      draftTokenRef.current = nextTok;
      setDraftToken(nextTok);
      const nextDocs = Array.isArray(dataOut.documents) ? dataOut.documents : [];
      setStagedDocs(nextDocs);

      // Build local object URL previews for newly staged files
      const addedDocs = nextDocs.filter((d) => d.file_id && !prevIds.has(d.file_id));
      if (addedDocs.length > 0 && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function' && typeof Blob !== 'undefined') {
        const nextEntries = {};
        addedDocs.forEach((doc, idx) => {
          const picked = files[idx];
          if (!(picked instanceof Blob)) return;
          try {
            const ext = String(picked.name || doc.filename || '').split('.').pop()?.toLowerCase() || '';
            const mime = picked.type || (ext === 'pdf' ? 'application/pdf' : ['png', 'jpg', 'jpeg', 'webp'].includes(ext) ? `image/${ext === 'jpg' ? 'jpeg' : ext}` : '');
            nextEntries[doc.file_id] = { url: URL.createObjectURL(picked), filename: doc.filename || picked.name, type: mime };
          } catch { /* ignore */ }
        });
        if (Object.keys(nextEntries).length > 0) {
          previewsRef.current = { ...previewsRef.current, ...nextEntries };
          setDocPreviews((prev) => ({ ...prev, ...nextEntries }));
        }
      }

      // Auto-fill editable fields from TIIS / CoA / MSDS / SDS scan
      const sf = dataOut.suggested_fields || {};
      if (sf.test_item_name && !testItemName.trim()) setTestItemName(String(sf.test_item_name));
      if (sf.lot_no && !lotNo.trim()) setLotNo(String(sf.lot_no));
      if (sf.manufacture_date && !manufactureDate.trim()) setManufactureDate(String(sf.manufacture_date));
      if (sf.expiry_date && !expiryDate.trim()) setExpiryDate(String(sf.expiry_date));
      if (sf.storage_condition && !storageCondition.trim()) setStorageCondition(String(sf.storage_condition));

      // Merge any checked tests detected from TIIS into the test pool
      const detectedTests = Array.isArray(dataOut.requested_tests)
        ? dataOut.requested_tests.filter((rt) => !rt?.mark_status || rt.mark_status === 'CHECKED')
        : [];
      if (detectedTests.length > 0) {
        setPool((prevPool) => {
          const nextPool = [...prevPool];
          const toSelect = new Set();
          for (const dt of detectedTests) {
            const rawLbl = String(dt.display_label || dt.name || dt.raw_label || '').trim();
            if (!rawLbl) continue;
            const [aPart, mPart] = rawLbl.includes(' · ') ? rawLbl.split(' · ', 2) : [rawLbl, dt.standard || ''];
            const a = aPart.trim();
            const m = String(mPart || dt.standard || '').trim();
            if (!a) continue;
            const idx = nextPool.findIndex(
              (x) =>
                x.analysis.toLowerCase() === a.toLowerCase() ||
                (m && x.method && x.method.toLowerCase().includes(m.toLowerCase()))
            );
            if (idx >= 0) {
              toSelect.add(idx);
            } else {
              toSelect.add(nextPool.length);
              nextPool.push({ analysis: a, method: m });
            }
          }
          if (toSelect.size > 0) {
            setSelectedIdx((prevSel) => new Set([...prevSel, ...toSelect]));
          }
          return nextPool;
        });
      }

      const extractedCount = (dataOut.extracted_fields || []).length;
      setDocNotice(
        extractedCount > 0
          ? `${dataOut.ok_count || nextDocs.length} belge tarandı (${extractedCount} bilgi okundu). Aşağıdaki alanları kontrol edip düzenleyebilirsiniz.`
          : `${dataOut.ok_count || nextDocs.length} belge eklendi. Okunamayan alanları aşağıdan elle girebilirsiniz.`
      );
    } catch (error) {
      setErr(extractError(error, 'Belgeler yüklenemedi / taranamadı.'));
    } finally {
      setDocBusy(false);
    }
  };

  const handleRemoveStagedDoc = async (fileId) => {
    if (!draftTokenRef.current || typeof sampleApi.deleteDraftSampleDocument !== 'function') return;
    setDocBusy(true);
    setErr(null);
    try {
      const res = await sampleApi.deleteDraftSampleDocument(draftTokenRef.current, fileId);
      const dataOut = res.data || {};
      const nextTok = dataOut.draft_token || null;
      draftTokenRef.current = nextTok;
      setDraftToken(nextTok);
      setStagedDocs(Array.isArray(dataOut.documents) ? dataOut.documents : []);
      const prevEntry = previewsRef.current[fileId];
      if (prevEntry?.url && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
        try { URL.revokeObjectURL(prevEntry.url); } catch { /* ignore */ }
      }
      const nextPrev = { ...previewsRef.current };
      delete nextPrev[fileId];
      previewsRef.current = nextPrev;
      setDocPreviews(nextPrev);
      if (previewModal?.fileId === fileId) setPreviewModal(null);
    } catch (error) {
      setErr(extractError(error, 'Belge kaldırılamadı.'));
    } finally {
      setDocBusy(false);
    }
  };

  const quoteNo = quoteSummary?.quote_no || sourceSample?.quote_no || (quoteSummary?.id ? `Teklif #${quoteSummary.id}` : 'Yeni Teklif');
  const maxExistingIdx = (quoteSummary?.siblings || []).reduce(
    (mx, sib) => Math.max(mx, Number(sib?.sample_index || 0)),
    0
  );
  const nextSampleNo = Math.max(maxExistingIdx, Number(quoteSummary?.sample_count || 1)) + 1;

  const toggleIndex = (idx) => {
    setSelectedIdx((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const handleCatalogPick = (code) => {
    setSelectedCatalogCode(code);
    const match = normalizedCatalog.find((c) => c.code === code);
    setSelectedCatalogMethod(match?.method || '');
  };

  const addSelectedCatalogToPool = () => {
    if (!chosenCatalogItem) return;
    const a = chosenCatalogItem.analysis;
    const m = selectedCatalogMethod || chosenCatalogItem.method || '';
    const existingIdx = pool.findIndex(
      (item) => item.analysis.toLowerCase() === a.toLowerCase() && (item.method || '').toLowerCase() === m.toLowerCase()
    );
    if (existingIdx >= 0) {
      setSelectedIdx((prev) => new Set([...prev, existingIdx]));
    } else {
      const newIdx = pool.length;
      setPool((prev) => [...prev, { analysis: a, method: m }]);
      setSelectedIdx((prev) => new Set([...prev, newIdx]));
    }
    setSelectedCatalogCode('');
    setSelectedCatalogMethod('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const chosen = pool.filter((_, idx) => selectedIdx.has(idx) && pool[idx].analysis?.trim());
    if (chosenCatalogItem) {
      const a = chosenCatalogItem.analysis;
      const m = selectedCatalogMethod || chosenCatalogItem.method || '';
      if (!chosen.some((x) => x.analysis.toLowerCase() === a.toLowerCase() && (x.method || '').toLowerCase() === m.toLowerCase())) {
        chosen.push({ analysis: a, method: m });
      }
    }
    if (pool.length > 0 && chosen.length === 0) {
      setErr('Lütfen bu numune için en az bir test seçin veya aşağıdan şablonlardan bir test ekleyin.');
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const payload = {
        glp_type: glpType,
        ...(testItemName.trim() ? { test_item_name: testItemName.trim() } : {}),
        ...(lotNo.trim() ? { lot_no: lotNo.trim() } : {}),
        ...(manufactureDate.trim() ? { manufacture_date: manufactureDate.trim() } : {}),
        ...(expiryDate.trim() ? { expiry_date: expiryDate.trim() } : {}),
        ...(storageCondition.trim() ? { storage_condition: storageCondition.trim() } : {}),
        ...(arrivalDate ? { expected_arrival_date: arrivalDate } : {}),
        ...(studyNote.trim() ? { study_note: studyNote.trim() } : {}),
        ...(draftTokenRef.current ? { draft_token: draftTokenRef.current } : {}),
        selected_analyses: chosen,
      };
      const res = quoteSummary?.id
        ? await sampleApi.createSampleUnderQuote(quoteSummary.id, payload)
        : await sampleApi.createSiblingSampleFromSample(sourceSample.id, payload);
      // Draft token is consumed server-side on success; clean local state without remote discard
      cleanupStagedDraft(false);
      onCreated(res.data);
    } catch (error) {
      setErr(extractError(error, 'Teklife yeni numune eklenemedi.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-testid="add-quote-sample-modal" className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-lg rounded-xl border border-slate-200 bg-white shadow-2xl overflow-hidden flex flex-col max-h-[90vh]"
      >
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between gap-3 bg-slate-50/70">
          <div className="flex items-center gap-2 min-w-0">
            <FileText className="w-4 h-4 text-purple-600 shrink-0" />
            <div className="min-w-0">
              <h4 className="text-sm font-semibold text-slate-900 truncate">
                Teklife Yeni Numune Ekle — <span className="font-mono">{quoteNo}</span>
              </h4>
              <p className="text-[11px] text-slate-500">
                Numune #{nextSampleNo} · Teklif &amp; onay belgeleri otomatik aktarılır; FM.060 sözleşme ve ödeme bu numune için ayrı ilerler.
              </p>
            </div>
          </div>
          <button type="button" onClick={handleCancelClose} className="text-slate-400 hover:text-slate-700" aria-label="Kapat">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 overflow-y-auto space-y-4 text-xs">
          {err && <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{err}</div>}
          {docNotice && <div className="rounded border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">{docNotice}</div>}

          {canUploadDocs && (
            <div data-testid="add-quote-sample-docs-box" className="rounded-lg border border-purple-200/80 bg-purple-50/40 p-3 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wide text-purple-900">
                  Numune Belgelerini Yükle ve Tara
                </span>
                {docBusy && (
                  <span className="inline-flex items-center gap-1 text-[11px] text-purple-700 font-medium">
                    <Loader2 className="w-3.5 h-3.5 animate-spin" /> Taranıyor…
                  </span>
                )}
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                <label className="flex items-center gap-2 rounded-lg border border-dashed border-purple-300 bg-white hover:bg-purple-50/60 px-3 py-2 cursor-pointer transition">
                  <UploadCloud className="w-4 h-4 text-purple-600 shrink-0" />
                  <div className="min-w-0">
                    <p className="text-[11px] font-semibold text-slate-800 truncate">TIIS Belgesi Yükle</p>
                    <p className="text-[10px] text-slate-500 truncate">PDF, görsel veya Excel</p>
                  </div>
                  <input
                    type="file"
                    multiple
                    accept=".pdf,.png,.jpg,.jpeg,.webp,.xlsx,.txt,.csv"
                    data-testid="add-quote-sample-tiis-input"
                    disabled={docBusy || busy}
                    className="hidden"
                    onChange={(e) => {
                      const picked = Array.from(e.target.files || []);
                      e.target.value = '';
                      handleUploadSampleDocs(picked);
                    }}
                  />
                </label>
                <label className="flex items-center gap-2 rounded-lg border border-dashed border-slate-300 bg-white hover:bg-slate-50 px-3 py-2 cursor-pointer transition">
                  <UploadCloud className="w-4 h-4 text-slate-600 shrink-0" />
                  <div className="min-w-0">
                    <p className="text-[11px] font-semibold text-slate-800 truncate">MSDS / SDS / CoA Yükle</p>
                    <p className="text-[10px] text-slate-500 truncate">Destekleyici belgeler</p>
                  </div>
                  <input
                    type="file"
                    multiple
                    accept=".pdf,.png,.jpg,.jpeg,.webp,.xlsx,.txt,.csv"
                    data-testid="add-quote-sample-msds-input"
                    disabled={docBusy || busy}
                    className="hidden"
                    onChange={(e) => {
                      const picked = Array.from(e.target.files || []);
                      e.target.value = '';
                      handleUploadSampleDocs(picked);
                    }}
                  />
                </label>
              </div>
              {stagedDocs.length > 0 && (
                <div className="space-y-1.5 pt-1" data-testid="add-quote-sample-staged-docs">
                  {stagedDocs.map((d) => (
                    <div
                      key={d.file_id || d.filename}
                      className="flex items-center justify-between gap-2 rounded border border-slate-200 bg-white px-2.5 py-1.5 text-[11px]"
                    >
                      <div className="min-w-0 flex-1 flex items-center gap-1.5">
                        <span className="truncate font-medium text-slate-800" title={d.filename}>
                          {d.filename}
                        </span>
                        {d.category_label && (
                          <span className="shrink-0 rounded border border-purple-200 bg-purple-50 px-1.5 py-0.5 text-[10px] font-medium text-purple-800">
                            {d.category_label}
                          </span>
                        )}
                      </div>
                      <div className="shrink-0 flex items-center gap-1.5">
                        {docPreviews[d.file_id] && (
                          <button
                            type="button"
                            onClick={() => setPreviewModal({ fileId: d.file_id, ...docPreviews[d.file_id] })}
                            className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 hover:bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700"
                          >
                            <Eye className="w-3 h-3" /> Önizle
                          </button>
                        )}
                        <button
                          type="button"
                          disabled={docBusy || busy}
                          onClick={() => handleRemoveStagedDoc(d.file_id)}
                          className="rounded border border-slate-200 bg-white hover:border-red-300 hover:text-red-700 px-1.5 py-0.5 text-[10px] text-slate-500"
                          aria-label={`${d.filename} kaldır`}
                        >
                          ×
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <label className="block col-span-2">
              <span className="block text-[11px] font-medium text-slate-600 mb-1">Test Maddesi / Numune Adı</span>
              <input
                data-testid="add-quote-sample-item-name"
                className={inputCls}
                placeholder="Örn. Kateter Lot B / Numune 2"
                value={testItemName}
                onChange={(e) => setTestItemName(e.target.value)}
              />
            </label>
            {(stagedDocs.length > 0 || lotNo || manufactureDate || expiryDate || storageCondition) && (
              <>
                <label className="block">
                  <span className="block text-[11px] font-medium text-slate-600 mb-1">Lot / Seri No</span>
                  <input
                    data-testid="add-quote-sample-lot-no"
                    className={`${inputCls} font-mono`}
                    placeholder="Lot / Batch No"
                    value={lotNo}
                    onChange={(e) => setLotNo(e.target.value)}
                  />
                </label>
                <label className="block">
                  <span className="block text-[11px] font-medium text-slate-600 mb-1">Saklama Koşulu</span>
                  <input
                    data-testid="add-quote-sample-storage"
                    className={inputCls}
                    placeholder="Örn. +15 / +25 °C"
                    value={storageCondition}
                    onChange={(e) => setStorageCondition(e.target.value)}
                  />
                </label>
                <label className="block">
                  <span className="block text-[11px] font-medium text-slate-600 mb-1">Üretim Tarihi</span>
                  <input
                    data-testid="add-quote-sample-mfg-date"
                    className={inputCls}
                    placeholder="GG.AA.YYYY veya AA.YYYY"
                    value={manufactureDate}
                    onChange={(e) => setManufactureDate(e.target.value)}
                  />
                </label>
                <label className="block">
                  <span className="block text-[11px] font-medium text-slate-600 mb-1">SKT</span>
                  <input
                    data-testid="add-quote-sample-exp-date"
                    className={inputCls}
                    placeholder="GG.AA.YYYY veya AA.YYYY"
                    value={expiryDate}
                    onChange={(e) => setExpiryDate(e.target.value)}
                  />
                </label>
              </>
            )}
            <label className="block">
              <span className="block text-[11px] font-medium text-slate-600 mb-1">Çalışma Türü</span>
              <select
                data-testid="add-quote-sample-glp-type"
                className={inputCls}
                value={glpType}
                onChange={(e) => setGlpType(e.target.value)}
              >
                <option value="GLP">GLP</option>
                <option value="NON-GLP">Non-GLP</option>
              </select>
            </label>
            <label className="block">
              <span className="block text-[11px] font-medium text-slate-600 mb-1">Beklenen / Numune Geliş Tarihi</span>
              <input
                type="date"
                data-testid="add-quote-sample-arrival-date"
                className={inputCls}
                value={arrivalDate}
                onChange={(e) => setArrivalDate(e.target.value)}
              />
            </label>
          </div>

          <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-600">
                Bu Numunede Yapılacak Testler ({selectedIdx.size})
              </span>
              {pool.length > 1 && (
                <button
                  type="button"
                  onClick={() =>
                    setSelectedIdx(selectedIdx.size === pool.length ? new Set() : new Set(pool.map((_, i) => i)))
                  }
                  className="text-[11px] font-medium text-purple-700 hover:underline"
                >
                  {selectedIdx.size === pool.length ? 'Tümünü Kaldır' : 'Tümünü Seç'}
                </button>
              )}
            </div>

            {pool.length === 0 ? (
              <p className="text-[11px] text-slate-400">Teklif havuzunda kayıtlı test yok; aşağıdan ekleyebilirsiniz.</p>
            ) : (
              <div className="space-y-1.5">
                {pool.map((item, idx) => {
                  const checked = selectedIdx.has(idx);
                  return (
                    <label
                      key={`${item.analysis}-${item.method}-${idx}`}
                      className={`flex items-start gap-2 rounded-md border px-2.5 py-2 cursor-pointer transition ${
                        checked ? 'border-purple-300 bg-white text-slate-900' : 'border-slate-200 bg-slate-50/50 text-slate-500'
                      }`}
                    >
                      <input
                        type="checkbox"
                        data-testid={`quote-sample-analysis-chk-${idx}`}
                        checked={checked}
                        onChange={() => toggleIndex(idx)}
                        className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 accent-purple-600"
                      />
                      <div className="min-w-0">
                        <div className="font-medium text-xs break-words">{item.analysis}</div>
                        {item.method && <div className="font-mono text-[10px] text-slate-500">{item.method}</div>}
                      </div>
                    </label>
                  );
                })}
              </div>
            )}

            <div className="pt-2 border-t border-slate-200/80 space-y-1.5">
              <span className="block text-[10px] font-medium text-slate-500">Şablonlardan farklı bir test ekle</span>
              <div className="grid grid-cols-1 sm:grid-cols-[1fr_145px_auto] gap-1.5">
                <select
                  data-testid="add-quote-sample-catalog-select"
                  aria-label="Talep edilen analiz şablonu"
                  className={inputCls}
                  value={selectedCatalogCode}
                  onChange={(e) => handleCatalogPick(e.target.value)}
                >
                  <option value="">Test şablonu seçin…</option>
                  {readyCatalog.length > 0 && (
                    <optgroup label="Hazır / Aktif Test Şablonları">
                      {readyCatalog.map((item) => (
                        <option key={item.code} value={item.code}>
                          {item.analysis}
                        </option>
                      ))}
                    </optgroup>
                  )}
                  {unreadyCatalog.length > 0 && (
                    <optgroup label="Diğer Katalog Test Şablonları">
                      {unreadyCatalog.map((item) => (
                        <option key={item.code} value={item.code}>
                          {item.analysis}
                        </option>
                      ))}
                    </optgroup>
                  )}
                </select>
                <select
                  data-testid="add-quote-sample-method-select"
                  aria-label="Analiz metodu"
                  className={`${inputCls} font-mono`}
                  value={selectedCatalogMethod}
                  disabled={!selectedCatalogCode}
                  onChange={(e) => setSelectedCatalogMethod(e.target.value)}
                >
                  <option value="">Metot seçin…</option>
                  {methodOptions.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  data-testid="add-quote-sample-custom-add-btn"
                  disabled={!selectedCatalogCode}
                  onClick={addSelectedCatalogToPool}
                  className="inline-flex items-center justify-center gap-1 rounded border border-purple-200 bg-purple-50 hover:bg-purple-100 disabled:opacity-40 px-2.5 py-1.5 text-xs font-semibold text-purple-800 whitespace-nowrap"
                >
                  <Plus className="w-3.5 h-3.5" /> Ekle
                </button>
              </div>
            </div>
          </div>

          <label className="block">
            <span className="block text-[11px] font-medium text-slate-600 mb-1">Çalışma Notu (opsiyonel)</span>
            <textarea
              data-testid="add-quote-sample-note"
              rows={2}
              maxLength={4000}
              className={inputCls}
              placeholder="Bu numuneye özel satış notu…"
              value={studyNote}
              onChange={(e) => setStudyNote(e.target.value)}
            />
          </label>
        </div>

        <div className="px-5 py-3 border-t border-slate-200 bg-slate-50/70 flex justify-end gap-2">
          <button
            type="button"
            disabled={busy || docBusy}
            onClick={handleCancelClose}
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Vazgeç
          </button>
          <button
            type="submit"
            data-testid="confirm-add-quote-sample-btn"
            disabled={busy || docBusy}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-50 px-3.5 py-1.5 text-xs font-semibold text-white"
          >
            {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            Numune #{nextSampleNo} Oluştur
          </button>
        </div>
      </form>
      {previewModal && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/60 p-4"
          onClick={() => setPreviewModal(null)}
        >
          <div
            className="w-full max-w-3xl max-h-[85vh] rounded-xl bg-white shadow-2xl overflow-hidden flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-200">
              <span className="text-xs font-semibold text-slate-900 truncate">{previewModal.filename}</span>
              <button type="button" onClick={() => setPreviewModal(null)} className="text-slate-400 hover:text-slate-700">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex-1 overflow-auto bg-slate-50 p-3 flex items-center justify-center min-h-[360px]">
              {String(previewModal.type || '').startsWith('image/') ? (
                <img src={previewModal.url} alt={previewModal.filename} className="max-h-[70vh] object-contain rounded" />
              ) : (
                <iframe src={previewModal.url} title={previewModal.filename} className="w-full h-[70vh] rounded border border-slate-200 bg-white" />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

const WITHDRAW_REASON_PRESETS = [
  'Müşteri bu testten vazgeçti',
  'TIIS formunda bu analiz talep edilmedi',
  'Yanlış analiz eklendi',
];

export function WithdrawTestModal({ target, parentRequestCode, onClose, onWithdrawn }) {
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  useEffect(() => {
    setReason('');
    setErr(null);
  }, [target?.id]);

  if (!target) return null;

  const label = target.requested_test_label || target.requested_analysis || target.study_code;

  const handleSubmit = async (e) => {
    e.preventDefault();
    const cleaned = reason.trim();
    if (cleaned.length < 3) {
      setErr('Lütfen en az 3 karakterlik bir gerekçe yazın.');
      return;
    }
    setBusy(true);
    setErr(null);
    try {
      const res = await sampleApi.withdrawSampleTest(target.id, cleaned);
      onWithdrawn(res.data, label);
    } catch (error) {
      setErr(extractError(error, 'Test çıkarılamadı.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-testid="withdraw-test-modal" className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
      <form onSubmit={handleSubmit} className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-5 shadow-2xl space-y-4">
        <div className="flex items-start gap-3">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-amber-200 bg-amber-50 text-amber-700">
            <MinusCircle className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <h4 className="text-sm font-semibold text-slate-900">Talep Edilen Testi Çıkar</h4>
            <p className="mt-1 text-xs text-slate-600">
              <strong className="font-mono">{parentRequestCode}</strong> numunesinden{' '}
              <strong>{label}</strong> testi çıkarılacak ve Denetim İzine gerekçesiyle kaydedilecektir.
            </p>
          </div>
        </div>

        {err && <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{err}</div>}

        <div className="space-y-2">
          <div className="flex flex-wrap gap-1.5">
            {WITHDRAW_REASON_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => setReason(preset)}
                className="rounded-full border border-slate-200 bg-slate-50 hover:bg-purple-50 hover:border-purple-200 px-2.5 py-1 text-[11px] text-slate-700"
              >
                {preset}
              </button>
            ))}
          </div>
          <label className="block">
            <span className="block text-[11px] font-medium text-slate-600 mb-1">Çıkarma Gerekçesi (zorunlu)</span>
            <textarea
              data-testid="withdraw-test-reason-input"
              required
              minLength={3}
              maxLength={500}
              rows={3}
              className={inputCls}
              placeholder="Örn. Müşteri TIIS formunda bu analizden vazgeçti…"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
        </div>

        <div className="flex justify-end gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700"
          >
            Vazgeç
          </button>
          <button
            type="submit"
            data-testid="confirm-withdraw-test-btn"
            disabled={busy || reason.trim().length < 3}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 hover:bg-amber-700 disabled:opacity-50 px-3.5 py-1.5 text-xs font-semibold text-white"
          >
            {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            Testi Çıkar
          </button>
        </div>
      </form>
    </div>
  );
}

export function AddRequestedTestModal({ open, sample, quoteAnalyses = [], catalogOptions = [], onClose, onAdded }) {
  const [selectedCode, setSelectedCode] = useState('');
  const [method, setMethod] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);

  const normalizedCatalog = normalizeCatalogItems(catalogOptions);
  const readyCatalog = normalizedCatalog.filter((c) => c.lifecycle_status !== 'NOT_READY');
  const unreadyCatalog = normalizedCatalog.filter((c) => c.lifecycle_status === 'NOT_READY');
  const methodOptions = [...new Set(normalizedCatalog.map((c) => c.method).filter(Boolean))];
  const chosenItem = normalizedCatalog.find((c) => c.code === selectedCode) || null;

  useEffect(() => {
    if (!open) return;
    setSelectedCode('');
    setMethod('');
    setErr(null);
  }, [open, sample?.id]);

  if (!open || !sample) return null;

  const existingLower = new Set();
  for (const ch of sample.test_records || []) {
    const lbl = String(ch.requested_analysis || ch.requested_test_label || '').trim().toLowerCase();
    if (lbl) existingLower.add(lbl);
  }
  if (sample.confirmed_test?.display_label) {
    existingLower.add(String(sample.confirmed_test.display_label).trim().toLowerCase());
  }
  if (sample.requested_analysis) {
    for (const part of String(sample.requested_analysis).split(';')) {
      const clean = part.trim().toLowerCase();
      if (clean) existingLower.add(clean);
    }
  }
  const poolSuggestions = (quoteAnalyses || []).filter((qa) => {
    const lbl = qa.method ? `${qa.analysis} · ${qa.method}` : qa.analysis;
    const normA = String(qa.analysis || '').trim().toLowerCase();
    return Boolean(qa.analysis) && !existingLower.has(lbl.toLowerCase()) && !existingLower.has(normA);
  });

  const submitTest = async (aName, aMethod) => {
    const cleanA = String(aName || '').trim();
    if (!cleanA) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await sampleApi.addSampleTest(sample.id, {
        analysis: cleanA,
        method: String(aMethod || '').trim() || null,
      });
      onAdded(res.data, cleanA);
    } catch (error) {
      setErr(extractError(error, 'Test eklenemedi.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div data-testid="add-requested-test-modal" className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (chosenItem) submitTest(chosenItem.analysis, method || chosenItem.method);
        }}
        className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-5 shadow-2xl space-y-4"
      >
        <div className="flex items-center justify-between gap-2">
          <h4 className="text-sm font-semibold text-slate-900">
            Numuneye Test Ekle — <span className="font-mono">{sample.request_code || sample.study_code}</span>
          </h4>
          <button type="button" onClick={onClose} className="text-slate-400 hover:text-slate-700" aria-label="Kapat">
            <X className="w-4 h-4" />
          </button>
        </div>

        {err && <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">{err}</div>}

        {poolSuggestions.length > 0 && (
          <div className="space-y-1.5">
            <span className="block text-[11px] font-medium text-slate-500">Teklif havuzundan hızlı ekle</span>
            <div className="flex flex-wrap gap-1.5">
              {poolSuggestions.map((qa, i) => (
                <button
                  key={`${qa.analysis}-${i}`}
                  type="button"
                  disabled={busy}
                  onClick={() => submitTest(qa.analysis, qa.method)}
                  className="rounded-md border border-purple-200 bg-purple-50 hover:bg-purple-100 px-2.5 py-1 text-[11px] font-medium text-purple-900 text-left"
                >
                  + {qa.analysis}{qa.method ? ` · ${qa.method}` : ''}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="space-y-2.5">
          <label className="block">
            <span className="block text-[11px] font-medium text-slate-600 mb-1">Talep Edilen Analiz (Test Şablonu)</span>
            <select
              data-testid="add-test-analysis-select"
              required
              className={inputCls}
              value={selectedCode}
              onChange={(e) => {
                const code = e.target.value;
                setSelectedCode(code);
                const match = normalizedCatalog.find((c) => c.code === code);
                setMethod(match?.method || '');
              }}
            >
              <option value="">Test şablonu seçin…</option>
              {readyCatalog.length > 0 && (
                <optgroup label="Hazır / Aktif Test Şablonları">
                  {readyCatalog.map((item) => (
                    <option key={item.code} value={item.code}>
                      {item.analysis}
                    </option>
                  ))}
                </optgroup>
              )}
              {unreadyCatalog.length > 0 && (
                <optgroup label="Diğer Katalog Test Şablonları">
                  {unreadyCatalog.map((item) => (
                    <option key={item.code} value={item.code}>
                      {item.analysis}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
          <label className="block">
            <span className="block text-[11px] font-medium text-slate-600 mb-1">Analiz Metodu (ISO / OECD)</span>
            <select
              data-testid="add-test-method-select"
              className={`${inputCls} font-mono`}
              value={method}
              disabled={!selectedCode}
              onChange={(e) => setMethod(e.target.value)}
            >
              <option value="">Metot seçin…</option>
              {methodOptions.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </label>
        </div>

        <div className="flex justify-end gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700"
          >
            Vazgeç
          </button>
          <button
            type="submit"
            data-testid="confirm-add-test-btn"
            disabled={busy || !chosenItem}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-50 px-3.5 py-1.5 text-xs font-semibold text-white"
          >
            {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            Testi Ekle
          </button>
        </div>
      </form>
    </div>
  );
}
