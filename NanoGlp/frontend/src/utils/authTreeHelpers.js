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

export function computeCapabilityScreenConflict(capDef, effectiveScreenMap, nextValue, screenDefs = []) {
  if (!capDef) return null;
  const isEnabled = nextValue === 'ALLOW' || nextValue === true;
  if (!isEnabled) return null;

  const screens = effectiveScreenMap || {};
  const parentScreens = Array.isArray(capDef.parent_screens) && capDef.parent_screens.length
    ? capDef.parent_screens
    : [capDef.parent_screen].filter(Boolean);
  if (!parentScreens.length) return null;

  const mode = capDef.access_mode || 'WRITE';
  const primaryKey = parentScreens[0];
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
