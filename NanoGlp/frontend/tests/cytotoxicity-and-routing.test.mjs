import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.cyto-routing-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'bundle.mjs');

await build({
  stdin: {
    contents: `
      export { default as Planning } from '../src/pages/Planning.jsx';
      export { default as Studies } from '../src/pages/Studies.jsx';
      export { default as StudyRawDataModal } from '../src/components/StudyRawDataModal.jsx';
      export { default as StudyApprovalsPanel } from '../src/components/StudyApprovalsPanel.jsx';
      export { default as CytotoxicityWorkspace, parsePlateWellTokens } from '../src/components/CytotoxicityWorkspace.jsx';
      export { default as api } from '../src/services/api.js';
    `,
    resolveDir: root,
  },
  outfile: entry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'cyto-routing-boundaries',
    setup(builder) {
      builder.onResolve({
        filter: /state\/(AuthContext|PreferencesContext)$|^react-router-dom$|components\/(GanttChart|ConflictAlert|FormManualEntrySheet|SdReportWorkspace)$/,
      }, args => ({ path: args.path, namespace: 'cyto-test' }));
      builder.onLoad({ filter: /.*/, namespace: 'cyto-test' }, ({ path }) => {
        if (path.endsWith('AuthContext')) {
          return {
            contents: `
              export const getUserRoles = (u) => (u && u.roles) || (u && u.role ? [u.role] : ['SYSADMIN']);
              export const useAuth = () => ({
                user: { id: 10, username: 'test_admin', full_name: 'Test Admin', role: 'SYSADMIN', roles: ['SYSADMIN', 'STUDY_DIRECTOR'] },
                roles: ['SYSADMIN', 'STUDY_DIRECTOR'],
                isReadOnly: false,
                hasRole: (...rs) => rs.some(r => ['SYSADMIN', 'STUDY_DIRECTOR'].includes(r)),
                canWriteScreen: () => true,
              });
            `,
          };
        }
        if (path.endsWith('PreferencesContext')) {
          return {
            contents: `
              export const usePreferences = () => ({
                t: (tr) => tr,
                tr: (x) => x,
                lang: 'tr',
                formatStatusBadge: (v) => v,
              });
            `,
          };
        }
        if (path === 'react-router-dom') {
          return {
            contents: `
              export const useLocation = () => ({ pathname: '/planning', search: '', state: null });
              export const useNavigate = () => () => {}; export const useSearchParams = () => [new URLSearchParams(), () => {}];
            `,
          };
        }
        return { contents: 'export default function StubComponent() { return null; }' };
      });
    },
  }],
});

const { Planning, Studies, StudyRawDataModal, parsePlateWellTokens, api } = await import(pathToFileURL(entry));

const text = (node) => {
  if (!node) return '';
  if (typeof node === 'string') return node;
  if (typeof node === 'number') return String(node);
  return (node.children || []).map(text).join('');
};

const IC_READINESS = {
  template_code: 'ISO_10993_23_IC',
  template_version: 'ic-v1',
  standard: 'ISO 10993-23',
  title: 'İntrakütanöz Reaktivite Testi',
  category: 'IN_VIVO',
  lifecycle_status: 'PRODUCTION',
  readiness_status: 'READY',
  schedule_mode: 'FIXED_STANDARD',
  ready: true,
  capabilities: {
    planning_preview: true,
    draft_schedule: true,
    operational_plan_approval: true,
    study_plan_docx: true,
    raw_data_verification: true,
    cytotoxicity_mtt_workspace: false,
    draft_report_docx: true,
    final_report_release: true,
    customer_draft_approval: true,
    sd_ic_workspace: true,
    uses_study_approval_workflow: true,
  },
  blocking_reasons: [],
  pending_confirmations: [],
};

const CYTO_READINESS = {
  template_code: 'ISO_10993_5_CYTO',
  template_version: 'cyto-mtt-v1-draft',
  standard: 'ISO 10993-5',
  title: 'İn Vitro Sitotoksisite (MTT - L929)',
  category: 'IN_VITRO',
  lifecycle_status: 'DRAFT_TEST_MODE',
  readiness_status: 'DRAFT_PENDING_CONFIRMATION',
  schedule_mode: 'DRAFT_PROVISIONAL',
  ready: false,
  capabilities: {
    planning_preview: true,
    draft_schedule: true,
    operational_plan_approval: false,
    study_plan_docx: false,
    raw_data_verification: true,
    cytotoxicity_mtt_workspace: true,
    draft_report_docx: false,
    final_report_release: false,
    customer_draft_approval: false,
    sd_ic_workspace: false,
    uses_study_approval_workflow: true,
  },
  blocking_reasons: ['In Vitro Sitotoksisite taslak modundadır; Word üretimi ve operasyonel onay kapalıdır.'],
  pending_confirmations: [
    { key: 'blank_formula', title: 'Blank ortalama kuralı', description: '48 kuyu vs 4 kenar grup teyidi.', owner: 'ÇY / QA' },
  ],
};

const SENS_READINESS = {
  template_code: 'ISO_10993_10_SENS',
  template_version: 'unready-catalog',
  standard: 'ISO 10993-10',
  title: 'Deri Hassasiyeti (Sensitizasyon — GPMT)',
  category: 'IN_VIVO',
  lifecycle_status: 'NOT_READY',
  readiness_status: 'PROTOCOL_NOT_READY',
  schedule_mode: 'UNAVAILABLE',
  ready: false,
  capabilities: {
    planning_preview: false,
    draft_schedule: false,
    operational_plan_approval: false,
    study_plan_docx: false,
    raw_data_verification: false,
    cytotoxicity_mtt_workspace: false,
    draft_report_docx: false,
    final_report_release: false,
    customer_draft_approval: false,
    sd_ic_workspace: false,
    uses_study_approval_workflow: false,
  },
  blocking_reasons: ['ISO 10993-10 henüz yürütme ve raporlama için hazır değildir.'],
  pending_confirmations: [
    { key: 'protocol_implementation', title: 'ISO 10993-10 kurulum bekliyor', description: 'Şablon henüz aktif değil.', owner: 'Ürün / QA' },
  ],
};

test('Planning switches IC -> CYTO -> unclassified sample -> SENS with zero template leakage and correct readiness gating', async (t) => {
  const prevAdapter = api.defaults.adapter;
  const prevWindow = globalThis.window;
  const prevStorage = globalThis.localStorage;
  globalThis.localStorage = { getItem: () => null };
  globalThis.window = { location: { search: '' }, scrollTo() {}, addEventListener() {}, removeEventListener() {} };

  const icStudy = {
    study_id: 101,
    tracking_sample_id: 1,
    study_code: 'GLP-IC-001',
    title: 'İntrakütanöz Test',
    study_status: 'DRAFT',
    study_director_id: 10,
    study_director_name: 'Test Admin',
    acclimatization_start_date: '2026-12-14',
    template_code: 'ISO_10993_23_IC',
    template_version: 'ic-v1',
    template: { code: 'ISO_10993_23_IC', standard: 'ISO 10993-23', title: 'İntrakütanöz Reaktivite' },
    protocol_readiness: IC_READINESS,
    steps: [{ id: 1, step_order: 1, step_name: 'Adım 1', study_day: 0, planned_start: '2026-12-14T09:00:00', planned_end: '2026-12-14T10:00:00', duration_minutes: 60, assignees: [] }],
    total_new_steps: 1,
    critical_conflicts: 0,
    warning_conflicts: 0,
    total_conflicts: 0,
    conflicts: [],
  };
  const cytoStudy = {
    study_id: 102,
    tracking_sample_id: 2,
    study_code: 'GLP-CYTO-001',
    title: 'Sitotoksisite MTT',
    study_status: 'DRAFT',
    study_director_id: 10,
    study_director_name: 'Test Admin',
    acclimatization_start_date: '2026-12-15',
    template_code: 'ISO_10993_5_CYTO',
    template_version: 'cyto-mtt-v1-draft',
    template: { code: 'ISO_10993_5_CYTO', standard: 'ISO 10993-5', title: 'İn Vitro Sitotoksisite (MTT - L929)' },
    protocol_readiness: CYTO_READINESS,
    steps: [{ id: 2, step_order: 1, step_name: 'Deney Başlangıcı', study_day: 0, planned_start: '2026-12-15T09:00:00', planned_end: '2026-12-15T10:00:00', duration_minutes: 60, assignees: [] }],
    total_new_steps: 1,
    critical_conflicts: 0,
    warning_conflicts: 0,
    total_conflicts: 0,
    conflicts: [],
  };

  const samples = [
    { id: 1, study_code: 'GLP-IC-001', template_code: 'ISO_10993_23_IC', status: 'RECEIVED', scheduled: true, study: { id: 101, status: 'DRAFT' } },
    { id: 2, study_code: 'GLP-CYTO-001', template_code: 'ISO_10993_5_CYTO', status: 'RECEIVED', scheduled: true, study: { id: 102, status: 'DRAFT' } },
    { id: 3, study_code: 'GLP-LEGACY-IC-002', template_code: null, status: 'RECEIVED', scheduled: false },
    { id: 4, study_code: 'GLP-SENS-003', template_code: 'ISO_10993_10_SENS', template_resolution: { status: 'TEMPLATE_NOT_READY', matched_test_label: 'Sensitizasyon' }, status: 'RECEIVED', scheduled: false },
  ];

  api.defaults.adapter = async (config) => {
    const url = config.url || '';
    if (url.includes('/planning/templates')) {
      return {
        status: 200,
        data: {
          default: 'ISO_10993_23_IC',
          templates: [
            { code: 'ISO_10993_23_IC', standard: 'ISO 10993-23', title: 'İntrakütanöz', lifecycle_status: 'PRODUCTION', steps: [], protocol_readiness: IC_READINESS },
            { code: 'ISO_10993_5_CYTO', standard: 'ISO 10993-5', title: 'Sitotoksisite', lifecycle_status: 'DRAFT_TEST_MODE', steps: [], protocol_readiness: CYTO_READINESS },
          ],
          catalog_templates: [
            { code: 'ISO_10993_23_IC', standard: 'ISO 10993-23', title: 'İntrakütanöz', lifecycle_status: 'PRODUCTION', steps: [], protocol_readiness: IC_READINESS },
            { code: 'ISO_10993_5_CYTO', standard: 'ISO 10993-5', title: 'Sitotoksisite', lifecycle_status: 'DRAFT_TEST_MODE', steps: [], protocol_readiness: CYTO_READINESS },
            { code: 'ISO_10993_10_SENS', standard: 'ISO 10993-10', title: 'Sensitizasyon', lifecycle_status: 'NOT_READY', steps: [], protocol_readiness: SENS_READINESS },
          ],
        },
        headers: {},
        config,
      };
    }
    if (url.includes('/personnel')) {
      return { status: 200, data: [{ id: 10, full_name: 'Test Admin', role: 'STUDY_DIRECTOR', is_active: true }], headers: {}, config };
    }
    if (url.includes('/samples')) {
      return { status: 200, data: { items: samples }, headers: {}, config };
    }
    if (url.includes('/planning/calendar')) {
      return { status: 200, data: { studies: [icStudy, cytoStudy], all_steps: [] }, headers: {}, config };
    }
    if (url.includes('/planning/studies/101/schedule')) {
      return { status: 200, data: icStudy, headers: {}, config };
    }
    if (url.includes('/planning/studies/102/schedule')) {
      return { status: 200, data: cytoStudy, headers: {}, config };
    }
    if (url.includes('/planning/preview-schedule')) {
      return { status: 200, data: { is_clean: true, steps: [], conflicts: [], can_approve_immediately: false }, headers: {}, config };
    }
    return { status: 200, data: {}, headers: {}, config };
  };

  let view;
  t.after(async () => {
    await act(async () => { view?.unmount(); });
    api.defaults.adapter = prevAdapter;
    globalThis.window = prevWindow;
    globalThis.localStorage = prevStorage;
  });

  await act(async () => {
    view = create(React.createElement(Planning, { mode: 'planning' }));
  });

  const getTemplateVal = () => view.root.findByProps({ 'data-testid': 'planning-template-select' }).props.value;

  // 1. Initial selection loads IC
  assert.equal(getTemplateVal(), 'ISO_10993_23_IC');
  assert.equal(view.root.findByProps({ 'data-testid': 'planning-download-study-plan-btn' }).props.disabled, false);
  assert.equal(view.root.findByProps({ 'data-testid': 'planning-approve-study-btn' }).props.disabled, false);

  // 2. Switch to CYTO study card -> template switches to ISO_10993_5_CYTO, Word & Approve disabled, banner shown
  await act(async () => {
    view.root.findByProps({ 'data-testid': 'study-card-GLP-CYTO-001' }).props.onClick();
  });
  assert.equal(getTemplateVal(), 'ISO_10993_5_CYTO');
  assert.equal(view.root.findByProps({ 'data-testid': 'planning-download-study-plan-btn' }).props.disabled, true);
  assert.equal(view.root.findByProps({ 'data-testid': 'planning-approve-study-btn' }).props.disabled, true);
  assert.match(text(view.root.findByProps({ 'data-testid': 'planning-result-readiness-banner' })), /DRAFT_PENDING_CONFIRMATION/);

  // 3. An unclassified sample requires a template selection and never inherits CYTO.
  const legacyBtn = view.root.findAllByType('button').find((b) => text(b).includes('GLP-LEGACY-IC-002'));
  assert.ok(legacyBtn, 'Expected GLP-LEGACY-IC-002 button in pending samples');
  await act(async () => { legacyBtn.props.onClick(); });
  assert.equal(getTemplateVal(), '');

  // 4. Switch to unready 3rd catalog test (ISO_10993_10_SENS) -> shows PROTOCOL_NOT_READY banner, zero fallback to IC
  const sensBtn = view.root.findAllByType('button').find((b) => text(b).includes('GLP-SENS-003'));
  assert.ok(sensBtn, 'Expected GLP-SENS-003 button in pending samples');
  await act(async () => { sensBtn.props.onClick(); });
  assert.equal(getTemplateVal(), '');
  const formBanner = view.root.findByProps({ 'data-testid': 'planning-template-blocked-notice' });
  assert.match(text(formBanner), /Sensitizasyon/);
});

test('Studies cards display readiness badges, gate non-production Word downloads, and expose Onaylar button', async (t) => {
  let view;
  t.after(async () => {
    await act(async () => { view?.unmount(); });
  });

  await act(async () => {
    view = create(React.createElement(Studies, {
      studies: [
        { id: 1, study_code: 'IC-01', title: 'Irritasyon', status: 'APPROVED', template_code: 'ISO_10993_23_IC', template_version: 'ic-v1', protocol_readiness: IC_READINESS },
        { id: 2, study_code: 'CYTO-01', title: 'Sitotoksisite', status: 'DRAFT', template_code: 'ISO_10993_5_CYTO', template_version: 'cyto-mtt-v1-draft', protocol_readiness: CYTO_READINESS },
        { id: 3, study_code: 'SENS-01', title: 'Sensitizasyon', status: 'DRAFT', template_code: 'ISO_10993_10_SENS', template_version: 'unready-catalog', protocol_readiness: SENS_READINESS },
      ],
    }));
  });

  // IC enabled
  assert.equal(view.root.findByProps({ 'data-testid': 'study-plan-docx-btn-1' }).props.disabled, false);
  assert.equal(view.root.findByProps({ 'data-testid': 'study-report-docx-btn-1' }).props.disabled, false);
  assert.ok(view.root.findByProps({ 'data-testid': 'study-onaylar-btn-1' }));

  // CYTO gated with visible readiness status
  assert.equal(view.root.findByProps({ 'data-testid': 'study-plan-docx-btn-2' }).props.disabled, true);
  assert.equal(view.root.findByProps({ 'data-testid': 'study-report-docx-btn-2' }).props.disabled, true);
  assert.match(text(view.root.findByProps({ 'data-testid': 'study-card-readiness-2' })), /DRAFT_PENDING_CONFIRMATION/);

  // SENS gated with PROTOCOL_NOT_READY
  assert.equal(view.root.findByProps({ 'data-testid': 'study-plan-docx-btn-3' }).props.disabled, true);
  assert.equal(view.root.findByProps({ 'data-testid': 'study-report-docx-btn-3' }).props.disabled, true);
  assert.match(text(view.root.findByProps({ 'data-testid': 'study-card-readiness-3' })), /PROTOCOL_NOT_READY/);
});

test('StudyRawDataModal renders Cytotoxicity workspace & Approvals tabs cleanly and blocks unready 3rd catalog test', async (t) => {
  const prevAdapter = api.defaults.adapter;
  const prevWindow = globalThis.window;
  const prevStorage = globalThis.localStorage;
  globalThis.localStorage = { getItem: () => null };
  globalThis.window = { addEventListener() {}, removeEventListener() {} };

  api.defaults.adapter = async (config) => {
    const url = config.url || '';
    if (url.includes('/studies/2/raw-verification/overview')) {
      return {
        status: 200,
        data: {
          pilot_protocol_supported: true,
          protocol_readiness: CYTO_READINESS,
          forms: [
            { form_code: 'FM244', title: 'FM.244 Absorbans', ui_status: 'Giriş Bekliyor', counts: { manual_completed: 0, required_total: 4, verified: 0, pending_review: 0 }, scan_batches: [] },
          ],
          reference_forms_pending_confirmation: [
            { form_code: 'FM243', label: 'FM.243 — Mikroskobik Morfoloji Formu', status: 'PENDING_CONFIRMATION', note: 'Teyit bekliyor.' },
          ],
          raw_data_and_scans_complete: false,
          internal_verification_ready: false,
          customer_approval_valid: false,
        },
        headers: {},
        config,
      };
    }
    if (url.includes('/studies/2/raw-verification/review-queue')) {
      return { status: 200, data: { items: [], unmatched_pages: [] }, headers: {}, config };
    }
    if (url.includes('/studies/2/cytotoxicity/workspace')) {
      return {
        status: 200,
        data: {
          study_id: 2,
          study_code: 'CYTO-01',
          template_code: 'ISO_10993_5_CYTO',
          template_version: 'cyto-mtt-v1-draft',
          protocol_readiness: CYTO_READINESS,
          plates: { POLAR: null, APOLAR: null },
          reference_forms_pending_confirmation: [
            { form_code: 'FM243', label: 'FM.243 — Mikroskobik Morfoloji Formu', status: 'PENDING_CONFIRMATION', note: 'Teyit bekliyor.' },
          ],
          morphology_policy: { status: 'PENDING_CONFIRMATION', note: 'Teyit bekliyor.' },
        },
        headers: {},
        config,
      };
    }
    if (url.includes('/studies/2/cytotoxicity/report-data')) {
      return {
        status: 200,
        data: {
          source_policy: 'VERIFIED_ELECTRONIC_RECORDS_ONLY',
          word_export_ready: false,
          morphology: { status: 'PENDING_CONFIRMATION' },
        },
        headers: {},
        config,
      };
    }
    if (url.includes('/studies/2/approvals')) {
      return {
        status: 200,
        data: {
          mode: 'TRACEABLE_WORKFLOW',
          policies: {
            sequence_enforced: false,
            sequence_confirmation_pending: true,
            sponsor_rbac_confirmation_pending: true,
          },
          stages: {
            PLAN_APPROVAL: {
              active_version: 'v1',
              versions: ['v1'],
              all_approved: false,
              steps: [
                { id: 1, role_code: 'STUDY_DIRECTOR', role_label: 'Çalışma Yöneticisi (ÇY)', status: 'PENDING', can_act: true },
                { id: 2, role_code: 'QA', role_label: 'Kalite Güvence (QA)', status: 'PENDING', can_act: false },
                { id: 3, role_code: 'MANAGEMENT', role_label: 'Tesis Yönetimi', status: 'PENDING', can_act: false },
                { id: 4, role_code: 'SPONSOR', role_label: 'Sponsor', status: 'PENDING', can_act: true, rbac_pending_confirmation: true },
              ],
            },
            REPORT_APPROVAL: { active_version: 'v1', versions: ['v1'], all_approved: false, steps: [] },
            CUSTOMER_DISPATCH: { active_version: 'v1', versions: ['v1'], all_approved: false, steps: [] },
          },
        },
        headers: {},
        config,
      };
    }
    if (url.includes('/studies/3/raw-verification/overview')) {
      return {
        status: 200,
        data: {
          pilot_protocol_supported: false,
          protocol_readiness: SENS_READINESS,
          forms: [],
        },
        headers: {},
        config,
      };
    }
    if (url.includes('/studies/3/raw-verification/review-queue')) {
      return { status: 200, data: { items: [], unmatched_pages: [] }, headers: {}, config };
    }
    return { status: 200, data: {}, headers: {}, config };
  };

  let cytoView;
  let sensView;
  t.after(async () => {
    await act(async () => {
      cytoView?.unmount();
      sensView?.unmount();
    });
    api.defaults.adapter = prevAdapter;
    globalThis.window = prevWindow;
    globalThis.localStorage = prevStorage;
  });

  // 1. Cytotoxicity study modal
  await act(async () => {
    cytoView = create(React.createElement(StudyRawDataModal, {
      study: { id: 2, study_code: 'CYTO-01', title: 'Sitotoksisite MTT', template_code: 'ISO_10993_5_CYTO', protocol_readiness: CYTO_READINESS },
      initialView: 'ham_veriler',
      onClose() {},
    }));
  });

  // SD Rapor Alanları (IC-only) is hidden, Onaylar tab is present, reference forms rendered ONCE inside CytotoxicityWorkspace using rf.label (no duplicate!)
  assert.equal(cytoView.root.findAllByProps({ 'data-testid': 'study-tab-sd-alanlari' }).length, 0);
  assert.equal(cytoView.root.findAllByProps({ 'data-testid': 'study-tab-onaylar' }).length, 1);
  assert.equal(cytoView.root.findAllByProps({ 'data-testid': 'cyto-reference-forms-pending' }).length, 0);
  const hamText = text(cytoView.root);
  assert.match(hamText, /FM\.243 — Mikroskobik Morfoloji Formu/);
  assert.equal((hamText.match(/FM\.243 — Mikroskobik Morfoloji Formu/g) || []).length, 1);

  // Switch to Onaylar tab -> shows StudyApprovalsPanel with ÇY/QA/Yönetim/Sponsor
  await act(async () => {
    cytoView.root.findByProps({ 'data-testid': 'study-tab-onaylar' }).props.onClick();
  });
  const approvalsText = text(cytoView.root);
  assert.match(approvalsText, /Çalışma Yöneticisi/);
  assert.match(approvalsText, /Kalite Güvence/);
  assert.match(approvalsText, /Tesis Yönetimi/);
  assert.match(approvalsText, /Sponsor/);

  // Switch to Rapor tab -> shows draft-mode gate & disables Word buttons
  await act(async () => {
    cytoView.root.findByProps({ 'data-testid': 'study-tab-rapor' }).props.onClick();
  });
  assert.ok(cytoView.root.findByProps({ 'data-testid': 'protocol-draft-report-gate' }));
  assert.equal(cytoView.root.findByProps({ 'data-testid': 'download-draft-report-btn' }).props.disabled, true);
  assert.equal(cytoView.root.findByProps({ 'data-testid': 'complete-study-btn' }).props.disabled, true);

  // 2. Unready 3rd catalog test (ISO_10993_10_SENS)
  await act(async () => {
    sensView = create(React.createElement(StudyRawDataModal, {
      study: { id: 3, study_code: 'SENS-01', title: 'Sensitizasyon', template_code: 'ISO_10993_10_SENS', protocol_readiness: SENS_READINESS },
      initialView: 'ham_veriler',
      onClose() {},
    }));
  });
  assert.match(text(sensView.root), /bağlı numune takip kaydı bulunamadı/);
  assert.equal(sensView.root.findAllByProps({ 'data-testid': 'sensitization-source-check' }).length, 0);
  assert.equal(sensView.root.findAllByProps({ 'data-testid': 'study-tab-sd-alanlari' }).length, 0);
});

test('parsePlateWellTokens preserves Turkish decimal commas without splitting them into separate wells', () => {
  assert.deepEqual(parsePlateWellTokens('0,651 0,652 0,648'), ['0.651', '0.652', '0.648']);
  assert.deepEqual(parsePlateWellTokens('0,651; 0,652; 0,648'), ['0.651', '0.652', '0.648']);
  assert.deepEqual(parsePlateWellTokens('0,651, 0,652, 0,648'), ['0.651', '0.652', '0.648']);
  assert.deepEqual(parsePlateWellTokens('0.651, 0.652, 0.648'), ['0.651', '0.652', '0.648']);
  assert.deepEqual(parsePlateWellTokens('0.651,0.652,0.648'), ['0.651', '0.652', '0.648']);
});
