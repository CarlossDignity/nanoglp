import React, { useCallback, useEffect, useState } from 'react';
import {
  Bell,
  Mail,
  Save,
  RefreshCw,
  Send,
  AlertTriangle,
  FileWarning,
  CheckCircle2,
  Server,
  ChevronDown,
  ChevronUp,
  FileText,
  RotateCcw,
} from 'lucide-react';
import {
  getNotificationSettings,
  updateNotificationSettings,
  checkNotificationsNow,
  sendTestNotificationEmail,
  extractError,
} from '../services/api';
import { ROLE_SHORT } from '../utils/format';

const FALLBACK_SUBJECT_TEMPLATE =
  '[NanoLab GLP] {eksik_tur} ({eskalasyon_saat} Saat Gecikme) — {calisma_kodu}';

const FALLBACK_BODY_TEMPLATE = [
  'Merhaba,',
  '',
  'Bu e-posta, NanoLab GLP Ham Veri & Tarama yüklemelerinin {eskalasyon_saat} Saat geciktiğini bildirmek için otomatik gönderilmiştir.',
  '',
  'Çalışan : {calisan}',
  'Bildirilen Çalışma : {calisma_kodu}',
  'Eksik Veri : {form_kodu} {sayfa_adi} {eksik_detay}',
  '',
  'NanoLab GLP Yönetim Sistemi',
].join('\n');

const renderPreviewTemplate = (tpl, mode, escalationHours) => {
  const isRaw = mode === 'raw';
  const ctx = {
    calisan: 'Ezgi Nur AKIN',
    calisma_kodu: 'GLP2026-001',
    form_kodu: 'FM.084',
    form_adi: 'FM.084 — Vücut Ağırlığı Kaydı',
    sayfa_adi: 'Aklimatizasyon Tartımı (Gün -5)',
    eksik_tur: isRaw ? 'Ham Veri Eksik' : 'Tarama Dosyası Eksik',
    eksik_detay: isRaw ? 'ham verisi girilmedi.' : 'tarama dosyası yüklenmedi.',
    eskalasyon_saat: String(Number(escalationHours) || 24),
    gecen_saat: String((Number(escalationHours) || 24) + 2),
    planlanan_tarih: '26.11.2026',
    bildirim_mesaji: isRaw
      ? 'Ezgi Nur AKIN, GLP2026-001 çalışmasının FM.084 (Aklimatizasyon Tartımı (Gün -5)) ham verisini girmedi.'
      : 'Ezgi Nur AKIN, GLP2026-001 çalışmasının FM.084 (Aklimatizasyon Tartımı (Gün -5)) ham verisini girdi ancak taramasını yüklemedi.',
  };
  return String(tpl || '').replace(/\{([a-z_]+)\}/g, (match, key) =>
    Object.prototype.hasOwnProperty.call(ctx, key) ? ctx[key] : match
  );
};

export default function NotificationSettingsPanel() {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [testingEmail, setTestingEmail] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [showTemplate, setShowTemplate] = useState(false);
  const [showSmtp, setShowSmtp] = useState(false);
  const [previewMode, setPreviewMode] = useState('raw');

  const [users, setUsers] = useState([]);
  const [activeAlerts, setActiveAlerts] = useState([]);
  const [activeAlertsTotal, setActiveAlertsTotal] = useState(0);
  const [inAppIds, setInAppIds] = useState([]);
  const [emailIds, setEmailIds] = useState([]);
  const [extraEmailsText, setExtraEmailsText] = useState('');
  const [ccEmailsText, setCcEmailsText] = useState('');
  const [escalationHours, setEscalationHours] = useState(24);
  const [emailSubjectTemplate, setEmailSubjectTemplate] = useState(FALLBACK_SUBJECT_TEMPLATE);
  const [emailBodyTemplate, setEmailBodyTemplate] = useState(FALLBACK_BODY_TEMPLATE);
  const [defaultSubjectTemplate, setDefaultSubjectTemplate] = useState(FALLBACK_SUBJECT_TEMPLATE);
  const [defaultBodyTemplate, setDefaultBodyTemplate] = useState(FALLBACK_BODY_TEMPLATE);
  const [templateVariables, setTemplateVariables] = useState([]);
  const [testTargetEmail, setTestTargetEmail] = useState('');
  const [testSubject, setTestSubject] = useState('[TEST_BILDIRIM] NanoLab GLP Ham Veri & Tarama Gecikme Bildirimi');
  const [testBody, setTestBody] = useState(
    '[TEST_BILDIRIM]\n' + renderPreviewTemplate(FALLBACK_BODY_TEMPLATE, 'raw', 24)
  );
  const [smtp, setSmtp] = useState({
    configured: false,
    host: '',
    port: 587,
    username: '',
    password: '',
    has_password: false,
    from_email: '',
    use_tls: true,
    env_fallback_active: false,
  });

  const applyPayload = useCallback((d) => {
    setUsers(d.users || []);
    setActiveAlerts(d.active_alerts || []);
    setActiveAlertsTotal(d.active_alerts_total ?? (d.active_alerts || []).length);
    setInAppIds(d.in_app_recipient_user_ids || []);
    setEmailIds(d.email_recipient_user_ids || []);
    setExtraEmailsText((d.extra_email_addresses || []).join(', '));
    setCcEmailsText((d.cc_email_addresses || []).join(', '));
    setEscalationHours(d.email_escalation_hours ?? 24);
    if (d.email_subject_template) setEmailSubjectTemplate(d.email_subject_template);
    if (d.email_body_template) setEmailBodyTemplate(d.email_body_template);
    if (d.default_email_subject_template) setDefaultSubjectTemplate(d.default_email_subject_template);
    if (d.default_email_body_template) setDefaultBodyTemplate(d.default_email_body_template);
    if (Array.isArray(d.template_variables)) setTemplateVariables(d.template_variables);
    setSmtp({
      configured: Boolean(d.smtp?.configured),
      host: d.smtp?.host || '',
      port: d.smtp?.port || 587,
      username: d.smtp?.username || '',
      password: d.smtp?.has_password ? '********' : '',
      has_password: Boolean(d.smtp?.has_password),
      from_email: d.smtp?.from_email || '',
      use_tls: d.smtp?.use_tls !== false,
      env_fallback_active: Boolean(d.smtp?.env_fallback_active),
    });
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const { data } = await getNotificationSettings();
      applyPayload(data);
    } catch (err) {
      setError(extractError(err, 'Bildirim alıcı ayarları yüklenemedi.'));
    } finally {
      setLoading(false);
    }
  }, [applyPayload]);

  useEffect(() => {
    load();
  }, [load]);

  const toggleId = (list, setList, uid) => {
    setList((prev) => (prev.includes(uid) ? prev.filter((x) => x !== uid) : [...prev, uid]));
  };

  const buildSettingsPayload = () => {
    const extras = extraEmailsText
      .split(/[\s,;]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const ccs = ccEmailsText
      .split(/[\s,;]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    return {
      in_app_recipient_user_ids: inAppIds,
      email_recipient_user_ids: emailIds,
      extra_email_addresses: extras,
      cc_email_addresses: ccs,
      email_escalation_hours: Number(escalationHours) || 24,
      email_subject_template: emailSubjectTemplate,
      email_body_template: emailBodyTemplate,
      smtp_host: smtp.host,
      smtp_port: Number(smtp.port) || 587,
      smtp_username: smtp.username,
      smtp_password: smtp.password,
      smtp_from_email: smtp.from_email,
      smtp_use_tls: smtp.use_tls,
    };
  };

  const handleSave = async () => {
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const { data } = await updateNotificationSettings(buildSettingsPayload());
      applyPayload(data);
      setNotice('Ham veri ve tarama bildirim alıcı ayarları kaydedildi.');
    } catch (err) {
      setError(extractError(err, 'Bildirim ayarları kaydedilemedi.'));
    } finally {
      setSaving(false);
    }
  };

  const handleCheckNow = async () => {
    setChecking(true);
    setError('');
    setNotice('');
    try {
      const { data } = await checkNotificationsNow();
      if (data.settings) applyPayload(data.settings);
      const s = data.summary || {};
      setNotice(
        `Denetim tamamlandı: ${s.active_alerts ?? 0} aktif uyarı, ${s.emails_sent ?? 0} e-posta gönderildi, ${
          s.emails_skipped ?? 0
        } atlandı.`
      );
    } catch (err) {
      setError(extractError(err, 'Bildirim denetimi çalıştırılamadı.'));
    } finally {
      setChecking(false);
    }
  };

  const handleTestEmail = async () => {
    setTestingEmail(true);
    setError('');
    setNotice('');
    try {
      const { data } = await sendTestNotificationEmail({
        target_email: testTargetEmail.trim() || undefined,
        subject: testSubject.trim() || undefined,
        body: testBody.trim() || undefined,
      });
      const toStr = (data.recipients || []).join(', ');
      const ccList = data.cc_recipients || [];
      const ccStr = ccList.length > 0 ? ` | CC: ${ccList.join(', ')}` : '';
      setNotice(`Test e-postası gönderildi — Alıcı: ${toStr}${ccStr}`);
    } catch (err) {
      setError(extractError(err, 'Test e-postası gönderilemedi.'));
    } finally {
      setTestingEmail(false);
    }
  };

  return (
    <div className="space-y-4">
      {error && (
        <div className="p-3 rounded-lg bg-[#FEF3F2] border border-[#FECDCA] text-xs font-medium text-[#B42318]">
          {error}
        </div>
      )}
      {notice && (
        <div className="p-3 rounded-lg bg-[#ECFDF3] border border-[#ABEFC6] text-xs font-semibold text-[#027A48]">
          {notice}
        </div>
      )}

      <div className="bg-white border border-[#EAECF0] rounded-xl shadow-xs overflow-hidden">
        <div className="px-5 py-4 border-b border-[#EAECF0] flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-[#101828]">
              Ham Veri & Tarama Eksikliği Bildirim Alıcıları
            </h3>
            <p className="text-xs text-[#475467] mt-0.5">
              Ham veri girilmediğinde veya tarama yüklenmediğinde kimin ekranında uygulama içi bildirim görüneceğini ve
              +{escalationHours} saat sonra kime e-posta gönderileceğini buradan anlık değiştirin.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleCheckNow}
              disabled={checking || loading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-3 py-2 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB] disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${checking ? 'animate-spin' : ''}`} />
              Şimdi Denetle
            </button>
            <button
              type="button"
              data-testid="save-notification-settings-btn"
              onClick={handleSave}
              disabled={saving || loading}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] hover:bg-[#6941C6] text-white px-4 py-2 text-xs font-semibold shadow-xs disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {saving ? 'Kaydediliyor…' : 'Ayarları Kaydet'}
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-[#F9FAFB] text-xs uppercase tracking-wider text-[#475467] border-b border-[#EAECF0]">
              <tr>
                <th className="text-left px-5 py-3 font-semibold">Personel</th>
                <th className="text-left px-5 py-3 font-semibold">Rol</th>
                <th className="text-left px-5 py-3 font-semibold">E-posta</th>
                <th className="text-center px-5 py-3 font-semibold">Uygulama İçi Bildirim</th>
                <th className="text-center px-5 py-3 font-semibold">+{escalationHours}s E-posta Alıcısı</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EAECF0]">
              {loading && users.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-8 text-center text-xs text-[#667085]">
                    Yükleniyor…
                  </td>
                </tr>
              ) : (
                users.map((u) => {
                  const hasInApp = inAppIds.includes(u.id);
                  const hasEmail = emailIds.includes(u.id);
                  return (
                    <tr key={u.id} className="hover:bg-[#F9FAFB]/70">
                      <td className="px-5 py-3">
                        <div className="text-xs font-semibold text-[#101828]">{u.full_name}</div>
                        <div className="text-[11px] font-mono text-[#667085]">@{u.username}</div>
                      </td>
                      <td className="px-5 py-3">
                        <span className="inline-flex rounded-full border border-[#EAECF0] bg-[#F9FAFB] px-2 py-0.5 text-[11px] font-medium text-[#344054]">
                          {ROLE_SHORT[u.role] || u.role}
                        </span>
                      </td>
                      <td className="px-5 py-3 text-xs text-[#475467]">
                        {u.email || <span className="text-[#98A2B3] italic">E-posta tanımsız</span>}
                      </td>
                      <td className="px-5 py-3 text-center">
                        <button
                          type="button"
                          data-testid={`toggle-inapp-${u.id}`}
                          onClick={() => toggleId(inAppIds, setInAppIds, u.id)}
                          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition ${
                            hasInApp
                              ? 'border-[#D6BBFB] bg-[#F9F5FF] text-[#6941C6]'
                              : 'border-[#D0D5DD] bg-white text-[#667085] hover:bg-[#F9FAFB]'
                          }`}
                        >
                          <Bell className="w-3.5 h-3.5" />
                          {hasInApp ? 'Açık (Görür)' : 'Kapalı'}
                        </button>
                      </td>
                      <td className="px-5 py-3 text-center">
                        <button
                          type="button"
                          data-testid={`toggle-email-${u.id}`}
                          disabled={!u.email && !hasEmail}
                          onClick={() => toggleId(emailIds, setEmailIds, u.id)}
                          className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold transition disabled:opacity-40 ${
                            hasEmail
                              ? 'border-[#ABEFC6] bg-[#ECFDF3] text-[#027A48]'
                              : 'border-[#D0D5DD] bg-white text-[#667085] hover:bg-[#F9FAFB]'
                          }`}
                        >
                          <Mail className="w-3.5 h-3.5" />
                          {hasEmail ? 'Mail Alır' : 'Almaz'}
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="p-5 border-t border-[#EAECF0] bg-[#FCFCFD] grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">
              E-posta Eskalasyon Süresi (Saat)
            </label>
            <input
              type="number"
              min={1}
              max={168}
              value={escalationHours}
              onChange={(e) => setEscalationHours(e.target.value)}
              className="w-full rounded-lg border border-[#D0D5DD] bg-white px-3 py-2 text-xs"
            />
            <p className="mt-1 text-[11px] text-[#667085]">
              Varsayılan: 24 saat (eksiklik +{escalationHours} saati geçince otomatik e-posta gönderilir).
            </p>
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">
              Ek E-posta Adresleri (Alıcı, virgülle ayırın)
            </label>
            <input
              type="text"
              value={extraEmailsText}
              onChange={(e) => setExtraEmailsText(e.target.value)}
              placeholder="ornek@nanolab.com.tr, kalite@nanolab.com.tr"
              className="w-full rounded-lg border border-[#D0D5DD] bg-white px-3 py-2 text-xs"
            />
            <p className="mt-1 text-[11px] text-[#667085]">
              Kullanıcı listesi dışındaki yöneticilere veya ortak kutulara da doğrudan mail iletilir.
            </p>
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">
              CC E-posta Adresleri (Her maile otomatik eklenir)
            </label>
            <input
              type="text"
              value={ccEmailsText}
              onChange={(e) => setCcEmailsText(e.target.value)}
              placeholder="yonetim@nanolab.com.tr, arsiv@nanolab.com.tr"
              className="w-full rounded-lg border border-[#D0D5DD] bg-white px-3 py-2 text-xs"
            />
            <p className="mt-1 text-[11px] text-[#667085]">
              Sistemin gönderdiği tüm bildirim ve test e-postalarına CC olarak otomatik eklenir.
            </p>
          </div>
        </div>

        <div className="px-5 py-3 border-t border-[#EAECF0] bg-white">
          <button
            type="button"
            onClick={() => setShowTemplate((v) => !v)}
            className="inline-flex items-center gap-2 text-xs font-semibold text-[#344054] hover:text-[#101828]"
          >
            <FileText className="w-3.5 h-3.5 text-[#7F56D9]" />
            <span>Otomatik E-posta Şablonu (Dinamik Değişkenler)</span>
            <span className="rounded-full border border-[#D6BBFB] bg-[#F9F5FF] px-2 py-0.5 text-[10px] font-semibold text-[#6941C6]">
              Ham Veri / Tarama Özelleştirilmiş
            </span>
            {showTemplate ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>

          {showTemplate && (
            <div className="mt-3 pt-3 border-t border-[#EAECF0] space-y-3">
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <div className="space-y-3">
                  <div>
                    <label className="block text-[11px] font-medium text-[#344054] mb-1">
                      Otomatik E-posta Konu Şablonu
                    </label>
                    <input
                      type="text"
                      value={emailSubjectTemplate}
                      onChange={(e) => setEmailSubjectTemplate(e.target.value)}
                      className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-[#344054] mb-1">
                      Otomatik E-posta İçerik Şablonu
                    </label>
                    <textarea
                      rows={8}
                      value={emailBodyTemplate}
                      onChange={(e) => setEmailBodyTemplate(e.target.value)}
                      className="w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs leading-relaxed font-mono"
                    />
                  </div>
                  <div>
                    <div className="text-[11px] font-medium text-[#475467] mb-1.5">
                      Tıklayarak şablona değişken ekle:
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {(templateVariables.length > 0
                        ? templateVariables
                        : [
                            { key: 'calisan', label: 'Çalışan' },
                            { key: 'calisma_kodu', label: 'Çalışma Kodu' },
                            { key: 'form_kodu', label: 'Form Kodu' },
                            { key: 'sayfa_adi', label: 'Aşama / Sayfa' },
                            { key: 'eksik_tur', label: 'Eksik Türü' },
                            { key: 'eksik_detay', label: 'Eksik Açıklaması' },
                            { key: 'eskalasyon_saat', label: 'Eskalasyon Saati' },
                            { key: 'gecen_saat', label: 'Geçen Saat' },
                            { key: 'planlanan_tarih', label: 'Planlanan Tarih' },
                          ]
                      ).map((v) => (
                        <button
                          key={v.key}
                          type="button"
                          title={v.example ? `${v.label} (Örn: ${v.example})` : v.label}
                          onClick={() => setEmailBodyTemplate((prev) => `${prev}{${v.key}}`)}
                          className="inline-flex items-center gap-1 rounded-md border border-[#D6BBFB] bg-[#F9F5FF] hover:bg-[#F4EBFF] px-2 py-0.5 text-[11px] font-mono text-[#6941C6]"
                        >
                          {`{${v.key}}`}
                          <span className="font-sans text-[10px] text-[#7F56D9]">· {v.label}</span>
                        </button>
                      ))}
                    </div>
                    <p className="mt-1.5 text-[11px] text-[#667085]">
                      <code>{`{eksik_detay}`}</code> değişkeni ham veri eksikse <strong>“ham verisi girilmedi.”</strong>, sadece tarama eksikse <strong>“tarama dosyası yüklenmedi.”</strong> şeklinde otomatik özelleşir.
                    </p>
                  </div>
                </div>

                <div className="rounded-xl border border-[#EAECF0] bg-[#F9FAFB] p-3.5 flex flex-col justify-between space-y-3">
                  <div className="space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] font-semibold text-[#344054]">Canlı Mail Önizlemesi</span>
                      <div className="inline-flex rounded-lg border border-[#D0D5DD] bg-white p-0.5 text-[11px]">
                        <button
                          type="button"
                          onClick={() => setPreviewMode('raw')}
                          className={`rounded-md px-2.5 py-1 font-medium transition ${
                            previewMode === 'raw' ? 'bg-[#7F56D9] text-white' : 'text-[#475467] hover:text-[#101828]'
                          }`}
                        >
                          Ham Veri Eksik
                        </button>
                        <button
                          type="button"
                          onClick={() => setPreviewMode('scan')}
                          className={`rounded-md px-2.5 py-1 font-medium transition ${
                            previewMode === 'scan' ? 'bg-[#7F56D9] text-white' : 'text-[#475467] hover:text-[#101828]'
                          }`}
                        >
                          Tarama Eksik
                        </button>
                      </div>
                    </div>
                    <div className="rounded-lg border border-[#EAECF0] bg-white px-3 py-2 text-xs">
                      <div className="text-[11px] text-[#667085]">Konu:</div>
                      <div className="font-semibold text-[#101828] mt-0.5">
                        {renderPreviewTemplate(emailSubjectTemplate, previewMode, escalationHours)}
                      </div>
                    </div>
                    <pre className="rounded-lg border border-[#EAECF0] bg-white p-3 text-xs text-[#344054] whitespace-pre-wrap font-sans leading-relaxed">
                      {renderPreviewTemplate(emailBodyTemplate, previewMode, escalationHours)}
                    </pre>
                  </div>

                  <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => {
                        setEmailSubjectTemplate(defaultSubjectTemplate);
                        setEmailBodyTemplate(defaultBodyTemplate);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB]"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      Varsayılana Sıfırla
                    </button>
                    <button
                      type="button"
                      onClick={handleSave}
                      disabled={saving || loading}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] hover:bg-[#6941C6] text-white px-3 py-1.5 text-xs font-semibold shadow-xs disabled:opacity-50"
                    >
                      <Save className="w-3.5 h-3.5" />
                      {saving ? 'Kaydediliyor…' : 'Şablonu Kaydet'}
                    </button>
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t border-[#EAECF0] bg-white">
          <button
            type="button"
            onClick={() => setShowSmtp((v) => !v)}
            className="inline-flex items-center gap-2 text-xs font-semibold text-[#344054] hover:text-[#101828]"
          >
            <Server className="w-3.5 h-3.5 text-[#667085]" />
            <span>SMTP E-posta Sunucu Ayarları</span>
            <span
              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                smtp.configured
                  ? 'border-[#ABEFC6] bg-[#ECFDF3] text-[#027A48]'
                  : 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708]'
              }`}
            >
              {smtp.configured ? 'Yapılandırıldı' : 'SMTP Tanımlı Değil'}
            </span>
            {showSmtp ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>

          {showSmtp && (
            <div className="mt-3 pt-3 border-t border-[#EAECF0] space-y-3">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div>
                  <label className="block text-[11px] font-medium text-[#344054] mb-1">SMTP Host</label>
                  <input
                    type="text"
                    value={smtp.host}
                    onChange={(e) => setSmtp((p) => ({ ...p, host: e.target.value }))}
                    placeholder="smtp.office365.com"
                    className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-[#344054] mb-1">Port (587 STARTTLS / 465 SSL)</label>
                  <input
                    type="number"
                    value={smtp.port}
                    onChange={(e) => setSmtp((p) => ({ ...p, port: e.target.value }))}
                    className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-[#344054] mb-1">Gönderici E-posta (From)</label>
                  <input
                    type="email"
                    value={smtp.from_email}
                    onChange={(e) => setSmtp((p) => ({ ...p, from_email: e.target.value }))}
                    placeholder="glp-bildirim@nanolab.com.tr"
                    className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-[#344054] mb-1">Kullanıcı Adı</label>
                  <input
                    type="text"
                    value={smtp.username}
                    onChange={(e) => setSmtp((p) => ({ ...p, username: e.target.value }))}
                    className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-[#344054] mb-1">Şifre</label>
                  <input
                    type="password"
                    value={smtp.password}
                    onChange={(e) => setSmtp((p) => ({ ...p, password: e.target.value }))}
                    placeholder="SMTP şifresi"
                    className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs"
                  />
                </div>
                <div className="flex items-end gap-2">
                  <label className="inline-flex items-center gap-2 text-xs text-[#344054] pb-2">
                    <input
                      type="checkbox"
                      checked={smtp.use_tls}
                      onChange={(e) => setSmtp((p) => ({ ...p, use_tls: e.target.checked }))}
                    />
                    STARTTLS kullan
                  </label>
                </div>
              </div>
              <div className="pt-2 border-t border-[#EAECF0] space-y-3">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-medium text-[#344054] mb-1">
                      Test Alıcı E-posta (Opsiyonel)
                    </label>
                    <input
                      type="email"
                      value={testTargetEmail}
                      onChange={(e) => setTestTargetEmail(e.target.value)}
                      placeholder="Boş bırakılırsa seçili alıcılara / hesabınıza gönderilir"
                      className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-[#344054] mb-1">
                      Test E-posta Konusu
                    </label>
                    <input
                      type="text"
                      value={testSubject}
                      onChange={(e) => setTestSubject(e.target.value)}
                      placeholder="[NanoLab GLP] Test E-postası"
                      className="w-full rounded-lg border border-[#D0D5DD] px-3 py-1.5 text-xs"
                    />
                  </div>
                </div>
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
                    <label className="block text-[11px] font-medium text-[#344054]">
                      Test E-posta İçeriği
                    </label>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          setTestSubject(
                            `[TEST_BILDIRIM] ${renderPreviewTemplate(emailSubjectTemplate, 'raw', escalationHours)}`
                          );
                          setTestBody(
                            `[TEST_BILDIRIM]\n${renderPreviewTemplate(emailBodyTemplate, 'raw', escalationHours)}`
                          );
                        }}
                        className="rounded-md border border-[#D0D5DD] bg-[#F9FAFB] hover:bg-[#F2F4F7] px-2 py-0.5 text-[10px] font-medium text-[#344054]"
                      >
                        Şablondan Doldur (Ham Veri)
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setTestSubject(
                            `[TEST_BILDIRIM] ${renderPreviewTemplate(emailSubjectTemplate, 'scan', escalationHours)}`
                          );
                          setTestBody(
                            `[TEST_BILDIRIM]\n${renderPreviewTemplate(emailBodyTemplate, 'scan', escalationHours)}`
                          );
                        }}
                        className="rounded-md border border-[#D0D5DD] bg-[#F9FAFB] hover:bg-[#F2F4F7] px-2 py-0.5 text-[10px] font-medium text-[#344054]"
                      >
                        Şablondan Doldur (Tarama)
                      </button>
                    </div>
                  </div>
                  <textarea
                    rows={6}
                    value={testBody}
                    onChange={(e) => setTestBody(e.target.value)}
                    placeholder="Test e-posta mesaj içeriğini yazın..."
                    className="w-full rounded-lg border border-[#D0D5DD] px-3 py-2 text-xs leading-relaxed"
                  />
                </div>
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={handleSave}
                    disabled={saving || loading}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] hover:bg-[#6941C6] text-white px-3 py-1.5 text-xs font-semibold shadow-xs disabled:opacity-50"
                  >
                    <Save className="w-3.5 h-3.5" />
                    {saving ? 'Kaydediliyor…' : 'SMTP Ayarlarını Kaydet'}
                  </button>
                  <button
                    type="button"
                    onClick={handleTestEmail}
                    disabled={testingEmail}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB] disabled:opacity-50"
                  >
                    <Send className="w-3.5 h-3.5" />
                    {testingEmail ? 'Gönderiliyor…' : 'Test Mail Gönder'}
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="bg-white border border-[#EAECF0] rounded-xl shadow-xs overflow-hidden">
        <div className="px-5 py-3.5 border-b border-[#EAECF0] flex items-center justify-between">
          <h4 className="text-xs font-semibold text-[#101828]">
            Aktif Ham Veri / Tarama Eksiklik Uyarıları ({activeAlertsTotal})
          </h4>
          {activeAlertsTotal > activeAlerts.length && (
            <span className="text-[11px] text-[#667085]">
              Son {activeAlerts.length} / {activeAlertsTotal} kayıt gösteriliyor
            </span>
          )}
        </div>
        {activeAlerts.length === 0 ? (
          <div className="px-5 py-6 text-center text-xs text-[#667085] flex items-center justify-center gap-1.5">
            <CheckCircle2 className="w-4 h-4 text-[#12B76A]" />
            Şu anda gecikmiş ham veri veya eksik tarama uyarısı bulunmuyor.
          </div>
        ) : (
          <div className="divide-y divide-[#EAECF0]">
            {activeAlerts.map((a) => (
              <div key={a.id} className="px-5 py-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex items-start gap-2.5 min-w-0">
                  {a.alert_type === 'MISSING_RAW_DATA' ? (
                    <AlertTriangle className="w-4 h-4 text-[#D92D20] shrink-0 mt-0.5" />
                  ) : (
                    <FileWarning className="w-4 h-4 text-[#F79009] shrink-0 mt-0.5" />
                  )}
                  <div>
                    <div className="font-medium text-[#101828]">{a.message}</div>
                    <div className="text-[11px] text-[#667085] mt-0.5">
                      Geçen süre: ~{Math.round(a.elapsed_hours || 0)} saat · E-posta durumu:{' '}
                      <span className="font-semibold">{a.email_status}</span>
                      {a.email_error ? ` (${a.email_error})` : ''}
                    </div>
                  </div>
                </div>
                <span className="font-mono text-[11px] text-[#475467]">{a.study_code} · {a.form_code}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
