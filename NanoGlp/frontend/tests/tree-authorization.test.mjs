import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { build } from 'esbuild';
import React from 'react';
import { act, create } from 'react-test-renderer';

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
          export const touchSessionApi = async () => ({ data: { status: 'ok' } });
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

test('authTreeHelpers prevents cyclic parent options, detects WRITE screen conflicts, and filters Turkish names', async () => {
  const helperBundle = join(temporary, 'auth-tree-helpers.mjs');
  await build({
    stdin: {
      contents: "export * from '../src/utils/authTreeHelpers.js';",
      resolveDir: root,
    },
    outfile: helperBundle,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
  });
  const helpers = await import(pathToFileURL(helperBundle));

  const sampleTree = [
    {
      role_code: 'DEPT_SALES',
      role_label: 'Satış',
      node_type: 'DEPARTMENT',
      members: [],
      children: [
        {
          role_code: 'SALES_MANAGER',
          role_label: 'Satış Müdürü',
          node_type: 'GROUP',
          members: [{ id: 1, full_name: 'Eda Aydın', username: 'eda.aydin' }],
          children: [
            {
              role_code: 'SALES_SUB',
              role_label: 'Satış Alt',
              node_type: 'GROUP',
              members: [],
              children: [],
            },
          ],
        },
        {
          role_code: 'SALES',
          role_label: 'Satış Sorumluları',
          node_type: 'GROUP',
          members: [{ id: 2, full_name: 'İlknur Toklu', username: 'ilknur.toklu' }],
          children: [],
        },
      ],
    },
  ];

  // Cycle-safe parent options for SALES_MANAGER must exclude SALES_MANAGER and its child SALES_SUB
  const safeParents = helpers.getCycleSafeParentOptions(sampleTree, 'SALES_MANAGER').map(o => o.role_code);
  assert.ok(safeParents.includes('DEPT_SALES'));
  assert.ok(safeParents.includes('SALES'));
  assert.ok(!safeParents.includes('SALES_MANAGER'));
  assert.ok(!safeParents.includes('SALES_SUB'));

  // Screen conflict detector flags WRITE capability when parent_screen is NONE or READ
  const capPlanning = {
    key: 'planning.prepare_schedule',
    parent_screen: 'planning',
    parent_screens: ['planning'],
    access_mode: 'WRITE',
  };
  const conflict = helpers.computeCapabilityScreenConflict(
    capPlanning,
    { planning: 'NONE', samples: 'WRITE' },
    'ALLOW',
    [{ key: 'planning', label: 'Çalışma Planlama & Takvim' }],
  );
  assert.equal(conflict.needsScreenPromotion, true);
  assert.equal(conflict.screenKey, 'planning');

  const noConflict = helpers.computeCapabilityScreenConflict(
    capPlanning,
    { planning: 'WRITE', samples: 'WRITE' },
    'ALLOW',
    [{ key: 'planning', label: 'Çalışma Planlama & Takvim' }],
  );
  assert.equal(noConflict, null);

  // Turkish search matches İlknur with lowercase ASCII 'ilknur'
  const filtered = helpers.filterTreeByQuery(sampleTree, 'ilknur');
  assert.equal(filtered.length, 1);
  assert.equal(filtered[0].children.length, 1);
  assert.equal(filtered[0].children[0].role_code, 'SALES');

  // Smart screen promotion: visibility.audit_logs NEVER recommends 'users' when safer screens exist
  const auditCap = {
    key: 'visibility.audit_logs',
    parent_screen: 'users',
    parent_screens: ['users', 'samples', 'dashboard', 'studies'],
    access_mode: 'READ',
  };
  const auditConflict = helpers.computeCapabilityScreenConflict(
    auditCap,
    { users: 'NONE', samples: 'NONE', dashboard: 'NONE', studies: 'NONE' },
    'ALLOW',
    [{ key: 'users', label: 'Kullanıcı Yönetimi' }, { key: 'samples', label: 'Numune & Çalışma Takip' }],
    ['QA'],
  );
  assert.equal(auditConflict.screenKey, 'samples');

  // Smart screen promotion: bench TECHNICIAN on studies.raw_data_entry gets 'my_tasks' (not 'studies')
  const rawEntryCap = {
    key: 'studies.raw_data_entry',
    parent_screen: 'studies',
    parent_screens: ['studies', 'my_tasks'],
    access_mode: 'WRITE',
  };
  const techConflict = helpers.computeCapabilityScreenConflict(
    rawEntryCap,
    { studies: 'NONE', my_tasks: 'READ' },
    'ALLOW',
    [{ key: 'studies', label: 'GLP Çalışmaları' }, { key: 'my_tasks', label: 'Bugünkü Görevlerim' }],
    ['TECHNICIAN'],
  );
  assert.equal(techConflict.screenKey, 'my_tasks');
});

test('AuthUserOverrideEditor renders dynamic catalog, flags screen conflict, promotes screen in 1 click, and saves payload', async t => {
  const editorBundle = join(temporary, 'auth-user-override-editor.mjs');
  await build({
    stdin: {
      contents: "export { default } from '../src/components/AuthUserOverrideEditor.jsx';",
      resolveDir: root,
    },
    outfile: editorBundle,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
  });
  const { default: AuthUserOverrideEditor } = await import(pathToFileURL(editorBundle));

  const catalog = {
    screens: [
      { key: 'samples', label: 'Numune & Çalışma Takip', description: 'Numune listesi' },
      { key: 'planning', label: 'Çalışma Planlama & Takvim', description: 'Planlama motoru' },
    ],
    categories: [
      {
        key: 'planning_lab',
        label: 'Planlama & Laboratuvar',
        description: 'Planlama işlemleri',
        capabilities: [
          {
            key: 'planning.prepare_schedule',
            label: 'Taslak Plan ve Takvim Hazırlama',
            description: 'Taslak takvim üretir',
            kind: 'action',
            parent_screen: 'planning',
            parent_screens: ['planning'],
            access_mode: 'WRITE',
          },
        ],
      },
      {
        key: 'data_visibility',
        label: 'Veri & Alan Görünürlüğü',
        description: 'Gizleme kuralları',
        capabilities: [
          {
            key: 'visibility.financials',
            label: 'Ödeme Tutarı / Fatura',
            description: 'Finansal tutarlar',
            kind: 'visibility',
            parent_screen: 'samples',
            parent_screens: ['samples'],
            access_mode: 'READ',
          },
        ],
      },
    ],
  };

  const tree = [
    {
      role_code: 'DEPT_PLANNING_INTAKE',
      role_label: 'Planlama ve Numune Kabul',
      node_type: 'DEPARTMENT',
      screen_permissions: { samples: 'NONE', planning: 'NONE' },
      capability_permissions: {},
      members: [],
      children: [
        {
          role_code: 'PLANNING_COORDINATOR',
          role_label: 'Planlama Koordinatörü',
          node_type: 'GROUP',
          screen_permissions: { samples: 'WRITE', planning: 'NONE' },
          capability_permissions: { 'visibility.financials': true },
          members: [{ id: 10, full_name: 'Anoop', username: 'anoop' }],
          children: [],
        },
      ],
    },
  ];

  const user = {
    id: 10,
    full_name: 'Anoop',
    username: 'anoop',
    is_active: true,
    role: 'PLANNING_COORDINATOR',
    roles: ['PLANNING_COORDINATOR'],
    custom_screen_permissions: {},
    custom_capability_permissions: {},
  };

  const savedPayloads = [];
  let view;
  t.after(async () => {
    await act(async () => { view?.unmount(); });
  });

  await act(async () => {
    view = create(
      React.createElement(AuthUserOverrideEditor, {
        user,
        tree,
        catalog,
        canEditTree: true,
        saving: false,
        onSaveUserOverrides: (id, payload) => savedPayloads.push({ id, payload }),
        onOpenProfileEdit: () => {},
      }),
    );
  });

  // 1. Grant planning.prepare_schedule (ALLOW) while planning screen is NONE -> conflict alert appears
  await act(async () => {
    view.root.findByProps({ 'data-testid': 'user-cap-planning.prepare_schedule-ALLOW' }).props.onClick();
  });
  const conflictBanner = view.root.findByProps({ 'data-testid': 'cap-screen-conflict-planning.prepare_schedule' });
  assert.ok(conflictBanner);

  // 2. Click 1-click [Ekranı Tam Yetki Yap] -> promotes planning to WRITE and clears conflict
  await act(async () => {
    view.root.findByProps({ 'data-testid': 'cap-screen-promote-planning.prepare_schedule' }).props.onClick();
  });
  assert.equal(
    view.root.findAllByProps({ 'data-testid': 'cap-screen-conflict-planning.prepare_schedule' }).length,
    0,
  );

  // 3. Also set visibility.financials to DENY (Gizle)
  await act(async () => {
    view.root.findByProps({ 'data-testid': 'user-cap-visibility.financials-DENY' }).props.onClick();
  });

  // 4. Click Save and check exact payload
  await act(async () => {
    view.root.findByProps({ 'data-testid': 'auth-user-save-overrides-btn' }).props.onClick();
  });

  assert.deepEqual(savedPayloads, [
    {
      id: 10,
      payload: {
        roles: ['PLANNING_COORDINATOR'],
        manager_id: null,
        custom_screen_permissions: { planning: 'WRITE' },
        custom_capability_permissions: {
          'planning.prepare_schedule': 'ALLOW',
          'visibility.financials': 'DENY',
        },
      },
    },
  ]);
});

test('manager hierarchy helpers prevent cycles and AuthUserOverrideEditor saves manager_id with live escalation preview', async t => {
  const helperBundle = join(temporary, 'auth-tree-helpers-mgr.mjs');
  await build({
    stdin: {
      contents: "export * from '../src/utils/authTreeHelpers.js';",
      resolveDir: root,
    },
    outfile: helperBundle,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
  });
  const helpers = await import(pathToFileURL(helperBundle));
  assert.equal(typeof helpers.getCycleSafeManagerOptions, 'function');
  assert.equal(typeof helpers.buildLocalEscalationChain, 'function');

  const users = [
    { id: 1, username: 'yigit', full_name: 'Yiğit Kadir', role: 'SYSADMIN', roles: ['SYSADMIN'], is_active: true, manager_id: null },
    { id: 2, username: 'emine', full_name: 'Emine', role: 'GLP_LAB_MANAGER', roles: ['GLP_LAB_MANAGER'], is_active: true, manager_id: null },
    { id: 3, username: 'ezgi', full_name: 'Ezgi Nur Akın', role: 'STUDY_DIRECTOR', roles: ['STUDY_DIRECTOR'], is_active: true, manager_id: 2 },
    { id: 4, username: 'tek1', full_name: 'Teknisyen 1', role: 'TECHNICIAN', roles: ['TECHNICIAN'], is_active: true, manager_id: 3 },
    { id: 5, username: 'pasif', full_name: 'Pasif Personel', role: 'TECHNICIAN', roles: ['TECHNICIAN'], is_active: false, manager_id: null },
  ];

  // Emine (2) cannot pick herself (2), Ezgi (3), Teknisyen 1 (4), or inactive (5); can pick Yiğit (1)
  const emineOpts = helpers.getCycleSafeManagerOptions(users, 2).map(u => u.id);
  assert.deepEqual(emineOpts, [1]);

  // Live chain for Teknisyen 1 (4) reporting to Ezgi (3) -> [Ezgi, Emine, Yiğit (auto fallback)]
  const chain = helpers.buildLocalEscalationChain(users[3], 3, users);
  assert.deepEqual(chain.map(c => c.full_name), ['Ezgi Nur Akın', 'Emine', 'Yiğit Kadir']);
  assert.equal(chain[2].is_auto_fallback, true);

  // Component test: selecting manager updates live escalation preview and submits manager_id
  const editorBundle = join(temporary, 'auth-user-override-editor-mgr.mjs');
  await build({
    stdin: {
      contents: "export { default } from '../src/components/AuthUserOverrideEditor.jsx';",
      resolveDir: root,
    },
    outfile: editorBundle,
    bundle: true,
    platform: 'node',
    format: 'esm',
    packages: 'external',
  });
  const { default: AuthUserOverrideEditor } = await import(pathToFileURL(editorBundle));

  const saved = [];
  let view;
  t.after(async () => {
    await act(async () => { view?.unmount(); });
  });
  await act(async () => {
    view = create(
      React.createElement(AuthUserOverrideEditor, {
        user: { ...users[3], manager_id: null, custom_screen_permissions: {}, custom_capability_permissions: {} },
        allUsers: users,
        tree: [
          {
            role_code: 'DEPT_LAB',
            role_label: 'Laboratuvar',
            node_type: 'DEPARTMENT',
            screen_permissions: {},
            capability_permissions: {},
            members: [],
            children: [
              {
                role_code: 'TECHNICIAN',
                role_label: 'Teknisyen',
                node_type: 'GROUP',
                screen_permissions: { my_tasks: 'WRITE' },
                capability_permissions: {},
                members: [users[3]],
                children: [],
              },
            ],
          },
        ],
        catalog: { screens: [], categories: [] },
        canEditTree: true,
        saving: false,
        onSaveUserOverrides: (id, payload) => saved.push({ id, payload }),
        onOpenProfileEdit: () => {},
      }),
    );
  });

  const mgrSelect = view.root.findByProps({ 'data-testid': 'auth-user-manager-select' });
  await act(async () => {
    mgrSelect.props.onChange({ target: { value: '3' } });
  });
  const preview = view.root.findByProps({ 'data-testid': 'auth-user-escalation-chain' });
  assert.ok(preview);

  await act(async () => {
    view.root.findByProps({ 'data-testid': 'auth-user-save-overrides-btn' }).props.onClick();
  });
  assert.equal(saved[0].payload.manager_id, 3);
});

