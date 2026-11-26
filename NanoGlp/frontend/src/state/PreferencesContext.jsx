import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { Moon, Sun } from 'lucide-react';
import { translateText, formatStatusBadge, setActiveLang } from '../i18n/translations';

const THEME_STORAGE_KEY = 'nanolab_theme';
const LANG_STORAGE_KEY = 'nanolab_lang';
const LANG_MANUAL_KEY = 'nanolab_lang_manual';
const USER_STORAGE_KEY = 'nanolab_glp_user';

const PreferencesContext = createContext(null);

function applyHtmlTheme(theme) {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  const isDark = theme === 'dark';
  root.setAttribute('data-design', 'untitledui');
  if (isDark) {
    root.classList.add('dark');
    root.setAttribute('data-theme', 'dark');
    root.style.colorScheme = 'dark';
    root.style.backgroundColor = '#0C111D';
    root.style.color = '#F5F5F6';
    if (document.body) {
      document.body.classList.add('dark');
      document.body.style.colorScheme = 'dark';
      document.body.style.backgroundColor = '#0C111D';
      document.body.style.color = '#F5F5F6';
    }
  } else {
    root.classList.remove('dark');
    root.setAttribute('data-theme', 'light');
    root.style.colorScheme = 'light';
    root.style.backgroundColor = '#F9FAFB';
    root.style.color = '#101828';
    if (document.body) {
      document.body.classList.remove('dark');
      document.body.style.colorScheme = 'light';
      document.body.style.backgroundColor = '#F9FAFB';
      document.body.style.color = '#101828';
    }
  }
}

function applyHtmlLang(lang) {
  const normalized = lang === 'en' ? 'en' : 'tr';
  setActiveLang(normalized);
  if (typeof document === 'undefined') return;
  document.documentElement.lang = normalized;
  document.documentElement.setAttribute('lang', normalized);
}

function detectInitialTheme() {
  try {
    const saved = localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === 'dark' || saved === 'light') {
      applyHtmlTheme(saved);
      return saved;
    }
  } catch {

  }
  applyHtmlTheme('light');
  return 'light';
}

function detectInitialLang() {
  try {
    const manual = localStorage.getItem(LANG_MANUAL_KEY);
    const saved = localStorage.getItem(LANG_STORAGE_KEY);
    const rawUser = localStorage.getItem(USER_STORAGE_KEY);
    if (rawUser && !manual) {
      const parsed = JSON.parse(rawUser);
      if (parsed?.username && String(parsed.username).toLowerCase().includes('anoop')) {
        applyHtmlLang('en');
        return 'en';
      }
    }
    if (saved === 'en' || saved === 'tr') {
      applyHtmlLang(saved);
      return saved;
    }
  } catch {

  }
  applyHtmlLang('tr');
  return 'tr';
}

export function PreferencesProvider({ children }) {
  const [theme, setThemeState] = useState(detectInitialTheme);
  const [lang, setLangState] = useState(detectInitialLang);

  useEffect(() => {
    applyHtmlTheme(theme);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {

    }
  }, [theme]);

  useEffect(() => {
    applyHtmlLang(lang);
    try {
      localStorage.setItem(LANG_STORAGE_KEY, lang);
    } catch {

    }
  }, [lang]);

  const syncUserLanguagePreference = useCallback((username) => {
    try {
      const manual = localStorage.getItem(LANG_MANUAL_KEY);
      if (!manual && username && String(username).toLowerCase().includes('anoop')) {
        applyHtmlLang('en');
        localStorage.setItem(LANG_STORAGE_KEY, 'en');
        setLangState('en');
      }
    } catch {

    }
  }, []);

  useEffect(() => {
    try {
      const rawUser = localStorage.getItem(USER_STORAGE_KEY);
      if (rawUser) {
        const parsed = JSON.parse(rawUser);
        if (parsed?.username) syncUserLanguagePreference(parsed.username);
      }
    } catch {

    }
  }, [syncUserLanguagePreference]);

  const setTheme = useCallback((next) => {
    const normalized = next === 'dark' ? 'dark' : 'light';
    applyHtmlTheme(normalized);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, normalized);
    } catch {

    }
    setThemeState(normalized);
  }, []);

  const toggleTheme = useCallback(() => {
    setThemeState((prev) => {
      const next = prev === 'dark' ? 'light' : 'dark';
      applyHtmlTheme(next);
      try {
        localStorage.setItem(THEME_STORAGE_KEY, next);
      } catch {

      }
      return next;
    });
  }, []);

  const setLang = useCallback((next) => {
    const normalized = next === 'en' ? 'en' : 'tr';
    applyHtmlLang(normalized);
    try {
      localStorage.setItem(LANG_MANUAL_KEY, '1');
      localStorage.setItem(LANG_STORAGE_KEY, normalized);
    } catch {

    }
    setLangState(normalized);
  }, []);

  const toggleLang = useCallback(() => {
    setLang(lang === 'tr' ? 'en' : 'tr');
  }, [lang, setLang]);

  const t = useCallback(
    (trText, enFallback) => {
      if (trText === null || trText === undefined) return '';
      if (lang === 'en') {
        if (enFallback !== undefined) return enFallback;
        return translateText(String(trText), 'en');
      }
      return String(trText);
    },
    [lang]
  );

  const tr = t;

  const value = useMemo(
    () => ({
      theme,
      isDark: theme === 'dark',
      setTheme,
      toggleTheme,
      lang,
      isEnglish: lang === 'en',
      setLang,
      toggleLang,
      t,
      tr,
      translateText: (str) => translateText(str, lang),
      formatStatusBadge: (code) => formatStatusBadge(code, lang),
      syncUserLanguagePreference,
    }),
    [theme, setTheme, toggleTheme, lang, setLang, toggleLang, t, tr, syncUserLanguagePreference]
  );

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>;
}

export function usePreferences() {
  const ctx = useContext(PreferencesContext);
  if (!ctx) {
    return {
      theme: 'light',
      isDark: false,
      setTheme: () => {},
      toggleTheme: () => {},
      lang: 'tr',
      isEnglish: false,
      setLang: () => {},
      toggleLang: () => {},
      t: (s) => s,
      tr: (s) => s,
      translateText: (s) => s,
      formatStatusBadge: (s) => formatStatusBadge(s, 'tr'),
      syncUserLanguagePreference: () => {},
    };
  }
  return ctx;
}


export function ThemeLanguageControls({ variant = 'header' }) {
  const { theme, setTheme, lang, setLang } = usePreferences();
  const isLogin = variant === 'login';
  const isDark = theme === 'dark';

  return (
    <div
      data-no-i18n="true"
      className={`inline-flex items-center gap-2.5 ${isLogin ? 'text-xs' : 'text-xs'}`}
    >

      <div
        role="group"
        aria-label="Language switcher"
        className="inline-flex items-center rounded-lg border border-[#D0D5DD] dark:border-[#333741] bg-[#F9FAFB] dark:bg-[#161B26] p-0.5 text-[11px] shadow-[0_1px_2px_rgba(16,24,40,0.05)]"
      >
        <button
          type="button"
          onClick={() => setLang('tr')}
          className={`px-2.5 py-0.5 rounded-md font-semibold transition-all duration-200 ${
            lang === 'tr'
              ? 'bg-white dark:bg-[#7F56D9] text-[#101828] dark:text-white shadow-xs'
              : 'text-[#667085] dark:text-[#94969C] hover:text-[#101828] dark:hover:text-white'
          }`}
          title="Türkçe"
        >
          TR
        </button>
        <button
          type="button"
          onClick={() => setLang('en')}
          className={`px-2.5 py-0.5 rounded-md font-semibold transition-all duration-200 ${
            lang === 'en'
              ? 'bg-white dark:bg-[#7F56D9] text-[#101828] dark:text-white shadow-xs'
              : 'text-[#667085] dark:text-[#94969C] hover:text-[#101828] dark:hover:text-white'
          }`}
          title="English"
        >
          EN
        </button>
      </div>


      <button
        type="button"
        role="switch"
        aria-checked={isDark}
        aria-label={lang === 'en' ? 'Toggle light and dark theme' : 'Açık ve koyu tema geçişi'}
        onClick={() => setTheme(isDark ? 'light' : 'dark')}
        title={isDark ? (lang === 'en' ? 'Switch to Light Mode' : 'Açık Moda Geç') : (lang === 'en' ? 'Switch to Dark Mode' : 'Koyu Moda Geç')}
        className="group relative inline-flex items-center h-7 w-[68px] rounded-full p-0.5 transition-colors duration-300 border border-[#D0D5DD] dark:border-[#333741] bg-[#F2F4F7] dark:bg-[#1F242F] shadow-inner focus:outline-none focus-visible:ring-2 focus-visible:ring-[#7F56D9]"
      >
        <span className="sr-only">{isDark ? 'Koyu' : 'Açık'}</span>
        <span className="w-full flex items-center justify-between px-1.5 text-[10px] font-semibold select-none pointer-events-none">
          <Sun className={`w-3.5 h-3.5 transition-opacity duration-200 ${isDark ? 'text-[#94969C] opacity-60' : 'text-amber-500 opacity-0'}`} />
          <Moon className={`w-3.5 h-3.5 transition-opacity duration-200 ${isDark ? 'text-[#D6BBFB] opacity-0' : 'text-[#667085] opacity-70'}`} />
        </span>
        <span
          className={`absolute top-0.5 left-0.5 h-6 w-8 rounded-full bg-white dark:bg-[#7F56D9] shadow-md flex items-center justify-center transform transition-transform duration-300 ease-out ${
            isDark ? 'translate-x-[30px]' : 'translate-x-0'
          }`}
        >
          {isDark ? (
            <Moon className="w-3.5 h-3.5 text-white" />
          ) : (
            <Sun className="w-3.5 h-3.5 text-amber-500" />
          )}
        </span>
      </button>
    </div>
  );
}
