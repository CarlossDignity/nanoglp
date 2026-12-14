import React, { useEffect, useState } from 'react';
import { extractError, getFm092, getFm092Image, readFm092, saveFm092, saveFm092Digital, uploadFm092 } from '../services/api';

const columns = [
  ['lf24', '24 sa sol', '24 h left'], ['rf24', '24 sa sağ', '24 h right'],
  ['lf48', '48 sa sol', '48 h left'], ['rf48', '48 sa sağ', '48 h right'],
];
const groups = [
  ['G1', 'Polar deney', 'Polar test'], ['G2', 'Polar kontrol', 'Polar control'],
  ['G3', 'Apolar deney', 'Non-polar test'], ['G4', 'Apolar kontrol', 'Non-polar control'],
];
const blank = () => ({ animal: null, lf24: null, rf24: null, lf48: null, rf48: null });
const button = 'rounded border border-slate-300 bg-white px-2 py-1 text-xs disabled:opacity-50';
const input = 'rounded border border-slate-300 px-2 py-1 text-xs';

function DigitalScores({ digital, editable, onSave, t }) {
  const [working, setWorking] = useState(null);
  const [reason, setReason] = useState('');
  function change(index, key, value) {
    setWorking({ ...working, rows: working.rows.map((row, i) => i === index ? { ...row, [key]: value } : row) });
  }
  const rows = working?.rows || digital.rows;
  return <section className="space-y-2" data-testid="fm092-digital">
    <h4 className="font-semibold">{t('Dijital skor girişi', 'Digital score entry')}</h4>
    {!!rows.length && <div className="overflow-x-auto"><table className="w-full text-left">
      <thead><tr><th>{t('Grup', 'Group')}</th><th>{t('Hayvan no', 'Animal no.')}</th>
        {columns.map(([key, tr, en]) => <th key={key}>{t(tr, en)}</th>)}<th /></tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>
        <td>{working ? <select aria-label={t('Dijital grup', 'Digital group')} className={input} value={row.group}
          onChange={e => change(i, 'group', e.target.value)}><option value="">—</option>
          {groups.map(([key, tr, en]) => <option key={key} value={key}>{key} · {t(tr, en)}</option>)}</select> : row.group}</td>
        <td>{working ? <input aria-label={t('Dijital hayvan no', 'Digital animal no.')} className={`${input} w-16`}
          type="number" min={1} value={row.animal ?? ''} onChange={e => change(i, 'animal', e.target.value ? Number(e.target.value) : null)} /> : row.animal}</td>
        {columns.map(([key, tr, en]) => <td key={key}>{working ? <select aria-label={t(tr, en)} className={input}
          value={row[key] ?? ''} onChange={e => change(i, key, e.target.value === '' ? null : Number(e.target.value))}>
          <option value="">—</option>{[0,1,2,3].map(x => <option key={x}>{x}</option>)}</select> : row[key] ?? '—'}</td>)}
        <td>{working && <button type="button" className={button} onClick={() => setWorking({ ...working, rows: rows.filter((_, n) => n !== i) })}>
          {t('Kaldır', 'Remove')}</button>}</td>
      </tr>)}</tbody></table></div>}
    {editable && (working ? <div className="flex flex-wrap items-center gap-2">
      <button type="button" className={button} onClick={() => setWorking({...working, rows: [...rows, {...blank(), group: ''}]})}>
        {t('Satır ekle', 'Add row')}</button>
      {digital.rows.length > 0 && <label>{t('Düzeltme gerekçesi', 'Correction reason')} <input className={input} value={reason}
        onChange={e => setReason(e.target.value)} maxLength={500} /></label>}
      <button type="button" className={button} disabled={rows.some(r => !r.group || !r.animal)} onClick={() =>
        onSave({rows, revision: working.revision, reason}, () => { setWorking(null); setReason(''); })}>
        {t('Dijital kaydı sakla', 'Save digital entry')}</button>
      <button type="button" className={button} onClick={() => {setWorking(null); setReason('');}}>{t('Vazgeç', 'Cancel')}</button>
    </div> : <button type="button" className={button} onClick={() => setWorking({revision: digital.revision,
      rows: digital.rows.length ? digital.rows : [{ ...blank(), group: '' }]})}>
      {t('Dijital skor gir / düzenle', 'Enter / edit digital scores')}</button>)}
  </section>;
}

const labels = {
  MATCH: ['Eşleşti', 'Match'], MISMATCH: ['Fark var', 'Mismatch'],
  DIGITAL_MISSING: ['Dijital eksik', 'Missing digital entry'], SCAN_MISSING: ['OCR kaydı yok', 'No OCR reading'],
  UNREADABLE: ['Formda boş / okunamadı', 'Blank / unreadable on form'],
  IDENTITY_CONFLICT: ['Kimlik kontrolü gerekli', 'Check identity'],
};

function Comparison({ state, select, t }) {
  return <section data-testid="fm092-comparison" className="space-y-2">
    <h4 className="font-semibold">{t('Dijital kayıt ve ham form karşılaştırması', 'Digital entry and raw form comparison')}</h4>
    {(state.source_issues || []).map(({page, issue}) => <p key={page} className="text-amber-800">
      <button type="button" className="underline" onClick={() => select(page)}>{t('Sayfa', 'Page')} {page}</button>
      {' · '}{issue === 'STUDY_CODE' ? t('Formdaki çalışma kodu eşleşmiyor veya okunamadı.', 'Study code mismatched or unreadable.') :
        t('Grup veya hayvan kimliği okunamadı.', 'Group or animal identity unreadable.')}</p>)}
    {(state.comparison || []).length === 0 ? <p>{t('Henüz karşılaştırılacak kayıt yok.', 'No readings to compare yet.')}</p> :
      <div className="overflow-x-auto"><table className="w-full text-left"><thead><tr>
        {[['Hayvan', 'Animal'], ['Grup (dijital / OCR)', 'Group (digital / OCR)'], ['Form sayfası', 'Form page'],
          ['Alan', 'Field'], ['Dijital', 'Digital'], ['Ham form OCR', 'Raw form OCR'], ['Sonuç', 'Result']].map(([tr,en]) => <th key={en}>{t(tr,en)}</th>)}
      </tr></thead><tbody>{state.comparison.flatMap(row => columns.map(([key,tr,en]) => {
        const field = row.fields[key];
        return <tr key={`${row.animal}-${key}`}><td>{row.animal}</td><td>{row.digital_group || '—'} / {row.ocr_group || '—'}</td>
          <td>{row.pages.map(p => <button key={p} type="button" className="mr-1 underline" onClick={() => select(p)}>{p}</button>)}</td>
          <td>{t(tr,en)}</td><td>{field.digital ?? '—'}</td><td>{field.ocr ?? '—'}</td>
          <td className={field.status === 'MATCH' ? 'text-green-800' : 'text-amber-800'}>{t(...labels[field.status])}</td></tr>;
      }))}</tbody></table></div>}
  </section>;
}

function SourceImage({ sampleId, page, digest, t }) {
  const [url, setUrl] = useState('');
  const [error, setError] = useState(false);
  const [rotation, setRotation] = useState(0);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    let objectUrl;
    setError(false);
    getFm092Image(sampleId, page, digest).then(({ data }) => {
      if (active) {
        objectUrl = URL.createObjectURL(data);
        setUrl(objectUrl);
      }
    }).catch(() => { if (active) setError(true); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [sampleId, page, digest, attempt]);
  if (error) return <button type="button" className={button} onClick={() => setAttempt(attempt + 1)}>
    {t('Sayfa görüntüsü alınamadı. Tekrar dene', 'Page image unavailable. Retry')}
  </button>;
  if (!url) return <p>{t('Kaynak sayfa yükleniyor…', 'Loading source page…')}</p>;
  return <div className="space-y-1">
    <div className="flex gap-3">
      <a className="underline" href={url} target="_blank" rel="noreferrer">{t('Tam boy aç', 'Open full size')}</a>
      <button type="button" className={button} onClick={() => setRotation((rotation + 90) % 360)}>
        {t('Döndür', 'Rotate')}
      </button>
    </div>
    <div className="grid aspect-square max-h-[34rem] place-items-center overflow-hidden bg-slate-100">
      <img src={url} alt={t('FM.092 kaynak sayfası', 'FM.092 source page')}
        className="max-h-full max-w-full object-contain" style={{ height: '100%', width: '100%', transform: `rotate(${rotation}deg)` }} />
    </div>
  </div>;
}

export default function SensitizationSourceCheck({ sampleId, t }) {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState(null);
  const [editable, setEditable] = useState(false);
  const [page, setPage] = useState(1);
  const [draft, setDraft] = useState({ rows: [] });
  const [correctionReason, setCorrectionReason] = useState('');
  const [checked, setChecked] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [file, setFile] = useState(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  function selectPage(data, number) {
    const saved = data.pages.find(entry => entry.page === number);
    const scanned = data.ocr_pages?.find(entry => entry.page === number);
    setPage(number);
    setCorrectionReason('');
    setDraft(saved || scanned || { group: '', study_code: '', rows: [] });
    setChecked(false);
    setDirty(false);
  }
  function edit(update) {
    setDraft(update);
    setDirty(true);
    setChecked(false);
  }
  function discard() {
    return !dirty || window.confirm(t('Kaydedilmemiş sayfa değişiklikleri bırakılsın mı?', 'Discard unsaved page edits?'));
  }
  async function perform(fn) {
    setError('');
    setBusy(true);
    try { await fn(); }
    catch (err) { setError(extractError(err, t('İşlem tamamlanamadı.', 'Operation failed.'))); }
    finally { setBusy(false); }
  }
  function refresh() {
    if (!discard()) return;
    return perform(async () => {
      const { data } = await getFm092(sampleId);
      setState(data);
      setEditable(data.can_edit);
      selectPage(data, Math.max(1, Math.min(page, data.page_count)));
    });
  }
  async function upload() {
    if (!file || !discard()) return;
    await perform(async () => {
      const { data } = await uploadFm092(sampleId, file, state.revision, reason);
      setState(data);
      selectPage(data, 1);
      setFile(null);
      setReason('');
    });
  }
  function changeRow(index, key, value) {
    edit({ ...draft, rows: draft.rows.map((row, i) => i === index
      ? { ...row, [key]: value === '' ? null : Number(value) } : row) });
  }
  const hasSource = Boolean(state?.source_digest);
  return <section data-testid="sensitization-source-check" className="mt-3 space-y-3 rounded border border-slate-200 p-3 text-xs">
    <button type="button" className="font-semibold text-slate-800" aria-expanded={open} disabled={busy} onClick={() => {
      setOpen(!open);
      if (!open && !state) refresh();
    }}>{t('FM.092 · Sensitizasyon ham verileri', 'FM.092 · Sensitization raw data')}</button>
    {open && <>
      {error && <p role="alert" className="text-red-700">{error}</p>}
      {(error || state) && <button type="button" className={button} disabled={busy} onClick={refresh}>{t('Yenile', 'Refresh')}</button>}
      {busy && <span role="status">{t('İşlem sürüyor…', 'Working…')}</span>}
      {state && <fieldset disabled={busy} className="space-y-3">
        <DigitalScores digital={state.digital || {rows: [], revision: 0}} editable={editable} t={t}
          onSave={(payload, done) => perform(async () => {
            const { data } = await saveFm092Digital(sampleId, payload);
            if (state.revision === data.revision) setState(data);
            else {
              setState(prev => ({...prev, digital: data.digital}));
              setError(t('Dijital kayıt saklandı. Kaynak PDF güncellendi, ekranı yenileyin.',
                'Digital entry saved. The source changed. Refresh to see the comparison.'));
            }
            done();
          })} />
        <Comparison state={state} select={n => { if (discard()) selectPage(state, n); }} t={t} />
        <h4 className="font-semibold">{t('Taranmış ham veri formu', 'Scanned raw data form')}</h4>
        {editable && <div className="flex flex-wrap items-center gap-2">
          <label>{t('FM.092 kaynak PDF', 'FM.092 source PDF')} <input key={state.source_digest || 'new'} type="file" accept=".pdf,application/pdf"
            onChange={event => setFile(event.target.files?.[0] || null)} /></label>
          {hasSource && file && <input className={input} aria-label={t('Değişiklik gerekçesi', 'Replacement reason')}
            placeholder={t('PDF değişiyorsa gerekçe girin', 'Reason if replacing PDF')} value={reason} maxLength={500}
            onChange={e => setReason(e.target.value)} />}
          <button type="button" className={button} disabled={!file} onClick={upload}>{t('PDF yükle', 'Upload PDF')}</button>
          {hasSource && file && <p>{t('Farklı PDF yüklerseniz önceki tablo satırları kaynakla birlikte geçmişe alınır.',
            'Replacing the PDF archives its existing table rows with the source.')}</p>}
        </div>}
        {!hasSource && <p>{t('Henüz kaynak PDF yüklenmedi.', 'No source PDF yet.')}</p>}
        {hasSource && <>
          <p className="font-medium">{state.filename} · {state.ocr_pages?.length || 0}/{state.page_count} {t('sayfa OCR ile okundu', 'pages read with OCR')}</p>
          <label>{t('Kaynak sayfa', 'Source page')} <select className={input} value={page}
            onChange={e => { if (discard()) selectPage(state, Number(e.target.value)); }}>
            {Array.from({ length: state.page_count }, (_, i) => <option key={i + 1}>{i + 1}</option>)}
          </select></label>
          <SourceImage key={`${state.source_digest}-${page}`} sampleId={sampleId} digest={state.source_digest} page={page} t={t} />
          {editable && <div className="space-y-2">
            <button type="button" className={button} onClick={() => {
              if (!discard()) return;
              perform(async () => {
                const { data } = await readFm092(sampleId, page, state.source_digest);
                setState(data.workspace);
                edit({study_code: data.study_code, group: data.group, rows: data.rows});
              });
            }}>{t('Bu sayfayı OCR ile oku', 'Read this page with OCR')}</button>
            <details className="space-y-2"><summary className="cursor-pointer font-medium">
              {t('Form okumasını incele veya gerekçeli düzelt', 'Review or amend the form transcription')}</summary>
            <p>{t('Karşılaştırmada bu sayfanın son OCR okuması kullanılır. Elle yapılan düzeltmeler form okuma kaydında saklanır.',
              'The comparison uses the stored OCR reading independently of edits to this transcription.')}</p>
            <div className="flex flex-wrap gap-3">
              <label>{t('Formdaki çalışma kodu', 'Study code on form')} <input className={input} value={draft.study_code || ''}
                onChange={e => edit({ ...draft, study_code: e.target.value })} /></label>
              <label>{t('Formdaki grup', 'Group on form')} <select className={input} value={draft.group || ''}
                onChange={e => edit({ ...draft, group: e.target.value })}>
                <option value="">{t('Grup seçin', 'Select group')}</option>
                {groups.map(([code, tr, en]) => <option key={code} value={code}>{code} · {t(tr, en)}</option>)}
              </select></label>
            </div>
            <div className="overflow-x-auto"><table className="w-full text-left">
              <thead><tr><th>{t('Hayvan no', 'Animal no.')}</th>{columns.map(([key, tr, en]) => <th key={key}>{t(tr, en)}</th>)}<th /></tr></thead>
              <tbody>{draft.rows.map((row, i) => <tr key={i}>
                <td><input aria-label={t('Hayvan no', 'Animal no.')} className={`${input} w-16`} type="number" min="1"
                  value={row.animal ?? ''} onChange={e => changeRow(i, 'animal', e.target.value)} /></td>
                {columns.map(([key, tr, en]) => <td key={key}><select aria-label={t(tr, en)} className={input}
                  value={row[key] ?? ''} onChange={e => changeRow(i, key, e.target.value)}>
                  <option value="">—</option>{[0, 1, 2, 3].map(x => <option key={x}>{x}</option>)}</select></td>)}
                <td><button type="button" className={button} onClick={() => edit({ ...draft, rows: draft.rows.filter((_, n) => n !== i) })}>
                  {t('Satırı kaldır', 'Remove row')}</button></td>
              </tr>)}</tbody></table></div>
            <button type="button" className={button} onClick={() => edit({ ...draft, rows: [...draft.rows, blank()] })}>
              {t('Hayvan satırı ekle', 'Add animal row')}</button>
            {state.pages.some(entry => entry.page === page) && <label className="block">{t('Düzeltme gerekçesi', 'Correction reason')}{' '}
              <input className={input} value={correctionReason} maxLength={500} onChange={e => setCorrectionReason(e.target.value)} /></label>}
            <label className="block"><input type="checkbox" checked={checked} onChange={e => setChecked(e.target.checked)} />{' '}
              {t('FM.092 kodunu, çalışma kodunu, ilk challenge skorlarını ve EX.001 grup/hayvan eşleşmesini kontrol ettim.',
                'I checked the FM.092 identifier, study code, first challenge scores and EX.001 group/animal assignments.')}</label>
            <button type="button" className={button} disabled={!checked || !draft.study_code || !draft.group ||
              !draft.rows.length || draft.rows.some(row => !row.animal)} onClick={() => perform(async () => {
                const { data } = await saveFm092(sampleId, page, { group: draft.group, rows: draft.rows,
                  study_code: draft.study_code, reason: correctionReason, checked_against_source: checked, source_digest: state.source_digest, revision: state.revision });
                setState(data); selectPage(data, page);
              })}>{t('Form okumasını kaydet', 'Save form transcription')}</button></details>
          </div>}
          {[9, 10].map(table => <div key={table} className="overflow-x-auto">
            <h4 className="mb-1 font-semibold">{table === 9 ? t('Form okuması · Tablo 9 · Polar', 'Form transcription · Table 9 · Polar') :
              t('Form okuması · Tablo 10 · Apolar', 'Form transcription · Table 10 · Non-polar')}</h4>
            <table className="w-full text-left"><thead><tr>
              <th>{t('Sayfa', 'Page')}</th><th>{t('Grup', 'Group')}</th><th>{t('Hayvan no', 'Animal no.')}</th>
              {columns.map(([key, tr, en]) => <th key={key}>{t(tr, en)}</th>)}</tr></thead>
              <tbody>{state.pages.filter(entry => entry.table === table).flatMap(entry => entry.rows.map(row => <tr key={row.animal}>
                <td><button type="button" className="underline" onClick={() => { if (discard()) selectPage(state, entry.page); }}>{entry.page}</button></td>
                <td>{entry.group}</td><td>{row.animal}</td>{columns.map(([key]) => <td key={key}>{row[key] ?? '—'}</td>)}
              </tr>))}</tbody></table>
          </div>)}
          <p>{t('— okunamayan veya boş bırakılan skoru gösterir.', '— indicates a missing or unreadable score.')}</p>
        </>}
      </fieldset>}
    </>}
  </section>;
}
