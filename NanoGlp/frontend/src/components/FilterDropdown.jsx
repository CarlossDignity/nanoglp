import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check, ChevronDown, Search, X } from 'lucide-react';

function foldTr(value) {
  return String(value || '')
    .replace(/İ/g, 'i')
    .replace(/I/g, 'i')
    .replace(/ı/g, 'i')
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '');
}

export default function FilterDropdown({
  testId,
  clearTestId,
  icon: Icon,
  prefix,
  ariaLabel,
  clearAriaLabel,
  value,
  emptyValue = 'ALL',
  onChange,
  options = [],
  searchable = false,
  searchPlaceholder = 'Ara…',
  emptyText = 'Sonuç yok',
  align = 'left',
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const rootRef = useRef(null);
  const searchRef = useRef(null);

  const isActive = value !== emptyValue;
  const selected = useMemo(
    () => options.find((opt) => opt.key === value) || options[0] || { key: emptyValue, label: 'Tümü' },
    [options, value, emptyValue]
  );

  const visibleOptions = useMemo(() => {
    const q = foldTr(query.trim());
    if (!q) return options;
    return options.filter((opt) => foldTr(opt.label).includes(q));
  }, [options, query]);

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

  useEffect(() => {
    if (open) {
      setQuery('');
      if (searchable && searchRef.current && typeof searchRef.current.focus === 'function') {
        searchRef.current.focus();
      }
    }
  }, [open, searchable]);

  const handleSelect = (nextKey) => {
    onChange(nextKey);
    setOpen(false);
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
          data-testid={testId}
          aria-label={ariaLabel}
          aria-haspopup="listbox"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className={`inline-flex h-full items-center gap-1.5 pl-2.5 ${isActive ? 'pr-1.5' : 'pr-2'} text-xs cursor-pointer whitespace-nowrap focus:outline-none`}
        >
          {Icon && (
            <Icon className={`w-3.5 h-3.5 shrink-0 ${isActive || open ? 'text-purple-600' : 'text-slate-400'}`} />
          )}
          {prefix && (
            <span className={`text-[11px] font-medium shrink-0 ${isActive ? 'text-purple-700' : 'text-slate-500'}`}>
              {prefix}
            </span>
          )}
          <span
            className={`max-w-[128px] truncate font-medium ${isActive ? 'text-purple-950' : 'text-slate-800'}`}
            title={selected.label}
          >
            {selected.label}
          </span>
          {isActive && selected.count !== undefined && (
            <span className="font-mono text-[10px] tabular-nums rounded-full bg-purple-200/70 px-1.5 py-0.2 font-semibold text-purple-900">
              {selected.count}
            </span>
          )}
          <ChevronDown
            className={`w-3.5 h-3.5 shrink-0 transition-transform duration-150 ${
              open ? 'rotate-180 text-purple-600' : isActive ? 'text-purple-500' : 'text-slate-400'
            }`}
          />
        </button>

        {isActive && (
          <button
            type="button"
            data-testid={clearTestId}
            aria-label={clearAriaLabel || `${prefix || ''} temizle`}
            onClick={(e) => {
              e.stopPropagation();
              onChange(emptyValue);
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
          role="listbox"
          data-testid={`${testId}-menu`}
          aria-label={ariaLabel}
          className={`absolute top-full z-50 mt-1.5 min-w-[235px] max-w-[285px] rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl ring-1 ring-slate-900/5 ${
            align === 'right' ? 'right-0' : 'left-0'
          }`}
        >
          {searchable && options.length > 5 && (
            <div className="relative mb-1.5">
              <Search className="w-3.5 h-3.5 text-slate-400 pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                ref={searchRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={searchPlaceholder}
                className="w-full rounded-lg border border-slate-200 bg-slate-50/70 pl-8 pr-2.5 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:bg-white focus:border-purple-400 focus:outline-none"
              />
            </div>
          )}

          <div className="max-h-64 overflow-y-auto space-y-0.5">
            {visibleOptions.length === 0 ? (
              <div className="px-2.5 py-3 text-center text-xs text-slate-400">{emptyText}</div>
            ) : (
              visibleOptions.map((opt) => {
                const isSelected = opt.key === value;
                return (
                  <button
                    key={opt.key}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    data-testid={`${testId}-option-${opt.key}`}
                    onClick={() => handleSelect(opt.key)}
                    className={`w-full flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                      isSelected
                        ? 'bg-purple-50 text-purple-900 font-semibold'
                        : 'text-slate-700 hover:bg-slate-50 hover:text-slate-900'
                    }`}
                  >
                    <span className="inline-flex items-center gap-1.5 min-w-0">
                      <span className="w-3.5 h-3.5 inline-flex items-center justify-center shrink-0">
                        {isSelected && <Check className="w-3.5 h-3.5 text-purple-600" />}
                      </span>
                      <span className="truncate">{opt.label}</span>
                    </span>
                    {opt.count !== undefined && (
                      <span
                        className={`font-mono text-[11px] tabular-nums rounded-full px-1.5 py-0.2 shrink-0 ${
                          isSelected
                            ? 'bg-purple-600 text-white font-semibold'
                            : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {opt.count}
                      </span>
                    )}
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
