import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';

import {
  formatTentativeMonthRange,
  getDefaultDrawerTab,
} from '../src/utils/labDrawerHelpers.js';

const root = dirname(fileURLToPath(import.meta.url));
const srcDir = join(root, '..', 'src');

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
