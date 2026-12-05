import assert from 'node:assert/strict';
import { test, after } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.contact-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'component.mjs');
await build({
  stdin: {
    resolveDir: root,
    contents: "export {default as Users} from '../src/pages/UserManagement.jsx'; export {default as Personnel} from '../src/pages/Personnel.jsx';",
  },
  outfile: entry, bundle: true, platform: 'node', format: 'esm', packages: 'external',
  plugins: [{ name: 'boundaries', setup(b) {
    b.onResolve({ filter: /services\/api$|state\/AuthContext$|state\/PreferencesContext$/ }, args => ({ path: args.path, namespace: 'fixture' }));
    b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => ({ contents:
      path.includes('AuthContext') ? 'export const USER_ADMIN_ROLES = ["SYSADMIN", "ADMIN"]; export const getUserRoles = user => user.roles || [user.role]; export const useAuth=()=>globalThis.contactFixture.auth;' :
      path.includes('PreferencesContext') ? "export const usePreferences=()=>({t:key=>key,tr:value=>value,lang:'tr'});" :
      `export const getUsers=()=>globalThis.contactFixture.getUsers();
       export const getRoles=()=>globalThis.contactFixture.getRoles();
       export const createUser=data=>globalThis.contactFixture.create(data);
       export const updateUser=(id,data)=>globalThis.contactFixture.update(id,data);
       export const deleteUser=async()=>({data:{}});
       export const createRole=async()=>({data:{}});
       export const updateRole=async()=>({data:{}});
       export const deleteRole=async()=>({data:{}});
       export const getDailyWorkload=()=>globalThis.contactFixture.daily();
       export const getWeeklyWorkload=()=>globalThis.contactFixture.weekly();
       export const createPersonnel=data=>globalThis.contactFixture.createPersonnel(data);
       export const getNotificationSettings=async()=>({data:{}});
       export const updateNotificationSettings=async()=>({data:{}});
       export const checkNotificationsNow=async()=>({data:{}});
       export const sendTestNotificationEmail=async()=>({data:{}});
       export const extractError=(_,fallback)=>fallback;`
    }));
  } }],
});
const { Users, Personnel } = await import(pathToFileURL(entry));
const txt = node => node.children.map(child => typeof child === 'string' ? child : txt(child)).join('');

function setup() {
  const f = globalThis.contactFixture = {
    people: [{ id: 2, username: 'tech.alpha', full_name: 'Tech Alpha', role: 'TECHNICIAN',
      email: 'old@example.com', phone: '555', max_daily_hours: 9, is_active: true }],
    calls: [], personnelCalls: [],
    auth: { user: { id: 1, username: 'admin' }, isSysAdmin: true, isReadOnly: false,
      role: 'SYSADMIN', refreshUser: async () => {} },
    getUsers: async () => ({ data: f.people }),
    getRoles: async () => ({ data: [
      { role_code: 'TECHNICIAN', role_label: 'Teknisyen', allowed_menus: ['my_tasks'] },
      { role_code: 'SYSADMIN', role_label: 'Yönetici', allowed_menus: ['users'] },
    ] }),
    create: async data => { f.calls.push(['create', data]); f.people = [...f.people, { id: 3, ...data }]; return { data: f.people.at(-1) }; },
    update: async (id, data) => { f.calls.push(['update', id, data]); f.people = f.people.map(person => person.id === id ? { ...person, ...data } : person); return { data: f.people.find(person => person.id === id) }; },
    daily: async () => ({ data: { personnel: f.people.map(person => ({
      ...person, personnel_id: person.id, total_minutes: 0, tasks: [], exceeds_limit: false,
    })), active_dates: [], limit_minutes: 540 } }),
    weekly: async () => ({ data: { personnel: f.people.map(person => ({
      ...person, personnel_id: person.id, daily: [], weekly_total_minutes: 0, weekly_task_count: 0,
    })), days: ['2026-11-09','2026-11-10','2026-11-11','2026-11-12','2026-11-13','2026-11-14','2026-11-15'], week_start: '2026-11-09' } }),
    createPersonnel: async data => { f.personnelCalls.push(data); return { data: {} }; },
  };
  return f;
}

async function mount(Component) {
  let view;
  await act(async () => { view = create(React.createElement(Component)); });
  return view;
}
async function edit(view) {
  await act(async () => view.root.findByProps({ 'aria-label': 'Tech Alpha kullanıcısını düzenle' }).props.onClick());
}
async function change(view, label, value) {
  await act(async () => view.root.findByProps({ 'aria-label': label }).props.onChange({ target: { value } }));
}
async function save(view) {
  await act(async () => view.root.findByType('form').props.onSubmit({ preventDefault() {} }));
}

test('clicking a person opens contact fields; phone persists through save/reopen', async () => {
  const f = setup(), view = await mount(Users);
  try {
    await edit(view);
    assert.equal(view.root.findByProps({ 'aria-label': 'Telefon' }).props.value, '555');
    assert.equal(view.root.findByProps({ 'aria-label': 'Telefon' }).props.maxLength, 60);
    await change(view, 'Telefon', ' +90 555 123 45 67 ');
    await save(view);
    const body = f.calls[0][2];
    assert.equal(body.phone, '+90 555 123 45 67');
    assert.equal(body.email, 'old@example.com');
    assert.equal(Object.hasOwn(body, 'password'), false);
    await edit(view);
    assert.equal(view.root.findByProps({ 'aria-label': 'Telefon' }).props.value, '+90 555 123 45 67');
  } finally { await act(async () => view.unmount()); }
});

test('clearing phone sends null and preserves email, role and password', async () => {
  const f = setup(), view = await mount(Users);
  try {
    await edit(view);
    await change(view, 'Telefon', '');
    await save(view);
    assert.equal(f.calls[0][2].phone, null);
    assert.equal(f.calls[0][2].email, 'old@example.com');
    assert.deepEqual(f.calls[0][2].roles, ['TECHNICIAN']);
    assert.equal(Object.hasOwn(f.calls[0][2], 'password'), false);
  } finally { await act(async () => view.unmount()); }
});

test('new user form includes optional phone alongside corporate email', async () => {
  const f = setup(), view = await mount(Users);
  try {
    await act(async () => view.root.findAllByType('button').find(button => txt(button).includes('Yeni Kullanıcı Ekle')).props.onClick());
    await act(async () => {
      view.root.findByProps({ placeholder: 'Örn: ozkan.bey, anoop, invivo_3' }).props.onChange({ target: { value: 'phone.qa' } });
    });
    await act(async () => {
      view.root.findByProps({ placeholder: 'Örn: Özkan Bey (Genel Müdür)' }).props.onChange({ target: { value: 'Phone QA' } });
    });
    await act(async () => view.root.findByProps({ type: 'password' }).props.onChange({ target: { value: 'QA-password-123' } }));
    await change(view, 'Telefon', ' +90 555 999 00 11 ');
    await change(view, 'Kurumsal e-posta', ' phone@example.com ');
    await save(view);
    assert.equal(f.calls[0][0], 'create');
    assert.equal(f.calls[0][1].phone, '+90 555 999 00 11');
    assert.equal(f.calls[0][1].email, 'phone@example.com');
  } finally { await act(async () => view.unmount()); }
});

test('daily and weekly workload no longer display or edit contact details', async () => {
  setup();
  const view = await mount(Personnel);
  try {
    for (const weekly of [false, true]) {
      if (weekly) await act(async () => view.root.findAllByType('button').find(button => txt(button).includes('Haftalık İş Yükü Matrisi')).props.onClick());
      assert.match(txt(view.root), /Tech Alpha/);
      assert.equal(txt(view.root).includes('old@example.com'), false);
      assert.equal(txt(view.root).includes('İletişimi Düzenle'), false);
      assert.equal(view.root.findAllByProps({ type: 'tel' }).length, 0);
    }
  } finally { await act(async () => view.unmount()); }
});

test('workload quick-create keeps staff creation but leaves contacts to User Management', async () => {
  const f = setup(), view = await mount(Personnel);
  try {
    await act(async () => view.root.findAllByType('button').find(button => txt(button).includes('Personel Ekle')).props.onClick());
    assert.equal(view.root.findAllByProps({ type: 'email' }).length, 0);
    assert.equal(view.root.findAllByProps({ type: 'tel' }).length, 0);
    await act(async () => view.root.findAllByType('input').find(input => input.props.required).props.onChange({ target: { value: 'Quick Staff' } }));
    await save(view);
    assert.equal(f.personnelCalls[0].full_name, 'Quick Staff');
    assert.equal(Object.hasOwn(f.personnelCalls[0], 'email'), false);
    assert.equal(Object.hasOwn(f.personnelCalls[0], 'phone'), false);
  } finally { await act(async () => view.unmount()); }
});

test('failed contact save keeps the modal and entered phone visible', async () => {
  const f = setup(), view = await mount(Users);
  f.update = async () => { throw new Error('rejected'); };
  try {
    await edit(view);
    await change(view, 'Telefon', '12345');
    await save(view);
    assert.equal(view.root.findByProps({ 'aria-label': 'Telefon' }).props.value, '12345');
    assert.match(txt(view.root), /Kullanıcı kaydedilemedi/);
  } finally { await act(async () => view.unmount()); }
});
