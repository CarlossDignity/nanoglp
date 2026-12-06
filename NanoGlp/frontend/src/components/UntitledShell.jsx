import React, { useEffect, useMemo, useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
  Search,
  LogOut,
  Eye,
  ChevronRight,
  Home,
  Menu,
  X,
  ArrowLeft,
} from 'lucide-react';
import { ALL_NAV_SECTIONS } from './Sidebar';
import NotificationBell from './NotificationBell';
import { getOdooSsoStatus } from '../services/api';
import { useAuth } from '../state/AuthContext';
import { ThemeLanguageControls, usePreferences } from '../state/PreferencesContext';
import { ROLE_LABEL } from '../utils/format';

function getInitials(name = '') {
  const parts = String(name || '')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (parts.length === 0) return 'NL';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export default function UntitledShell({ badges = {}, children }) {
  const { user, allowedMenus, isReadOnly, isExecutive, role, roleLabel, getScreenAccess, logout } = useAuth();
  const { theme, t, syncUserLanguagePreference } = usePreferences();
  const location = useLocation();
  const [navQuery, setNavQuery] = useState('');
  const [mobileOpen, setMobileOpen] = useState(false);
  const [odooHomeUrl, setOdooHomeUrl] = useState(null);

  useEffect(() => {
    let active = true;
    getOdooSsoStatus()
      .then((res) => {
        if (!active) return;
        const d = res?.data || {};
        if (d.enabled && d.odoo_home_url) {
          setOdooHomeUrl(d.odoo_home_url);
        }
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (user?.username) {
      syncUserLanguagePreference(user.username);
    }
  }, [user?.username, syncUserLanguagePreference]);

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  const displayedRole = t(roleLabel || ROLE_LABEL[user?.role] || user?.role || '');
  const baseUrl = import.meta.env.BASE_URL || '/';
  const logoSrc = theme === 'dark' ? `${baseUrl}nanolab-logo-dark.png` : `${baseUrl}nanolab-logo-light.png`;

  const sections = useMemo(() => {
    const q = navQuery.trim().toLowerCase();
    return ALL_NAV_SECTIONS.map((sec) => ({
      ...sec,
      items: sec.items.filter((item) => {
        const permitted = item.sysadminOnly
          ? ['SYSADMIN', 'ADMIN'].includes(role)
          : allowedMenus.includes(item.menuKey);
        if (!permitted) return false;
        if (!q) return true;
        return t(item.label).toLowerCase().includes(q);
      }),
    })).filter((sec) => sec.items.length > 0);
  }, [allowedMenus, role, navQuery, t]);

  const activeNavMeta = useMemo(() => {
    const p = location.pathname;
    for (const sec of ALL_NAV_SECTIONS) {
      for (const item of sec.items) {
        if (item.end ? p === item.to : p.startsWith(item.to) && item.to !== '/') {
          return { section: t(sec.title), page: t(item.label) };
        }
      }
    }
    return { section: t('Operasyon & Takip'), page: t('Yönetici Paneli') };
  }, [location.pathname, t]);

  const SidebarContent = (
    <div className="flex flex-col h-full bg-white dark:bg-[#0C111D] text-[#344054] dark:text-[#CECFD2]">

      <div className="h-16 px-5 flex items-center justify-between gap-2 border-b border-[#EAECF0] dark:border-[#1F242F] shrink-0">
        <img
          src={logoSrc}
          alt="NanoLab"
          className="h-8 w-auto object-contain select-none shrink-0"
          draggable={false}
        />
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="lg:hidden p-1.5 rounded-lg text-[#667085] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]"
          aria-label="Kapat"
        >
          <X className="w-4 h-4" />
        </button>
      </div>


      <div className="px-4 pt-4 pb-2 shrink-0">
        <div className="relative">
          <Search className="w-4 h-4 text-[#667085] dark:text-[#85888E] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={navQuery}
            onChange={(e) => setNavQuery(e.target.value)}
            placeholder={t('Menüde ara…', 'Search menu…')}
            className="w-full h-9 pl-9 pr-12 rounded-lg text-[13px] bg-white dark:bg-[#161B26] border border-[#D0D5DD] dark:border-[#333741] text-[#101828] dark:text-[#F5F5F6] placeholder-[#667085] shadow-[0_1px_2px_rgba(16,24,40,0.05)] focus:outline-none focus:border-[#9E77ED]"
          />
          <span className="hidden sm:inline-flex items-center px-1.5 py-0.5 text-[10px] font-medium text-[#667085] dark:text-[#94969C] bg-[#F9FAFB] dark:bg-[#1F242F] border border-[#EAECF0] dark:border-[#333741] rounded absolute right-2 top-1/2 -translate-y-1/2 pointer-events-none">
            ⌘K
          </span>
        </div>
      </div>


      <nav className="flex-1 overflow-y-auto px-3 py-2 space-y-5">
        {isReadOnly && (
          <div className="mx-1 px-3 py-2 rounded-lg border border-[#FEDF89] bg-[#FFFAEB] dark:border-[#93370D]/60 dark:bg-[#4E1D09]/40 text-[#B54708] dark:text-[#FEC84B] text-[12px] flex items-center gap-2 font-medium">
            <Eye className="w-3.5 h-3.5 shrink-0" />
            <span>
              {isExecutive
                ? t('Üst Yönetim: Salt Okunur')
                : role === 'QA'
                ? t('QA Modu: Salt Okunur')
                : t('Bu Ekran: Salt Okunur')}
            </span>
          </div>
        )}

        {sections.map((section) => (
          <div key={section.title}>
            <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#667085] dark:text-[#85888E]">
              {t(section.title)}
            </p>
            <div className="space-y-0.5">
              {section.items.map(({ to, menuKey, label, icon: Icon, end, badgeKey }) => {
                const badge = badgeKey ? badges[badgeKey] : 0;
                const screenLevel = menuKey ? getScreenAccess?.(menuKey) : 'WRITE';
                const isScreenRo = screenLevel === 'READ';
                return (
                  <NavLink
                    key={to}
                    to={to}
                    end={end}
                    className={({ isActive }) =>
                      `group w-full flex items-center justify-between px-3 py-2 rounded-lg text-[13.5px] transition-colors ${
                        isActive
                          ? 'bg-[#F9F5FF] dark:bg-[#1F242F] text-[#6941C6] dark:text-[#F5F5F6] font-semibold'
                          : 'text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB] dark:hover:bg-[#161B26] hover:text-[#101828] dark:hover:text-white font-medium'
                      }`
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <span className="flex items-center gap-2.5 min-w-0">
                          <Icon
                            className={`w-[18px] h-[18px] shrink-0 transition-colors ${
                              isActive
                                ? 'text-[#7F56D9] dark:text-[#9E77ED]'
                                : 'text-[#667085] dark:text-[#85888E] group-hover:text-[#344054] dark:group-hover:text-[#CECFD2]'
                            }`}
                          />
                          <span className="truncate">{t(label)}</span>
                        </span>
                        <span className="flex items-center gap-1.5 shrink-0">
                          {isScreenRo && (
                            <Eye
                              className="w-3.5 h-3.5 text-[#98A2B3]"
                              title={t('Salt Okunur Ekran', 'Read-Only Screen')}
                            />
                          )}
                          {badge > 0 && (
                            <span className="inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full text-[11px] font-semibold bg-[#FEF3F2] text-[#B42318] border border-[#FECDCA] dark:bg-[#55160C] dark:text-[#FDA29B] dark:border-[#912018]">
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


      {user && (
        <div className="p-3 border-t border-[#EAECF0] dark:border-[#1F242F] shrink-0">
          <div className="flex items-center justify-between gap-2.5 p-2 rounded-xl bg-[#F9FAFB] dark:bg-[#161B26] border border-[#EAECF0] dark:border-[#1F242F]">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="relative w-9 h-9 rounded-full bg-[#F4EBFF] dark:bg-[#7F56D9]/25 border border-[#E9D7FE] dark:border-[#7F56D9]/40 flex items-center justify-center text-xs font-semibold text-[#6941C6] dark:text-[#D6BBFB] shrink-0">
                {getInitials(user.full_name || user.username)}
                <span className="w-2.5 h-2.5 rounded-full bg-[#17B26A] ring-2 ring-white dark:ring-[#161B26] absolute bottom-0 right-0" />
              </div>
              <div className="min-w-0 leading-tight">
                <p className="text-[13px] font-semibold text-[#101828] dark:text-[#F5F5F6] truncate">
                  {user.full_name}
                </p>
                <p className="text-[11px] text-[#475467] dark:text-[#94969C] truncate">
                  {displayedRole}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={logout}
              title={t('Güvenli çıkış yap', 'Sign out securely')}
              className="p-2 rounded-lg text-[#667085] hover:text-[#101828] hover:bg-white dark:text-[#94969C] dark:hover:text-white dark:hover:bg-[#1F242F] transition shrink-0"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="min-h-screen flex bg-[#F9FAFB] dark:bg-[#0C111D] text-[#101828] dark:text-[#F5F5F6] font-sans">

      <aside className="hidden lg:block w-[276px] shrink-0 border-r border-[#EAECF0] dark:border-[#1F242F] sticky top-0 h-screen">
        {SidebarContent}
      </aside>


      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-[#0C111D]/60 backdrop-blur-xs" onClick={() => setMobileOpen(false)} />
          <div className="relative w-[280px] max-w-[85vw] h-full shadow-2xl z-10">{SidebarContent}</div>
        </div>
      )}


      <div className="flex-1 min-w-0 flex flex-col">

        <header className="sticky top-0 z-30 h-16 px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4 bg-white/90 dark:bg-[#0C111D]/90 backdrop-blur-md border-b border-[#EAECF0] dark:border-[#1F242F]">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-2 rounded-lg border border-[#D0D5DD] dark:border-[#333741] text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB] dark:hover:bg-[#161B26]"
              aria-label="Menüyü aç"
            >
              <Menu className="w-4 h-4" />
            </button>


            <nav aria-label="Breadcrumb" className="hidden sm:flex items-center gap-2 text-[13px] min-w-0">
              <Home className="w-4 h-4 text-[#667085] dark:text-[#85888E] shrink-0" />
              <ChevronRight className="w-3.5 h-3.5 text-[#D0D5DD] dark:text-[#475467] shrink-0" />
              <span className="text-[#475467] dark:text-[#94969C] font-medium truncate">
                {activeNavMeta.section}
              </span>
              <ChevronRight className="w-3.5 h-3.5 text-[#D0D5DD] dark:text-[#475467] shrink-0" />
              <span className="px-2 py-0.5 rounded-md bg-[#F9F5FF] dark:bg-[#7F56D9]/15 text-[#6941C6] dark:text-[#D6BBFB] font-semibold truncate">
                {activeNavMeta.page}
              </span>
            </nav>
          </div>

          <div className="flex items-center gap-3">
            {isReadOnly && (
              <span className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium bg-[#FFFAEB] text-[#B54708] border border-[#FEDF89] dark:bg-[#4E1D09]/40 dark:text-[#FEC84B] dark:border-[#93370D]/60">
                <span className="w-1.5 h-1.5 rounded-full bg-[#F79009]" />
                {isExecutive ? t('İzleme Modu', 'View Only') : t('Salt Okunur', 'Read Only')}
              </span>
            )}

            {odooHomeUrl && (
              <a
                href={odooHomeUrl}
                data-testid="return-to-odoo-btn"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-indigo-200 dark:border-indigo-800 bg-indigo-50/80 dark:bg-indigo-950/50 hover:bg-indigo-100 dark:hover:bg-indigo-900/60 text-indigo-700 dark:text-indigo-300 shadow-[0_1px_2px_rgba(16,24,40,0.05)] text-xs font-semibold transition"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>{t("Odoo'ya Dön", 'Return to Odoo')}</span>
              </a>
            )}

            {user && <NotificationBell />}

            <ThemeLanguageControls variant="header" />

            {user && (
              <button
                type="button"
                onClick={logout}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F] text-[#344054] dark:text-[#CECFD2] shadow-[0_1px_2px_rgba(16,24,40,0.05)] text-xs font-semibold transition"
              >
                <LogOut className="w-3.5 h-3.5 text-[#667085] dark:text-[#94969C]" />
                <span className="hidden sm:inline">{t('Çıkış', 'Sign Out')}</span>
              </button>
            )}
          </div>
        </header>


        <main className="flex-1 px-4 sm:px-6 lg:px-8 py-7 w-full max-w-[1440px] mx-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
