export const UNASSIGNED_SALES_KEY = '__UNASSIGNED__';

export function normalizeSalesManagerKey(raw) {
  const cleaned = String(raw || '').trim().replace(/\s+/g, ' ');
  if (!cleaned || cleaned === '-' || cleaned === '—') {
    return UNASSIGNED_SALES_KEY;
  }
  return cleaned.toLocaleLowerCase('tr-TR');
}

function pickCanonicalLabel(variantCounts) {
  let best = '';
  let bestScore = -1;
  let bestIsMixed = false;
  for (const [label, count] of variantCounts.entries()) {
    const isMixed = label !== label.toLocaleUpperCase('tr-TR');
    if (
      (isMixed && !bestIsMixed) ||
      (isMixed === bestIsMixed && (count > bestScore || (count === bestScore && label.localeCompare(best, 'tr') < 0)))
    ) {
      best = label;
      bestScore = count;
      bestIsMixed = isMixed;
    }
  }
  return best;
}

/**
 * Build Turkish case-insensitive Sales Manager filter options with exact counts
 * from `universeRows` while keeping canonical names stable across `allRows`.
 */
export function buildSalesManagerOptions(universeRows, allRows = universeRows, unassignedLabel = 'Atanmamış', selectedKey = 'ALL') {
  const labelVariants = new Map();
  const counts = new Map();

  for (const row of allRows || []) {
    const key = normalizeSalesManagerKey(row?.sales_manager);
    if (key === UNASSIGNED_SALES_KEY) {
      if (!labelVariants.has(key)) labelVariants.set(key, new Map([[unassignedLabel, 1]]));
      continue;
    }
    const clean = String(row.sales_manager).trim().replace(/\s+/g, ' ');
    if (!labelVariants.has(key)) labelVariants.set(key, new Map());
    const map = labelVariants.get(key);
    map.set(clean, (map.get(clean) || 0) + 1);
  }

  for (const row of universeRows || []) {
    const key = normalizeSalesManagerKey(row?.sales_manager);
    counts.set(key, (counts.get(key) || 0) + 1);
    if (!labelVariants.has(key)) {
      const clean = key === UNASSIGNED_SALES_KEY ? unassignedLabel : String(row.sales_manager).trim().replace(/\s+/g, ' ');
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
