import React, { useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { Lock, User, Loader2, Eye, EyeOff, ArrowRight, Clock } from 'lucide-react';
import { useAuth } from '../state/AuthContext';
import { ThemeLanguageControls, usePreferences } from '../state/PreferencesContext';
import { extractError } from '../services/api';
import { clearIdleNotice, DEFAULT_IDLE_NOTICE, readIdleNotice } from '../services/sessionIdle';

export default function Login() {
  const { isAuthenticated, isTechnician, login, defaultHomeRoute, idleNotice: ctxIdleNotice, dismissIdleNotice } = useAuth();
  const { theme, lang, t, syncUserLanguagePreference } = usePreferences();
  const navigate = useNavigate();
  const location = useLocation();

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [localIdleNotice, setLocalIdleNotice] = useState(() => readIdleNotice());

  const activeIdleNotice = ctxIdleNotice ?? localIdleNotice;

  if (isAuthenticated) {
    const target = isTechnician ? '/my-tasks' : defaultHomeRoute || '/';
    return <Navigate to={target} replace />;
  }

  const logoSrc = theme === 'dark' ? '/nanolab-logo-dark.png' : '/nanolab-logo-light.png';
  const renderedIdleNotice = activeIdleNotice
    ? (lang === 'en' && activeIdleNotice === DEFAULT_IDLE_NOTICE
      ? 'Your session was closed after 2 hours of inactivity for security. Please sign in again.'
      : activeIdleNotice)
    : null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    if (typeof dismissIdleNotice === 'function') dismissIdleNotice();
    clearIdleNotice();
    setLocalIdleNotice(null);
    try {
      const loggedUser = await login(username.trim(), password);
      if (loggedUser?.username) {
        syncUserLanguagePreference(loggedUser.username);
      }
      if (loggedUser.allowed_menus?.length === 1 && loggedUser.allowed_menus[0] === 'my_tasks') {
        navigate('/my-tasks', { replace: true });
      } else {
        const fromPath = location.state?.from?.pathname;
        const safeDest =
          fromPath && fromPath !== '/login' && fromPath !== '/my-tasks' ? fromPath : '/';
        navigate(safeDest, { replace: true });
      }
    } catch (err) {
      setError(
        extractError(
          err,
          t('Kullanıcı adı veya şifre hatalı.', 'Invalid username or password.')
        )
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="min-h-screen bg-[#F9FAFB] dark:bg-[#0C111D] flex flex-col justify-between items-center p-4 text-[#101828] dark:text-[#F5F5F6] relative overflow-hidden select-none"
      style={{
        backgroundImage:
          theme === 'dark'
            ? 'radial-gradient(rgba(158, 119, 237, 0.14) 1px, transparent 1px)'
            : 'radial-gradient(#D0D5DD 1px, transparent 1px)',
        backgroundSize: '24px 24px',
      }}
    >
      <div className="absolute top-5 right-5 z-30">
        <ThemeLanguageControls variant="login" />
      </div>

      <div className="flex-1 flex flex-col items-center justify-center w-full">
        <div className="w-full max-w-[392px] bg-white dark:bg-[#161B26] rounded-2xl border border-[#EAECF0] dark:border-[#1F242F] shadow-[0_12px_32px_rgba(16,24,40,0.08)] dark:shadow-[0_24px_60px_rgba(0,0,0,0.6)] p-8">
        <div className="flex flex-col items-center text-center mb-7">
          <img
            src={logoSrc}
            alt="NanoLab"
            className="h-10 w-auto object-contain mb-5"
            draggable={false}
          />
          <h1 className="text-2xl font-semibold tracking-tight text-[#101828] dark:text-[#F5F5F6]">
            {t('Giriş Yap', 'Sign In')}
          </h1>
        </div>

        {renderedIdleNotice && !error && (
          <div
            role="status"
            data-testid="login-idle-notice"
            className="mb-4 px-3.5 py-2.5 rounded-lg bg-[#FFFAEB] dark:bg-[#4E1D09]/40 border border-[#FEDF89] dark:border-[#93370D] text-xs text-[#B54708] dark:text-[#FEC84B] font-medium flex items-start gap-2"
          >
            <Clock className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{renderedIdleNotice}</span>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mb-4 px-3.5 py-2.5 rounded-lg bg-[#FEF3F2] border border-[#FECDCA] text-xs text-[#B42318] font-medium text-center"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="login-username" className="block text-xs font-medium text-[#344054] dark:text-[#CECFD2] mb-1.5">
              {t('Kullanıcı Adı', 'Username')}
            </label>
            <div className="relative">
              <User className="w-4 h-4 text-[#667085] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                id="login-username"
                type="text"
                required
                autoFocus
                autoComplete="username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder={t('Kullanıcı adınız', 'Enter your username')}
                className="w-full border border-[#D0D5DD] dark:border-[#333741] rounded-lg pl-9 pr-3 py-2.5 text-sm bg-white dark:bg-[#161B26] text-[#101828] dark:text-[#F5F5F6] focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="login-password" className="block text-xs font-medium text-[#344054] dark:text-[#CECFD2] mb-1.5">
              {t('Şifre', 'Password')}
            </label>
            <div className="relative">
              <Lock className="w-4 h-4 text-[#667085] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                id="login-password"
                type={showPassword ? 'text' : 'password'}
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full border border-[#D0D5DD] dark:border-[#333741] rounded-lg pl-9 pr-10 py-2.5 text-sm bg-white dark:bg-[#161B26] text-[#101828] dark:text-[#F5F5F6] focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#667085] hover:text-[#101828] dark:hover:text-white p-1"
                aria-label={t('Şifreyi Göster/Gizle', 'Show/Hide Password')}
              >
                {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
              </button>
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting || !username.trim() || !password}
            className="w-full mt-2 flex items-center justify-center gap-2 bg-[#7F56D9] hover:bg-[#6941C6] disabled:opacity-40 text-white text-sm font-semibold rounded-lg py-2.5 shadow-[0_1px_2px_rgba(16,24,40,0.05)] transition"
          >
            {submitting ? (
              <Loader2 className="w-4 h-4 animate-spin" />
            ) : (
              <>
                <span>{t('Giriş Yap', 'Sign In')}</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </form>
        </div>

        <blockquote className="mt-6 max-w-[392px] px-3 text-center">
          <p className="text-[13px] italic leading-relaxed text-[#667085] dark:text-[#94969C]">
            {t(
              '“Kalite asla tesadüf değildir; her zaman akıllıca bir çabanın sonucudur.”',
              '“Quality is never an accident; it is always the result of intelligent effort.”'
            )}
          </p>
          <footer className="mt-1.5 text-xs font-medium text-[#98A2B3] dark:text-[#85888E]">
            — John Ruskin
          </footer>
        </blockquote>
      </div>

      <footer className="pt-6 pb-2 text-center text-xs text-[#667085] dark:text-[#94969C]">
        2026 All Right Reserved NanoLab | YKA
      </footer>
    </div>
  );
}
