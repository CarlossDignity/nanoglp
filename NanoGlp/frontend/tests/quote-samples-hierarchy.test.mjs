import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { act, create } from 'react-test-renderer';

import {
  buildSponsorOptions,
  compareSamplesByQuoteGroup,
  formatQuotePillLabel,
  matchesDateRange,
  matchesQuoteFilter,
  normalizeSearchText,
} from '../src/utils/sampleTrackingFilters.js';

test('sampleTrackingFilters: Sponsor options merge Turkish case variants and fallback to billing_company', () => {
  const rows = [
    { id: 1, sponsor_name: 'THEO MANUFACTURING BV', billing_company: '' },
    { id: 2, sponsor_name: 'Theo Manufacturing BV', billing_company: '' },
    { id: 3, sponsor_name: '—', billing_company: 'Anadolu Medikal A.Ş.' },
    { id: 4, sponsor_name: '', billing_company: '' },
  ];
  const opts = buildSponsorOptions(rows, rows, 'Belirtilmemiş', 'ALL');
  assert.equal(opts.length, 3);
  assert.equal(opts[0].label, 'Anadolu Medikal A.Ş.');
  assert.equal(opts[0].count, 1);
  assert.equal(opts[1].label, 'Theo Manufacturing BV');
  assert.equal(opts[1].count, 2);
  assert.equal(opts[2].label, 'Belirtilmemiş');
  assert.equal(opts[2].count, 1);
});

test('sampleTrackingFilters: 3-mode Date Range filtering (opened, arrival, experiment_start including multi-test children)', () => {
  const s1 = {
    id: 1,
    created_on: '2026-10-17',
    istanbul_arrival_date: '2026-10-19',
    expected_arrival_date: '2026-10-18',
    dates: { start: '2026-11-01', experiment_start: null },
  };
  const s2 = {
    id: 2,
    created_on: '2026-12-01',
    expected_arrival_date: '2026-12-10',
    dates: { start: null, experiment_start: null },
    test_records: [
      { id: 21, dates: { start: '2026-12-20', experiment_start: '2026-12-22' } },
      { id: 22, dates: { start: '2026-12-15', experiment_start: null } },
    ],
  };

  // Opened mode
  assert.equal(matchesDateRange(s1, 'opened', '2026-10-01', '2026-10-31'), true);
  assert.equal(matchesDateRange(s2, 'opened', '2026-10-01', '2026-10-31'), false);

  // Arrival mode (istanbul takes precedence over expected; expected used when istanbul/lab missing)
  assert.equal(matchesDateRange(s1, 'arrival', '2026-10-19', '2026-10-19'), true);
  assert.equal(matchesDateRange(s1, 'arrival', '2026-10-18', '2026-10-18'), false);
  assert.equal(matchesDateRange(s2, 'arrival', '2026-12-01', '2026-12-15'), true);

  // Experiment start mode (matches child sub-study start date on multi-test parent!)
  assert.equal(matchesDateRange(s1, 'experiment_start', '2026-11-01', '2026-11-10'), true);
  assert.equal(matchesDateRange(s2, 'experiment_start', '2026-12-14', '2026-12-16'), true);
  assert.equal(matchesDateRange(s2, 'experiment_start', '2026-12-21', '2026-12-25'), true);
  assert.equal(matchesDateRange(s2, 'experiment_start', '2026-11-01', '2026-11-30'), false);
});

test('sampleTrackingFilters: Quote pill formatting and quote-group sorting', () => {
  const single = { id: 1, quote_id: 10, quote_no: 'T26019599IT', quote_summary: { id: 10, quote_no: 'T26019599IT', sample_count: 1, sample_position: 1 } };
  const m1 = { id: 2, quote_id: 20, quote_no: 'T26030101IT', quote_sample_index: 1, quote_summary: { id: 20, quote_no: 'T26030101IT', sample_count: 2, sample_position: 1 } };
  const m2 = { id: 3, quote_id: 20, quote_no: 'T26030101IT', quote_sample_index: 2, quote_summary: { id: 20, quote_no: 'T26030101IT', sample_count: 2, sample_position: 2 } };
  const none = { id: 4, quote_id: null, quote_no: null };

  assert.equal(formatQuotePillLabel(single), 'T26019599IT');
  assert.equal(formatQuotePillLabel(m1), 'T26030101IT · Numune 1/2');
  assert.equal(formatQuotePillLabel(m2), 'T26030101IT · Numune 2/2');
  assert.equal(formatQuotePillLabel(none), null);

  const legacySameQuoteNo = { id: 5, quote_id: null, quote_no: 'T26030101IT' };
  assert.equal(matchesQuoteFilter(m1, { quoteId: 20, quoteNo: 'T26030101IT' }), true);
  assert.equal(matchesQuoteFilter(single, { quoteId: 20, quoteNo: 'T26030101IT' }), false);
  assert.equal(matchesQuoteFilter(legacySameQuoteNo, { quoteId: 20, quoteNo: 'T26030101IT' }), false);
  assert.equal(matchesQuoteFilter(legacySameQuoteNo, { quoteId: null, quoteNo: 'T26030101IT' }), true);

  const sorted = [none, single, m2, m1].sort(compareSamplesByQuoteGroup);
  assert.deepEqual(sorted.map((x) => x.id), [2, 3, 1, 4]);

  assert.equal(normalizeSearchText('T26019599ıt'), normalizeSearchText('T26019599IT'));
  assert.equal(normalizeSearchText('T26019599İT'), normalizeSearchText('t26019599it'));
  assert.equal(normalizeSearchText('İrritasyon'), normalizeSearchText('ırrıtasyon'));
});

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.quote-hierarchy-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'bundle.mjs');

const apiNames = [
  'getRawStudyOverview', 'getRawReviewQueue', 'getRawVerificationWorkspace', 'uploadRawScanBatch',
  'getRawScanBatchPdf', 'retryRawScanBatchOcr', 'getRawScanPageImage', 'submitRawFieldReview',
  'linkSharedRawSource', 'recordCustomerDraftApproval', 'approveFinalReportRawData', 'completeStudy',
  'downloadUnifiedDraftReportDocx', 'uploadStudyRawForm', 'getAcuteForm', 'saveAcuteDigital',
  'uploadAcuteSource', 'downloadAcuteSource', 'readAcutePage', 'getAcuteImage',
  'getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample',
  'createSampleUnderQuote', 'createSiblingSampleFromSample', 'updateQuote', 'withdrawSampleTest', 'addSampleTest',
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
    name: 'quote-hierarchy-boundaries',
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
            contents: `export const getUserRoles = (u) => u?.roles || (u?.role ? [u.role] : []); export const useAuth = () => ({ user: { id: 2, username: 'ilknur.toklu', role: 'SALES', roles: ['SALES'] }, allowedMenus: ['samples'], isReadOnly: false });`,
          };
        }
        if (path === 'react-router-dom') {
          return {
            resolveDir: root,
            contents: `export const useLocation = () => ({ pathname: '/samples', search: '' }); export const useNavigate = () => () => {};`,
          };
        }
        const mocks = apiNames.map((n) => `export const ${n} = (...a) => globalThis.quoteFixture.call('${n}', ...a);`).join('\n');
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

test('SampleTracking renders quote pills, filters by quote, shows sibling strip, and withdraws unstarted test with reason', async () => {
  const calls = [];
  const quoteSummary1 = {
    id: 50,
    quote_no: 'T26019599IT',
    quote_date: '2026-10-17',
    valid_until: '2026-12-18',
    glp_type: 'GLP',
    sponsor_name: 'THEO MANUFACTURING BV',
    sales_manager: 'İlknur Toklu',
    quote_analyses: [
      { analysis: 'Sensitization Test', method: 'EN ISO 10993-10' },
      { analysis: 'Acute Systemic Toxicity', method: 'EN ISO 10993-11' },
    ],
    sample_count: 2,
    sample_position: 1,
    siblings: [
      { id: 101, request_code: 'TLP2026-051', position: 1, test_item_name: 'Batch A', expected_arrival_date: '2026-10-19' },
      { id: 102, request_code: 'TLP2026-052', position: 2, test_item_name: 'Batch B', expected_arrival_date: '2026-12-10' },
    ],
  };

  let s101 = {
    id: 101,
    glp_type: 'GLP',
    study_code: 'TLP2026-051',
    request_code: 'TLP2026-051',
    display_study_code: 'TLP2026-051',
    quote_id: 50,
    quote_no: 'T26019599IT',
    quote_sample_index: 1,
    quote_summary: quoteSummary1,
    sponsor_name: 'THEO MANUFACTURING BV',
    test_item_name: 'Batch A',
    sales_manager: 'İlknur Toklu',
    created_on: '2026-10-17',
    expected_arrival_date: '2026-10-19',
    status: 'EXPECTED',
    status_label: 'Beklenen',
    request_only: true,
    dates: {},
    report_status: {},
    workflow_progress: { done: 0, total: 11 },
    sample_permissions: { can_add_quote_sample: true, can_add_requested_test: true },
    test_records: [
      {
        id: 201,
        parent_sample_id: 101,
        study_code: 'TEST-1',
        requested_test_label: 'Sensitization Test · EN ISO 10993-10',
        requested_analysis: 'Sensitization Test · EN ISO 10993-10',
        status: 'EXPECTED',
        status_label: 'Beklenen',
        dates: {},
        report_status: {},
        workflow_progress: { done: 0, total: 11 },
        can_withdraw_test: true,
      },
      {
        id: 202,
        parent_sample_id: 101,
        study_code: 'TEST-2',
        requested_test_label: 'Acute Systemic Toxicity · EN ISO 10993-11',
        requested_analysis: 'Acute Systemic Toxicity · EN ISO 10993-11',
        status: 'EXPECTED',
        status_label: 'Beklenen',
        dates: {},
        report_status: {},
        workflow_progress: { done: 0, total: 11 },
        can_withdraw_test: true,
      },
    ],
  };

  const s102 = {
    id: 102,
    glp_type: 'GLP',
    study_code: 'TLP2026-052',
    request_code: 'TLP2026-052',
    display_study_code: 'TLP2026-052',
    quote_id: 50,
    quote_no: 'T26019599IT',
    quote_sample_index: 2,
    quote_summary: { ...quoteSummary1, sample_position: 2 },
    sponsor_name: 'THEO MANUFACTURING BV',
    test_item_name: 'Batch B',
    sales_manager: 'İlknur Toklu',
    created_on: '2026-12-09',
    expected_arrival_date: '2026-12-10',
    status: 'EXPECTED',
    status_label: 'Beklenen',
    request_only: false,
    dates: {},
    report_status: {},
    workflow_progress: { done: 0, total: 11 },
    test_records: [],
  };

  const s103 = {
    id: 103,
    glp_type: 'GLP',
    study_code: 'TLP2026-053',
    request_code: 'TLP2026-053',
    display_study_code: 'TLP2026-053',
    quote_id: 51,
    quote_no: 'T26099999TR',
    quote_sample_index: 1,
    quote_summary: { id: 51, quote_no: 'T26099999TR', sample_count: 1, sample_position: 1, siblings: [{ id: 103, request_code: 'TLP2026-053', position: 1 }] },
    sponsor_name: 'Anadolu Medikal A.Ş.',
    test_item_name: 'Sargı Bezi',
    sales_manager: 'İlknur Toklu',
    created_on: '2026-12-12',
    status: 'PLANNED',
    status_label: 'Planlanan',
    request_only: false,
    dates: { start: '2026-12-15', end: '2026-12-25' },
    report_status: {},
    workflow_progress: { done: 2, total: 11 },
    test_records: [],
  };

  globalThis.quoteFixture = {
    call: async (name, ...args) => {
      calls.push([name, ...args]);
      if (name === 'getSamples') {
        return {
          data: {
            items: [s101, s102, s103],
            summary: { expected: 2, planned: 1, ongoing: 0, overdue: 0 },
            permissions: { can_create: true, can_edit_sales: true, can_upload_documents: true, can_withdraw_test: true, can_add_quote_sample: true },
            templates: [],
            analysis_catalog: [
              { code: 'ISO_10993_23_IC', analysis: 'İntrakütanöz Reaktivite Testi', method: 'ISO 10993-23', lifecycle_status: 'PRODUCTION', readiness_status: 'READY' },
              { code: 'ISO_10993_23_SKIN', analysis: 'İrritasyon Testi – Deri Maruziyeti', method: 'ISO 10993-23', lifecycle_status: 'NOT_READY', readiness_status: 'PROTOCOL_NOT_READY' },
              { code: 'OECD_471_AMES', analysis: 'Genotoksisite Testi – AMES Testi', method: 'OECD 471', lifecycle_status: 'NOT_READY', readiness_status: 'PROTOCOL_NOT_READY' },
            ],
            sales_managers: ['İlknur Toklu'],
          },
        };
      }
      if (name === 'getSample') {
        const id = args[0];
        return { data: id === 101 ? s101 : id === 102 ? s102 : s103 };
      }
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'uploadDraftSampleDocuments') {
        return {
          data: {
            draft_token: 'tok-add-sample-99',
            documents: [
              { file_id: 'doc-tiis-1', filename: 'TIIS_Drape_Lot99.pdf', ok: true, category_label: 'Test Maddesi Bilgi Formu (TIIS)' },
            ],
            ok_count: 1,
            failed_count: 0,
            suggested_fields: {
              test_item_name: 'Drape Lot 99',
              lot_no: 'L-9901',
              manufacture_date: '2026-10',
              expiry_date: '2029-10',
              storage_condition: 'Oda sıcaklığı',
            },
            requested_tests: [
              {
                name: 'İntrakütanöz Reaktivite Testi',
                standard: 'ISO 10993-23',
                display_label: 'İntrakütanöz Reaktivite Testi · ISO 10993-23',
                mark_status: 'CHECKED',
              },
            ],
          },
        };
      }
      if (name === 'createSampleUnderQuote') {
        return {
          data: {
            ...s102,
            id: 104,
            request_code: 'TLP2026-054',
            study_code: 'TLP2026-054',
            test_item_name: args[1]?.test_item_name || 'Drape Lot 99',
            draft_documents_result: { ok_count: 1, documents: [{ id: 1, filename: 'TIIS_Drape_Lot99.pdf' }] },
          },
        };
      }
      if (name === 'withdrawSampleTest') {
        const [childId] = args;
        s101 = { ...s101, test_records: s101.test_records.filter((c) => c.id !== childId) };
        return { data: s101 };
      }
      return { data: {} };
    },
  };

  let renderer;
  await act(async () => {
    renderer = create(React.createElement(SampleTracking));
  });
  const rootEl = renderer.root;

  // 1. Quote pills appear directly under TLP code with Numune 1/2, 2/2 and single T26099999TR
  const pill101 = rootEl.findByProps({ 'data-testid': 'quote-pill-101' });
  const pill102 = rootEl.findByProps({ 'data-testid': 'quote-pill-102' });
  const pill103 = rootEl.findByProps({ 'data-testid': 'quote-pill-103' });
  assert.equal(txt(pill101).trim(), 'T26019599IT · Numune 1/2');
  assert.equal(txt(pill102).trim(), 'T26019599IT · Numune 2/2');
  assert.equal(txt(pill103).trim(), 'T26099999TR');

  // 2. Clicking quote pill filters table to 2 samples & renders active quote banner
  await act(async () => {
    pill101.props.onClick({ stopPropagation: () => {} });
  });
  const banner = rootEl.findByProps({ 'data-testid': 'active-quote-banner' });
  assert.match(txt(banner), /T26019599IT/);
  assert.match(txt(banner), /2\s+Numune/);
  assert.equal(rootEl.findAllByProps({ 'data-testid': 'sample-row-103' }).length, 0);
  assert.equal(rootEl.findAllByProps({ 'data-testid': 'sample-row-101' }).length, 1);
  assert.equal(rootEl.findAllByProps({ 'data-testid': 'sample-row-102' }).length, 1);

  // Clear quote filter via banner button
  await act(async () => {
    rootEl.findByProps({ 'data-testid': 'banner-clear-quote-filter-btn' }).props.onClick();
  });
  assert.equal(rootEl.findAllByProps({ 'data-testid': 'sample-row-103' }).length, 1);

  // 2b. Search with Turkish dotless lowercase 'ıt' matches 'T26019599IT'
  const searchInput = rootEl.findByProps({ type: 'search' });
  await act(async () => {
    searchInput.props.onChange({ target: { value: 'T26019599ıt' } });
  });
  assert.equal(rootEl.findAllByProps({ 'data-testid': 'sample-row-101' }).length, 1);
  assert.equal(rootEl.findAllByProps({ 'data-testid': 'sample-row-102' }).length, 1);
  assert.equal(rootEl.findAllByProps({ 'data-testid': 'sample-row-103' }).length, 0);
  await act(async () => {
    searchInput.props.onChange({ target: { value: '' } });
  });

  // 3. Open Sample 101 drawer -> verify sibling strip + catalog dropdown in AddQuoteSampleModal + withdraw test modal flow
  await act(async () => {
    rootEl.findByProps({ 'data-testid': 'sample-row-101' }).props.onClick();
  });
  const strip = rootEl.findByProps({ 'data-testid': 'quote-siblings-strip' });
  assert.match(txt(strip), /T26019599IT/);
  assert.match(txt(strip), /#\s*1\s*·\s*TLP2026-051/);
  assert.match(txt(strip), /#\s*2\s*·\s*TLP2026-052/);

  // Open AddQuoteSampleModal -> upload TIIS PDF to scan & auto-fill, pick catalog template, and verify payload includes draft_token & TIIS fields
  await act(async () => {
    rootEl.findByProps({ 'data-testid': 'drawer-add-quote-sample-btn' }).props.onClick();
  });
  assert.ok(rootEl.findByProps({ 'data-testid': 'add-quote-sample-docs-box' }));
  assert.ok(rootEl.findByProps({ 'data-testid': 'add-quote-sample-msds-input' }));
  const tiisInput = rootEl.findByProps({ 'data-testid': 'add-quote-sample-tiis-input' });
  await act(async () => {
    await tiisInput.props.onChange({ target: { files: [{ name: 'TIIS_Drape_Lot99.pdf' }], value: '' } });
  });
  const uploadDraftCall = calls.find(([fn]) => fn === 'uploadDraftSampleDocuments');
  assert.ok(uploadDraftCall, 'uploadDraftSampleDocuments must be called with runOcr: true');
  assert.deepEqual(uploadDraftCall[3], { runOcr: true });
  assert.match(txt(rootEl.findByProps({ 'data-testid': 'add-quote-sample-staged-docs' })), /TIIS_Drape_Lot99\.pdf/);
  assert.equal(rootEl.findByProps({ 'data-testid': 'add-quote-sample-lot-no' }).props.value, 'L-9901');
  assert.equal(rootEl.findByProps({ 'data-testid': 'add-quote-sample-storage' }).props.value, 'Oda sıcaklığı');
  assert.match(txt(rootEl.findByProps({ 'data-testid': 'add-quote-sample-modal' })), /İntrakütanöz Reaktivite Testi/);

  const catalogSelect = rootEl.findByProps({ 'data-testid': 'add-quote-sample-catalog-select' });
  await act(async () => {
    catalogSelect.props.onChange({ target: { value: 'OECD_471_AMES' } });
  });
  const methodSelect = rootEl.findByProps({ 'data-testid': 'add-quote-sample-method-select' });
  assert.equal(methodSelect.props.value, 'OECD 471');
  await act(async () => {
    rootEl.findByProps({ 'data-testid': 'add-quote-sample-custom-add-btn' }).props.onClick();
  });
  assert.match(txt(rootEl.findByProps({ 'data-testid': 'add-quote-sample-modal' })), /Genotoksisite Testi – AMES Testi/);

  // Submit new sibling sample -> verifies draft_token + OCR TIIS fields forwarded to createSampleUnderQuote
  await act(async () => {
    await rootEl.findByProps({ 'data-testid': 'add-quote-sample-modal' }).findByType('form').props.onSubmit({ preventDefault: () => {} });
  });
  const createSibCall = calls.find(([fn]) => fn === 'createSampleUnderQuote');
  assert.ok(createSibCall, 'createSampleUnderQuote should be called');
  assert.equal(createSibCall[1], 50);
  assert.equal(createSibCall[2].test_item_name, 'Drape Lot 99');
  assert.equal(createSibCall[2].lot_no, 'L-9901');
  assert.equal(createSibCall[2].storage_condition, 'Oda sıcaklığı');
  assert.equal(createSibCall[2].draft_token, 'tok-add-sample-99');

  // Re-open Sample 101 drawer so we can verify withdraw test flow on 101
  await act(async () => {
    rootEl.findByProps({ 'data-testid': 'sample-row-101' }).props.onClick();
  });

  // Click Çıkar on test 202
  await act(async () => {
    rootEl.findByProps({ 'data-testid': 'withdraw-test-btn-202' }).props.onClick({ stopPropagation: () => {} });
  });
  const reasonInput = rootEl.findByProps({ 'data-testid': 'withdraw-test-reason-input' });
  await act(async () => {
    reasonInput.props.onChange({ target: { value: 'Müşteri bu testten vazgeçti' } });
  });
  const modalForm = rootEl.findByProps({ 'data-testid': 'withdraw-test-modal' }).findByType('form');
  await act(async () => {
    await modalForm.props.onSubmit({ preventDefault: () => {} });
  });

  const withdrawCall = calls.find(([fn]) => fn === 'withdrawSampleTest');
  assert.ok(withdrawCall, 'withdrawSampleTest should be called');
  assert.equal(withdrawCall[1], 202);
  assert.equal(withdrawCall[2], 'Müşteri bu testten vazgeçti');

  await act(async () => {
    renderer.unmount();
  });
});
