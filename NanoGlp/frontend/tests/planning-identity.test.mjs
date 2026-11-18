import assert from 'node:assert/strict';
import { test } from 'node:test';
import { directorIdFromDocument } from '../src/utils/planningIdentity.js';

test('no document match never selects the first active director', () => {
  assert.equal(directorIdFromDocument(null), '');
  assert.equal(directorIdFromDocument({status: 'DEFAULT_ASSIGNED', suggested_sd_id: 1,
    active_sds: [{id: 1, full_name: 'First director'}]}), '');
});
test('historical name with handover suggestion stays unselected', () => {
  assert.equal(directorIdFromDocument({status: 'HANDOVER_REQUIRED', requires_handover: true,
    document_sd_name: 'Former director', suggested_sd_id: 2}), '');
});
test('matched director uses the match rather than a suggested person', () => {
  assert.equal(directorIdFromDocument({status: 'MATCHED', matched_sd_id: 7, suggested_sd_id: 2}), '7');
});
test('a match without an account id remains unresolved', () => {
  assert.equal(directorIdFromDocument({status: 'MATCHED', suggested_sd_id: 2}), '');
});
test('a matched id without confirmed match status remains unresolved', () => {
  assert.equal(directorIdFromDocument({status: 'UNKNOWN', matched_sd_id: 7}), '');
});
test('multiple director candidates from two assignment letters stay unselected', () => {
  assert.equal(directorIdFromDocument({
    status: 'MULTIPLE_CANDIDATES',
    requires_handover: true,
    requires_selection: true,
    matched_sd_id: null,
    candidates: [
      {document_sd_name: 'Ezgi Nur AKIN', source_filename: 'Atama_1.pdf', matched_sd_id: 2},
      {document_sd_name: 'Burcu DİGER KULAK', source_filename: 'Atama_2.pdf', matched_sd_id: 4},
    ],
  }), '');
  assert.equal(directorIdFromDocument({
    status: 'MATCHED',
    matched_sd_id: 2,
    candidates: [
      {document_sd_name: 'Ezgi Nur AKIN', source_filename: 'Atama_1.pdf', matched_sd_id: 2},
      {document_sd_name: 'Yiğit BABAOĞLU', source_filename: 'Atama_2.pdf', matched_sd_id: null},
    ],
  }), '');
});
