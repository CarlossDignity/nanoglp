import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.report-delivery-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'sample-tracking.mjs');

const apiNames = ['getAcuteForm', 'saveAcuteDigital', 'uploadAcuteSource', 'downloadAcuteSource', 'readAcutePage', 'getAcuteImage',
  'getFm092', 'saveFm092Digital', 'uploadFm092', 'getFm092Image', 'readFm092', 'saveFm092',
  'getSamples', 'getSample', 'createSample', 'updateSample', 'deleteSample', 'planSample',
  'sampleWorkflowAction', 'downloadSampleStudyPlan', 'downloadSampleStudyPlanDocx', 'getSampleDocuments',
  'uploadSampleDocuments', 'downloadTiisTestSource', 'reviewTiisTestMark', 'resetAllOperationalData', 'getNextSampleCode',
];
await build({
  entryPoints: [join(root, '../src/pages/SampleTracking.jsx')],
  outfile: entry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'report-delivery-boundaries',
    setup(b) {
      b.onResolve({ filter: /state\/(AuthContext|PreferencesContext)$|services\/api$|^react-router-dom$/ }, (args) => ({
        path: args.path,
        namespace: 'fixture',
      }));
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => {
        if (path.endsWith('AuthContext')) {
          return {
            contents: `export const getUserRoles = (u) => (Array.isArray(u?.roles) && u.roles.length ? u.roles : (u?.role ? [u.role] : []));
            export const useAuth = () => ({
              user: { id: 1, username: 'admin', role: 'SYSADMIN', roles: ['SYSADMIN'] },
              isReadOnly: false,
              allowedMenus: ['samples', 'planning'],
              hasRole: (...r) => r.includes('SYSADMIN'),
            });`,
          };
        }
        if (path.endsWith('PreferencesContext')) {
          return {
            contents: `export const usePreferences = () => ({ t: (tr) => tr, tr: (s) => s, lang: 'tr', formatStatusBadge: (s) => s });`,
          };
        }
        if (path === 'react-router-dom') {
          return {
            contents: `export const useLocation = () => ({ state: null }); export const useNavigate = () => () => {};`,
          };
        }
        return {
          contents: apiNames.map((n) => `export const ${n} = (...args) => globalThis.rdFixture.request('${n}', args);`).join('\n')
            + '\nexport const extractError = (_, fallback) => fallback; export const extractBlobError = extractError;',
        };
      });
    },
  }],
});

const { default: SampleTracking } = await import(pathToFileURL(entry));
const text = (node) => (!node ? '' : typeof node === 'string' ? node : (node.children || []).map(text).join(''));

test('SampleTracking shows delivered draft 04.12.2026 in Müşteri incelemesinde, empty final, no redundant Step 9 button, and keeps truly overdue draft in red counter', async () => {
  const s75 = {
    id: 75,
    study_code: 'GLP2026-075',
    glp_type: 'GLP',
    test_item_name: 'MERKEN CaHA+HA',
    sponsor_name: 'ELİSA TIBBİ GEREÇLER SAN. A.Ş.',
    study_director_name: 'Ayşe Özgür',
    status: 'ONGOING',
    ongoing_phase: 'CUSTOMER_REVIEW',
    ongoing_phase_label: 'Müşteri incelemesinde',
    is_draft_report_overdue: false,
    is_overdue: false,
    overdue_reasons: [],
    dates: {
      start: '2026-11-06',
      end: '2026-11-30',
      draft_report: '2026-12-04',
      draft_due: null,
      final_report: null,
      final_due: null,
    },
    report_status: {
      draft_delivered: true,
      draft_delivered_date: '2026-12-04',
      draft_delivery_source: 'excel',
      draft_due_date: null,
      is_draft_overdue: false,
      customer_approved: false,
      customer_approved_at: null,
      final_sent: false,
      final_sent_date: null,
      final_due_date: null,
      is_final_overdue: false,
    },
    progress: 6,
    workflow_progress: { done: 6, total: 11, abroad: 0 },
    contacts: [],
    related: [],
    scheduled: false,
    workflow: [
      { no: 9, title: 'Taslak rapor gönderimi', owner: 'Çalışma yöneticisi', kind: 'manual', done: true, done_at: '2026-12-04', done_by: 'Excel kaydı (doğrulandı)', due_date: null, overdue: false, can_edit: false, source: 'excel', state: 'done' },
      { no: 11, title: 'Final rapor gönderimi', owner: 'ÇY · KG · TBY', kind: 'approval', done: false, done_at: null, done_by: null, due_date: null, overdue: false, can_edit: false, state: 'pending', approvals: [] },
    ],
  };
  const s91 = {
    id: 91,
    study_code: 'GLP2026-091',
    glp_type: 'GLP',
    test_item_name: 'Geciken Numune',
    sponsor_name: 'Demo Sponsor',
    study_director_name: 'Ayşe Özgür',
    status: 'ONGOING',
    ongoing_phase: 'IN_REPORTING_QA',
    ongoing_phase_label: 'Rapor / QA Bekliyor',
    is_draft_report_overdue: true,
    is_overdue: true,
    overdue_reasons: ['Taslak rapor gecikti (son tarih 03.12.2026)'],
    dates: { start: '2026-11-20', end: '2026-11-30', draft_report: null, draft_due: '2026-12-03', final_report: null, final_due: null },
    report_status: { draft_delivered: false, draft_delivered_date: null, draft_due_date: '2026-12-03', is_draft_overdue: true, customer_approved: false, final_sent: false, final_sent_date: null },
    progress: 3,
    workflow_progress: { done: 3, total: 11, abroad: 0 },
    contacts: [],
    related: [],
    scheduled: false,
    workflow: [],
  };

  globalThis.rdFixture = {
    request: async (name) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: [s75, s91],
            summary: {
              expected: 0, planned: 0, planned_unscheduled: 0, ongoing: 2,
              ongoing_in_experiment: 0, ongoing_in_reporting: 1, ongoing_in_customer_review: 1,
              ongoing_overdue_draft: 1, overdue: 1, completed: 0, cancelled: 0, total: 2,
              by_study_director: [],
            },
            permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true },
          },
        };
      }
      if (name === 'getSample') return { data: s75 };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      throw new Error(`Unexpected API call: ${name}`);
    },
  };

  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const pageText = text(view.root);
    assert.match(text(view.root.findByProps({ 'data-testid': 'pending-action-OVERDUE_DRAFT' })), /Taslak raporu geciken1/);
    assert.equal(view.root.findAllByProps({ 'data-testid': 'subphase-pill-OVERDUE_DRAFT' }).length, 0);
    assert.equal(view.root.findAllByProps({ 'data-testid': 'subphase-pill-CUSTOMER_REVIEW' }).length, 0);

    const ongoingBtn = view.root.findAllByType('button').find((b) => text(b).startsWith('Devam eden'));
    assert.ok(ongoingBtn);
    await act(async () => { ongoingBtn.props.onClick(); });
    assert.match(text(view.root.findByProps({ 'data-testid': 'subphase-pill-CUSTOMER_REVIEW' })), /Müşteri İncelemesinde\(1\)/);

    const row75 = view.root.findAllByType('tr').find((r) => text(r).includes('GLP2026-075'));
    assert.ok(row75);
    assert.match(text(row75), /Müşteri incelemesinde/);
    assert.doesNotMatch(text(row75), /Gecikmiş/);

    const row91 = view.root.findAllByType('tr').find((r) => text(r).includes('GLP2026-091'));
    assert.ok(row91);
    assert.match(text(row91), /Gecikmiş/);

    await act(async () => { row75.props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });
    const drawerText = text(view.root);
    assert.match(drawerText, /04\.12\.2026 · Teslim edildi/);
    assert.doesNotMatch(drawerText, /07\.12\.2026/);
    assert.doesNotMatch(drawerText, /08\.12\.2026/);
    const step9 = view.root.findByProps({ 'data-testid': 'workflow-step-9' });
    assert.match(text(step9), /Excel kaydı \(doğrulandı\) · 04\.12\.2026/);
    assert.doesNotMatch(text(step9), /Tamamlandı olarak işaretle/);
  } finally {
    view.unmount();
  }
});

test('Draft date editor preselects future=planned, past=actual (switchable to planned), requires explicit choice for today, and displays late/early variance', async () => {
  const s81 = {
    id: 81,
    study_code: 'GLP2026-081',
    glp_type: 'GLP',
    test_item_name: 'Vakum Yardımlı Abdomen Kapama Seti',
    sponsor_name: 'DB Medikal',
    study_director_name: 'Ayşe Özgür',
    status: 'ONGOING',
    ongoing_phase: 'IN_EXPERIMENT',
    ongoing_phase_label: 'Deney Sürüyor',
    is_draft_report_overdue: false,
    is_overdue: false,
    overdue_reasons: [],
    reference_today: '2026-12-08',
    sample_permissions: { can_edit_draft_report_dates: true },
    dates: { start: '2026-11-11', end: '2026-12-12', draft_report: null, draft_due: '2026-12-15', final_report: null, final_due: null },
    report_status: {
      draft_delivered: false,
      draft_delivered_date: null,
      draft_due_date: '2026-12-15',
      draft_delivery_variance_days: null,
      draft_delivery_variance_label: null,
      is_draft_overdue: false,
      customer_approved: false,
      final_sent: false,
      final_sent_date: null,
    },
    progress: 5,
    workflow_progress: { done: 5, total: 11, abroad: 0 },
    contacts: [],
    related: [],
    scheduled: false,
    workflow: [],
  };
  const updatedPayloads = [];
  let current81 = s81;

  globalThis.rdFixture = {
    request: async (name, args) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: [current81],
            reference_today: '2026-12-08',
            summary: {
              expected: 0, planned: 0, planned_unscheduled: 0, ongoing: 1,
              ongoing_in_experiment: 1, ongoing_in_reporting: 0, ongoing_in_customer_review: 0,
              ongoing_overdue_draft: 0, overdue: 0, completed: 0, cancelled: 0, total: 1,
              by_study_director: [],
            },
            permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true, can_edit_draft_report_dates: true },
          },
        };
      }
      if (name === 'getSample') return { data: current81 };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'updateSample') {
        updatedPayloads.push(args[1]);
        if (args[1].draft_report_entry_type === 'actual') {
          current81 = {
            ...current81,
            dates: { ...current81.dates, draft_report: args[1].draft_report_entry_date, draft_due: '2026-12-15' },
            report_status: {
              ...current81.report_status,
              draft_delivered: true,
              draft_delivered_date: args[1].draft_report_entry_date,
              draft_due_date: '2026-12-15',
              draft_delivery_variance_days: 2,
              draft_delivery_variance_label: '2 gün geç',
            },
          };
        } else {
          current81 = {
            ...current81,
            dates: { ...current81.dates, draft_due: args[1].draft_report_entry_date },
            report_status: { ...current81.report_status, draft_due_date: args[1].draft_report_entry_date },
          };
        }
        return { data: current81 };
      }
      throw new Error(`Unexpected API call: ${name}`);
    },
  };

  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row81 = view.root.findAllByType('tr').find((r) => text(r).includes('GLP2026-081'));
    await act(async () => { row81.props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });

    const openBtn = view.root.findAllByType('button').find((b) => text(b).includes('Taslak tarihi gir'));
    assert.ok(openBtn, 'Taslak tarihi gir button should be visible');
    await act(async () => { openBtn.props.onClick(); });

    const dateInput = view.root.findByProps({ 'data-testid': 'draft-report-date-input' });
    const radioPlanned = () => view.root.findByProps({ 'data-testid': 'draft-type-planned' });
    const radioActual = () => view.root.findByProps({ 'data-testid': 'draft-type-actual' });
    const saveBtn = () => view.root.findAllByType('button').find((b) => text(b).trim() === 'Kaydet');

    // 1. Future date (2026-12-15 > 2026-12-08) -> planned preselected, actual disabled
    await act(async () => { dateInput.props.onChange({ target: { value: '2026-12-15' } }); });
    assert.equal(radioPlanned().props.checked, true);
    assert.equal(radioActual().props.checked, false);
    assert.equal(radioActual().props.disabled, true);
    assert.equal(saveBtn().props.disabled, false);

    // 2. Today (2026-12-08 === 2026-12-08) -> neither preselected, prompt visible, Save disabled until user picks
    await act(async () => { dateInput.props.onChange({ target: { value: '2026-12-08' } }); });
    assert.equal(radioPlanned().props.checked, false);
    assert.equal(radioActual().props.checked, false);
    assert.equal(radioActual().props.disabled, false);
    assert.ok(view.root.findByProps({ 'data-testid': 'draft-today-prompt' }));
    assert.equal(saveBtn().props.disabled, true);

    // 3. Past date (2026-12-03 < 2026-12-08) -> actual preselected, but user can switch to planned (target) and save!
    await act(async () => { dateInput.props.onChange({ target: { value: '2026-12-03' } }); });
    assert.equal(radioActual().props.checked, true);
    assert.equal(radioPlanned().props.checked, false);
    await act(async () => { radioPlanned().props.onChange(); });
    assert.equal(radioPlanned().props.checked, true);
    assert.match(text(view.root.findByProps({ 'data-testid': 'draft-entry-preview' })), /03\.12\.2026 → Planlanan gönderim/);
    await act(async () => { saveBtn().props.onClick(); });
    assert.deepEqual(updatedPayloads[0], { draft_report_entry_date: '2026-12-03', draft_report_entry_type: 'planned' });

    // 4. Re-open and save actual delivery -> both planned target (15.12.2026) and variance badge (2 gün geç) visible!
    const openBtn2 = view.root.findAllByType('button').find((b) => text(b).includes('Taslak tarihi gir'));
    await act(async () => { openBtn2.props.onClick(); });
    const dateInput2 = view.root.findByProps({ 'data-testid': 'draft-report-date-input' });
    await act(async () => { dateInput2.props.onChange({ target: { value: '2026-12-07' } }); });
    assert.equal(view.root.findByProps({ 'data-testid': 'draft-type-actual' }).props.checked, true);
    await act(async () => { saveBtn().props.onClick(); });
    assert.deepEqual(updatedPayloads[1], { draft_report_entry_date: '2026-12-07', draft_report_entry_type: 'actual' });
    assert.match(text(view.root), /15\.12\.2026/);
    assert.match(text(view.root.findByProps({ 'data-testid': 'draft-variance-badge' })), /2 gün geç/);
  } finally {
    view.unmount();
  }
});

test('Overdue draft counter matches clicked rows across GLP, Non-GLP, status and search without secretly forcing ONGOING (080 & NGLP-008), and 067/065 show separate payment hold & conflict', async () => {
  const s080 = {
    id: 18, study_code: 'GLP2026-080', glp_type: 'GLP', test_item_name: 'Abdomen Seti',
    sponsor_name: 'DB Medikal', study_director_name: 'Ezgi Nur AKIN',
    status: 'PLANNED', ongoing_phase: null, ongoing_phase_label: null,
    is_draft_report_overdue: true, is_overdue: true,
    overdue_reasons: ['Taslak rapor gecikti (son tarih 21.01.2026)'],
    dates: { start: '2026-12-10', end: '2026-01-18', draft_report: null, draft_due: '2026-01-21', final_report: null, final_due: null },
    report_status: { draft_delivered: false, draft_due_date: '2026-01-21', is_draft_overdue: true, customer_approved: false, final_payment_hold: false, delivery_note_conflict: false, final_sent: false },
    progress: 2, workflow_progress: { done: 2, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false, workflow: [],
  };
  const sNglp8 = {
    id: 99, study_code: 'NGLP-2026-008', glp_type: 'NON-GLP', test_item_name: 'Non-GLP Numune',
    sponsor_name: 'Sponsor', study_director_name: 'Ezgi Nur AKIN',
    status: 'PLANNED', ongoing_phase: null, ongoing_phase_label: null,
    is_draft_report_overdue: true, is_overdue: true,
    overdue_reasons: ['Taslak rapor gecikti (son tarih 29.06.2026)'],
    dates: { start: null, end: '2026-06-26', draft_report: null, draft_due: '2026-06-29', final_report: null, final_due: null },
    report_status: { draft_delivered: false, draft_due_date: '2026-06-29', is_draft_overdue: true, customer_approved: false, final_payment_hold: false, delivery_note_conflict: false, final_sent: false },
    progress: 1, workflow_progress: { done: 1, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false, workflow: [],
  };
  const s067 = {
    id: 28, study_code: 'GLP2026-067', glp_type: 'GLP', test_item_name: 'Test 67',
    sponsor_name: 'Sponsor 67', study_director_name: 'Ezgi Nur AKIN',
    status: 'ONGOING', ongoing_phase: 'CUSTOMER_REVIEW', ongoing_phase_label: 'Müşteri incelemesinde',
    is_draft_report_overdue: false, is_overdue: false, overdue_reasons: [],
    sample_note: 'Ödemenin tamamlanmasının ardından önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır.',
    dates: { start: '2026-10-28', end: '2026-11-05', draft_report: '2026-11-10', draft_due: null, final_report: null, final_due: null },
    report_status: {
      draft_delivered: true, draft_delivered_date: '2026-11-10', draft_delivery_source: 'user_confirmed',
      draft_due_date: null, is_draft_overdue: false, customer_approved: false,
      final_payment_hold: true, final_payment_hold_source: 'user_confirmed',
      final_payment_hold_note: 'Kullanıcı teyidi: Taslak 10.11.2026 tarihinde gönderildi, final ödeme bekliyor.',
      delivery_note_conflict: false, note_conflict_resolved: true, note_conflict_confirmed_by: 'Yiğit Kadir',
      source_note_excerpt: 'Ödemenin tamamlanmasının ardından önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır.',
      final_sent: false, final_sent_date: null,
    },
    progress: 5, workflow_progress: { done: 5, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false, workflow: [],
  };
  const s065 = {
    id: 29, study_code: 'GLP2026-065', glp_type: 'GLP', test_item_name: 'Test 65',
    sponsor_name: 'Sponsor 65', study_director_name: 'Ezgi Nur AKIN',
    status: 'ONGOING', ongoing_phase: 'CONFIRMATION_PENDING', ongoing_phase_label: 'Satış teyidi bekleniyor',
    is_draft_report_overdue: false, is_overdue: false, overdue_reasons: [],
    sample_note: 'Ödemenin tamamlanmasının ardından önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır.',
    sample_permissions: { can_confirm_sales_delivery: true, can_confirm_sd_qa_delivery: false },
    dates: { start: '2026-10-28', end: '2026-11-05', draft_report: null, draft_due: null, final_report: null, final_due: null },
    report_status: {
      draft_delivered: false, draft_delivered_date: null, draft_delivery_source: null,
      excel_unconfirmed_draft_date: '2026-11-10',
      draft_due_date: null, is_draft_overdue: false, customer_approved: false,
      final_payment_hold: false, delivery_note_conflict: true, delivery_note_conflict_owner: 'SALES',
      delivery_note_conflict_reason: 'Excel U taslak tarihi (10.11.2026) ile kaynak notu çelişiyor — Satış teyidi bekleniyor.',
      source_note_excerpt: 'Ödemenin tamamlanmasının ardından önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır.',
      final_sent: false, final_sent_date: null,
    },
    progress: 4, workflow_progress: { done: 4, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false,
    workflow: [
      { no: 7, title: 'Deney başladı', owner: 'ÇY', kind: 'auto_or_manual', done: true, state: 'done', marker: null },
      { no: 9, title: 'Taslak rapor gönderildi', owner: 'ÇY', kind: 'auto_or_manual', done: false, state: 'current', status_note: 'Teyit bekliyor · Excel U: 10.11.2026 (Satış teyidi gerekli)' },
    ],
  };

  globalThis.rdFixture = {
    request: async (name, args) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: [s080, sNglp8, s067, s065],
            reference_today: '2026-12-08',
            summary: {
              expected: 0, planned: 2, planned_unscheduled: 2, ongoing: 2,
              ongoing_in_experiment: 0, ongoing_in_reporting: 0, ongoing_in_customer_review: 2,
              ongoing_overdue_draft: 2, overdue: 2, completed: 0, cancelled: 0, total: 4,
              by_study_director: [],
            },
            permissions: { can_view_sales: true, can_edit_sales: true, can_view_trm: true, can_view_planning: true, can_edit_draft_report_dates: true },
          },
        };
      }
      if (name === 'getSample') return { data: args[0] === 28 ? s067 : s065 };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      throw new Error(`Unexpected API call: ${name}`);
    },
  };

  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const overduePill = () => view.root.findByProps({ 'data-testid': 'pending-action-OVERDUE_DRAFT' });
    const bodyRows = () => view.root.findAllByType('tr').slice(1);
    const findBtn = (label) => view.root.findAllByType('button').find((b) => text(b).startsWith(label));

    // 1. Default: Bekleyen Aksiyonlar shows 2, clicking opens BOTH PLANNED studies (080 & NGLP-008) — NOT secretly forced to ONGOING!
    assert.match(text(overduePill()), /2$/);
    await act(async () => { overduePill().props.onClick(); });
    const codesAll = bodyRows().map((r) => text(r));
    assert.equal(codesAll.length, 2);
    assert.ok(codesAll.some((t) => t.includes('GLP2026-080')));
    assert.ok(codesAll.some((t) => t.includes('NGLP-2026-008')));

    // 2. GLP filter -> count shows 1, table shows ONLY GLP2026-080
    await act(async () => { findBtn('GLP').props.onClick(); });
    assert.match(text(overduePill()), /1$/);
    assert.equal(bodyRows().length, 1);
    assert.match(text(bodyRows()[0]), /GLP2026-080/);

    // 3. Non-GLP filter -> count shows 1, table shows ONLY NGLP-2026-008
    await act(async () => { findBtn('Non-GLP').props.onClick(); });
    assert.match(text(overduePill()), /1$/);
    assert.equal(bodyRows().length, 1);
    assert.match(text(bodyRows()[0]), /NGLP-2026-008/);

    // 4. Reset GLP to Tümü and search "080" -> count updates to 1 and clicking opens exact 1 row
    await act(async () => { findBtn('Tümü').props.onClick(); });
    await act(async () => { findBtn('Tüm Durumlar').props.onClick(); });
    const searchInput = view.root.findByProps({ type: 'search' });
    await act(async () => { searchInput.props.onChange({ target: { value: '080' } }); });
    assert.match(text(overduePill()), /1$/);
    await act(async () => { searchInput.props.onChange({ target: { value: '' } }); });

    // 6. Inspect 067 drawer -> draft 10.11.2026 + Müşteri incelemesinde + Final ödeme bekliyor + raw note preserved
    const row67 = bodyRows().find((r) => text(r).includes('GLP2026-067'));
    await act(async () => { row67.props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });
    assert.match(text(view.root), /10\.11\.2026 · Teslim edildi/);
    assert.ok(view.root.findByProps({ 'data-testid': 'drawer-payment-hold-badge' }));
    assert.match(text(view.root.findByProps({ 'data-testid': 'final-payment-hold-box' })), /Ham kaynak notu \(korunur\)/);

    // 7. Inspect 065 drawer -> zero self-contradiction (NO doğrulanmış/Müşteri incelemesinde alongside Teyit bekliyor!)
    const row65 = bodyRows().find((r) => text(r).includes('GLP2026-065'));
    await act(async () => { row65.props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });
    const conflictDrawerText = text(view.root);
    assert.match(text(view.root.findByProps({ 'data-testid': 'delivery-note-conflict-box' })), /Satış teyidi bekleniyor/);
    assert.doesNotMatch(conflictDrawerText, /doğrulandı/);
    assert.doesNotMatch(view.root.findByProps({ 'data-testid': 'drawer-ongoing-phase' }).children.join(''), /Müşteri incelemesinde/);
  } finally {
    view.unmount();
  }
});

test('Counter parity across manager clicks & KPI cards, 037 SD/QA conflict routing, 041 final-only payment hold, 080 date warning, and no -Bekliyor on done steps', async () => {
  const sOpen1 = {
    id: 101, study_code: 'GLP2026-041', glp_type: 'GLP', test_item_name: 'PRP Syringe',
    sponsor_name: 'T-LAB', study_director_name: 'Ezgi Nur AKIN',
    status: 'ONGOING', ongoing_phase: 'CUSTOMER_REVIEW', ongoing_phase_label: 'Müşteri incelemesinde',
    is_draft_report_overdue: false, is_overdue: false, overdue_reasons: [],
    contract_commitment_date: '2026-11-10', contract_deadline_status: 'PASSED_WHILE_AWAITING_PAYMENT',
    contract_deadline_passed_while_payment_hold: true, is_contract_deadline_exceeded: false,
    dates: { start: '2026-09-11', end: '2026-09-25', draft_report: '2026-10-23', draft_due: null, final_report: null, final_due: null },
    report_status: {
      draft_delivered: true, draft_delivered_date: '2026-10-23', draft_delivery_source: 'excel',
      draft_delivery_source_label: 'Excel U kaydı', final_payment_hold: true, final_payment_hold_source: 'source_note',
      delivery_note_conflict: false, customer_approved: false, final_sent: false,
      source_note_excerpt: 'Ödemenin tamamlanmasının ardından Final rapor müşteri ile paylaşılacaktır.',
    },
    progress: 6, workflow_progress: { done: 6, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false,
    workflow: [
      { no: 7, title: 'Deney başladı', owner: 'ÇY', kind: 'auto_or_manual', done: true, state: 'done', marker: '-' },
      { no: 9, title: 'Taslak rapor gönderildi', owner: 'ÇY', kind: 'auto_or_manual', done: true, state: 'done', done_at: '2026-10-23', done_by: 'Excel U kaydı' },
    ],
  };
  const sOpen2 = {
    id: 102, study_code: 'GLP2026-037', glp_type: 'GLP', test_item_name: 'HME Filtre',
    sponsor_name: 'Plasti-med', study_director_name: 'Ezgi Nur AKIN',
    status: 'ONGOING', ongoing_phase: 'CONFIRMATION_PENDING', ongoing_phase_label: 'ÇY / QA teyidi bekleniyor',
    is_draft_report_overdue: false, is_overdue: true, overdue_reasons: ['Sözleşme termini aşılıyor (Taahhüt: 28.10.2026)'],
    contract_commitment_date: '2026-10-28', contract_deadline_status: 'EXCEEDED',
    contract_deadline_passed_while_payment_hold: false, is_contract_deadline_exceeded: true,
    payment_status: 'Ödeme yapıldı.',
    sample_permissions: { can_confirm_sales_delivery: false, can_confirm_sd_qa_delivery: true },
    dates: { start: '2026-09-10', end: '2026-09-21', draft_report: null, draft_due: null, final_report: null, final_due: null },
    report_status: {
      draft_delivered: false, draft_delivered_date: null, excel_unconfirmed_draft_date: '2026-10-19',
      final_payment_hold: false, delivery_note_conflict: true, delivery_note_conflict_owner: 'SD_QA',
      source_note_excerpt: 'Son düzenlemeler sonrası önce taslak rapor ardından final rapor müşteri ile paylaşılacaktır.',
      customer_approved: false, final_sent: false,
    },
    progress: 5, workflow_progress: { done: 5, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false,
    workflow: [
      { no: 9, title: 'Taslak rapor gönderildi', owner: 'ÇY', kind: 'auto_or_manual', done: false, state: 'current', status_note: 'Teyit bekliyor · Excel U: 19.10.2026 (ÇY / QA teyidi gerekli)' },
      { no: 10, title: 'Ödeme durumu', owner: 'Satış', kind: 'manual', done: true, state: 'done', payment_status: 'Ödeme yapıldı.', done_by: 'Ödeme durumu (Ödeme yapıldı.)' },
    ],
  };
  const sDoneClosed = {
    id: 103, study_code: 'GLP2026-010', glp_type: 'GLP', test_item_name: 'Kapalı Kayıt',
    sponsor_name: 'Demo', study_director_name: 'Ezgi Nur AKIN',
    status: 'COMPLETED', ongoing_phase: null, is_draft_report_overdue: false, is_overdue: false, overdue_reasons: [],
    dates: { start: '2026-03-01', end: '2026-03-10', draft_report: '2026-03-12', final_report: '2026-03-20' },
    report_status: { draft_delivered: true, draft_delivered_date: '2026-03-12', final_sent: true, final_sent_date: '2026-03-20' },
    progress: 11, workflow_progress: { done: 11, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false, workflow: [],
  };
  const s080Warn = {
    id: 104, study_code: 'GLP2026-080', glp_type: 'GLP', test_item_name: 'Abdomen Seti',
    sponsor_name: 'DB Medikal', study_director_name: 'Ayşe Özgür',
    status: 'PLANNED', ongoing_phase: null, is_draft_report_overdue: false, is_overdue: false, overdue_reasons: [],
    date_inconsistency_warnings: ['Tarih tutarsızlığı: Test bitiş tarihi (18.01.2026), başlangıç tarihinden (10.12.2026) önce.'],
    dates: { start: '2026-12-10', end: '2026-01-18', draft_report: null, draft_due: null },
    report_status: { draft_delivered: false, final_sent: false, date_inconsistency_warnings: ['Tarih tutarsızlığı: Test bitiş tarihi (18.01.2026), başlangıç tarihinden (10.12.2026) önce.'] },
    progress: 2, workflow_progress: { done: 2, total: 11, abroad: 0 }, contacts: [], related: [], scheduled: false, workflow: [],
  };

  globalThis.rdFixture = {
    request: async (name, args) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: [sOpen1, sOpen2, sDoneClosed, s080Warn],
            reference_today: '2026-12-08',
            summary: {
              expected: 0, planned: 1, planned_unscheduled: 1, ongoing: 2,
              ongoing_in_experiment: 0, ongoing_in_reporting: 0, ongoing_in_customer_review: 1, ongoing_confirmation_pending: 1,
              ongoing_overdue_draft: 0, overdue: 1, completed: 1, cancelled: 0, total: 4,
              by_study_director: [
                { name: 'Ezgi Nur AKIN', open_count: 2 },
                { name: 'Ayşe Özgür', open_count: 1 },
              ],
            },
            permissions: { can_view_sales: true, can_edit_sales: false, can_view_trm: true, can_view_planning: true, can_confirm_sd_qa_delivery: true },
          },
        };
      }
      if (name === 'getSample') {
        const found = [sOpen1, sOpen2, sDoneClosed, s080Warn].find((x) => x.id === args[0]);
        return { data: found };
      }
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      throw new Error(`Unexpected API call: ${name}`);
    },
  };

  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const bodyRows = () => view.root.findAllByType('tr').slice(1);
    // Select Ezgi Study Director via custom FilterDropdown -> shows Ezgi's 3 studies (2 ongoing + 1 completed) and updates KPI cards in exact parity!
    await act(async () => { view.root.findByProps({ 'data-testid': 'study-director-filter' }).props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'study-director-filter-option-ezgi nur akin' }).props.onClick(); });
    assert.equal(bodyRows().length, 3);
    // KPI card "Devam Eden Çalışma" matches Ezgi's 2 ongoing rows; "Planlanan Çalışma" shows 0 under Ezgi filter!
    assert.match(text(view.root.findByProps({ 'data-testid': 'kpi-card-ongoing' })), /2/);
    assert.match(text(view.root.findByProps({ 'data-testid': 'kpi-card-planned' })), /0/);

    // Reset Ezgi filter via inline clear button and open 041 drawer -> Excel U kaydı + Contract Passed + Final payment hold + no - Bekliyor on done Step 7
    await act(async () => { view.root.findByProps({ 'data-testid': 'clear-study-director-filter' }).props.onClick({ stopPropagation() {} }); });
    await act(async () => { bodyRows().find((r) => text(r).includes('GLP2026-041')).props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });
    assert.match(text(view.root), /Excel U kaydı/);
    assert.match(text(view.root.findByProps({ 'data-testid': 'drawer-contract-passed-payment-badge' })), /Sözleşme tarihi geçti \(Ödeme bekleniyor\)/);
    assert.doesNotMatch(text(view.root.findByProps({ 'data-testid': 'lab-lifecycle-steps' })), /- Bekliyor/);

    // Open 037 drawer -> SD/QA conflict box without payment-hold button, Step 10 done, Step 9 waiting
    await act(async () => { bodyRows().find((r) => text(r).includes('GLP2026-037')).props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });
    const box37Text = text(view.root.findByProps({ 'data-testid': 'delivery-note-conflict-box' }));
    assert.match(box37Text, /ÇY \/ QA teyidi bekleniyor/);
    assert.match(box37Text, /Taslak gönderildi \(revizyon tamamlandı\)/);
    assert.doesNotMatch(box37Text, /Final ödeme bekliyor/);

    // Open 080 drawer -> date inconsistency banner displayed cleanly
    await act(async () => { bodyRows().find((r) => text(r).includes('GLP2026-080')).props.onClick(); });
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });
    assert.match(text(view.root.findByProps({ 'data-testid': 'drawer-date-inconsistency-warning' })), /Test bitiş tarihi \(18\.01\.2026\)/);
  } finally {
    view.unmount();
  }
});
