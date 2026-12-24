import React, { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { RefreshCw, Sparkles } from 'lucide-react';
import { appVersionStore } from '../services/appVersion';
import { usePreferences } from '../state/PreferencesContext';

export default function AppVersionBanner({ store = appVersionStore }) {
  const location = useLocation();
  const { t } = usePreferences();
  const [versionState, setVersionState] = useState(() => store.getState());
  const detectedPathRef = useRef(null);

  useEffect(() => {
    setVersionState(store.getState());
    const unsub = store.subscribe(setVersionState);
    const stopPolling = store.startVersionPolling();
    return () => {
      unsub();
      stopPolling();
    };
  }, [store]);

  useEffect(() => {
    if (!versionState.updateAvailable) {
      detectedPathRef.current = null;
      return;
    }
    const currentPath = location?.pathname || '/';
    if (detectedPathRef.current === null) {
      detectedPathRef.current = currentPath;
      return;
    }
    if (currentPath !== detectedPathRef.current) {
      const targetPath = `${currentPath}${location?.search || ''}${location?.hash || ''}`;
      store.triggerCleanReload({ manual: false, targetPath });
    }
  }, [versionState.updateAvailable, versionState.latestBuildId, location?.pathname, location?.search, location?.hash, store]);

  if (!versionState.updateAvailable) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid="app-version-update-banner"
      className="fixed bottom-4 left-1/2 -translate-x-1/2 z-[70] w-[min(92vw,760px)] rounded-xl bg-[#42307D] dark:bg-[#53389E] text-white border border-[#7F56D9] shadow-2xl"
    >
      <div className="px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="flex items-center gap-2 font-medium">
          <Sparkles className="w-4 h-4 text-[#D6BBFB] shrink-0" />
          <span>
            {t(
              'Yeni sürüm yüklendi. Güncel arayüze geçmek için sayfayı yenileyin (başka bir menüye geçtiğinizde otomatik yenilenir).',
              'A new version has been deployed. Reload now to get the latest updates (or navigate to another page to reload automatically).'
            )}
          </span>
        </div>
        <button
          type="button"
          data-testid="app-version-reload-btn"
          onClick={() => store.triggerCleanReload({ manual: true })}
          className="inline-flex items-center gap-1.5 rounded-md bg-white text-[#42307D] hover:bg-[#F4EBFF] font-semibold px-3 py-1 text-xs shadow-xs transition shrink-0"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>{t('Şimdi Yenile', 'Reload Now')}</span>
        </button>
      </div>
    </div>
  );
}
