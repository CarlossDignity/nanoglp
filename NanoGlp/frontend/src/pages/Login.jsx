import React, { useEffect, useState } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { Lock, User, Loader2, Eye, EyeOff, ArrowRight, ShieldCheck } from 'lucide-react';
import { useAuth } from '../state/AuthContext';
import { ThemeLanguageControls, usePreferences } from '../state/PreferencesContext';
import { extractError, getOdooSsoStatus } from '../services/api';

export default function Login() {
  const { isAuthenticated, isTechnician, login, defaultHomeRoute } = useAuth();
  const { theme, t, syncUserLanguagePreference } = usePreferences();
  const navigate = useNavigate();
  const location = useLocation();

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [ssoMeta, setSsoMeta] = useState({
    loading: true,
    auth_mode: 'standalone',
    auth_mode_valid: true,
    enabled: false,
    local_login_enabled: true,
    sso_start_url: '/nanoglp/sso/start',
    odoo_home_url: '/odoo',
  });

  useEffect(() => {
    let active = true;
    getOdooSsoStatus()
      .then((res) => {
        if (!active) return;
        const d = res?.data || {};
        setSsoMeta({
          loading: false,
          auth_mode: d.auth_mode || 'standalone',
          auth_mode_valid: d.auth_mode_valid !== false,
          enabled: Boolean(d.enabled),
          local_login_enabled: d.local_login_enabled !== false,
          sso_start_url: d.sso_start_url || '/nanoglp/sso/start',
          odoo_home_url: d.odoo_home_url || '/odoo',
        });
      })
      .catch(() => {
        if (!active) return;
        setSsoMeta((prev) => ({ ...prev, loading: false }));
      });
    return () => {
      active = false;
    };
  }, []);

  if (isAuthenticated) {
    const target = isTechnician ? '/my-tasks' : defaultHomeRoute || '/';
    return <Navigate to={target} replace />;
  }

  const baseUrl = import.meta.env.BASE_URL || '/';
  const logoSrc = theme === 'dark' ? `${baseUrl}nanolab-logo-dark.png` : `${baseUrl}nanolab-logo-light.png`;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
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
      <div className="fixed top-5 right-5 z-30">
        <ThemeLanguageControls variant="login" />
      </div>

      <div className="flex-1 flex items-center justify-center w-full">
        <div className="w-full max-w-[392px] bg-white dark:bg-[#161B26] rounded-2xl border border-[#EAECF0] dark:border-[#1F242F] shadow-[0_12px_32px_rgba(16,24,40,0.08)] dark:shadow-[0_24px_60px_rgba(0,0,0,0.6)] p-8">
          <div className="flex flex-col items-center text-center mb-7">
            <img
              src={logoSrc}
              alt="NanoLab"
              className="h-10 w-auto object-contain mb-5"
              draggable={false}
            />
            <h1 className="text-2xl font-semibold tracking-tight text-[#101828] dark:text-[#F5F5F6]">
              {ssoMeta.local_login_enabled
                ? t('Giriş Yap', 'Sign In')
                : t('Odoo ile Giriş', 'Sign In with Odoo')}
            </h1>
          </div>

          {ssoMeta.loading ? (
            <div className="py-6 flex flex-col items-center gap-2 text-xs text-[#667085]">
              <Loader2 className="w-5 h-5 animate-spin text-[#7F56D9]" />
              <span>{t('Kimlik doğrulama ayarları kontrol ediliyor…', 'Checking authentication policy…')}</span>
            </div>
          ) : !ssoMeta.local_login_enabled ? (
            <div className="space-y-4 text-center" data-testid="odoo-only-login-gate">
              <div className="p-3.5 rounded-xl bg-indigo-50/70 dark:bg-indigo-950/40 border border-indigo-200 dark:border-indigo-800 text-xs text-slate-700 dark:text-slate-300 space-y-1.5">
                <div className="inline-flex items-center gap-1.5 font-semibold text-indigo-700 dark:text-indigo-300">
                  <ShieldCheck className="w-4 h-4" />
                  <span>{t('Yalnızca Odoo Üzerinden Erişim', 'Odoo-Only Access Enabled')}</span>
                </div>
                <p>
                  {t(
                    'Bu ortamda bağımsız kullanıcı adı ve şifre girişi devre dışıdır. NanoGLP oturumunuzu Odoo hesabınızla başlatın.',
                    'Standalone username and password login is disabled in this environment. Launch NanoGLP from your Odoo account.'
                  )}
                </p>
              </div>
              {!ssoMeta.auth_mode_valid || !ssoMeta.enabled ? (
                <div
                  role="alert"
                  data-testid="odoo-sso-misconfigured-alert"
                  className="p-3 rounded-xl bg-[#FEF3F2] border border-[#FECDCA] text-xs text-[#B42318] font-medium"
                >
                  {t(
                    'Odoo SSO sunucu yapılandırması eksik veya geçersiz (fail-closed). Lütfen sistem yöneticisi ile iletişime geçin.',
                    'Odoo SSO server configuration is incomplete or invalid (fail-closed). Please contact your system administrator.'
                  )}
                </div>
              ) : (
                <a
                  href={ssoMeta.sso_start_url}
                  data-testid="odoo-sso-login-link"
                  className="w-full flex items-center justify-center gap-2 bg-[#7F56D9] hover:bg-[#6941C6] text-white text-sm font-semibold rounded-lg py-2.5 shadow-[0_1px_2px_rgba(16,24,40,0.05)] transition"
                >
                  <span>{t('Odoo ile Giriş Yap', 'Continue with Odoo')}</span>
                  <ArrowRight className="w-4 h-4" />
                </a>
              )}
              <a
                href={ssoMeta.odoo_home_url}
                className="block text-xs font-medium text-[#667085] hover:text-[#101828] dark:text-[#94969C] dark:hover:text-white"
              >
                {t("Odoo'ya Dön", 'Return to Odoo')}
              </a>
            </div>
          ) : (
            <>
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

              {ssoMeta.enabled && (
                <div className="mt-4 pt-4 border-t border-[#EAECF0] dark:border-[#1F242F]">
                  <a
                    href={ssoMeta.sso_start_url}
                    className="w-full flex items-center justify-center gap-2 border border-indigo-200 dark:border-indigo-800 bg-indigo-50/70 dark:bg-indigo-950/40 hover:bg-indigo-100 text-indigo-700 dark:text-indigo-300 text-xs font-semibold rounded-lg py-2.5 transition"
                  >
                    <ShieldCheck className="w-4 h-4" />
                    <span>{t('Odoo SSO ile Giriş Yap', 'Sign In with Odoo SSO')}</span>
                  </a>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      <footer className="pt-6 pb-2 text-center text-xs text-[#667085] dark:text-[#94969C]">
        2026 All Right Reserved NanoLab | YKA
      </footer>
    </div>
  );
}
