import React, { useCallback, useEffect, useState } from 'react';
import {
  UserCog,
  UserPlus,
  Pencil,
  Trash2,
  RefreshCw,
  CheckCircle2,
  XCircle,
  Shield,
  X,
  Plus,
  Save,
  Eye,
  EyeOff,
  KeyRound,
  SlidersHorizontal,
  Bell,
} from 'lucide-react';
import NotificationSettingsPanel from '../components/NotificationSettingsPanel';
import { translateText } from '../i18n/translations';
import {
  getUsers,
  createUser,
  updateUser,
  deleteUser,
  getRoles,
  createRole,
  updateRole,
  deleteRole,
  extractError,
} from '../services/api';
import { getUserRoles, useAuth, USER_ADMIN_ROLES } from '../state/AuthContext';
import { ROLE_LABEL } from '../utils/format';

export const MENU_DEFINITIONS = [
  { key: 'dashboard', label: 'Yönetici Paneli' },
  { key: 'samples', label: 'Numune & Çalışma Takip' },
  { key: 'planning', label: 'Çalışma Planlama & Takvim' },
  { key: 'personnel', label: 'Personel İş Yükü' },
  { key: 'studies', label: 'GLP Çalışmaları' },
  { key: 'conflicts', label: 'Açık Çakışmalar' },
  { key: 'my_tasks', label: 'Bugünkü Görevlerim' },
  { key: 'users', label: 'Kullanıcı Yönetimi' },
  { key: 'settings', label: 'Sistem Ayarları' },
];

const DEFAULT_ROLE_OPTIONS = [
  { role_code: 'EXECUTIVE', role_label: 'Üst Yönetim (GM / GMY)' },
  { role_code: 'SYSADMIN', role_label: 'Sistem Proje Yöneticisi (SYSADMIN)' },
  { role_code: 'TFM', role_label: 'Tesis Yöneticisi (TY)' },
  { role_code: 'GLP_LAB_MANAGER', role_label: 'GLP Laboratuvar Müdürü' },
  { role_code: 'STUDY_DIRECTOR', role_label: 'Çalışma Yöneticisi (SD)' },
  { role_code: 'PLANNING_COORDINATOR', role_label: 'GLP Test Birim Yöneticisi (TBY)' },
  { role_code: 'PLAN_PREPARER', role_label: 'Plan Hazırlayan' },
  { role_code: 'QA', role_label: 'Kalite Güvence (QA)' },
  { role_code: 'TECHNICIAN', role_label: 'Teknisyen' },
  { role_code: 'ANALYST', role_label: 'Analist' },
  { role_code: 'SALES', role_label: 'Satış Sorumlusu' },
  { role_code: 'SALES_SUPPORT', role_label: 'Satış Destek Personeli' },
  { role_code: 'GLPTOTLP', role_label: 'GLP / TLP Kod Yetkisi (GLPtoTLP)' },
  { role_code: 'TRM_KABUL', role_label: 'GLP Numune Kabul Sorumlusu (TRM)' },
];

const ACCESS_CYCLE = ['NONE', 'READ', 'WRITE'];

const ACCESS_META = {
  NONE: {
    label: 'Gizli',
    fullLabel: 'Gizli (Görmesin)',
    cls: 'bg-slate-100 text-slate-500 border-slate-200 hover:bg-slate-200/70',
    Icon: EyeOff,
  },
  READ: {
    label: 'Salt Okunur',
    fullLabel: 'Salt Okunur (Sadece Görsün)',
    cls: 'bg-amber-50 text-amber-800 border-amber-200 hover:bg-amber-100',
    Icon: Eye,
  },
  WRITE: {
    label: 'Tam Yetki',
    fullLabel: 'Tam Yetki (Düzenlesin)',
    cls: 'bg-emerald-50 text-emerald-800 border-emerald-200 hover:bg-emerald-100',
    Icon: Pencil,
  },
};

function buildRoleScreenMap(roleObj) {
  const raw = roleObj?.screen_permissions && typeof roleObj.screen_permissions === 'object'
    ? roleObj.screen_permissions
    : {};
  const allowed = Array.isArray(roleObj?.allowed_menus) ? roleObj.allowed_menus : [];
  const isRo = Boolean(roleObj?.is_read_only);
  const map = {};
  MENU_DEFINITIONS.forEach((m) => {
    const val = String(raw[m.key] || '').toUpperCase();
    if (val === 'NONE' || val === 'READ' || val === 'WRITE') {
      map[m.key] = val;
    } else if (allowed.includes(m.key)) {
      map[m.key] = isRo ? 'READ' : 'WRITE';
    } else {
      map[m.key] = 'NONE';
    }
  });
  return map;
}

const EMPTY_FORM = {
  username: '',
  full_name: '',
  email: '',
  phone: '',
  roles: ['TECHNICIAN'],
  password: '',
  max_daily_hours: 9,
  is_active: true,
  custom_screen_permissions: {},
};

function createDefaultNewRoleScreenMap() {
  const map = {};
  MENU_DEFINITIONS.forEach((m) => {
    map[m.key] = ['dashboard', 'samples', 'planning', 'personnel', 'studies', 'conflicts'].includes(m.key)
      ? 'READ'
      : 'NONE';
  });
  return map;
}

const EMPTY_ROLE_FORM = {
  role_code: '',
  role_label: '',
  screen_permissions: createDefaultNewRoleScreenMap(),
};

const USERNAME_REGEX = /^[a-zA-Z0-9_.-]+$/;
const ROLE_CODE_REGEX = /^[A-Z0-9_]{2,40}$/;

export default function UserManagement({ onChanged }) {
  const { user: currentUser, isSysAdmin, refreshUser } = useAuth();
  const [activeTab, setActiveTab] = useState('users');
  const [users, setUsers] = useState([]);
  const [roles, setRoles] = useState([]);
  const [roleDrafts, setRoleDrafts] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);


  const [modalOpen, setModalOpen] = useState(false);
  const [editingUser, setEditingUser] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [formError, setFormError] = useState(null);
  const [saving, setSaving] = useState(false);


  const [roleModalOpen, setRoleModalOpen] = useState(false);
  const [newRoleForm, setNewRoleForm] = useState(EMPTY_ROLE_FORM);
  const [roleFormError, setRoleFormError] = useState(null);
  const [savingRoleCode, setSavingRoleCode] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [usersRes, rolesRes] = await Promise.all([
        getUsers(),
        getRoles().catch(() => ({ data: [] })),
      ]);
      setUsers(usersRes.data || []);
      const roleList = rolesRes.data?.length ? rolesRes.data : DEFAULT_ROLE_OPTIONS;
      setRoles(roleList);
      const drafts = {};
      roleList.forEach((r) => {
        drafts[r.role_code] = {
          role_label: r.role_label,
          screen_permissions: buildRoleScreenMap(r),
        };
      });
      setRoleDrafts(drafts);
    } catch (err) {
      setError(extractError(err, 'Kullanıcı ve rol listesi alınamadı.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const openCreateModal = () => {
    setEditingUser(null);
    setForm({ ...EMPTY_FORM, custom_screen_permissions: {} });
    setFormError(null);
    setModalOpen(true);
  };

  const openEditModal = (u) => {
    setEditingUser(u);
    const customMap =
      u.custom_screen_permissions && typeof u.custom_screen_permissions === 'object'
        ? { ...u.custom_screen_permissions }
        : {};
    setForm({
      username: u.username,
      full_name: u.full_name,
      email: u.email || '',
      phone: u.phone || '',
      roles: getUserRoles(u),
      password: '',
      max_daily_hours: u.max_daily_hours ?? 9,
      is_active: u.is_active !== false,
      custom_screen_permissions: customMap,
    });
    setFormError(null);
    setModalOpen(true);
  };

  const handleSave = async (e) => {
    e.preventDefault();
    const cleanUsername = form.username.trim();
    const cleanFullName = form.full_name.trim();

    if (!USERNAME_REGEX.test(cleanUsername)) {
      setFormError("Kullanıcı adı boşluk içeremez; yalnızca harf, rakam ve '_', '-', '.' karakterlerinden oluşabilir.");
      return;
    }
    if (!cleanFullName) {
      setFormError('Ad Soyad (Görünecek İsim) alanı zorunludur.');
      return;
    }
    if (!form.roles.length) {
      setFormError('En az bir rol seçin.');
      return;
    }
    if (!editingUser && !form.password.trim()) {
      setFormError('Yeni kullanıcı için şifre belirlenmesi zorunludur.');
      return;
    }

    const cleanCustomPerms = {};
    Object.entries(form.custom_screen_permissions || {}).forEach(([k, v]) => {
      const lvl = String(v || '').toUpperCase();
      if (lvl === 'NONE' || lvl === 'READ' || lvl === 'WRITE') {
        cleanCustomPerms[k] = lvl;
      }
    });

    setSaving(true);
    setFormError(null);
    setNotice(null);
    try {
      const payload = {
        username: cleanUsername.toLowerCase(),
        full_name: cleanFullName,
        email: form.email.trim() || null,
        phone: form.phone.trim() || null,
        roles: form.roles,
        max_daily_hours: Number(form.max_daily_hours) || 9,
        is_active: Boolean(form.is_active),
        custom_screen_permissions: cleanCustomPerms,
      };
      if (form.password.trim()) {
        payload.password = form.password.trim();
      }

      if (editingUser) {
        await updateUser(editingUser.id, payload);
        setNotice(`'${cleanUsername}' kullanıcısı ve ekran yetkileri güncellendi.`);
      } else {
        await createUser(payload);
        setNotice(`'${cleanUsername}' (${cleanFullName}) kullanıcısı oluşturuldu.`);
      }

      setModalOpen(false);
      await load();
      await refreshUser?.();
      onChanged?.();
    } catch (err) {
      setFormError(extractError(err, 'Kullanıcı kaydedilemedi.'));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (u) => {
    if (u.id === currentUser?.id) return;
    if (!window.confirm(translateText(`"${u.username}" (${u.full_name}) kullanıcısını silmek istediğinize emin misiniz?`))) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      await deleteUser(u.id);
      setNotice(`'${u.username}' kullanıcısı silindi.`);
      await load();
      onChanged?.();
    } catch (err) {
      setError(extractError(err, 'Kullanıcı silinemedi.'));
    }
  };


  const cycleRoleScreenPermission = (roleCode, menuKey) => {
    if (roleCode === 'SYSADMIN' && menuKey === 'users') return;
    setRoleDrafts((prev) => {
      const curr = prev[roleCode] || { role_label: roleCode, screen_permissions: {} };
      const currLvl = curr.screen_permissions?.[menuKey] || 'NONE';
      const nextIdx = (ACCESS_CYCLE.indexOf(currLvl) + 1) % ACCESS_CYCLE.length;
      const nextLvl = ACCESS_CYCLE[nextIdx];
      return {
        ...prev,
        [roleCode]: {
          ...curr,
          screen_permissions: {
            ...curr.screen_permissions,
            [menuKey]: nextLvl,
          },
        },
      };
    });
  };

  const setRoleScreenPermission = (roleCode, menuKey, level) => {
    if (roleCode === 'SYSADMIN' && menuKey === 'users') return;
    setRoleDrafts((prev) => {
      const curr = prev[roleCode] || { role_label: roleCode, screen_permissions: {} };
      return {
        ...prev,
        [roleCode]: {
          ...curr,
          screen_permissions: {
            ...curr.screen_permissions,
            [menuKey]: level,
          },
        },
      };
    });
  };

  const setAllScreensForRole = (roleCode, level) => {
    setRoleDrafts((prev) => {
      const curr = prev[roleCode] || { role_label: roleCode, screen_permissions: {} };
      const nextMap = {};
      MENU_DEFINITIONS.forEach((m) => {
        if (roleCode === 'SYSADMIN' && m.key === 'users') {
          nextMap[m.key] = 'WRITE';
        } else {
          nextMap[m.key] = level;
        }
      });
      return {
        ...prev,
        [roleCode]: {
          ...curr,
          screen_permissions: nextMap,
        },
      };
    });
  };

  const handleSaveRolePermission = async (roleCode) => {
    const draft = roleDrafts[roleCode];
    if (!draft) return;
    setSavingRoleCode(roleCode);
    setError(null);
    setNotice(null);
    try {
      const sp = draft.screen_permissions || {};
      const allowedMenus = MENU_DEFINITIONS.map((m) => m.key).filter((k) => sp[k] === 'READ' || sp[k] === 'WRITE');
      const writeMenus = MENU_DEFINITIONS.map((m) => m.key).filter((k) => sp[k] === 'WRITE');
      const isReadOnly = allowedMenus.length > 0 && writeMenus.length === 0;
      await updateRole(roleCode, {
        role_label: draft.role_label,
        screen_permissions: sp,
        allowed_menus: allowedMenus,
        is_read_only: isReadOnly,
      });
      await load();
      await refreshUser?.();
      setNotice(`'${draft.role_label}' (${roleCode}) rolünün ekran bazlı yetki matrisi güncellendi.`);
    } catch (err) {
      setError(extractError(err, 'Rol yetkileri güncellenemedi.'));
    } finally {
      setSavingRoleCode(null);
    }
  };

  const handleCreateNewRole = async (e) => {
    e.preventDefault();
    const code = newRoleForm.role_code.trim().toUpperCase().replace(/\s+/g, '_');
    const label = newRoleForm.role_label.trim();
    if (!ROLE_CODE_REGEX.test(code)) {
      setRoleFormError("Rol kodu yalnızca büyük İngilizce harf, rakam ve '_' içerebilir (Örn: GMY_OPERASYON).");
      return;
    }
    if (!label) {
      setRoleFormError('Rolün Türkçe görünen adı zorunludur.');
      return;
    }
    const sp = newRoleForm.screen_permissions || {};
    const allowedMenus = MENU_DEFINITIONS.map((m) => m.key).filter((k) => sp[k] === 'READ' || sp[k] === 'WRITE');
    const writeMenus = MENU_DEFINITIONS.map((m) => m.key).filter((k) => sp[k] === 'WRITE');
    if (!allowedMenus.length) {
      setRoleFormError('En az 1 ekran için "Salt Okunur" veya "Tam Yetki" seçmelisiniz.');
      return;
    }

    setSavingRoleCode('NEW');
    setRoleFormError(null);
    setNotice(null);
    try {
      await createRole({
        role_code: code,
        role_label: label,
        screen_permissions: sp,
        allowed_menus: allowedMenus,
        is_read_only: allowedMenus.length > 0 && writeMenus.length === 0,
      });
      setRoleModalOpen(false);
      setNewRoleForm({
        role_code: '',
        role_label: '',
        screen_permissions: createDefaultNewRoleScreenMap(),
      });
      await load();
      setNotice(`Yeni '${label}' (${code}) rolü oluşturuldu.`);
    } catch (err) {
      setRoleFormError(extractError(err, 'Yeni rol oluşturulamadı.'));
    } finally {
      setSavingRoleCode(null);
    }
  };

  const handleDeleteCustomRole = async (r) => {
    if (r.is_system) return;
    if (!window.confirm(translateText(`"${r.role_label}" (${r.role_code}) rolünü silmek istiyor musunuz?`))) return;
    setError(null);
    setNotice(null);
    try {
      await deleteRole(r.role_code);
      await load();
      setNotice(`'${r.role_code}' rolü silindi.`);
    } catch (err) {
      setError(extractError(err, 'Rol silinemedi.'));
    }
  };

  const roleOptions = roles.length ? roles : DEFAULT_ROLE_OPTIONS;
  const assignableRoles = [
    ...roleOptions,
    ...form.roles.filter((code) => !roleOptions.some((role) => role.role_code === code))
      .map((code) => ({ role_code: code, role_label: ROLE_LABEL[code] || code })),
  ];
  const selectedRoleMaps = assignableRoles
    .filter((role) => form.roles.includes(role.role_code))
    .map(buildRoleScreenMap);
  const selectedRoleScreenMap = Object.fromEntries(MENU_DEFINITIONS.map(({ key }) => [
    key,
    ['WRITE', 'READ'].find((level) => selectedRoleMaps.some((permissions) => permissions[key] === level)) || 'NONE',
  ]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">Kullanıcı ve Rol Yetkileri Yönetimi</h2>
          <p className="text-sm text-slate-500">
            Ekran bazlı 3 seviyeli yetki matrisi: her ekran için <strong>Gizli (Görmesin)</strong>,{' '}
            <strong>Salt Okunur (Sadece Görsün)</strong> veya <strong>Tam Yetki (Düzenlesin)</strong> tanımlayın.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isSysAdmin && (
            <div className="inline-flex rounded-lg border border-slate-300 bg-white p-1 shadow-xs">
              <button
                type="button"
                onClick={() => setActiveTab('users')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition ${
                  activeTab === 'users'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <UserCog className="w-3.5 h-3.5" />
                <span>Kullanıcı Hesapları ({users.length})</span>
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('roles')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition ${
                  activeTab === 'roles'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <SlidersHorizontal className="w-3.5 h-3.5" />
                <span>Rol Yönetimi ve Ekran Yetki Matrisi ({roleOptions.length})</span>
              </button>
              <button
                type="button"
                data-testid="tab-notification-recipients"
                onClick={() => setActiveTab('notifications')}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition ${
                  activeTab === 'notifications'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <Bell className="w-3.5 h-3.5" />
                <span>Bildirim & E-posta Alıcıları</span>
              </button>
            </div>
          )}

          {activeTab !== 'notifications' && (
            <button
              type="button"
              onClick={load}
              className="flex items-center gap-1.5 text-xs font-medium text-slate-600 border border-slate-300 bg-white rounded-md px-3 py-2 hover:bg-slate-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} /> Yenile
            </button>
          )}

          {activeTab === 'users' ? (
            <button
              type="button"
              onClick={() => openCreateModal()}
              className="flex items-center gap-2 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-md px-4 py-2 shadow-xs"
            >
              <UserPlus className="w-4 h-4" /> Yeni Kullanıcı Ekle
            </button>
          ) : activeTab === 'roles' ? (
            isSysAdmin && (
              <button
                type="button"
                onClick={() => {
                  setRoleFormError(null);
                  setNewRoleForm({
                    role_code: '',
                    role_label: '',
                    screen_permissions: createDefaultNewRoleScreenMap(),
                  });
                  setRoleModalOpen(true);
                }}
                className="flex items-center gap-1.5 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-md px-4 py-2 shadow-xs"
              >
                <Plus className="w-4 h-4" />
                <span>Yeni Rol Oluştur</span>
              </button>
            )
          ) : null}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-md bg-red-50 border border-red-200 text-sm text-red-700">{error}</div>
      )}
      {notice && (
        <div className="p-3 rounded-md bg-emerald-50 border border-emerald-200 text-xs font-semibold text-emerald-900">
          {notice}
        </div>
      )}


      {activeTab === 'notifications' && isSysAdmin && <NotificationSettingsPanel />}

      {activeTab === 'users' && (
        <div className="bg-white border border-slate-200 rounded-lg shadow-xs overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <UserCog className="w-4 h-4 text-slate-500" />
              <h3 className="text-sm font-semibold text-slate-800">Kayıtlı Kullanıcılar</h3>
            </div>
            <span className="text-xs text-slate-500">{users.length} hesap</span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="text-left px-5 py-3 font-semibold">Kullanıcı Adı</th>
                  <th className="text-left px-5 py-3 font-semibold">Ad Soyad (Görünen İsim)</th>
                  <th className="text-left px-5 py-3 font-semibold">Rol & Yetki Modu</th>
                  <th className="text-left px-5 py-3 font-semibold">Ekran Yetki Özeti</th>
                  <th className="text-left px-5 py-3 font-semibold">Durum</th>
                  <th className="text-right px-5 py-3 font-semibold">İşlemler</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading && users.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-5 py-8 text-center text-sm text-slate-400">
                      Kullanıcılar yükleniyor…
                    </td>
                  </tr>
                ) : (
                  users.map((u) => {
                    const isSelf = u.id === currentUser?.id;
                    const rInfo = roleOptions.find((r) => r.role_code === u.role);
                    const sp = u.screen_permissions || buildRoleScreenMap(rInfo);
                    const writeCount = MENU_DEFINITIONS.filter((m) => sp[m.key] === 'WRITE').length;
                    const readCount = MENU_DEFINITIONS.filter((m) => sp[m.key] === 'READ').length;
                    const customCount = Object.keys(u.custom_screen_permissions || {}).length;

                    return (
                      <tr key={u.id} className="hover:bg-slate-50">
                        <td className="px-5 py-3 font-mono text-xs font-semibold text-slate-800">
                          {u.username}
                          {isSelf && (
                            <span className="ml-2 font-sans text-[10px] px-1.5 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200">
                              Siz
                            </span>
                          )}
                        </td>
                        <td className="px-5 py-3 text-slate-900 font-medium">
                          <button
                            type="button"
                            aria-label={`${u.full_name} kullanıcısını düzenle`}
                            className="text-left hover:text-blue-700 hover:underline"
                            onClick={() => openEditModal(u)}
                          >
                            {u.full_name}
                          </button>
                          {u.email && <p className="text-xs text-slate-400 font-normal">{u.email}</p>}
                          {u.phone && <p className="text-xs text-slate-400 font-normal">{u.phone}</p>}
                        </td>
                        <td className="px-5 py-3">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {getUserRoles(u).map((code) => (
                              <span key={code} className="inline-flex items-center gap-1 text-xs font-semibold px-2.5 py-0.5 rounded border bg-slate-50 text-slate-700 border-slate-200">
                                <Shield className="w-3 h-3" />
                                {roleOptions.find((item) => item.role_code === code)?.role_label || ROLE_LABEL[code] || code}
                              </span>
                            ))}
                            {customCount > 0 && (
                              <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-200">
                                Özel Yetki ({customCount} ekran)
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-5 py-3 text-xs text-slate-600">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {writeCount > 0 && (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200">
                                <Pencil className="w-2.5 h-2.5" /> {writeCount} Tam Yetki
                              </span>
                            )}
                            {readCount > 0 && (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                                <Eye className="w-2.5 h-2.5" /> {readCount} Salt Okunur
                              </span>
                            )}
                            {writeCount === 0 && readCount === 0 && (
                              <span className="text-slate-400">Tüm ekranlar gizli</span>
                            )}
                          </div>
                        </td>
                        <td className="px-5 py-3">
                          {u.is_active !== false ? (
                            <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-700">
                              <CheckCircle2 className="w-3.5 h-3.5" /> Aktif
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-xs font-medium text-slate-400">
                              <XCircle className="w-3.5 h-3.5" /> Pasif
                            </span>
                          )}
                        </td>
                        <td className="px-5 py-3 text-right whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => openEditModal(u)}
                            className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-blue-700 px-2.5 py-1.5 rounded hover:bg-blue-50 transition"
                          >
                            <Pencil className="w-3.5 h-3.5" /> Düzenle / Ekran Yetkisi
                          </button>
                          <button
                            type="button"
                            disabled={isSelf}
                            onClick={() => handleDelete(u)}
                            title={isSelf ? 'Kendi aktif oturum hesabınızı silemezsiniz' : 'Kullanıcıyı Sil'}
                            className="ml-1 inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-red-700 px-2.5 py-1.5 rounded hover:bg-red-50 disabled:opacity-30 disabled:hover:bg-transparent transition"
                          >
                            <Trash2 className="w-3.5 h-3.5" /> Sil
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}


      {isSysAdmin && activeTab === 'roles' && (
        <div className="bg-white border border-slate-200 rounded-lg shadow-xs overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <KeyRound className="w-4 h-4 text-slate-500" />
                <h3 className="text-sm font-semibold text-slate-800">
                  Rol Yönetimi ve Ekran Bazlı 3 Seviyeli Yetki Matrisi
                </h3>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Her rol için ekran hücrelerine tıklayarak veya açılır menüden{' '}
                <span className="font-semibold text-slate-600">Gizli (Görmesin)</span>,{' '}
                <span className="font-semibold text-amber-800">Salt Okunur (Sadece Görsün)</span> veya{' '}
                <span className="font-semibold text-emerald-800">Tam Yetki (Düzenlesin)</span> seçip{' '}
                <strong>Kaydet</strong> butonuna basın.
              </p>
            </div>
            <div className="flex items-center gap-2 text-[11px]">
              <span className="inline-flex items-center gap-1 px-2 py-1 rounded border bg-slate-100 text-slate-600 border-slate-200 font-semibold">
                <EyeOff className="w-3 h-3" /> Gizli (Görmesin)
              </span>
              <span className="inline-flex items-center gap-1 px-2 py-1 rounded border bg-amber-50 text-amber-800 border-amber-200 font-semibold">
                <Eye className="w-3 h-3" /> Salt Okunur (Sadece Görsün)
              </span>
              <span className="inline-flex items-center gap-1 px-2 py-1 rounded border bg-emerald-50 text-emerald-800 border-emerald-200 font-semibold">
                <Pencil className="w-3 h-3" /> Tam Yetki (Düzenlesin)
              </span>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-[11px] uppercase tracking-wider text-slate-600 border-b border-slate-200">
                <tr>
                  <th className="text-left px-4 py-3 font-semibold min-w-[220px]">Rol Kodu & Görünen Ad</th>
                  <th className="text-center px-2.5 py-3 font-semibold min-w-[130px]">Hızlı Toplu Ayar</th>
                  {MENU_DEFINITIONS.map((m) => (
                    <th key={m.key} className="text-center px-2 py-3 font-semibold min-w-[108px]">
                      {m.label}
                    </th>
                  ))}
                  <th className="text-right px-4 py-3 font-semibold">İşlem</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {roleOptions.map((r) => {
                  const draft = roleDrafts[r.role_code] || {
                    role_label: r.role_label,
                    screen_permissions: buildRoleScreenMap(r),
                  };
                  const sp = draft.screen_permissions || {};
                  const isSavingThis = savingRoleCode === r.role_code;

                  return (
                    <tr key={r.role_code} className="hover:bg-slate-50/80">
                      <td className="px-4 py-3">
                        <div className="font-mono font-bold text-slate-900">{r.role_code}</div>
                        <input
                          type="text"
                          value={draft.role_label}
                          onChange={(e) =>
                            setRoleDrafts((prev) => ({
                              ...prev,
                              [r.role_code]: { ...draft, role_label: e.target.value },
                            }))
                          }
                          className="mt-1 w-full border border-slate-200 rounded px-2 py-1 text-xs text-slate-700 focus:outline-none focus:ring-1 focus:ring-blue-600"
                        />
                      </td>

                      <td className="px-2.5 py-3 text-center">
                        <div className="flex flex-col gap-1">
                          <button
                            type="button"
                            onClick={() => setAllScreensForRole(r.role_code, 'WRITE')}
                            className="px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200 hover:bg-emerald-100 transition"
                          >
                            Tümü Tam Yetki
                          </button>
                          <button
                            type="button"
                            disabled={r.role_code === 'SYSADMIN'}
                            onClick={() => setAllScreensForRole(r.role_code, 'READ')}
                            className="px-2 py-0.5 rounded text-[10px] font-semibold bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100 disabled:opacity-40 transition"
                          >
                            Tümü Salt Okunur
                          </button>
                          <button
                            type="button"
                            disabled={r.role_code === 'SYSADMIN'}
                            onClick={() => setAllScreensForRole(r.role_code, 'NONE')}
                            className="px-2 py-0.5 rounded text-[10px] font-semibold bg-slate-100 text-slate-600 border border-slate-200 hover:bg-slate-200 disabled:opacity-40 transition"
                          >
                            Tümü Gizli
                          </button>
                        </div>
                      </td>

                      {MENU_DEFINITIONS.map((m) => {
                        const level = sp[m.key] || 'NONE';
                        const meta = ACCESS_META[level] || ACCESS_META.NONE;
                        const IconComp = meta.Icon;
                        const lockedSysAdminUsers = r.role_code === 'SYSADMIN' && m.key === 'users';

                        return (
                          <td key={m.key} className="px-1.5 py-3 text-center align-middle">
                            <button
                              type="button"
                              disabled={lockedSysAdminUsers}
                              onClick={() => cycleRoleScreenPermission(r.role_code, m.key)}
                              title={`${m.label}: ${meta.fullLabel} (Değiştirmek için tıklayın)`}
                              className={`w-full inline-flex items-center justify-center gap-1 px-2 py-1.5 rounded-md border text-[11px] font-semibold transition ${meta.cls} disabled:opacity-50`}
                            >
                              <IconComp className="w-3 h-3 shrink-0" />
                              <span>{meta.label}</span>
                            </button>
                          </td>
                        );
                      })}

                      <td className="px-4 py-3 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={isSavingThis}
                            onClick={() => handleSaveRolePermission(r.role_code)}
                            className="inline-flex items-center gap-1 bg-slate-900 hover:bg-slate-800 text-white font-semibold px-3 py-1.5 rounded-md shadow-xs disabled:opacity-50 transition"
                          >
                            <Save className="w-3.5 h-3.5" />
                            <span>{isSavingThis ? 'Kaydediliyor…' : 'Kaydet'}</span>
                          </button>
                          {!r.is_system && (
                            <button
                              type="button"
                              onClick={() => handleDeleteCustomRole(r)}
                              title="Özel rolü sil"
                              className="p-1.5 text-slate-400 hover:text-red-700 hover:bg-red-50 rounded transition"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}


      {modalOpen && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <form
            onSubmit={handleSave}
            className="bg-white rounded-lg shadow-xl max-w-2xl w-full max-h-[92vh] overflow-y-auto p-6 space-y-4 text-sm border border-slate-200"
          >
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-bold text-slate-900">
                {editingUser ? `Kullanıcı ve Ekran Yetkilerini Düzenle: ${editingUser.username}` : 'Yeni Kullanıcı Ekle'}
              </h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="text-slate-400 hover:text-slate-600"
                aria-label="Kapat"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {formError && (
              <div className="p-2.5 bg-red-50 border border-red-200 text-red-700 rounded-md text-xs font-medium">
                {formError}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Kullanıcı Adı (Username) *
                </label>
                <input
                  type="text"
                  required
                  value={form.username}
                  onChange={(e) => setForm({ ...form, username: e.target.value })}
                  placeholder="Örn: ozkan.bey, anoop, invivo_3"
                  className="w-full border border-slate-300 rounded-md px-3 py-2 font-mono text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Ad Soyad (Ekranda Görünecek İsim) *
                </label>
                <input
                  type="text"
                  required
                  value={form.full_name}
                  onChange={(e) => setForm({ ...form, full_name: e.target.value })}
                  placeholder="Örn: Özkan Bey (Genel Müdür)"
                  className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <fieldset>
                <legend className="mb-1 text-xs font-medium text-slate-700">Sistem Rolleri *</legend>
                <div className="max-h-48 space-y-1 overflow-y-auto rounded-md border border-slate-300 p-2">
                  {assignableRoles.map(({ role_code: code, role_label: label }) => {
                    const protectedAdminRole = code === 'SYSADMIN' && (
                      editingUser?.id === currentUser?.id || ['yigit', 'yigit.kadir'].includes(editingUser?.username)
                    ) && getUserRoles(editingUser).includes(code);
                    return (
                      <label key={code} className="flex items-center gap-2 rounded px-1.5 py-1 text-sm">
                        <input
                          type="checkbox"
                          checked={form.roles.includes(code)}
                          disabled={protectedAdminRole || (!isSysAdmin && USER_ADMIN_ROLES.includes(code))}
                          onChange={(event) => {
                            const checked = event.target.checked;
                            setForm((previous) => ({
                              ...previous,
                              roles: checked ? [...previous.roles, code] : previous.roles.filter((role) => role !== code),
                            }));
                          }}
                        />
                        {label}
                      </label>
                    );
                  })}
                </div>
              </fieldset>

              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Günlük Maks. Saat
                </label>
                <input
                  type="number"
                  min={1}
                  max={12}
                  value={form.max_daily_hours}
                  onChange={(e) => setForm({ ...form, max_daily_hours: e.target.value })}
                  className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Kurumsal E-posta (Opsiyonel)
                </label>
                <input
                  type="email"
                  aria-label="Kurumsal e-posta"
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                  placeholder="Boş bırakılabilir"
                  className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
                />
              </div>

              <div>
                <label htmlFor="user-phone" className="block text-xs font-medium text-slate-700 mb-1">
                  Telefon (Opsiyonel)
                </label>
                <input
                  id="user-phone"
                  aria-label="Telefon"
                  type="tel"
                  autoComplete="tel"
                  maxLength={60}
                  value={form.phone}
                  onChange={(e) => setForm({ ...form, phone: e.target.value })}
                  placeholder="Boş bırakılabilir"
                  className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">
                {editingUser ? 'Yeni Şifre (Değiştirmek istemiyorsanız boş bırakın)' : 'Şifre *'}
              </label>
              <input
                type="password"
                required={!editingUser}
                value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
                placeholder={editingUser ? '•••••••• (Değişmeyecek)' : 'Örn: NanoLab2026!'}
                className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-600"
              />
            </div>


            <div className="border border-slate-200 rounded-lg p-3.5 bg-slate-50/60 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-xs font-bold text-slate-800">
                    Ekran Bazlı Görünürlük ve Düzenleme Yetkileri (Bu Kullanıcı İçin)
                  </h4>
                  <p className="text-[11px] text-slate-500">
                    İstediğiniz ekranı bu kullanıcı için <strong>Gizli (Görmesin)</strong>,{' '}
                    <strong>Salt Okunur (Sadece Görsün, Değişiklik Yapamasın)</strong> veya{' '}
                    <strong>Tam Yetki (Düzenleyebilsin)</strong> olarak ayarlayabilirsiniz.
                  </p>
                </div>
                {Object.keys(form.custom_screen_permissions || {}).length > 0 && (
                  <button
                    type="button"
                    onClick={() => setForm({ ...form, custom_screen_permissions: {} })}
                    className="text-[11px] font-semibold text-blue-700 hover:underline"
                  >
                    Tümünü Rol Varsayılanına Sıfırla
                  </button>
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {MENU_DEFINITIONS.map((m) => {
                  const roleDefault = selectedRoleScreenMap[m.key] || 'NONE';
                  const roleDefaultLabel = ACCESS_META[roleDefault]?.label || 'Gizli';
                  const customVal = form.custom_screen_permissions?.[m.key] || 'INHERIT';
                  const effectiveVal = customVal === 'INHERIT' ? roleDefault : customVal;

                  return (
                    <div
                      key={m.key}
                      className="flex items-center justify-between gap-2 p-2 rounded-md bg-white border border-slate-200"
                    >
                      <div className="min-w-0">
                        <div className="text-xs font-semibold text-slate-800 truncate">{m.label}</div>
                        <div className="text-[10px] text-slate-400">
                          Rol varsayılanı: <strong>{roleDefaultLabel}</strong>
                        </div>
                      </div>
                      <select
                        aria-label={`${m.label} yetkisi`}
                        value={customVal}
                        onChange={(e) => {
                          const val = e.target.value;
                          const next = { ...(form.custom_screen_permissions || {}) };
                          if (val === 'INHERIT') {
                            delete next[m.key];
                          } else {
                            next[m.key] = val;
                          }
                          setForm({ ...form, custom_screen_permissions: next });
                        }}
                        className={`text-xs font-semibold rounded px-2 py-1 border focus:outline-none ${
                          effectiveVal === 'WRITE'
                            ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                            : effectiveVal === 'READ'
                            ? 'bg-amber-50 text-amber-800 border-amber-200'
                            : 'bg-slate-100 text-slate-600 border-slate-200'
                        }`}
                      >
                        <option value="INHERIT">Rol Varsayılanı ({roleDefaultLabel})</option>
                        <option value="NONE">Gizli (Hiç Görmesin)</option>
                        <option value="READ">Salt Okunur (Sadece Görsün)</option>
                        <option value="WRITE">Tam Yetki (Düzenlesin)</option>
                      </select>
                    </div>
                  );
                })}
              </div>
            </div>

            <label className="flex items-center gap-2 text-xs text-slate-700 pt-1">
              <input
                type="checkbox"
                checked={form.is_active}
                disabled={editingUser?.id === currentUser?.id}
                onChange={(e) => setForm({ ...form, is_active: e.target.checked })}
                className="rounded border-slate-300 text-blue-700 focus:ring-blue-600"
              />
              <span>Hesap Aktif (Sisteme giriş yapabilir ve görev atanabilir)</span>
            </label>

            <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 rounded-md"
              >
                İptal
              </button>
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 text-xs font-semibold bg-slate-900 hover:bg-slate-800 text-white rounded-md disabled:opacity-50"
              >
                {saving ? 'Kaydediliyor…' : editingUser ? 'Değişiklikleri Kaydet' : 'Kullanıcı Oluştur'}
              </button>
            </div>
          </form>
        </div>
      )}


      {roleModalOpen && isSysAdmin && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <form
            onSubmit={handleCreateNewRole}
            className="bg-white rounded-lg shadow-xl max-w-xl w-full max-h-[92vh] overflow-y-auto p-6 space-y-4 text-sm border border-slate-200"
          >
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="text-base font-bold text-slate-900">+ Yeni Rol ve Ekran Yetki Matrisi Oluştur</h3>
              <button
                type="button"
                onClick={() => setRoleModalOpen(false)}
                className="text-slate-400 hover:text-slate-600"
                aria-label="Kapat"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {roleFormError && (
              <div className="p-2.5 bg-red-50 border border-red-200 text-red-700 rounded-md text-xs font-medium">
                {roleFormError}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Rol Kodu (Büyük Harf) *
                </label>
                <input
                  type="text"
                  required
                  value={newRoleForm.role_code}
                  onChange={(e) =>
                    setNewRoleForm({ ...newRoleForm, role_code: e.target.value.toUpperCase() })
                  }
                  placeholder="Örn: GMY_OPERASYON"
                  className="w-full border border-slate-300 rounded-md px-3 py-2 font-mono text-xs focus:outline-none focus:ring-2 focus:ring-blue-600"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Rol Görünen Adı (Türkçe) *
                </label>
                <input
                  type="text"
                  required
                  value={newRoleForm.role_label}
                  onChange={(e) => setNewRoleForm({ ...newRoleForm, role_label: e.target.value })}
                  placeholder="Örn: Genel Müdür Yardımcısı"
                  className="w-full border border-slate-300 rounded-md px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-blue-600"
                />
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <p className="text-xs font-semibold text-slate-700">
                  Her Ekran İçin Yetki Seviyesi:
                </p>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      const next = {};
                      MENU_DEFINITIONS.forEach((m) => { next[m.key] = 'WRITE'; });
                      setNewRoleForm({ ...newRoleForm, screen_permissions: next });
                    }}
                    className="px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200"
                  >
                    Tümü Tam Yetki
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const next = {};
                      MENU_DEFINITIONS.forEach((m) => { next[m.key] = 'READ'; });
                      setNewRoleForm({ ...newRoleForm, screen_permissions: next });
                    }}
                    className="px-2 py-0.5 rounded text-[10px] font-semibold bg-amber-50 text-amber-800 border border-amber-200"
                  >
                    Tümü Salt Okunur
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      const next = {};
                      MENU_DEFINITIONS.forEach((m) => { next[m.key] = 'NONE'; });
                      setNewRoleForm({ ...newRoleForm, screen_permissions: next });
                    }}
                    className="px-2 py-0.5 rounded text-[10px] font-semibold bg-slate-100 text-slate-600 border border-slate-200"
                  >
                    Tümü Gizli
                  </button>
                </div>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {MENU_DEFINITIONS.map((m) => {
                  const lvl = newRoleForm.screen_permissions?.[m.key] || 'NONE';
                  return (
                    <div
                      key={m.key}
                      className="flex items-center justify-between gap-2 px-3 py-2 rounded-md border border-slate-200 bg-slate-50/50 text-xs"
                    >
                      <span className="font-medium text-slate-800">{m.label}</span>
                      <select
                        value={lvl}
                        onChange={(e) =>
                          setNewRoleForm({
                            ...newRoleForm,
                            screen_permissions: {
                              ...(newRoleForm.screen_permissions || {}),
                              [m.key]: e.target.value,
                            },
                          })
                        }
                        className="text-xs font-semibold rounded px-2 py-1 border border-slate-300 bg-white"
                      >
                        <option value="NONE">Gizli (Görmesin)</option>
                        <option value="READ">Salt Okunur (Sadece Görsün)</option>
                        <option value="WRITE">Tam Yetki (Düzenlesin)</option>
                      </select>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setRoleModalOpen(false)}
                className="px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-100 rounded-md"
              >
                İptal
              </button>
              <button
                type="submit"
                disabled={savingRoleCode === 'NEW'}
                className="px-4 py-2 text-xs font-semibold bg-slate-900 hover:bg-slate-800 text-white rounded-md disabled:opacity-50"
              >
                {savingRoleCode === 'NEW' ? 'Oluşturuluyor…' : 'Rolü Oluştur'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
