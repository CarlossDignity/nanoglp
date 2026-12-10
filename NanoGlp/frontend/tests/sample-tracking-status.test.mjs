import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

// Full production screen/drawer: only HTTP, auth and navigation are test doubles.
const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.sample-status-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'tracking.mjs');
const apiNames = ['getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample',
  'deleteSample', 'resetAllOperationalData', 'sampleWorkflowAction', 'confirmRequestedTests',
  'downloadSampleStudyPlan', 'downloadSampleTrackingExcel', 'uploadSampleDocuments', 'downloadTiisTestSource', 'reviewTiisTestMark'];
await build({ stdin: {
  contents: `export { default } from '../src/pages/SampleTracking.jsx';
    export { PreferencesProvider, ThemeLanguageControls } from '../src/state/PreferencesContext.jsx';`,
  resolveDir: root,
}, outfile: entry,
  bundle: true, platform: 'node', format: 'esm', packages: 'external', define: { 'import.meta.env': '{}' },
  jsx: 'automatic', jsxImportSource: 'tracking-i18n',
  plugins: [{ name: 'tracking-boundaries', setup(b) {
    b.onResolve({ filter: /^tracking-i18n\/jsx-runtime$/ }, () => ({
      path: join(root, '../src/i18n/jsx-runtime.js'), namespace: 'tracking-i18n',
    }));
    b.onLoad({ filter: /.*/, namespace: 'tracking-i18n' }, async ({ path }) => ({
      contents: await readFile(path, 'utf8'), resolveDir: dirname(path), loader: 'js',
    }));
    b.onResolve({ filter: /services\/api$|state\/AuthContext$|^react-router-dom$/ }, args => ({ path: args.path, namespace: 'fixture' }));
    b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({ contents:
      path.endsWith('AuthContext') ? 'export const getUserRoles = user => user.roles || [user.role]; export const useAuth = () => globalThis.trackingFixture.auth;'
        : path === 'react-router-dom' ? `export const useLocation = () => ({});
            export const useNavigate = () => (...args) => globalThis.trackingFixture.routes.push(args);`
        : apiNames.map(name => `export const ${name} = (...args) => globalThis.trackingFixture.request('${name}', args);`).join('\n')
          + '\nexport const extractError = (_, fallback) => fallback; export const extractBlobError = extractError;' }));
  } }],
});
const { default: SampleTracking, PreferencesProvider, ThemeLanguageControls } = await import(pathToFileURL(entry));
const text = node => node.children.map(c => typeof c === 'string' ? c : text(c)).join('');
function approval(no, signed) {
  return { no, title: no === 6 ? 'Çalışma planının onayı' : 'Final rapor gönderimi', owner: no === 6 ? 'ÇY / KG' : 'ÇY / KG / TBY', kind: 'approval',
    done: signed, state: signed ? 'done' : 'current', approvals: (no === 6 ? ['ÇY', 'KG'] : ['ÇY', 'KG', 'TBY']).map((label, i) => ({
      key: String(i), label, full: label, signed, by: signed ? `Kayıtlı İmza ${label}` : null,
      at: signed ? (i === 0 ? '2026-11-04T22:30:00' : '2026-11-05T10:00:00') : null,
      ...(i === 0 ? { signed_on: signed ? '2026-11-05' : null } : {}), can_sign: false,
    })) };
}
async function open({ study = { id: 19, status: 'DRAFT', has_schedule: true }, signed = false, final = false, menus = ['samples', 'planning'], permissions = { can_plan: true, can_view_planning: true } } = {}) {
  const sample = { id: 9, study_code: 'GLP-TEST-9', status: final ? 'COMPLETED' : 'PLANNED', dates: {},
    progress: Number(signed) + Number(final), contacts: [], related: [], study, scheduled: study?.has_schedule === true,
    workflow: [approval(6, signed), approval(11, final)] };
  const before = structuredClone(sample);
  const f = globalThis.trackingFixture = { auth: { allowedMenus: menus }, routes: [], calls: [], request: async (name, args) => {
    f.calls.push({ name, args });
    if (name === 'getSamples') return { data: { items: [sample], permissions } };
    if (name === 'getSample') return { data: sample };
    if (name === 'getSampleDocuments') return { data: { documents: [] } };
    throw new Error(`Unexpected request: ${name}`);
  } };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  await act(async () => { await view.root.findAllByType('tr').find(row => row.props.onClick).props.onClick(); });
  return { view, sample, before, f };
}
const operational = view => text(view.root.findByProps({ 'data-testid': 'operational-study-status' }));

test('an unscheduled sample opens planning preview without writing a schedule', async () => {
  const ctx = await open({ study: null });
  try {
    const planButton = ctx.view.root.findAllByType('button')
      .find(b => text(b) === 'Takvimde Önizle & Planla →');
    assert.ok(planButton);
    await act(async () => planButton.props.onClick());
    assert.deepEqual(ctx.f.routes, [['/planning', { state: { sampleToPlan: ctx.sample } }]]);
    readOnlyResult(ctx);
  } finally { ctx.view.unmount(); }
});

const workflow = (view, no) => view.root.findByProps({ 'data-testid': `workflow-step-${no}` });
function readOnlyResult({ sample, before, f }) {
  assert.deepEqual(sample, before);
  assert.deepEqual(f.calls.map(c => c.name), ['getSamples', 'getSample']);
}

test('signed document remains distinct from DRAFT; existing planning link only navigates', async () => {
  const ctx = await open({ signed: true });
  try {
    assert.match(operational(ctx.view), /Taslak.*plan onayı bekleniyor/);
    const step = text(workflow(ctx.view, 6));
    assert.ok(step.includes('Çalışma planının onayı'));
    assert.equal(step.split('05.11.2026').length - 1, 2);
    assert.ok(!step.includes('04.11.2026'));
    for (const role of ['ÇY', 'KG']) assert.ok(step.includes(`Kayıtlı İmza ${role}`));
    assert.ok(!step.includes('TBY'));
    assert.match(step, /operasyonel takvim onayından ayrıdır/);
    assert.match(step, /Görevleri yürütmek için .+ ekranında operasyonel takvim onayı gerekir/);
    const link = ctx.view.root.findAllByType('button').find(b => text(b) === 'Operasyonel Takvimi Aç →');
    await act(async () => { link.props.onClick(); });
    assert.deepEqual(ctx.f.routes, [['/planning', { state: { selectedStudyId: 19 } }]]);
    readOnlyResult(ctx);
  } finally { ctx.view.unmount(); }
});
test('APPROVED does not fabricate missing document signatures', async () => {
  const ctx = await open({ study: { id: 19, status: 'APPROVED', has_schedule: true } });
  try {
    assert.match(operational(ctx.view), /Onaylı/);
    const step = text(workflow(ctx.view, 6));
    for (const role of ['ÇY', 'KG']) assert.ok(step.includes(`${role} bekleniyor`));
    assert.ok(!step.includes('TBY'));
    assert.ok(!step.includes('Kayıtlı İmza'));
    assert.ok(!step.includes('Görevleri yürütmek için'));
    readOnlyResult(ctx);
  } finally { ctx.view.unmount(); }
});
for (const [status, label] of [['DRAFT', 'Taslak'], ['APPROVED', 'Onaylı'], ['IN_PROGRESS', 'Devam ediyor'],
  ['REPORTING', 'Raporlama'], ['COMPLETED', 'Tamamlandı'], ['CANCELLED', 'İptal edildi']]) {
  test(`final report completed with operational ${status}: show both independently`, async () => {
    const ctx = await open({ study: { id: 19, status, has_schedule: true }, final: true });
    try {
      assert.ok(operational(ctx.view).includes(label));
      const step = text(workflow(ctx.view, 11));
      assert.ok(step.includes('Final rapor gönderimi'));
      assert.ok(step.includes('Kayıtlı İmza ÇY'));
      readOnlyResult(ctx);
    } finally { ctx.view.unmount(); }
  });
}
for (const [study, label] of [[null, 'Bağlı çalışma bulunmuyor'],
  [{ id: 19, status: 'UNRECOGNIZED', has_schedule: false }, 'Bilinmeyen durum (UNRECOGNIZED)'],
  [{ id: 19, has_schedule: false }, 'Bilinmeyen durum']]) {
  test(`missing/unknown operational data: ${label}`, async () => {
    const ctx = await open({ study, signed: true });
    try {
      assert.ok(operational(ctx.view).includes(label));
      assert.ok(!operational(ctx.view).includes('Onaylı'));
      if (study) assert.match(operational(ctx.view), /Takvim oluşturulmamış/);
      assert.equal(ctx.view.root.findAllByType('button').filter(b => text(b) === 'Operasyonel Takvimi Aç →').length, 0);
      readOnlyResult(ctx);
    } finally { ctx.view.unmount(); }
  });
}
test('planning menu permission stays in force while operational status remains visible', async () => {
  const ctx = await open({ menus: ['samples'], signed: true });
  try {
    assert.match(operational(ctx.view), /Taslak/);
    assert.equal(ctx.view.root.findAllByType('button').filter(b => text(b) === 'Operasyonel Takvimi Aç →').length, 0);
    readOnlyResult(ctx);
  } finally { ctx.view.unmount(); }
});

test('switching to English translates the Excel action, test names, drawer and download errors', async () => {
  const testLabel = 'İrritasyon Testi – Deri Maruziyeti · ISO 10993-23';
  const sample = {
    id: 25, study_code: 'GLP-TEST-25', status: 'PLANNED', dates: {}, contacts: [], related: [],
    workflow: [], progress: 0, sponsor_name: 'Örnek Sponsor',
    test_records: [{ id: 26, requested_test_label: testLabel, status_label: 'Planlanan' }],
    requested_tests_confirmation_token: 'synthetic-token',
  };
  let downloadAttempted = false;
  globalThis.trackingFixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: {} } };
      if (name === 'getSample') return { data: sample };
      if (name === 'downloadSampleTrackingExcel') {
        downloadAttempted = true;
        throw new Error('Synthetic download failure');
      }
      throw new Error(`Unexpected request: ${name}`);
    },
  };
  let view;
  await act(async () => {
    view = create(React.createElement(PreferencesProvider, null,
      React.createElement(ThemeLanguageControls),
      React.createElement(SampleTracking)));
  });
  const button = (label) => view.root.findAllByType('button').find(b => text(b) === label);
  try {
    assert.ok(button('Tüm Çalışmaları Excel İndir'));
    await act(async () => button('EN').props.onClick());
    assert.match(text(view.root), /Sample & Study Tracking/);
    assert.match(text(view.root), /Irritation Test – Skin Exposure · ISO 10993-23/);
    assert.match(text(view.root), /Per test/);
    assert.match(text(view.root), /Örnek Sponsor/);
    assert.doesNotMatch(text(view.root), /Tüm Çalışmaları Excel İndir|Test bazında/);
    const search = view.root.findByProps({ type: 'search' });
    assert.match(search.props.placeholder, /Search GLP number/);
    await act(async () => search.props.onChange({ target: { value: 'skin exposure' } }));
    const row = view.root.findAllByType('tr').find(candidate => candidate.props.onClick);
    assert.ok(row);
    await act(async () => row.props.onClick());
    assert.match(text(view.root), /Requested Tests/);
    assert.ok(button('Confirm requested tests'));
    await act(async () => button('Download All Studies as Excel').props.onClick());
    assert.equal(downloadAttempted, true);
    assert.match(text(view.root), /Could not download the study list/);
  } finally {
    await act(async () => button('TR').props.onClick());
    await act(async () => view.unmount());
  }
});

test('SampleTracking empty state displays zero counts and GLP2026-001 instead of historical demo counts', async () => {
  const f = (globalThis.trackingFixture = {
    auth: { allowedMenus: ['samples', 'planning'] },
    routes: [],
    calls: [],
    request: async (name, args) => {
      if (name === 'downloadSampleTrackingExcel') {
        f.calls.push({ name, args });
        return;
      }
      if (name === 'getSamples') {
        return {
          data: {
            items: [],
            summary: {
              expected: 0,
              planned: 0,
              planned_unscheduled: 0,
              ongoing: 0,
              ongoing_in_experiment: 0,
              ongoing_in_reporting: 0,
              ongoing_overdue_draft: 0,
              overdue: 0,
              total: 0,
              next_glp_code: 'GLP2026-001',
              next_non_glp_code: 'NGLP-2026-001',
              by_study_director: [],
            },
            permissions: { can_plan: true, can_create: true, can_edit_sales: true },
          },
        };
      }
      throw new Error(`Unexpected request: ${name}`);
    },
  });
  let view;
  await act(async () => {
    view = create(React.createElement(SampleTracking));
  });
  try {
    const fullText = text(view.root);
    assert.match(fullText, /Yeni Kayıt/);
    assert.doesNotMatch(fullText, /İçe Aktar/);
    const download = view.root.findAllByType('button').find(b => text(b) === 'Tüm Çalışmaları Excel İndir');
    await act(async () => download.props.onClick());
    assert.deepEqual(f.calls, [{ name: 'downloadSampleTrackingExcel', args: [] }]);
    assert.match(fullText, /0 Sahada Deneyde · 0 Rapor \/ QA Aşamasında/);
    assert.doesNotMatch(fullText, /11 Sahada Deneyde/);
    assert.doesNotMatch(fullText, /22 Rapor \/ QA Aşamasında/);
    assert.doesNotMatch(fullText, /GLP2026-083/);

    const newBtn = view.root
      .findAllByType('button')
      .find((b) => text(b).includes('Yeni Kayıt'));
    await act(async () => {
      newBtn.props.onClick();
    });
    const drawerText = text(view.root);
    assert.match(drawerText, /GLP2026-001 \(GLP\)/);
    assert.match(drawerText, /NGLP-2026-001 \(Non-GLP\)/);
  } finally {
    view.unmount();
  }
});

for (const [name, owned] of [
  ['Teknisyen', []], ['Satış', ['a']], ['Numune Kabul', ['b']], ['TBY', ['c']],
  ['Satış ve Numune Kabul', ['a', 'b']], ['Sistem yöneticisi', ['a', 'b', 'c']],
]) {
  test(name + ' sees all sections and edits only its assigned sections', async () => {
    const permissions = { can_view_sales: true, can_view_trm: true, can_view_planning: true,
      can_edit_sales: owned.includes('a'), can_edit_trm: owned.includes('b'), can_assign_planning: owned.includes('c') };
    const ctx = await open({ menus: ['samples'], permissions });
    try {
      for (const letter of ['a', 'b', 'c']) {
        const section = ctx.view.root.findAllByType('section').find(s =>
          s.findAllByType('h4').some(h => text(h).startsWith(letter + ')')));
        assert.ok(section, letter);
        const edit = section.findAllByType('button').find(b => ['Düzenle', 'ÇY ata', 'Şablon / ÇY ata'].includes(text(b)));
        assert.equal(Boolean(edit), owned.includes(letter), letter);
        if (edit) {
          await act(async () => edit.props.onClick());
          assert.ok(section.findAllByType('button').some(b => text(b) === 'Kaydet'));
          const back = section.findAllByType('button').find(b => text(b) === 'Vazgeç');
          await act(async () => back.props.onClick());
        }
      }
      readOnlyResult(ctx);
    } finally { ctx.view.unmount(); }
  });
}
