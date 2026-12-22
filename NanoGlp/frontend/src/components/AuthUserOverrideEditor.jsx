import React, { useEffect, useMemo, useState } from 'react';
import {
  Save,
  RotateCcw,
  Search,
  Pencil,
  AlertTriangle,
  Check,
  X,
  User as UserIcon,
  Shield,
  GitBranch,
  ArrowRight,
} from 'lucide-react';
import {
  buildLocalEscalationChain,
  computeCapabilityScreenConflict,
  flattenTreeNodes,
  getCycleSafeManagerOptions,
  normalizeTrSearch,
} from '../utils/authTreeHelpers';
import { ROLE_LABEL } from '../utils/format';

const SCREEN_LABEL_SHORT = {
  NONE: 'Gizli',
  READ: 'Salt Okunur',
  WRITE: 'Tam Yetki',
};

export default function AuthUserOverrideEditor({
  user,
  allUsers = [],
  tree = [],
  catalog = { screens: [], categories: [] },
  canEditTree = false,
  saving = false,
  onSaveUserOverrides,
  onOpenProfileEdit,
}) {
  const [selectedRoles, setSelectedRoles] = useState([]);
  const [managerId, setManagerId] = useState('');
  const [customScreens, setCustomScreens] = useState({});
  const [customCaps, setCustomCaps] = useState({});
  const [filterMode, setFilterMode] = useState('all'); // 'all' | 'overrides'
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (!user) return;
    setSelectedRoles(Array.isArray(user.roles) && user.roles.length ? [...user.roles] : [user.role].filter(Boolean));
    setManagerId(user.manager_id != null ? String(user.manager_id) : '');
    setCustomScreens({ ...(user.custom_screen_permissions || {}) });
    setCustomCaps({ ...(user.custom_capability_permissions || {}) });
    setFilterMode('all');
    setQuery('');
  }, [user?.id, user?.updated_at, user?.manager_id]);

  const flatNodes = useMemo(() => flattenTreeNodes(tree), [tree]);
  const nodeByCode = useMemo(() => {
    const map = {};
    flatNodes.forEach((n) => {
      map[n.role_code] = n;
    });
    return map;
  }, [flatNodes]);

  const roleLabelLookup = useMemo(() => {
    const map = { ...ROLE_LABEL };
    flatNodes.forEach((n) => {
      if (n.role_code && n.role_label) map[n.role_code] = n.role_label;
    });
    return map;
  }, [flatNodes]);

  const managerOptions = useMemo(
    () => getCycleSafeManagerOptions(allUsers, user?.id),
    [allUsers, user?.id],
  );

  const liveEscalationChain = useMemo(
    () => buildLocalEscalationChain(user, managerId, allUsers, roleLabelLookup),
    [user, managerId, allUsers, roleLabelLookup],
  );

  // Live preview of inherited screens & capabilities based on currently checked groups
  const inheritedScreens = useMemo(() => {
    const levels = { NONE: 0, READ: 1, WRITE: 2 };
    const result = {};
    (catalog?.screens || []).forEach((s) => {
      result[s.key] = 'NONE';
    });
    selectedRoles.forEach((code) => {
      const node = nodeByCode[code];
      const sp = node?.screen_permissions || {};
      Object.entries(sp).forEach(([k, v]) => {
        if ((levels[v] || 0) > (levels[result[k]] || 0)) {
          result[k] = v;
        }
      });
    });
    return result;
  }, [selectedRoles, nodeByCode, catalog?.screens]);

  const effectiveScreens = useMemo(() => {
    const res = { ...inheritedScreens };
    if (selectedRoles.includes('TFM') && !customScreens.my_tasks) {
      res.my_tasks = 'NONE';
    }
    Object.entries(customScreens || {}).forEach(([k, v]) => {
      if (v === 'NONE' || v === 'READ' || v === 'WRITE') {
        res[k] = v;
      }
    });
    if (selectedRoles.includes('SYSADMIN')) {
      res.users = 'WRITE';
    }
    return res;
  }, [inheritedScreens, customScreens, selectedRoles]);

  const inheritedCaps = useMemo(() => {
    const res = {};
    (catalog?.categories || []).forEach((cat) => {
      (cat.capabilities || []).forEach((c) => {
        res[c.key] = false;
      });
    });
    selectedRoles.forEach((code) => {
      const node = nodeByCode[code];
      const cp = node?.capability_permissions || {};
      Object.entries(cp).forEach(([k, v]) => {
        if (v) res[k] = true;
      });
    });
    return res;
  }, [selectedRoles, nodeByCode, catalog?.categories]);

  const totalOverrides = Object.keys(customScreens).length + Object.keys(customCaps).length;
  const qNorm = normalizeTrSearch(query);

  const visibleScreens = useMemo(() => {
    return (catalog?.screens || []).filter((s) => {
      const hasOv = Object.prototype.hasOwnProperty.call(customScreens, s.key);
      if (filterMode === 'overrides' && !hasOv) return false;
      if (!qNorm) return true;
      return normalizeTrSearch(s.label).includes(qNorm) || normalizeTrSearch(s.description).includes(qNorm);
    });
  }, [catalog?.screens, customScreens, filterMode, qNorm]);

  const visibleCategories = useMemo(() => {
    return (catalog?.categories || [])
      .map((cat) => ({
        ...cat,
        capabilities: (cat.capabilities || []).filter((c) => {
          const hasOv = Object.prototype.hasOwnProperty.call(customCaps, c.key);
          if (filterMode === 'overrides' && !hasOv) return false;
          if (!qNorm) return true;
          return (
            normalizeTrSearch(c.label).includes(qNorm) ||
            normalizeTrSearch(c.description).includes(qNorm) ||
            normalizeTrSearch(c.key).includes(qNorm)
          );
        }),
      }))
      .filter((cat) => cat.capabilities.length > 0);
  }, [catalog?.categories, customCaps, filterMode, qNorm]);

  if (!user) return null;

  const toggleRole = (code) => {
    setSelectedRoles((prev) => {
      if (prev.includes(code)) {
        if (prev.length <= 1) return prev; // En az 1 grup zorunlu
        return prev.filter((r) => r !== code);
      }
      return [...prev, code];
    });
  };

  const setScreenOverride = (screenKey, val) => {
    setCustomScreens((prev) => {
      const next = { ...prev };
      if (val === 'INHERIT') {
        delete next[screenKey];
      } else {
        next[screenKey] = val;
      }
      return next;
    });
  };

  const setCapOverride = (capKey, val) => {
    setCustomCaps((prev) => {
      const next = { ...prev };
      if (val === 'INHERIT') {
        delete next[capKey];
      } else {
        next[capKey] = val;
      }
      return next;
    });
  };

  const resetAllOverrides = () => {
    setCustomScreens({});
    setCustomCaps({});
  };

  const handleSave = () => {
    onSaveUserOverrides(user.id, {
      roles: selectedRoles,
      manager_id: managerId === '' ? null : Number(managerId),
      custom_screen_permissions: customScreens,
      custom_capability_permissions: customCaps,
    });
  };

  return (
    <div
      data-testid={`auth-user-editor-${user.id}`}
      className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden"
    >
      {/* Header */}
      <div className="px-5 py-4 border-b border-slate-200 bg-slate-50/70 flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <UserIcon className="w-4 h-4 text-purple-700" />
            <h3 className="text-base font-semibold text-slate-900">{user.full_name}</h3>
            <span className="font-mono text-xs text-slate-500">@{user.username}</span>
            <span
              className={`text-[11px] font-semibold px-2 py-0.5 rounded-full ${
                user.is_active ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-200 text-slate-600'
              }`}
            >
              {user.is_active ? 'Aktif' : 'Pasif'}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            Varsayılan yetkiler bağlı olduğu gruplardan miras alınır. Aşağıdan yalnızca bu kişiye özel <strong>Özel Aç</strong> veya <strong>Özel Kapat</strong> verebilirsiniz.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <button
            type="button"
            aria-label={`${user.full_name} kullanıcısını düzenle`}
            onClick={() => onOpenProfileEdit(user)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700"
          >
            <Pencil className="w-3.5 h-3.5" /> Profil / Şifre
          </button>
          {canEditTree && totalOverrides > 0 && (
            <button
              type="button"
              data-testid="auth-user-reset-overrides-btn"
              onClick={resetAllOverrides}
              className="inline-flex items-center gap-1 rounded-lg border border-amber-200 bg-amber-50 hover:bg-amber-100 px-3 py-1.5 text-xs font-medium text-amber-800"
            >
              <RotateCcw className="w-3.5 h-3.5" /> Gruba Dön ({totalOverrides})
            </button>
          )}
          {canEditTree && (
            <button
              type="button"
              data-testid="auth-user-save-overrides-btn"
              disabled={saving}
              onClick={handleSave}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-50 px-3.5 py-1.5 text-xs font-semibold text-white"
            >
              <Save className="w-3.5 h-3.5" /> {saving ? 'Kaydediliyor…' : 'Kişi Yetkilerini Kaydet'}
            </button>
          )}
        </div>
      </div>

      <div className="p-5 space-y-6">
        {/* Bağlı Gruplar (Çoklu Üyelik) */}
        <div className="rounded-xl border border-slate-200 p-4 space-y-2.5 bg-slate-50/40">
          <div className="flex items-center gap-1.5">
            <Shield className="w-4 h-4 text-purple-700" />
            <h4 className="text-xs font-semibold text-slate-800">
              Bağlı Olduğu Gruplar / Roller ({selectedRoles.length})
            </h4>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {flatNodes.map((n) => {
              const checked = selectedRoles.includes(n.role_code);
              const isDept = (n.node_type || '').toUpperCase() === 'DEPARTMENT';
              if (n.role_code === 'DEPT_LEGACY') return null;
              return (
                <button
                  key={n.role_code}
                  type="button"
                  data-testid={`user-group-pill-${n.role_code}`}
                  disabled={!canEditTree}
                  onClick={() => toggleRole(n.role_code)}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] font-medium border transition ${
                    checked
                      ? 'bg-purple-700 text-white border-purple-700 shadow-2xs'
                      : isDept
                      ? 'bg-indigo-50/50 text-indigo-700 border-indigo-200 hover:bg-indigo-100/70'
                      : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
                  } disabled:opacity-60`}
                >
                  {checked && <Check className="w-3 h-3" />}
                  {isDept ? `[Dal] ${n.role_label}` : n.role_label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Bağlı Olduğu Yönetici & Bildirim Eskalasyon Zinciri */}
        <div className="rounded-xl border border-slate-200 p-4 space-y-2.5 bg-slate-50/40">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <GitBranch className="w-4 h-4 text-purple-700" />
              <h4 className="text-xs font-semibold text-slate-800">
                Bağlı Olduğu Yönetici (Üst Amiri) &amp; Eskalasyon Zinciri
              </h4>
            </div>
            <span className="text-[11px] text-slate-500">
              İleride 24 saatlik bildirim eskalasyonunda kullanılır
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-center">
            <select
              data-testid="auth-user-manager-select"
              disabled={!canEditTree}
              value={managerId}
              onChange={(e) => setManagerId(e.target.value)}
              className="w-full rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-800 focus:border-purple-400 focus:outline-none disabled:bg-slate-100 disabled:opacity-60"
            >
              <option value="">Bağlı yönetici seçilmedi (Üst amir yok)</option>
              {managerOptions.map((m) => (
                <option key={m.id} value={String(m.id)}>
                  {m.full_name} {m.role_label ? `· ${m.role_label}` : ''}
                </option>
              ))}
            </select>

            <div
              data-testid="auth-user-escalation-chain"
              className="flex flex-wrap items-center gap-1 text-[11px] text-slate-600"
            >
              <span className="rounded-md bg-slate-900 px-2 py-0.5 font-semibold text-white">
                {user.full_name}
              </span>
              {liveEscalationChain.map((step) => (
                <React.Fragment key={`${step.id}-${step.is_auto_fallback ? 'fb' : 'dir'}`}>
                  <ArrowRight className="w-3 h-3 text-slate-400 shrink-0" />
                  <span
                    title={step.role_label || ''}
                    className={`rounded-md px-2 py-0.5 font-medium border ${
                      step.is_auto_fallback
                        ? 'bg-purple-50 text-purple-800 border-purple-200 border-dashed'
                        : 'bg-white text-slate-800 border-slate-200'
                    }`}
                  >
                    {step.full_name}
                    {step.is_active === false ? ' (Pasif)' : ''}
                    {step.is_auto_fallback ? ' (Otomatik Son Basamak)' : ''}
                  </span>
                </React.Fragment>
              ))}
              {liveEscalationChain.length === 0 && (
                <span className="text-[11px] text-slate-400 ml-1">En üst yönetici basamağı</span>
              )}
            </div>
          </div>
        </div>

        {/* Arama ve Sadece Özel Ayarlar Filtresi */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5">
            <button
              type="button"
              onClick={() => setFilterMode('all')}
              className={`rounded-md px-3 py-1 text-xs font-semibold transition ${
                filterMode === 'all' ? 'bg-white text-slate-900 shadow-2xs' : 'text-slate-600'
              }`}
            >
              Tümü
            </button>
            <button
              type="button"
              data-testid="auth-user-filter-overrides-btn"
              onClick={() => setFilterMode('overrides')}
              className={`rounded-md px-3 py-1 text-xs font-semibold transition ${
                filterMode === 'overrides' ? 'bg-white text-purple-900 shadow-2xs' : 'text-slate-600'
              }`}
            >
              Sadece Özel Ayarlar ({totalOverrides})
            </button>
          </div>

          <div className="relative w-64">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              data-testid="auth-user-cap-search-input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ekran, adım veya gizleme ara…"
              className="w-full rounded-lg border border-slate-200 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-800 focus:border-purple-400 focus:outline-none"
            />
          </div>
        </div>

        {/* 1. Ekran Erişimleri (Miras / Gizli / Salt Okunur / Tam Yetki) */}
        {visibleScreens.length > 0 && (
          <div className="space-y-2">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700">
              1. Ekran Erişimleri (Kişisel İstisna)
            </h4>
            <div className="divide-y divide-slate-100 rounded-xl border border-slate-200 overflow-hidden">
              {visibleScreens.map((scr) => {
                const inh = inheritedScreens[scr.key] || 'NONE';
                const ov = customScreens[scr.key] || 'INHERIT';
                const isCustom = ov !== 'INHERIT';
                return (
                  <div
                    key={scr.key}
                    className={`flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 ${
                      isCustom ? 'bg-purple-50/40 border-l-4 border-l-purple-600' : 'bg-white'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-semibold text-slate-800">{scr.label}</span>
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">
                          Gruptan: {SCREEN_LABEL_SHORT[inh]}
                        </span>
                      </div>
                      <div className="text-[11px] text-slate-500">{scr.description}</div>
                    </div>

                    <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 shrink-0">
                      {[
                        { val: 'INHERIT', lbl: 'Miras', cls: 'bg-slate-800 text-white' },
                        { val: 'NONE', lbl: 'Gizli', cls: 'bg-rose-600 text-white' },
                        { val: 'READ', lbl: 'Salt Okunur', cls: 'bg-amber-600 text-white' },
                        { val: 'WRITE', lbl: 'Tam Yetki', cls: 'bg-emerald-600 text-white' },
                      ].map((opt) => (
                        <button
                          key={opt.val}
                          type="button"
                          data-testid={`user-screen-${scr.key}-${opt.val}`}
                          disabled={!canEditTree}
                          onClick={() => setScreenOverride(scr.key, opt.val)}
                          className={`rounded-md px-2 py-1 text-[11px] font-semibold transition ${
                            ov === opt.val ? opt.cls : 'text-slate-600 hover:bg-white'
                          } disabled:opacity-50`}
                        >
                          {opt.lbl}
                        </button>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* 2. İşlem, İş Akışı Adımları & Veri Gizleme (3 Durumlu: Miras / Özel Aç / Özel Kapat) */}
        <div className="space-y-3">
          {visibleCategories.map((cat) => (
            <div key={cat.key} className="rounded-xl border border-slate-200 overflow-hidden">
              <div className="px-3.5 py-2.5 bg-slate-50 border-b border-slate-200">
                <div className="text-xs font-semibold text-slate-900">{cat.label}</div>
                <div className="text-[11px] text-slate-500">{cat.description}</div>
              </div>
              <div className="divide-y divide-slate-100">
                {cat.capabilities.map((cap) => {
                  const inh = Boolean(inheritedCaps[cap.key]);
                  const ov = customCaps[cap.key] || 'INHERIT';
                  const isSysAdminLockedCap =
                    selectedRoles.includes('SYSADMIN')
                    && (cap.key === 'visibility.audit_logs' || cap.key === 'sample.delete');
                  const effective = isSysAdminLockedCap ? true : (ov === 'INHERIT' ? inh : ov === 'ALLOW');
                  const conflict = computeCapabilityScreenConflict(
                    cap,
                    effectiveScreens,
                    effective ? 'ALLOW' : 'DENY',
                    catalog?.screens,
                    selectedRoles,
                  );
                  const rowTint =
                    ov === 'ALLOW'
                      ? 'bg-emerald-50/40 border-l-4 border-l-emerald-600'
                      : ov === 'DENY'
                      ? 'bg-rose-50/40 border-l-4 border-l-rose-600'
                      : 'bg-white';

                  return (
                    <div key={cap.key} className={`px-3.5 py-2.5 space-y-2 ${rowTint}`}>
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-medium text-slate-900">{cap.label}</span>
                            <span
                              className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${
                                inh ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'
                              }`}
                            >
                              Gruptan: {cap.kind === 'visibility' ? (inh ? 'Görünür' : 'Gizli') : (inh ? 'Açık' : 'Kapalı')}
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-500">{cap.description}</div>
                        </div>

                        <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 shrink-0">
                          <button
                            type="button"
                            data-testid={`user-cap-${cap.key}-INHERIT`}
                            disabled={!canEditTree}
                            onClick={() => setCapOverride(cap.key, 'INHERIT')}
                            className={`rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                              ov === 'INHERIT' ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-white'
                            }`}
                          >
                            Miras
                          </button>
                          <button
                            type="button"
                            data-testid={`user-cap-${cap.key}-ALLOW`}
                            disabled={!canEditTree}
                            onClick={() => setCapOverride(cap.key, 'ALLOW')}
                            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                              ov === 'ALLOW' ? 'bg-emerald-600 text-white' : 'text-emerald-700 hover:bg-emerald-50'
                            }`}
                          >
                            <Check className="w-3 h-3" /> {cap.kind === 'visibility' ? 'Göster' : 'Özel Aç'}
                          </button>
                          <button
                            type="button"
                            data-testid={`user-cap-${cap.key}-DENY`}
                            disabled={!canEditTree}
                            onClick={() => setCapOverride(cap.key, 'DENY')}
                            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-semibold transition ${
                              ov === 'DENY' ? 'bg-rose-600 text-white' : 'text-rose-700 hover:bg-rose-50'
                            }`}
                          >
                            <X className="w-3 h-3" /> {cap.kind === 'visibility' ? 'Gizle' : 'Özel Kapat'}
                          </button>
                        </div>
                      </div>

                      {conflict && canEditTree && (
                        <div
                          data-testid={`cap-screen-conflict-${cap.key}`}
                          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-900"
                        >
                          <span className="inline-flex items-center gap-1.5">
                            <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                            Bu yetkinin çalışması için <strong>{conflict.screenLabel}</strong> ekranı{' '}
                            <strong>{conflict.requiredLevel === 'WRITE' ? 'Tam Yetki' : 'Salt Okunur'}</strong> olmalıdır.
                          </span>
                          <button
                            type="button"
                            data-testid={`cap-screen-promote-${cap.key}`}
                            onClick={() => setScreenOverride(conflict.screenKey, conflict.requiredLevel)}
                            className="rounded-md bg-amber-700 hover:bg-amber-800 px-2.5 py-1 text-[11px] font-semibold text-white shrink-0"
                          >
                            Ekranı {conflict.requiredLevel === 'WRITE' ? 'Tam Yetki' : 'Salt Okunur'} Yap
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}

          {visibleScreens.length === 0 && visibleCategories.length === 0 && (
            <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-400">
              {filterMode === 'overrides'
                ? 'Bu kişi için tanımlanmış özel yetki istisnası yok — tüm yetkiler bağlı olduğu gruplardan miras alınıyor.'
                : 'Aramayla eşleşen yetki bulunamadı.'}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
