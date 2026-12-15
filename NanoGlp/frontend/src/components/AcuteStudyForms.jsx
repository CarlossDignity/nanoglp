import RawFormCardHeader from './RawFormCardHeader';
import React, { useEffect, useState } from 'react';
import RawSourceImage from './RawSourceImage';
import * as api from '../services/api';
const {
  downloadAcuteSource,
  extractError,
  getAcuteForm,
  getAcuteImage,
  readAcutePage,
  saveAcuteDigital,
  saveAcuteMetadata,
  uploadAcuteSource,
  verifyAcuteForm,
} = api;

const names = {
  FM090: ['Mortalite (Bölüm 22.1)', 'Mortality (Section 22.1)'],
  FM091: ['Klinik gözlem (Bölüm 22.2–22.4)', 'Clinical observations (Section 22.2–22.4)'],
  FM084: ['Vücut ağırlığı (Bölüm 22.5)', 'Body weight (Section 22.5)'],
  FM225: ['Test maddesi hazırlama formu', 'Test item preparation'],
  EX001: ['Hayvan kimlik & grup eşlemesi', 'Animal identity & group assignment'],
  FM083: ['Hayvan teslim kaydı', 'Animal receipt'],
  FM024: ['Ortam kaydı', 'Environmental log'],
  ETHICS: ['HADYEK etik kurul kararı', 'Ethics approval'],
  PLAN: ['Çalışma planı (Yüklenen)', 'Study plan (Uploaded)'],
  SCHEDULE: ['Çalışma takvimi (Yüklenen)', 'Study schedule (Uploaded)'],
  REPORT: ['Taslak rapor (Yüklenen)', 'Draft report (Uploaded)'],
  weight_g: ['Ağırlık (g)', 'Weight (g)'],
  clinical_sign: ['Klinik bulgu / kod', 'Clinical finding / code'],
  morning_mortality: ['Sabah mortalite', 'Morning mortality'],
  evening_mortality: ['Akşam mortalite', 'Evening mortality'],
  morning_affected: ['Sabah etkilenen hayvan no.', 'Morning affected animal ID'],
  evening_affected: ['Akşam etkilenen hayvan no.', 'Evening affected animal ID'],
  MATCH: ['Eşleşti (Doğrulama Bekler)', 'Match (Pending Verification)'],
  MISMATCH: ['Fark var', 'Mismatch'],
  SCAN_MISSING: ['OCR kaydı bekleniyor', 'Awaiting scan reading'],
  DIGITAL_MISSING: ['Dijital kayıt eksik', 'Missing digital entry'],
  UNREADABLE: ['Boş / okunamadı', 'Blank / unreadable'],
  IDENTITY_CONFLICT: ['Kimlik kontrolü gerekli', 'Check identity'],
  IMMEDIATE: ['Hemen', 'Immediate'],
  ACCLIM: ['Aklimatizasyon', 'Acclimatization'],
};

const input = 'rounded border border-slate-300 px-2 py-1 text-xs';
const button = 'rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium hover:bg-slate-50 disabled:opacity-50';

export default function AcuteStudyForms({ sampleId, t, documents = false, onUpdated }) {
  if (documents) return <AcuteForm sampleId={sampleId} t={t} documents firstForm="EX001" onUpdated={onUpdated} />;
  return (
    <div data-testid="acute-study-forms" className="grid grid-cols-1 items-start gap-4 md:grid-cols-2">
      {['FM084', 'FM090', 'FM091'].map((code) => (
        <AcuteForm key={code} sampleId={sampleId} t={t} firstForm={code} onUpdated={onUpdated} />
      ))}
    </div>
  );
}

function AcuteMetadataEditor({ form, data, editable, onSave, t }) {
  const [meta, setMeta] = useState(data.metadata || {});
  const [animals, setAnimals] = useState(data.metadata?.animals || []);
  const [reason, setReason] = useState('');

  useEffect(() => {
    setMeta(data.metadata || {});
    setAnimals(data.metadata?.animals || []);
    setReason('');
  }, [data.revision, form]);

  if (!['EX001', 'FM225', 'ETHICS', 'FM024'].includes(form)) return null;

  return (
    <div data-testid={`acute-metadata-${form}`} className="rounded-lg border border-[#EAECF0] bg-[#FCFCFD] p-3 space-y-2.5">
      <h4 className="font-semibold text-[#101828]">
        {form === 'EX001'
          ? t('EX.001 — Çalışma İçi Hayvan No & Hayvan Kimliği Eşlemesi', 'EX.001 — Study Animal No. & Animal ID Roster')
          : form === 'FM225'
          ? t('FM.225 — Ekstrakt Hazırlama Bilgileri (Bölüm 10.3)', 'FM.225 — Extract Preparation Details')
          : form === 'ETHICS'
          ? t('HADYEK Etik Kurul Bilgisi (Bölüm 9)', 'HADYEK Ethics Details')
          : t('FM.024 — Çevre Koşulları (Bölüm 7.3)', 'FM.024 — Environmental Conditions')}
      </h4>

      {form === 'EX001' && (
        <>
          <p className="text-[11px] text-[#475467]">
            {t(
              'Çalışma içi hayvan numarası (örn. 1–20) ile hayvan kimliği (örn. A01) ayrı saklanır; rapor ve ham veride bu çalışma kaydı esas alınır.',
              'Study animal number and animal ID are stored separately.'
            )}
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <label className="block">
              <span className="text-[11px] text-[#475467]">{t('Tür / Suş', 'Species / Strain')}</span>
              <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.species || ''}
                onChange={(e) => setMeta({ ...meta, species: e.target.value })} placeholder="Örn. Albino Swiss Fare" />
            </label>
            <label className="block">
              <span className="text-[11px] text-[#475467]">{t('Kaynak / Tedarikçi', 'Vendor / Source')}</span>
              <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.vendor || ''}
                onChange={(e) => setMeta({ ...meta, vendor: e.target.value })} />
            </label>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                  <th className="py-1">{t('Çalışma Hayvan No', 'Study Animal No')}</th>
                  <th className="py-1">{t('Hayvan Kimliği (ID)', 'Animal ID')}</th>
                  <th className="py-1">{t('Grup', 'Group')}</th>
                  <th className="py-1">{t('Cinsiyet', 'Sex')}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {animals.map((a, idx) => (
                  <tr key={idx} className="border-b border-[#F2F4F7]">
                    <td className="py-1 pr-1">
                      <input className={`${input} w-20`} disabled={!editable} value={a.study_animal_no || ''}
                        onChange={(e) => setAnimals(animals.map((r, i) => (i === idx ? { ...r, study_animal_no: e.target.value } : r)))} />
                    </td>
                    <td className="py-1 pr-1">
                      <input className={`${input} w-28`} disabled={!editable} value={a.animal_id || ''}
                        onChange={(e) => setAnimals(animals.map((r, i) => (i === idx ? { ...r, animal_id: e.target.value } : r)))} />
                    </td>
                    <td className="py-1 pr-1">
                      <select className={input} disabled={!editable} value={a.group || ''}
                        onChange={(e) => setAnimals(animals.map((r, i) => (i === idx ? { ...r, group: e.target.value } : r)))}>
                        <option value="">—</option>
                        {['G1', 'G2', 'G3', 'G4'].map((g) => <option key={g} value={g}>{g}</option>)}
                      </select>
                    </td>
                    <td className="py-1 pr-1">
                      <select className={input} disabled={!editable} value={a.sex || ''}
                        onChange={(e) => setAnimals(animals.map((r, i) => (i === idx ? { ...r, sex: e.target.value } : r)))}>
                        <option value="">—</option>
                        <option value="F">F</option>
                        <option value="M">M</option>
                      </select>
                    </td>
                    <td className="py-1">
                      {editable && (
                        <button type="button" className={button} onClick={() => setAnimals(animals.filter((_, i) => i !== idx))}>
                          {t('Kaldır', 'Remove')}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {editable && (
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className={button}
                onClick={() => setAnimals([...animals, { study_animal_no: '', animal_id: '', group: 'G1', sex: 'F' }])}>
                {t('Hayvan ekle', 'Add animal')}
              </button>
              <input className={input} placeholder={t('Değişiklik notu (opsiyonel)', 'Note')} value={reason} onChange={(e) => setReason(e.target.value)} />
              <button type="button" className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white hover:bg-[#6941C6]"
                onClick={() => onSave({ revision: data.revision, reason, metadata: { ...meta, animals } })}>
                {t('EX.001 Kaydet', 'Save EX.001')}
              </button>
            </div>
          )}
        </>
      )}

      {form === 'FM225' && (
        <div className="space-y-2">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <label className="block">
              <span className="text-[11px] text-[#475467]">{t('Ekstraksiyon oranı / koşulu', 'Extraction ratio / condition')}</span>
              <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.extraction_condition || ''}
                onChange={(e) => setMeta({ ...meta, extraction_condition: e.target.value })} placeholder="Örn. 3 cm²/mL, 50°C, 72s" />
            </label>
            <label className="block">
              <span className="text-[11px] text-[#475467]">{t('Dozaj hacmi', 'Dose volume')}</span>
              <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.dose_volume || ''}
                onChange={(e) => setMeta({ ...meta, dose_volume: e.target.value })} placeholder="Örn. 50 mL/kg" />
            </label>
          </div>
          {editable && (
            <button type="button" className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white"
              onClick={() => onSave({ revision: data.revision, reason, metadata: meta })}>
              {t('FM.225 Kaydet', 'Save FM.225')}
            </button>
          )}
        </div>
      )}

      {form === 'ETHICS' && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="block flex-1 min-w-[200px]">
            <span className="text-[11px] text-[#475467]">{t('HADYEK Protokol / Karar No', 'HADYEK Approval No.')}</span>
            <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.hadyek_no || ''}
              onChange={(e) => setMeta({ ...meta, hadyek_no: e.target.value })} />
          </label>
          {editable && (
            <button type="button" className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white"
              onClick={() => onSave({ revision: data.revision, reason, metadata: meta })}>
              {t('HADYEK Kaydet', 'Save HADYEK')}
            </button>
          )}
        </div>
      )}

      {form === 'FM024' && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 items-end">
          <label className="block">
            <span className="text-[11px] text-[#475467]">{t('Sıcaklık aralığı (°C)', 'Temperature range')}</span>
            <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.temp_range || ''}
              onChange={(e) => setMeta({ ...meta, temp_range: e.target.value })} />
          </label>
          <label className="block">
            <span className="text-[11px] text-[#475467]">{t('Nem aralığı (%)', 'Humidity range')}</span>
            <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.humidity_range || ''}
              onChange={(e) => setMeta({ ...meta, humidity_range: e.target.value })} />
          </label>
          {editable && (
            <button type="button" className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white w-fit"
              onClick={() => onSave({ revision: data.revision, reason, metadata: meta })}>
              {t('FM.024 Kaydet', 'Save FM.024')}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function AcuteForm({ sampleId, t, documents = false, firstForm, onUpdated }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [forms, setForms] = useState([]);
  const [editable, setEditable] = useState(false);
  const [draft, setDraft] = useState(null);
  const [file, setFile] = useState(null);
  const [fileKey, setFileKey] = useState(0);
  const [page, setPage] = useState(1);
  const [reason, setReason] = useState('');
  const [verifyReason, setVerifyReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const label = (key) => (names[key] ? t(...names[key]) : key);

  async function perform(fn) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await fn();
    } catch (err) {
      setError(extractError(err, t('İşlem tamamlanamadı.', 'Operation failed.')));
    } finally {
      setBusy(false);
    }
  }

  function refresh(code) {
    if (draft && !window.confirm(t('Kaydedilmemiş dijital giriş bırakılsın mı?', 'Discard unsaved digital entries?'))) return;
    return perform(async () => {
      const { data: next } = await getAcuteForm(sampleId, code);
      setData(next);
      if (documents) setForms(next.forms.filter((f) => !f.fields.length));
      setEditable(next.can_edit);
      setPage(1);
      setDraft(null);
      setReason('');
      setFile(null);
      setFileKey((k) => k + 1);
    });
  }

  useEffect(() => {
    if (!documents) refresh(firstForm);
  }, [sampleId, firstForm, documents]);

  function patchRow(i, key, value) {
    setDraft(draft.map((row, n) => (n === i ? { ...row, [key]: value } : row)));
  }

  const form = data?.form;
  const raw = Boolean(data?.fields?.length);
  const rows = draft || data?.digital?.rows || [];

  function newRow() {
    return { group: '', animal: '', period: '', field: data.fields.length === 1 ? data.fields[0] : '', value: '' };
  }

  function startEntry() {
    setOpen(true);
    if (editable && !draft) {
      setReason('');
      setDraft(rows.length ? rows : [newRow()]);
    }
  }

  const verifiableRows = (data?.comparison || []).filter(
    (r) => r.digital != null && !r.verified && (r.entered_by_id == null || r.entered_by_id !== data?.current_user_id)
  );

  return (
    <section
      data-testid={documents ? 'acute-study-documents' : 'acute-card-' + firstForm}
      className={'min-w-0 space-y-3 rounded-xl border border-[#EAECF0] bg-white p-4 text-xs shadow-sm ' + (open ? 'md:col-span-2' : '')}
    >
      {documents ? (
        <div className="flex items-center justify-between">
          <button
            type="button"
            className="text-sm font-semibold text-[#101828]"
            disabled={busy}
            aria-expanded={open}
            onClick={() => {
              setOpen(!open);
              if (!open && !data) refresh(firstForm);
            }}
          >
            {t('Akut Çalışma Belgeleri & Üst Verileri (EX.001, FM.225, HADYEK, FM.024, Plan/Rapor)', 'Acute Study Documents & Metadata')}
          </button>
        </div>
      ) : (
        <RawFormCardHeader
          title={firstForm.replace('FM', 'FM.') + ' — ' + label(firstForm)}
          loaded={!!data}
          entries={data?.digital?.rows?.length || 0}
          verified={data?.verified_count || 0}
          mismatches={data?.mismatch_count || 0}
          pages={data?.source?.count || 0}
          editable={editable}
          busy={busy}
          open={open}
          onToggle={() => setOpen(!open)}
          onEnter={startEntry}
          t={t}
          onScan={(chosen) => {
            setFile(chosen);
            setOpen(true);
          }}
        />
      )}
      {error && <p role="alert" className="rounded border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-1.5 text-[#B42318]">{error}</p>}
      {notice && <p role="status" className="rounded border border-[#ABEFC6] bg-[#ECFDF3] px-2.5 py-1.5 text-[#027A48]">{notice}</p>}
      {busy && <p role="status" className="text-[#6941C6]">{t('İşlem sürüyor…', 'Working…')}</p>}
      {!data && error && (
        <button className={button} type="button" onClick={() => refresh(firstForm)}>
          {t('Tekrar dene', 'Retry')}
        </button>
      )}
      {open && (
        <>
          {data && (
            <fieldset disabled={busy} className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                {documents && (
                  <label>
                    {t('Belge / Kayıt', 'Document')}{' '}
                    <select className={input} value={form} onChange={(e) => refresh(e.target.value)}>
                      {forms.map((f) => (
                        <option key={f.form} value={f.form}>
                          {f.label} · {label(f.form)}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <button type="button" className={button} onClick={() => refresh(form)}>
                  {t('Yenile', 'Refresh')}
                </button>
              </div>

              {documents && (
                <AcuteMetadataEditor
                  form={form}
                  data={data}
                  editable={editable}
                  t={t}
                  onSave={(payload) =>
                    perform(async () => {
                      const res = await saveAcuteMetadata(sampleId, form, payload);
                      setData((prev) => ({ ...(prev || {}), ...res.data }));
                      setNotice(t('Üst veri kaydedildi.', 'Metadata saved.'));
                      onUpdated?.();
                    })
                  }
                />
              )}

              {raw && (
                <div className="space-y-2">
                  <h4 className="font-semibold text-[#101828]">{t('Dijital giriş', 'Digital entry')}</h4>
                  {form !== 'FM090' && (
                    <p className="text-[11px] text-[#475467]">
                      {t('EX.001’deki çalışma içi hayvan numarasını ve grubu girin.', 'Use the study animal number and group from EX.001.')}
                    </p>
                  )}
                  {!!rows.length && (
                    <div className="overflow-x-auto">
                      <table className="w-full text-left border-collapse">
                        <thead>
                          <tr className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                            {[
                              ['Grup', 'Group'],
                              ...(form === 'FM090' ? [] : [['Hayvan no', 'Animal no.']]),
                              ['Dönem', 'Period'],
                              ['Alan', 'Field'],
                              ['Değer', 'Value'],
                            ].map(([tr, en]) => (
                              <th key={en} className="py-1 pr-2">{t(tr, en)}</th>
                            ))}
                            <th />
                          </tr>
                        </thead>
                        <tbody>
                          {rows.map((r, i) => (
                            <tr key={i} className="border-b border-[#F2F4F7]">
                              {['group', ...(form === 'FM090' ? [] : ['animal']), 'period', 'field', 'value'].map((key) => (
                                <td key={key} className="py-1 pr-2">
                                  {!draft ? (
                                    label(r[key]) || '—'
                                  ) : ['period', 'field'].includes(key) ? (
                                    <select aria-label={key} className={input} value={r[key] || ''} onChange={(e) => patchRow(i, key, e.target.value)}>
                                      <option value="">—</option>
                                      {(key === 'period' ? data.periods : data.fields).map((k) => (
                                        <option key={k} value={k}>
                                          {label(k)}
                                        </option>
                                      ))}
                                    </select>
                                  ) : (
                                    <input aria-label={key} className={`${input} w-24`} value={r[key] || ''} onChange={(e) => patchRow(i, key, e.target.value)} />
                                  )}
                                </td>
                              ))}
                              <td className="py-1">
                                {draft && (
                                  <button type="button" className={button} onClick={() => setDraft(draft.filter((_, n) => n !== i))}>
                                    {t('Kaldır', 'Remove')}
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {editable &&
                    (!draft ? (
                      <button
                        type="button"
                        className={button}
                        onClick={() => {
                          setReason('');
                          setDraft(rows.length ? rows : [newRow()]);
                        }}
                      >
                        {t('Dijital veri gir / düzenle', 'Enter / edit digital data')}
                      </button>
                    ) : (
                      <div className="flex flex-wrap items-center gap-2">
                        <button type="button" className={button} onClick={() => setDraft([...draft, newRow()])}>
                          {t('Satır ekle', 'Add row')}
                        </button>
                        {!!data.digital?.rows?.length && (
                          <label>
                            {t('Düzeltme gerekçesi', 'Correction reason')}{' '}
                            <input className={input} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
                          </label>
                        )}
                        <button
                          type="button"
                          className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white hover:bg-[#6941C6]"
                          onClick={() =>
                            perform(async () => {
                              const res = await saveAcuteDigital(sampleId, form, { revision: data.revision, rows: draft, reason });
                              setData((prev) => ({ ...(prev || {}), ...res.data }));
                              setDraft(null);
                              setReason('');
                              setNotice(t('Dijital kayıt saklandı.', 'Digital entry saved.'));
                              onUpdated?.();
                            })
                          }
                        >
                          {t('Dijital kaydı sakla', 'Save digital entry')}
                        </button>
                        <button
                          type="button"
                          className={button}
                          onClick={() => {
                            setDraft(null);
                            setReason('');
                          }}
                        >
                          {t('Vazgeç', 'Cancel')}
                        </button>
                      </div>
                    ))}
                </div>
              )}

              <h4 className="font-semibold text-[#101828]">{t('Kaynak belge / Tarama', 'Source document / Scan')}</h4>
              {data.source && (
                <button
                  type="button"
                  className="text-[#6941C6] underline"
                  onClick={() =>
                    perform(async () => {
                      const blob = (await downloadAcuteSource(sampleId, form, data.source.digest)).data;
                      const url = URL.createObjectURL(blob);
                      const anchor = document.createElement('a');
                      anchor.href = url;
                      anchor.download = data.source.name;
                      anchor.click();
                      setTimeout(() => URL.revokeObjectURL(url), 10000);
                    })
                  }
                >
                  {data.source.name}
                </button>
              )}
              {editable && (documents || file) && (
                <div className="flex flex-wrap gap-2 items-center">
                  {documents ? (
                    <input key={fileKey} type="file" accept={data.extensions.map((ext) => '.' + ext).join(',')} onChange={(e) => setFile(e.target.files?.[0] || null)} />
                  ) : (
                    <span>{file?.name}</span>
                  )}
                  {file && draft && <span>{t('Önce dijital girişi kaydedin veya iptal edin.', 'Save or cancel the digital entry first.')}</span>}
                  {data.source && file && !draft && (
                    <input
                      className={input}
                      maxLength={500}
                      placeholder={t('Kaynak değişikliği gerekçesi', 'Source replacement reason')}
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                  )}
                  <button
                    type="button"
                    disabled={!file || !!draft}
                    className={button}
                    onClick={() =>
                      perform(async () => {
                        const res = await uploadAcuteSource(sampleId, form, file, data.revision, reason);
                        setData((prev) => ({ ...(prev || {}), ...res.data }));
                        setFile(null);
                        setFileKey((k) => k + 1);
                        setReason('');
                        setPage(1);
                        setNotice(t('Tarama yüklendi.', 'Scan uploaded.'));
                        onUpdated?.();
                      })
                    }
                  >
                    {t('Belge yükle', 'Upload document')}
                  </button>
                </div>
              )}

              {raw && data.source && (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <label>
                      {t('PDF sayfası', 'PDF page')}{' '}
                      <select className={input} value={page} onChange={(e) => setPage(Number(e.target.value))}>
                        {Array.from({ length: data.source.count }, (_, i) => (
                          <option key={i + 1}>{i + 1}</option>
                        ))}
                      </select>
                    </label>
                    {editable && !draft && (
                      <button
                        type="button"
                        className={button}
                        onClick={() =>
                          perform(async () => {
                            const res = await readAcutePage(sampleId, form, page, data.source.digest);
                            setData((prev) => ({ ...(prev || {}), ...res.data }));
                            onUpdated?.();
                          })
                        }
                      >
                        {t('Sayfayı OCR ile oku', 'Read page with OCR')}
                      </button>
                    )}
                  </div>
                  <RawSourceImage key={`${form}-${data.source.digest}-${page}`} sampleId={sampleId} form={form} page={page} digest={data.source.digest} fetchImage={getAcuteImage} t={t} />
                  <p className="text-[11px] text-[#475467]">
                    {Object.keys(data.readings).length}/{data.source.count} {t('sayfa okundu', 'pages read')}
                  </p>
                  {data.issues.map((i) => (
                    <p className="text-amber-800" key={i.page}>
                      {t('Sayfa', 'Page')} {i.page} ·{' '}
                      {i.issue === 'STUDY_CODE'
                        ? t('Çalışma kodu eşleşmedi veya okunamadı.', 'Study code mismatched or unreadable.')
                        : t('Satır kimliği veya dönem okunamadı.', 'Row identity or period unreadable.')}
                    </p>
                  ))}
                </div>
              )}

              {raw && !!data.comparison?.length && (
                <div className="space-y-2">
                  <div className="overflow-x-auto">
                    <h4 className="font-semibold text-[#101828] mb-1">
                      {t('Dijital kayıt, OCR karşılaştırması ve ikinci kişi doğrulaması', 'Digital, OCR comparison & second-person verification')}
                    </h4>
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                          {[
                            ['Grup', 'Group'],
                            ['Hayvan', 'Animal'],
                            ['Dönem', 'Period'],
                            ['Alan', 'Field'],
                            ['Dijital', 'Digital'],
                            ['OCR', 'OCR'],
                            ['Sayfa', 'Page'],
                            ['Karşılaştırma', 'Comparison'],
                            ['Doğrulama', 'Verification'],
                          ].map(([tr, en]) => (
                            <th key={en} className="py-1 pr-2">{t(tr, en)}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {data.comparison.map((r, i) => (
                          <tr key={i} className={`border-b border-[#F2F4F7] ${r.status === 'MISMATCH' ? 'bg-[#FEF3F2]' : ''}`}>
                            <td className="py-1 pr-2">{r.group || '—'}</td>
                            <td className="py-1 pr-2">{r.animal || '—'}</td>
                            <td className="py-1 pr-2">{label(r.period)}</td>
                            <td className="py-1 pr-2">{label(r.field)}</td>
                            <td className="py-1 pr-2 font-mono">{r.digital ?? '—'}</td>
                            <td className="py-1 pr-2 font-mono">{r.ocr ?? '—'}</td>
                            <td className="py-1 pr-2">{r.pages.join(', ') || '—'}</td>
                            <td className={`py-1 pr-2 font-medium ${r.status === 'MATCH' ? 'text-[#027A48]' : r.status === 'MISMATCH' ? 'text-[#B42318]' : 'text-amber-800'}`}>
                              {label(r.status)}
                            </td>
                            <td className="py-1 pr-2">
                              {r.verified ? (
                                <span className="rounded-full border border-[#ABEFC6] bg-[#ECFDF3] px-2 py-0.5 text-[10px] font-semibold text-[#027A48]">
                                  ✓ {r.verification?.verified_by_name}
                                </span>
                              ) : r.verification?.decision === 'RETURNED' ? (
                                <span className="rounded-full border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 text-[10px] font-semibold text-[#B42318]">
                                  İade: {r.verification?.reason}
                                </span>
                              ) : (
                                <span className="text-[11px] text-[#667085]">
                                  {t('Doğrulama bekliyor', 'Pending')}
                                  {r.entered_by_name ? ` (${r.entered_by_name})` : ''}
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {data.can_verify && verifiableRows.length > 0 && (
                    <div data-testid={`acute-verify-panel-${form}`} className="rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] p-3 space-y-2">
                      <div className="font-semibold text-[#6941C6]">
                        {t('İkinci Kişi Doğrulaması', 'Second-Person Verification')} ({verifiableRows.length} {t('satır hazır', 'rows ready')})
                      </div>
                      <p className="text-[11px] text-[#475467]">
                        {t(
                          'OCR eşleşmesi tek başına doğrulama sayılmaz. Kaynak formu kontrol ettikten sonra gerekçeyle onaylayın veya düzeltmeye iade edin.',
                          'OCR match alone is not verification. Confirm or return with a justification.'
                        )}
                      </p>
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          className={`${input} flex-1 min-w-[220px] bg-white`}
                          placeholder={t('Doğrulama / iade gerekçesi (en az 3 karakter)', 'Verification / return justification')}
                          value={verifyReason}
                          onChange={(e) => setVerifyReason(e.target.value)}
                          maxLength={500}
                        />
                        <button
                          type="button"
                          data-testid={`acute-verify-btn-${form}`}
                          disabled={verifyReason.trim().length < 3}
                          className="rounded-lg bg-[#027A48] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#05603A] disabled:opacity-50"
                          onClick={() =>
                            perform(async () => {
                              const res = await verifyAcuteForm(sampleId, form, {
                                revision: data.revision,
                                decision: 'VERIFIED',
                                reason: verifyReason.trim(),
                                rows: verifiableRows.map((r) => ({
                                  group: r.group || '',
                                  animal: r.animal || '',
                                  period: r.period,
                                  field: r.field,
                                })),
                              });
                              setData((prev) => ({ ...(prev || {}), ...res.data }));
                              setVerifyReason('');
                              setNotice(t('Kayıtlar ikinci kişi tarafından doğrulandı.', 'Rows verified by second person.'));
                              onUpdated?.();
                            })
                          }
                        >
                          {t('Tüm Uygun Satırları Doğrula', 'Verify Eligible Rows')}
                        </button>
                        <button
                          type="button"
                          disabled={verifyReason.trim().length < 3}
                          className="rounded-lg border border-[#FECDCA] bg-white px-3 py-1.5 text-xs font-semibold text-[#B42318] hover:bg-[#FEF3F2] disabled:opacity-50"
                          onClick={() =>
                            perform(async () => {
                              const res = await verifyAcuteForm(sampleId, form, {
                                revision: data.revision,
                                decision: 'RETURNED',
                                reason: verifyReason.trim(),
                                rows: verifiableRows.map((r) => ({
                                  group: r.group || '',
                                  animal: r.animal || '',
                                  period: r.period,
                                  field: r.field,
                                })),
                              });
                              setData((prev) => ({ ...(prev || {}), ...res.data }));
                              setVerifyReason('');
                              setNotice(t('Kayıtlar düzeltmeye iade edildi.', 'Rows returned for correction.'));
                              onUpdated?.();
                            })
                          }
                        >
                          {t('Düzeltmeye İade Et', 'Return for Correction')}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </fieldset>
          )}
        </>
      )}
    </section>
  );
}
