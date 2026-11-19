import React, { useEffect, useState } from 'react';
import {
  getFm084,
  getFm084Pdf,
  getStudyRawForms,
  uploadFm084,
  uploadStudyRawForm,
  saveFm084Review,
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

export default function Fm084Review({ study, onClose }) {
  const [activeFormCode, setActiveFormCode] = useState('FM084');
  const [reportSources, setReportSources] = useState(null);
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
          setReportSources(formsRes?.data || data?.report_sources);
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
            /* PDF önizleme bağlantısı yüklenemezse tablo incelemesi yine devam eder */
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
    setPending('PDF okunuyor…');
    setError('');
    setNotice('');
    try {
      if (activeFormCode === 'FM084') {
        const { data } = await uploadFm084(study.id, file);
        setDecisions(buildDecisionsFromSource(data));
        setSource(data);
        if (data?.report_sources) setReportSources(data.report_sources);
        setDirty(false);
        setNotice('FM.084 okundu. İnceleyip Kaydet düğmesine basın.');
      } else {
        const { data } = await uploadStudyRawForm(study.id, activeFormCode, file);
        if (data?.report_sources) setReportSources(data.report_sources);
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
      if (data?.report_sources) setReportSources(data.report_sources);
      setDecisions(buildDecisionsFromSource(data));
      setDirty(false);
      setNotice('İnceleme kararları kaydedildi.');
    } catch (err) {
      setError(extractError(err, 'İnceleme kararları kaydedilemedi.'));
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
  const anyVerifiedRawForm = Boolean(
    hasSavedReview || (reportSources?.forms || []).some(f => f.verified)
  );
  const activeFormSpec = (reportSources?.forms || []).find(f => f.form_code === activeFormCode);

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/50 p-3 sm:p-6">
      <section role="dialog" aria-modal="true" aria-labelledby="fm084-title"
        className="max-h-[92vh] w-full max-w-6xl overflow-y-auto rounded-xl bg-white p-4 shadow-xl sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="fm084-title" className="text-lg font-semibold text-slate-900">FM.084 ağırlık kaydı ve Draft Report FM Formları</h2>
            <p className="text-sm text-slate-600">
              {study.study_code} · Draft Report (Bölüm 7.2, 7.3, 9, 10.3, 22.1–22.7)
              {source?.filename ? ` · FM.084 Kaynak: ${source.filename}` : ''}
            </p>
          </div>
          <button type="button" className={buttonClass} disabled={Boolean(pending)} onClick={onClose}>Kapat</button>
        </div>

        {reportSources && (
          <div className="mt-4 space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
                Rapor Bölümleri ve Ham Veri Formları (FM)
              </span>
              <span className="text-xs text-slate-600">
                Doğrulanan: {(reportSources.forms || []).filter(f => f.verified).length} / {(reportSources.forms || []).length}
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
            </div>
            {((reportSources.tbd_fields || []).length > 0 || (reportSources.missing_sources || []).length > 0) && (
              <div data-testid="missing-report-sources" className="rounded-md border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-950">
                <p className="font-semibold">
                  Kalan TBD Alanları ve Gereken Kaynaklar (Word taslağında kaynağı henüz bulunmayan bu alanlar TBD bırakılır):
                </p>
                {(reportSources.tbd_fields || []).length > 0 ? (
                  <div className="mt-1.5 overflow-x-auto">
                    <table data-testid="remaining-tbd-table" className="w-full text-left text-xs border border-amber-200 bg-white/80">
                      <thead className="bg-amber-100/80 text-amber-950">
                        <tr>
                          <th className="p-1.5 font-semibold">Rapor Bölümü</th>
                          <th className="p-1.5 font-semibold">TBD Kalan Alan</th>
                          <th className="p-1.5 font-semibold">Gereken Doğrulanmış Kaynak / Teyit</th>
                        </tr>
                      </thead>
                      <tbody>
                        {reportSources.tbd_fields.map((item, idx) => (
                          <tr key={`${item.section}-${item.field}-${idx}`} className="border-t border-amber-200">
                            <td className="p-1.5 font-medium whitespace-nowrap">{item.section}</td>
                            <td className="p-1.5 font-semibold">{item.field}</td>
                            <td className="p-1.5">{item.required_source}</td>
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

        <form onSubmit={readFile} className="my-4 flex flex-wrap items-end gap-2">
          <label className="text-sm font-medium text-slate-800">
            {activeFormSpec ? `${activeFormSpec.label} PDF` : 'FM.084 PDF'}
            <input type="file" accept=".pdf,application/pdf" className="mt-1 block max-w-full text-sm"
              disabled={Boolean(pending)} onChange={e => {
                setFile(e.target.files?.[0] || null);
                setError('');
                setNotice('');
              }} />
          </label>
          <button className={buttonClass} disabled={!file || Boolean(pending)}>Yükle ve oku</button>
          {fileUrl && <a href={fileUrl} target="_blank" rel="noreferrer" className={buttonClass}>PDF’yi aç</a>}
        </form>
        {pending && <p role="status" className="mb-3 text-sm text-slate-600">{pending}</p>}
        {error && <p role="alert" className="mb-3 rounded-md bg-red-50 p-2 text-sm text-red-800">{error}</p>}
        {notice && <p role="status" className="mb-3 rounded-md bg-emerald-50 p-2 text-sm text-emerald-800">{notice}</p>}

        {activeFormCode !== 'FM084' && activeFormSpec && (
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
                Bu bölüm için henüz PDF yüklenmedi. Yukarıdan ilgili PDF dosyasını seçip <strong>Yükle ve oku</strong> düğmesine basın.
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
          <button type="button" data-testid="fm084-download-btn"
            className={`${buttonClass} bg-slate-900 text-white border-slate-900 hover:bg-slate-800`}
            disabled={!anyVerifiedRawForm || (activeFormCode === 'FM084' && dirty) || Boolean(pending)} onClick={download}>
            Word İndir (.docx)
          </button>
          {activeFormCode === 'FM084' && dirty && hasSavedReview && (
            <span className="text-xs text-amber-800">
              Değişiklikleri Word’e aktarmadan önce Kaydet düğmesine basın.
            </span>
          )}
        </div>
      </section>
    </div>
  );
}
