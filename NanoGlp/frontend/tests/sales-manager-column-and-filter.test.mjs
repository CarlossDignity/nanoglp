import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.sales-mgr-filter-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'bundle.mjs');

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
  'getSalesOpsFile', 'generateSalesOpsAgreement', 'cancelSalesOps',
];

await build({
  stdin: {
    contents: `
      export { default as SampleTracking } from '../src/pages/SampleTracking.jsx';
      export { buildSalesManagerOptions, normalizeSalesManagerKey, UNASSIGNED_SALES_KEY } from '../src/utils/salesManagerFilter.js';
    `,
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
    name: 'sales-mgr-boundaries',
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
      b.onResolve({ filter: /services\/api$|state\/AuthContext$|state\/PreferencesContext$|^react-router-dom$/ }, (args) => ({ path: args.path, namespace: 'fixture' }));
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => {
        if (path.endsWith('PreferencesContext')) {
          return { contents: `export const usePreferences = () => ({ t: (tr) => tr, tr: (s) => s, lang: 'tr' });` };
        }
        if (path.endsWith('AuthContext')) {
          return {
            contents: `export const getUserRoles = user => user?.roles || (user?.role ? [user.role] : []); export const useAuth = () => ({ user: { id: 1, username: 'yigit', role: 'SYSADMIN', roles: ['SYSADMIN'] }, allowedMenus: ['samples', 'planning'], isReadOnly: false });`,
          };
        }
        if (path === 'react-router-dom') {
          return { contents: `export const useLocation = () => ({}); export const useNavigate = () => () => {};` };
        }
        return {
          contents: apiNames.map((name) => `export const ${name} = (...args) => globalThis.salesFilterFixture.request('${name}', args);`).join('\n')
            + '\nexport const extractError = (_, fallback) => fallback; export const extractBlobError = extractError;',
        };
      });
    },
  }],
});

const { SampleTracking, buildSalesManagerOptions, normalizeSalesManagerKey, UNASSIGNED_SALES_KEY } = await import(pathToFileURL(entry));
const text = (node) => (!node ? '' : typeof node === 'string' ? node : (node.children || []).map((c) => text(c)).join(''));

function makeSample(overrides) {
  return {
    id: 1,
    study_code: 'GLP2026-001',
    display_study_code: 'GLP2026-001',
    request_code: 'GLP2026-001',
    official_study_code: 'GLP2026-001',
    glp_type: 'GLP',
    status: 'ONGOING',
    status_label: 'Devam eden',
    ongoing_phase: 'IN_EXPERIMENT',
    study_director_name: 'Ezgi Nur AKIN',
    sales_manager: 'İlknur Toklu',
    sponsor_name: 'Sponsor A',
    test_item_name: 'Numune A',
    requested_analysis: 'Akut Sistemik Toksisite',
    dates: { start: '2026-12-01', end: '2026-12-20' },
    report_status: { is_draft_overdue: false, draft_delivered: false, final_sent: false },
    is_draft_report_overdue: false,
    is_overdue: false,
    overdue_reasons: [],
    workflow_progress: { done: 3, total: 11, abroad: 0 },
    progress: 3,
    ...overrides,
  };
}

test('normalizeSalesManagerKey and buildSalesManagerOptions merge Turkish case variants cleanly', () => {
  assert.equal(normalizeSalesManagerKey('İlknur Toklu'), normalizeSalesManagerKey('İlknur TOKLU'));
  assert.equal(normalizeSalesManagerKey('  İLKNUR   TOKLU '), 'ilknur toklu');
  assert.equal(normalizeSalesManagerKey(''), UNASSIGNED_SALES_KEY);
  assert.equal(normalizeSalesManagerKey('-'), UNASSIGNED_SALES_KEY);

  const rows = [
    { sales_manager: 'İlknur TOKLU' },
    { sales_manager: 'İlknur Toklu' },
    { sales_manager: 'BÜŞRA NUR AKSAN' },
    { sales_manager: null },
  ];
  const opts = buildSalesManagerOptions(rows, rows, 'Atanmamış', 'ALL');
  assert.deepEqual(
    opts.map((o) => [o.label, o.count]),
    [
      ['BÜŞRA NUR AKSAN', 1],
      ['İlknur Toklu', 2],
      ['Atanmamış', 1],
    ]
  );
});

test('SampleTracking renders Satış Sorumlusu column next to Çalışma Yöneticisi and keeps all counters in parity when filtering', async () => {
  const items = [
    makeSample({
      id: 1,
      study_code: 'GLP2026-075',
      request_code: 'GLP2026-075',
      sales_manager: 'İlknur Toklu',
      study_director_name: 'Ayşe Özgür',
      status: 'ONGOING',
      is_draft_report_overdue: true,
      report_status: { is_draft_overdue: true },
      is_overdue: true,
    }),
    makeSample({
      id: 2,
      study_code: 'GLP2026-076',
      request_code: 'GLP2026-076',
      sales_manager: 'İlknur TOKLU', // uppercase variant -> must merge with İlknur Toklu
      study_director_name: 'Ezgi Nur AKIN',
      status: 'PLANNED',
      ongoing_phase: null,
      is_overdue: false,
    }),
    makeSample({
      id: 3,
      study_code: 'TLP2026-010',
      request_code: 'TLP2026-010',
      official_study_code: null,
      glp_type: 'NON-GLP',
      sales_manager: 'BÜŞRA NUR AKSAN',
      study_director_name: 'Burcu DİGER KULAKSIZ',
      status: 'EXPECTED',
      ongoing_phase: null,
    }),
    makeSample({
      id: 4,
      study_code: 'TLP2026-011',
      request_code: 'TLP2026-011',
      official_study_code: null,
      sales_manager: null,
      study_director_name: 'Ezgi Nur AKIN',
      status: 'PLANNED',
      ongoing_phase: null,
    }),
  ];

  globalThis.salesFilterFixture = {
    request: async (name) => {
      if (name === 'getSamples') {
        return {
          data: {
            items,
            summary: {
              total: 4,
              expected: 1,
              planned: 2,
              ongoing: 1,
              overdue: 1,
              by_study_director: [
                { name: 'Ezgi Nur AKIN', open_count: 2 },
                { name: 'Ayşe Özgür', open_count: 1 },
                { name: 'Burcu DİGER KULAKSIZ', open_count: 1 },
              ],
            },
            permissions: { can_create: true, can_view_planning: true },
            study_directors: ['Ayşe Özgür', 'Burcu DİGER KULAKSIZ', 'Ezgi Nur AKIN'],
            sales_managers: ['İlknur Toklu'],
            templates: [],
          },
        };
      }
      return { data: {} };
    },
  };

  let view;
  await act(async () => {
    view = create(React.createElement(SampleTracking));
  });

  // 1. Verify column order: Satış Sorumlusu immediately follows Çalışma Yöneticisi
  const headers = view.root.findAllByType('th').map((th) => text(th).trim());
  const cyIdx = headers.indexOf('Çalışma Yöneticisi');
  assert.ok(cyIdx >= 0, 'Çalışma Yöneticisi column must exist');
  assert.equal(headers[cyIdx + 1], 'Satış Sorumlusu');

  // 2. Verify dropdown options merge İlknur Toklu + İlknur TOKLU into one option (2)
  const select = view.root.find((n) => n.props?.['data-testid'] === 'sales-manager-filter');
  const optionLabels = select.findAllByType('option').map((o) => text(o).trim());
  assert.deepEqual(optionLabels, [
    'Tümü (4)',
    'BÜŞRA NUR AKSAN (1)',
    'İlknur Toklu (2)',
    'Atanmamış (1)',
  ]);

  // 3. Filter by İlknur Toklu -> shows 2 rows, updates KPI cards, subphase pill, and ÇY filter options in parity
  await act(async () => {
    select.props.onChange({ target: { value: 'ilknur toklu' } });
  });

  const rowsAfterIlknur = view.root.findAll((n) => n.props?.['data-testid'] === 'row-sales-manager');
  assert.equal(rowsAfterIlknur.length, 2);
  assert.deepEqual(rowsAfterIlknur.map((td) => text(td).trim()).sort(), ['İlknur TOKLU', 'İlknur Toklu']);

  const overdueDraftPill = view.root.find((n) => n.props?.['data-testid'] === 'subphase-pill-OVERDUE_DRAFT');
  assert.match(text(overdueDraftPill), /\(1\)/);

  const sdSelect = view.root.find((n) => n.props?.['data-testid'] === 'study-director-filter');
  const sdOptionsAfterIlknur = sdSelect.findAllByType('option').map((o) => text(o).trim());
  assert.ok(sdOptionsAfterIlknur.some((lbl) => lbl.includes('Ezgi Nur AKIN (1)')));
  assert.ok(!sdOptionsAfterIlknur.some((lbl) => lbl.includes('Burcu DİGER KULAKSIZ')));

  // 4. Filter by Unassigned -> shows only row 4 ("Atanmamış"), overdue draft drops to (0)
  await act(async () => {
    select.props.onChange({ target: { value: UNASSIGNED_SALES_KEY } });
  });
  const rowsUnassigned = view.root.findAll((n) => n.props?.['data-testid'] === 'row-sales-manager');
  assert.equal(rowsUnassigned.length, 1);
  assert.equal(text(rowsUnassigned[0]).trim(), 'Atanmamış');
  assert.match(text(view.root.find((n) => n.props?.['data-testid'] === 'subphase-pill-OVERDUE_DRAFT')), /\(0\)/);

  // 5. Clear filter -> restores all 4 rows
  const clearBtn = view.root.find((n) => n.props?.['data-testid'] === 'clear-active-filters');
  await act(async () => {
    clearBtn.props.onClick();
  });
  assert.equal(view.root.findAll((n) => n.props?.['data-testid'] === 'row-sales-manager').length, 4);

  view.unmount();
});

test('Pending Actions card filters exact matching records and Study Director filter merges Turkish I/İ variants', async () => {
  const rows = [
    makeSample({
      id: 21,
      study_code: 'TLP2026-021',
      request_code: 'TLP2026-021',
      official_study_code: null,
      study_code_pending: true,
      study_director_name: 'Burcu DİGER KULAKSIZ',
      sales_ops_summary: { awaiting_shipment_approval: false, invoice_reminder_due: false },
    }),
    makeSample({
      id: 22,
      study_code: 'GLP2026-022',
      request_code: 'GLP2026-022',
      official_study_code: 'GLP2026-022',
      study_director_name: 'Burcu DIGER KULAKSIZ',
      sales_ops_summary: { awaiting_shipment_approval: true, invoice_reminder_due: false },
    }),
    makeSample({
      id: 23,
      study_code: 'GLP2026-023',
      request_code: 'GLP2026-023',
      official_study_code: 'GLP2026-023',
      study_director_name: 'Ezgi Nur AKIN',
      sales_ops_summary: { awaiting_shipment_approval: false, invoice_reminder_due: true },
      report_status: { final_payment_hold: true, is_draft_overdue: false },
    }),
  ];

  globalThis.salesFilterFixture = {
    request: async (name) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: rows,
            summary: { total: 3, expected: 0, planned: 0, ongoing: 3, completed: 0, overdue: 0, by_study_director: [] },
            permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true },
            sales_managers: ['İlknur Toklu'],
            study_directors: ['Burcu DİGER KULAKSIZ', 'Ezgi Nur AKIN'],
          },
        };
      }
      return { data: {} };
    },
  };

  let view;
  await act(async () => {
    view = create(React.createElement(SampleTracking));
  });

  try {
    // Turkish İ/I normalization merges Burcu DİGER KULAKSIZ + Burcu DIGER KULAKSIZ into 1 option with count (2)
    const sdSelect = view.root.findByProps({ 'data-testid': 'study-director-filter' });
    const sdOptions = sdSelect.findAllByType('option').map((o) => text(o).trim());
    assert.deepEqual(sdOptions, [
      'Tümü (3)',
      'Burcu DİGER KULAKSIZ (2)',
      'Ezgi Nur AKIN (1)',
    ]);

    // Pending Actions card displays exact counts for all 4 operational bottlenecks
    const codeBtn = view.root.findByProps({ 'data-testid': 'pending-action-STUDY_CODE_PENDING' });
    const shipBtn = view.root.findByProps({ 'data-testid': 'pending-action-SHIPMENT_APPROVAL' });
    const invBtn = view.root.findByProps({ 'data-testid': 'pending-action-INVOICE_REMINDER' });
    const payBtn = view.root.findByProps({ 'data-testid': 'pending-action-FINAL_PAYMENT_HOLD' });
    assert.match(text(codeBtn), /1$/);
    assert.match(text(shipBtn), /1$/);
    assert.match(text(invBtn), /1$/);
    assert.match(text(payBtn), /1$/);

    // Clicking "Sevkiyat onayı bekleyen" filters to exact 1 row (GLP2026-022)
    await act(async () => shipBtn.props.onClick());
    const visibleAfterShip = view.root.findAllByType('tr').slice(1);
    assert.equal(visibleAfterShip.length, 1);
    assert.match(text(visibleAfterShip[0]), /GLP2026-022/);

    // Clicking "Final ödeme bekleyen" switches cleanly to exact 1 row (GLP2026-023)
    await act(async () => payBtn.props.onClick());
    const visibleAfterPay = view.root.findAllByType('tr').slice(1);
    assert.equal(visibleAfterPay.length, 1);
    assert.match(text(visibleAfterPay[0]), /GLP2026-023/);
  } finally {
    view.unmount();
  }
});
