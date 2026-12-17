import { buildPersonFilterOptions, normalizePersonKey } from './salesManagerFilter.js';

export const DATE_FILTER_MODES = [
  { key: 'opened', label: 'Açılış Tarihi', shortLabel: 'Açılış' },
  { key: 'arrival', label: 'Numune Geliş Tarihi', shortLabel: 'Geliş' },
  { key: 'experiment_start', label: 'Deney Başlangıcı', shortLabel: 'Deney' },
];

export function normalizeSearchText(raw) {
  return String(raw || '')
    .replace(/[İIı]/g, 'i')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim();
}

export function normalizeSponsorKey(raw) {
  return normalizePersonKey(raw);
}

export function getSampleSponsorName(sample) {
  const clean = (raw) => {
    const s = String(raw || '').trim();
    return s && s !== '-' && s !== '—' ? s : '';
  };
  return clean(sample?.sponsor_name) || clean(sample?.billing_company);
}

export function buildSponsorOptions(
  universeRows,
  allRows = universeRows,
  unassignedLabel = 'Belirtilmemiş',
  selectedKey = 'ALL',
) {
  return buildPersonFilterOptions(
    universeRows,
    allRows,
    (row) => getSampleSponsorName(row),
    unassignedLabel,
    selectedKey,
  );
}

function toIsoDate(raw) {
  if (!raw) return null;
  const s = String(raw).trim();
  const m = s.match(/^(\d{4}-\d{2}-\d{2})/);
  return m ? m[1] : null;
}

export function getSampleDatesForMode(sample, mode = 'opened') {
  if (!sample) return [];
  if (mode === 'arrival') {
    const dt = toIsoDate(
      sample.istanbul_arrival_date || sample.lab_arrival_date || sample.expected_arrival_date,
    );
    return dt ? [dt] : [];
  }
  if (mode === 'experiment_start') {
    const own = toIsoDate(sample.dates?.experiment_start || sample.dates?.start);
    const childDates = Array.isArray(sample.test_records)
      ? sample.test_records
          .map((ch) => toIsoDate(ch?.dates?.experiment_start || ch?.dates?.start))
          .filter(Boolean)
      : [];
    const combined = own ? [own, ...childDates] : childDates;
    return [...new Set(combined)].sort();
  }
  const opened = toIsoDate(sample.created_on);
  return opened ? [opened] : [];
}

export function matchesDateRange(sample, mode = 'opened', fromIso = '', toIso = '') {
  const from = toIsoDate(fromIso);
  const to = toIsoDate(toIso);
  if (!from && !to) return true;
  const candidates = getSampleDatesForMode(sample, mode);
  if (!candidates.length) return false;
  return candidates.some((dt) => {
    if (from && dt < from) return false;
    if (to && dt > to) return false;
    return true;
  });
}

export function matchesQuoteFilter(sample, quoteFilter) {
  if (!quoteFilter) return true;
  if (quoteFilter.quoteId != null) {
    return sample?.quote_id != null && Number(sample.quote_id) === Number(quoteFilter.quoteId);
  }
  if (quoteFilter.quoteNo) {
    const target = normalizeSearchText(quoteFilter.quoteNo);
    const cur = normalizeSearchText(sample?.quote_summary?.quote_no || sample?.quote_no || '');
    return Boolean(target && cur && target === cur);
  }
  return false;
}

export function formatQuotePillLabel(sample) {
  const qs = sample?.quote_summary;
  const count = Number(qs?.sample_count || 0);
  const quoteNo = String(qs?.quote_no || sample?.quote_no || '').trim();
  const base = quoteNo || (count > 1 && sample?.quote_id ? `Teklif #${sample.quote_id}` : '');
  if (!base) return null;
  if (count > 1) {
    const pos = qs?.sample_position || sample?.quote_sample_index || 1;
    return `${base} · Numune ${pos}/${count}`;
  }
  return base;
}

export function compareSamplesByQuoteGroup(a, b) {
  const aKey = a?.quote_id != null
    ? `0:${String(a.quote_summary?.quote_no || a.quote_no || '').trim().toLowerCase()}:${String(a.quote_id).padStart(10, '0')}`
    : (String(a?.quote_no || '').trim()
      ? `1:${String(a.quote_no).trim().toLowerCase()}`
      : '2:');
  const bKey = b?.quote_id != null
    ? `0:${String(b.quote_summary?.quote_no || b.quote_no || '').trim().toLowerCase()}:${String(b.quote_id).padStart(10, '0')}`
    : (String(b?.quote_no || '').trim()
      ? `1:${String(b.quote_no).trim().toLowerCase()}`
      : '2:');

  // Multi-sample quotes first so grouped offers immediately stand out
  const aMulti = (a?.quote_summary?.sample_count || 0) > 1 ? 0 : 1;
  const bMulti = (b?.quote_summary?.sample_count || 0) > 1 ? 0 : 1;
  if (aMulti !== bMulti) return aMulti - bMulti;

  if (aKey !== bKey) return aKey.localeCompare(bKey, 'tr');

  const aIdx = a?.quote_summary?.sample_position ?? a?.quote_sample_index ?? 999999;
  const bIdx = b?.quote_summary?.sample_position ?? b?.quote_sample_index ?? 999999;
  if (aIdx !== bIdx) return aIdx - bIdx;
  return (a?.id || 0) - (b?.id || 0);
}
