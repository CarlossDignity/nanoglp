import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.report-download-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'report.mjs');
await build({
  stdin: {
    contents: `export { default as Studies } from '../src/pages/Studies.jsx';
      export { default as api, extractBlobError } from '../src/services/api.js';`,
    resolveDir: root,
  },
  outfile: entry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'report-page-boundaries',
    setup(builder) {
      builder.onResolve({
        filter: /state\/(AuthContext|PreferencesContext)$|^react-router-dom$|components\/StudyRawDataModal$/,
      }, args => ({ path: args.path, namespace: 'report-test' }));
      builder.onLoad({ filter: /.*/, namespace: 'report-test' }, ({ path }) => {
        if (path.endsWith('AuthContext')) {
          return { contents: 'export const getUserRoles = user => user.roles || [user.role]; export const useAuth = () => ({ user: { role: "STUDY_DIRECTOR" } });' };
        }
        if (path.endsWith('PreferencesContext')) {
          return { contents: 'export const usePreferences = () => ({ formatStatusBadge: value => value });' };
        }
        if (path === 'react-router-dom') {
          return { contents: 'export const useNavigate = () => () => {}; export const useSearchParams = () => [new URLSearchParams(), () => {}];' };
        }
        return { contents: 'export default function ReportModal() { return null; }' };
      });
    },
  }],
});
const { Studies, api, extractBlobError } = await import(pathToFileURL(entry));
const text = node => node.children.map(child => typeof child === 'string' ? child : text(child)).join('');
const asBlob = detail => new Blob([JSON.stringify({ detail })], { type: 'application/json' });

test('document errors show both string and structured API details', async () => {
  assert.equal(await extractBlobError({ response: { data: asBlob('İndirme reddedildi.') } }), 'İndirme reddedildi.');
  assert.equal(
    await extractBlobError({ response: { data: { detail: { message: 'Eksik PDF.' } } } }),
    'Eksik PDF.',
  );
  assert.equal(await extractBlobError({ response: { data: new Blob(['not JSON']) } }, 'Fallback'), 'Fallback');
});

test('a blocked report explains why beside its card, then downloads when available', async t => {
  const detail = {
    code: 'MISSING_RAW_DATA_OR_SCAN',
    message: 'Taslak rapor engellendi: Eksik ham veri girişi veya yüklenmemiş tarama (PDF) bulunuyor.',
    blocking_reasons: ['FM.084: Taranmış PDF kaynağı yüklenmemiş.'],
  };
  const saved = [];
  const calls = [];
  const previous = {
    adapter: api.defaults.adapter, window: globalThis.window, document: globalThis.document, storage: globalThis.localStorage,
  };
  let available = false;
  globalThis.localStorage = { getItem: () => null };
  globalThis.window = {
    alert() { assert.fail('Report errors should be shown on the card.'); },
    URL: { createObjectURL: () => 'blob:document-test', revokeObjectURL() {} },
  };
  globalThis.document = {
    body: { appendChild() {} },
    createElement: () => ({ click() { saved.push(this.download); }, remove() {} }),
  };
  api.defaults.adapter = async config => {
    calls.push(config.url);
    if (!available) throw { response: { status: 409, data: asBlob(detail) } };
    return { data: new Blob(['document']), status: 200, statusText: 'OK', headers: {}, config };
  };
  let view;
  t.after(async () => {
    await act(async () => { view?.unmount(); });
    api.defaults.adapter = previous.adapter;
    globalThis.window = previous.window;
    globalThis.document = previous.document;
    globalThis.localStorage = previous.storage;
  });
  await act(async () => {
    view = create(React.createElement(Studies, {
      studies: [{ id: 1, study_code: 'GLP-TEST-001', title: 'Test study', status: 'APPROVED' }],
    }));
  });
  const download = () => view.root.findAllByType('button').find(button => text(button).includes('Study Report İndir'));
  await act(async () => { await download().props.onClick(); });
  assert.equal(text(view.root.findByProps({ role: 'alert' })), detail.message);
  assert.deepEqual(saved, []);
  available = true;
  const scheduleTimeout = globalThis.setTimeout;
  t.mock.method(globalThis, 'setTimeout', (callback, delay, ...args) => {
    if (delay === 5000) {
      callback(...args);
      return;
    }
    return scheduleTimeout(callback, delay, ...args);
  });
  await act(async () => { await download().props.onClick(); });
  assert.equal(view.root.findAllByProps({ role: 'alert' }).length, 0);
  assert.deepEqual(saved, ['GLP-TEST-001_Draft_Report.docx']);
  assert.deepEqual(calls, ['/studies/1/fm084/draft', '/studies/1/fm084/draft']);
});
