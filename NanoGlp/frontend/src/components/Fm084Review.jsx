import React, { useEffect, useState } from 'react';
import { uploadFm084, exportFm084Draft, extractError, extractBlobError } from '../services/api';

const statusLabel = {
  readable: 'Okundu', corrected: 'Düzeltilmiş', ambiguous: 'Belirsiz',
  crossed_out: 'Üzeri çizilmiş', unreadable: 'Okunamadı', blank: 'Boş',
};
const inputClass = 'w-full min-w-20 rounded-md border border-slate-300 px-2 py-1.5 text-sm';
const buttonClass = 'rounded-md border border-slate-300 px-3 py-2 text-sm font-semibold hover:bg-slate-50 disabled:opacity-50';

export default function Fm084Review({ study, onClose }) {
  const [file, setFile] = useState(null);
  const [fileUrl, setFileUrl] = useState('');
  const [source, setSource] = useState(null);
  const [decisions, setDecisions] = useState({});
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    if (!file) return;
    const url = URL.createObjectURL(file);
    setFileUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  const change = (id, field, value) =>
    setDecisions(prev => ({ ...prev, [id]: { ...prev[id], [field]: value } }));

  async function readFile(event) {
    event.preventDefault();
    if (!file || pending) return;
    setPending('PDF okunuyor…');
    setError('');
    setSource(null);
    try {
      const { data } = await uploadFm084(study.id, file);
      setDecisions(Object.fromEntries(data.rows.map(row => [
        row.id, { id: row.id, choice: '', weight_g: row.weight_g || '', note: '' },
      ])));
      setSource(data);
    } catch (err) {
      setError(extractError(err, 'FM.084 okunamadı.'));
    } finally {
      setPending('');
    }
  }

  async function download() {
    setPending('Taslak hazırlanıyor…');
    setError('');
    try {
      const payload = Object.values(decisions).map(({ id, choice, weight_g, note }) => ({
        id, include: choice === 'include', weight_g: choice === 'include' ? weight_g.trim() : null, note,
      }));
      const { data } = await exportFm084Draft(study.id, source.id, payload);
      const url = URL.createObjectURL(data);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${study.study_code.replace(/[^A-Za-z0-9_.-]+/g, '_')}_Draft_22.4.docx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(await extractBlobError(err, 'Ağırlık tablosu indirilemedi.'));
    } finally {
      setPending('');
    }
  }

  const decisionsComplete = source?.rows.every(row => decisions[row.id]?.choice);
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/50 p-3 sm:p-6">
      <section role="dialog" aria-modal="true" aria-labelledby="fm084-title"
        className="max-h-[92vh] w-full max-w-6xl overflow-y-auto rounded-xl bg-white p-4 shadow-xl sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id="fm084-title" className="text-lg font-semibold text-slate-900">FM.084 ağırlık kaydı</h2>
            <p className="text-sm text-slate-600">{study.study_code} · Draft Report 22.4</p>
          </div>
          <button type="button" className={buttonClass} disabled={Boolean(pending)} onClick={onClose}>Kapat</button>
        </div>
        <form onSubmit={readFile} className="my-4 flex flex-wrap items-end gap-2">
          <label className="text-sm font-medium text-slate-800">
            FM.084 PDF
            <input type="file" accept=".pdf,application/pdf" className="mt-1 block max-w-full text-sm"
              disabled={Boolean(pending)} onChange={e => {
                setFile(e.target.files?.[0] || null);
                setSource(null);
                setError('');
              }} />
          </label>
          <button className={buttonClass} disabled={!file || Boolean(pending)}>Yükle ve oku</button>
          {file && fileUrl && <a href={fileUrl} target="_blank" rel="noreferrer" className={buttonClass}>PDF’yi aç</a>}
        </form>
        {pending && <p role="status" className="mb-3 text-sm text-slate-600">{pending}</p>}
        {error && <p role="alert" className="mb-3 rounded-md bg-red-50 p-2 text-sm text-red-800">{error}</p>}
        {source && <>
          <p className="mb-2 text-sm text-slate-600">
            Her hücreyi PDF ile karşılaştır. Değiştirdiğin, belirsiz veya dışarıda bıraktığın tartımlara not ekle.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-100 text-slate-800">
                <tr>{['Kaynak', 'Ham okuma', 'Ağırlık (g)', 'Karar', 'Kontrol notu'].map(text =>
                  <th key={text} scope="col" className="px-2 py-2">{text}</th>)}</tr>
              </thead>
              <tbody>{source.rows.map(row => {
                const d = decisions[row.id];
                const label = `Hayvan ${row.animal}, gün ${row.day}, PDF sayfa ${row.page}`;
                return <tr key={row.id} className="border-b border-slate-200 align-top">
                  <td className="min-w-32 p-2">
                    <a className="text-blue-700 underline" href={`${fileUrl}#page=${row.page}`} target="_blank" rel="noreferrer">
                      Sayfa {row.page}
                    </a>
                    <div>{row.animal} · Gün {row.day}</div><div>{row.date}</div>
                  </td>
                  <td className="min-w-28 p-2"><div>{row.raw || '—'}</div>
                    <div className={row.state === 'readable' ? 'text-slate-500' : 'font-semibold text-amber-800'}>
                      {statusLabel[row.state]}
                    </div>
                  </td>
                  <td className="p-2"><input aria-label={`Ağırlık: ${label}`} className={inputClass} inputMode="decimal"
                    disabled={Boolean(pending) || d.choice === 'exclude'} maxLength={16}
                    value={d.weight_g} onChange={e => change(row.id, 'weight_g', e.target.value)} /></td>
                  <td className="p-2"><select aria-label={`Karar: ${label}`} className={inputClass} value={d.choice}
                    disabled={Boolean(pending)} onChange={e => change(row.id, 'choice', e.target.value)}>
                    <option value="">İnceleme bekliyor</option>
                    <option value="include">Doğrula ve ekle</option>
                    <option value="exclude">Hariç bırak</option>
                  </select></td>
                  <td className="min-w-36 p-2"><textarea aria-label={`Not: ${label}`} className={inputClass} rows={1}
                    disabled={Boolean(pending)} maxLength={500} value={d.note}
                    onChange={e => change(row.id, 'note', e.target.value)} /></td>
                </tr>;
              })}</tbody>
            </table>
          </div>
          <button type="button" className={`${buttonClass} mt-4 bg-slate-900 text-white hover:bg-slate-800`}
            disabled={!decisionsComplete || Boolean(pending)} onClick={download}>Ağırlık tablosunu indir (.docx)</button>
        </>}
      </section>
    </div>
  );
}
