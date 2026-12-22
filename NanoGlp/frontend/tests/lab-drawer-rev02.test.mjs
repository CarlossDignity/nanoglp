import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mkdtemp, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { after, test } from 'node:test';
import { build } from 'esbuild';
import React from 'react';
import { act, create } from 'react-test-renderer';

import {
  formatTentativeMonthRange,
  getDefaultDrawerTab,
} from '../src/utils/labDrawerHelpers.js';

const root = dirname(fileURLToPath(import.meta.url));
const srcDir = join(root, '..', 'src');
const tempDir = await mkdtemp(join(root, '.lab-drawer-rev02-'));
after(() => rm(tempDir, { recursive: true, force: true }));
const bundleOut = join(tempDir, 'rev02-components.mjs');

await build({
  stdin: {
    contents: `export { default as SalesOpsWorkflow } from '../src/components/SalesOpsWorkflow.jsx';
      export { default as LabOpsWorkflow } from '../src/components/LabOpsWorkflow.jsx';`,
    resolveDir: root,
  },
  outfile: bundleOut,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'rev02-ui-boundaries',
    setup(b) {
      b.onResolve({ filter: /services\/api$/ }, (args) => ({ path: args.path, namespace: 'stub' }));
      b.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: `export const extractError = (_, fb) => fb; export const extractBlobError = extractError;`,
      }));
    },
  }],
});
const { SalesOpsWorkflow, LabOpsWorkflow } = await import(pathToFileURL(bundleOut));
const textOf = (node) => (!node ? '' : typeof node === 'string' ? node : (node.children || []).map(textOf).join(''));

test('formatTentativeMonthRange formats YYYY-MM into Turkish MM.YYYY ranges cleanly', () => {
  assert.equal(formatTentativeMonthRange('2027-02', '2027-05'), '02.2027 – 05.2027');
  assert.equal(formatTentativeMonthRange('2027-03', '2027-03'), '03.2027');
  assert.equal(formatTentativeMonthRange('2027-02', null), '02.2027');
  assert.equal(formatTentativeMonthRange(null, null), null);
  assert.equal(formatTentativeMonthRange('02.2027', '05.2027'), '02.2027 – 05.2027');
});

test('getDefaultDrawerTab selects role-smart default tab for Sales, Edirne roles, child tests, and SYSADMIN', () => {
  // Child test record always defaults to lab tab
  assert.equal(
    getDefaultDrawerTab({
      user: { role: 'SALES', roles: ['SALES'] },
      sample: { id: 12, parent_sample_id: 10 },
    }),
    'lab',
  );

  // Sales users on root always default to sales tab
  assert.equal(
    getDefaultDrawerTab({
      user: { role: 'SALES', roles: ['SALES'] },
      sample: { id: 10, parent_sample_id: null },
      salesOps: { pending_action_count: 0 },
      labOps: { pending_action_count: 2 },
    }),
    'sales',
  );

  // Edirne roles default to lab tab when no pending Tab 1 action
  assert.equal(
    getDefaultDrawerTab({
      user: { role: 'GLP_LAB_MANAGER', roles: ['GLP_LAB_MANAGER'] },
      sample: { id: 10, parent_sample_id: null },
      salesOps: { pending_action_count: 0 },
      labOps: { pending_action_count: 1 },
    }),
    'lab',
  );

  // Edirne role with pending Tab 1 action (e.g. Emine Step 05 or Koray Step 08/09) and 0 Tab 2 actions opens sales tab
  assert.equal(
    getDefaultDrawerTab({
      user: { role: 'TRM_KABUL', roles: ['TRM_KABUL'] },
      sample: { id: 10, parent_sample_id: null },
      salesOps: { pending_action_count: 1 },
      labOps: { pending_action_count: 0 },
    }),
    'sales',
  );

  // Study Director defaults to lab tab when lab actions exist
  assert.equal(
    getDefaultDrawerTab({
      user: { role: 'STUDY_DIRECTOR', roles: ['STUDY_DIRECTOR'] },
      sample: { id: 10, parent_sample_id: null },
      salesOps: { pending_action_count: 0 },
      labOps: { pending_action_count: 1 },
    }),
    'lab',
  );

  // SYSADMIN defaults to sales on root
  assert.equal(
    getDefaultDrawerTab({
      user: { role: 'SYSADMIN', roles: ['SYSADMIN'] },
      sample: { id: 10, parent_sample_id: null },
    }),
    'sales',
  );
});

test('SalesOpsWorkflow.jsx hides Step 05 for sales, splits cargo photos, auto-dates Edirne receipt, and supports Step 10 payment gate', () => {
  const src = readFileSync(join(srcDir, 'components', 'SalesOpsWorkflow.jsx'), 'utf8');
  assert.match(src, /visible_in_stepper\s*!==\s*false/, 'Must hide Step 05 when visible_in_stepper === false');
  assert.match(src, /shipment_photo_inside/, 'Must have Kargo İç Görsel upload slot');
  assert.match(src, /shipment_photo_outside/, 'Must have Kargo Dış Görsel upload slot');
  assert.match(src, /sales-ops-edirne-receipt-btn/, 'Must expose one-click auto-dated Edirne receipt button');
  assert.doesNotMatch(src, /s09Form\.edirne_receipt_date/, 'Must NOT render manual date input for Edirne receipt');
  assert.match(src, /payment_completed:\s*true/, 'Must support explicit payment_completed: true in Step 10');
  assert.match(src, /step05_action/, 'Must support per-test monthly Step 05 actions (assign_sd / submit_months / approve / return)');
});

test('LabOpsWorkflow.jsx implements Steps 11-16 with Emine-only Step 13 (3+1 docs) and Koray Steps 15-16', () => {
  const src = readFileSync(join(srcDir, 'components', 'LabOpsWorkflow.jsx'), 'utf8');
  assert.match(src, /can_manage_animal_order/, 'Must strictly gate Step 13 on can_manage_animal_order');
  assert.match(src, /animal_delivery_doc/, 'Must include Hayvan Teslim Belgesi');
  assert.match(src, /animal_suitability_doc/, 'Must include Hayvan Uygunluk Belgesi');
  assert.match(src, /animal_disinfection_doc/, 'Must include Dezenfeksiyon Belgesi');
  assert.match(src, /animal_issue_report_doc/, 'Must include conditional 4th Sorun/Hasar Tutanağı');
  assert.match(src, /HAS_ISSUE/, 'Must support HAS_ISSUE toggle');
  assert.match(src, /ethics_approval_doc/, 'Must support Step 12 Ethics approval PDF upload');
  assert.match(src, /draft_customer_approval_doc/, 'Must support Step 15B customer draft approval proof upload');
  assert.match(src, /lab-ops-step-15-send/, 'Must render Koray Draft Report Sent button');
  assert.match(src, /lab-ops-step-16-dispatch/, 'Must render Koray Final Report Dispatched button');
});

test('SampleTracking.jsx renders two-tab drawer and persistent read-only Tahmini Analiz Dönemi pill', () => {
  const src = readFileSync(join(srcDir, 'pages', 'SampleTracking.jsx'), 'utf8');
  assert.match(src, /drawer-tab-sales/, 'Must render Tab 1 Satış & Sevkiyat');
  assert.match(src, /drawer-tab-lab/, 'Must render Tab 2 Laboratuvar & Raporlama');
  assert.match(src, /drawer-tentative-period-pill/, 'Must render persistent read-only Tahmini Analiz Dönemi pill');
  assert.match(src, /<LabOpsWorkflow/, 'Must mount LabOpsWorkflow inside Tab 2');
});

test('Planning.jsx uses planning.lab_manager_approve for Emine approval and supports requestScheduleRevision', () => {
  const src = readFileSync(join(srcDir, 'pages', 'Planning.jsx'), 'utf8');
  assert.match(src, /planning\.lab_manager_approve/, 'Must gate operational plan approval on planning.lab_manager_approve');
  assert.match(src, /requestScheduleRevision/, 'Must wire Emine Tarih Revizyonu İste action');
  assert.match(src, /schedule_review/, 'Must render Emine revision note banner');
});

test('SalesOpsWorkflow Step 05 real component contract: renders SD dropdown, AWAITING_SD_DATES badge, submit & Emine approve controls', async () => {
  const submitted = [];
  const step05Payload = {
    workflow_mode: 'rev02',
    rev02_enforced: true,
    overall_status: 'STEP_05',
    current_step: '05',
    completed_steps: 4,
    total_steps: 10,
    revision: 7,
    cancelled: null,
    can_early_cancel: false,
    permissions: { step_05: true, step_05_assign_sd: true, step_05_sd_dates: true },
    files: {},
    ocr_documents: [],
    steps: [
      {
        key: '05',
        no: '05',
        role_label: 'GLP Lab Müdürü ↔ ÇY',
        title: 'Ay Bazlı Tahmini Analiz Dönemi',
        desc: 'Test bazlı dönem',
        status: 'active',
        done: false,
        locked: false,
        post_locked: false,
        can_act: true,
        can_assign_sd: true,
        can_sd_submit: true,
        can_approve_months: true,
        visible_in_stepper: true,
        data: {
          available_study_directors: [
            { id: 11, full_name: 'Ezgi Nur Akın' },
            { id: 12, full_name: 'Ayşe Özgür' },
          ],
          tentative_start_month: '2027-02',
          tentative_end_month: '2027-05',
          tentative_start_month_tr: '02.2027',
          tentative_end_month_tr: '05.2027',
          test_periods: [
            {
              sample_id: 201,
              test_label: 'İntrakütanöz Reaktivite · ISO 10993-23',
              assigned_sd_id: 11,
              assigned_sd_name: 'Ezgi Nur Akın',
              tentative_start_month: '2027-02',
              tentative_end_month: '2027-03',
              tentative_start_month_tr: '02.2027',
              tentative_end_month_tr: '03.2027',
              status: 'AWAITING_SD_DATES',
              can_submit_months: true,
              can_approve: false,
              return_reason: null,
            },
            {
              sample_id: 202,
              test_label: 'Sensitizasyon · ISO 10993-10',
              assigned_sd_id: 12,
              assigned_sd_name: 'Ayşe Özgür',
              tentative_start_month: '2027-02',
              tentative_end_month: '2027-05',
              tentative_start_month_tr: '02.2027',
              tentative_end_month_tr: '05.2027',
              status: 'PENDING_APPROVAL',
              can_submit_months: false,
              can_approve: true,
              return_reason: null,
            },
          ],
        },
      },
    ],
    sample_snapshot: { id: 200, request_code: 'TLP2026-200', glp_type: 'GLP' },
  };
  const client = {
    getSampleSalesOps: async () => ({ data: step05Payload }),
    submitSalesOpsStep: async (...args) => {
      submitted.push(args);
      return { data: step05Payload };
    },
    extractError: (_, fb) => fb,
  };
  let view;
  await act(async () => {
    view = create(React.createElement(SalesOpsWorkflow, { sample: { id: 200, request_code: 'TLP2026-200' }, client }));
  });
  try {
    const card201 = view.root.findByProps({ 'data-testid': 'sales-ops-step-05-test-201' });
    assert.match(textOf(card201), /ÇY Ay Girişi Bekliyor/);
    const select201 = card201.findByType('select');
    const optLabels = select201.findAllByType('option').map((o) => textOf(o));
    assert.ok(optLabels.includes('Ezgi Nur Akın'), 'SD dropdown must populate from step.data.available_study_directors');
    assert.ok(optLabels.includes('Ayşe Özgür'));
    const startInput = card201.findByProps({ 'data-testid': 'sales-ops-step-05-start-201' });
    assert.equal(startInput.props.disabled, false);
    const submitBtn = card201.findByProps({ 'data-testid': 'sales-ops-step-05-submit-201' });
    await act(async () => submitBtn.props.onClick());
    assert.equal(submitted[0][2].step05_action, 'submit_months');
    assert.equal(submitted[0][2].target_sample_id, 201);

    const card202 = view.root.findByProps({ 'data-testid': 'sales-ops-step-05-test-202' });
    const approveBtn = card202.findByProps({ 'data-testid': 'sales-ops-step-05-approve-202' });
    await act(async () => approveBtn.props.onClick());
    assert.equal(submitted[1][2].step05_action, 'approve');
    assert.equal(submitted[1][2].target_sample_id, 202);
  } finally {
    view.unmount();
  }
});

test('LabOpsWorkflow Step 14 gates official Study Plan sign buttons strictly per role (can_sign_official_cy / kg)', async () => {
  const labPayload = {
    sample_id: 301,
    root_sample_id: 300,
    is_container_only: false,
    rev02_enforced: true,
    facility_today: '2026-12-22',
    revision: 4,
    completed_steps: 3,
    total_steps: 5,
    pending_action_count: 1,
    permissions: { can_manage_animal_order: false },
    steps: [
      {
        key: '14',
        no: '14',
        role_label: 'ÇY → Lab Müdürü',
        title: 'Gerçek Çalışma Planlama',
        desc: 'Plan',
        done: false,
        locked: false,
        state: 'active',
        can_act: true,
        data: {
          study_id: 77,
          study_code: 'GLP2026-301',
          study_status: 'DRAFT',
          official_plan_signatures: { CY: null, KG: null, done: false },
          can_sign_official_cy: true,
          can_sign_official_kg: false,
          can_plan_draft: true,
          can_approve_schedule: false,
        },
      },
    ],
  };
  const client = {
    getSampleLabOps: async () => ({ data: labPayload }),
    extractError: (_, fb) => fb,
  };
  let view;
  await act(async () => {
    view = create(
      React.createElement(LabOpsWorkflow, {
        sample: { id: 301, study_code: 'GLP2026-301' },
        client,
        onLegacyWorkflowAction: async () => {},
      }),
    );
  });
  try {
    const signButtons = view.root.findAllByType('button').filter((b) => textOf(b) === 'İmzala');
    assert.equal(signButtons.length, 1, 'Only CY should get İmzala button when can_sign_official_cy=true & can_sign_official_kg=false');
  } finally {
    view.unmount();
  }
});
