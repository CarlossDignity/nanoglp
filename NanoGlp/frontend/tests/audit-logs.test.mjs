import { webcrypto } from 'node:crypto';
import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

if (!globalThis.crypto) Object.defineProperty(globalThis, 'crypto', { value: webcrypto, configurable: true });
const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.audit-logs-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'audit-bundle.mjs');

const sampleApiNames = [
  'getRawStudyOverview', 'getRawReviewQueue', 'getRawVerificationWorkspace', 'uploadRawScanBatch',
  'getRawScanBatchPdf', 'retryRawScanBatchOcr', 'getRawScanPageImage', 'submitRawFieldReview',
  'linkSharedRawSource', 'recordCustomerDraftApproval', 'approveFinalReportRawData', 'completeStudy',
  'downloadUnifiedDraftReportDocx', 'uploadStudyRawForm', 'getAcuteForm', 'saveAcuteDigital',
  'uploadAcuteSource', 'downloadAcuteSource', 'readAcutePage', 'getAcuteImage',
  'getSamples', 'getSample', 'getSampleDocuments', 'createSample', 'updateSample', 'planSample',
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
    contents: `
      export { AuthProvider, useAuth } from '../src/state/AuthContext.jsx';
      export { default as AuditLogs } from '../src/pages/AuditLogs.jsx';
      export { default as Guard } from '../src/components/ProtectedRoute.jsx';
      export { default as Sidebar } from '../src/components/Sidebar.jsx';
      export { default as UntitledShell } from '../src/components/UntitledShell.jsx';
      export { default as SampleTracking } from '../src/pages/SampleTracking.jsx';
    `,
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
    name: 'audit-boundaries',
    setup(b) {
      b.onResolve({ filter: /^\.\/(FormManualEntrySheet|SdReportWorkspace|CytotoxicityWorkspace|StudyApprovalsPanel|NotificationBell|AnimalOrder|SalesOpsWorkflow|AcuteStudyForms)$/ }, (args) => ({ path: args.path, namespace: 'stub' }));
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
      b.onResolve({ filter: /services\/api$|state\/PreferencesContext$|^react-router-dom$/ }, (args) => ({ path: args.path, namespace: 'fixture' }));
      b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => {
        if (path.endsWith('PreferencesContext')) {
          return {
            resolveDir: root,
            contents: `
              import React from 'react';
              export const usePreferences = () => ({ theme: 'light', lang: 'tr', t: (tr) => tr, tr: (s) => s, syncUserLanguagePreference: () => {} });
              export const ThemeLanguageControls = () => null;
            `,
          };
        }
        if (path === 'react-router-dom') {
          return {
            resolveDir: root,
            contents: `
              import React from 'react';
              export const useLocation = () => ({ pathname: globalThis.auditFixture?.pathname || '/audit-logs', search: globalThis.auditFixture?.search || '' });
              export const useNavigate = () => (to) => globalThis.auditFixture?.navigations.push(to);
              export const useSearchParams = () => {
                const params = new URLSearchParams(globalThis.auditFixture?.search || '');
                const setParams = (next) => {
                  const sp = next instanceof URLSearchParams ? next : new URLSearchParams(next);
                  const str = sp.toString();
                  if (globalThis.auditFixture) globalThis.auditFixture.search = str ? '?' + str : '';
                };
                return [params, setParams];
              };
              export const Navigate = ({ to }) => React.createElement('span', { 'data-redirect': to }, 'Redirect');
              export const NavLink = ({ to, children }) => React.createElement('a', { href: to }, typeof children === 'function' ? children({ isActive: false }) : children);
            `,
          };
        }
        const extraSampleMocks = sampleApiNames.map((name) => `export const ${name} = (...a) => globalThis.auditFixture.callSampleApi('${name}', ...a);`).join('\n');
        return {
          resolveDir: root,
          contents: `
            export const TOKEN_STORAGE_KEY = 'token';
            export const USER_STORAGE_KEY = 'user';
            export const getMe = () => globalThis.auditFixture.getMe();
            export const touchSessionApi = async () => ({ data: { status: 'ok' } });
            export const openActivityApi = async () => ({ data: {} });
            export const heartbeatActivityApi = async () => ({ data: {} });
            export const loginApi = async () => ({ data: {} });
            export const logoutApi = async () => ({ data: {} });
            export const getAuditLogs = (params) => globalThis.auditFixture.getAuditLogs(params);
            export const getAuditLogFilters = () => globalThis.auditFixture.getAuditLogFilters();
            export const extractError = (_, fallback) => fallback;
            export const extractBlobError = async (_, fallback) => fallback;
            ${extraSampleMocks}
          `,
        };
      });
    },
  }],
});

const { AuthProvider, AuditLogs, Guard, Sidebar, UntitledShell, SampleTracking } = await import(pathToFileURL(entry));

const txt = (node) => {
  if (!node) return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  return (node.children || []).map(txt).join(' ');
};

function setupFixture(role = 'SYSADMIN', { search = '', pathname = '/audit-logs' } = {}) {
  const storage = new Map();
  globalThis.localStorage = {
    getItem: (k) => storage.get(k) || null,
    setItem: (k, v) => storage.set(k, v),
    removeItem: (k) => storage.delete(k),
  };
  const user = {
    id: 1,
    username: role === 'SYSADMIN' ? 'yigit' : 'other_user',
    role,
    roles: [role],
    full_name: role === 'SYSADMIN' ? 'Yiğit Kadir' : 'Diğer Kullanıcı',
    allowed_menus: ['dashboard', 'samples', 'users', 'settings', 'access_logs'],
  };
  storage.set('token', 'jwt-token');
  storage.set('user', JSON.stringify(user));
  globalThis.window = new EventTarget();

  const sampleRecord = {
    id: 59,
    study_code: 'GLP2026-059',
    official_study_code: 'GLP2026-059',
    request_code: 'TLP2026-059',
    sponsor_name: 'Acme Medikal',
    test_item_name: 'Kateter',
    requested_analysis: 'Sitotoksisite',
    status: 'ONGOING',
    status_label: 'Devam eden',
    ongoing_phase: 'IN_EXPERIMENT',
    glp_type: 'GLP',
    sales_manager: 'İlknur Toklu',
    study_director_name: 'Ezgi Nur AKIN',
    study_note: 'Özel not',
    dates: { start: '2026-12-01', end: '2026-12-20' },
    report_status: { is_draft_overdue: false, draft_delivered: false, final_sent: false },
    is_draft_report_overdue: false,
    is_overdue: false,
    overdue_reasons: [],
    workflow_progress: { done: 3, total: 11, abroad: 0 },
    progress: 3,
    documents: [],
    test_records: [],
    sample_permissions: { can_delete: role === 'SYSADMIN' },
  };

  const f = (globalThis.auditFixture = {
    user,
    pathname,
    search,
    navigations: [],
    auditRequests: [],
    filterRequests: 0,
    getMe: async () => ({ data: user }),
    getAuditLogFilters: async () => {
      f.filterRequests += 1;
      return {
        data: {
          users: [
            { id: 1, username: 'yigit', full_name: 'Yiğit Kadir', email: 'yigit@nanolab.com', is_active: true },
            { id: 2, username: 'ilknur.toklu', full_name: 'İlknur Toklu', email: 'ilknur@nanolab.com', is_active: true },
            { id: null, username: 'eski.personel', full_name: 'Eski Personel', email: 'eski@nanolab.com', is_active: false },
          ],
          studies: [
            { code: 'GLP2026-059', request_code: 'TLP2026-059', label: 'GLP2026-059 (TLP2026-059) · Acme Medikal' },
            { code: 'GLP2026-099', request_code: null, label: 'GLP2026-099' },
          ],
          categories: [
            { key: 'CREATE', label: 'Oluşturma' },
            { key: 'UPDATE', label: 'Güncelleme' },
            { key: 'DELETE', label: 'Silme' },
            { key: 'EXPORT', label: 'Dışa Aktarım / İndirme' },
          ],
          modules: [
            { key: 'SAMPLES', label: 'Numune & Çalışma Takip' },
            { key: 'SALES_OPS', label: 'Satış & Operasyon' },
            { key: 'EXPORT', label: 'Dışa Aktarım & İndirme' },
          ],
        },
      };
    },
    getAuditLogs: async (params) => {
      f.auditRequests.push(params);
      return {
        data: {
          total: 55,
          page: params.page || 1,
          page_size: params.page_size || 50,
          timezone: 'Europe/Istanbul',
          items: [
            {
              id: 101,
              timestamp: '2026-12-16T11:30:00+00:00',
              actor: { id: 2, username: 'ilknur.toklu', full_name: 'İlknur Toklu', email: 'ilknur@nanolab.com' },
              study_code: 'GLP2026-059',
              request_code: 'TLP2026-059',
              module: 'SAMPLES',
              module_label: 'Numune & Çalışma Takip',
              category: 'UPDATE',
              category_label: 'Güncelleme',
              action: 'UPDATE_SAMPLE',
              action_label: 'Numune / çalışma bilgisi güncellendi',
              summary: 'İlknur Toklu, GLP2026-059 kaydında Çalışma Notu bilgisini güncelledi.',
              reason: null,
              changes: [
                { field: 'study_note', label: 'Çalışma Notu', old: 'Boş', new: 'Özel not' },
              ],
              entity_name: 'SampleRecord',
              entity_id: 59,
              raw_old_values: { study_note: null },
              raw_new_values: { study_note: 'Özel not' },
            },
          ],
        },
      };
    },
    callSampleApi: async (name) => {
      if (name === 'getSamples') {
        return {
          data: {
            items: [sampleRecord],
            summary: { total: 1, glp: 1, non_glp: 0, ongoing: 1, planned: 0, waiting: 0, completed: 0, cancelled: 0 },
            study_directors: [],
            sales_managers: ['İlknur Toklu'],
          },
        };
      }
      if (name === 'getSample') return { data: sampleRecord };
      if (name === 'getSampleDocuments') return { data: [] };
      if (name === 'getSampleSalesOps') return { data: null };
      return { data: {} };
    },
  });
  return f;
}

async function mount(child) {
  let tree;
  await act(async () => {
    tree = create(React.createElement(AuthProvider, null, child));
  });
  return tree;
}

for (const role of ['SYSADMIN', 'ADMIN', 'SALES', 'TFM']) {
  test(`${role}: UntitledShell, Sidebar, Guard and AuditLogs enforce strict SYSADMIN-only access`, async () => {
    const f = setupFixture(role);
    const allowed = role === 'SYSADMIN';
    const tree = await mount(
      React.createElement(
        React.Fragment,
        null,
        React.createElement(Sidebar),
        React.createElement(UntitledShell, null, React.createElement('div', null, 'Body')),
        React.createElement(Guard, { strictSysadminOnly: true }, React.createElement('p', null, 'Secret Audit View')),
        React.createElement(AuditLogs),
      )
    );
    try {
      const links = tree.root.findAllByType('a').map((a) => a.props.href);
      assert.equal(links.includes('/audit-logs'), allowed, `${role} /audit-logs link mismatch`);
      assert.equal(links.includes('/access-logs'), allowed, `${role} /access-logs link mismatch`);
      assert.equal(txt(tree.root).includes('Secret Audit View'), allowed);
      assert.equal(f.auditRequests.length, allowed ? 1 : 0);
      assert.equal(f.filterRequests, allowed ? 1 : 0);
    } finally {
      await act(async () => tree.unmount());
    }
  });
}

test('AuditLogs renders readable Turkish diffs, toggles technical JSON, filters by study/person, and supports URL study_code', async () => {
  const f = setupFixture('SYSADMIN', { search: '?study_code=GLP2026-059' });
  const tree = await mount(React.createElement(AuditLogs));
  try {
    // Initial request honors ?study_code=GLP2026-059
    assert.equal(f.auditRequests.length, 1);
    assert.equal(f.auditRequests[0].study_code, 'GLP2026-059');

    const fullText = txt(tree.root);
    assert.match(fullText, /İlknur Toklu, GLP2026-059 kaydında Çalışma Notu bilgisini güncelledi\./);
    assert.match(fullText, /Çalışma Notu/);
    assert.match(fullText, /Özel not/);
    assert.match(fullText, /Güncelleme/);
    assert.match(fullText, /Numune & Çalışma Takip/);
    // Raw JSON hidden by default
    assert.equal(fullText.includes('"study_note"'), false);

    // Toggle technical details
    const techBtn = tree.root.findByProps({ 'data-testid': 'audit-tech-toggle-101' });
    await act(async () => techBtn.props.onClick());
    assert.equal(txt(tree.root).includes('"study_note"'), true);

    // Click actor pill filters by user_id: 2
    const actorBtn = tree.root.findByProps({ 'data-testid': 'audit-actor-pill-101' });
    await act(async () => actorBtn.props.onClick());
    assert.equal(f.auditRequests.at(-1).user_id, 2);

    // Toggle include_auth
    const authToggle = tree.root.findByProps({ 'data-testid': 'audit-include-auth-toggle' });
    await act(async () => authToggle.props.onChange({ target: { checked: true } }));
    assert.equal(f.auditRequests.at(-1).include_auth, true);

    // Pagination next page
    const nextBtn = tree.root.findByProps({ 'data-testid': 'audit-next-page' });
    await act(async () => nextBtn.props.onClick());
    assert.equal(f.auditRequests.at(-1).page, 2);
  } finally {
    await act(async () => tree.unmount());
  }
});

test('SampleTracking drawer shows Denetim İzi shortcut ONLY for strict SYSADMIN and navigates with study_code', async () => {
  // 1. SYSADMIN sees button and clicking navigates to /audit-logs?study_code=GLP2026-059
  const fAdmin = setupFixture('SYSADMIN', { pathname: '/samples' });
  const treeAdmin = await mount(React.createElement(SampleTracking));
  try {
    const row = treeAdmin.root.findAllByType('tr').find((tr) => txt(tr).includes('GLP2026-059'));
    assert.ok(row, 'expected sample row');
    await act(async () => row.props.onClick());
    const auditBtn = treeAdmin.root.findByProps({ 'data-testid': 'drawer-audit-trail-btn' });
    await act(async () => auditBtn.props.onClick());
    assert.equal(fAdmin.navigations.at(-1), '/audit-logs?study_code=GLP2026-059');
  } finally {
    await act(async () => treeAdmin.unmount());
  }

  // 2. ADMIN does NOT see Denetim İzi button
  setupFixture('ADMIN', { pathname: '/samples' });
  const treeNonStrict = await mount(React.createElement(SampleTracking));
  try {
    const row = treeNonStrict.root.findAllByType('tr').find((tr) => txt(tr).includes('GLP2026-059'));
    assert.ok(row, 'expected sample row');
    await act(async () => row.props.onClick());
    const btns = treeNonStrict.root.findAllByProps({ 'data-testid': 'drawer-audit-trail-btn' });
    assert.equal(btns.length, 0);
  } finally {
    await act(async () => treeNonStrict.unmount());
  }
});

test('AuditLogs resets study filter back to ALL when URL query ?study_code= is cleared via navigation', async () => {
  const f = setupFixture('SYSADMIN', { search: '?study_code=GLP2026-059' });
  const tree = await mount(React.createElement(AuditLogs));
  try {
    assert.equal(f.auditRequests.at(-1).study_code, 'GLP2026-059');
    // Simulate navigating back to /audit-logs (clearing ?study_code=)
    f.search = '';
    await act(async () => {
      tree.update(React.createElement(AuthProvider, null, React.createElement(AuditLogs)));
    });
    assert.equal(f.auditRequests.at(-1).study_code, undefined);
  } finally {
    await act(async () => tree.unmount());
  }
});
