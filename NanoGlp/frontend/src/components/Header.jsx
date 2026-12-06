import React, { useEffect } from 'react';
import { LogOut, Eye, Layers, Sparkles } from 'lucide-react';
import { useAuth } from '../state/AuthContext';
import { ThemeLanguageControls, usePreferences } from '../state/PreferencesContext';
import { ROLE_LABEL } from '../utils/format';

export default function Header() {
  const { user, isReadOnly, isExecutive, roleLabel, logout } = useAuth();
  const { theme, t, setDesign, syncUserLanguagePreference } = usePreferences();

  useEffect(() => {
    if (user?.username) {
      syncUserLanguagePreference(user.username);
    }
  }, [user?.username, syncUserLanguagePreference]);

  const displayedRole = t(roleLabel || ROLE_LABEL[user?.role] || user?.role || '');
  const baseUrl = import.meta.env.BASE_URL || '/';
  const logoSrc = theme === 'dark' ? `${baseUrl}nanolab-logo-dark.png` : `${baseUrl}nanolab-logo-light.png`;

  return (
    <header className="sticky top-0 z-30 h-14 px-6 flex items-center justify-between bg-white/80 dark:bg-[#1C1C1E]/80 backdrop-blur-2xl saturate-150 border-b border-black/[0.08] dark:border-white/[0.10] text-[#1D1D1F] dark:text-[#F5F5F7] transition-colors">
      <div className="flex items-center gap-2.5">
        <img
          src={logoSrc}
          alt="NanoLab Laboratuvarlar Grubu"
          className="h-8 w-auto object-contain select-none"
          draggable={false}
        />
        <div className="flex items-center gap-1.5 ml-1">
          <button
            type="button"
            onClick={() => setDesign('design2')}
            title={t('Untitled UI tabanlı Tasarım 2 görünümüne geç', 'Switch to Design 2 (Untitled UI)')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[12px] font-semibold bg-[#7F56D9]/10 hover:bg-[#7F56D9]/15 text-[#6941C6] dark:bg-[#7F56D9]/20 dark:hover:bg-[#7F56D9]/30 dark:text-[#D6BBFB] border border-[#7F56D9]/25 transition shadow-2xs whitespace-nowrap shrink-0"
          >
            <Layers className="w-3.5 h-3.5" />
            <span>{t('Tasarım 2', 'Design 2')}</span>
          </button>
          <button
            type="button"
            onClick={() => setDesign('design3')}
            title={t('Yeni UX/UI Revizyonu (Tasarım 3 — Apple & Untitled UI) görünümüne geç', 'Switch to Design 3 (UX/UI Revision — Apple & Untitled UI)')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[12px] font-semibold bg-[#007AFF]/10 hover:bg-[#007AFF]/15 text-[#007AFF] dark:bg-[#0A84FF]/20 dark:hover:bg-[#0A84FF]/30 dark:text-[#64D2FF] border border-[#007AFF]/25 transition shadow-2xs whitespace-nowrap shrink-0"
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>{t('Tasarım 3', 'Design 3')}</span>
          </button>
        </div>
      </div>

      <div className="flex items-center gap-3 text-xs">
        <ThemeLanguageControls variant="header" />

        {user && (
          <div className="flex items-center gap-2.5 pl-3 border-l border-black/[0.08] dark:border-white/[0.10]">
            {isReadOnly && (
              <span className="hidden md:inline-flex items-center gap-1.5 text-[11px] font-semibold px-2.5 py-1 rounded-full bg-[#FF9500]/15 text-[#C93400] dark:bg-[#FF9F0A]/20 dark:text-[#FFD60A] border border-[#FF9500]/25">
                <Eye className="w-3 h-3" />
                {isExecutive ? t('İzleme Modu', 'View Only') : t('Salt Okunur', 'Read Only')}
              </span>
            )}
            <div className="flex items-center gap-2 px-3 py-1 rounded-full bg-black/[0.04] dark:bg-white/[0.07] border border-black/[0.05] dark:border-white/[0.08]">
              <span className="font-semibold text-[12px] text-[#1D1D1F] dark:text-[#F5F5F7]">
                {user.full_name}
              </span>
              <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-white/90 dark:bg-[#2C2C2E] text-[#6E6E73] dark:text-[#D1D1D6] shadow-2xs">
                {displayedRole}
              </span>
            </div>
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full border border-black/[0.09] dark:border-white/[0.12] bg-white/90 dark:bg-[#2C2C2E] hover:bg-black/[0.04] dark:hover:bg-[#3A3A3C] text-[#1D1D1F] dark:text-[#F5F5F7] transition text-[11px] font-semibold shadow-2xs"
              title={t('Güvenli çıkış yap', 'Sign out securely')}
            >
              <LogOut className="w-3.5 h-3.5 text-[#6E6E73] dark:text-[#98989D]" />
              <span>{t('Çıkış', 'Sign Out')}</span>
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
