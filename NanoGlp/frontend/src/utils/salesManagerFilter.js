export const UNASSIGNED_SALES_KEY = '__UNASSIGNED__';

export function normalizePersonKey(raw) {
  const cleaned = String(raw || '').trim().replace(/\s+/g, ' ');
  if (!cleaned || cleaned === '-' || cleaned === '—') {
    return UNASSIGNED_SALES_KEY;
  }
  return cleaned
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[İIı]/g, 'i')
    .toLowerCase();
}

export function normalizeSalesManagerKey(raw) {
  return normalizePersonKey(raw);
}

function pickCanonicalLabel(variantCounts) {
  let best = '';
  let bestScore = -1;
  let bestIsMixed = false;
  let bestHasTr = false;
  for (const [label, count] of variantCounts.entries()) {
    const isMixed = label !== label.toLocaleUpperCase('tr-TR');
    const hasTr = /[ÇĞİÖŞÜçğıöşü]/.test(label);
    if (
      (isMixed && !bestIsMixed) ||
      (isMixed === bestIsMixed && count > bestScore) ||
      (isMixed === bestIsMixed && count === bestScore && hasTr && !bestHasTr) ||
      (isMixed === bestIsMixed && count === bestScore && hasTr === bestHasTr && label.localeCompare(best, 'tr') < 0)
    ) {
      best = label;
      bestScore = count;
      bestIsMixed = isMixed;
      bestHasTr = hasTr;
    }
  }
  return best;
}

export function buildPersonFilterOptions(
  universeRows,
  allRows,
  getField,
  unassignedLabel = 'Atanmamış',
  selectedKey = 'ALL',
) {
  const labelVariants = new Map();
  const counts = new Map();

  for (const row of allRows || []) {
    const rawVal = getField(row);
    const key = normalizePersonKey(rawVal);
    if (key === UNASSIGNED_SALES_KEY) {
      if (!labelVariants.has(key)) labelVariants.set(key, new Map([[unassignedLabel, 1]]));
      continue;
    }
    const clean = String(rawVal).trim().replace(/\s+/g, ' ');
    if (!labelVariants.has(key)) labelVariants.set(key, new Map());
    const map = labelVariants.get(key);
    map.set(clean, (map.get(clean) || 0) + 1);
  }

  for (const row of universeRows || []) {
    const rawVal = getField(row);
    const key = normalizePersonKey(rawVal);
    counts.set(key, (counts.get(key) || 0) + 1);
    if (!labelVariants.has(key)) {
      const clean = key === UNASSIGNED_SALES_KEY ? unassignedLabel : String(rawVal).trim().replace(/\s+/g, ' ');
      labelVariants.set(key, new Map([[clean, 1]]));
    }
  }

  const named = [];
  let unassigned = null;

  for (const [key, variants] of labelVariants.entries()) {
    const count = counts.get(key) || 0;
    if (count === 0 && key !== selectedKey) continue;
    if (key === UNASSIGNED_SALES_KEY) {
      unassigned = { key, label: unassignedLabel, count };
    } else {
      named.push({ key, label: pickCanonicalLabel(variants), count });
    }
  }

  named.sort((a, b) => a.label.localeCompare(b.label, 'tr'));
  if (unassigned) named.push(unassigned);
  return named;
}

/**
 * Build Turkish case-insensitive Sales Manager filter options with exact counts
 * from `universeRows` while keeping canonical names stable across `allRows`.
 */
export function buildSalesManagerOptions(universeRows, allRows = universeRows, unassignedLabel = 'Atanmamış', selectedKey = 'ALL') {
  return buildPersonFilterOptions(universeRows, allRows, (row) => row?.sales_manager, unassignedLabel, selectedKey);
}

/**
 * Build Turkish case-insensitive Study Director filter options with exact counts
 * (merging variants like "Burcu DİGER KULAKSIZ" and "Burcu DIGER KULAKSIZ").
 */
export function buildStudyDirectorOptions(universeRows, allRows = universeRows, unassignedLabel = 'Atanmamış', selectedKey = 'ALL') {
  return buildPersonFilterOptions(universeRows, allRows, (row) => row?.study_director_name, unassignedLabel, selectedKey);
}
