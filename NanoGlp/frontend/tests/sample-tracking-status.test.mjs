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
const apiNames = ['getRawStudyOverview','getRawReviewQueue','getRawVerificationWorkspace','uploadRawScanBatch','getRawScanBatchPdf','retryRawScanBatchOcr','getRawScanPageImage','submitRawFieldReview','linkSharedRawSource','recordCustomerDraftApproval','approveFinalReportRawData','completeStudy','downloadUnifiedDraftReportDocx','uploadStudyRawForm','getAcuteForm', 'saveAcuteDigital', 'uploadAcuteSource', 'downloadAcuteSource', 'readAcutePage', 'getAcuteImage','getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample', 'assignSampleStudyCode', 'updateSampleRequestCode',
  'deleteSample', 'resetAllOperationalData', 'sampleWorkflowAction', 'confirmRequestedTests',
  'downloadSampleStudyPlan', 'downloadSampleTrackingExcel', 'uploadSampleDocuments',
  'uploadDraftSampleDocuments', 'deleteDraftSampleDocument', 'discardDraftSampleDocuments',
  'downloadTiisTestSource', 'reviewTiisTestMark', 'getFm092', 'saveFm092Digital', 'readFm092', 'saveFm092', 'uploadFm092', 'getFm092Image',
  'getSampleLabOps'];
await build({ stdin: {
  contents: `export { default } from '../src/pages/SampleTracking.jsx';
    export { default as StudyRawDataModal } from '../src/components/StudyRawDataModal.jsx';
    export { PreferencesProvider, ThemeLanguageControls } from '../src/state/PreferencesContext.jsx';`,
  resolveDir: root,
}, outfile: entry,
  bundle: true, platform: 'node', format: 'esm', packages: 'external', define: { 'import.meta.env': '{}' },
  jsx: 'automatic', jsxImportSource: 'tracking-i18n',
  plugins: [{ name: 'tracking-boundaries', setup(b) {
    b.onResolve({ filter: /^\.\/(FormManualEntrySheet|SdReportWorkspace|CytotoxicityWorkspace|StudyApprovalsPanel)$/ }, args => ({ path: args.path, namespace: 'unused' }));
    b.onLoad({filter: /.*/, namespace: 'unused'}, () => ({contents: 'export default function Stub() { return null; }'}));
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
const { default: SampleTracking, StudyRawDataModal, PreferencesProvider, ThemeLanguageControls } = await import(pathToFileURL(entry));
const text = node => node.children.map(c => typeof c === 'string' ? c : text(c)).join('');
function approval(no, signed) {
  return { no, title: no === 6 ? 'Çalışma planının onayı' : 'Final rapor gönderimi', owner: no === 6 ? 'ÇY / KG' : 'ÇY / KG / TBY', kind: 'approval',
    done: signed, state: signed ? 'done' : 'current', approvals: (no === 6 ? ['ÇY', 'KG'] : ['ÇY', 'KG', 'TBY']).map((label, i) => ({
      key: String(i), label, full: label, signed, by: signed ? `Kayıtlı İmza ${label}` : null,
      at: signed ? (i === 0 ? '2026-11-04T22:30:00' : '2026-11-05T10:00:00') : null,
      ...(i === 0 ? { signed_on: signed ? '2026-11-05' : null } : {}), can_sign: false,
    })) };
}
async function open({ study = { id: 19, status: 'DRAFT', has_schedule: true }, signed = false, final = false, menus = ['samples', 'planning'], permissions = { can_plan: true, can_view_planning: true }, sampleFields = {} } = {}) {
  const sample = { id: 9, study_code: 'GLP-TEST-9', status: final ? 'COMPLETED' : 'PLANNED', dates: {},
    progress: Number(signed) + Number(final), contacts: [], related: [], study, scheduled: study?.has_schedule === true,
    workflow: [approval(6, signed), approval(11, final)], ...sampleFields };
  const before = structuredClone(sample);
  const officialPlanSignatures = signed
    ? { CY: { by: 'Kayıtlı İmza ÇY', at: '2026-11-05' }, KG: { by: 'Kayıtlı İmza KG', at: '2026-11-05' } }
    : {};
  const finalSignatures = final
    ? {
        CY: { by: 'Kayıtlı İmza ÇY', date: '2026-11-05' },
        KG: { by: 'Kayıtlı İmza KG', date: '2026-11-05' },
        TBY: { by: 'Kayıtlı İmza TBY', date: '2026-11-05' },
      }
    : {};
  const labOpsPayload = {
    revision: 1,
    enforced: false,
    container_only: false,
    current_step: final ? '16' : '14',
    completed_steps: final ? 6 : 0,
    total_steps: 6,
    steps: [
      { key: '11', no: '11', title: 'Laboratuvar Teknik Kabul (TRM)', state: permissions.can_edit_trm ? 'active' : 'pending', done: false, locked: false, visible: true, can_act: Boolean(permissions.can_edit_trm), data: {} },
      {
        key: '14',
        no: '14',
        title: 'Çalışma Planlama & Onay',
        state: 'active',
        done: Boolean(study && ['APPROVED', 'IN_PROGRESS', 'REPORTING', 'COMPLETED'].includes(study.status)),
        locked: false,
        visible: true,
        data: {
          study_id: study?.id ?? null,
          study_status: study?.status ?? null,
          official_plan_signatures: officialPlanSignatures,
        },
      },
      {
        key: '16',
        no: '16',
        title: 'Final Rapor Onayları & Gönderimi',
        state: final ? 'active' : 'pending',
        done: Boolean(final),
        locked: false,
        visible: true,
        data: { signatures: finalSignatures, sent: Boolean(final), sent_date: final ? '2026-11-05' : null },
      },
    ],
  };
  const f = globalThis.trackingFixture = { auth: { allowedMenus: menus }, routes: [], calls: [], request: async (name, args) => {
    f.calls.push({ name, args });
    if (name === 'getSamples') return { data: { items: [sample], study_directors: ['Ezgi Nur AKIN'], permissions } };
    if (name === 'getSample') return { data: sample };
    if (name === 'getSampleDocuments') return { data: { documents: [] } };
    if (name === 'getSampleLabOps') return { data: labOpsPayload };
    throw new Error(`Unexpected request: ${name}`);
  } };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  await act(async () => { await view.root.findAllByType('tr').find(row => row.props.onClick).props.onClick(); });
  const labTabBtn = view.root.findAllByProps({ 'data-testid': 'drawer-tab-lab' })[0];
  if (labTabBtn) {
    await act(async () => { labTabBtn.props.onClick(); });
  }
  return { view, sample, before, f };
}
const operational = view => text(view.root.findByProps({ 'data-testid': 'operational-study-status' }));

test('an unscheduled sample opens planning preview without writing a schedule', async () => {
  const ctx = await open({ study: null });
  try {
    const planButton = ctx.view.root.findByProps({ 'data-testid': 'lab-ops-open-planning-btn' });
    assert.ok(planButton);
    await act(async () => planButton.props.onClick());
    assert.deepEqual(ctx.f.routes, [['/planning', { state: { sampleToPlan: ctx.sample } }]]);
    readOnlyResult(ctx);
  } finally { ctx.view.unmount(); }
});

function readOnlyResult({ sample, before, f }) {
  assert.deepEqual(sample, before);
  const allowedReadOnly = new Set(['getSamples', 'getSample', 'getSampleLabOps']);
  for (const c of f.calls) {
    assert.ok(allowedReadOnly.has(c.name), `Unexpected mutating API call: ${c.name}`);
  }
}

async function openStudyForms(template_code, context, formRequest) {
  const oldWindow = globalThis.window;
  globalThis.window = { addEventListener() {}, removeEventListener() {} };
  context.after(() => { globalThis.window = oldWindow; });
  const f = globalThis.trackingFixture = {
    auth: {user:{id:1}, roles:['SYSADMIN'], hasRole:()=>true},
    request: async (name, args) => {
      if (name === 'getRawStudyOverview') return {data:{linked_sample_id:9, pilot_protocol_supported:false}};
      if (name === 'getRawReviewQueue') return {data:{items:[]}};
      return formRequest(name,args);
    },
  };
  let view;
  await act(async () => {view = create(React.createElement(StudyRawDataModal, {
    study:{id:19, study_code:'TEST-19', template_code, protocol_readiness:{template_code,lifecycle_status:'NOT_READY'}},
    onClose() {},
  }));});
  return {view,f};
}

test('FM.092 single upload and OCR require checking before import; unknown scores stay blank', async t => {
    const empty = { revision: 0, page_count: 0, pages: [], source_digest: null, can_edit: true };
    const loaded = { ...empty, revision: 1, page_count: 1, filename: 'FM.092.pdf', source_digest: 'digest' };
    const proposal = { study_code: 'GLP-A', group: 'G4', rows: [{ animal: 42, lf24: 0, rf24: 1, lf48: null, rf48: 3 }] };
    const manual = { animal: 42, group: 'G4', lf24: 2, rf24: null, lf48: null, rf48: null };
    const entered = { revision: 1, rows: [manual] };
    const calls = [];
    const request = async (name, args) => {
      calls.push({ name, args });
      if (name === 'saveFm092Digital') return { data: { ...empty, digital: entered } };
      if (name === 'getFm092') return { data: empty };
      if (name === 'uploadFm092') return { data: { ...loaded, digital: entered } };
      if (name === 'getFm092Image') return { data: new Blob(['png']) };
      if (name === 'readFm092') return { data: { ...proposal, workspace: { ...loaded, digital: entered, revision: 2,
        comparison: [{ animal: 42, pages: [1], digital_group: 'G4', ocr_group: 'G4', fields: {
          lf24: { digital: 2, ocr: 0, status: 'MISMATCH' }, rf24: { digital: null, ocr: 1, status: 'DIGITAL_MISSING' },
          lf48: { digital: null, ocr: null, status: 'UNREADABLE' }, rf48: { digital: null, ocr: 3, status: 'DIGITAL_MISSING' },
        } }] } } };
      if (name === 'saveFm092') return { data: { ...loaded, revision: 2, pages: [{ ...proposal, page: 1, table: 10 }] } };
      throw Error(name);
    };
  const ctx = await openStudyForms('ISO_10993_10_SENS',t,request);
  try {
    const panel = ctx.view.root.findByProps({ 'data-testid': 'sensitization-source-check' });
    const button = label => panel.findAllByType('button').find(node => text(node) === label);
    await act(async () => button('Veri Gir').props.onClick());
    const entry = panel.findByProps({ 'data-testid': 'fm092-digital' });
    for (const [label, value] of [['Dijital grup','G4'], ['Dijital hayvan no','42'], ['24 sa sol','2']]) {
      await act(async () => entry.findByProps({ 'aria-label': label }).props.onChange({ target: { value } }));
    }
    await act(async () => button('Dijital kaydı sakla').props.onClick());
    assert.deepEqual(calls[1].args, [9, {revision: 0, rows: [manual], reason: ''}]);
    const pdf = new Blob(['pdf']);
    await act(async () => panel.findByProps({ type: 'file' }).props.onChange({target: {files: [pdf]}}));
    await act(async () => button('PDF yükle').props.onClick());
    await act(async () => button('Bu sayfayı OCR ile oku').props.onClick());
    assert.match(text(panel.findByProps({ 'data-testid': 'fm092-comparison' })), /Fark var/);
    assert.match(text(entry), /G4422/);
    const save = 'Form okumasını kaydet';
    assert.ok(button(save).props.disabled);
    await act(async () => panel.findByProps({ type: 'checkbox' }).props.onChange({target: {checked: true}}));
    assert.equal(button(save).props.disabled, false);
    await act(async () => button(save).props.onClick());
    assert.deepEqual(calls.map(c => c.name), ['getFm092', 'saveFm092Digital', 'uploadFm092', 'getFm092Image', 'readFm092', 'saveFm092']);
    assert.deepEqual(calls[5].args, [9, 1, { ...proposal, reason: '', checked_against_source: true, source_digest: 'digest', revision: 2 }]);
    assert.match(text(panel.findAllByType('table').at(-1)), /G44201—3/);
  } finally { ctx.view.unmount(); }
});

test('acute sample opens its form workspace and saves digital observations before a scan', async t => {
    const fields = ['morning_mortality','evening_mortality'];
    const base = {form:'FM090',label:'FM.090',section:'22.1',extensions:['pdf'],fields,periods:['D0'],revision:0,
      source:null,digital:null,readings:{},comparison:[],issues:[]};
    const calls = [];
    const request = async (name,args) => {
      calls.push({name,args});
      if (name === 'getAcuteForm') return {data:{...base,form:args[1],forms:[base,{form:'PLAN',label:'Study Plan',fields:[]}],can_edit:true}};
      if (name === 'saveAcuteDigital') return {data:{...base,revision:1,digital:{rows:args[2].rows}}};
      throw Error(name);
    };
  const ctx = await openStudyForms('ISO_10993_11_ACUTE',t,request);
  try {
    const panel = ctx.view.root.findByProps({'data-testid':'acute-card-FM090'});
    assert.equal(ctx.view.root.findAllByProps({'data-testid':'acute-card-FM084'}).length,1);
    assert.equal(ctx.view.root.findAllByProps({'data-testid':'acute-card-FM091'}).length,1);
    const button = title => panel.findAllByType('button').find(b => text(b) === title);
    assert.ok(button('Tarama Yükle'));
    assert.ok(!text(panel).includes('Study Plan'));
    assert.ok(ctx.view.root.findByProps({'data-testid':'acute-study-documents'}));
    await act(async()=>button('Veri Gir').props.onClick());
    for(const [key,value] of [['field','morning_mortality'],['period','D0'],['value','Hayır']]){
      await act(async()=>panel.findByProps({'aria-label':key}).props.onChange({target:{value}}));
    }
    await act(async()=>button('Dijital kaydı sakla').props.onClick());
    assert.deepEqual(calls.filter(c=>c.name==='getAcuteForm').map(c=>c.args[1]),['FM084','FM090','FM091']);
    assert.deepEqual(calls.at(-1).args.slice(0,2),[9,'FM090']);
    assert.equal(calls.at(-1).args[2].rows[0].value,'Hayır');
    assert.equal(ctx.view.root.findAllByProps({'data-testid':'sensitization-source-check'}).length,0);
  } finally {ctx.view.unmount();}
});

test('GPMT source check is absent on other tests and aggregate requests', async () => {
  const examples = [
    { protocol_readiness: { template_code: 'ISO_10993_5_CYTO' } },
    { protocol_readiness: { template_code: 'ISO_10993_10_SENS' }, request_only: true },
  ];
  for (const sampleFields of examples) {
    const ctx = await open({ sampleFields });
    try {
      assert.equal(ctx.view.root.findAllByProps({ 'data-testid': 'sensitization-source-check' }).length, 0);
      readOnlyResult(ctx);
    } finally { ctx.view.unmount(); }
  }
});

test('signed document remains distinct from DRAFT; existing planning link only navigates', async () => {
  const ctx = await open({ signed: true });
  try {
    assert.match(operational(ctx.view), /Taslak.*plan onayı bekleniyor/);
    const step14Text = text(ctx.view.root.findByProps({ 'data-testid': 'lab-ops-step-14' }));
    assert.equal(step14Text.split('05.11.2026').length - 1, 2);
    assert.ok(!step14Text.includes('04.11.2026'));
    for (const role of ['ÇY', 'KG']) assert.ok(step14Text.includes(`Kayıtlı İmza ${role}`));
    assert.ok(!step14Text.includes('TBY'));
    const link = ctx.view.root.findByProps({ 'data-testid': 'lab-ops-open-planning-btn' });
    await act(async () => { link.props.onClick(); });
    assert.deepEqual(ctx.f.routes, [['/planning', { state: { selectedStudyId: 19 } }]]);
    readOnlyResult(ctx);
  } finally { ctx.view.unmount(); }
});
test('APPROVED does not fabricate missing document signatures', async () => {
  const ctx = await open({ study: { id: 19, status: 'APPROVED', has_schedule: true } });
  try {
    assert.match(operational(ctx.view), /Onaylı/);
    const step14Text = text(ctx.view.root.findByProps({ 'data-testid': 'lab-ops-step-14' }));
    assert.ok(step14Text.includes('Bekleniyor'));
    assert.ok(!step14Text.includes('TBY'));
    assert.ok(!step14Text.includes('Kayıtlı İmza'));
    readOnlyResult(ctx);
  } finally { ctx.view.unmount(); }
});
for (const [status, label] of [['DRAFT', 'Taslak'], ['APPROVED', 'Onaylı'], ['IN_PROGRESS', 'Devam ediyor'],
  ['REPORTING', 'Raporlama'], ['COMPLETED', 'Tamamlandı'], ['CANCELLED', 'İptal edildi']]) {
  test(`final report completed with operational ${status}: show both independently`, async () => {
    const ctx = await open({ study: { id: 19, status, has_schedule: true }, final: true });
    try {
      assert.ok(operational(ctx.view).includes(label));
      const step16Text = text(ctx.view.root.findByProps({ 'data-testid': 'lab-ops-step-16' }));
      assert.ok(step16Text.includes('Final Rapor'));
      assert.ok(step16Text.includes('Kayıtlı İmza ÇY'));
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
    assert.equal(ctx.view.root.findAllByProps({ 'data-testid': 'lab-ops-open-planning-btn' }).length, 0);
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

test('SampleTracking empty state displays zero counts and allocates the request code on save', async () => {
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
    assert.match(text(view.root.findByProps({ 'data-testid': 'kpi-card-ongoing' })), /Devam Eden Çalışma0/);
    assert.doesNotMatch(fullText, /Numune henüz gelmedi/);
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
    assert.match(drawerText, /Yeni numune \/ çalışma kaydı/);
    assert.doesNotMatch(drawerText, /Talep kodu kayıt açıldığında otomatik oluşturulur/);
    assert.doesNotMatch(drawerText, /Çalışma kodu \(GLP No\)/);

    const typeSelect = view.root.findAllByType('select').find((s) =>
      s.props.children && Array.isArray(s.props.children) && s.props.children.some((c) => c?.props?.value === 'NON-GLP')
    );
    assert.ok(typeSelect, 'Expected Talep türü select with NON-GLP option');
    await act(async () => typeSelect.props.onChange({ target: { value: 'NON-GLP' } }));
    const created = [];
    const origReq = f.request;
    f.request = async (name, args) => {
      if (name === 'createSample') {
        created.push(args[0]);
        return { data: { id: 99, study_code: 'TLP2026-001', request_code: 'TLP2026-001', glp_type: args[0].glp_type || 'GLP', status: 'EXPECTED', dates: {}, progress: 0, workflow: [] } };
      }
      return origReq(name, args);
    };
    const saveBtn = view.root.findAllByType('button').find((b) => text(b) === 'Kaydet');
    await act(async () => saveBtn.props.onClick());
    assert.equal(created.length, 1);
    assert.equal(created[0].glp_type, 'NON-GLP');
  } finally {
    view.unmount();
  }
});

test('the tracking list sorts by the request opening date without opening date range inputs', async () => {
  const rows = [
    { id: 1, request_code: 'REQ-OLD', created_on: '2026-12-09' },
    { id: 2, request_code: 'REQ-NEW', created_on: '2026-12-14' },
    { id: 3, request_code: 'REQ-UNDATED', created_on: null },
  ].map((row) => ({ ...row, study_code: row.request_code, glp_type: 'GLP', status: 'EXPECTED', dates: {}, progress: 0, workflow: [] }));
  globalThis.trackingFixture = {
    auth: { allowedMenus: ['samples'] },
    request: async () => ({ data: { items: rows, permissions: {} } }),
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const visibleRows = () => view.root.findAllByType('tr').filter((row) => row.props.onClick).map(text);
    assert.equal(view.root.findAllByProps({ type: 'date' }).length, 0);
    await act(async () => view.root.findByProps({ 'data-testid': 'sort-order-filter' }).props.onClick());
    await act(async () => view.root.findByProps({ 'data-testid': 'sort-order-filter-option-newest' }).props.onClick());
    assert.match(visibleRows()[0], /REQ-NEW.*14\.12\.2026/);
    assert.match(visibleRows()[2], /REQ-UNDATED/);
    await act(async () => view.root.findByProps({ 'data-testid': 'sort-order-filter' }).props.onClick());
    await act(async () => view.root.findByProps({ 'data-testid': 'sort-order-filter-option-oldest' }).props.onClick());
    assert.match(visibleRows()[0], /REQ-OLD.*09\.12\.2026/);
  } finally {
    view.unmount();
  }
});

test('Test Birim Yöneticisi renders the study code editor without ReferenceError and saves an official study code', async () => {
  const assigned = [];
  const sample = {
    id: 42,
    study_code: 'GLP2026-905',
    request_code: 'GLP2026-905',
    official_study_code: null,
    study_code_pending: true,
    created_on: '2026-12-14',
    glp_type: 'GLP',
    status: 'EXPECTED',
    dates: {},
    progress: 0,
    workflow: [],
    sample_permissions: { can_assign_study_code: true },
  };
  globalThis.trackingFixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name, args) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      if (name === 'getSample') return { data: { ...sample } };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'assignSampleStudyCode') {
        assigned.push(args);
        return { data: { ...sample, official_study_code: args[1], study_code_pending: false } };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row = view.root.findAllByType('tr').find((tr) => tr.props.onClick);
    await act(async () => row.props.onClick());
    const form = view.root.findByType('form');
    const input = form.findByType('input');
    const submitBtn = form.findByType('button');
    assert.match(text(submitBtn), /Çalışma kodunu kaydet/);
    await act(async () => input.props.onChange({ target: { value: 'glp2026-tby-01' } }));
    await act(async () => form.props.onSubmit({ preventDefault() {} }));
    assert.deepEqual(assigned, [[42, 'GLP2026-TBY-01']]);
  } finally {
    view.unmount();
  }
});

test('Test Birim Yöneticisi can edit request code to TLP on an existing planned record without affecting official study code', async () => {
  const renamed = [];
  const sample = {
    id: 94,
    study_code: 'GLP2026-094',
    request_code: 'GLP2026-094',
    official_study_code: 'GLP2026-094',
    study_code_pending: false,
    created_on: '2026-12-14',
    glp_type: 'GLP',
    status: 'ONGOING',
    dates: {},
    progress: 0,
    workflow: [],
    sample_permissions: { can_edit_request_code: true, can_assign_study_code: false },
  };
  globalThis.trackingFixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name, args) => {
      if (name === 'getSamples') return { data: { items: [sample], permissions: { can_view_sales: true, can_view_trm: true, can_view_planning: true } } };
      if (name === 'getSample') return { data: { ...sample } };
      if (name === 'getSampleDocuments') return { data: { documents: [] } };
      if (name === 'updateSampleRequestCode') {
        renamed.push(args);
        return { data: { ...sample, request_code: args[1] } };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const row = view.root.findAllByType('tr').find((tr) => tr.props.onClick);
    await act(async () => row.props.onClick());
    const form = view.root.findAllByType('form').find((f) => text(f).includes('Talep kodunu kaydet'));
    assert.ok(form, 'Expected RequestCodeEditor form for TBY');
    const input = form.findByType('input');
    await act(async () => input.props.onChange({ target: { value: 'tlp2026-094' } }));
    await act(async () => form.props.onSubmit({ preventDefault() {} }));
    assert.deepEqual(renamed, [[94, 'TLP2026-094']]);
  } finally {
    view.unmount();
  }
});

test('new record drawer shows non-OCR quote/approval/photo upload, stages files with runOcr=false, and submits draft_token + quote_date on save', async () => {
  const createdPayloads = [];
  const draftUploads = [];
  globalThis.trackingFixture = {
    auth: { allowedMenus: ['samples'] },
    request: async (name, args) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: [],
            permissions: { can_create: true, can_edit_sales: true, can_view_sales: true, can_upload_documents: true },
          },
        };
      }
      if (name === 'uploadDraftSampleDocuments') {
        draftUploads.push(args);
        return {
          data: {
            draft_token: '0123456789abcdef0123456789abcdef',
            documents: [{ file_id: 'aaaa1111bbbb2222', filename: 'Teklif_2026.pdf', ok: true, status: 'STORED_NO_OCR', category_label: 'Teklif PDF' }],
            ok_count: 1,
            failed_count: 0,
            suggested_fields: {},
            extracted_fields: [],
            requested_tests: [],
          },
        };
      }
      if (name === 'createSample') {
        createdPayloads.push(args[0]);
        return {
          data: {
            id: 501,
            study_code: 'TLP2026-001',
            request_code: 'TLP2026-001',
            glp_type: args[0].glp_type,
            sponsor_name: args[0].sponsor_name,
            test_item_name: args[0].test_item_name,
            requested_analysis: args[0].requested_analysis,
            contacts: args[0].contacts,
            status: 'EXPECTED',
            dates: {},
            workflow: [],
            draft_documents_result: {
              documents: [{ id: 10, filename: 'Teklif_2026.pdf', ok: true, status: 'STORED_NO_OCR', category_label: 'Teklif PDF' }],
              ok_count: 1,
              failed_count: 0,
              applied: [],
              differences: [],
              propagated_to: [],
              requested_tests: [],
            },
          },
        };
      }
      return { data: {} };
    },
  };
  let view;
  await act(async () => { view = create(React.createElement(SampleTracking)); });
  try {
    const newBtn = view.root.findAllByType('button').find((b) => text(b).includes('Yeni Kayıt'));
    await act(async () => newBtn.props.onClick());

    // Non-OCR quote and customer approval must be two separate upload buttons inside Yeni Kayıt
    assert.ok(text(view.root).includes('Teklif PDF’i ve Müşteri Onay Beyanını Yükleyin'));
    const quoteInput = view.root.findByProps({ 'data-testid': 'draft-upload-quote_pdf' });
    const approvalInput = view.root.findByProps({ 'data-testid': 'draft-upload-customer_approval' });
    assert.ok(quoteInput, 'Expected separate quote_pdf file input inside Yeni Kayıt drawer');
    assert.ok(approvalInput, 'Expected separate customer_approval file input inside Yeni Kayıt drawer');

    // Selecting quote PDF runs quotation OCR (runOcr: true & docRole: 'quote_pdf')
    await act(async () => {
      await quoteInput.props.onChange({ target: { files: [{ name: 'Teklif_2026.pdf' }], value: '' } });
    });
    assert.equal(draftUploads.length, 1);
    assert.deepEqual(draftUploads[0][2], { runOcr: true, docRole: 'quote_pdf' });

    // Selecting customer approval stages separately without OCR (runOcr: false & docRole: 'customer_approval')
    await act(async () => {
      await approvalInput.props.onChange({ target: { files: [{ name: 'Onay_Mail.png' }], value: '' } });
    });
    assert.equal(draftUploads.length, 2);
    assert.deepEqual(draftUploads[1][2], { runOcr: false, docRole: 'customer_approval' });

    // User fills quote-stage fields (TIIS-only fields like Test Item Name & Billing Company stay in Step 02)
    const labelInput = (labelText) => {
      const label = view.root.findAllByType('label').find((l) => text(l).includes(labelText) && l.findAllByType('input').length > 0);
      assert.ok(label, `Expected label with input containing ${labelText}`);
      return label.findByType('input');
    };
    assert.equal(view.root.findAllByType('label').some((l) => text(l).includes('Test maddesinin adı')), false);
    assert.equal(view.root.findAllByType('label').some((l) => text(l).includes('Fatura edilecek firma')), false);
    await act(async () => labelInput('Teklif no').props.onChange({ target: { value: 'T26-9910' } }));
    await act(async () => labelInput('Teklif tarihi').props.onChange({ target: { value: '2026-12-10' } }));
    await act(async () => labelInput('Satış Sorumlusu').props.onChange({ target: { value: 'İlknur Toklu' } }));

    const saveBtn = view.root.findAllByType('button').find((b) => text(b) === 'Kaydet');
    assert.ok(saveBtn);
    await act(async () => saveBtn.props.onClick());

    assert.equal(createdPayloads.length, 1);
    assert.equal(createdPayloads[0].draft_token, '0123456789abcdef0123456789abcdef');
    assert.equal(createdPayloads[0].quote_no, 'T26-9910');
    assert.equal(createdPayloads[0].quote_date, '2026-12-10');
    assert.equal(createdPayloads[0].sales_manager, 'İlknur Toklu');
  } finally {
    view.unmount();
  }
});

for (const [name, owned] of [
  ['Teknisyen', []], ['Satış', []], ['Numune Kabul', ['11']], ['TBY', ['14']],
  ['Satış ve Numune Kabul', ['11']], ['Sistem yöneticisi', ['11', '14']],
]) {
  test(name + ' sees unified LabOpsWorkflow (Option A) and edits only its assigned steps', async () => {
    const permissions = { can_view_sales: true, can_view_trm: true, can_view_planning: true,
      can_edit_sales: name.includes('Satış') || name.includes('Sistem'), can_edit_trm: owned.includes('11'), can_assign_planning: owned.includes('14') };
    const ctx = await open({ menus: ['samples'], permissions });
    try {
      assert.equal(ctx.view.root.findAllByProps({ 'data-testid': 'lab-lifecycle-steps' }).length, 0);
      const step11 = ctx.view.root.findByProps({ 'data-testid': 'lab-ops-step-11' });
      const step14 = ctx.view.root.findByProps({ 'data-testid': 'lab-ops-step-14' });
      assert.equal(step11.findAllByProps({ 'data-testid': 'lab-ops-complete-11' }).length > 0, owned.includes('11'));
      const assignBtn = step14.findAllByProps({ 'data-testid': 'lab-ops-step-14-assign-sd-btn' })[0];
      assert.equal(Boolean(assignBtn), owned.includes('14'));
      if (assignBtn) {
        await act(async () => assignBtn.props.onClick());
        assert.ok(step14.findByProps({ 'data-testid': 'lab-ops-step-14-sd-save' }));
        const back = step14.findAllByType('button').find(b => text(b) === 'Vazgeç');
        await act(async () => back.props.onClick());
      }
      readOnlyResult(ctx);
    } finally { ctx.view.unmount(); }
  });
}
