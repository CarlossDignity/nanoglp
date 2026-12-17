import React, { useEffect, useRef, useState } from 'react';
import { Calendar, ChevronDown, X } from 'lucide-react';
import { DATE_FILTER_MODES } from '../utils/sampleTrackingFilters';

function fmtShortDate(iso) {
  if (!iso) return '';
  const [y, m, d] = String(iso).slice(0, 10).split('-');
  return d && m && y ? `${d}.${m}.${y.slice(-2)}` : iso;
}

export default function DateRangeFilter({
  mode = 'opened',
  from = '',
  to = '',
  onChange,
  align = 'right',
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);

  const isActive = Boolean(from || to);
  const activeMode = DATE_FILTER_MODES.find((m) => m.key === mode) || DATE_FILTER_MODES[0];

  useEffect(() => {
    if (!open || typeof document === 'undefined') return undefined;
    const onPointerDown = (event) => {
      if (rootRef.current && !rootRef.current.contains(event.target)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const summaryLabel = isActive
    ? `${fmtShortDate(from) || '…'} – ${fmtShortDate(to) || '…'}`
    : 'Tümü';

  const handleClear = (e) => {
    e?.stopPropagation?.();
    onChange({ dateMode: mode, dateFrom: '', dateTo: '' });
  };

  return (
    <div ref={rootRef} className="relative inline-flex shrink-0">
      <div
        className={`inline-flex h-8 items-center rounded-lg border transition ${
          open
            ? 'border-purple-400 bg-white ring-2 ring-purple-500/20 text-slate-900'
            : isActive
            ? 'border-purple-300 bg-purple-50 text-purple-900'
            : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50/70'
        }`}
      >
        <button
          type="button"
          data-testid="date-range-filter-btn"
          aria-label="Tarih aralığı filtresi"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className={`inline-flex h-full items-center gap-1.5 pl-2.5 ${isActive ? 'pr-1.5' : 'pr-2'} text-xs cursor-pointer whitespace-nowrap focus:outline-none`}
        >
          <Calendar className={`w-3.5 h-3.5 shrink-0 ${isActive || open ? 'text-purple-600' : 'text-slate-400'}`} />
          <span className={`text-[11px] font-medium shrink-0 ${isActive ? 'text-purple-700' : 'text-slate-500'}`}>
            {isActive ? `${activeMode.shortLabel}:` : 'Tarih:'}
          </span>
          <span className={`max-w-[140px] truncate font-medium ${isActive ? 'text-purple-950 font-mono text-[11px]' : 'text-slate-800'}`}>
            {summaryLabel}
          </span>
          <ChevronDown
            className={`w-3.5 h-3.5 shrink-0 transition-transform duration-150 ${
              open ? 'rotate-180 text-purple-600' : isActive ? 'text-purple-500' : 'text-slate-400'
            }`}
          />
        </button>

        {isActive && (
          <button
            type="button"
            data-testid="clear-date-range-filter"
            aria-label="Tarih filtresini temizle"
            onClick={(e) => {
              handleClear(e);
              setOpen(false);
            }}
            className="inline-flex h-full items-center pr-2 pl-0.5 text-purple-600 hover:text-purple-950 focus:outline-none"
          >
            <X className="w-3 h-3" />
          </button>
        )}
      </div>

      {open && (
        <div
          data-testid="date-range-filter-popover"
          className={`absolute top-full z-50 mt-1.5 w-[310px] rounded-xl border border-slate-200 bg-white p-3 shadow-xl ring-1 ring-slate-900/5 space-y-3 ${
            align === 'right' ? 'right-0' : 'left-0'
          }`}
        >
          <div className="space-y-1">
            <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              Tarih Kriteri
            </span>
            <div className="grid grid-cols-3 gap-1 rounded-lg border border-slate-200 bg-slate-50 p-0.5">
              {DATE_FILTER_MODES.map((m) => {
                const selected = m.key === mode;
                return (
                  <button
                    key={m.key}
                    type="button"
                    data-testid={`date-mode-${m.key}`}
                    onClick={() => onChange({ dateMode: m.key, dateFrom: from, dateTo: to })}
                    className={`rounded-md px-1.5 py-1 text-[11px] font-medium transition ${
                      selected
                        ? 'bg-slate-900 text-white shadow-sm'
                        : 'text-slate-600 hover:bg-white hover:text-slate-900'
                    }`}
                  >
                    {m.shortLabel}
                  </button>
                );
              })}
            </div>
            <p className="text-[11px] text-slate-500">{activeMode.label}</p>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <label className="block space-y-1">
              <span className="block text-[10px] font-medium text-slate-500">Başlangıç</span>
              <input
                type="date"
                data-testid="date-range-from"
                value={from}
                onChange={(e) => onChange({ dateMode: mode, dateFrom: e.target.value, dateTo: to })}
                className="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus:border-purple-500 focus:outline-none"
              />
            </label>
            <label className="block space-y-1">
              <span className="block text-[10px] font-medium text-slate-500">Bitiş</span>
              <input
                type="date"
                data-testid="date-range-to"
                value={to}
                onChange={(e) => onChange({ dateMode: mode, dateFrom: from, dateTo: e.target.value })}
                className="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 focus:border-purple-500 focus:outline-none"
              />
            </label>
          </div>

          <div className="flex items-center justify-between pt-1 border-t border-slate-100">
            <button
              type="button"
              data-testid="date-range-reset-btn"
              disabled={!isActive}
              onClick={handleClear}
              className="text-[11px] font-medium text-slate-500 hover:text-red-700 disabled:opacity-40"
            >
              Temizle
            </button>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-md bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-slate-800"
            >
              Uygula
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
