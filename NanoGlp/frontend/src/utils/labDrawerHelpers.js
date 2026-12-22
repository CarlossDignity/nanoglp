/**
 * Helpers for the Rev.02 Two-Tab Right Drawer ([Satış & Sevkiyat] | [Laboratuvar & Raporlama])
 * and month-based tentative period formatting.
 */

const EDIRNE_LAB_ROLES = new Set([
  'GLP_LAB_MANAGER',
  'TRM_KABUL',
  'TRM_ACCEPTANCE',
  'STUDY_DIRECTOR',
  'QA',
  'PLANNING_COORDINATOR',
  'PLAN_PREPARER',
  'TFM',
  'TECHNICIAN',
  'EXTRACTION_TECHNICIAN',
  'TECH',
  'VET',
  'ANALYST',
]);

const SALES_ONLY_ROLES = new Set(['SALES', 'SALES_SUPPORT', 'SALES_MANAGER']);

export function formatYmTr(val) {
  if (!val) return null;
  const s = String(val).trim();
  if (!s) return null;
  const m = s.match(/^(\d{4})-(0[1-9]|1[0-2])$/);
  if (m) return `${m[2]}.${m[1]}`;
  return s;
}

export function formatTentativeMonthRange(startYm, endYm) {
  const s = formatYmTr(startYm);
  const e = formatYmTr(endYm);
  if (!s && !e) return null;
  if (s && e) return s === e ? s : `${s} – ${e}`;
  return s || e;
}

export function getDefaultDrawerTab({ user, sample, salesOps = null, labOps = null } = {}) {
  if (sample?.parent_sample_id) {
    return 'lab';
  }
  const roleList = Array.isArray(user?.roles) && user.roles.length
    ? user.roles.map((r) => String(r).toUpperCase())
    : (user?.role ? [String(user.role).toUpperCase()] : []);
  const roleSet = new Set(roleList);

  if (roleSet.has('SYSADMIN') || roleSet.has('ADMIN')) {
    return 'sales';
  }

  const hasLabRole = roleList.some((r) => EDIRNE_LAB_ROLES.has(r));
  const hasSalesRole = roleList.some((r) => SALES_ONLY_ROLES.has(r));

  if (hasSalesRole && !hasLabRole) {
    return 'sales';
  }

  if (hasLabRole) {
    const salesPending = Number(salesOps?.pending_action_count || 0);
    const labPending = Number(labOps?.pending_action_count || 0);
    if (salesPending > 0 && labPending === 0) {
      return 'sales';
    }
    return 'lab';
  }

  return 'sales';
}
