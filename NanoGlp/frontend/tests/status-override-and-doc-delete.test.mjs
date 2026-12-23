import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.status-override-doc-del-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'bundle.mjs');

const apiNames = [
  'getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample',
  'assignSampleStudyCode', 'updateSampleRequestCode', 'deleteSample', 'bulkDeleteSamples',
  'overrideSampleStatus', 'bulkUpdateSampleStatus', 'overrideSampleReceiptStatus', 'bulkUpdateSampleReceiptStatus', 'deleteSampleDocument',
  'resetAllOperationalData', 'sampleWorkflowAction', 'confirmRequestedTests', 'downloadSampleStudyPlan',
  'downloadSampleTrackingExcel', 'uploadSampleDocuments', 'uploadDraftSampleDocuments',
  'deleteDraftSampleDocument', 'discardDraftSampleDocuments', 'downloadTiisTestSource',
  'reviewTiisTestMark', 'getSampleSalesOps', 'submitSalesOpsStep', 'uploadSalesOpsFile',
  'getSalesOpsFile', 'deleteSalesOpsFile', 'getShipmentCustomerDocument', 'generateSalesOpsAgreement',
  'cancelSalesOps', 'getSampleLabOps', 'submitSampleLabOpsStep', 'uploadSampleLabOpsFile',
  'getLabOpsFile', 'deleteLabOpsFile', 'approveStudyPlan', 'requestScheduleRevision',
  'createSampleUnderQuote', 'createSiblingSampleFromSample', 'updateQuote', 'withdrawSampleTest', 'addSampleTest',
];

await build({
  stdin: {
    resolveDir: root,
    contents: `export { default as SampleTracking } from '../src/pages/SampleTracking.jsx';
      export { default as SalesOpsWorkflow } from '../src/components/SalesOpsWorkflow.jsx';
      export { default as LabOpsWorkflow } from '../src/components/LabOpsWorkflow.jsx';`,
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
    name: 'status-doc-del-boundaries',
    setup(b) {
      b.onResolve({ filter: /^\.\/(FormManualEntrySheet|SdReportWorkspace|CytotoxicityWorkspace|StudyApprovalsPanel|AnimalOrder|AcuteStudyForms)$/ }, (args) => ({ path: args.path, namespace: 'stub' }));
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
            contents: `export const getUserRoles = (u) => u?.roles || (u?.role ? [u.role] : []);
              export const useAuth = () => globalThis.sdFixture.auth;`,
          };
        }
        if (path === 'react-router-dom') {
          return {
            resolveDir: root,
            contents: `export const useLocation = () => ({ pathname: '/samples', search: '' }); export const useNavigate = () => () => {};`,
          };
        }
        const mocks = apiNames.map((n) => `export const ${n} = (...a) => globalThis.sdFixture.call('${n}', ...a);`).join('\n');
        return {
          resolveDir: root,
          contents: `${mocks}\nexport const extractError = (_, fb) => fb;\nexport const extractBlobError = async (_, fb) => fb;`,
        };
      });
    },
  }],
});

const { SampleTracking, SalesOpsWorkflow, LabOpsWorkflow } = await import(pathToFileURL(entry));
const txt = (node) => (!node ? '' : (typeof node === 'string' || typeof node === 'number') ? String(node) : (node.children || []).map(txt).join(' '));

test('SampleTracking renders Rapor aşamasında tab + Tamamlandı label (no Biten) and SYSADMIN bulk & single status override', async () => {
  const calls = [];
  let items = [
    { id: 1, glp_type: 'NON-GLP', study_code: 'NGLP-01', request_code: 'NGLP-01', status: 'EXPECTED', status_label: 'Beklenen', dates: {}, report_status: {}, workflow_progress: { done: 0, total: 11 } },
    { id: 2, glp_type: 'GLP', study_code: 'GLP-02', request_code: 'GLP-02', status: 'REPORTING', status_label: 'Rapor aşamasında', ongoing_phase: 'CUSTOMER_REVIEW', ongoing_phase_label: 'Müşteri incelemesinde', dates: {}, report_status: {}, workflow_progress: { done: 8, total: 11 } },
    { id: 3, glp_type: 'GLP', study_code: 'GLP-03', request_code: 'GLP-03', status: 'COMPLETED', status_label: 'Tamamlandı', dates: {}, report_status: {}, workflow_progress: { done: 11, total: 11 } },
  ];

  globalThis.sdFixture = {
    auth: { user: { id: 1, username: 'admin', role: 'SYSADMIN', roles: ['SYSADMIN'] }, allowedMenus: ['samples'], isReadOnly: false },
    call: async (name, ...args) => {
      calls.push([name, ...args]);
      if (name === 'getSamples') {
        return { data: { items, summary: { expected: 1, planned: 0, ongoing: 0, reporting: 1, completed: 1, cancelled: 0, overdue: 0 }, permissions: { can_delete: true, can_override_status: true, can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      }
      if (name === 'getSample') return { data: items.find((x) => x.id === args[0]) };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'bulkUpdateSampleStatus') {
        items = items.map((x) => (args[0].includes(x.id) ? { ...x, status: args[1], status_label: 'Tamamlandı' } : x));
        return { data: { updated_count: args[0].length, target_status: args[1] } };
      }
      if (name === 'overrideSampleStatus') {
        items = items.map((x) => (x.id === args[0] ? { ...x, status: args[1], status_label: 'Tamamlandı' } : x));
        return { data: items.find((x) => x.id === args[0]) };
      }
      if (name === 'bulkUpdateSampleReceiptStatus') {
        items = items.map((x) => (args[0].includes(x.id) ? { ...x, sample_status: args[1] } : x));
        return { data: { updated_count: args[0].length, target_sample_status: args[1] } };
      }
      if (name === 'overrideSampleReceiptStatus') {
        items = items.map((x) => (x.id === args[0] ? { ...x, sample_status: args[1] } : x));
        return { data: items.find((x) => x.id === args[0]) };
      }
      return { data: {} };
    },
  };

  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const full = txt(view.root);
    assert.match(full, /Rapor aşamasında/);
    assert.match(full, /Tamamlandı/);
    assert.doesNotMatch(full, /\bBiten\b/);

    // Select row 1 -> bulk bar appears with status select + sample_status select & apply buttons
    await act(async () => { view.root.findByProps({ 'data-testid': 'select-sample-checkbox-1' }).props.onChange(); });
    const bulkSel = view.root.findByProps({ 'data-testid': 'bulk-status-select' });
    assert.equal(bulkSel.props.value, 'COMPLETED');
    await act(async () => { await view.root.findByProps({ 'data-testid': 'bulk-status-apply-btn' }).props.onClick(); });
    const bulkCall = calls.find(([n]) => n === 'bulkUpdateSampleStatus');
    assert.ok(bulkCall, 'bulkUpdateSampleStatus must be dispatched');
    assert.deepEqual(bulkCall[1], [1]);
    assert.equal(bulkCall[2], 'COMPLETED');

    // Re-select row 1 -> bulk sample_status select defaults to 'Kabul edildi' and dispatches bulkUpdateSampleReceiptStatus
    await act(async () => { view.root.findByProps({ 'data-testid': 'select-sample-checkbox-1' }).props.onChange(); });
    const bulkSampleSel = view.root.findByProps({ 'data-testid': 'bulk-sample-status-select' });
    assert.equal(bulkSampleSel.props.value, 'Kabul edildi');
    await act(async () => { await view.root.findByProps({ 'data-testid': 'bulk-sample-status-apply-btn' }).props.onClick(); });
    const bulkSampleCall = calls.find(([n]) => n === 'bulkUpdateSampleReceiptStatus');
    assert.ok(bulkSampleCall, 'bulkUpdateSampleReceiptStatus must be dispatched');
    assert.deepEqual(bulkSampleCall[1], [1]);
    assert.equal(bulkSampleCall[2], 'Kabul edildi');

    // Open row 2 drawer -> single status & sample_status selects visible for SYSADMIN
    await act(async () => { await view.root.findByProps({ 'data-testid': 'sample-row-2' }).props.onClick(); });
    const singleSel = view.root.findByProps({ 'data-testid': 'drawer-manual-status-select' });
    assert.equal(singleSel.props.value, 'REPORTING');
    await act(async () => { await singleSel.props.onChange({ target: { value: 'COMPLETED' } }); });
    const singleCall = calls.find(([n]) => n === 'overrideSampleStatus');
    assert.ok(singleCall, 'overrideSampleStatus must be dispatched');
    assert.equal(singleCall[1], 2);
    assert.equal(singleCall[2], 'COMPLETED');

    const singleSampleSel = view.root.findByProps({ 'data-testid': 'drawer-manual-sample-status-select' });
    assert.equal(singleSampleSel.props.value, 'Bekleniyor');
    await act(async () => { await singleSampleSel.props.onChange({ target: { value: 'Kabul edildi' } }); });
    const singleSampleCall = calls.find(([n]) => n === 'overrideSampleReceiptStatus');
    assert.ok(singleSampleCall, 'overrideSampleReceiptStatus must be dispatched');
    assert.equal(singleSampleCall[1], 2);
    assert.equal(singleSampleCall[2], 'Kabul edildi');
  } finally {
    view.unmount();
  }
});

test('SalesOpsWorkflow and LabOpsWorkflow render Sil buttons per active-owner / SYSADMIN RBAC and call delete APIs', async () => {
  const calls = [];
  const salesState = {
    revision: 4,
    current_step: '02',
    completed_steps: 1,
    total_steps: 10,
    cancelled: null,
    permissions: { is_sysadmin: false, step_01: true, step_02: true },
    files: {
      quote_pdf: { filename: 'Teklif.pdf' },
      signed_agreement: { filename: 'Imzali.pdf' },
    },
    ocr_documents: [{ id: 77, filename: 'Yanlis_TIIS.pdf', category_label: 'TIIS' }],
    sample_snapshot: { id: 10, glp_type: 'GLP' },
    steps: [
      { key: '01', no: '01', title: 'Teklif', done: true, locked: false, status: 'done', can_act: false, data: { done: true } },
      { key: '02', no: '02', title: 'TIIS', done: false, locked: false, status: 'active', can_act: true, data: {} },
    ],
  };
  const labState = {
    revision: 2,
    rev02_enforced: true,
    cancelled: false,
    permissions: { is_sysadmin: true, can_ethics_approval: true },
    steps: [
      { key: '12', no: '12', title: 'Etik Kurul', state: 'active', done: true, locked: false, can_act: false, data: { file: { filename: 'Yanlis_Etik.pdf' } } },
    ],
  };

  globalThis.sdFixture = {
    auth: { user: { id: 2, role: 'SALES', roles: ['SALES'] }, allowedMenus: ['samples'], isReadOnly: false },
    call: async (name, ...args) => {
      calls.push([name, ...args]);
      if (name === 'getSampleSalesOps') return { data: salesState };
      if (name === 'getSampleLabOps') return { data: labState };
      if (name === 'deleteSampleDocument') return { data: { status: 'success' } };
      if (name === 'deleteLabOpsFile') return { data: { ...labState, steps: [{ ...labState.steps[0], done: false, data: { file: null } }] } };
      return { data: {} };
    },
  };

  let vSales;
  let salesOpsGets = 0;
  const origCall = globalThis.sdFixture.call;
  globalThis.sdFixture.call = async (name, ...args) => {
    if (name === 'getSampleSalesOps') {
      salesOpsGets += 1;
      return {
        data: {
          ...salesState,
          ocr_documents: salesOpsGets > 1 ? [] : salesState.ocr_documents,
        },
      };
    }
    return origCall(name, ...args);
  };
  await act(async () => {
    vSales = create(React.createElement(SalesOpsWorkflow, { sample: { id: 10 }, t: (s) => s }));
  });
  try {
    // Non-SYSADMIN cannot delete quote_pdf on COMPLETED step 01, CAN delete TIIS doc on ACTIVE step 02
    assert.equal(vSales.root.findAllByProps({ 'data-testid': 'sales-ops-delete-quote_pdf' }).length, 0);
    const delOcrBtn = vSales.root.findByProps({ 'data-testid': 'sales-ops-delete-ocr-doc-77' });
    await act(async () => { await delOcrBtn.props.onClick(); });
    assert.ok(calls.some(([n, sid, did]) => n === 'deleteSampleDocument' && sid === 10 && did === 77));
    // C1 regression: Step 02 doc deletion MUST immediately reload SalesOps state and clear deleted doc from UI
    assert.equal(salesOpsGets, 2, 'Step 02 doc deletion must re-fetch getSampleSalesOps');
    assert.equal(vSales.root.findAllByProps({ 'data-testid': 'sales-ops-delete-ocr-doc-77' }).length, 0);
  } finally {
    vSales.unmount();
  }

  let vLab;
  await act(async () => {
    vLab = create(React.createElement(LabOpsWorkflow, { sample: { id: 10 }, t: (s) => s }));
  });
  try {
    // SYSADMIN CAN delete ethics_approval_doc even on COMPLETED step 12
    const delLabBtn = vLab.root.findByProps({ 'data-testid': 'lab-ops-delete-ethics_approval_doc' });
    await act(async () => { await delLabBtn.props.onClick(); });
    assert.ok(calls.some(([n, sid, stepK, kind, rev]) => n === 'deleteLabOpsFile' && sid === 10 && stepK === '12' && kind === 'ethics_approval_doc' && rev === 2));
  } finally {
    vLab.unmount();
  }
});

test('Review regressions: legacy shipment_photo Sil button, child REPORTING phase badge, and Planning.jsx excludes REPORTING', async () => {
  const planningSrc = await readFile(join(root, '../src/pages/Planning.jsx'), 'utf8');
  assert.match(planningSrc, /!\['ONGOING', 'REPORTING'\]\.includes\(sample\.status\)/);
  const trackingSrc = await readFile(join(root, '../src/pages/SampleTracking.jsx'), 'utf8');
  assert.match(trackingSrc, /\(child\.status === 'ONGOING' \|\| child\.status === 'REPORTING'\) && child\.ongoing_phase/);
  const salesSrc = await readFile(join(root, '../src/components/SalesOpsWorkflow.jsx'), 'utf8');
  assert.match(salesSrc, /handleDeleteSlotFile\('09', 'shipment_photo'/);
});
