import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.sales-ops-rev01-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'sales-ops.mjs');

const apiNames = [
  'getRawStudyOverview', 'getRawReviewQueue', 'getRawVerificationWorkspace', 'uploadRawScanBatch',
  'getRawScanBatchPdf', 'retryRawScanBatchOcr', 'getRawScanPageImage', 'submitRawFieldReview',
  'linkSharedRawSource', 'recordCustomerDraftApproval', 'approveFinalReportRawData', 'completeStudy',
  'downloadUnifiedDraftReportDocx', 'uploadStudyRawForm', 'getAcuteForm', 'saveAcuteDigital',
  'uploadAcuteSource', 'downloadAcuteSource', 'readAcutePage', 'getAcuteImage',
  'getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample',
  'assignSampleStudyCode', 'updateSampleRequestCode', 'deleteSample', 'resetAllOperationalData',
  'sampleWorkflowAction', 'confirmRequestedTests', 'downloadSampleStudyPlan',
  'downloadSampleTrackingExcel', 'uploadSampleDocuments', 'uploadDraftSampleDocuments',
  'deleteDraftSampleDocument', 'discardDraftSampleDocuments', 'downloadTiisTestSource',
  'reviewTiisTestMark', 'getFm092', 'saveFm092Digital', 'readFm092', 'saveFm092', 'uploadFm092', 'getFm092Image',
  'getSampleSalesOps', 'submitSalesOpsStep', 'uploadSalesOpsFile',
  'getSalesOpsFile', 'getShipmentCustomerDocument', 'generateSalesOpsAgreement', 'cancelSalesOps',
  'getSampleLabOps', 'submitSampleLabOpsStep', 'uploadSampleLabOpsFile', 'getLabOpsFile',
  'approveStudyPlan', 'requestScheduleRevision',
];

await build({
  stdin: {
    contents: `export { default as SampleTracking } from '../src/pages/SampleTracking.jsx';
      export { default as SalesOpsWorkflow } from '../src/components/SalesOpsWorkflow.jsx';`,
    resolveDir: root,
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
    name: 'sales-ops-boundaries',
    setup(b) {
      b.onResolve({ filter: /^\.\/(FormManualEntrySheet|SdReportWorkspace|CytotoxicityWorkspace|StudyApprovalsPanel)$/ }, (args) => ({ path: args.path, namespace: 'unused' }));
      b.onLoad({ filter: /.*/, namespace: 'unused' }, () => ({ contents: 'export default function Stub() { return null; }' }));
      b.onResolve({ filter: /^tracking-i18n\/jsx-runtime$/ }, () => ({
        path: join(root, '../src/i18n/jsx-runtime.js'),
        namespace: 'tracking-i18n',
      }));
      b.onLoad({ filter: /.*/, namespace: 'tracking-i18n' }, async ({ path }) => ({
        contents: await readFile(path, 'utf8'),
        resolveDir: dirname(path),
        loader: 'js',
      }));
      b.onResolve({ filter: /services\/api$|state\/AuthContext$|^react-router-dom$/ }, (args) => ({ path: args.path, namespace: 'fixture' }));
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({
        contents: path.endsWith('AuthContext')
          ? 'export const getUserRoles = user => user?.roles || (user?.role ? [user.role] : []); export const useAuth = () => globalThis.rev01Fixture.auth;'
          : path === 'react-router-dom'
            ? 'export const useLocation = () => ({}); export const useNavigate = () => () => {};'
            : apiNames.map((name) => `export const ${name} = (...args) => globalThis.rev01Fixture.request('${name}', args);`).join('\n')
              + '\nexport const extractError = (_, fallback) => fallback; export const extractBlobError = extractError;',
      }));
    },
  }],
});

const { SampleTracking } = await import(pathToFileURL(entry));
const text = (node) => node.children.map((c) => (typeof c === 'string' ? c : text(c))).join('');

function makeRev01State({ currentStep = '02', canAct02 = true, canAct03 = false, invoiceReminder = null } = {}) {
  const stepOrder = ['01', '02', '03', '04', '05', '06', '07', '08', '09', '10'];
  const idx = stepOrder.indexOf(currentStep);
  return {
    revision: 3,
    workflow_mode: 'rev01',
    overall_status: `STEP_${currentStep}`,
    current_step: currentStep,
    completed_steps: idx,
    total_steps: 10,
    cancelled: null,
    can_early_cancel: canAct02,
    permissions: {
      sales: canAct02,
      tby: canAct03,
      sales_support: false,
      lab_manager: false,
      receiving: false,
      admin: false,
    },
    files: { quote_pdf: { filename: 'Teklif.pdf', uploaded_at: '2026-12-10' } },
    ocr_documents: [],
    sample_snapshot: {
      glp_type: 'GLP',
      sponsor_name: 'MedTek',
      billing_company: 'MedTek Finans',
      requested_analysis: 'Akut Sistemik Toksisite',
      test_item_name: 'Steril Kateter',
      quote_no: 'T26-100',
    },
    steps: stepOrder.map((key, i) => ({
      key,
      no: key,
      role_label: key === '03' ? 'GLP Test Birim Yöneticisi' : 'Satış Sorumlusu',
      title: `Adım ${key}`,
      desc: `Açıklama ${key}`,
      done: i < idx,
      locked: i > idx,
      lock_reason: i > idx ? `Önce ${stepOrder[i - 1]}. adım tamamlanmalıdır.` : null,
      status: i < idx ? 'done' : i === idx ? 'active' : 'locked',
      can_act: (key === '02' && canAct02) || (key === '03' && canAct03),
      data: key === '01'
        ? { done: true }
        : key === '10' && invoiceReminder
        ? {
            invoice_reminder_due: true,
            days_until_analysis_end: invoiceReminder.days_remaining,
            analysis_end_date: invoiceReminder.analysis_end_date,
          }
        : {},
    })),
  };
}

test('right drawer orders Rev.01 workflow primary, legacy lab sections collapsible, and TLP/GLP code editors at the very bottom', async () => {
  const sample = {
    id: 77,
    study_code: 'TLP2026-077',
    request_code: 'TLP2026-077',
    study_code_pending: true,
    glp_type: 'GLP',
    status: 'EXPECTED',
    sponsor_name: 'MedTek',
    test_item_name: 'Steril Kateter',
    requested_analysis: 'Akut Sistemik Toksisite',
    dates: {},
    progress: 0,
    workflow: [],
    contacts: [],
    related: [],
    sample_permissions: { can_edit_request_code: true, can_assign_study_code: true },
  };
  globalThis.rev01Fixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      if (name === 'getSample') return { data: sample };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'getSampleSalesOps') return { data: makeRev01State({ currentStep: '02', canAct02: true }) };
      if (name === 'getSampleLabOps') {
        return {
          data: {
            revision: 1,
            enforced: false,
            container_only: false,
            current_step: '11',
            completed_steps: 0,
            total_steps: 6,
            steps: [
              { key: '11', no: '11', title: 'Laboratuvar Teknik Kabul (TRM)', status: 'active', done: false, locked: false, visible: true, data: {} },
              { key: '12', no: '12', title: 'Etik Kurul Onayı', status: 'pending', done: false, locked: false, visible: true, data: {} },
              { key: '13', no: '13', title: 'Hayvan Siparişi', status: 'pending', done: false, locked: false, visible: true, data: {} },
              { key: '14', no: '14', title: 'Çalışma Planlama & Onay', status: 'pending', done: false, locked: false, visible: true, data: {} },
              { key: '15', no: '15', title: 'Taslak Rapor', status: 'pending', done: false, locked: false, visible: true, data: {} },
              { key: '16', no: '16', title: 'Final Rapor', status: 'pending', done: false, locked: false, visible: true, data: {} },
            ],
          },
        };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row = view.root.findAllByType('tr').find((tr) => tr.props.onClick);
    await act(async () => row.props.onClick());

    // Tab 1 (Satış & Sevkiyat): renders sales-ops-workflow above bottom TLP/GLP code editors, with ZERO old duplicate sections
    const tab1Order = JSON.stringify(view.toJSON());
    const idxSalesOps = tab1Order.indexOf('"data-testid":"sales-ops-workflow"');
    const idxCodeBottomTab1 = tab1Order.indexOf('"data-testid":"drawer-code-management-bottom"');

    assert.ok(idxSalesOps > 0, 'Expected sales-ops-workflow section in Tab 1');
    assert.ok(idxCodeBottomTab1 > idxSalesOps, 'Expected TLP / GLP code editors at the very bottom below sales-ops-workflow');
    assert.equal(tab1Order.includes('"data-testid":"legacy-lab-sections"'), false, 'Old collapsible legacy-lab-sections must be completely removed');
    assert.equal(tab1Order.includes('Satış ve sevkiyat işlemleri'), false, 'Old ShipmentDetails must be completely removed');

    // Bottom code section contains both RequestCodeEditor and StudyCodeAssignment for GLPtoTLP/SYSADMIN
    const bottomBox = view.root.findByProps({ 'data-testid': 'drawer-code-management-bottom' });
    assert.ok(text(bottomBox).includes('Talep kodunu kaydet'));
    assert.ok(text(bottomBox).includes('Çalışma kodunu kaydet'));

    // Locked step 03 hides cluttered lock text when collapsed, and shows lock banner with NO editable inputs when expanded
    const step03 = view.root.findByProps({ 'data-testid': 'sales-ops-step-03' });
    assert.equal(step03.props['data-step-status'], 'locked');
    assert.equal(text(step03).includes('Önce 02. adım tamamlanmalıdır.'), false);
    const step03Toggle = step03.findAllByType('button')[0];
    await act(async () => step03Toggle.props.onClick());
    assert.ok(text(step03).includes('Önce 02. adım tamamlanmalıdır.'));
    assert.equal(step03.findAllByType('input').length, 0);

    // Tab 2 (Laboratuvar & Raporlama — Seçenek A): renders single unified lab-ops-workflow (11-16) even on legacy record, with ZERO duplicate lab-lifecycle-steps
    await act(async () => view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick());
    const tab2Order = JSON.stringify(view.toJSON());
    const idxLabOps = tab2Order.indexOf('"data-testid":"lab-ops-workflow"');
    const idxStep11 = tab2Order.indexOf('"data-testid":"lab-ops-step-11"');
    const idxStep14 = tab2Order.indexOf('"data-testid":"lab-ops-step-14"');
    const idxStep16 = tab2Order.indexOf('"data-testid":"lab-ops-step-16"');
    const idxCodeBottomTab2 = tab2Order.indexOf('"data-testid":"drawer-code-management-bottom"');

    assert.ok(idxLabOps > 0, 'Expected unified lab-ops-workflow (11-16) in Tab 2 for legacy record');
    assert.ok(idxStep11 > idxLabOps && idxStep14 > idxStep11 && idxStep16 > idxStep14, 'Expected steps 11 -> 14 -> 16 in order');
    assert.ok(idxCodeBottomTab2 > idxStep16, 'Expected TLP / GLP code editors at the very bottom below lab-ops-workflow');
    assert.equal(tab2Order.includes('"data-testid":"lab-lifecycle-steps"'), false, 'Old duplicate lab-lifecycle-steps must be completely removed (Option A)');
  } finally {
    view.unmount();
  }
});

test('PLANNING_COORDINATOR without GLPtoTLP cannot see editable TLP / GLP code forms at bottom of drawer', async () => {
  const sample = {
    id: 78,
    study_code: 'TLP2026-078',
    request_code: 'TLP2026-078',
    study_code_pending: true,
    glp_type: 'GLP',
    status: 'EXPECTED',
    sponsor_name: 'MedTek',
    dates: {},
    progress: 0,
    workflow: [],
    contacts: [],
    related: [],
    sample_permissions: { can_edit_request_code: false, can_assign_study_code: false },
  };
  const submittedSteps = [];
  globalThis.rev01Fixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name, args) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      if (name === 'getSample') return { data: sample };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'getSampleSalesOps') return { data: makeRev01State({ currentStep: '03', canAct02: false, canAct03: true }) };
      if (name === 'submitSalesOpsStep') {
        submittedSteps.push(args);
        return { data: makeRev01State({ currentStep: '04', canAct02: false, canAct03: false }) };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row = view.root.findAllByType('tr').find((tr) => tr.props.onClick);
    await act(async () => row.props.onClick());

    const bottomBox = view.root.findByProps({ 'data-testid': 'drawer-code-management-bottom' });
    assert.equal(bottomBox.findAllByType('form').length, 0, 'TBY without GLPtoTLP must not get code edit forms');
    assert.ok(!text(bottomBox).includes('Çalışma kodunu kaydet'));

    // Active Step 03 renders TBY approval inputs and dispatches submitSalesOpsStep on click
    const step03 = view.root.findByProps({ 'data-testid': 'sales-ops-step-03' });
    assert.ok(text(step03).includes('Belgeleri Onayla ve 04. Adıma Geç'));
    assert.ok(text(step03).includes('Reddet → 02. Adıma Döndür'));
    const areaInput = step03.findAllByType('input')[0];
    const qtyInput = step03.findAllByType('input')[1];
    await act(async () => areaInput.props.onChange({ target: { value: '120 cm2' } }));
    await act(async () => qtyInput.props.onChange({ target: { value: '24 adet' } }));
    const approveBtn = step03.findByProps({ 'data-testid': 'sales-ops-approve-03' });
    await act(async () => approveBtn.props.onClick());
    assert.deepEqual(submittedSteps, [[78, '03', {
      revision: 3,
      decision: 'APPROVE',
      area_calculation: '120 cm2',
      required_quantity: '24 adet',
      reason: '',
    }]]);
  } finally {
    view.unmount();
  }
});

test('Step 10 invoice reminder banner renders when within 7 days of analysis end date', async () => {
  const sample = {
    id: 79,
    study_code: 'GLP2026-079',
    request_code: 'TLP2026-079',
    official_study_code: 'GLP2026-079',
    study_code_pending: false,
    glp_type: 'GLP',
    status: 'ONGOING',
    dates: {},
    progress: 0,
    workflow: [],
    contacts: [],
    related: [],
    sample_permissions: { can_edit_request_code: false, can_assign_study_code: false },
  };
  globalThis.rev01Fixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      if (name === 'getSample') return { data: sample };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'getSampleSalesOps') {
        return {
          data: makeRev01State({
            currentStep: '10',
            canAct02: false,
            invoiceReminder: {
              level: 'WARNING',
              days_remaining: 4,
              analysis_end_date: '2026-12-19',
              message: 'Analiz bitiş tarihine 4 gün kaldı; fatura henüz yüklenmedi.',
            },
          }),
        };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row = view.root.findAllByType('tr').find((tr) => tr.props.onClick);
    await act(async () => row.props.onClick());
    const banner = view.root.findByProps({ 'data-testid': 'sales-ops-invoice-reminder' });
    assert.ok(text(banner).includes('Bitişe 4 gün — Fatura yüklenmeli'));
  } finally {
    view.unmount();
  }
});

test('Step 01 upload slots show explicit Preview buttons and open modal PDF iframe viewer', async () => {
  const sample = {
    id: 80,
    study_code: 'TLP2026-080',
    request_code: 'TLP2026-080',
    study_code_pending: true,
    glp_type: 'GLP',
    status: 'EXPECTED',
    sponsor_name: 'Önizleme Medikal',
    dates: {},
    progress: 0,
    workflow: [],
    contacts: [],
    related: [],
    sample_permissions: { can_edit_request_code: false, can_assign_study_code: false },
  };
  const fetchedFiles = [];
  const origCreateObj = URL.createObjectURL;
  const origRevokeObj = URL.revokeObjectURL;
  URL.createObjectURL = () => 'blob:mock-teklif-pdf';
  URL.revokeObjectURL = () => {};

  const revState = makeRev01State({ currentStep: '01', canAct02: false });
  revState.steps[0].can_act = true;
  revState.steps[0].done = false;
  revState.steps[0].status = 'active';
  revState.files = { quote_pdf: { filename: 'Teklif_2026_080.pdf', uploaded_at: '2026-12-10' } };

  globalThis.rev01Fixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name, args) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      if (name === 'getSample') return { data: sample };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'getSampleSalesOps') return { data: revState };
      if (name === 'getSalesOpsFile') {
        fetchedFiles.push(args);
        return { data: new Blob(['%PDF-1.4'], { type: 'application/pdf' }) };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row = view.root.findAllByType('tr').find((tr) => tr.props.onClick);
    await act(async () => row.props.onClick());

    const quotePreviewBtn = view.root.findByProps({ 'data-testid': 'sales-ops-preview-quote_pdf' });
    const approvalPreviewBtn = view.root.findByProps({ 'data-testid': 'sales-ops-preview-customer_approval' });
    assert.equal(quotePreviewBtn.props.disabled, false, 'Uploaded quote_pdf must enable Preview button');
    assert.equal(approvalPreviewBtn.props.disabled, true, 'Missing customer_approval must disable Preview button');
    assert.ok(text(quotePreviewBtn).includes('Önizle'));
    assert.ok(text(approvalPreviewBtn).includes('Önizle'));

    await act(async () => quotePreviewBtn.props.onClick());
    assert.deepEqual(fetchedFiles, [[80, 'quote_pdf', 0]]);

    const modal = view.root.findByProps({ 'data-testid': 'sales-ops-file-preview-modal' });
    const iframe = modal.findByType('iframe');
    assert.equal(iframe.props.src, 'blob:mock-teklif-pdf');
    assert.ok(text(modal).includes('Teklif_2026_080.pdf'));

    const closeBtn = modal.findByProps({ 'data-testid': 'sales-ops-preview-close' });
    await act(async () => closeBtn.props.onClick());
    assert.equal(view.root.findAllByProps({ 'data-testid': 'sales-ops-file-preview-modal' }).length, 0);

    // Step 01 must NOT ask for TIIS/Step-02 fields (Sponsor / Test Maddesi / Talep Edilen Analizler / İlgili Kişiler / Fatura Edilecek Firma)
    const step01Text = text(view.root.findByProps({ 'data-testid': 'sales-ops-step-01' }));
    assert.equal(step01Text.includes('Test Maddesi Adı'), false);
    assert.equal(step01Text.includes('Sponsor Adı'), false);
    assert.equal(step01Text.includes('Fatura Edilecek Firma'), false);
    assert.equal(step01Text.includes('Talep Edilen Analizler'), false);
    assert.equal(step01Text.includes('İlgili Kişiler'), false);
    assert.equal(view.root.findAllByProps({ 'data-testid': 'sales-ops-step-08A' }).length, 0);
  } finally {
    view.unmount();
    URL.createObjectURL = origCreateObj;
    URL.revokeObjectURL = origRevokeObj;
  }
});

test('Step 02 reveals TIIS OCR fields after document upload and submits edits cleanly', async () => {
  const sample = {
    id: 81,
    study_code: 'TLP2026-081',
    request_code: 'TLP2026-081',
    study_code_pending: true,
    glp_type: 'GLP',
    status: 'EXPECTED',
    dates: {},
    progress: 0,
    workflow: [],
    contacts: [],
    related: [],
    sample_permissions: { can_edit_request_code: false, can_assign_study_code: false },
  };
  const submitted = [];
  const revState = makeRev01State({ currentStep: '02', canAct02: true });
  revState.ocr_documents = [{ id: 12, filename: 'TIIS_081.pdf', category_label: 'TIIS', status: 'PARSED' }];
  revState.sample_snapshot = {
    glp_type: 'GLP',
    sponsor_name: 'OCR Sponsor',
    test_item_name: 'OCR Kateter',
    requested_analysis: 'Akut Sistemik Toksisite — ISO 10993-11',
    billing_company: 'Teklif Fatura A.Ş.',
    contacts: [{ name: 'Ali Veli', email: 'ali@ocr.com' }],
  };

  globalThis.rev01Fixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name, args) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      if (name === 'getSample') return { data: sample };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'getSampleSalesOps') return { data: revState };
      if (name === 'submitSalesOpsStep') {
        submitted.push(args);
        return { data: makeRev01State({ currentStep: '03', canAct02: false, canAct03: true }) };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row = view.root.findAllByType('tr').find((tr) => tr.props.onClick);
    await act(async () => row.props.onClick());

    const tiisBox = view.root.findByProps({ 'data-testid': 'sales-ops-step-02-tiis-fields' });
    assert.ok(text(tiisBox).includes('Test Maddesi Adı'));
    assert.ok(text(tiisBox).includes('Sponsor Adı *'));
    assert.ok(text(tiisBox).includes('Talep Edilen Analizler *'));

    const complete02 = view.root.findByProps({ 'data-testid': 'sales-ops-complete-02' });
    await act(async () => complete02.props.onClick());
    assert.equal(submitted.length, 1);
    assert.equal(submitted[0][1], '02');
    assert.equal(submitted[0][2].sponsor_name, 'OCR Sponsor');
    assert.equal(submitted[0][2].test_item_name, 'OCR Kateter');
    assert.equal(submitted[0][2].requested_analysis, 'Akut Sistemik Toksisite — ISO 10993-11');
    assert.equal(submitted[0][2].complete, true);
  } finally {
    view.unmount();
  }
});
