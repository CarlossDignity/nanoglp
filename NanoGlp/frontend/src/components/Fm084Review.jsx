import React, { useEffect, useState } from 'react';
import RawDataVerificationPanel from './RawDataVerificationPanel';
import {
  getFm084,
  getFm084Pdf,
  getStudyRawForms,
  uploadFm084,
  uploadStudyRawForm,
  saveFm084Review,
  saveStudySdWorkspace,
  exportFm084Draft,
  exportStudyDraftReport,
  extractError,
  extractBlobError,
} from '../services/api';

const statusLabel = {
  readable: 'Okundu', corrected: 'Düzeltilmiş', ambiguous: 'Belirsiz',
  crossed_out: 'Üzeri çizilmiş', unreadable: 'Okunamadı', blank: 'Boş',
};
const inputClass = 'w-full min-w-20 rounded-md border border-slate-300 px-2 py-1.5 text-sm';
const buttonClass = 'rounded-md border border-slate-300 px-3 py-2 text-sm font-semibold hover:bg-slate-50 disabled:opacity-50';

const SD_FIELD_KEYS = [
  'sponsor_name',
  'sponsor_address',
  'intended_use_en',
  'study_initiation_date',
  'study_completion_date',
  'sd_signature_date',
  'dosing_clock_time',
  'prep_hours_before_dosing',
  'extract_usage_window',
  'positive_control_study_code',
  'positive_control_completion_date',
  'positive_control_mean_score',
  'study_plan_amendment',
  'no_study_plan_amendments_confirmed',
  'study_deviations',
  'no_study_deviations_confirmed',
  'monitoring_scientist_name',
  'monitoring_scientist_email',
  'monitoring_scientist_phone',
  'sd_phone',
  'sd_email',
  'study_personnel_names',
  'water_analysis_applicable',
  'feed_analysis_applicable',
  'sd_mortality_clinical_interpretation',
  'sd_body_weight_interpretation',
  'sd_dermal_toxicological_interpretation',
  'sd_conclusion_verification',
];

function normalizeDateInput(val) {
  const s = String(val || '').trim();
  const m = s.match(/^(\d{2})[./-](\d{2})[./-](\d{4})$/);
  if (m) return `${m[3]}-${m[2]}-${m[1]}`;
  return s;
}

function buildDecisionsFromSource(data) {
  const savedById = Object.fromEntries((data?.saved_decisions || []).map(d => [d.id, d]));
  return Object.fromEntries((data?.rows || []).map(row => {
    const saved = savedById[row.id];
    if (saved) {
      return [
        row.id,
        {
          id: row.id,
          choice: saved.choice || (saved.include ? 'include' : 'exclude'),
          day: String(saved.day ?? row.day ?? ''),
          date: normalizeDateInput(saved.date || row.date || ''),
          weight_g: String(saved.weight_g ?? row.weight_g ?? ''),
          note: saved.note || '',
        },
      ];
    }
    return [
      row.id,
      {
        id: row.id,
        choice: '',
        day: String(row.day ?? ''),
        date: normalizeDateInput(row.date || ''),
        weight_g: String(row.weight_g || ''),
        note: '',
      },
    ];
  }));
}

function buildSdDraftFromSources(rs) {
  const fields = rs?.sd_workspace?.fields || {};
  const draft = {};
  for (const key of SD_FIELD_KEYS) {
    const rec = fields[key] || {};
    draft[key] = {
      value: rec.value !== undefined && rec.value !== null ? String(rec.value) : '',
      basis: rec.basis !== undefined && rec.basis !== null ? String(rec.basis) : '',
      touched: false,
    };
  }
  return draft;
}

export default function Fm084Review({ study, onClose, initialTab = 'FM084' }) {
  const [activeFormCode, setActiveFormCode] = useState(initialTab);
  const [reportSources, setReportSources] = useState(null);
  const [sdDraft, setSdDraft] = useState({});
  const [sdDirty, setSdDirty] = useState(false);
  const [file, setFile] = useState(null);
  const [fileUrl, setFileUrl] = useState('');
  const [source, setSource] = useState(null);
  const [decisions, setDecisions] = useState({});
  const [dirty, setDirty] = useState(false);
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    if (!file) return undefined;
    const url = URL.createObjectURL(file);
    setFileUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const applyReportSources = (rs) => {
    if (!rs) return;
    setReportSources(rs);
    setSdDraft(buildSdDraftFromSources(rs));
    setSdDirty(false);
  };

  useEffect(() => {
    let active = true;
    let loadedBlobUrl = '';
    async function loadExisting() {
      setPending('Mevcut ham veri kayıtları kontrol ediliyor…');
      setError('');
      try {
        const [{ data }, formsRes] = await Promise.all([
          getFm084(study.id),
          getStudyRawForms(study.id).catch(() => ({ data: null })),
        ]);
        if (!active) return;
        if (formsRes?.data || data?.report_sources) {
          applyReportSources(formsRes?.data || data?.report_sources);
        }
        if (data?.id && Array.isArray(data.rows) && data.rows.length > 0) {
          setSource(data);
          setDecisions(buildDecisionsFromSource(data));
          setDirty(false);
          try {
            const pdfRes = await getFm084Pdf(study.id, data.id);
            if (active && pdfRes?.data) {
              const pdfBlob = new Blob([pdfRes.data], { type: 'application/pdf' });
              loadedBlobUrl = URL.createObjectURL(pdfBlob);
              setFileUrl(loadedBlobUrl);
            }
          } catch {

          }
        }
      } catch (err) {
        if (active) setError(extractError(err, 'Mevcut FM.084 kaydı alınamadı.'));
      } finally {
        if (active) setPending('');
      }
    }
    loadExisting();
    return () => {
      active = false;
      if (loadedBlobUrl) URL.revokeObjectURL(loadedBlobUrl);
    };
  }, [study.id]);

  const change = (id, field, value) => {
    const nextVal = field === 'date' ? normalizeDateInput(value) : value;
    setDecisions(prev => ({ ...prev, [id]: { ...prev[id], [field]: nextVal } }));
    setDirty(true);
    setNotice('');
  };

  const changeSdField = (fieldKey, prop, val) => {
    setSdDraft(prev => ({
      ...prev,
      [fieldKey]: {
        value: prev[fieldKey]?.value ?? '',
        basis: prev[fieldKey]?.basis ?? '',
        ...prev[fieldKey],
        [prop]: val,
        touched: true,
      },
    }));
    setSdDirty(true);
    setNotice('');
  };

  const applySdPreset = (updates) => {
    setSdDraft(prev => {
      const next = { ...prev };
      for (const [fieldKey, { value, basis }] of Object.entries(updates)) {
        next[fieldKey] = {
          value: String(value ?? ''),
          basis: String(basis ?? prev[fieldKey]?.basis ?? ''),
          touched: true,
        };
      }
      return next;
    });
    setSdDirty(true);
    setNotice('');
  };

  const jumpToTbdField = (item) => {
    const targetTab = item.target_tab || 'SD_WORKSPACE';
    setActiveFormCode(targetTab);
    setError('');
    setNotice('');
    if (item.target_field) {
      setTimeout(() => {
        const el = document.querySelector(`[data-sd-field="${item.target_field}"]`);
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' });
          const focusable = el.querySelector('input, textarea, select, button');
          if (focusable) focusable.focus();
        }
      }, 90);
    }
  };

  function buildPayload() {
    return Object.values(decisions).map(({ id, choice, day, date, weight_g, note }) => ({
      id,
      include: choice === 'include',
      day: String(day ?? '').trim(),
      date: normalizeDateInput(date),
      weight_g: choice === 'include' ? String(weight_g ?? '').trim() : null,
      note: note || '',
    }));
  }

  async function readFile(event) {
    event.preventDefault();
    if (!file || pending) return;
    setPending('Belge okunuyor…');
    setError('');
    setNotice('');
    try {
      if (activeFormCode === 'FM084') {
        const { data } = await uploadFm084(study.id, file);
        setDecisions(buildDecisionsFromSource(data));
        setSource(data);
        if (data?.report_sources) applyReportSources(data.report_sources);
        setDirty(false);
        setNotice('FM.084 okundu. İnceleyip Kaydet düğmesine basın.');
      } else {
        const { data } = await uploadStudyRawForm(study.id, activeFormCode, file);
        if (data?.report_sources) applyReportSources(data.report_sources);
        setNotice(`${data?.form_code || activeFormCode} (${data?.filename || file.name}) okundu ve rapora bağlandı.`);
      }
    } catch (err) {
      setError(extractError(err, 'Form okunamadı.'));
    } finally {
      setPending('');
    }
  }

  async function save() {
    if (!source?.id || pending) return;
    setPending('Kararlar kaydediliyor…');
    setError('');
    setNotice('');
    try {
      const { data } = await saveFm084Review(study.id, source.id, buildPayload());
      setSource(data);
      if (data?.report_sources) applyReportSources(data.report_sources);
      setDecisions(buildDecisionsFromSource(data));
      setDirty(false);
      setNotice('İnceleme kararları kaydedildi.');
    } catch (err) {
      setError(extractError(err, 'İnceleme kararları kaydedilemedi.'));
    } finally {
      setPending('');
    }
  }

  async function saveSdWorkspace() {
    if (pending) return;
    const savedFields = reportSources?.sd_workspace?.fields || {};
    const entries = [];
    for (const [fieldKey, item] of Object.entries(sdDraft)) {
      if (!item) continue;
      const prevRec = savedFields[fieldKey] || {};
      const valTrim = String(item.value ?? '').trim();
      const basisTrim = String(item.basis ?? '').trim();
      const prevVal = String(prevRec.value ?? '').trim();
      const prevBasis = String(prevRec.basis ?? '').trim();
      if (item.touched || (valTrim !== prevVal) || (valTrim && basisTrim !== prevBasis)) {
        if (!valTrim && !prevVal) continue;
        entries.push({
          field_key: fieldKey,
          value: valTrim,
          basis: basisTrim,
        });
      }
    }
    if (entries.length === 0) {
      setNotice('Kaydedilecek yeni bir Çalışma Direktörü (SD) alanı değişikliği yok.');
      return;
    }
    setPending('Çalışma Direktörü (SD) alanları kaydediliyor…');
    setError('');
    setNotice('');
    try {
      const { data } = await saveStudySdWorkspace(study.id, entries);
      const nextSources = data?.report_sources || (data?.sd_workspace ? data : null);
      if (nextSources) {
        applyReportSources(nextSources);
      }
      setSdDirty(false);
      setNotice(`Çalışma Direktörü (SD) kayıtları doğrulandı ve kaydedildi (${entries.map(e => e.field_key).join(', ')}).`);
    } catch (err) {
      setError(extractError(err, 'SD alanları kaydedilemedi.'));
    } finally {
      setPending('');
    }
  }

  async function download() {
    if (pending) return;
    setPending('Taslak hazırlanıyor…');
    setError('');
    try {
      const res = source?.id
        ? await exportFm084Draft(study.id, source.id)
        : await exportStudyDraftReport(study.id);
      const url = URL.createObjectURL(res.data);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${study.study_code.replace(/[^A-Za-z0-9_.-]+/g, '_')}_Draft_Report.docx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (err) {
      setError(await extractBlobError(err, 'Word taslağı indirilemedi.'));
    } finally {
      setPending('');
    }
  }

  const decisionsComplete = Boolean(source?.rows?.length) && source.rows.every(row => decisions[row.id]?.choice);
  const hasSavedReview = Boolean(source?.reviewed_rows?.length);
  const activeFormSpec = (reportSources?.forms || []).find(f => f.form_code === activeFormCode);
  const sdWs = reportSources?.sd_workspace || null;
  const savedSdFields = sdWs?.fields || {};

  const renderSdAuditMeta = (fieldKey) => {
    const rec = savedSdFields[fieldKey];
    if (!rec || (!rec.saved_at && !rec.is_stale && !(rec.history?.length))) return null;
    return (
      <div className="mt-1.5 space-y-1 text-xs">
        {rec.is_stale && (
          <div data-testid={`sd-stale-warning-${fieldKey}`} className="rounded border border-red-300 bg-red-50 px-2 py-1 font-semibold text-red-900">
            Uyarı: Çalışmanın skor veya tartım verileri değiştiği için önceki SD onayı geçmişe alındı ve bu alan yeniden incelemeye açıldı (NEEDS_REVIEW).
          </div>
        )}
        {rec.saved_at && !rec.is_stale && (
          <div data-testid={`sd-saved-meta-${fieldKey}`} className="rounded border border-emerald-200 bg-emerald-50/80 px-2 py-1 text-emerald-950">
            <span className="font-semibold">Kayıtlı Karar ({rec.study_code || study.study_code}):</span>{' '}
            Dayanak: <em>{rec.basis}</em> · Kaydeden: <strong>{rec.saved_by_name}</strong> ({rec.saved_by_role}) · Zaman: <span className="font-mono">{rec.saved_at}</span>
          </div>
        )}
        {Array.isArray(rec.history) && rec.history.length > 0 && (
          <details className="rounded border border-slate-200 bg-slate-50 px-2 py-1 text-slate-700">
            <summary className="cursor-pointer font-semibold">Önceki Onay Geçmişi ({rec.history.length})</summary>
            <ul className="mt-1 list-disc pl-4 space-y-1">
              {rec.history.map((h, i) => (
                <li key={i}>
                  <span className="font-mono">{h.saved_at || '—'}</span> · <strong>{h.saved_by_name || 'SD'}</strong> · Değer: <em>{h.value}</em> · Dayanak: {h.basis}
                  {h.stale_reason ? ` (${h.stale_reason})` : ''}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    );
  };

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/50 p-3 sm:p-6">
      <section role="dialog" aria-modal="true" aria-labelledby="fm084-title"
        className="max-h-[92vh] w-full max-w-6xl overflow-y-auto rounded-xl bg-white p-4 shadow-xl sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="fm084-title" className="text-lg font-semibold text-slate-900">FM.084 ağırlık kaydı, Ham Formlar ve SD Çalışma Alanı</h2>
            <p className="text-sm text-slate-600">
              {study.study_code} · Draft Report (Bölüm 2–22, Tablo 31, Figure-1 ve Ekler)
              {source?.filename ? ` · FM.084 Kaynak: ${source.filename}` : ''}
            </p>
          </div>
          <button type="button" className={buttonClass} disabled={Boolean(pending)} onClick={onClose}>Kapat</button>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2 border-b border-[#EAECF0] pb-3">
          <button
            type="button"
            data-testid="raw-form-tab-RAW_VERIFICATION"
            onClick={() => {
              setActiveFormCode('RAW_VERIFICATION');
              setError('');
              setNotice('');
            }}
            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
              activeFormCode === 'RAW_VERIFICATION'
                ? 'border-[#7F56D9] bg-[#7F56D9] text-white'
                : 'border-[#D6BBFB] bg-[#F9F5FF] text-[#6941C6] hover:bg-[#F4EBFF]'
            }`}
          >
            Manuel Veri & Tarama Karşılaştırma (İkinci Kişi Doğrulama)
          </button>
          <button
            type="button"
            onClick={() => {
              setActiveFormCode('FM084');
              setError('');
              setNotice('');
            }}
            className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
              activeFormCode !== 'RAW_VERIFICATION'
                ? 'border-[#101828] bg-[#101828] text-white'
                : 'border-[#D0D5DD] bg-white text-[#344054] hover:bg-[#F9FAFB]'
            }`}
          >
            Ham Formlar & SD Çalışma Alanı
          </button>
        </div>

        {activeFormCode === 'RAW_VERIFICATION' && (
          <div className="mt-4">
            <RawDataVerificationPanel study={study} formCode="FM084" />
          </div>
        )}

        {activeFormCode !== 'RAW_VERIFICATION' && reportSources && (
          <div className="mt-4 space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
                Rapor Bölümleri, Ham Veri Formları (FM) ve Çalışma Direktörü (SD) Alanları
              </span>
              <span className="text-xs text-slate-600">
                Doğrulanan Belge: {(reportSources.forms || []).filter(f => f.verified).length} / {(reportSources.forms || []).length}
                {' · '}Açık TBD: {(reportSources.tbd_fields || []).length}
              </span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {(reportSources.forms || []).map(f => {
                const isSelected = activeFormCode === f.form_code;
                return (
                  <button
                    key={f.form_code}
                    type="button"
                    data-testid={`raw-form-tab-${f.form_code}`}
                    onClick={() => {
                      setActiveFormCode(f.form_code);
                      setError('');
                      setNotice('');
                    }}
                    className={`rounded-md border px-2.5 py-1 text-xs font-semibold transition ${
                      isSelected
                        ? 'border-slate-900 bg-slate-900 text-white'
                        : f.verified
                          ? 'border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100'
                          : 'border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-100'
                    }`}
                  >
                    {f.form_code} ({f.section}) · {f.verified ? 'Hazır' : 'Eksik'}
                  </button>
                );
              })}
              <button
                type="button"
                data-testid="raw-form-tab-SD_WORKSPACE"
                onClick={() => {
                  setActiveFormCode('SD_WORKSPACE');
                  setError('');
                  setNotice('');
                }}
                className={`rounded-md border px-3 py-1 text-xs font-semibold transition ${
                  activeFormCode === 'SD_WORKSPACE'
                    ? 'border-indigo-900 bg-indigo-900 text-white'
                    : 'border-indigo-300 bg-indigo-50 text-indigo-950 hover:bg-indigo-100'
                }`}
              >
                SD Alanları & Ekler ({sdWs?.study_director_name || 'SD'})
              </button>
            </div>
            {((reportSources.tbd_fields || []).length > 0 || (reportSources.missing_sources || []).length > 0) && (
              <div data-testid="missing-report-sources" className="rounded-md border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-950">
                <p className="font-semibold">
                  Kalan TBD Alanları ve Gereken Kaynaklar (Word taslağında kaynağı henüz bulunmayan bu alanlar TBD bırakılır; ilgili satırdan doğrudan alana geçebilirsiniz):
                </p>
                {(reportSources.tbd_fields || []).length > 0 ? (
                  <div className="mt-1.5 overflow-x-auto max-h-56 overflow-y-auto">
                    <table data-testid="remaining-tbd-table" className="w-full text-left text-xs border border-amber-200 bg-white/80">
                      <thead className="bg-amber-100/80 text-amber-950 sticky top-0">
                        <tr>
                          <th className="p-1.5 font-semibold">Rapor Bölümü</th>
                          <th className="p-1.5 font-semibold">TBD Kalan Alan</th>
                          <th className="p-1.5 font-semibold">Sorumlu Rol</th>
                          <th className="p-1.5 font-semibold">Gereken Doğrulanmış Kaynak / Teyit</th>
                          <th className="p-1.5 font-semibold">İşlem</th>
                        </tr>
                      </thead>
                      <tbody>
                        {reportSources.tbd_fields.map((item, idx) => (
                          <tr key={`${item.section}-${item.field}-${idx}`} className="border-t border-amber-200">
                            <td className="p-1.5 font-medium whitespace-nowrap">{item.section}</td>
                            <td className="p-1.5 font-semibold">{item.field}</td>
                            <td className="p-1.5 whitespace-nowrap">{item.responsible || 'Çalışma Direktörü (SD)'}</td>
                            <td className="p-1.5">{item.required_source}</td>
                            <td className="p-1.5 whitespace-nowrap">
                              <button
                                type="button"
                                data-testid={`jump-to-tbd-${idx}`}
                                onClick={() => jumpToTbdField(item)}
                                className="rounded border border-amber-400 bg-amber-100 px-2 py-0.5 font-semibold text-amber-950 hover:bg-amber-200"
                              >
                                İlgili Alana Git →
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <ul className="mt-1 list-disc pl-4 space-y-0.5">
                    {reportSources.missing_sources.map(item => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </div>
        )}

        {activeFormCode !== 'RAW_VERIFICATION' && activeFormCode !== 'SD_WORKSPACE' && (
          <form onSubmit={readFile} className="my-4 flex flex-wrap items-end gap-2">
            <label className="text-sm font-medium text-slate-800">
              {activeFormCode === 'STUDY_PLAN'
                ? `${activeFormSpec?.label || 'Nihai Çalışma Planı'} (.doc / .docx / .pdf)`
                : activeFormSpec
                  ? `${activeFormSpec.label} PDF`
                  : 'FM.084 PDF'}
              <input
                type="file"
                accept={
                  activeFormCode === 'STUDY_PLAN'
                    ? '.doc,.docx,.pdf,application/msword,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/pdf'
                    : '.pdf,application/pdf'
                }
                className="mt-1 block max-w-full text-sm"
                disabled={Boolean(pending)}
                onChange={e => {
                  setFile(e.target.files?.[0] || null);
                  setError('');
                  setNotice('');
                }}
              />
            </label>
            <button className={buttonClass} disabled={!file || Boolean(pending)}>Yükle ve oku</button>
            {fileUrl && activeFormCode === 'FM084' && (
              <a href={fileUrl} target="_blank" rel="noreferrer" className={buttonClass}>PDF’yi aç</a>
            )}
          </form>
        )}

        {pending && <p role="status" className="mb-3 text-sm text-slate-600">{pending}</p>}
        {error && <p role="alert" className="mb-3 rounded-md bg-red-50 p-2 text-sm text-red-800">{error}</p>}
        {notice && <p role="status" className="mb-3 rounded-md bg-emerald-50 p-2 text-sm text-emerald-800">{notice}</p>}

        {activeFormCode === 'SD_WORKSPACE' && sdWs && (
          <div data-testid="sd-workspace-panel" className="my-4 space-y-4">
            <div className="rounded-lg border border-indigo-200 bg-indigo-50/70 p-3 text-xs text-indigo-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-bold">Çalışma Direktörü (SD) Çalışma ve Onay Alanı</span>
                  {' · '}Çalışma: <strong>{sdWs.study_code}</strong>
                  {' · '}Atanmış SD: <strong>{sdWs.study_director_name}</strong>
                </div>
                <div>
                  Nihai Çalışma Planı:{' '}
                  {sdWs.study_plan_linked ? (
                    <span className="rounded bg-emerald-100 px-2 py-0.5 font-semibold text-emerald-900">
                      Bağlı ({sdWs.study_plan_filename})
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setActiveFormCode('STUDY_PLAN')}
                      className="rounded border border-indigo-300 bg-white px-2 py-0.5 font-semibold text-indigo-900 hover:bg-indigo-100"
                    >
                      STUDY_PLAN Sekmesinden Plan Bağla →
                    </button>
                  )}
                </div>
              </div>
              <p className="mt-1 text-indigo-900">
                Bu bölümdeki alanlar yalnızca çalışmanın yetkili Çalışma Direktörü tarafından dayanağıyla birlikte kaydedilebilir. Kaydedilen değerler pencere kapatılıp açıldığında korunur ve <strong>Word İndir (.docx)</strong> çıktısına doğrudan aktarılır.
              </p>
            </div>


            <div data-sd-field="sponsor_address" className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="font-semibold text-slate-900">
                1. Kapak Sayfası & Bölüm 4 — Sponsor Unvanı ve Adresi
                {sdWs.has_sponsor_conflict && (
                  <span className="ml-2 rounded bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900">
                    Kaynaklar Arası Sponsor Ayrışması Var — SD Seçimi Gerekli
                  </span>
                )}
              </div>
              {(sdWs.sponsor_candidates || []).length > 0 && (
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {sdWs.sponsor_candidates.map((cand, i) => (
                    <div key={i} className="rounded border border-slate-200 bg-slate-50 p-2 text-xs">
                      <div className="font-semibold text-slate-800">{cand.document} · {cand.role}</div>
                      <div className="mt-0.5 text-slate-700"><strong>Unvan:</strong> {cand.sponsor_name}</div>
                      <div className="text-slate-700"><strong>Adres:</strong> {cand.sponsor_address}</div>
                      <button
                        type="button"
                        data-testid={`select-sponsor-candidate-${cand.source_key}`}
                        onClick={() => applySdPreset({
                          sponsor_name: { value: cand.sponsor_name, basis: `${cand.document} — ${cand.role}` },
                          sponsor_address: { value: cand.sponsor_address, basis: `${cand.document} — ${cand.role}` },
                        })}
                        className="mt-1.5 rounded border border-slate-300 bg-white px-2 py-1 font-semibold text-slate-800 hover:bg-slate-100"
                      >
                        Bu Sponsor Kaydını Seç
                      </button>
                    </div>
                  ))}
                </div>
              )}
              <div className="mt-2 grid gap-2 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Sponsor Unvanı</label>
                  <input
                    data-testid="sd-input-sponsor_name"
                    className={inputClass}
                    value={sdDraft.sponsor_name?.value || ''}
                    onChange={e => changeSdField('sponsor_name', 'value', e.target.value)}
                    placeholder="Sponsor unvanı"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Sponsor Adresi</label>
                  <input
                    data-testid="sd-input-sponsor_address"
                    className={inputClass}
                    value={sdDraft.sponsor_address?.value || ''}
                    onChange={e => changeSdField('sponsor_address', 'value', e.target.value)}
                    placeholder="Sponsor adresi"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Dayanak / Kaynak Belge</label>
                  <input
                    data-testid="sd-basis-sponsor_address"
                    className={inputClass}
                    value={sdDraft.sponsor_address?.basis || ''}
                    onChange={e => {
                      changeSdField('sponsor_address', 'basis', e.target.value);
                      changeSdField('sponsor_name', 'basis', e.target.value);
                    }}
                    placeholder="Örn. TIIS Sayfa 1 Sponsor Bilgileri"
                  />
                </div>
              </div>
              {renderSdAuditMeta('sponsor_address')}
            </div>


            <div data-sd-field="intended_use_en" className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="font-semibold text-slate-900">2. Bölüm 6.1 (Table 9) — Intended Use (Ürünün İngilizce Kullanım Amacı)</div>
              <div className="mt-1 grid gap-2 rounded bg-slate-50 p-2 text-xs text-slate-700 sm:grid-cols-2">
                <div>
                  <strong>Ham Türkçe Kaynak (TIIS):</strong>{' '}
                  <span data-testid="intended-use-raw-tr" className="font-mono">{sdWs.intended_use_info?.raw_tr || 'TBD'}</span>
                </div>
                <div>
                  <strong>Nihai Çalışma Planı İngilizce Kaynak:</strong>{' '}
                  <span data-testid="intended-use-plan-en" className="font-mono">{sdWs.intended_use_info?.plan_en || 'Plan bağlanmadı (TBD)'}</span>
                </div>
              </div>
              {sdWs.intended_use_info?.suggested_en && (
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded border border-indigo-200 bg-indigo-50/60 p-2 text-xs">
                  <div>
                    <strong>İngilizce Öneri:</strong> <em>{sdWs.intended_use_info.suggested_en}</em>
                  </div>
                  <button
                    type="button"
                    data-testid="approve-suggestion-intended_use_en"
                    onClick={() => applySdPreset({
                      intended_use_en: {
                        value: sdWs.intended_use_info.suggested_en,
                        basis: sdWs.intended_use_info.plan_en && sdWs.intended_use_info.plan_en !== 'TBD'
                          ? `${sdWs.study_plan_filename || 'Nihai Çalışma Planı'} Bölüm 5.1 Intended Use`
                          : 'TIIS Türkçe kullanım amacı kaydının SD onaylı İngilizce karşılığı',
                      },
                    })}
                    className="rounded border border-indigo-300 bg-white px-2.5 py-1 font-semibold text-indigo-900 hover:bg-indigo-100"
                  >
                    İngilizce Öneriyi Onayla
                  </button>
                </div>
              )}
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Rapora Yazılacak İngilizce Intended Use</label>
                  <input
                    data-testid="sd-input-intended_use_en"
                    className={inputClass}
                    value={sdDraft.intended_use_en?.value || ''}
                    onChange={e => changeSdField('intended_use_en', 'value', e.target.value)}
                    placeholder="The syringe is intended for use during the PRP procedure."
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Dayanak / Kaynak</label>
                  <input
                    data-testid="sd-basis-intended_use_en"
                    className={inputClass}
                    value={sdDraft.intended_use_en?.basis || ''}
                    onChange={e => changeSdField('intended_use_en', 'basis', e.target.value)}
                    placeholder="Nihai Çalışma Planı Bölüm 5.1 veya TIIS SD İngilizce Onayı"
                  />
                </div>
              </div>
              {renderSdAuditMeta('intended_use_en')}
            </div>


            <div data-sd-field="study_initiation_date" className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="font-semibold text-slate-900">
                3. Bölüm 4 (Table 7) & Bölüm 2 — Study Initiation Date, Study Completion Date ve SD İmza Tarihi
              </div>
              <p className="mt-0.5 text-xs text-slate-600">
                Study Initiation Date için Nihai Çalışma Planı SD imza kaydı, Study Completion Date için Nihai Rapor SD imza kaydı esas alınır. Deney başlangıç/bitiş veya planlanan tarihlerle karıştırılmaz.
              </p>
              {(sdWs.initiation_date_candidates || []).length > 0 && (
                <div className="mt-2 flex flex-wrap gap-2">
                  {sdWs.initiation_date_candidates.map((c, idx) => (
                    <button
                      key={idx}
                      type="button"
                      data-testid={`select-init-date-${idx}`}
                      onClick={() => applySdPreset({
                        study_initiation_date: { value: c.date, basis: c.source },
                      })}
                      className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                    >
                      {c.date} ({c.source}) Seç
                    </button>
                  ))}
                </div>
              )}
              <div className="mt-2 grid gap-2 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Study Initiation Date (Plan SD İmza Tarihi)</label>
                  <input
                    data-testid="sd-input-study_initiation_date"
                    className={inputClass}
                    value={sdDraft.study_initiation_date?.value || ''}
                    onChange={e => changeSdField('study_initiation_date', 'value', e.target.value)}
                    placeholder="GG.AA.YYYY (Örn. 15.09.2026)"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Initiation Date Dayanağı</label>
                  <input
                    data-testid="sd-basis-study_initiation_date"
                    className={inputClass}
                    value={sdDraft.study_initiation_date?.basis || ''}
                    onChange={e => changeSdField('study_initiation_date', 'basis', e.target.value)}
                    placeholder="Nihai Çalışma Planı Bölüm 25 SD İmza Kaydı"
                  />
                </div>
              </div>
              {renderSdAuditMeta('study_initiation_date')}

              <div data-sd-field="study_completion_date" className="mt-3 grid gap-2 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Study Completion Date (Nihai Rapor SD İmza Tarihi)</label>
                  <input
                    data-testid="sd-input-study_completion_date"
                    className={inputClass}
                    value={sdDraft.study_completion_date?.value || ''}
                    onChange={e => changeSdField('study_completion_date', 'value', e.target.value)}
                    placeholder="Taslakta boş/TBD bırakılabilir"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Completion Date Dayanağı</label>
                  <input
                    data-testid="sd-basis-study_completion_date"
                    className={inputClass}
                    value={sdDraft.study_completion_date?.basis || ''}
                    onChange={e => changeSdField('study_completion_date', 'basis', e.target.value)}
                    placeholder="Nihai Rapor (Final Study Report) SD İmza Kaydı"
                  />
                </div>
              </div>
              {renderSdAuditMeta('study_completion_date')}

              <div data-sd-field="sd_signature_date" className="mt-3 grid gap-2 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Bölüm 2 (Table 1) — SD Beyan İmza Tarihi</label>
                  <input
                    data-testid="sd-input-sd_signature_date"
                    className={inputClass}
                    value={sdDraft.sd_signature_date?.value || ''}
                    onChange={e => changeSdField('sd_signature_date', 'value', e.target.value)}
                    placeholder="Taslakta boş/TBD bırakılabilir"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">SD Beyan İmza Dayanağı</label>
                  <input
                    data-testid="sd-basis-sd_signature_date"
                    className={inputClass}
                    value={sdDraft.sd_signature_date?.basis || ''}
                    onChange={e => changeSdField('sd_signature_date', 'basis', e.target.value)}
                    placeholder="Bölüm 2 SD GLP Uyum Beyanı İmza Kaydı"
                  />
                </div>
              </div>
              {renderSdAuditMeta('sd_signature_date')}
            </div>


            <div data-sd-field="prep_hours_before_dosing" className="rounded-lg border border-slate-200 p-3 text-sm">
              <div className="font-semibold text-slate-900">
                4. Bölüm 10.5 — Tıraş–Uygulama Aralığı (Preparation of animals) & Bölüm 10.3 — Ekstrakt Kullanım Süresi
              </div>
              <div className="mt-1 rounded bg-slate-50 p-2 text-xs text-slate-700">
                <div>
                  <strong>FM.219 Kırpma Kayıtları:</strong>{' '}
                  {(sdWs.prep_interval_info?.clipping_records || []).join(' · ') || 'FM.219 yüklenmedi'}
                </div>
                <div>
                  <strong>FM.219 Uygulama Tarihi:</strong> {sdWs.prep_interval_info?.dosing_date || 'TBD'}
                  {' · '}<strong>Hesaplanan Öneri:</strong> {sdWs.prep_interval_info?.suggested_hours || 'Fiilî uygulama saati bekleniyor (TBD)'}
                </div>
              </div>
              <div className="mt-2 grid gap-2 sm:grid-cols-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Fiilî Uygulama Saati (Opsiyonel)</label>
                  <input
                    data-testid="sd-input-dosing_clock_time"
                    className={inputClass}
                    value={sdDraft.dosing_clock_time?.value || ''}
                    onChange={e => changeSdField('dosing_clock_time', 'value', e.target.value)}
                    placeholder="Örn. 09:10"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Bölüm 10.5 Tıraş–Uygulama Süresi</label>
                  <input
                    data-testid="sd-input-prep_hours_before_dosing"
                    className={inputClass}
                    value={sdDraft.prep_hours_before_dosing?.value || ''}
                    onChange={e => changeSdField('prep_hours_before_dosing', 'value', e.target.value)}
                    placeholder="Örn. 17 hours (Doğrulanmadıysa boş bırakın)"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">Tıraş–Uygulama Süresi Dayanağı</label>
                  <input
                    data-testid="sd-basis-prep_hours_before_dosing"
                    className={inputClass}
                    value={sdDraft.prep_hours_before_dosing?.basis || ''}
                    onChange={e => {
                      changeSdField('prep_hours_before_dosing', 'basis', e.target.value);
                      changeSdField('dosing_clock_time', 'basis', e.target.value);
                    }}
                    placeholder="FM.219 kırpma saati (16:00-16:12) ve uygulama kaydı"
                  />
                </div>
              </div>
              {renderSdAuditMeta('prep_hours_before_dosing')}

              <div data-sd-field="extract_usage_window" className="mt-3 border-t border-slate-200 pt-2">
                <div className="text-xs text-slate-700">
                  <strong>Bölüm 10.3 (P[241]) Ekstraksiyon Bitişi (FM.225):</strong>{' '}
                  {sdWs.extract_usage_info?.extraction_end_date || 'TBD'} {sdWs.extract_usage_info?.extraction_end_time || ''}
                  {' · '}<em>(Kaynak olmadan şablondaki &ldquo;24 minutes&rdquo; rapora taşınmaz, yalnızca doğrulanmış kayıt varsa yazılır)</em>
                </div>
                <div className="mt-1.5 grid gap-2 sm:grid-cols-2">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">Ekstrakt Kullanım Süresi (used within X of preparation)</label>
                    <input
                      data-testid="sd-input-extract_usage_window"
                      className={inputClass}
                      value={sdDraft.extract_usage_window?.value || ''}
                      onChange={e => changeSdField('extract_usage_window', 'value', e.target.value)}
                      placeholder="Örn. 24 minutes (Doğrulanmadıysa boş bırakın)"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">Ekstrakt Kullanım Süresi Dayanağı</label>
                    <input
                      data-testid="sd-basis-extract_usage_window"
                      className={inputClass}
                      value={sdDraft.extract_usage_window?.basis || ''}
                      onChange={e => changeSdField('extract_usage_window', 'basis', e.target.value)}
                      placeholder="FM.225 bitiş saati (10:19) ve uygulama saati kaydı"
                    />
                  </div>
                </div>
                {renderSdAuditMeta('extract_usage_window')}
              </div>
            </div>


            <div className="grid gap-3 sm:grid-cols-2">
              <div data-sd-field="positive_control" className="rounded-lg border border-slate-200 p-3 text-sm">
                <div className="font-semibold text-slate-900">5. Bölüm 6.3 — Pozitif Kontrol Çalışması</div>
                <p className="text-xs text-slate-600">
                  Nihai Çalışma Planı bağlandığında çalışma kodu otomatik çekilir; tarih ve skor için kanıt kaydı gerekir.
                </p>
                <div className="mt-2 space-y-2">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">Pozitif Kontrol Çalışma Kodu</label>
                    <input
                      data-testid="sd-input-positive_control_study_code"
                      className={inputClass}
                      value={sdDraft.positive_control_study_code?.value || ''}
                      onChange={e => changeSdField('positive_control_study_code', 'value', e.target.value)}
                      placeholder="Örn. GLP2026-022"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700">Tamamlanma Tarihi</label>
                      <input
                        data-testid="sd-input-positive_control_completion_date"
                        className={inputClass}
                        value={sdDraft.positive_control_completion_date?.value || ''}
                        onChange={e => changeSdField('positive_control_completion_date', 'value', e.target.value)}
                        placeholder="GG.AA.YYYY"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700">Ortalama Skor</label>
                      <input
                        data-testid="sd-input-positive_control_mean_score"
                        className={inputClass}
                        value={sdDraft.positive_control_mean_score?.value || ''}
                        onChange={e => changeSdField('positive_control_mean_score', 'value', e.target.value)}
                        placeholder="Örn. 4.18"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">Pozitif Kontrol Dayanağı</label>
                    <input
                      data-testid="sd-basis-positive_control"
                      className={inputClass}
                      value={sdDraft.positive_control_study_code?.basis || ''}
                      onChange={e => {
                        changeSdField('positive_control_study_code', 'basis', e.target.value);
                        changeSdField('positive_control_completion_date', 'basis', e.target.value);
                        changeSdField('positive_control_mean_score', 'basis', e.target.value);
                      }}
                      placeholder="Nihai Çalışma Planı Bölüm 5.3 / GLP2026-022 Rapor Kaydı"
                    />
                  </div>
                </div>
                {renderSdAuditMeta('positive_control_study_code')}
              </div>

              <div data-sd-field="study_plan_amendment" className="rounded-lg border border-slate-200 p-3 text-sm">
                <div className="font-semibold text-slate-900">6. Bölüm 17 — Çalışma Planı Değişikliği (Amendment)</div>
                <p className="text-xs text-slate-600">
                  Kaynak veya açık SD teyidi yoksa Word’de TBD kalır.
                </p>
                <div className="mt-2">
                  <button
                    type="button"
                    data-testid="confirm-no-amendments-btn"
                    onClick={() => applySdPreset({
                      no_study_plan_amendments_confirmed: { value: 'true', basis: 'Çalışma Direktörü (SD) plan değişikliği yapılmadığı teyidi' },
                      study_plan_amendment: { value: 'No amendments were made to the study plan.', basis: 'Çalışma Direktörü (SD) plan değişikliği yapılmadığı teyidi' },
                    })}
                    className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                  >
                    Değişiklik Yapılmadığını Teyit Et (No amendments were made)
                  </button>
                </div>
                <div className="mt-2 space-y-2">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">Bölüm 17 Metni</label>
                    <input
                      data-testid="sd-input-study_plan_amendment"
                      className={inputClass}
                      value={sdDraft.study_plan_amendment?.value || ''}
                      onChange={e => changeSdField('study_plan_amendment', 'value', e.target.value)}
                      placeholder="No amendments were made to the study plan."
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700">Dayanak</label>
                    <input
                      data-testid="sd-basis-study_plan_amendment"
                      className={inputClass}
                      value={sdDraft.study_plan_amendment?.basis || ''}
                      onChange={e => changeSdField('study_plan_amendment', 'basis', e.target.value)}
                      placeholder="Çalışma Direktörü (SD) çalışma dosyası inceleme teyidi"
                    />
                  </div>
                </div>
                {renderSdAuditMeta('study_plan_amendment')}

                <div data-sd-field="study_deviations" className="mt-3 border-t border-slate-200 pt-2">
                  <div className="font-semibold text-slate-900">6b. Bölüm 18 — Çalışma Planından Sapmalar (Deviations)</div>
                  <p className="text-xs text-slate-600">
                    Sapma kaydı veya yetkili SD teyidi yoksa Word’de TBD kalır (&ldquo;No deviations were observed&rdquo; yalnızca teyit edildiğinde yazılır).
                  </p>
                  <div className="mt-1.5">
                    <button
                      type="button"
                      data-testid="confirm-no-deviations-btn"
                      onClick={() => applySdPreset({
                        no_study_deviations_confirmed: { value: 'true', basis: 'Çalışma Direktörü (SD) çalışma süresince sapma görülmediği teyidi' },
                        study_deviations: { value: 'No deviations were observed during the Study period.', basis: 'Çalışma Direktörü (SD) çalışma süresince sapma görülmediği teyidi' },
                      })}
                      className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-100"
                    >
                      Sapma Görülmediğini Teyit Et (No deviations were observed)
                    </button>
                  </div>
                  <div className="mt-2 grid gap-2 sm:grid-cols-2">
                    <input
                      data-testid="sd-input-study_deviations"
                      className={inputClass}
                      value={sdDraft.study_deviations?.value || ''}
                      onChange={e => changeSdField('study_deviations', 'value', e.target.value)}
                      placeholder="No deviations were observed during the Study period."
                    />
                    <input
                      data-testid="sd-basis-study_deviations"
                      className={inputClass}
                      value={sdDraft.study_deviations?.basis || ''}
                      onChange={e => changeSdField('study_deviations', 'basis', e.target.value)}
                      placeholder="Dayanak: Çalışma Direktörü (SD) sapma kontrol teyidi"
                    />
                  </div>
                  {renderSdAuditMeta('study_deviations')}
                </div>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div data-sd-field="monitoring_scientist" className="rounded-lg border border-slate-200 p-3 text-sm">
                <div className="font-semibold text-slate-900">7. Bölüm 20 — Monitoring Scientist (Sponsor Temsilcisi)</div>
                <p className="text-xs text-slate-600">
                  Nihai Çalışma Planı (Bölüm 23) bağlandığında otomatik doldurulur.
                </p>
                <div className="mt-2 space-y-2">
                  <input
                    data-testid="sd-input-monitoring_scientist_name"
                    className={inputClass}
                    value={sdDraft.monitoring_scientist_name?.value || ''}
                    onChange={e => changeSdField('monitoring_scientist_name', 'value', e.target.value)}
                    placeholder="Ad Soyad (Örn. Onur YÜCEL)"
                  />
                  <input
                    data-testid="sd-input-monitoring_scientist_email"
                    className={inputClass}
                    value={sdDraft.monitoring_scientist_email?.value || ''}
                    onChange={e => changeSdField('monitoring_scientist_email', 'value', e.target.value)}
                    placeholder="E-posta (Örn. info@tanyelmedikal.com)"
                  />
                  <input
                    data-testid="sd-input-monitoring_scientist_phone"
                    className={inputClass}
                    value={sdDraft.monitoring_scientist_phone?.value || ''}
                    onChange={e => changeSdField('monitoring_scientist_phone', 'value', e.target.value)}
                    placeholder="Telefon (Örn. +90 505 748 42 54)"
                  />
                  <input
                    data-testid="sd-basis-monitoring_scientist"
                    className={inputClass}
                    value={sdDraft.monitoring_scientist_name?.basis || ''}
                    onChange={e => {
                      changeSdField('monitoring_scientist_name', 'basis', e.target.value);
                      changeSdField('monitoring_scientist_email', 'basis', e.target.value);
                      changeSdField('monitoring_scientist_phone', 'basis', e.target.value);
                    }}
                    placeholder="Dayanak: Nihai Çalışma Planı Bölüm 23"
                  />
                </div>
                {renderSdAuditMeta('monitoring_scientist_name')}
              </div>

              <div data-sd-field="sd_contact" className="rounded-lg border border-slate-200 p-3 text-sm">
                <div className="font-semibold text-slate-900">8. Bölüm 5 (Table 8) — SD İletişimi & Doğrulanmış Çalışma Personeli</div>
                <p className="text-xs text-slate-600">
                  Genel rol etiketleri (&ldquo;In Vivo Teknisyeni 1&rdquo; vb.) rapora yazılmaz; yalnızca doğrulanmış gerçek personel adları yazılır.
                </p>
                <div className="mt-2 space-y-2">
                  <div className="grid grid-cols-2 gap-2">
                    <input
                      data-testid="sd-input-sd_phone"
                      className={inputClass}
                      value={sdDraft.sd_phone?.value || ''}
                      onChange={e => changeSdField('sd_phone', 'value', e.target.value)}
                      placeholder="SD Telefon"
                    />
                    <input
                      data-testid="sd-input-sd_email"
                      className={inputClass}
                      value={sdDraft.sd_email?.value || ''}
                      onChange={e => changeSdField('sd_email', 'value', e.target.value)}
                      placeholder="SD E-posta"
                    />
                  </div>
                  <div data-sd-field="study_personnel_names">
                    <input
                      data-testid="sd-input-study_personnel_names"
                      className={inputClass}
                      value={sdDraft.study_personnel_names?.value || ''}
                      onChange={e => changeSdField('study_personnel_names', 'value', e.target.value)}
                      placeholder="Fiilen çalışan personel ad(lar)ı (Örn. Burcu Suvari)"
                    />
                  </div>
                  <input
                    data-testid="sd-basis-study_personnel_names"
                    className={inputClass}
                    value={sdDraft.study_personnel_names?.basis || sdDraft.sd_phone?.basis || ''}
                    onChange={e => {
                      changeSdField('study_personnel_names', 'basis', e.target.value);
                      changeSdField('sd_phone', 'basis', e.target.value);
                      changeSdField('sd_email', 'basis', e.target.value);
                    }}
                    placeholder="Dayanak: FM.225 / FM.084 uygulayıcı imza kaydı ve SD profili"
                  />
                </div>
                {renderSdAuditMeta('study_personnel_names')}
              </div>
            </div>


            <div data-sd-field="water_analysis_applicable" className="rounded-lg border border-slate-200 p-3 text-sm">
              <div data-sd-field="feed_analysis_applicable">
                <div className="font-semibold text-slate-900">9. Çizimler ve Ekler (Figure-1, Appendix-2 Su Analizi, Appendix-3 Yem Analizi)</div>
                <p className="text-xs text-slate-600">
                  Figure-1 şablondaki özgün yerleşim çizimi ve açıklamasıyla raporda korunur. Su ve yem analizi ekleri yalnızca bu çalışmaya uygulanabilirliği doğrulandığında Word dosyasına eklenir ve Table 11’deki &ldquo;attached&rdquo; ifadesi yalnızca ek gerçekten belgedeyken üretilir.
                </p>
                <div className="mt-2 grid gap-2 sm:grid-cols-3 text-xs">
                  <div className="rounded border border-emerald-200 bg-emerald-50 p-2 text-emerald-950">
                    <strong>Figure-1 (Table 13):</strong> Mevcut (Arrangement of the Injection Sites — ISO 10993-23)
                  </div>
                  <div className="rounded border border-slate-200 bg-slate-50 p-2">
                    <label className="flex items-center gap-2 font-semibold text-slate-800">
                      <input
                        type="checkbox"
                        data-testid="sd-checkbox-water_analysis_applicable"
                        checked={sdDraft.water_analysis_applicable?.value === 'true'}
                        onChange={e => changeSdField('water_analysis_applicable', 'value', e.target.checked ? 'true' : 'false')}
                      />
                      Appendix-2: Su Analizi Raporunu Ekle
                    </label>
                    <input
                      data-testid="sd-basis-water_analysis_applicable"
                      className={`${inputClass} mt-1`}
                      value={sdDraft.water_analysis_applicable?.basis || ''}
                      onChange={e => changeSdField('water_analysis_applicable', 'basis', e.target.value)}
                      placeholder="Dayanak: Su analizi raporu tarih/geçerlilik teyidi"
                    />
                  </div>
                  <div className="rounded border border-slate-200 bg-slate-50 p-2">
                    <label className="flex items-center gap-2 font-semibold text-slate-800">
                      <input
                        type="checkbox"
                        data-testid="sd-checkbox-feed_analysis_applicable"
                        checked={sdDraft.feed_analysis_applicable?.value === 'true'}
                        onChange={e => changeSdField('feed_analysis_applicable', 'value', e.target.checked ? 'true' : 'false')}
                      />
                      Appendix-3: Yem Analizi Raporunu Ekle
                    </label>
                    <input
                      data-testid="sd-basis-feed_analysis_applicable"
                      className={`${inputClass} mt-1`}
                      value={sdDraft.feed_analysis_applicable?.basis || ''}
                      onChange={e => changeSdField('feed_analysis_applicable', 'basis', e.target.value)}
                      placeholder="Dayanak: Yem analizi sertifikası lot/geçerlilik teyidi"
                    />
                  </div>
                </div>
                {renderSdAuditMeta('water_analysis_applicable')}
                {renderSdAuditMeta('feed_analysis_applicable')}
              </div>
            </div>


            <div className="rounded-lg border border-indigo-200 bg-white p-3 text-sm space-y-3">
              <div>
                <div className="font-semibold text-slate-900">
                  10. Bilimsel Yorum ve Sonuç Doğrulama Alanları (&ldquo;SD dolduracak&rdquo; / &ldquo;SD doğrulayacak&rdquo;)
                </div>
                <p className="text-xs text-slate-600">
                  Bu alanlar kaynak verilerle birlikte öneri olarak sunulur. Çalışma Direktörü (SD) onayladığında Word raporuna yazılır; çalışmanın skor veya tartım verileri sonradan değişirse önceki onay geçmişte saklanır ve metin yeniden incelemeye açılır.
                </p>
              </div>

              {[
                {
                  key: 'sd_mortality_clinical_interpretation',
                  title: 'Bölüm 13.1 & 13.2 — Mortalite ve Klinik Gözlem Yorumu (FM.090 / FM.091)',
                  defaultBasis: 'FM.090 ve FM.091 doğrulanmış klinik gözlem kayıtları SD bilimsel değerlendirmesi',
                },
                {
                  key: 'sd_body_weight_interpretation',
                  title: 'Bölüm 13.3 — Vücut Ağırlığı Değişimi Fizyolojik Yorumu (FM.084)',
                  defaultBasis: 'FM.084 doğrulanmış tartım tablosu SD fizyolojik değerlendirmesi',
                },
                {
                  key: 'sd_dermal_toxicological_interpretation',
                  title: `Bölüm 13.4 — Dermal Gözlem Toksikolojik Yorumu (Polar: ${sdWs.skin_scores_summary?.final_polar_score ?? 'TBD'} [${sdWs.skin_scores_summary?.polar_interpretation ?? 'TBD'}] / Non-polar: ${sdWs.skin_scores_summary?.final_nonpolar_score ?? 'TBD'} [${sdWs.skin_scores_summary?.nonpolar_interpretation ?? 'TBD'}])`,
                  defaultBasis: 'FM.180 ve FM.177 doğrulanmış dermal skorların ISO 10993-23 kriterine göre SD değerlendirmesi',
                },
                {
                  key: 'sd_conclusion_verification',
                  title: 'Bölüm 15 — Conclusion (Nihai Sonuç Yargısı SD Doğrulaması)',
                  defaultBasis: 'Bölüm 15 Nihai Sonuç yargısının doğrulanmış Polar ve Non-polar skorlarla SD onayı',
                },
              ].map(({ key, title, defaultBasis }) => {
                const rec = savedSdFields[key] || {};
                const suggested = rec.suggested_value || '';
                return (
                  <div key={key} data-sd-field={key} className="rounded border border-slate-200 p-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-800">{title}</span>
                      {suggested && (
                        <button
                          type="button"
                          data-testid={`approve-suggestion-${key}`}
                          onClick={() => applySdPreset({
                            [key]: {
                              value: suggested,
                              basis: sdDraft[key]?.basis || defaultBasis,
                            },
                          })}
                          className="rounded border border-indigo-300 bg-indigo-50 px-2.5 py-1 text-xs font-semibold text-indigo-900 hover:bg-indigo-100"
                        >
                          Öneriyi Onayla ve Kopyala
                        </button>
                      )}
                    </div>
                    {suggested && (
                      <div className="mt-1 rounded bg-slate-50 p-1.5 text-xs text-slate-700">
                        <strong>Kaynak Veriye Dayalı Öneri:</strong> <em>{suggested}</em>
                      </div>
                    )}
                    <div className="mt-2 grid gap-2 sm:grid-cols-3">
                      <div className="sm:col-span-2">
                        <textarea
                          rows={2}
                          data-testid={`sd-input-${key}`}
                          className={inputClass}
                          value={sdDraft[key]?.value || ''}
                          onChange={e => changeSdField(key, 'value', e.target.value)}
                          placeholder="Çalışma Direktörü bilimsel yorumu / doğrulaması"
                        />
                      </div>
                      <div>
                        <input
                          data-testid={`sd-basis-${key}`}
                          className={inputClass}
                          value={sdDraft[key]?.basis || ''}
                          onChange={e => changeSdField(key, 'basis', e.target.value)}
                          placeholder="Dayanak (Zorunlu)"
                        />
                      </div>
                    </div>
                    {renderSdAuditMeta(key)}
                  </div>
                );
              })}
            </div>


            <div data-sd-field="qa_statement" className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
              <div data-sd-field="tfm_statement">
                <div className="font-semibold text-slate-900">11. Diğer Rollerin Sorumluluğundaki Alanlar (Rol Ayrımı)</div>
                <p className="mt-1">
                  • <strong>Bölüm 3 (Table 3) Quality Assurance Statement:</strong> Yalnızca <strong>Kalite Güvence (QA) Sorumlusu</strong> tarafından kendi denetim ve imza kaydıyla doldurulur.<br />
                  • <strong>Bölüm 3.1 (Table 5) Certificate of Affirmation:</strong> Yalnızca <strong>Test Tesisi Yönetimi (TFM)</strong> tarafından kendi imza kaydıyla doldurulur.<br />
                  Çalışma Direktörü (SD) diğer roller adına onay veremez; kaynağı bulunmayan QA ve TFM alanları taslakta <code>TBD</code> olarak korunur.
                </p>
              </div>
            </div>
          </div>
        )}

        {activeFormCode !== 'FM084' && activeFormCode !== 'SD_WORKSPACE' && activeFormSpec && (
          <div className="mb-4 rounded-lg border border-slate-200 p-3 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
              <span className="font-semibold text-slate-900">{activeFormSpec.label} → {activeFormSpec.section_title}</span>
              <span className={`text-xs font-semibold px-2 py-0.5 rounded ${
                activeFormSpec.verified ? 'bg-emerald-100 text-emerald-900' : 'bg-amber-100 text-amber-900'
              }`}>
                {activeFormSpec.verified ? `Yüklendi (${activeFormSpec.filename})` : 'Kaynak Bekleniyor (Word’de TBD)'}
              </span>
            </div>
            {activeFormSpec.rows?.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border border-slate-200">
                  <thead className="bg-slate-100 text-slate-800">
                    <tr>
                      <th className="p-2">Sayfa</th>
                      <th className="p-2">Alan / Hayvan / Gün</th>
                      <th className="p-2">Okunan Değer</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activeFormSpec.rows.map(r => (
                      <tr key={r.id} className="border-t border-slate-200">
                        <td className="p-2 font-mono">Sayfa {r.page}</td>
                        <td className="p-2">
                          {r.label || [r.animal && `Hayvan ${r.animal}`, r.day !== undefined && `Gün ${r.day}`, r.date].filter(Boolean).join(' · ')}
                        </td>
                        <td className="p-2 font-mono">{r.raw}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-xs text-slate-600">
                Bu bölüm için henüz belge yüklenmedi. Yukarıdan ilgili dosyayı seçip <strong>Yükle ve oku</strong> düğmesine basın.
              </p>
            )}
          </div>
        )}

        {activeFormCode === 'FM084' && source && <>
          <p className="mb-2 text-sm text-slate-600">
            Her hücreyi PDF ile karşılaştır. Gün, tartım tarihi veya ağırlığı değiştirdiğinde ya da hücreyi hariç bıraktığında kontrol notu ekle ve kaydet.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-100 text-slate-800">
                <tr>{['Kaynak', 'Ham okuma', 'Gün', 'Tartım tarihi', 'Ağırlık (g)', 'Karar', 'Kontrol notu'].map(text =>
                  <th key={text} scope="col" className="px-2 py-2">{text}</th>)}</tr>
              </thead>
              <tbody>{source.rows.map(row => {
                const d = decisions[row.id] || {
                  id: row.id, choice: '', day: String(row.day ?? ''), date: row.date || '', weight_g: row.weight_g || '', note: '',
                };
                const label = `Hayvan ${row.animal}, gün ${row.day}, PDF sayfa ${row.page}`;
                const normDay = String(d.day ?? '').trim().replace(/\u2212|\u2013|\u2014/g, '-');
                const isModified =
                  normDay !== String(row.day) ||
                  normalizeDateInput(d.date) !== String(row.date) ||
                  String(d.weight_g ?? '').trim() !== String(row.weight_g || '');
                const needsNote =
                  d.choice === 'exclude' ||
                  (d.choice === 'include' && (row.state !== 'readable' || isModified));

                return <tr key={row.id} className="border-b border-slate-200 align-top">
                  <td className="min-w-28 p-2">
                    <a className="font-medium text-blue-700 underline" href={fileUrl ? `${fileUrl}#page=${row.page}` : `#page=${row.page}`} target="_blank" rel="noreferrer">
                      Sayfa {row.page}
                    </a>
                    <div>Hayvan {row.animal}</div>
                  </td>
                  <td className="min-w-36 p-2">
                    <div className="font-mono font-medium">{row.raw || '—'}</div>
                    <div className="text-xs text-slate-500">Ham: Gün {row.day} · {row.date}</div>
                    <div className={row.state === 'readable' ? 'text-slate-500' : 'font-semibold text-amber-800'}>
                      {statusLabel[row.state]}
                    </div>
                  </td>
                  <td className="w-24 p-2">
                    <input aria-label={`Gün: ${label}`} className={inputClass} inputMode="numeric"
                      disabled={Boolean(pending)} maxLength={6}
                      value={d.day} onChange={e => change(row.id, 'day', e.target.value)} />
                  </td>
                  <td className="min-w-36 p-2">
                    <input type="date" aria-label={`Tarih: ${label}`} className={inputClass}
                      disabled={Boolean(pending)}
                      value={d.date} onChange={e => change(row.id, 'date', e.target.value)} />
                  </td>
                  <td className="w-28 p-2">
                    <input aria-label={`Ağırlık: ${label}`} className={inputClass} inputMode="decimal"
                      disabled={Boolean(pending) || d.choice === 'exclude'} maxLength={16}
                      value={d.weight_g} onChange={e => change(row.id, 'weight_g', e.target.value)} />
                  </td>
                  <td className="min-w-36 p-2">
                    <select aria-label={`Karar: ${label}`} className={inputClass} value={d.choice}
                      disabled={Boolean(pending)} onChange={e => change(row.id, 'choice', e.target.value)}>
                      <option value="">İnceleme bekliyor</option>
                      <option value="include">Doğrula ve ekle</option>
                      <option value="exclude">Hariç bırak</option>
                    </select>
                  </td>
                  <td className="min-w-44 p-2">
                    <textarea aria-label={`Not: ${label}`} className={inputClass} rows={1}
                      disabled={Boolean(pending)} maxLength={500}
                      placeholder={needsNote ? 'Kontrol notu zorunlu' : ''}
                      value={d.note} onChange={e => change(row.id, 'note', e.target.value)} />
                  </td>
                </tr>;
              })}</tbody>
            </table>
          </div>
        </>}

        <div className="mt-4 flex flex-wrap items-center gap-3">
          {activeFormCode === 'FM084' && source && (
            <button type="button" data-testid="fm084-save-btn"
              className={`${buttonClass} bg-blue-700 text-white border-blue-700 hover:bg-blue-800`}
              disabled={!decisionsComplete || Boolean(pending)} onClick={save}>
              Kaydet
            </button>
          )}
          {activeFormCode === 'SD_WORKSPACE' && (
            <button type="button" data-testid="sd-workspace-save-btn"
              className={`${buttonClass} bg-indigo-700 text-white border-indigo-700 hover:bg-indigo-800`}
              disabled={Boolean(pending)} onClick={saveSdWorkspace}>
              SD Alanlarını Kaydet
            </button>
          )}
          <button type="button" data-testid="fm084-download-btn"
            className={`${buttonClass} bg-slate-900 text-white border-slate-900 hover:bg-slate-800`}
            disabled={(activeFormCode === 'FM084' && dirty) || (activeFormCode === 'SD_WORKSPACE' && sdDirty) || Boolean(pending)} onClick={download}>
            Word İndir (.docx)
          </button>
          {((activeFormCode === 'FM084' && dirty && hasSavedReview) || (activeFormCode === 'SD_WORKSPACE' && sdDirty)) && (
            <span className="text-xs text-amber-800">
              Değişiklikleri Word’e aktarmadan önce Kaydet düğmesine basın.
            </span>
          )}
        </div>
      </section>
    </div>
  );
}
