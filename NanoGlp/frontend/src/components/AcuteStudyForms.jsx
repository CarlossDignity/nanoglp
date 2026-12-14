import RawFormCardHeader from './RawFormCardHeader';
import React, { useEffect, useState } from 'react';
import RawSourceImage from './RawSourceImage';
import { getAcuteImage, downloadAcuteSource, extractError, getAcuteForm, readAcutePage, saveAcuteDigital, uploadAcuteSource } from '../services/api';

const names = {
  FM090: ['Mortalite', 'Mortality'], FM091: ['Klinik gözlem', 'Clinical observations'],
  FM084: ['Vücut ağırlığı', 'Body weight'], FM225: ['Test maddesi hazırlama formu', 'Test item preparation'],
  EX001: ['Hayvan ve grup eşlemesi', 'Animal and group assignment'], FM083: ['Hayvan teslim kaydı', 'Animal receipt'],
  FM024: ['Ortam kaydı', 'Environmental log'], ETHICS: ['Etik kurul kararı', 'Ethics approval'],
  PLAN: ['Çalışma planı', 'Study plan'], SCHEDULE: ['Çalışma takvimi', 'Study schedule'], REPORT: ['Taslak rapor', 'Draft report'],
  weight_g: ['Ağırlık (g)', 'Weight (g)'], clinical_sign: ['Klinik bulgu / kod', 'Clinical finding / code'],
  morning_mortality: ['Sabah mortalite', 'Morning mortality'], evening_mortality: ['Akşam mortalite', 'Evening mortality'],
  morning_affected: ['Sabah etkilenen hayvan no.', 'Morning affected animal ID'], evening_affected: ['Akşam etkilenen hayvan no.', 'Evening affected animal ID'],
  MATCH: ['Eşleşti', 'Match'], MISMATCH: ['Fark var', 'Mismatch'], SCAN_MISSING: ['OCR kaydı bekleniyor', 'Awaiting scan reading'],
  DIGITAL_MISSING: ['Dijital kayıt eksik', 'Missing digital entry'], UNREADABLE: ['Boş / okunamadı', 'Blank / unreadable'],
  IDENTITY_CONFLICT: ['Kimlik kontrolü gerekli', 'Check identity'],
  IMMEDIATE: ['Hemen', 'Immediate'], ACCLIM: ['Aklimatizasyon', 'Acclimatization'],
};
const input = 'rounded border border-slate-300 px-2 py-1 text-xs';
const button = 'rounded border border-slate-300 bg-white px-2 py-1 text-xs disabled:opacity-50';

export default function AcuteStudyForms({ sampleId, t, documents = false }) {
  if (documents) return <AcuteForm sampleId={sampleId} t={t} documents firstForm="PLAN" />;
  return <div data-testid="acute-study-forms" className="grid grid-cols-1 items-start gap-4 md:grid-cols-2">
    {['FM084', 'FM090', 'FM091'].map(code => <AcuteForm key={code} sampleId={sampleId} t={t} firstForm={code} />)}
  </div>;
}

function AcuteForm({ sampleId, t, documents = false, firstForm }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState(null);
  const [forms, setForms] = useState([]);
  const [editable, setEditable] = useState(false);
  const [draft, setDraft] = useState(null);
  const [file, setFile] = useState(null);
  const [fileKey, setFileKey] = useState(0);
  const [page, setPage] = useState(1);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const label = key => names[key] ? t(...names[key]) : key;
  async function perform(fn) {
    setBusy(true); setError('');
    try { await fn(); }
    catch (err) { setError(extractError(err, t('İşlem tamamlanamadı.', 'Operation failed.'))); }
    finally { setBusy(false); }
  }
  function refresh(code) {
    if (draft && !window.confirm(t('Kaydedilmemiş dijital giriş bırakılsın mı?', 'Discard unsaved digital entries?'))) return;
    return perform(async () => {
      const { data: next } = await getAcuteForm(sampleId, code);
      setData(next);
      if (documents) setForms(next.forms.filter(f => !f.fields.length));
      setEditable(next.can_edit); setPage(1); setDraft(null);
      setReason(''); setFile(null); setFileKey(k => k + 1);
    });
  }
  useEffect(() => {
    if (!documents) refresh(firstForm);
  }, [sampleId, firstForm, documents]);

  function patchRow(i, key, value) {
    setDraft(draft.map((row, n) => n === i ? { ...row, [key]: value } : row));
  }
  const form = data?.form;
  const raw = Boolean(data?.fields.length);
  const rows = draft || data?.digital?.rows || [];
  function newRow() {
    return { group: '', animal: '', period: '', field: data.fields.length === 1 ? data.fields[0] : '', value: '' };
  }
  function startEntry() {
    setOpen(true);
    if (editable && !draft) { setReason(''); setDraft(rows.length ? rows : [newRow()]); }
  }
  return <section data-testid={documents ? 'acute-study-documents' : 'acute-card-' + firstForm}
    className={'min-w-0 space-y-3 rounded-xl border border-[#EAECF0] bg-white p-4 text-xs shadow-sm ' + (open ? 'md:col-span-2' : '')}>
    {documents ? <button type="button" className="font-semibold" disabled={busy} aria-expanded={open}
      onClick={() => {setOpen(!open); if (!open && !data) refresh(firstForm);}}>
      {t('Çalışma belgeleri', 'Study documents')}
    </button> : <RawFormCardHeader title={firstForm.replace('FM','FM.') + ' — ' + label(firstForm)}
      loaded={!!data} entries={data?.digital?.rows.length || 0} pages={data?.source?.count || 0} editable={editable} busy={busy}
      open={open} onToggle={() => setOpen(!open)} onEnter={startEntry} t={t}
      onScan={chosen => {setFile(chosen); setOpen(true);}} />}
    {error && <p role="alert" className="text-red-700">{error}</p>}
    {busy && <p role="status">{t('İşlem sürüyor…', 'Working…')}</p>}
    {!data && error && <button className={button} type="button" onClick={() => refresh(firstForm)}>{t('Tekrar dene', 'Retry')}</button>}
    {open && <>
      {data && <fieldset disabled={busy} className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          {documents && <label>{t('Belge', 'Document')} <select className={input} value={form} onChange={e => refresh(e.target.value)}>
            {forms.map(f => <option key={f.form} value={f.form}>{f.label} · {label(f.form)}</option>)}</select></label>}
          <button type="button" className={button} onClick={() => refresh(form)}>{t('Yenile', 'Refresh')}</button>
        </div>
        {raw && <div className="space-y-2">
          <h4 className="font-semibold">{t('Dijital giriş', 'Digital entry')}</h4>
          {form !== 'FM090' && <p>{t('EX.001’deki çalışma içi hayvan numarasını ve grubu girin.', 'Use the study animal number and group from EX.001.')}</p>}
          {!!rows.length && <div className="overflow-x-auto"><table className="w-full text-left">
            <thead><tr>{[['Grup','Group'], ...(form === 'FM090' ? [] : [['Hayvan no','Animal no.']]), ['Dönem','Period'], ['Alan','Field'], ['Değer','Value']].map(([tr,en]) => <th key={en}>{t(tr,en)}</th>)}<th /></tr></thead>
            <tbody>{rows.map((r,i) => <tr key={i}>{['group', ...(form === 'FM090' ? [] : ['animal']), 'period','field','value'].map(key => <td key={key}>
              {!draft ? (label(r[key]) || '—') : ['period','field'].includes(key) ?
                <select aria-label={key} className={input} value={r[key] || ''} onChange={e => patchRow(i,key,e.target.value)}>
                  <option value="">—</option>{(key === 'period' ? data.periods : data.fields).map(k => <option key={k} value={k}>{label(k)}</option>)}</select> :
                <input aria-label={key} className={`${input} w-24`} value={r[key] || ''} onChange={e => patchRow(i,key,e.target.value)} />}
            </td>)}<td>{draft && <button type="button" className={button} onClick={() => setDraft(draft.filter((_,n) => n !== i))}>{t('Kaldır','Remove')}</button>}</td></tr>)}</tbody>
          </table></div>}
          {editable && (!draft ? <button type="button" className={button} onClick={() => { setReason(''); setDraft(rows.length ? rows : [newRow()]); }}>{t('Dijital veri gir / düzenle', 'Enter / edit digital data')}</button> :
            <div className="flex flex-wrap gap-2">
              <button type="button" className={button} onClick={() => setDraft([...draft,newRow()])}>{t('Satır ekle','Add row')}</button>
              {!!data.digital?.rows.length && <label>{t('Düzeltme gerekçesi','Correction reason')} <input className={input} maxLength={500} value={reason} onChange={e=>setReason(e.target.value)}/></label>}
              <button type="button" className={button} onClick={() => perform(async () => {
                const res = await saveAcuteDigital(sampleId, form, { revision:data.revision, rows:draft, reason });
                setData(res.data); setDraft(null); setReason('');
              })}>{t('Dijital kaydı sakla','Save digital entry')}</button>
              <button type="button" className={button} onClick={() => {setDraft(null);setReason('');}}>{t('Vazgeç','Cancel')}</button>
            </div>)}
        </div>}
        <h4 className="font-semibold">{t('Kaynak belge','Source document')}</h4>
        {data.source && <button type="button" className="underline" onClick={() => perform(async () => {
          const blob = (await downloadAcuteSource(sampleId,form,data.source.digest)).data;
          const url = URL.createObjectURL(blob);
          const anchor = document.createElement('a'); anchor.href = url; anchor.download = data.source.name;
          anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 10000);
        })}>{data.source.name}</button>}
        {editable && (documents || file) && <div className="flex flex-wrap gap-2 items-center">
          {documents ? <input key={fileKey} type="file" accept={data.extensions.map(ext=>'.'+ext).join(',')} onChange={e=>setFile(e.target.files?.[0] || null)}/> : <span>{file?.name}</span>}
          {file && draft && <span>{t('Önce dijital girişi kaydedin veya iptal edin.', 'Save or cancel the digital entry first.')}</span>}
          {data.source && file && !draft && <input className={input} maxLength={500} placeholder={t('Kaynak değişikliği gerekçesi','Source replacement reason')} value={reason} onChange={e=>setReason(e.target.value)}/>}
          <button type="button" disabled={!file || !!draft} className={button} onClick={()=>perform(async()=>{
            const res=await uploadAcuteSource(sampleId,form,file,data.revision,reason);
            setData(res.data);setFile(null);setFileKey(k=>k+1);setReason('');setPage(1);
          })}>{t('Belge yükle','Upload document')}</button>
        </div>}
        {raw && data.source && <div className="space-y-2">
          <label>{t('PDF sayfası','PDF page')} <select className={input} value={page} onChange={e=>setPage(Number(e.target.value))}>
            {Array.from({length:data.source.count},(_,i)=><option key={i+1}>{i+1}</option>)}</select></label>
          {editable && !draft && <button type="button" className={button} onClick={()=>perform(async()=>{
            setData((await readAcutePage(sampleId,form,page,data.source.digest)).data);
          })}>{t('Sayfayı OCR ile oku','Read page with OCR')}</button>}
          <RawSourceImage key={`${form}-${data.source.digest}-${page}`} sampleId={sampleId} form={form} page={page}
            digest={data.source.digest} fetchImage={getAcuteImage} t={t}/>
          <p>{Object.keys(data.readings).length}/{data.source.count} {t('sayfa okundu','pages read')}</p>
          {data.issues.map(i=><p className="text-amber-800" key={i.page}>{t('Sayfa','Page')} {i.page} · {i.issue === 'STUDY_CODE' ?
            t('Çalışma kodu eşleşmedi veya okunamadı.','Study code mismatched or unreadable.') : t('Satır kimliği veya dönem okunamadı.','Row identity or period unreadable.')}</p>)}
        </div>}
        {raw && !!data.comparison.length && <div className="overflow-x-auto"><h4 className="font-semibold">{t('Dijital kayıt ve ham form karşılaştırması','Digital and source form comparison')}</h4>
          <table className="w-full text-left"><thead><tr>{[['Grup','Group'],['Hayvan','Animal'],['Dönem','Period'],['Alan','Field'],['Dijital','Digital'],['OCR','OCR'],['Sayfa','Page'],['Sonuç','Result']].map(([tr,en])=><th key={en}>{t(tr,en)}</th>)}</tr></thead>
            <tbody>{data.comparison.map((r,i)=><tr key={i}><td>{r.group || '—'}</td><td>{r.animal || '—'}</td>
              <td>{label(r.period)}</td><td>{label(r.field)}</td><td>{r.digital ?? '—'}</td><td>{r.ocr ?? '—'}</td>
              <td>{r.pages.join(', ') || '—'}</td><td className={r.status === 'MATCH' ? 'text-green-800' : 'text-amber-800'}>{label(r.status)}</td></tr>)}</tbody></table></div>}
      </fieldset>}
    </>}
  </section>;
}
