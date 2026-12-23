import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.tiis-ocr-ui-'));
after(() => rm(temp, { recursive: true, force: true }));

const trackingEntry = join(temp, 'tracking.mjs');
const apiNames = ['getAcuteForm', 'saveAcuteDigital', 'uploadAcuteSource', 'downloadAcuteSource', 'readAcutePage', 'getAcuteImage',
  'getFm092', 'saveFm092Digital', 'uploadFm092', 'getFm092Image', 'readFm092', 'saveFm092',
  'getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample',
  'deleteSample', 'resetAllOperationalData', 'sampleWorkflowAction', 'confirmRequestedTests',
  'downloadSampleStudyPlan', 'uploadSampleDocuments', 'downloadTiisTestSource', 'reviewTiisTestMark',
  'getSampleSalesOps', 'getSampleLabOps',
];
await build({
  entryPoints: [join(root, '../src/pages/SampleTracking.jsx')],
  outfile: trackingEntry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'tracking-boundaries',
    setup(b) {
      b.onResolve({ filter: /services\/api$|state\/AuthContext$|^react-router-dom$/ }, args => ({ path: args.path, namespace: 'fixture' }));
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({
        contents: path.endsWith('AuthContext')
          ? 'export const getUserRoles = user => user?.roles || [user?.role]; export const useAuth = () => globalThis.tiisTrackingFixture.auth;'
          : path === 'react-router-dom'
            ? 'export const useLocation = () => ({}); export const useNavigate = () => (...args) => { globalThis.tiisTrackingFixture.routes.push(args); };'
            : apiNames.map(name => `export const ${name} = (...args) => globalThis.tiisTrackingFixture.request('${name}', args);`).join('\n')
              + '\nexport const extractError = (_, fallback) => fallback; export const extractBlobError = extractError;',
      }));
    },
  }],
});

const planningEntry = join(temp, 'planning.mjs');
await build({
  stdin: {
    contents: `export { default as Planning } from '../src/pages/Planning.jsx';
      export { default as api } from '../src/services/api.js';`,
    resolveDir: root,
  },
  outfile: planningEntry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'planning-boundaries',
    setup(b) {
      b.onResolve({ filter: /state\/AuthContext$|^react-router-dom$/ }, args => ({ path: args.path, namespace: 'fixture' }));
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({
        contents: path.endsWith('AuthContext')
          ? 'export const getUserRoles = user => user?.roles || [user?.role]; export const useAuth = () => ({ user: { id: 5 }, isReadOnly: false, role: "ADMIN", hasRole: () => true });'
          : 'export const useLocation = () => ({ search: "", state: globalThis.tiisPlanningLocationState || null }); export const useNavigate = () => () => {};',
      }));
    },
  }],
});

const { default: SampleTracking } = await import(pathToFileURL(trackingEntry));
const { Planning, api: planningApi } = await import(pathToFileURL(planningEntry));

const text = (node) => (node?.children || []).map(c => (typeof c === 'string' ? c : text(c))).join('');

const DRAPE_TWO_TESTS = [
  {
    name: 'İrritasyon Testi',
    sub_method: 'Deri Maruziyeti',
    standard: 'ISO 10993-23',
    display_label: 'İrritasyon Testi – Deri Maruziyeti · ISO 10993-23',
    source_page: 3,
    mark_status: 'CHECKED',
    template_ready: false,
    status: 'TEMPLATE_NOT_READY',
    status_label: 'Planlama şablonu hazır değil',
  },
  {
    name: 'Sensitizasyon Testi',
    sub_method: null,
    standard: 'ISO 10993-10',
    display_label: 'Sensitizasyon Testi · ISO 10993-10',
    source_page: 3,
    mark_status: 'CHECKED',
    template_ready: false,
    status: 'TEMPLATE_NOT_READY',
    status_label: 'Planlama şablonu hazır değil',
  },
];

test('confirms two TIIS tests and opens one under the shared study code', async () => {
  const base = { id: 82, study_code: 'GLP2026-082', status: 'PLANNED', dates: {}, contacts: [], workflow: [], related: [] };
  const imported = { ...base, id: 59, study_code: 'GLP2026-059', requested_analysis: 'İn Vitro Sitotoksisite Testi' };
  const child = {
    ...base, id: 93, study_code: 'TEST-INTERNAL', display_study_code: base.study_code, parent_sample_id: base.id,
    requested_test_label: DRAPE_TWO_TESTS[0].display_label, status_label: 'Planlanan',
    template_resolution: { status: 'TEMPLATE_NOT_READY' },
  };
  const second = { ...child, id: 94, requested_test_label: DRAPE_TWO_TESTS[1].display_label };
  let parent = { ...base, requested_tests_confirmation_token: 'current-token', document_requested_tests: DRAPE_TWO_TESTS };
  let confirmation;
  globalThis.tiisTrackingFixture = {
    auth: { allowedMenus: ['samples', 'planning'], user: { username: 'admin', role: 'ADMIN' } },
    routes: [],
    request: async (name, args) => {
      if (name === 'getSamples') return { data: { items: [parent, imported], permissions: { can_view_planning: true, can_plan: true } } };
      if (name === 'getSample') return { data: args[0] === child.id ? child : parent };
      if (name === 'confirmRequestedTests') {
        confirmation = args;
        parent = { ...base, request_only: true, test_records: [child, second], document_requested_tests: DRAPE_TWO_TESTS };
        return { data: parent };
      }
      return { data: {} };
    },
  };
  let component;
  await act(async () => { component = create(React.createElement(SampleTracking)); });
  const rowFor = (code) => component.root.findAllByType('tr').find(node => node.props.onClick && text(node).includes(code));
  const parentLink = rowFor(base.study_code);
  assert.ok(parentLink);
  const parentRowText = () => text(rowFor(base.study_code));
  assert.ok(parentRowText().includes(DRAPE_TWO_TESTS[0].display_label));
  assert.equal(text(component.root.findByProps({ 'data-testid': `collapsed-extra-tests-${base.id}` })), '+1');
  assert.ok(text(rowFor(imported.study_code)).includes(imported.requested_analysis));
  const search = component.root.findByProps({ type: 'search' });
  await act(async () => { search.props.onChange({ target: { value: 'Sensitizasyon' } }); });
  assert.ok(rowFor(base.study_code));
  assert.equal(rowFor(imported.study_code), undefined);
  await act(async () => { search.props.onChange({ target: { value: '' } }); });
  await act(async () => { await rowFor(base.study_code).props.onClick(); });
  const confirm = component.root.findAllByType('button').find(node => text(node) === 'Talep edilen testleri onayla');
  await act(async () => { await confirm.props.onClick(); });
  assert.deepEqual(confirmation, [base.id, 'current-token']);
  const childRowsText = component.root.findAllByProps({ 'data-testid': `child-sample-row-${child.id}` }).concat(
    component.root.findAllByProps({ 'data-testid': `child-sample-row-${second.id}` }),
  ).map(text).join(' ');
  assert.ok(childRowsText.includes(DRAPE_TWO_TESTS[0].display_label));
  assert.ok(childRowsText.includes(DRAPE_TWO_TESTS[1].display_label));
  const firstTest = component.root.findAllByType('button').find(node => text(node).startsWith(child.requested_test_label));
  await act(async () => { await firstTest.props.onClick(); });
  assert.match(text(component.root), /Ana numune kaydına dön/);
  assert.doesNotMatch(text(component.root), /TEST-INTERNAL/);
  await act(async () => component.unmount());
});

test('drawer shows Çalışma Bilgileri -> Belgeden Okunan Testler after upload and across reload, and Section C is read-only SD-only', async () => {
  let currentSample = {
    id: 82,
    study_code: 'GLP2026-082',
    status: 'PLANNED',
    template_code: null,
    dates: {},
    contacts: [],
    related: [],
    workflow: [],
    progress: 0,
    study_director_name: null,
    document_requested_tests: [],
    template_resolution: {
      status: 'UNSET',
      label: 'Belirlenmedi',
      matched_template_code: null,
      can_plan: true,
    },
  };

  const f = globalThis.tiisTrackingFixture = {
    auth: { allowedMenus: ['samples', 'planning'], user: { username: 'admin', role: 'ADMIN' } },
    routes: [],
    calls: [],
    request: async (name, args) => {
      f.calls.push({ name, args });
      if (name === 'getSamples') {
        return {
          data: {
            items: [currentSample],
            study_directors: ['Ezgi Nur AKIN', 'Ayşe Özgür'],
            templates: [{ code: 'ISO_10993_23_IC', label: 'ISO 10993-23 — İntrakütanöz Reaktivite', cage_count: 3 }],
            permissions: {
              can_view_sales: true,
              can_view_trm: true,
              can_view_planning: true,
              can_assign_planning: true,
              can_upload_documents: true,
              can_plan: true,
            },
          },
        };
      }
      if (name === 'getSample') return { data: currentSample };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'getSampleLabOps') {
        return {
          data: {
            revision: 1,
            enforced: false,
            container_only: false,
            current_step: '14',
            completed_steps: 0,
            total_steps: 6,
            steps: [
              { key: '11', no: '11', title: 'TRM', state: 'pending', done: false, locked: false, visible: true, data: {} },
              { key: '14', no: '14', title: 'Çalışma Planlama', state: 'active', done: false, locked: false, visible: true, data: { study_director_name: currentSample.study_director_name } },
            ],
          },
        };
      }
      if (name === 'getSampleSalesOps') {
        return {
          data: {
            revision: 1,
            workflow_mode: 'rev01',
            overall_status: 'STEP_02',
            current_step: '02',
            completed_steps: 1,
            total_steps: 11,
            cancelled: null,
            can_early_cancel: false,
            permissions: { sales: true, tby: false, sales_support: false, lab_manager: false, receiving: false, admin: true },
            files: {},
            ocr_documents: [],
            sample_snapshot: currentSample,
            steps: [
              { key: '01', no: '01', role_label: 'Satış Sorumlusu', title: 'Teklif', desc: '', done: true, locked: false, status: 'done', can_act: false, data: { done: true } },
              { key: '02', no: '02', role_label: 'Satış Sorumlusu', title: 'TIIS OCR', desc: '', done: false, locked: false, status: 'active', can_act: true, data: {} },
            ],
          },
        };
      }
      if (name === 'uploadSampleDocuments') {
        currentSample = {
          ...currentSample,
          template_code: null,
          document_requested_tests: DRAPE_TWO_TESTS,
          template_resolution: {
            status: 'CONFIRMATION_REQUIRED',
            label: 'Çalışma eşleşmesi teyit bekliyor',
            matched_template_code: null,
            reason: 'Belgede 2 seçili test bulunuyor ve bu çalışma kaydıyla tekil eşleşme sağlanamadı.',
            can_plan: false,
            checked_count: 2,
            unclear_count: 0,
          },
        };
        return {
          data: {
            documents: [{ id: 1, filename: 'DRAPE.pdf', ok: true, category_label: 'Test Maddesi Bilgi Formu (TIIS)' }],
            ok_count: 1,
            failed_count: 0,
            applied: [],
            differences: [],
            propagated_to: [],
            requested_tests: DRAPE_TWO_TESTS,
            template_resolution: currentSample.template_resolution,
            sample: currentSample,
          },
        };
      }
      if (name === 'updateSample') {
        currentSample = { ...currentSample, ...args[1] };
        return { data: currentSample };
      }
      throw new Error(`Unexpected request: ${name}`);
    },
  };

  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    await act(async () => { await view.root.findAllByType('tr').find(r => r.props.onClick).props.onClick(); });

    // Upload PDF via file input
    const fileInput = view.root.findAllByType('input').find(i => i.props.type === 'file');
    assert.ok(fileInput, 'file upload input should exist');
    await act(async () => {
      await fileInput.props.onChange({ target: { files: [{ name: 'DRAPE.pdf' }], value: '' } });
    });

    // Immediately displays exact 2 rows in Çalışma Bilgileri -> Belgeden Okunan Testler
    const studyInfoSection = view.root.findAllByType('section').find(s =>
      s.findAllByType('h4').some(h => text(h).includes('Çalışma Bilgileri'))
    );
    assert.ok(studyInfoSection, 'Çalışma Bilgileri section must be rendered');
    assert.match(text(studyInfoSection), /Belgeden Okunan Testler/);
    const rows = view.root.findAllByProps({ 'data-testid': 'document-requested-test-row' });
    assert.equal(rows.length, 2);
    assert.match(text(rows[0]), /İrritasyon Testi – Deri Maruziyeti · ISO 10993-23/);
    assert.match(text(rows[1]), /Sensitizasyon Testi · ISO 10993-10/);

    // Switch to Laboratuvar & Raporlama tab to inspect Step 14 (LabOpsWorkflow)
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });

    // Step 14 template field is read-only and does NOT bind ISO_10993_23_IC
    const secCReadonly = view.root.findByProps({ 'data-testid': 'lab-ops-step-14-template-info' });
    assert.match(text(secCReadonly), /Çalışma eşleşmesi teyit bekliyor/);
    assert.doesNotMatch(text(secCReadonly), /ISO_10993_23_IC/);

    // Clicking ÇY ata opens ONLY Study Director select (NO Test şablonu select!)
    const step14 = view.root.findByProps({ 'data-testid': 'lab-ops-step-14' });
    const assignBtn = step14.findByProps({ 'data-testid': 'lab-ops-step-14-assign-sd-btn' });
    assert.ok(assignBtn, 'Step 14 should have ÇY ata button');
    await act(async () => { assignBtn.props.onClick(); });
    const selects = step14.findAllByType('select');
    assert.equal(selects.length, 1, 'Only Çalışma Yöneticisi select should appear in Step 14 edit mode');
    await act(async () => { selects[0].props.onChange({ target: { value: 'Ezgi Nur AKIN' } }); });
    const saveBtn = step14.findByProps({ 'data-testid': 'lab-ops-step-14-sd-save' });
    await act(async () => { await saveBtn.props.onClick(); });

    const putCall = f.calls.find(c => c.name === 'updateSample');
    assert.ok(putCall);
    assert.deepEqual(putCall.args[1], { study_director_name: 'Ezgi Nur AKIN' });
    assert.equal('template_code' in putCall.args[1], false);
  } finally {
    view.unmount();
  }

  // Reload simulation: mount fresh component and reopen drawer -> exact 2 rows persist
  let view2;
  await act(async () => { view2 = create(React.createElement(SampleTracking)); });
  try {
    await act(async () => { await view2.root.findAllByType('tr').find(r => r.props.onClick).props.onClick(); });
    const rowsAfterReload = view2.root.findAllByProps({ 'data-testid': 'document-requested-test-row' });
    assert.equal(rowsAfterReload.length, 2);
    assert.match(text(rowsAfterReload[0]), /İrritasyon Testi – Deri Maruziyeti · ISO 10993-23/);
    assert.match(text(rowsAfterReload[1]), /Sensitizasyon Testi · ISO 10993-10/);
  } finally {
    view2.unmount();
  }
});

test('Planning does not preselect ISO_10993_23_IC for unready or ambiguous samples, while keeping active Irritation working', async () => {
  const unreadySample = {
    id: 82,
    study_code: 'GLP2026-082',
    status: 'PLANNED',
    template_code: null,
    study_director_name: 'Ezgi Nur AKIN',
    dates: {},
    template_resolution: {
      status: 'CONFIRMATION_REQUIRED',
      label: 'Çalışma eşleşmesi teyit bekliyor',
      matched_template_code: null,
      reason: 'Belgede 2 seçili test bulunuyor.',
      can_plan: false,
    },
  };
  const activeIcSample = {
    id: 83,
    study_code: 'GLP2026-083',
    status: 'PLANNED',
    template_code: 'ISO_10993_23_IC',
    study_director_name: 'Ezgi Nur AKIN',
    dates: { start: '2029-02-05' },
    template_resolution: {
      status: 'MATCHED_ACTIVE',
      label: 'ISO 10993-23 — İntrakütanöz Reaktivite Testi',
      matched_template_code: 'ISO_10993_23_IC',
      can_plan: true,
    },
  };

  globalThis.tiisPlanningLocationState = { sampleToPlan: unreadySample };
  globalThis.localStorage = { getItem: () => 'tok' };
  globalThis.window = { location: { search: '' } };

  planningApi.defaults.adapter = async (config) => {
    if (config.url === '/planning/templates') {
      return {
        data: {
          default: 'ISO_10993_23_IC',
          templates: [{ code: 'ISO_10993_23_IC', standard: 'ISO 10993-23', title: 'İntrakütanöz Reaktivite', steps: [] }],
        },
        status: 200, statusText: 'OK', headers: {}, config,
      };
    }
    if (config.url === '/personnel/') {
      return { data: [{ id: 5, full_name: 'Ezgi Nur AKIN', role: 'STUDY_DIRECTOR', is_active: true }], status: 200, statusText: 'OK', headers: {}, config };
    }
    if (config.url === '/samples') {
      return { data: { items: [unreadySample, activeIcSample] }, status: 200, statusText: 'OK', headers: {}, config };
    }
    if (config.url === '/planning/calendar') {
      return { data: { studies: [], all_steps: [], default_focus_date: '2026-12-09', default_focus_week: '2026-12-07' }, status: 200, statusText: 'OK', headers: {}, config };
    }
    throw new Error(`Unexpected call: ${config.url}`);
  };

  let view;
  await act(async () => { view = create(React.createElement(Planning)); });
  try {
    const tplSelect = view.root.findByProps({ id: 'template' });
    assert.equal(tplSelect.props.value, '', 'Ambiguous/unready sample must NOT preselect ISO_10993_23_IC');
    const emptyOpt = tplSelect.findAllByType('option').find(o => o.props.value === '');
    assert.ok(emptyOpt, 'Template select must render explicit empty option when unmatched');
    assert.match(text(view.root), /Çalışma eşleşmesi teyit bekliyor/);
    const saveDraftBtn = view.root.findAllByType('button').find(b => text(b).includes('Taslak Olarak Kaydet'));
    assert.equal(Boolean(saveDraftBtn.props.disabled), true);

    // Switching to exact-matched Irritation sample selects ISO_10993_23_IC and enables save
    const icBtn = view.root.findAllByType('button').find(b => text(b).includes('GLP2026-083'));
    await act(async () => { icBtn.props.onClick(); });
    assert.equal(view.root.findByProps({ id: 'template' }).props.value, 'ISO_10993_23_IC');
    assert.equal(Boolean(view.root.findAllByType('button').find(b => text(b).includes('Taslak Olarak Kaydet')).props.disabled), false);

    // Switching BACK to blocked sample clears templateCode to '' and disables preview & save
    const backBtn = view.root.findAllByType('button').find(b => text(b).includes('GLP2026-082'));
    await act(async () => { backBtn.props.onClick(); });
    assert.equal(view.root.findByProps({ id: 'template' }).props.value, '');
    assert.equal(Boolean(view.root.findAllByType('button').find(b => text(b).includes('Uygunluğu Önizle')).props.disabled), true);
    assert.equal(Boolean(view.root.findAllByType('button').find(b => text(b).includes('Taslak Olarak Kaydet')).props.disabled), true);
  } finally {
    globalThis.tiisPlanningLocationState = null;
    await act(async () => { view.unmount(); });
  }
});

test('read-only QA role sees Çalışma Bilgileri with UNCLEAR badge and TEMPLATE_NOT_READY Section C', async () => {
  const sample = {
    id: 84,
    study_code: 'GLP2026-084',
    status: 'PLANNED',
    template_code: null,
    dates: {},
    contacts: [],
    related: [],
    workflow: [],
    progress: 0,
    document_requested_tests: [
      {
        name: 'İrritasyon Testi',
        sub_method: 'İntrakütanöz',
        standard: 'ISO 10993-23',
        display_label: 'İrritasyon Testi – İntrakütanöz · ISO 10993-23',
        source_page: 3,
        mark_status: 'UNCLEAR',
        template_ready: false,
      },
    ],
    template_resolution: {
      status: 'TEMPLATE_NOT_READY',
      label: 'Planlama şablonu hazır değil',
      matched_test_label: 'İrritasyon Testi – Deri Maruziyeti · ISO 10993-23',
      matched_template_code: null,
      can_plan: false,
    },
  };
  globalThis.tiisTrackingFixture = {
    auth: { allowedMenus: ['samples'], user: { username: 'qa', role: 'QA' } },
    routes: [],
    calls: [],
    request: async (name) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: [sample],
            permissions: {
              can_view_sales: true,
              can_view_trm: true,
              can_view_planning: true,
              can_assign_planning: false,
              can_upload_documents: false,
              can_plan: false,
            },
          },
        };
      }
      if (name === 'getSample') return { data: sample };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'getSampleLabOps') {
        return {
          data: {
            revision: 1,
            enforced: false,
            container_only: false,
            current_step: '14',
            completed_steps: 0,
            total_steps: 6,
            steps: [
              { key: '14', no: '14', title: 'Çalışma Planlama', state: 'active', done: false, locked: false, visible: true, data: {} },
            ],
          },
        };
      }
      throw new Error(`Unexpected request: ${name}`);
    },
  };

  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    await act(async () => { await view.root.findAllByType('tr').find(r => r.props.onClick).props.onClick(); });
    const rows = view.root.findAllByProps({ 'data-testid': 'document-requested-test-row' });
    assert.equal(rows.length, 1);
    assert.match(text(rows[0]), /İşaret okunamadı · Teyit bekliyor/);
    await act(async () => { view.root.findByProps({ 'data-testid': 'drawer-tab-lab' }).props.onClick(); });
    const secCReadonly = view.root.findByProps({ 'data-testid': 'lab-ops-step-14-template-info' });
    assert.match(text(secCReadonly), /İrritasyon Testi – Deri Maruziyeti · ISO 10993-23/);
    assert.match(text(secCReadonly), /Planlama şablonu hazır değil/);
  } finally {
    view.unmount();
  }
});
