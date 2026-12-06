import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { AlertCircle, ArrowLeft, Loader2, ShieldCheck } from 'lucide-react';
import { exchangeOdooSsoCode, extractError, getOdooSsoStatus } from '../services/api';
import { getDefaultRouteForRole, useAuth } from '../state/AuthContext';
import { usePreferences } from '../state/PreferencesContext';

export default function SsoCallback() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { loginWithSession } = useAuth();
  const { theme, t, syncUserLanguagePreference } = usePreferences();

  const [status, setStatus] = useState('verifying');
  const [errorMsg, setErrorMsg] = useState(null);
  const [ssoMeta, setSsoMeta] = useState({
    local_login_enabled: false,
    odoo_home_url: '/odoo',
  });
  const exchangedRef = useRef(false);

  useEffect(() => {
    getOdooSsoStatus()
      .then((res) => {
        const d = res?.data || {};
        setSsoMeta({
          local_login_enabled: Boolean(d.local_login_enabled),
          odoo_home_url: d.odoo_home_url || '/odoo',
        });
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (exchangedRef.current) return;
    exchangedRef.current = true;

    const code = (searchParams.get('code') || '').trim();
    const state = (searchParams.get('state') || '').trim();
    const baseUrl = import.meta.env.BASE_URL || '/';
    try {
      window.history.replaceState({}, document.title, `${baseUrl}sso/odoo/callback`);
    } catch {
      // Ignore history restriction in non-standard environments
    }

    if (!code || !state) {
      setStatus('error');
      setErrorMsg(t('Geçersiz veya eksik Odoo SSO doğrulama kodu/state parametresi.', 'Missing or invalid Odoo SSO authorization code or state.'));
      return;
    }

    let cancelled = false;
    (async () => {
      try {
        const res = await exchangeOdooSsoCode(code, state);
        if (cancelled) return;
        const { access_token: accessToken, user: loggedUser } = res.data || {};
        if (!accessToken || !loggedUser) {
          throw new Error('Eksik oturum yanıtı.');
        }
        loginWithSession(accessToken, loggedUser);
        if (loggedUser?.username) {
          syncUserLanguagePreference(loggedUser.username);
        }
        const allowedMenus = Array.isArray(loggedUser.allowed_menus) ? loggedUser.allowed_menus : [];
        const dest =
          allowedMenus.length === 1 && allowedMenus[0] === 'my_tasks'
            ? '/my-tasks'
            : getDefaultRouteForRole(loggedUser.role, allowedMenus);
        navigate(dest || '/', { replace: true });
      } catch (err) {
        if (cancelled) return;
        setStatus('error');
        setErrorMsg(
          extractError(
            err,
            t(
              'Odoo SSO oturumu doğrulanamadı. Hesabınızın eşleştirilmiş ve aktif olduğundan emin olun.',
              'Odoo SSO login could not be verified. Please ensure your account is mapped and active.'
            )
          )
        );
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [loginWithSession, navigate, searchParams, syncUserLanguagePreference, t]);

  const baseUrl = import.meta.env.BASE_URL || '/';
  const logoSrc = theme === 'dark' ? `${baseUrl}nanolab-logo-dark.png` : `${baseUrl}nanolab-logo-light.png`;

  return (
    <div className="min-h-screen bg-[#F9FAFB] dark:bg-[#0C111D] flex flex-col justify-center items-center p-4 text-[#101828] dark:text-[#F5F5F6]">
      <div className="w-full max-w-[440px] bg-white dark:bg-[#161B26] rounded-2xl border border-[#EAECF0] dark:border-[#1F242F] shadow-lg p-8 text-center">
        <img
          src={logoSrc}
          alt="NanoLab"
          className="h-10 w-auto object-contain mx-auto mb-6"
          draggable={false}
        />

        {status === 'verifying' ? (
          <div className="space-y-3">
            <div className="inline-flex items-center justify-center w-12 h-12 rounded-full bg-blue-50 text-blue-600">
              <Loader2 className="w-6 h-6 animate-spin" />
            </div>
            <h1 className="text-lg font-semibold">
              {t('Odoo SSO Doğrulanıyor…', 'Verifying Odoo SSO…')}
            </h1>
            <p className="text-xs text-[#667085] dark:text-[#94969C]">
              {t(
                'Kimliğiniz Odoo üzerinden güvenli sunucu kanalıyla doğrulanıyor ve NanoGLP yetkileriniz yükleniyor.',
                'Verifying your identity with Odoo over the trusted backchannel and loading your NanoGLP permissions.'
              )}
            </p>
            <div className="inline-flex items-center gap-1.5 text-[11px] text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-full px-3 py-1">
              <ShieldCheck className="w-3.5 h-3.5" />
              <span>{t('Tek kullanımlık kod doğrulaması', 'Single-use code verification')}</span>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            <div className="inline-flex items-center justify-center w-12 h-12 rounded-full bg-red-50 text-red-600">
              <AlertCircle className="w-6 h-6" />
            </div>
            <h1 className="text-lg font-semibold text-[#B42318]">
              {t('Odoo SSO Girişi Reddedildi', 'Odoo SSO Login Denied')}
            </h1>
            <div
              role="alert"
              className="p-3 rounded-lg bg-[#FEF3F2] border border-[#FECDCA] text-xs text-[#B42318] font-medium"
            >
              {errorMsg}
            </div>
            <a
              href={ssoMeta.odoo_home_url}
              className="inline-flex items-center justify-center gap-2 w-full bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold rounded-lg py-2.5 px-4 transition"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>{t("Odoo'ya Dön", 'Return to Odoo')}</span>
            </a>
            {ssoMeta.local_login_enabled && (
              <Link
                to="/login"
                className="inline-flex items-center justify-center gap-2 w-full border border-slate-300 text-slate-700 hover:bg-slate-50 text-xs font-semibold rounded-lg py-2 px-4 transition"
              >
                <span>{t('Geliştirme / Test Girişine Dön', 'Return to Dev/Test Login')}</span>
              </Link>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
