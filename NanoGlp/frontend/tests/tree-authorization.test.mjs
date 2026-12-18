import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';

const root = dirname(fileURLToPath(import.meta.url));
const temporary = await mkdtemp(join(root, '.tree-auth-'));
after(() => rm(temporary, { recursive: true, force: true }));

const authBundle = join(temporary, 'auth-context.mjs');
await build({
  stdin: {
    contents: "export * from '../src/state/AuthContext.jsx';",
    resolveDir: root,
  },
  outfile: authBundle,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'auth-test-stubs',
    setup(builder) {
      builder.onResolve({ filter: /services\/api$|services\/activity$/ }, args => ({ path: args.path, namespace: 'stub' }));
      builder.onLoad({ filter: /.*/, namespace: 'stub' }, () => ({
        contents: `
          export const TOKEN_STORAGE_KEY = 't';
          export const USER_STORAGE_KEY = 'u';
          export const ACTIVITY_STORAGE_KEY = 'a';
          export const getMe = async () => ({ data: {} });
          export const loginApi = async () => ({ data: {} });
          export const logoutApi = async () => ({});
          export const openActivityApi = async () => ({});
          export const heartbeatActivityApi = async () => ({});
          export const activityId = () => 'id';
          export const ensureActivitySession = () => ({ id: 's' });
          export const newActivitySession = () => ({ id: 's' });
          export const readActivitySession = () => ({ id: 's' });
          export const startActivityTracker = () => ({ stop() {} });
        `,
      }));
    },
  }],
});

const authMod = await import(pathToFileURL(authBundle));

test('hasUserCapability evaluates effective_capabilities and safe fallbacks', () => {
  assert.equal(typeof authMod.hasUserCapability, 'function');

  // Explicit effective_capabilities from backend is authoritative
  const restrictedSales = {
    role: 'SALES',
    roles: ['SALES'],
    effective_capabilities: {
      'visibility.financials': false,
      'visibility.audit_logs': false,
      'sample.export_excel': false,
      'workflow.step_01': true,
    },
  };
  assert.equal(authMod.hasUserCapability(restrictedSales, 'visibility.financials'), false);
  assert.equal(authMod.hasUserCapability(restrictedSales, 'sample.export_excel'), false);
  assert.equal(authMod.hasUserCapability(restrictedSales, 'workflow.step_01'), true);

  // Delegated QA user with explicit visibility.audit_logs=true
  const delegatedQa = {
    role: 'QA',
    roles: ['QA'],
    effective_capabilities: { 'visibility.audit_logs': true },
  };
  assert.equal(authMod.hasUserCapability(delegatedQa, 'visibility.audit_logs'), true);

  // SALES_MANAGER has default allowed menus and routes cleanly
  assert.ok(Array.isArray(authMod.DEFAULT_ALLOWED_MENUS_BY_ROLE.SALES_MANAGER));
  assert.ok(authMod.DEFAULT_ALLOWED_MENUS_BY_ROLE.SALES_MANAGER.includes('samples'));
  assert.equal(authMod.getDefaultRouteForRole('SALES_MANAGER', ['dashboard', 'samples']), '/samples');
});
