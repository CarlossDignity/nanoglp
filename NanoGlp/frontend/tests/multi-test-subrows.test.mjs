import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { act, create } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.multi-subrows-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'bundle.mjs');

const apiNames = [
  'getRawStudyOverview', 'getRawReviewQueue', 'getRawVerificationWorkspace', 'uploadRawScanBatch',
  'getRawScanBatchPdf', 'retryRawScanBatchOcr', 'getRawScanPageImage', 'submitRawFieldReview',
  'linkSharedRawSource', 'recordCustomerDraftApproval', 'approveFinalReportRawData', 'completeStudy',
  'downloadUnifiedDraftReportDocx', 'uploadStudyRawForm', 'getAcuteForm', 'saveAcuteDigital',
  'uploadAcuteSource', 'downloadAcuteSource', 'readAcutePage', 'getAcuteImage',
  'getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample',
  'assignSampleStudyCode', 'updateSampleRequestCode', 'deleteSample', 'bulkDeleteSamples', 'resetAllOperationalData',
  'sampleWorkflowAction', 'confirmRequestedTests', 'downloadSampleStudyPlan',
  'downloadSampleTrackingExcel', 'uploadSampleDocuments', 'uploadDraftSampleDocuments',
  'deleteDraftSampleDocument', 'discardDraftSampleDocuments', 'downloadTiisTestSource',
  'reviewTiisTestMark', 'getFm092', 'saveFm092Digital', 'readFm092', 'saveFm092', 'uploadFm092', 'getFm092Image',
  'getSampleSalesOps', 'submitSalesOpsStep', 'uploadSalesOpsFile',
  'getSalesOpsFile', 'generateSalesOpsAgreement', 'cancelSalesOps',
];

await build({
  stdin: {
    resolveDir: root,
    contents: `export { default as SampleTracking } from '../src/pages/SampleTracking.jsx';`,
  },
  outfile: entry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  jsx: 'automatic',
  jsxImportSource: 'tracking-i18n',
  plugins: [{
    name: 'subrows-boundaries',
    setup(b) {
      b.onResolve({ filter: /^\.\/(FormManualEntrySheet|SdReportWorkspace|CytotoxicityWorkspace|StudyApprovalsPanel|AnimalOrder|SalesOpsWorkflow|AcuteStudyForms)$/ }, (args) => ({ path: args.path, namespace: 'stub' }));
      b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({ contents: 'export default function Stub() { return null; }' }));
      b.onResolve({ filter: /^tracking-i18n\/jsx-runtime$/ }, () => ({
        path: join(root, '../src/i18n/jsx-runtime.js'),
        namespace: 'tracking-i18n',
      }));
      b.onLoad({ filter: /.*/, namespace: 'tracking-i18n' }, async ({ path }) => ({
        contents: await readFile(path, 'utf8'),
        resolveDir: dirname(path),
        loader: 'js',
      }));
      b.onResolve({ filter: /services\/api$|state\/AuthContext$|state\/PreferencesContext$|^react-router-dom$/ }, (args) => ({ path: args.path, namespace: 'fixture' }));
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => {
        if (path.endsWith('PreferencesContext')) {
          return { resolveDir: root, contents: `export const usePreferences = () => ({ t: (tr) => tr, tr: (s) => s, lang: 'tr' });` };
        }
        if (path.endsWith('AuthContext')) {
          return {
            resolveDir: root,
            contents: `export const getUserRoles = (u) => u?.roles || (u?.role ? [u.role] : []); export const useAuth = () => ({ user: { id: 1, username: 'yigit', role: 'SYSADMIN', roles: ['SYSADMIN'] }, allowedMenus: ['samples', 'planning'], isReadOnly: false });`,
          };
        }
        if (path === 'react-router-dom') {
          return {
            resolveDir: root,
            contents: `export const useLocation = () => ({ pathname: '/samples', search: '' }); export const useNavigate = () => () => {};`,
          };
        }
        const mocks = apiNames.map((n) => `export const ${n} = (...a) => globalThis.subrowsFixture.call('${n}', ...a);`).join('\n');
        return {
          resolveDir: root,
          contents: `${mocks}\nexport const extractError = (_, fb) => fb;\nexport const extractBlobError = async (_, fb) => fb;`,
        };
      });
    },
  }],
});

const { SampleTracking } = await import(pathToFileURL(entry));
const txt = (node) => {
  if (!node) return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  return (node.children || []).map(txt).join(' ');
};

test('Multi-test parent renders expandable child sub-rows with per-study code, SD, calendar, and direct drawer navigation', async () => {
  const child1 = {
    id: 201,
    parent_sample_id: 200,
    study_code: 'TEST-INTERNAL-01',
    official_study_code: null,
    study_code_pending: true,
    requested_test_label: 'İrritasyon Testi – Deri Maruziyeti · ISO 10993-23',
    template_resolution: { can_plan: false },
    status: 'EXPECTED',
    dates: {},
    workflow_progress: { done: 0, total: 11 },
    sample_status: 'Bekleniyor',
  };
  const child2 = {
    id: 202,
    parent_sample_id: 200,
    study_code: 'TEST-INTERNAL-02',
    official_study_code: 'GLP2026-095',
    study_code_pending: false,
    requested_test_label: 'Sensitizasyon Testi · ISO 10993-10',
    template_resolution: { can_plan: true },
    study_director_name: 'Ezgi Nur AKIN',
    status: 'PLANNED',
    dates: { start: '2026-12-21', end: '2027-01-18' },
    scheduled: true,
    workflow_progress: { done: 3, total: 11 },
    sample_status: 'Bekleniyor',
  };
  const parent = {
    id: 200,
    request_code: 'TLP2026-049',
    study_code: 'TLP2026-049',
    request_only: true,
    sponsor_name: 'Detro Healthcare',
    test_item_name: 'Detro Hydranid Solution',
    sales_manager: 'İlknur Toklu',
    status: 'PLANNED',
    dates: {},
    workflow_progress: { done: 0, total: 11 },
    test_records: [child1, child2],
    overdue_reasons: [],
  };
  const openedIds = [];
  globalThis.subrowsFixture = {
    call: async (name, ...args) => {
      if (name === 'getSamples') return { data: { items: [parent], permissions: { can_delete: true } } };
      if (name === 'getSample') {
        openedIds.push(args[0]);
        const target = [parent, child1, child2].find((x) => x.id === args[0]);
        return { data: { ...target, workflow: [], contacts: [], related: [] } };
      }
      if (name === 'getSampleDocuments') return { data: [] };
      if (name === 'getSampleSalesOps') return { data: null };
      return { data: {} };
    },
  };

  let tree;
  await act(async () => { tree = create(React.createElement(SampleTracking)); });
  try {
    // Expanded by default: both child sub-rows visible, never leaking TEST-INTERNAL
    const c1Row = tree.root.findByProps({ 'data-testid': 'child-sample-row-201' });
    const c2Row = tree.root.findByProps({ 'data-testid': 'child-sample-row-202' });
    assert.match(txt(c1Row), /Şablon hazır değil/);
    assert.match(txt(c2Row), /GLP2026-095/);
    assert.match(txt(c2Row), /Ezgi Nur AKIN/);
    assert.equal(txt(tree.root).includes('TEST-INTERNAL'), false);

    // Clicking child sub-row opens that child's drawer directly
    await act(async () => c2Row.props.onClick());
    assert.equal(openedIds.at(-1), 202);

    // Toggle collapses sub-rows cleanly
    const toggle = tree.root.findByProps({ 'data-testid': 'toggle-subrows-200' });
    await act(async () => toggle.props.onClick({ stopPropagation() {} }));
    assert.equal(tree.root.findAllByProps({ 'data-testid': 'child-sample-row-201' }).length, 0);
    assert.equal(tree.root.findAllByProps({ 'data-testid': 'child-sample-row-202' }).length, 0);
  } finally {
    await act(async () => tree.unmount());
  }
});
