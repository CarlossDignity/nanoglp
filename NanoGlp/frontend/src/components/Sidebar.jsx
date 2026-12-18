import React from 'react';
import { NavLink } from 'react-router-dom';
import {
  LayoutDashboard,
  CalendarClock,
  CalendarDays,
  Users,
  FlaskConical,
  ShieldAlert,
  Settings as SettingsIcon,
  ClipboardCheck,
  UserCog,
  Eye,
  TestTubes as FlaskRound,
  Activity,
  History,
} from 'lucide-react';
import { useAuth } from '../state/AuthContext';
import { usePreferences } from '../state/PreferencesContext';

export const ALL_NAV_SECTIONS = [
  {
    title: 'Operasyon & Takip',
    items: [
      { to: '/', menuKey: 'dashboard', label: 'Yönetici Paneli', icon: LayoutDashboard, tint: 'bg-[#007AFF]', end: true },
      { to: '/samples', menuKey: 'samples', label: 'Numune & Çalışma Takip', icon: FlaskRound, tint: 'bg-[#34C759]' },
      { to: '/planning', menuKey: 'planning', label: 'Çalışma Planlama', icon: CalendarClock, tint: 'bg-[#FF9500]' },
      { to: '/calendar', menuKey: 'planning', label: 'Takvim', icon: CalendarDays, tint: 'bg-[#5856D6]' },
      { to: '/personnel', menuKey: 'personnel', label: 'Personel İş Yükü', icon: Users, tint: 'bg-[#AF52DE]' },
      { to: '/studies', menuKey: 'studies', label: 'GLP Çalışmaları', icon: FlaskConical, tint: 'bg-[#00C7BE]' },
      { to: '/conflicts', menuKey: 'conflicts', label: 'Açık Çakışmalar', icon: ShieldAlert, tint: 'bg-[#FF3B30]', badgeKey: 'conflicts' },
      { to: '/my-tasks', menuKey: 'my_tasks', label: 'Bugünkü Görevlerim', icon: ClipboardCheck, tint: 'bg-[#32ADE6]' },
    ],
  },
  {
    title: 'Yönetim',
    items: [
      { to: '/audit-logs', requiredCapability: 'visibility.audit_logs', label: 'Denetim İzi', icon: History, tint: 'bg-[#7F56D9]' },
      { to: '/access-logs', requiredCapability: 'visibility.audit_logs', label: 'Giriş / Çıkış Kayıtları', icon: Activity, tint: 'bg-[#5856D6]' },
      { to: '/users', menuKey: 'users', label: 'Kullanıcı Yönetimi', icon: UserCog, tint: 'bg-[#007AFF]' },
      { to: '/settings', menuKey: 'settings', label: 'Sistem Ayarları', icon: SettingsIcon, tint: 'bg-[#8E8E93]' },
    ],
  },
];

export default function Sidebar({ badges = {} }) {
  const { allowedMenus, isReadOnly, isExecutive, isSysAdmin, isStrictSysAdmin, hasRole, hasCapability, getScreenAccess } = useAuth();
  const { t } = usePreferences();

  const sections = ALL_NAV_SECTIONS.map((sec) => ({
    ...sec,
    items: sec.items.filter((item) =>
      item.requiredCapability
        ? hasCapability(item.requiredCapability)
        : item.strictSysadminOnly
        ? isStrictSysAdmin
        : item.sysadminOnly
        ? isSysAdmin
        : allowedMenus.includes(item.menuKey)
    ),
  })).filter((sec) => sec.items.length > 0);

  return (
    <aside className="w-64 shrink-0 bg-[#F2F2F7]/80 dark:bg-[#141416]/90 backdrop-blur-2xl border-r border-black/[0.08] dark:border-white/[0.09] min-h-[calc(100vh-56px)] flex flex-col justify-between select-none">
      <nav className="p-3.5 space-y-5">
        {isReadOnly && (
          <div className="px-3 py-2 rounded-xl border border-[#FF9500]/30 bg-[#FF9500]/10 text-[#C93400] dark:text-[#FFD60A] text-[11px] flex items-center gap-2 font-semibold">
            <Eye className="w-3.5 h-3.5 shrink-0" />
            <span>
              {isExecutive
                ? t('Üst Yönetim: Salt Okunur')
                : hasRole('QA')
                ? t('QA Modu: Salt Okunur')
                : t('Bu Ekran: Salt Okunur')}
            </span>
          </div>
        )}

        {sections.map((section) => (
          <div key={section.title}>
            <p className="px-3 pb-1.5 text-[11px] font-semibold tracking-tight text-[#8E8E93]">
              {t(section.title)}
            </p>
            <div className="space-y-1">
              {section.items.map(({ to, menuKey, label, icon: Icon, tint, end, badgeKey }) => {
                const badge = badgeKey ? badges[badgeKey] : 0;
                const screenLevel = menuKey ? getScreenAccess?.(menuKey) : 'WRITE';
                const isScreenRo = screenLevel === 'READ';
                return (
                  <NavLink
                    key={to}
                    to={to}
                    end={end}
                    className={({ isActive }) =>
                      `group w-full flex items-center justify-between px-2.5 py-2 rounded-[11px] text-[13px] transition-all duration-150 ${
                        isActive
                          ? 'bg-[#007AFF] dark:bg-[#0A84FF] text-white font-semibold shadow-[0_2px_10px_rgba(0,122,255,0.28)]'
                          : 'text-[#1D1D1F]/85 dark:text-[#F5F5F7]/85 hover:bg-black/[0.05] dark:hover:bg-white/[0.07] font-medium'
                      }`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <span className="flex items-center gap-2.5 min-w-0">
                          <span
                            className={`w-6 h-6 rounded-[7px] flex items-center justify-center shrink-0 transition-transform group-hover:scale-105 ${
                              isActive
                                ? 'bg-white/20 text-white'
                                : `${tint || 'bg-[#007AFF]'} text-white shadow-2xs`
                            }`}
                          >
                            <Icon className="w-3.5 h-3.5" />
                          </span>
                          <span className="truncate">{t(label)}</span>
                        </span>
                        <span className="flex items-center gap-1.5">
                          {isScreenRo && (
                            <Eye
                              className={`w-3 h-3 ${isActive ? 'text-white/80' : 'text-[#8E8E93]'}`}
                              title={t('Salt Okunur Ekran', 'Read-Only Screen')}
                            />
                          )}
                          {badge > 0 && (
                            <span
                              className={`text-[10px] font-bold px-1.5 py-0.5 rounded-full ${
                                isActive
                                  ? 'bg-white text-[#007AFF]'
                                  : 'bg-[#FF3B30] text-white'
                              }`}
                            >
                              {badge}
                            </span>
                          )}
                        </span>
                      </>
                    )}
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
    </aside>
  );
}
