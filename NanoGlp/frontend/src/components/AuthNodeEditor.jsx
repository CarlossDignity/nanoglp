import React, { useEffect, useMemo, useState } from 'react';
import {
  Save,
  Trash2,
  FolderOpen,
  Shield,
  Users,
  Search,
  UserPlus,
  X,
  Info,
  Eye,
  EyeOff,
  Pencil,
} from 'lucide-react';
import { getCycleSafeParentOptions, normalizeTrSearch } from '../utils/authTreeHelpers';

const SCREEN_LEVELS = [
  { value: 'NONE', label: 'Gizli', Icon: EyeOff, activeCls: 'bg-slate-700 text-white border-slate-700' },
  { value: 'READ', label: 'Salt Okunur', Icon: Eye, activeCls: 'bg-amber-600 text-white border-amber-600' },
  { value: 'WRITE', label: 'Tam Yetki', Icon: Pencil, activeCls: 'bg-emerald-600 text-white border-emerald-600' },
];

export default function AuthNodeEditor({
  node,
  tree = [],
  catalog = { screens: [], categories: [] },
  allUsers = [],
  canEditTree = false,
  saving = false,
  onSaveNode,
  onDeleteNode,
  onSelectUser,
  onToggleMemberInGroup,
}) {
  const [label, setLabel] = useState('');
  const [parentCode, setParentCode] = useState('');
  const [screenPerms, setScreenPerms] = useState({});
  const [capPerms, setCapPerms] = useState({});
  const [capQuery, setCapQuery] = useState('');
  const [addingUserId, setAddingUserId] = useState('');

  // Reset draft only when switching nodes or after server persists node changes (not on member toggle)
  useEffect(() => {
    if (!node) return;
    setLabel(node.role_label || '');
    setParentCode(node.parent_role_code || '');
    setScreenPerms({ ...(node.screen_permissions || {}) });
    setCapPerms({ ...(node.capability_permissions || {}) });
    setAddingUserId('');
    setCapQuery('');
  }, [node?.role_code, node?.updated_at]);

  const safeParents = useMemo(
    () => getCycleSafeParentOptions(tree, node?.role_code),
    [tree, node?.role_code]
  );

  const memberIds = useMemo(
    () => new Set((node?.members || []).map((m) => m.id)),
    [node?.members]
  );

  const availableToAdd = useMemo(
    () => (allUsers || []).filter((u) => !memberIds.has(u.id)),
    [allUsers, memberIds]
  );

  const qNorm = normalizeTrSearch(capQuery);
  const filteredCategories = useMemo(() => {
    return (catalog?.categories || [])
      .map((cat) => ({
        ...cat,
        capabilities: (cat.capabilities || []).filter((c) =>
          !qNorm
            ? true
            : normalizeTrSearch(c.label).includes(qNorm) ||
              normalizeTrSearch(c.description).includes(qNorm) ||
              normalizeTrSearch(c.key).includes(qNorm)
        ),
      }))
      .filter((cat) => cat.capabilities.length > 0);
  }, [catalog, qNorm]);

  if (!node) return null;

  const isDept = (node.node_type || '').toUpperCase() === 'DEPARTMENT';
  const isSysadminNode = node.role_code === 'SYSADMIN';

  const handleSave = () => {
    onSaveNode(node.role_code, {
      role_label: label.trim() || node.role_label,
      parent_role_code: parentCode || null,
      clear_parent: !parentCode,
      screen_permissions: screenPerms,
      capability_permissions: capPerms,
    });
  };

  return (
    <div
      data-testid={`auth-node-editor-${node.role_code}`}
      className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden"
    >
      {/* Header */}
      <div className="px-5 py-4 border-b border-slate-200 bg-slate-50/70 flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            {isDept ? (
              <FolderOpen className="w-4 h-4 text-indigo-600 shrink-0" />
            ) : (
              <Shield className="w-4 h-4 text-purple-700 shrink-0" />
            )}
            <h3 className="text-base font-semibold text-slate-900 truncate">{node.role_label}</h3>
            <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-slate-200/70 text-slate-700">
              {node.role_code}
            </span>
            <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${isDept ? 'bg-indigo-100 text-indigo-800' : 'bg-purple-100 text-purple-800'}`}>
              {isDept ? 'Departman / Ana Dal' : 'Grup / Rol'}
            </span>
          </div>
          {isDept && (
            <p className="inline-flex items-center gap-1.5 text-xs text-indigo-800 bg-indigo-50 border border-indigo-200/80 rounded-lg px-2.5 py-1 mt-1">
              <Info className="w-3.5 h-3.5 shrink-0" />
              Alt gruplar kendi yetkilerini bağımsız taşır; aşağıdaki yetkiler yalnızca doğrudan bu departmana bağlı kişilere uygulanır.
            </p>
          )}
        </div>

        {canEditTree && (
          <div className="flex items-center gap-2 shrink-0">
            {!node.is_system && (
              <button
                type="button"
                disabled={saving}
                onClick={() => onDeleteNode(node)}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 hover:bg-rose-100 px-3 py-1.5 text-xs font-semibold text-rose-700"
              >
                <Trash2 className="w-3.5 h-3.5" /> Sil
              </button>
            )}
            <button
              type="button"
              data-testid="auth-node-save-btn"
              disabled={saving}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-50 px-3.5 py-1.5 text-xs font-semibold text-white"
            >
              <Save className="w-3.5 h-3.5" /> {saving ? 'Kaydediliyor…' : 'Grubu Kaydet'}
            </button>
          </div>
        )}
      </div>

      <div className="p-5 space-y-6">
        {/* Ad & Üst Dal */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <label className="block">
            <span className="block text-xs font-semibold text-slate-700 mb-1">Görünen Ad</span>
            <input
              type="text"
              disabled={!canEditTree}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-purple-400 focus:outline-none disabled:bg-slate-50"
            />
          </label>
          <label className="block">
            <span className="block text-xs font-semibold text-slate-700 mb-1">Üst Dal / Departman</span>
            <select
              disabled={!canEditTree}
              value={parentCode}
              onChange={(e) => setParentCode(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 focus:border-purple-400 focus:outline-none disabled:bg-slate-50"
            >
              <option value="">(Kök — Üst Dal Yok)</option>
              {safeParents.map((p) => (
                <option key={p.role_code} value={p.role_code}>
                  {'— '.repeat(p.depth)}{p.role_label} ({p.role_code})
                </option>
              ))}
            </select>
          </label>
        </div>

        {/* Doğrudan Bağlı Üyeler */}
        <div className="rounded-xl border border-slate-200 p-4 space-y-3 bg-slate-50/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <Users className="w-4 h-4 text-slate-600" />
              <h4 className="text-xs font-semibold text-slate-800">
                Bu Gruptaki Kişiler ({(node.members || []).length})
              </h4>
            </div>
            {canEditTree && availableToAdd.length > 0 && (
              <div className="flex items-center gap-1.5">
                <select
                  value={addingUserId}
                  onChange={(e) => setAddingUserId(e.target.value)}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-800"
                >
                  <option value="">Kişi seçip ekle…</option>
                  {availableToAdd.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name} ({u.username})
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={!addingUserId || saving}
                  onClick={() => {
                    if (addingUserId) {
                      onToggleMemberInGroup(Number(addingUserId), node.role_code, true);
                      setAddingUserId('');
                    }
                  }}
                  className="inline-flex items-center gap-1 rounded-lg bg-purple-700 hover:bg-purple-800 disabled:opacity-40 px-2.5 py-1 text-xs font-semibold text-white"
                >
                  <UserPlus className="w-3.5 h-3.5" /> Ekle
                </button>
              </div>
            )}
          </div>

          {(node.members || []).length === 0 ? (
            <p className="text-xs text-slate-400">Bu düğüme doğrudan bağlı kişi yok.</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {(node.members || []).map((m) => (
                <div
                  key={m.id}
                  className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white pl-3 pr-1.5 py-1 text-xs shadow-2xs"
                >
                  <button
                    type="button"
                    onClick={() => onSelectUser(m.id)}
                    className="font-medium text-slate-800 hover:text-purple-700"
                    title="Kişinin özel yetkilerini düzenle"
                  >
                    {m.full_name}
                  </button>
                  {canEditTree && (m.roles?.length || 1) > 1 && (
                    <button
                      type="button"
                      onClick={() => onToggleMemberInGroup(m.id, node.role_code, false)}
                      className="rounded-full p-0.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      title="Bu gruptan çıkar"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* 1. Ekran Erişimleri */}
        <div className="space-y-2.5">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700">
            1. Varsayılan Ekran Erişimleri
          </h4>
          <div className="divide-y divide-slate-100 rounded-xl border border-slate-200 overflow-hidden">
            {(catalog?.screens || []).map((scr) => {
              const current = screenPerms[scr.key] || 'NONE';
              const locked = isSysadminNode && scr.key === 'users';
              return (
                <div
                  key={scr.key}
                  className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 bg-white hover:bg-slate-50/60"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-800">{scr.label}</div>
                    <div className="text-[11px] text-slate-500">{scr.description}</div>
                  </div>
                  <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 shrink-0">
                    {SCREEN_LEVELS.map(({ value, label: lvlLabel, Icon, activeCls }) => {
                      const active = current === value;
                      return (
                        <button
                          key={value}
                          type="button"
                          disabled={!canEditTree || locked}
                          onClick={() => setScreenPerms((prev) => ({ ...prev, [scr.key]: value }))}
                          className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-semibold transition border ${
                            active
                              ? activeCls
                              : 'border-transparent text-slate-600 hover:bg-white'
                          } disabled:opacity-50`}
                        >
                          <Icon className="w-3 h-3" />
                          {lvlLabel}
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* 2. Dinamik Katalog Yetkileri */}
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700">
              2. İşlem, İş Akışı Adımları ve Veri Gizleme Yetkileri
            </h4>
            <div className="relative w-64">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={capQuery}
                onChange={(e) => setCapQuery(e.target.value)}
                placeholder="Yetki veya alan ara…"
                className="w-full rounded-lg border border-slate-200 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-800 focus:border-purple-400 focus:outline-none"
              />
            </div>
          </div>

          {filteredCategories.map((cat) => (
            <div key={cat.key} className="rounded-xl border border-slate-200 overflow-hidden">
              <div className="px-3.5 py-2.5 bg-slate-50 border-b border-slate-200">
                <div className="text-xs font-semibold text-slate-900">{cat.label}</div>
                <div className="text-[11px] text-slate-500">{cat.description}</div>
              </div>
              <div className="divide-y divide-slate-100">
                {cat.capabilities.map((cap) => {
                  const enabled = Boolean(capPerms[cap.key]);
                  const locked = isSysadminNode && (cap.key === 'visibility.audit_logs' || cap.key === 'sample.delete');
                  return (
                    <div
                      key={cap.key}
                      className="flex items-center justify-between gap-3 px-3.5 py-2.5 bg-white hover:bg-slate-50/50"
                    >
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-slate-800">{cap.label}</div>
                        <div className="text-[11px] text-slate-500">{cap.description}</div>
                      </div>
                      <button
                        type="button"
                        data-testid={`node-cap-toggle-${cap.key}`}
                        disabled={!canEditTree || locked}
                        onClick={() => setCapPerms((prev) => ({ ...prev, [cap.key]: !prev[cap.key] }))}
                        className={`shrink-0 rounded-full px-3 py-1 text-[11px] font-semibold border transition ${
                          enabled
                            ? 'bg-emerald-50 text-emerald-800 border-emerald-300 hover:bg-emerald-100'
                            : 'bg-slate-100 text-slate-500 border-slate-200 hover:bg-slate-200/70'
                        } disabled:opacity-50`}
                      >
                        {cap.kind === 'visibility'
                          ? enabled ? 'Görünür' : 'Gizli'
                          : enabled ? 'Açık' : 'Kapalı'}
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
