// Only an actual document/account match may preselect a director.
export function directorIdFromDocument(resolution) {
  return resolution?.status === 'MATCHED' ? String(resolution.matched_sd_id || '') : '';
}
