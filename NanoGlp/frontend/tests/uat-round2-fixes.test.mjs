import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { mkdtemp, rm } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { build } from 'esbuild';
import React from 'react';
import { create, act } from 'react-test-renderer';

const root = dirname(fileURLToPath(import.meta.url));
const temp = await mkdtemp(join(root, '.uat-round2-'));
after(() => rm(temp, { recursive: true, force: true }));
const entry = join(temp, 'bundle.mjs');

await build({
  stdin: {
    contents: `
      export { default as ConflictAlert } from '../src/components/ConflictAlert.jsx';
      export { default as GanttChart } from '../src/components/GanttChart.jsx';
      export { default as FormManualEntrySheet } from '../src/components/FormManualEntrySheet.jsx';
    `,
    resolveDir: root,
  },
  outfile: entry,
  bundle: true,
  platform: 'node',
  format: 'esm',
  packages: 'external',
  define: { 'import.meta.env': '{}' },
  plugins: [
    {
      name: 'uat-r2-boundaries',
      setup(b) {
        b.onResolve({ filter: /state\/(AuthContext|PreferencesContext)$|^react-router-dom$/ }, (args) => ({
          path: args.path,
          namespace: 'fixture',
        }));
        b.onLoad({ filter: /.*/, namespace: 'fixture' }, ({ path }) => {
          if (path.endsWith('PreferencesContext')) {
            return {
              contents: `export const usePreferences = () => ({ t: (tr) => tr, tr: (s) => s, lang: 'tr', formatStatusBadge: (s) => s });`,
            };
          }
          if (path.endsWith('AuthContext')) {
            return {
              contents: `export const useAuth = () => ({ user: { id: 1, role: 'PLANNING_COORDINATOR' }, isReadOnly: true, hasRole: () => false });`,
            };
          }
          return { contents: `export const useNavigate = () => () => {};` };
        });
      },
    },
  ],
});

const { ConflictAlert, GanttChart, FormManualEntrySheet } = await import(pathToFileURL(entry));
const text = (node) =>
  !node ? '' : typeof node === 'string' ? node : (node.children || []).map((c) => text(c)).join('');

test('ConflictAlert scopes actions for PLAN_PREPARER and hides planning link for read-only users without planning access', async () => {
  const sampleConflicts = [
    {
      id: 1,
      study_id: 10,
      study_code: 'GLP2026-001',
      severity: 'WARNING',
      type: 'BIOLOGICAL_TIME_VIOLATION',
      title: 'Pazar Günü Gözlemi',
      description: 'Hafta sonu gözlemi tespit edildi.',
      resolutions: [{ action: 'APPROVE_WEEKEND_DUTY', label: 'Hafta Sonu Nöbetini Onayla' }],
    },
  ];
  let tried = null;
  let view;
  await act(async () => {
    view = create(
      React.createElement(ConflictAlert, {
        conflicts: sampleConflicts,
        isReadOnly: true,
        canDraftPlan: true,
        suggestedCleanDate: '2026-12-16',
        onTryCleanDate: (d) => {
          tried = d;
        },
      })
    );
  });
  const body = text(view.root);
  assert.match(body, /Plan Hazırlayan olarak farklı bir başlangıç tarihi/);
  assert.doesNotMatch(body, /aşağıdaki tek tık çözüm seçenekleriyle uygulayın/);
  assert.doesNotMatch(body, /Hafta Sonu Nöbetini Onayla/);
  const tryBtn = view.root.findAllByType('button').find((b) => text(b).includes('Temiz Tarihi Formda Dene'));
  assert.ok(tryBtn, 'PLAN_PREPARER should see Temiz Tarihi Formda Dene button');
  await act(async () => {
    tryBtn.props.onClick();
  });
  assert.equal(tried, '2026-12-16');
  view.unmount();

  let roView;
  await act(async () => {
    roView = create(
      React.createElement(ConflictAlert, {
        conflicts: sampleConflicts,
        isReadOnly: true,
        showNavigationLinks: true,
        canOpenPlanning: false,
        canEditSamples: false,
      })
    );
  });
  const roBody = text(roView.root);
  assert.match(roBody, /Numune & Çalışma Takip’te Görüntüle/);
  assert.doesNotMatch(roBody, /Planlama & Takvimde Aç/);
  roView.unmount();
});

test('GanttChart clears DRAFT watermark immediately when studyStatus is APPROVED', async () => {
  const steps = [
    {
      id: 1,
      step_order: 1,
      study_day: 0,
      step_name: 'Veteriner Muayenesi',
      planned_start: '2026-12-16T09:00:00',
      planned_end: '2026-12-16T11:00:00',
      assignees: [],
    },
  ];
  let view;
  await act(async () => {
    view = create(React.createElement(GanttChart, { steps, mode: 'draft', studyStatus: 'DRAFT' }));
  });
  assert.match(text(view.root), /TASLAK \/ DRAFT/);

  await act(async () => {
    view.update(React.createElement(GanttChart, { steps, mode: null, studyStatus: 'APPROVED' }));
  });
  assert.doesNotMatch(text(view.root), /TASLAK \/ DRAFT/);
  view.unmount();
});

test('FormManualEntrySheet enforces readOnly lock with disabled inputs and hidden Save button', async () => {
  const slots = [
    {
      slot_index: 0,
      page_key: 'FM084-P1',
      page_label: 'Aklimatizasyon Tartımı (Gün -5)',
      row_key: 'ANIMAL-01',
      row_label: 'Hayvan 01',
      field_key: 'weight_g',
      field_label: 'Vücut Ağırlığı',
      unit: 'g',
      value_type: 'number',
      expected_task_date: '2026-11-25',
      is_future: false,
      can_enter_now: true,
      ui_status: 'İnceleme Bekliyor',
      manual_entry: { id: 1, value: '3120', current_version: 1, is_verified: false },
    },
  ];
  let view;
  await act(async () => {
    view = create(
      React.createElement(FormManualEntrySheet, {
        studyId: 1,
        studyCode: 'GLP2026-001',
        formCode: 'FM084',
        formTitle: 'FM.084 — Vücut Ağırlığı Kaydı',
        pageKey: 'FM084-P1',
        pageLabel: 'Aklimatizasyon Tartımı (Gün -5)',
        slots,
        readOnly: true,
      })
    );
  });
  const body = text(view.root);
  assert.match(body, /salt okunur/i);
  const saveBtns = view.root.findAllByType('button').filter((b) => text(b).includes('Kaydet'));
  assert.equal(saveBtns.length, 0, 'Save button must be hidden in readOnly mode');
  const inputs = view.root.findAllByType('input');
  assert.ok(inputs.length > 0);
  assert.ok(inputs.every((inp) => inp.props.disabled === true), 'All inputs must be disabled in readOnly mode');
  view.unmount();
});
