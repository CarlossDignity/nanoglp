import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Bell, CheckCheck, RefreshCw, AlertTriangle, FileWarning, Mail, Clock } from 'lucide-react';
import {
  getMyNotifications,
  markNotificationRead,
  markAllNotificationsRead,
} from '../services/api';

export default function NotificationBell() {
  const location = useLocation();
  const navigate = useNavigate();
  const [data, setData] = useState({ is_recipient: false, unread_count: 0, active_count: 0, items: [] });
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const containerRef = useRef(null);

  const loadNotifications = useCallback(async () => {
    setLoading(true);
    try {
      const res = await getMyNotifications();
      if (res?.data) setData(res.data);
    } catch {
      /* sessiz gec */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadNotifications();
    const timer = setInterval(loadNotifications, 60000);
    return () => clearInterval(timer);
  }, [loadNotifications, location.pathname]);

  useEffect(() => {
    const onDocClick = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onDocClick);
    return () => document.removeEventListener('mousedown', onDocClick);
  }, []);

  if (!data.is_recipient) return null;

  const handleOpenItem = async (item) => {
    if (!item.is_read) {
      try {
        await markNotificationRead(item.id);
        setData((prev) => ({
          ...prev,
          unread_count: Math.max(0, prev.unread_count - 1),
          items: prev.items.map((it) => (it.id === item.id ? { ...it, is_read: true } : it)),
        }));
      } catch {
        /* sessiz gec */
      }
    }
    setOpen(false);
    navigate('/studies');
  };

  const handleMarkAllRead = async () => {
    try {
      await markAllNotificationsRead();
      setData((prev) => ({
        ...prev,
        unread_count: 0,
        items: prev.items.map((it) => ({ ...it, is_read: true })),
      }));
    } catch {
      /* sessiz gec */
    }
  };

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        data-testid="in-app-notifications-bell"
        onClick={() => {
          setOpen((v) => !v);
          if (!open) loadNotifications();
        }}
        className={`relative inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs font-semibold transition shadow-[0_1px_2px_rgba(16,24,40,0.05)] ${
          data.unread_count > 0
            ? 'border-[#FECDCA] bg-[#FEF3F2] text-[#B42318] hover:bg-[#FEE4E2] dark:border-[#912018] dark:bg-[#55160C]/60 dark:text-[#FDA29B]'
            : 'border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]'
        }`}
        title="Ham Veri & Tarama Bildirimleri"
      >
        <Bell className="w-4 h-4" />
        <span className="hidden md:inline">Bildirimler</span>
        {data.active_count > 0 && (
          <span
            data-testid="in-app-notifications-count"
            className="inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full text-[10px] font-bold bg-[#D92D20] text-white"
          >
            {data.unread_count > 0 ? data.unread_count : data.active_count}
          </span>
        )}
      </button>

      {open && (
        <div
          data-testid="in-app-notifications-panel"
          className="absolute right-0 mt-2 w-[380px] max-w-[92vw] rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#161B26] shadow-2xl z-50 overflow-hidden"
        >
          <div className="px-4 py-3 border-b border-[#EAECF0] dark:border-[#1F242F] flex items-center justify-between gap-2 bg-[#F9FAFB] dark:bg-[#0C111D]">
            <div>
              <h4 className="text-xs font-semibold text-[#101828] dark:text-[#F5F5F6]">
                Ham Veri & Tarama Bildirimleri
              </h4>
              <p className="text-[11px] text-[#667085] dark:text-[#94969C]">
                {data.active_count} aktif uyarı · {data.unread_count} okunmamış
              </p>
            </div>
            <div className="flex items-center gap-1.5">
              {data.unread_count > 0 && (
                <button
                  type="button"
                  onClick={handleMarkAllRead}
                  className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] px-2 py-1 text-[11px] font-medium text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB]"
                  title="Tümünü okundu işaretle"
                >
                  <CheckCheck className="w-3.5 h-3.5" /> Tümü
                </button>
              )}
              <button
                type="button"
                onClick={loadNotifications}
                className="p-1.5 rounded-md border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] text-[#667085] hover:text-[#101828]"
                title="Yenile"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              </button>
            </div>
          </div>

          <div className="max-h-[420px] overflow-y-auto divide-y divide-[#EAECF0] dark:divide-[#1F242F]">
            {data.items.length === 0 ? (
              <div className="px-4 py-8 text-center text-xs text-[#667085] dark:text-[#94969C]">
                Eksik ham veri veya tarama bildirimi bulunmuyor.
              </div>
            ) : (
              data.items.map((item) => {
                const isMissingData = item.alert_type === 'MISSING_RAW_DATA';
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleOpenItem(item)}
                    className={`w-full text-left px-4 py-3 transition hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]/70 ${
                      item.is_read ? 'opacity-80' : 'bg-[#FEF3F2]/35 dark:bg-[#55160C]/15'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                          isMissingData
                            ? 'border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]'
                            : 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708]'
                        }`}
                      >
                        {isMissingData ? (
                          <AlertTriangle className="w-3 h-3" />
                        ) : (
                          <FileWarning className="w-3 h-3" />
                        )}
                        {isMissingData ? 'Ham Veri Girilmedi' : 'Tarama Yüklenmedi'}
                      </span>
                      <span className="inline-flex items-center gap-1 text-[10px] text-[#667085] shrink-0">
                        <Clock className="w-3 h-3" />
                        {Math.round(item.elapsed_hours || 0)}s
                      </span>
                    </div>

                    <p className="mt-1.5 text-xs font-medium text-[#101828] dark:text-[#F5F5F6] leading-snug">
                      {item.message}
                    </p>

                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[10px] text-[#667085] dark:text-[#94969C]">
                      <span className="font-mono">{item.study_code} · {item.form_code}</span>
                      {item.email_status === 'SENT' ? (
                        <span className="inline-flex items-center gap-1 text-[#027A48] font-medium">
                          <Mail className="w-3 h-3" /> +24s E-posta gönderildi
                        </span>
                      ) : item.email_due ? (
                        <span className="inline-flex items-center gap-1 text-[#B54708] font-medium">
                          <Mail className="w-3 h-3" /> +24s E-posta eşiğinde
                        </span>
                      ) : null}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
