import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.raw-review-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'review.mjs');
const apiNames = [
  'getRawStudyOverview', 'getRawReviewQueue', 'getRawVerificationWorkspace',
  'uploadRawScanBatch', 'getRawScanBatchPdf', 'retryRawScanBatchOcr', 'getRawScanPageImage',
  'submitRawFieldReview', 'linkSharedRawSource', 'recordCustomerDraftApproval',
  'approveFinalReportRawData', 'completeStudy', 'downloadUnifiedDraftReportDocx',
  'uploadStudyRawForm',
];
await build({
  entryPoints: [join(root, '../src/components/StudyRawDataModal.jsx')],
  outfile: entry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  plugins: [{
    name: 'raw-review-boundaries',
    setup(builder) {
      builder.onResolve({
        filter: /services\/api$|state\/(AuthContext|PreferencesContext)$|^\.\/(AcuteStudyForms|SensitizationSourceCheck|FormManualEntrySheet|SdReportWorkspace|CytotoxicityWorkspace|StudyApprovalsPanel)$/,
      }, args => ({ path: args.path, namespace: 'raw-review' }));
      builder.onLoad({ filter: /.*/, namespace: 'raw-review' }, ({ path }) => {
        if (path.endsWith('PreferencesContext')) return {contents: 'export const usePreferences = () => ({ t: tr => tr });'};
        if (path.endsWith('AuthContext')) {
          return { contents: 'export const useAuth = () => ({ user: { role: "STUDY_DIRECTOR" }, roles: ["STUDY_DIRECTOR"], hasRole: (...roles) => roles.includes("STUDY_DIRECTOR") });' };
        }
        if (!path.endsWith('/api')) {
          return { contents: 'export default function UnusedView() { return null; }' };
        }
        const exports = apiNames.map(name => (
          `export const ${name} = (...args) => globalThis.rawReviewRequest('${name}', args);`
        ));
        exports.push('export const extractError = (_, fallback) => fallback; export const extractBlobError = extractError;');
        return { contents: exports.join('\n') };
      });
    },
  }],
});
const { default: ReviewModal } = await import(pathToFileURL(entry));
const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');
const button = (view, label) => view.root.findAllByType('button').find(node => text(node).trim() === label);
const reasonFields = view => view.root.findAllByType('input').filter(node => node.props.type === 'text');
const click = (view, label) => act(async () => button(view, label).props.onClick());
const submit = view => act(async () => {
  view.root.findByType('form').props.onSubmit({ preventDefault() {} });
});

async function openReview(t, status) {
  const row = {
    row_key: 'ANIMAL-01', row_label: 'Hayvan 01',
    form_code: 'FM084', form_title: 'FM.084',
    page_key: 'FM084-P1', page_label: 'Aklimatizasyon Tartımı',
    field_key: 'weight_g', field_label: 'Vücut Ağırlığı', unit: 'g',
    comparison_status: status, can_verify: true,
    manual_entry: { current_version_id: 31, value: '1232' },
    ocr_reading: { scan_page_id: 44, scan_batch_id: 21, pdf_page_number: 1, ocr_value: status === 'MATCHED' ? '1232' : '1233' },
  };
  const previousWindow = globalThis.window;
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
  const saved = [];
  globalThis.rawReviewRequest = async (name, args) => {
    if (name === 'getRawStudyOverview') return { data: { forms: [] } };
    if (name === 'getRawReviewQueue') return { data: { items: saved.length ? [] : [row] } };
    if (name === 'getRawScanPageImage') return { data: new Uint8Array() };
    if (name === 'submitRawFieldReview') {
      saved.push(args[1]);
      return { data: { verification_id: 1 } };
    }
    throw Error(`Unexpected request: ${name}`);
  };
  let view;
  t.after(async () => {
    await act(async () => { view?.unmount(); });
    globalThis.window = previousWindow;
    delete globalThis.rawReviewRequest;
  });
  await act(async () => {
    view = create(React.createElement(ReviewModal, {
      study: { id: 4, study_code: 'TEST-004', title: 'FM.084 test' },
      initialView: 'inceleme',
      onClose() {},
    }));
  });
  return { view, saved };
}

test('a match can be verified with one click and sends both source versions', async t => {
  const { view, saved } = await openReview(t, 'MATCHED');
  assert.equal(reasonFields(view).length, 0);
  await click(view, 'Doğrula');
  assert.equal(saved.length, 1);
  assert.equal(saved[0].decision, 'VERIFY');
  assert.equal(saved[0].reason, '');
  assert.equal(saved[0].expected_manual_version_id, 31);
  assert.equal(saved[0].expected_scan_page_id, 44);
});

test('a mismatch and a rescan both ask for a reason before submitting', async t => {
  const { view, saved } = await openReview(t, 'MISMATCHED');
  await click(view, 'Yeni Tarama İste');
  assert.equal(reasonFields(view).length, 1);
  await submit(view);
  assert.equal(saved.length, 0);
  await click(view, 'Vazgeç');
  await click(view, 'Doğrula');
  await submit(view);
  assert.equal(saved.length, 0);
  await act(async () => reasonFields(view)[0].props.onChange({ target: { value: 'OCR değeri hatalı okudu.' } }));
  await submit(view);
  assert.equal(saved.length, 1);
  assert.equal(saved[0].decision, 'VERIFY');
  assert.equal(saved[0].reason, 'OCR değeri hatalı okudu.');
});
