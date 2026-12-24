import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

// Real Planning component + real API download helper; Axios adapter is the HTTP boundary.
const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.planning-export-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'planning.mjs');
await build({ stdin: { contents: `export { default as Planning } from '../src/pages/Planning.jsx';
  export { default as api } from '../src/services/api.js';`, resolveDir: root }, outfile: entry,
  bundle: true, platform: 'node', format: 'esm', packages: 'external', define: { 'import.meta.env': '{}' },
  plugins: [{ name: 'planning-boundaries', setup(b) {
    b.onResolve({ filter: /state\/AuthContext$|^react-router-dom$/ }, args => ({ path: args.path, namespace: 'fixture' }));
    b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({ contents: path.endsWith('AuthContext')
      ? 'export const getUserRoles = user => user.roles || [user.role]; export const useAuth = () => ({ user: { id: 5 }, isReadOnly: ["QA", "TFM", "PLANNING_COORDINATOR"].includes(globalThis.planningRole), role: globalThis.planningRole, isExecutive: false, hasRole: (...roles) => roles.includes(globalThis.planningRole) });'
      : 'export const useLocation = () => ({search: "", state: null}); export const useNavigate = () => (...args) => { globalThis.planningRoutes?.push(args); };' }));
  } }],
});
const { Planning, api } = await import(pathToFileURL(entry));
const text = node => node.children.map(c => typeof c === 'string' ? c : text(c)).join('');
const named = (view, label) => view.root.findByProps({ 'aria-label': label });
const button = (view, fragment) => view.root.findAllByType('button').find(b => text(b).includes(fragment));
const exporter = (view, mode) => view.root.findByProps({ 'data-testid': `export-operation-${mode}` });
async function open({ admin = false, role = admin ? "ADMIN" : "QA", samples = [], mode } = {}) {
  globalThis.planningRole = role;
  globalThis.planningRoutes = [];
  const f = { calls: [], downloads: [], blobs: [], revoked: [], routes: globalThis.planningRoutes, fail: false, block: null };
  globalThis.localStorage = { getItem: () => 'fixture-token' };
  globalThis.window = { location: { search: '' }, URL: {
    createObjectURL: blob => { f.blobs.push(blob); return 'blob:export-test'; },
    revokeObjectURL: url => f.revoked.push(url),
  } };
  globalThis.document = { body: { appendChild: () => {} }, createElement: () => ({
    click() { f.downloads.push({ name: this.download, href: this.href }); }, remove() {},
  }) };
  api.defaults.adapter = async config => {
    f.calls.push(config);
    let data;
    let headers = {};
    if (config.url === '/planning/templates') data = admin
      ? { default: 'ISO_10993_23_IC', templates: [{ code: 'ISO_10993_23_IC', title: 'Pilot', steps: [] }] }
      : { templates: [] };
    else if (config.url === '/personnel/') data = admin ? [{id: 5, full_name: 'Test Director', role: 'STUDY_DIRECTOR'}] : [];
    else if (config.url === '/samples') data = { items: samples };
    else if (config.url === '/planning/schedule-study' || config.url === '/planning/preview-schedule') {
      // Capture the request without changing the selected study in this UI fixture.
      throw {response: { data: { detail: 'Fixture boundary' } }};
    }
    else if (config.url === '/planning/studies/1/schedule') data = {study_id: 1, study_director_id: 5, study_code: 'XLS-A', study_status: 'DRAFT', steps: [], conflicts: []};
    else if (config.url === '/planning/calendar') data = {
      studies: [{study_id: 1, study_code: 'XLS-A', study_status: 'DRAFT', steps: []},
                {study_id: 2, study_code: 'XLS-B', study_status: 'APPROVED', steps: []}],
      all_steps: [], default_focus_date: '2026-11-05', default_focus_week: '2026-11-02',
    };
    else if (config.url === '/planning/export-excel') {
      assert.equal(config.responseType, 'blob');
      assert.equal(config.withCredentials, true);
      assert.equal(config.headers['X-Requested-With'], 'XMLHttpRequest');
      assert.equal(config.headers.Authorization, undefined);
      if (f.block) await f.block;
      if (f.fail) throw { response: { data: new Blob([JSON.stringify({detail: 'İndirme reddedildi'})]) } };
      data = new Blob(['xlsx-fixture']);
      headers = {'content-disposition': `attachment; filename="operasyon-plani-${config.params.view}-${config.params.target_date}.xlsx"`};
    } else throw new Error(`Unexpected API call: ${config.url}`);
    return { data, status: 200, statusText: 'OK', headers, config };
  };
  let view;
  await act(async () => { view = create(React.createElement(Planning, mode ? { mode } : {})); });
  return { view, f };
}
function onlyReads(f) {
  assert.ok(f.calls.every(c => c.method === 'get'));
  assert.ok(f.calls.every(c => ['/planning/templates', '/personnel/', '/samples', '/planning/calendar', '/planning/studies/1/schedule', '/planning/export-excel'].includes(c.url)));
}

test('weekly download normalizes Sunday to Monday and sends selected study; QA can download', async (t) => {
  const {view, f} = await open();
  const scheduled = [];
  const origSetTimeout = globalThis.setTimeout;
  t.mock.method(globalThis, 'setTimeout', (callback, delay, ...args) => {
    if (delay === 5000) {
      scheduled.push(() => callback(...args));
      return 0;
    }
    return origSetTimeout(callback, delay, ...args);
  });
  try {
    await act(async () => { button(view, 'Haftalık Master Takvim').props.onClick(); });
    await act(async () => { named(view, 'Haftalık plan tarihi').props.onChange({target: {value: '2026-11-08'}});
      named(view, 'Operasyon planı çalışma filtresi').props.onChange({target: {value: 'XLS-A'}}); });
    assert.equal(named(view, 'Haftalık plan tarihi').props.value, '2026-11-02');
    await act(async () => { await exporter(view, 'weekly').props.onClick(); });
    assert.deepEqual(f.calls.at(-1).params, { view: 'weekly', target_date: '2026-11-02', study_code: 'XLS-A' });
    assert.equal(f.downloads[0].name, 'operasyon-plani-weekly-2026-11-02.xlsx');
    assert.match(f.blobs[0].type, /spreadsheetml.sheet/);
    assert.deepEqual(f.revoked, [], 'blob URL must not be revoked synchronously before browser finishes saving');
    assert.equal(scheduled.length, 1);
    scheduled[0]();
    assert.deepEqual(f.revoked, ['blob:export-test']);
    onlyReads(f);
  } finally { view.unmount(); }
});

test('daily view keeps current study filter, sends selected day, and ALL omits filter', async () => {
  const {view, f} = await open();
  try {
    await act(async () => { button(view, 'Haftalık Master Takvim').props.onClick(); });
    await act(async () => { named(view, 'Operasyon planı çalışma filtresi').props.onChange({target: {value: 'XLS-B'}}); });
    await act(async () => { button(view, 'Günlük Saatlik Akış').props.onClick(); });
    assert.equal(named(view, 'Operasyon planı çalışma filtresi').props.value, 'XLS-B');
    await act(async () => { named(view, 'Günlük plan tarihi').props.onChange({target: {value: '2027-01-01'}}); });
    await act(async () => { await exporter(view, 'daily').props.onClick(); });
    assert.deepEqual(f.calls.at(-1).params, {view: 'daily', target_date: '2027-01-01', study_code: 'XLS-B'});
    await act(async () => { named(view, 'Operasyon planı çalışma filtresi').props.onChange({target: {value: 'ALL'}}); });
    await act(async () => { await exporter(view, 'daily').props.onClick(); });
    assert.deepEqual(f.calls.at(-1).params, {view: 'daily', target_date: '2027-01-01'});
    onlyReads(f);
  } finally { view.unmount(); }
});

test('download is disabled in flight and errors remain visible without mutation requests', async () => {
  const {view, f} = await open();
  try {
    await act(async () => { button(view, 'Günlük Saatlik Akış').props.onClick(); });
    let release;
    f.block = new Promise(resolve => { release = resolve; });
    f.fail = true;
    let download;
    await act(async () => { download = exporter(view, 'daily').props.onClick(); });
    assert.equal(exporter(view, 'daily').props.disabled, true);
    await act(async () => { release(); await download; });
    assert.equal(exporter(view, 'daily').props.disabled, false);
    assert.match(text(view.root), /İndirme reddedildi/);
    assert.equal(f.downloads.length, 0);
    await act(async () => { named(view, 'Günlük plan tarihi').props.onChange({target: {value: ''}}); });
    assert.equal(exporter(view, 'daily').props.disabled, true);
    onlyReads(f);
  } finally { view.unmount(); }
});

test('planning only submits the selected tracking record and never exposes a code editor', async () => {
  const {view, f} = await open({ admin: true, samples: [{
    id: 32, study_code: 'TRACKED-32', study_director_name: 'Test Director',
    dates: {start: '2029-01-06'}, template_code: 'ISO_10993_23_IC',
  }, {
    id: 41, study_code: 'XLS-B', scheduled: true, study: {id: 2, status: 'APPROVED'},
  }] });
  try {
    const code = () => view.root.findByProps({ id: 'studyCode' });
    const save = () => button(view, 'Taslak Olarak Kaydet');
    assert.equal(text(code()), 'XLS-A');
    assert.equal(code().type, 'dd');
    assert.equal(code().props.tabIndex, undefined);
    assert.equal(code().props.onClick, undefined);
    assert.equal(code().props.contentEditable, undefined);
    assert.equal(Boolean(save().props.disabled), true);
    assert.doesNotMatch(text(view.root), /Manuel Kod Gir/);

    await act(async () => { button(view, 'TRACKED-32').props.onClick(); });
    assert.equal(text(code()), 'TRACKED-32');
    assert.equal(Boolean(save().props.disabled), false);
    await act(async () => { await save().props.onClick(); });
    await act(async () => { await button(view, 'Operasyonel Takvimi Kaydet & Onayla').props.onClick(); });
    const writes = f.calls.filter(c => c.url === '/planning/schedule-study').map(c => JSON.parse(c.data));
    assert.deepEqual(writes.map(p => [p.sample_id, p.auto_approve]), [[32, false], [32, true]]);
    assert.ok(writes.every(p => !('study_code' in p)));

    await act(async () => { view.root.findByProps({'data-testid': 'study-card-XLS-B'}).props.onClick(); });
    assert.equal(text(code()), 'XLS-B');
    assert.equal(Boolean(save().props.disabled), true);
  } finally { await act(async () => { view.unmount(); }); }
});


test('role-specific planning controls separate preview, draft and lab manager approval', async () => {
  for (const [role, preview, draft, approve] of [
    ['TFM', true, false, false],
    ['STUDY_DIRECTOR', true, true, false],
    ['GLP_LAB_MANAGER', true, true, true],
    ['PLAN_PREPARER', true, true, false],
    ['PLANNING_COORDINATOR', false, false, false],
  ]) {
    const {view} = await open({role});
    try {
      const panel = button(view, 'Planla & Tarih Önizle');
      assert.equal(Boolean(panel), preview, role);
      if (panel && !view.root.findAllByProps({id: 'studyCode'}).length) {
        await act(async () => { panel.props.onClick(); });
      }
      assert.equal(view.root.findAllByProps({id: 'studyCode'}).length > 0, preview, role);
      assert.equal(Boolean(button(view, 'Taslak Olarak Kaydet')), draft, role);
      assert.equal(Boolean(button(view, 'Çalışma Planını Onayla')), approve, role);
      assert.equal(Boolean(button(view, 'Tarih Revizyonu İste')), approve, role);
    } finally { await act(async () => { view.unmount(); }); }
  }
});

test('split planning and calendar modes render dedicated screens and link cleanly between routes', async () => {
  const p = await open({ role: 'PLAN_PREPARER', mode: 'planning' });
  try {
    assert.match(text(p.view.root), /Çalışma Planlama/);
    assert.equal(Boolean(button(p.view, 'Haftalık Master Takvim (Pzt')), false);
    assert.equal(Boolean(button(p.view, 'Günlük Saatlik Akış')), false);
    assert.ok(button(p.view, 'Planla & Tarih Önizle'));
    await act(async () => { button(p.view, 'Haftalık Master Takvimde Gör').props.onClick(); });
    assert.equal(p.f.routes.length, 1);
    assert.equal(p.f.routes[0][0], '/calendar');
    assert.equal(p.f.routes[0][1].state.studyCode, 'XLS-A');
  } finally { await act(async () => { p.view.unmount(); }); }

  const c = await open({ role: 'QA', mode: 'calendar' });
  try {
    assert.equal(Boolean(button(c.view, 'Çalışma Detay & Gantt')), false);
    assert.equal(Boolean(button(c.view, 'Planla & Tarih Önizle')), false);
    assert.ok(button(c.view, 'Haftalık Master Takvim (Pzt'));
    assert.ok(button(c.view, 'Günlük Saatlik Akış'));
    assert.ok(exporter(c.view, 'weekly'));
    await act(async () => { button(c.view, 'Günlük Saatlik Akış').props.onClick(); });
    assert.ok(exporter(c.view, 'daily'));
  } finally { await act(async () => { c.view.unmount(); }); }
});
