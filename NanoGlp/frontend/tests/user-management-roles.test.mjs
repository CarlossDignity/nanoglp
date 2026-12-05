import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { act, create } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temporary = await mkdtemp(join(root, '.user-roles-'));
after(() => rm(temporary, { recursive: true, force: true }));
const entry = join(temporary, 'user-management.mjs');

await build({
  stdin: {
    contents: "export { default } from '../src/pages/UserManagement.jsx';",
    resolveDir: root,
  },
  outfile: entry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [{
    name: 'user-management-boundaries',
    setup(builder) {
      builder.onResolve({ filter: /state\/AuthContext$|components\/NotificationSettingsPanel$/ },
        args => ({ path: args.path, namespace: 'fixture' }));
      builder.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({
        contents: path.endsWith('AuthContext')
          ? "export const useAuth = () => ({ user: { id: 1 }, isSysAdmin: true }); export const USER_ADMIN_ROLES = ['SYSADMIN', 'ADMIN']; export const getUserRoles = user => user?.roles || [user?.role].filter(Boolean);"
          : 'export default function Notifications() { return null; }',
      }));
      builder.onResolve({ filter: /services\/api$/ }, args => ({ path: args.path, namespace: 'api-fixture' }));
      builder.onLoad({ filter: /.*/, namespace: 'api-fixture' }, () => ({
        contents: `
          export const getUsers = async () => ({ data: [globalThis.userRolesFixture.user] });
          export const getRoles = async () => ({ data: [
            { role_code: 'TECHNICIAN', role_label: 'Teknisyen' },
            { role_code: 'STUDY_DIRECTOR', role_label: 'Çalışma Yöneticisi' },
          ] });
          export const updateUser = async (id, payload) => {
            const fixture = globalThis.userRolesFixture;
            fixture.updates.push({ id, roles: payload.roles });
            fixture.user = { ...fixture.user, ...payload };
          };
          export const createUser = () => {};
          export const createRole = () => {};
          export const updateRole = () => {};
          export const deleteRole = () => {};
          export const deleteUser = () => {};
          export const extractError = (_, fallback) => fallback;
        `,
      }));
    },
  }],
});

const { default: UserManagement } = await import(pathToFileURL(entry));

test('selects two roles for an existing account and later saves only the retained role', async t => {
  globalThis.userRolesFixture = {
    user: { id: 2, username: 'test_operator', full_name: 'Test User', role: 'TECHNICIAN' },
    updates: [],
  };
  let view;
  t.after(async () => {
    await act(async () => { view?.unmount(); });
    delete globalThis.userRolesFixture;
  });
  await act(async () => { view = create(React.createElement(UserManagement)); });

  const open = async () => {
    await act(async () => view.root.findByProps({ 'aria-label': 'Test User kullanıcısını düzenle' }).props.onClick());
  };
  const checkbox = label => view.root.findAllByType('label')
    .find(item => item.children.includes(label))
    .findByType('input');
  const submit = async () => {
    await act(async () => view.root.findByType('form').props.onSubmit({ preventDefault() {} }));
  };

  await open();
  assert.equal(checkbox('Teknisyen').props.checked, true);
  assert.equal(checkbox('Çalışma Yöneticisi').props.checked, false);
  await act(async () => checkbox('Çalışma Yöneticisi').props.onChange({ target: { checked: true } }));
  await submit();
  await open();
  assert.equal(checkbox('Çalışma Yöneticisi').props.checked, true);
  await act(async () => checkbox('Çalışma Yöneticisi').props.onChange({ target: { checked: false } }));
  await submit();
  assert.deepEqual(globalThis.userRolesFixture.updates, [
    { id: 2, roles: ['TECHNICIAN', 'STUDY_DIRECTOR'] },
    { id: 2, roles: ['TECHNICIAN'] },
  ]);
});
