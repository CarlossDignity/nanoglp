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

const apiNames = [
  'getSamples', 'getSample', 'createSample', 'updateSample', 'deleteSample', 'planSample',
  'sampleWorkflowAction', 'downloadSampleStudyPlan', 'downloadSampleStudyPlanDocx', 'getSampleDocuments',
  'uploadSampleDocuments', 'resetAllOperationalData', 'getNextSampleCode',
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
    assert.match(pageText, /Taslak Raporu Geciken\(1\)/);
    assert.match(pageText, /Müşteri İncelemesinde\(1\)/);

    const row75 = view.root.findAllByType('tr').find((r) => text(r).includes('GLP2026-075'));
    assert.ok(row75);
    assert.match(text(row75), /Müşteri incelemesinde/);
    assert.doesNotMatch(text(row75), /Gecikmiş/);

    const row91 = view.root.findAllByType('tr').find((r) => text(r).includes('GLP2026-091'));
    assert.ok(row91);
    assert.match(text(row91), /Gecikmiş/);

    await act(async () => { row75.props.onClick(); });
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
