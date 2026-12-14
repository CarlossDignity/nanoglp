import React, { useEffect, useState } from 'react';

const button = 'rounded border border-slate-300 bg-white px-2 py-1 text-xs';
export default function RawSourceImage({ sampleId, page, digest, t, fetchImage, form }) {
  const [url, setUrl] = useState('');
  const [error, setError] = useState(false);
  const [rotation, setRotation] = useState(0);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    let objectUrl;
    setError(false);
    fetchImage(sampleId, page, digest, form).then(({ data }) => {
      if (active) {
        objectUrl = URL.createObjectURL(data);
        setUrl(objectUrl);
      }
    }).catch(() => { if (active) setError(true); });
    return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [sampleId, page, digest, attempt, fetchImage, form]);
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
      <img src={url} alt={t('Kaynak form sayfası', 'Source form page')}
        className="max-h-full max-w-full object-contain" style={{ height: '100%', width: '100%', transform: `rotate(${rotation}deg)` }} />
    </div>
  </div>;
}
