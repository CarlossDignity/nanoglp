import RawFormCardHeader from './RawFormCardHeader';
import React, { useEffect, useState } from 'react';
import RawSourceImage from './RawSourceImage';
import * as api from '../services/api';
const {
  downloadSensSource,
  extractError,
  getFm092,
  getFm092Image,
  getSensForm,
  getSensImage,
  readFm092,
  readSensPage,
  saveFm092,
  saveFm092Digital,
  saveSensDigital,
  saveSensMetadata,
  uploadFm092,
  uploadSensSource,
  verifyFm092,
  verifySensForm,
} = api;

const columns = [
  ['lf24', '24 sa sol', '24 h left'],
  ['rf24', '24 sa sağ', '24 h right'],
  ['lf48', '48 sa sol', '48 h left'],
  ['rf48', '48 sa sağ', '48 h right'],
];
const groups = [
  ['G1', 'Polar deney', 'Polar test'],
  ['G2', 'Polar kontrol', 'Polar control'],
  ['G3', 'Apolar deney', 'Non-polar test'],
  ['G4', 'Apolar kontrol', 'Non-polar control'],
];
const blank = () => ({ animal: null, lf24: null, rf24: null, lf48: null, rf48: null });
const button = 'rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium hover:bg-slate-50 disabled:opacity-50';
const input = 'rounded border border-slate-300 px-2 py-1 text-xs';

const SENS_NAMES = {
  FM092_IND: ['FM.092 — İndüksiyon Skorları (Tablo 6–8)', 'FM.092 — Induction Scores (Tables 6–8)'],
  FM092_RECH: ['FM.092 — Koşullu 2. Challenge (Tablo 10B)', 'FM.092 — Conditional 2nd Challenge'],
  FM091: ['FM.091 — Klinik Gözlem (Tablo 1, 3, 4)', 'FM.091 — Clinical Observations (Tables 1, 3, 4)'],
  FM090: ['FM.090 — Mortalite / Morbidite (Tablo 2)', 'FM.090 — Mortality (Table 2)'],
  FM084: ['FM.084 — Vücut Ağırlığı (Tablo 5)', 'FM.084 — Body Weight (Table 5)'],
  EX001: ['EX.001 — Hayvan Kimlik & Koşullu Fazlar', 'EX.001 — Animal Roster & Conditional Phases'],
  FM225: ['FM.225 — Ekstrakt Hazırlama (3 Faz)', 'FM.225 — 3-Phase Extract Prep'],
  FM083: ['FM.083 — Hayvan Teslim / Aklimatizasyon', 'FM.083 — Animal Receipt'],
  FM024: ['FM.024 — Ortam Kaydı', 'FM.024 — Environmental Log'],
  ETHICS: ['HADYEK — Etik Kurul Onayı', 'HADYEK — Ethics Approval'],
  PLAN: ['Study Plan (Yüklenen)', 'Study Plan (Uploaded)'],
  SCHEDULE: ['Study Schedule (Yüklenen)', 'Study Schedule (Uploaded)'],
  REPORT: ['Draft Report (Yüklenen)', 'Draft Report (Uploaded)'],
  lsr_e: ['Sol Omuz Eritem (LSR E)', 'LSR Erythema'],
  lsr_o: ['Sol Omuz Ödem (LSR O)', 'LSR Oedema'],
  rsr_e: ['Sağ Omuz Eritem (RSR E)', 'RSR Erythema'],
  rsr_o: ['Sağ Omuz Ödem (RSR O)', 'RSR Oedema'],
  erythema: ['Eritem', 'Erythema'],
  oedema: ['Ödem', 'Oedema'],
  lf_score: ['Sol Flank (LF)', 'Left Flank'],
  rf_score: ['Sağ Flank (RF)', 'Right Flank'],
  clinical_sign: ['Klinik bulgu / kod', 'Clinical finding / code'],
  weight_g: ['Ağırlık (g)', 'Weight (g)'],
  morning_mortality: ['Sabah mortalite (E/H)', 'Morning mortality'],
  evening_mortality: ['Akşam mortalite (E/H)', 'Evening mortality'],
  morning_affected: ['Sabah etkilenen hayvan', 'Morning affected'],
  evening_affected: ['Akşam etkilenen hayvan', 'Evening affected'],
  MATCH: ['Eşleşti (Doğrulama Bekler)', 'Match (Pending Verification)'],
  MISMATCH: ['Fark var', 'Mismatch'],
  DIGITAL_MISSING: ['Dijital eksik', 'Missing digital entry'],
  SCAN_MISSING: ['OCR kaydı yok', 'No OCR reading'],
  UNREADABLE: ['Formda boş / okunamadı', 'Blank / unreadable on form'],
  IDENTITY_CONFLICT: ['Kimlik kontrolü gerekli', 'Check identity'],
};

function DigitalScores({ digital, editable, onSave, working, setWorking, t }) {
  const [reason, setReason] = useState('');
  function change(index, key, value) {
    setWorking({ ...working, rows: working.rows.map((row, i) => (i === index ? { ...row, [key]: value } : row)) });
  }
  const rows = working?.rows || digital.rows;
  return (
    <section className="space-y-2" data-testid="fm092-digital">
      <h4 className="font-semibold text-[#101828]">{t('Dijital challenge skor girişi (Tablo 9–10)', 'Digital challenge score entry')}</h4>
      {!!rows.length && (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                <th className="py-1 pr-2">{t('Grup', 'Group')}</th>
                <th className="py-1 pr-2">{t('Hayvan no', 'Animal no.')}</th>
                {columns.map(([key, tr, en]) => (
                  <th key={key} className="py-1 pr-2">{t(tr, en)}</th>
                ))}
                <th />
              </tr>
            </thead>
            <tbody>
              {rows.map((row, i) => (
                <tr key={i} className="border-b border-[#F2F4F7]">
                  <td className="py-1 pr-2">
                    {working ? (
                      <select aria-label={t('Dijital grup', 'Digital group')} className={input} value={row.group} onChange={(e) => change(i, 'group', e.target.value)}>
                        <option value="">—</option>
                        {groups.map(([key, tr, en]) => (
                          <option key={key} value={key}>{key} · {t(tr, en)}</option>
                        ))}
                      </select>
                    ) : (
                      row.group
                    )}
                  </td>
                  <td className="py-1 pr-2">
                    {working ? (
                      <input aria-label={t('Dijital hayvan no', 'Digital animal no.')} className={`${input} w-16`} type="number" min={1}
                        value={row.animal ?? ''} onChange={(e) => change(i, 'animal', e.target.value ? Number(e.target.value) : null)} />
                    ) : (
                      row.animal
                    )}
                  </td>
                  {columns.map(([key, tr, en]) => (
                    <td key={key} className="py-1 pr-2">
                      {working ? (
                        <select aria-label={t(tr, en)} className={input} value={row[key] ?? ''}
                          onChange={(e) => change(i, key, e.target.value === '' ? null : Number(e.target.value))}>
                          <option value="">—</option>
                          {[0, 1, 2, 3].map((x) => <option key={x}>{x}</option>)}
                        </select>
                      ) : (
                        row[key] ?? '—'
                      )}
                    </td>
                  ))}
                  <td className="py-1">
                    {working && (
                      <button type="button" className={button} onClick={() => setWorking({ ...working, rows: rows.filter((_, n) => n !== i) })}>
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
        (working ? (
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={button} onClick={() => setWorking({ ...working, rows: [...rows, { ...blank(), group: '' }] })}>
              {t('Satır ekle', 'Add row')}
            </button>
            {digital.rows.length > 0 && (
              <label>
                {t('Düzeltme gerekçesi', 'Correction reason')}{' '}
                <input className={input} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
              </label>
            )}
            <button
              type="button"
              className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-50"
              disabled={rows.some((r) => !r.group || !r.animal)}
              onClick={() =>
                onSave({ rows, revision: working.revision, reason }, () => {
                  setWorking(null);
                  setReason('');
                })
              }
            >
              {t('Dijital kaydı sakla', 'Save digital entry')}
            </button>
            <button type="button" className={button} onClick={() => { setWorking(null); setReason(''); }}>
              {t('Vazgeç', 'Cancel')}
            </button>
          </div>
        ) : (
          <button
            type="button"
            className={button}
            onClick={() => setWorking({ revision: digital.revision, rows: digital.rows.length ? digital.rows : [{ ...blank(), group: '' }] })}
          >
            {t('Dijital skor gir / düzenle', 'Enter / edit digital scores')}
          </button>
        ))}
    </section>
  );
}

function Comparison({ state, select, t, onVerify, busy }) {
  const [verifyReason, setVerifyReason] = useState('');
  const eligible = (state.comparison || []).filter(
    (r) => r.digital_group && !r.verified && (r.entered_by_id == null || r.entered_by_id !== state.current_user_id)
  );
  return (
    <section data-testid="fm092-comparison" className="space-y-2">
      <h4 className="font-semibold text-[#101828]">{t('Dijital kayıt, OCR karşılaştırması ve ikinci kişi doğrulaması', 'Digital, OCR comparison & second-person verification')}</h4>
      {(state.source_issues || []).map(({ page, issue }) => (
        <p key={page} className="text-amber-800">
          <button type="button" className="underline" onClick={() => select(page)}>{t('Sayfa', 'Page')} {page}</button>
          {' · '}
          {issue === 'STUDY_CODE'
            ? t('Formdaki çalışma kodu eşleşmiyor veya okunamadı.', 'Study code mismatched or unreadable.')
            : t('Grup veya hayvan kimliği okunamadı.', 'Group or animal identity unreadable.')}
        </p>
      ))}
      {(state.comparison || []).length === 0 ? (
        <p className="text-[#667085]">{t('Henüz karşılaştırılacak kayıt yok.', 'No readings to compare yet.')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                {[
                  ['Hayvan', 'Animal'],
                  ['Grup (dijital / OCR)', 'Group (digital / OCR)'],
                  ['Form sayfası', 'Form page'],
                  ['Alan', 'Field'],
                  ['Dijital', 'Digital'],
                  ['Ham form OCR', 'Raw form OCR'],
                  ['Sonuç', 'Result'],
                  ['Doğrulama', 'Verification'],
                ].map(([tr, en]) => (
                  <th key={en} className="py-1 pr-2">{t(tr, en)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {state.comparison.flatMap((row) =>
                columns.map(([key, tr, en], idx) => {
                  const field = row.fields[key];
                  return (
                    <tr key={`${row.animal}-${key}`} className={`border-b border-[#F2F4F7] ${field.status === 'MISMATCH' ? 'bg-[#FEF3F2]' : ''}`}>
                      <td className="py-1 pr-2">{row.animal}</td>
                      <td className="py-1 pr-2">{row.digital_group || '—'} / {row.ocr_group || '—'}</td>
                      <td className="py-1 pr-2">
                        {row.pages.map((p) => (
                          <button key={p} type="button" className="mr-1 underline" onClick={() => select(p)}>{p}</button>
                        ))}
                      </td>
                      <td className="py-1 pr-2">{t(tr, en)}</td>
                      <td className="py-1 pr-2 font-mono">{field.digital ?? '—'}</td>
                      <td className="py-1 pr-2 font-mono">{field.ocr ?? '—'}</td>
                      <td className={`py-1 pr-2 font-medium ${field.status === 'MATCH' ? 'text-[#027A48]' : field.status === 'MISMATCH' ? 'text-[#B42318]' : 'text-amber-800'}`}>
                        {SENS_NAMES[field.status] ? t(...SENS_NAMES[field.status]) : field.status}
                      </td>
                      <td className="py-1 pr-2">
                        {idx === 0 ? (
                          row.verified ? (
                            <span className="rounded-full border border-[#ABEFC6] bg-[#ECFDF3] px-2 py-0.5 text-[10px] font-semibold text-[#027A48]">
                              ✓ {row.verification?.verified_by_name}
                            </span>
                          ) : row.verification?.decision === 'RETURNED' ? (
                            <span className="rounded-full border border-[#FECDCA] bg-[#FEF3F2] px-2 py-0.5 text-[10px] font-semibold text-[#B42318]">
                              İade: {row.verification?.reason}
                            </span>
                          ) : (
                            <span className="text-[11px] text-[#667085]">{t('Doğrulama bekliyor', 'Pending')}</span>
                          )
                        ) : null}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      )}
      {state.can_verify && eligible.length > 0 && (
        <div data-testid="fm092-verify-panel" className="rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] p-3 space-y-2">
          <div className="font-semibold text-[#6941C6]">
            {t('İkinci Kişi Doğrulaması (FM.092 Challenge)', 'Second-Person Verification (FM.092 Challenge)')} ({eligible.length} {t('hayvan hazır', 'animals ready')})
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              className={`${input} flex-1 min-w-[220px] bg-white`}
              placeholder={t('Doğrulama / iade gerekçesi (en az 3 karakter)', 'Verification justification')}
              value={verifyReason}
              onChange={(e) => setVerifyReason(e.target.value)}
            />
            <button
              type="button"
              data-testid="fm092-verify-btn"
              disabled={busy || verifyReason.trim().length < 3}
              className="rounded-lg bg-[#027A48] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#05603A] disabled:opacity-50"
              onClick={() => onVerify('VERIFIED', verifyReason.trim(), eligible.map((r) => r.animal), () => setVerifyReason(''))}
            >
              {t('Challenge Skorlarını Doğrula', 'Verify Challenge Scores')}
            </button>
            <button
              type="button"
              disabled={busy || verifyReason.trim().length < 3}
              className="rounded-lg border border-[#FECDCA] bg-white px-3 py-1.5 text-xs font-semibold text-[#B42318] hover:bg-[#FEF3F2] disabled:opacity-50"
              onClick={() => onVerify('RETURNED', verifyReason.trim(), eligible.map((r) => r.animal), () => setVerifyReason(''))}
            >
              {t('İade Et', 'Return')}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function Fm092ChallengeCard({ sampleId, t, onUpdated, onFlagsLoaded }) {
  const [open, setOpen] = useState(false);
  const [working, setWorking] = useState(null);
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
  const [notice, setNotice] = useState('');

  function selectPage(data, number) {
    const saved = data.pages.find((entry) => entry.page === number);
    const scanned = data.ocr_pages?.find((entry) => entry.page === number);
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
    setNotice('');
    setBusy(true);
    try {
      await fn();
    } catch (err) {
      setError(extractError(err, t('İşlem tamamlanamadı.', 'Operation failed.')));
    } finally {
      setBusy(false);
    }
  }
  function refresh() {
    if (!discard()) return;
    return perform(async () => {
      const { data } = await getFm092(sampleId);
      setState(data);
      setEditable(data.can_edit);
      if (data.conditional_flags) onFlagsLoaded?.(data.conditional_flags);
      selectPage(data, Math.max(1, Math.min(page, data.page_count)));
    });
  }
  async function upload() {
    if (!file || !discard()) return;
    await perform(async () => {
      const { data } = await uploadFm092(sampleId, file, state.revision, reason);
      setState((prev) => ({ ...(prev || {}), ...data }));
      selectPage(data, 1);
      setFile(null);
      setReason('');
      setNotice(t('FM.092 PDF taraması yüklendi.', 'FM.092 PDF uploaded.'));
      onUpdated?.();
    });
  }
  function changeRow(index, key, value) {
    edit({
      ...draft,
      rows: draft.rows.map((row, i) => (i === index ? { ...row, [key]: value === '' ? null : Number(value) } : row)),
    });
  }
  const hasSource = Boolean(state?.source_digest);
  useEffect(() => {
    refresh();
  }, [sampleId]);

  function startEntry() {
    setOpen(true);
    if (editable && !working) {
      const digital = state.digital || { rows: [], revision: 0 };
      setWorking({ revision: digital.revision, rows: digital.rows.length ? digital.rows : [{ ...blank(), group: '' }] });
    }
  }

  return (
    <section
      data-testid="sensitization-source-check"
      className={'min-w-0 space-y-3 rounded-xl border border-[#EAECF0] bg-white p-4 text-xs shadow-sm ' + (open ? 'md:col-span-2' : '')}
    >
      <RawFormCardHeader
        title={t('FM.092 — Challenge Skorları (Tablo 9–10)', 'FM.092 — Challenge Scores (Tables 9–10)')}
        subtitle={t('Polar (G1/G2) ve Apolar (G3/G4) · 24s / 48s Sol & Sağ Flank', 'Polar & Non-Polar · 24h / 48h LF & RF')}
        loaded={!!state}
        entries={state?.digital?.rows?.length || 0}
        verified={state?.verified_count || 0}
        mismatches={state?.mismatch_count || 0}
        pages={state?.page_count || 0}
        editable={editable}
        busy={busy}
        open={open}
        onToggle={() => setOpen(!open)}
        onEnter={startEntry}
        onScan={(chosen) => {
          setFile(chosen);
          setOpen(true);
        }}
        t={t}
      />
      {error && <p role="alert" className="rounded border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-1.5 text-[#B42318]">{error}</p>}
      {notice && <p role="status" className="rounded border border-[#ABEFC6] bg-[#ECFDF3] px-2.5 py-1.5 text-[#027A48]">{notice}</p>}
      {(error || (open && state)) && (
        <button type="button" className={button} disabled={busy} onClick={refresh}>{t('Yenile', 'Refresh')}</button>
      )}
      {busy && <span role="status" className="text-[#6941C6]">{t('İşlem sürüyor…', 'Working…')}</span>}
      <div hidden={!open}>
        {state && (
          <fieldset disabled={busy} className="space-y-3">
            <DigitalScores
              working={working}
              setWorking={setWorking}
              digital={state.digital || { rows: [], revision: 0 }}
              editable={editable}
              t={t}
              onSave={(payload, done) =>
                perform(async () => {
                  const { data } = await saveFm092Digital(sampleId, payload);
                  if (state.revision === data.revision) setState((prev) => ({ ...prev, ...data }));
                  else {
                    setState((prev) => ({ ...prev, digital: data.digital }));
                    setError(t('Dijital kayıt saklandı. Kaynak PDF güncellendi, ekranı yenileyin.', 'Digital entry saved. Refresh to see comparison.'));
                  }
                  setNotice(t('FM.092 dijital skorları kaydedildi.', 'FM.092 digital scores saved.'));
                  done();
                  onUpdated?.();
                })
              }
            />
            <Comparison
              state={state}
              select={(n) => { if (discard()) selectPage(state, n); }}
              t={t}
              busy={busy}
              onVerify={(decision, verifyReason, animals, done) =>
                perform(async () => {
                  const { data } = await verifyFm092(sampleId, {
                    revision: state.digital.revision,
                    decision,
                    reason: verifyReason,
                    animals,
                  });
                  setState((prev) => ({ ...prev, ...data }));
                  setNotice(decision === 'VERIFIED' ? t('Challenge skorları doğrulandı.', 'Challenge scores verified.') : t('Kayıtlar iade edildi.', 'Returned.'));
                  done();
                  onUpdated?.();
                })
              }
            />
            <h4 className="font-semibold text-[#101828]">{t('Taranmış ham veri formu', 'Scanned raw data form')}</h4>
            {editable && file && (
              <div className="flex flex-wrap items-center gap-2">
                <span>{file.name}</span>
                {hasSource && file && (
                  <input className={input} aria-label={t('Değişiklik gerekçesi', 'Replacement reason')}
                    placeholder={t('PDF değişiyorsa gerekçe girin', 'Reason if replacing PDF')} value={reason} maxLength={500}
                    onChange={(e) => setReason(e.target.value)} />
                )}
                <button type="button" className={button} disabled={!file} onClick={upload}>{t('PDF yükle', 'Upload PDF')}</button>
              </div>
            )}
            {!hasSource && <p className="text-[#667085]">{t('Henüz kaynak PDF yüklenmedi.', 'No source PDF yet.')}</p>}
            {hasSource && (
              <>
                <p className="font-medium">{state.filename} · {state.ocr_pages?.length || 0}/{state.page_count} {t('sayfa OCR ile okundu', 'pages read with OCR')}</p>
                <div className="flex flex-wrap items-center gap-2">
                  <label>{t('Kaynak sayfa', 'Source page')}{' '}
                    <select className={input} value={page} onChange={(e) => { if (discard()) selectPage(state, Number(e.target.value)); }}>
                      {Array.from({ length: state.page_count }, (_, i) => <option key={i + 1}>{i + 1}</option>)}
                    </select>
                  </label>
                  {editable && (
                    <button type="button" className={button} onClick={() => {
                      if (!discard()) return;
                      perform(async () => {
                        const { data } = await readFm092(sampleId, page, state.source_digest);
                        setState((prev) => ({ ...prev, ...data.workspace }));
                        edit({ study_code: data.study_code, group: data.group, rows: data.rows });
                      });
                    }}>{t('Bu sayfayı OCR ile oku', 'Read this page with OCR')}</button>
                  )}
                </div>
                <RawSourceImage fetchImage={getFm092Image} key={`${state.source_digest}-${page}`} sampleId={sampleId} digest={state.source_digest} page={page} t={t} />
                {editable && (
                  <details className="space-y-2">
                    <summary className="cursor-pointer font-medium">{t('Form okumasını incele veya gerekçeli düzelt', 'Review or amend form transcription')}</summary>
                    <div className="flex flex-wrap gap-3">
                      <label>{t('Formdaki çalışma kodu', 'Study code on form')} <input className={input} value={draft.study_code || ''} onChange={(e) => edit({ ...draft, study_code: e.target.value })} /></label>
                      <label>{t('Formdaki grup', 'Group on form')}
                        <select className={input} value={draft.group || ''} onChange={(e) => edit({ ...draft, group: e.target.value })}>
                          <option value="">{t('Grup seçin', 'Select group')}</option>
                          {groups.map(([code, tr, en]) => <option key={code} value={code}>{code} · {t(tr, en)}</option>)}
                        </select>
                      </label>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left">
                        <thead><tr><th>{t('Hayvan no', 'Animal no.')}</th>{columns.map(([key, tr, en]) => <th key={key}>{t(tr, en)}</th>)}<th /></tr></thead>
                        <tbody>
                          {draft.rows.map((row, i) => (
                            <tr key={i}>
                              <td><input className={`${input} w-16`} type="number" min="1" value={row.animal ?? ''} onChange={(e) => changeRow(i, 'animal', e.target.value)} /></td>
                              {columns.map(([key]) => (
                                <td key={key}>
                                  <select className={input} value={row[key] ?? ''} onChange={(e) => changeRow(i, key, e.target.value)}>
                                    <option value="">—</option>{[0, 1, 2, 3].map((x) => <option key={x}>{x}</option>)}
                                  </select>
                                </td>
                              ))}
                              <td><button type="button" className={button} onClick={() => edit({ ...draft, rows: draft.rows.filter((_, n) => n !== i) })}>{t('Satırı kaldır', 'Remove')}</button></td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <button type="button" className={button} onClick={() => edit({ ...draft, rows: [...draft.rows, blank()] })}>{t('Hayvan satırı ekle', 'Add row')}</button>
                    {state.pages.some((entry) => entry.page === page) && (
                      <label className="block">{t('Düzeltme gerekçesi', 'Correction reason')}{' '}
                        <input className={input} value={correctionReason} maxLength={500} onChange={(e) => setCorrectionReason(e.target.value)} />
                      </label>
                    )}
                    <label className="block">
                      <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />{' '}
                      {t('FM.092 kodunu, çalışma kodunu, ilk challenge skorlarını ve EX.001 eşleşmesini kontrol ettim.', 'Checked against source.')}
                    </label>
                    <button type="button" className={button} disabled={!checked || !draft.study_code || !draft.group || !draft.rows.length || draft.rows.some((r) => !r.animal)}
                      onClick={() => perform(async () => {
                        const { data } = await saveFm092(sampleId, page, {
                          group: draft.group, rows: draft.rows, study_code: draft.study_code,
                          reason: correctionReason, checked_against_source: checked,
                          source_digest: state.source_digest, revision: state.revision,
                        });
                        setState((prev) => ({ ...prev, ...data }));
                        selectPage(data, page);
                      })}>{t('Form okumasını kaydet', 'Save transcription')}</button>
                  </details>
                )}
                {[9, 10].map((table) => (
                  <div key={table} className="overflow-x-auto">
                    <h4 className="mb-1 font-semibold">
                      {table === 9
                        ? t('Form okuması · Tablo 9 · Polar', 'Form transcription · Table 9 · Polar')
                        : t('Form okuması · Tablo 10 · Apolar', 'Form transcription · Table 10 · Non-polar')}
                    </h4>
                    <table className="w-full text-left">
                      <thead>
                        <tr>
                          <th>{t('Sayfa', 'Page')}</th>
                          <th>{t('Grup', 'Group')}</th>
                          <th>{t('Hayvan no', 'Animal no.')}</th>
                          {columns.map(([key, tr, en]) => (
                            <th key={key}>{t(tr, en)}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {(state.pages || [])
                          .filter((entry) => entry.table === table)
                          .flatMap((entry) =>
                            entry.rows.map((row) => (
                              <tr key={row.animal}>
                                <td>
                                  <button type="button" className="underline" onClick={() => { if (discard()) selectPage(state, entry.page); }}>
                                    {entry.page}
                                  </button>
                                </td>
                                <td>{entry.group}</td>
                                <td>{row.animal}</td>
                                {columns.map(([key]) => (
                                  <td key={key}>{row[key] ?? '—'}</td>
                                ))}
                              </tr>
                            ))
                          )}
                      </tbody>
                    </table>
                  </div>
                ))}
                <p>{t('— okunamayan veya boş bırakılan skoru gösterir.', '— indicates a missing or unreadable score.')}</p>
              </>
            )}
          </fieldset>
        )}
      </div>
    </section>
  );
}

function SensMetadataEditor({ form, data, editable, onSave, t }) {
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
    <div data-testid={`sens-metadata-${form}`} className="rounded-lg border border-[#EAECF0] bg-[#FCFCFD] p-3 space-y-2.5">
      <h4 className="font-semibold text-[#101828]">
        {SENS_NAMES[form] ? t(...SENS_NAMES[form]) : form}
      </h4>

      {form === 'EX001' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <label className="block">
              <span className="text-[11px] text-[#475467]">{t('Tür / Suş', 'Species / Strain')}</span>
              <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.species || ''}
                onChange={(e) => setMeta({ ...meta, species: e.target.value })} placeholder="Örn. Dunkin Hartley Kobay" />
            </label>
            <label className="block">
              <span className="text-[11px] text-[#475467]">{t('Güvenilirlik kontrolü (Pozitif kontrol referansı)', 'Reliability check')}</span>
              <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta.reliability_check_substance || ''}
                onChange={(e) => setMeta({ ...meta, reliability_check_substance: e.target.value })} />
            </label>
          </div>
          <div className="rounded-lg border border-[#FEDF89] bg-[#FFFAEB] p-2.5 space-y-1.5">
            <div className="text-[11px] font-semibold text-[#93370D]">
              {t('Koşullu GPMT Fazları (Yalnızca bu çalışmada kullanıldığında açın)', 'Conditional GPMT Phases')}
            </div>
            <label className="flex items-center gap-2 text-xs text-[#344054]">
              <input type="checkbox" disabled={!editable} checked={Boolean(meta.sds_pretreatment_enabled)}
                onChange={(e) => setMeta({ ...meta, sds_pretreatment_enabled: e.target.checked })} />
              <span>{t('Gün 6 — %10 SDS (Vazelin içinde) ön hazırlık bu çalışmada uygulanacak', 'Enable Day 6 — 10% SDS Pre-treatment')}</span>
            </label>
            <label className="flex items-center gap-2 text-xs text-[#344054]">
              <input type="checkbox" disabled={!editable} checked={Boolean(meta.rechallenge_enabled)}
                onChange={(e) => setMeta({ ...meta, rechallenge_enabled: e.target.checked })} />
              <span>{t('Koşullu 2. Challenge (Re-challenge) kartını bu çalışma için aç', 'Enable Conditional 2nd Challenge (Re-challenge)')}</span>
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
                        <option value="M">M</option>
                        <option value="F">F</option>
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
                onClick={() => setAnimals([...animals, { study_animal_no: '', animal_id: '', group: 'G1', sex: 'M' }])}>
                {t('Hayvan ekle', 'Add animal')}
              </button>
              <input className={input} placeholder={t('Not (opsiyonel)', 'Note')} value={reason} onChange={(e) => setReason(e.target.value)} />
              <button type="button" className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white"
                onClick={() => onSave({ revision: data.revision, reason, metadata: { ...meta, animals } })}>
                {t('EX.001 & Koşullu Fazları Kaydet', 'Save EX.001 & Flags')}
              </button>
            </div>
          )}
        </>
      )}

      {form === 'FM225' && (
        <div className="space-y-2">
          <div className="grid grid-cols-1 gap-2">
            {[
              ['intradermal_extraction', 'Faz 1 — İntradermal İndüksiyon Ekstraksiyonu (Gün -3)'],
              ['topical_extraction', 'Faz 2 — Topikal İndüksiyon Ekstraksiyonu (Gün 4)'],
              ['challenge_extraction', 'Faz 3 — Challenge Ekstraksiyonu (Gün 18)'],
            ].map(([k, lbl]) => (
              <label key={k} className="block">
                <span className="text-[11px] text-[#475467]">{lbl}</span>
                <input className={`${input} mt-0.5 w-full`} disabled={!editable} value={meta[k] || ''}
                  onChange={(e) => setMeta({ ...meta, [k]: e.target.value })} placeholder="Örn. 3 cm²/mL, 50°C, 72s, Berrak" />
              </label>
            ))}
          </div>
          {editable && (
            <button type="button" className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white"
              onClick={() => onSave({ revision: data.revision, reason, metadata: meta })}>
              {t('FM.225 (3 Faz) Kaydet', 'Save FM.225')}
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

function SensFormCard({ sampleId, firstForm, t, documents = false, onUpdated }) {
  const [open, setOpen] = useState(documents);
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

  const label = (key) => (SENS_NAMES[key] ? t(...SENS_NAMES[key]) : key);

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
    if (draft && !window.confirm(t('Kaydedilmemiş dijital giriş bırakılsın mı?', 'Discard unsaved entries?'))) return;
    return perform(async () => {
      const { data: next } = await getSensForm(sampleId, code);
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
    refresh(firstForm);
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
      data-testid={documents ? 'sens-study-documents' : 'sens-card-' + firstForm}
      className={'min-w-0 space-y-3 rounded-xl border border-[#EAECF0] bg-white p-4 text-xs shadow-sm ' + (open ? 'md:col-span-2' : '')}
    >
      {documents ? (
        <button type="button" className="text-sm font-semibold text-[#101828]" disabled={busy} aria-expanded={open}
          onClick={() => { setOpen(!open); if (!open && !data) refresh(firstForm); }}>
          {t('Sensitizasyon Çalışma Belgeleri & Koşullu Faz Ayarları (EX.001, FM.225, HADYEK, FM.024, Plan/Rapor)', 'Sensitization Study Documents')}
        </button>
      ) : (
        <RawFormCardHeader
          title={label(firstForm)}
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
          onScan={(chosen) => { setFile(chosen); setOpen(true); }}
          t={t}
        />
      )}
      {error && <p role="alert" className="rounded border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-1.5 text-[#B42318]">{error}</p>}
      {notice && <p role="status" className="rounded border border-[#ABEFC6] bg-[#ECFDF3] px-2.5 py-1.5 text-[#027A48]">{notice}</p>}
      {busy && <p role="status" className="text-[#6941C6]">{t('İşlem sürüyor…', 'Working…')}</p>}
      {open && data && (
        <fieldset disabled={busy} className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            {documents && (
              <label>
                {t('Belge / Kayıt', 'Document')}{' '}
                <select className={input} value={form} onChange={(e) => refresh(e.target.value)}>
                  {forms.map((f) => (
                    <option key={f.form} value={f.form}>{label(f.form)}</option>
                  ))}
                </select>
              </label>
            )}
            <button type="button" className={button} onClick={() => refresh(form)}>{t('Yenile', 'Refresh')}</button>
          </div>

          {documents && (
            <SensMetadataEditor
              form={form}
              data={data}
              editable={editable}
              t={t}
              onSave={(payload) =>
                perform(async () => {
                  const res = await saveSensMetadata(sampleId, form, payload);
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
              {!!rows.length && (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                        {[
                          ['Grup', 'Group'],
                          ...(form === 'FM090' ? [] : [['Hayvan no', 'Animal no.']]),
                          ['Dönem / Faz', 'Period'],
                          ['Alan', 'Field'],
                          ['Değer', 'Value'],
                        ].map(([tr, en]) => <th key={en} className="py-1 pr-2">{t(tr, en)}</th>)}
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
                                  {(key === 'period' ? data.periods : data.fields).map((k) => <option key={k} value={k}>{label(k)}</option>)}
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
                  <button type="button" className={button} onClick={() => { setReason(''); setDraft(rows.length ? rows : [newRow()]); }}>
                    {t('Dijital veri gir / düzenle', 'Enter / edit digital data')}
                  </button>
                ) : (
                  <div className="flex flex-wrap items-center gap-2">
                    <button type="button" className={button} onClick={() => setDraft([...draft, newRow()])}>{t('Satır ekle', 'Add row')}</button>
                    {!!data.digital?.rows?.length && (
                      <label>{t('Düzeltme gerekçesi', 'Correction reason')}{' '}
                        <input className={input} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
                      </label>
                    )}
                    <button type="button" className="rounded bg-[#7F56D9] px-3 py-1 text-xs font-semibold text-white"
                      onClick={() => perform(async () => {
                        const res = await saveSensDigital(sampleId, form, { revision: data.revision, rows: draft, reason });
                        setData((prev) => ({ ...(prev || {}), ...res.data }));
                        setDraft(null);
                        setReason('');
                        setNotice(t('Dijital kayıt saklandı.', 'Saved.'));
                        onUpdated?.();
                      })}>{t('Dijital kaydı sakla', 'Save digital entry')}</button>
                    <button type="button" className={button} onClick={() => { setDraft(null); setReason(''); }}>{t('Vazgeç', 'Cancel')}</button>
                  </div>
                ))}
            </div>
          )}

          <h4 className="font-semibold text-[#101828]">{t('Kaynak belge / Tarama', 'Source document')}</h4>
          {data.source && (
            <button type="button" className="text-[#6941C6] underline" onClick={() => perform(async () => {
              const blob = (await downloadSensSource(sampleId, form, data.source.digest)).data;
              const url = URL.createObjectURL(blob);
              const a = document.createElement('a'); a.href = url; a.download = data.source.name; a.click();
              setTimeout(() => URL.revokeObjectURL(url), 10000);
            })}>{data.source.name}</button>
          )}
          {editable && (documents || file) && (
            <div className="flex flex-wrap gap-2 items-center">
              {documents ? (
                <input key={fileKey} type="file" accept={data.extensions.map((ext) => '.' + ext).join(',')} onChange={(e) => setFile(e.target.files?.[0] || null)} />
              ) : (
                <span>{file?.name}</span>
              )}
              {data.source && file && !draft && (
                <input className={input} maxLength={500} placeholder={t('Kaynak değişikliği gerekçesi', 'Reason')} value={reason} onChange={(e) => setReason(e.target.value)} />
              )}
              <button type="button" disabled={!file || !!draft} className={button} onClick={() => perform(async () => {
                const res = await uploadSensSource(sampleId, form, file, data.revision, reason);
                setData((prev) => ({ ...(prev || {}), ...res.data })); setFile(null); setFileKey((k) => k + 1); setReason(''); setPage(1);
                setNotice(t('Tarama yüklendi.', 'Uploaded.'));
                onUpdated?.();
              })}>{t('Belge yükle', 'Upload')}</button>
            </div>
          )}

          {raw && data.source && (
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <label>{t('PDF sayfası', 'PDF page')}{' '}
                  <select className={input} value={page} onChange={(e) => setPage(Number(e.target.value))}>
                    {Array.from({ length: data.source.count }, (_, i) => <option key={i + 1}>{i + 1}</option>)}
                  </select>
                </label>
                {editable && !draft && (
                  <button type="button" className={button} onClick={() => perform(async () => {
                    const res = await readSensPage(sampleId, form, page, data.source.digest);
                    setData((prev) => ({ ...(prev || {}), ...res.data }));
                    onUpdated?.();
                  })}>{t('Sayfayı OCR ile oku', 'Read page with OCR')}</button>
                )}
              </div>
              <RawSourceImage key={`${form}-${data.source.digest}-${page}`} sampleId={sampleId} form={form} page={page} digest={data.source.digest} fetchImage={getSensImage} t={t} />
            </div>
          )}

          {raw && !!data.comparison?.length && (
            <div className="space-y-2">
              <div className="overflow-x-auto">
                <h4 className="font-semibold text-[#101828] mb-1">{t('Karşılaştırma & Doğrulama', 'Comparison & Verification')}</h4>
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-[#EAECF0] text-[11px] text-[#667085]">
                      {['Grup', 'Hayvan', 'Dönem', 'Alan', 'Dijital', 'OCR', 'Durum', 'Doğrulama'].map((h) => <th key={h} className="py-1 pr-2">{h}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {data.comparison.map((r, i) => (
                      <tr key={i} className={`border-b border-[#F2F4F7] ${r.status === 'MISMATCH' ? 'bg-[#FEF3F2]' : ''}`}>
                        <td className="py-1 pr-2">{r.group || '—'}</td>
                        <td className="py-1 pr-2">{r.animal || '—'}</td>
                        <td className="py-1 pr-2">{r.period}</td>
                        <td className="py-1 pr-2">{label(r.field)}</td>
                        <td className="py-1 pr-2 font-mono">{r.digital ?? '—'}</td>
                        <td className="py-1 pr-2 font-mono">{r.ocr ?? '—'}</td>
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
                            <span className="text-[11px] text-[#667085]">{t('Bekliyor', 'Pending')}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {data.can_verify && verifiableRows.length > 0 && (
                <div data-testid={`sens-verify-panel-${form}`} className="rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] p-3 space-y-2">
                  <div className="font-semibold text-[#6941C6]">
                    {t('İkinci Kişi Doğrulaması', 'Second-Person Verification')} ({verifiableRows.length} {t('satır hazır', 'rows ready')})
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <input className={`${input} flex-1 min-w-[200px] bg-white`} placeholder={t('Doğrulama gerekçesi (en az 3 karakter)', 'Justification')}
                      value={verifyReason} onChange={(e) => setVerifyReason(e.target.value)} />
                    <button type="button" data-testid={`sens-verify-btn-${form}`} disabled={verifyReason.trim().length < 3}
                      className="rounded-lg bg-[#027A48] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#05603A] disabled:opacity-50"
                      onClick={() => perform(async () => {
                        const res = await verifySensForm(sampleId, form, {
                          revision: data.revision,
                          decision: 'VERIFIED',
                          reason: verifyReason.trim(),
                          rows: verifiableRows.map((r) => ({ group: r.group || '', animal: r.animal || '', period: r.period, field: r.field })),
                        });
                        setData((prev) => ({ ...(prev || {}), ...res.data }));
                        setVerifyReason('');
                        setNotice(t('Kayıtlar doğrulandı.', 'Verified.'));
                        onUpdated?.();
                      })}>{t('Tüm Uygun Satırları Doğrula', 'Verify Eligible Rows')}</button>
                    <button type="button" disabled={verifyReason.trim().length < 3}
                      className="rounded-lg border border-[#FECDCA] bg-white px-3 py-1.5 text-xs font-semibold text-[#B42318] hover:bg-[#FEF3F2] disabled:opacity-50"
                      onClick={() => perform(async () => {
                        const res = await verifySensForm(sampleId, form, {
                          revision: data.revision,
                          decision: 'RETURNED',
                          reason: verifyReason.trim(),
                          rows: verifiableRows.map((r) => ({ group: r.group || '', animal: r.animal || '', period: r.period, field: r.field })),
                        });
                        setData((prev) => ({ ...(prev || {}), ...res.data }));
                        setVerifyReason('');
                        setNotice(t('Kayıtlar düzeltmeye iade edildi.', 'Returned for correction.'));
                        onUpdated?.();
                      })}>{t('Düzeltmeye İade Et', 'Return for Correction')}</button>
                  </div>
                </div>
              )}
            </div>
          )}
        </fieldset>
      )}
    </section>
  );
}

export default function SensitizationSourceCheck({ sampleId, t, documents = false, onUpdated }) {
  const [flags, setFlags] = useState({ sds_pretreatment_enabled: false, rechallenge_enabled: false });

  if (documents) {
    return <SensFormCard sampleId={sampleId} firstForm="EX001" documents t={t} onUpdated={onUpdated} />;
  }

  return (
    <div data-testid="sensitization-study-forms" className="grid grid-cols-1 items-start gap-4 md:grid-cols-2">
      <Fm092ChallengeCard sampleId={sampleId} t={t} onUpdated={onUpdated} onFlagsLoaded={setFlags} />
      <SensFormCard sampleId={sampleId} firstForm="FM092_IND" t={t} onUpdated={onUpdated} />
      <SensFormCard sampleId={sampleId} firstForm="FM091" t={t} onUpdated={onUpdated} />
      <SensFormCard sampleId={sampleId} firstForm="FM090" t={t} onUpdated={onUpdated} />
      <SensFormCard sampleId={sampleId} firstForm="FM084" t={t} onUpdated={onUpdated} />
      {flags.rechallenge_enabled && (
        <SensFormCard sampleId={sampleId} firstForm="FM092_RECH" t={t} onUpdated={onUpdated} />
      )}
    </div>
  );
}
