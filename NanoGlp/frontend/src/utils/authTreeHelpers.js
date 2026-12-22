export function normalizeTrSearch(value) {
  return String(value || '')
    .replace(/[İIı]/g, 'i')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim();
}

export function flattenTreeNodes(tree, depth = 0, ancestors = []) {
  const out = [];
  for (const node of tree || []) {
    out.push({
      ...node,
      depth,
      ancestors,
    });
    if (Array.isArray(node.children) && node.children.length > 0) {
      out.push(...flattenTreeNodes(node.children, depth + 1, [...ancestors, node.role_code]));
    }
  }
  return out;
}

export function getCycleSafeParentOptions(tree, nodeCode) {
  const flat = flattenTreeNodes(tree);
  if (!nodeCode) return flat;
  return flat.filter(
    (item) => item.role_code !== nodeCode && !item.ancestors.includes(nodeCode)
  );
}

export function computeCapabilityScreenConflict(
  capDef,
  effectiveScreenMap,
  nextValue,
  screenDefs = [],
  userRoles = [],
) {
  if (!capDef) return null;
  const isEnabled = nextValue === 'ALLOW' || nextValue === true;
  if (!isEnabled) return null;

  const screens = effectiveScreenMap || {};
  const parentScreens = Array.isArray(capDef.parent_screens) && capDef.parent_screens.length
    ? capDef.parent_screens
    : [capDef.parent_screen].filter(Boolean);
  if (!parentScreens.length) return null;

  const mode = capDef.access_mode || 'WRITE';
  // Choose least-privileged / role-appropriate recommended screen:
  // 1) Never recommend 'users' if a safer non-admin screen (e.g. 'samples'/'dashboard') satisfies the capability.
  // 2) For bench roles (TECHNICIAN/TECH/ANALYST) on raw_data_entry, prefer 'my_tasks' over 'studies'.
  const roleSet = new Set(Array.isArray(userRoles) ? userRoles : []);
  let primaryKey = parentScreens[0];
  if (primaryKey === 'users' && parentScreens.length > 1) {
    primaryKey = parentScreens.find((k) => k !== 'users') || primaryKey;
  }
  if (
    parentScreens.includes('my_tasks')
    && (roleSet.has('TECHNICIAN') || roleSet.has('TECH') || roleSet.has('ANALYST'))
    && !roleSet.has('STUDY_DIRECTOR')
    && !roleSet.has('TFM')
  ) {
    primaryKey = 'my_tasks';
  }
  const screenMeta = (screenDefs || []).find((s) => s.key === primaryKey);
  const screenLabel = screenMeta?.label || primaryKey;

  if (mode === 'WRITE') {
    const hasWrite = parentScreens.some((k) => screens[k] === 'WRITE');
    if (!hasWrite) {
      return {
        needsScreenPromotion: true,
        screenKey: primaryKey,
        screenLabel,
        requiredLevel: 'WRITE',
      };
    }
  } else {
    const hasAccess = parentScreens.some((k) => screens[k] === 'READ' || screens[k] === 'WRITE');
    if (!hasAccess) {
      return {
        needsScreenPromotion: true,
        screenKey: primaryKey,
        screenLabel,
        requiredLevel: 'READ',
      };
    }
  }
  return null;
}

export function filterTreeByQuery(tree, rawQuery) {
  const q = normalizeTrSearch(rawQuery);
  if (!q) return tree || [];

  const filterNode = (node) => {
    const labelMatch =
      normalizeTrSearch(node.role_label).includes(q) ||
      normalizeTrSearch(node.role_code).includes(q);
    const matchingMembers = (node.members || []).filter(
      (m) =>
        normalizeTrSearch(m.full_name).includes(q) ||
        normalizeTrSearch(m.username).includes(q) ||
        normalizeTrSearch(m.email).includes(q)
    );
    const matchingChildren = (node.children || []).map(filterNode).filter(Boolean);
    if (labelMatch) {
      return { ...node };
    }
    if (matchingMembers.length > 0 || matchingChildren.length > 0) {
      return {
        ...node,
        members: matchingMembers,
        children: matchingChildren,
      };
    }
    return null;
  };

  return (tree || []).map(filterNode).filter(Boolean);
}

export function getCycleSafeManagerOptions(users = [], targetUserId = null) {
  const list = Array.isArray(users) ? users : [];
  const byId = new Map(list.map((u) => [u.id, u]));
  const target = targetUserId != null ? byId.get(Number(targetUserId)) : null;
  const currentManagerId = target?.manager_id ?? null;

  const reportsToTarget = (candidateId) => {
    if (targetUserId == null) return false;
    const tId = Number(targetUserId);
    if (Number(candidateId) === tId) return true;
    const visited = new Set([Number(candidateId)]);
    let cursor = byId.get(Number(candidateId))?.manager_id ?? null;
    while (cursor != null) {
      if (Number(cursor) === tId) return true;
      if (visited.has(Number(cursor))) break;
      visited.add(Number(cursor));
      cursor = byId.get(Number(cursor))?.manager_id ?? null;
    }
    return false;
  };

  return list
    .filter((u) => {
      if (u.id == null) return false;
      if (reportsToTarget(u.id)) return false;
      if (u.is_active === false && u.id !== currentManagerId) return false;
      return true;
    })
    .sort((a, b) => String(a.full_name || a.username || '').localeCompare(String(b.full_name || b.username || ''), 'tr'));
}

export function buildLocalEscalationChain(user, selectedManagerId, users = [], roleLabelMap = {}) {
  if (!user) return [];
  const list = Array.isArray(users) ? users : [];
  const byId = new Map(list.map((u) => [u.id, u]));
  const chain = [];
  const visited = new Set([user.id]);
  let cursorId = selectedManagerId !== '' && selectedManagerId != null ? Number(selectedManagerId) : null;

  const getRoles = (u) => (Array.isArray(u?.roles) && u.roles.length ? u.roles : [u?.role].filter(Boolean));
  const formatRoles = (u) =>
    getRoles(u)
      .map((c) => roleLabelMap[c] || c)
      .join(' · ');

  while (cursorId != null && !visited.has(cursorId) && chain.length < 20) {
    visited.add(cursorId);
    const mgr = byId.get(cursorId);
    if (!mgr) break;
    const roles = getRoles(mgr);
    chain.push({
      id: mgr.id,
      username: mgr.username,
      full_name: mgr.full_name,
      role_label: mgr.role_label || formatRoles(mgr),
      is_active: mgr.is_active !== false,
      is_sysadmin: roles.includes('SYSADMIN'),
      is_auto_fallback: false,
    });
    cursorId = mgr.manager_id ?? null;
  }

  const userIsSysAdmin = getRoles(user).includes('SYSADMIN');
  const alreadyHasSysAdmin = chain.some((s) => s.is_sysadmin && s.is_active !== false);
  if (!userIsSysAdmin && !alreadyHasSysAdmin) {
    const activeSysAdmins = list.filter((u) => u.is_active !== false && getRoles(u).includes('SYSADMIN'));
    const primarySa =
      activeSysAdmins.find((u) => ['yigit', 'yigit.kadir'].includes(String(u.username || '').trim().toLowerCase())) ||
      activeSysAdmins[0];
    if (primarySa && primarySa.id !== user.id) {
      chain.push({
        id: primarySa.id,
        username: primarySa.username,
        full_name: primarySa.full_name,
        role_label: primarySa.role_label || formatRoles(primarySa) || 'Sistem Proje Yöneticisi',
        is_active: true,
        is_sysadmin: true,
        is_auto_fallback: true,
      });
    }
  }
  return chain;
}
