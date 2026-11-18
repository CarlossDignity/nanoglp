// Only a single unambiguous document/account match may preselect a director.
export function directorIdFromDocument(resolution) {
  if (!resolution || resolution.status !== 'MATCHED' || resolution.requires_selection || resolution.requires_handover) {
    return '';
  }
  const candidates = Array.isArray(resolution.candidates) ? resolution.candidates : [];
  if (candidates.length > 1) {
    const distinct = new Set(
      candidates.map((c) => (c.matched_sd_id ? `id:${c.matched_sd_id}` : `name:${String(c.document_sd_name || '').trim().toLowerCase()}`))
    );
    if (distinct.size > 1) return '';
  }
  return String(resolution.matched_sd_id || '');
}
