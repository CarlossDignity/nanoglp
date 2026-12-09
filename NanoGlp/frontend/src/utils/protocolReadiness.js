export const LIFECYCLE_BADGE = {
  PRODUCTION: {
    label: 'Üretim (Hazır)',
    shortLabel: 'Hazır',
    cls: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  },
  DRAFT_TEST_MODE: {
    label: 'Taslak — Test Modu',
    shortLabel: 'Taslak (Test)',
    cls: 'border-amber-300 bg-amber-50 text-amber-900',
  },
  NOT_READY: {
    label: 'Hazır Değil',
    shortLabel: 'Hazır Değil',
    cls: 'border-slate-300 bg-slate-100 text-slate-700',
  },
};

export function getProtocolCode(entity) {
  return (
    entity?.protocol_readiness?.template_code ||
    entity?.template_code ||
    entity?.template?.code ||
    ''
  );
}

export function getProtocolVersion(entity) {
  return (
    entity?.protocol_readiness?.template_version ||
    entity?.template_version ||
    entity?.template?.template_version ||
    entity?.template?.version ||
    ''
  );
}

export function getProtocolLifecycle(entity) {
  const explicit = entity?.protocol_readiness?.lifecycle_status || entity?.lifecycle_status || entity?.template?.lifecycle_status;
  if (explicit) return explicit;
  const code = getProtocolCode(entity);
  if (!code || code === 'ISO_10993_23_IC') return 'PRODUCTION';
  if (code === 'ISO_10993_5_CYTO') return 'DRAFT_TEST_MODE';
  return 'NOT_READY';
}

export function getLifecycleBadge(entity) {
  const lifecycle = getProtocolLifecycle(entity);
  return LIFECYCLE_BADGE[lifecycle] || LIFECYCLE_BADGE.NOT_READY;
}

export function isIntracutaneousProtocol(entity) {
  const code = getProtocolCode(entity);
  return !code || code === 'ISO_10993_23_IC';
}

export function hasProtocolCapability(readiness, capability, defaultIfMissing = true) {
  if (!readiness || !readiness.capabilities) return defaultIfMissing;
  if (Object.prototype.hasOwnProperty.call(readiness.capabilities, capability)) {
    return Boolean(readiness.capabilities[capability]);
  }
  return defaultIfMissing;
}
