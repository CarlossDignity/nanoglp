import React, { useRef } from 'react';
import { ChevronDown, Edit3, Eye, FileUp } from 'lucide-react';

export default function RawFormCardHeader({
  title,
  subtitle = '',
  loaded,
  entries = 0,
  pages = 0,
  verified = 0,
  mismatches = 0,
  editable,
  busy,
  open,
  onToggle,
  onEnter,
  onScan,
  t,
}) {
  const status =
    entries > 0 && verified >= entries
      ? t('Doğrulandı', 'Verified')
      : mismatches > 0
      ? t('Fark İncelemesi Bekliyor', 'Mismatch Review')
      : pages
      ? t('Tarama yüklendi', 'Scan uploaded')
      : entries
      ? t('Tarama / doğrulama bekliyor', 'Awaiting scan / verification')
      : t('Giriş bekliyor', 'Awaiting entry');

  const statusCls =
    entries > 0 && verified >= entries
      ? 'border-[#ABEFC6] bg-[#ECFDF3] text-[#027A48]'
      : mismatches > 0
      ? 'border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]'
      : 'border-[#EAECF0] bg-[#F9FAFB] text-[#475467]';

  const picker = useRef(null);
  return <>
    <div className="flex items-start justify-between gap-3">
      <div>
        <button type="button" aria-expanded={open} onClick={onToggle} disabled={!loaded || busy}
          className="flex items-center gap-1 text-left text-sm font-semibold text-[#101828]">
          {title}<ChevronDown aria-hidden="true" className={'h-3.5 w-3.5 text-[#667085] ' + (open ? 'rotate-180' : '')} />
        </button>
        {subtitle && <p className="mt-0.5 text-[11px] text-[#667085]">{subtitle}</p>}
        {loaded && (
          <p className="mt-0.5 text-xs text-[#667085]">
            {t('Girilen satır', 'Rows entered')}: <strong>{entries}</strong>
            {' · '}
            {t('Doğrulandı', 'Verified')}: <strong className={verified > 0 ? 'text-[#027A48]' : ''}>{verified}</strong>
            {' · '}
            {t('Tarama sayfası', 'Scanned pages')}: <strong>{pages}</strong>
            {mismatches > 0 && (
              <span className="ml-1.5 font-semibold text-[#B42318]">
                · {t('Fark', 'Mismatch')}: {mismatches}
              </span>
            )}
          </p>
        )}
      </div>
      {loaded && <span className={`whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium ${statusCls}`}>{status}</span>}
    </div>
    {loaded && <div className="mt-4 flex flex-wrap gap-2">
      <button type="button" disabled={busy} onClick={onEnter}
        className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-50">
        {editable ? <Edit3 className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
        {editable ? t('Veri Gir', 'Enter Data') : t('Görüntüle / Doğrula', 'View / Verify')}
      </button>
      {editable && <>
        <button type="button" disabled={busy} onClick={() => picker.current?.click()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-semibold text-[#344054] shadow-sm hover:bg-[#F9FAFB] disabled:opacity-50">
          <FileUp className="h-3.5 w-3.5 text-[#6941C6]" />{t('Tarama Yükle', 'Upload Scan')}
        </button>
        <input ref={picker} type="file" accept=".pdf,application/pdf" hidden onChange={e => {
          const file = e.target.files?.[0];
          if (file) onScan(file);
          e.target.value = '';
        }} />
      </>}
    </div>}
  </>;
}
