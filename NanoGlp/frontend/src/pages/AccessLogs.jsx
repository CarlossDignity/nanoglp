import React, { useEffect, useState } from 'react';
import { getAccessLogs, getAccessPresence, extractError } from '../services/api';
import { useAuth } from '../state/AuthContext';
import { getActiveLang } from '../i18n/translations';

const localDate = () => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Europe/Istanbul', year: 'numeric', month: '2-digit', day: '2-digit',
}).format(new Date());
export const formatAccessTime = value => new Intl.DateTimeFormat(getActiveLang() === 'en' ? 'en-GB' : 'tr-TR', {
  timeZone: 'Europe/Istanbul', dateStyle: 'short', timeStyle: 'medium',
}).format(new Date(value));
const inputClass = 'rounded border border-slate-300 bg-white px-2 py-1';
const buttonClass = 'rounded border border-slate-300 px-3 py-1 disabled:opacity-50';
export const accessEventLabels = {
  LOGIN: 'Giriş yaptı', LOGIN_FAILED: 'Başarısız giriş',
  LOGOUT: 'Çıkış yaptı', APP_OPEN: 'Uygulama açıldı / yenilendi',
};
export const connectionLabels = {
  RECENT: 'Bağlantı sinyali güncel', NO_SIGNAL: 'Bağlantı alınamıyor',
  LOGGED_OUT: 'Son işlem: çıkış',
};

export function AccessPresence({ userFilter }) {
  const [data, setData] = useState({ items: [], total: 0, page_size: 50 });
  const [page, setPage] = useState(1);
  const [error, setError] = useState('');
  useEffect(() => { setPage(1); }, [userFilter]);
  useEffect(() => {
    let active = true;
    let busy = false;
    const load = async (isBackground = false) => {
      if (busy) return;
      busy = true;
      try {
        const params = {
          ...(userFilter ? { user: userFilter } : {}), page, page_size: 50,
        };
        const response = isBackground
          ? await getAccessPresence(params, { headers: { 'X-Background-Poll': '1' } })
          : await getAccessPresence(params);
        if (active) { setData(response.data); setError(''); }
      } catch (e) {
        if (active) setError(extractError(e, 'Bağlantı bilgisi alınamadı.'));
      } finally { busy = false; }
    };
    load(false);
    const timer = setInterval(() => load(true), 30_000);
    return () => { active = false; clearInterval(timer); };
  }, [userFilter, page]);
  return <section className="space-y-2" aria-label="Güncel bağlantı bilgisi">
    <h3 className="font-semibold">Güncel bağlantı bilgisi</h3>
    <p className="text-sm text-slate-600">
      Son görülme, sunucunun aldığı son sinyaldir. Üç dakika sinyal alınmazsa
      bağlantı güncel sayılmaz; bu, kesin çıkış saati değildir.
      Bu bölüm günceldir; alttaki tarih filtresi olay geçmişine uygulanır.
    </p>
    {error ? <p role="alert" className="text-red-700">{error}</p> :
      <div className="overflow-x-auto rounded border bg-white">
        <table className="w-full text-sm">
          <thead><tr>{['Kullanıcı', 'Bağlantı', 'Son uygulama açılışı', 'Son görülme', 'Son açık çıkış']
            .map(label => <th key={label} className="p-2 text-left">{label}</th>)}</tr></thead>
          <tbody>{data.items.map(row => <tr key={row.user_id}>
            <td className="p-2 border-t">{row.full_name || row.username}</td>
            <td className="p-2 border-t">{connectionLabels[row.connection_status] || 'Bilinmiyor'}</td>
            {[row.last_opened_at, row.last_seen_at, row.last_logout_at].map((stamp, index) =>
              <td key={index} className="p-2 border-t">{stamp ? formatAccessTime(stamp) : '—'}</td>)}
          </tr>)}</tbody>
        </table>
        {!data.items.length && <p className="p-2">Henüz bağlantı kaydı yok.</p>}
      </div>}
    <div className="flex gap-3 items-center">
      <button className={buttonClass} disabled={page === 1}
        onClick={() => setPage(value => value - 1)}>Önceki bağlantılar</button>
      <span>{page}. sayfa · {data.total} kullanıcı</span>
      <button className={buttonClass} disabled={page * data.page_size >= data.total}
        onClick={() => setPage(value => value + 1)}>Sonraki bağlantılar</button>
    </div>
  </section>;
}

export default function AccessLogs() {
  const { isStrictSysAdmin, hasCapability } = useAuth();
  const allowed = typeof hasCapability === 'function' ? hasCapability('visibility.audit_logs') : Boolean(isStrictSysAdmin);
  const [form, setForm] = useState(() => ({ user: '', event_type: '', date_from: localDate(), date_to: localDate() }));
  const [query, setQuery] = useState(() => ({ ...form, page: 1, page_size: 50 }));
  const [data, setData] = useState({ items: [], total: 0 });
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const change = key => e => setForm(previous => ({ ...previous, [key]: e.target.value }));

  useEffect(() => {
    if (!allowed) return;
    let active = true;
    setLoading(true);
    setError('');
    const params = Object.fromEntries(Object.entries(query).filter(([, value]) => value !== ''));
    let busy = false;
    const load = async (isBackground = false) => {
      if (busy) return;
      busy = true;
      try {
        const response = isBackground
          ? await getAccessLogs(params, { headers: { 'X-Background-Poll': '1' } })
          : await getAccessLogs(params);
        if (active) { setData(response.data); setError(''); }
      } catch (e) {
        if (active) setError(extractError(e, 'Kayıtlar alınamadı.'));
      } finally {
        busy = false;
        if (active) setLoading(false);
      }
    };
    load(false);
    const timer = setInterval(() => load(true), 30_000);
    return () => { active = false; clearInterval(timer); };
  }, [allowed, query]);

  if (!allowed) return <p>Erişim yalnız sistem yöneticilerine açıktır.</p>;
  return <div className="space-y-4">
    <h2 className="text-xl font-semibold">Giriş / Çıkış Kayıtları</h2>
    <AccessPresence userFilter={query.user} />
    <h3 className="font-semibold">Olay geçmişi</h3>
    <form className="flex flex-wrap items-center gap-3" onSubmit={e => {
      e.preventDefault();
      setQuery({ ...form, page: 1, page_size: 50 });
    }}>
      <input className={inputClass} aria-label="Kullanıcı" placeholder="Kullanıcı / ad / e-posta"
        value={form.user} onChange={change('user')} />
      <select className={inputClass} aria-label="Olay türü" value={form.event_type} onChange={change('event_type')}>
        <option value="">Tüm olaylar</option>
        {Object.entries(accessEventLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <label>Başlangıç <input className={inputClass} aria-label="Başlangıç tarihi" type="date"
        value={form.date_from} onChange={change('date_from')} /></label>
      <label>Bitiş <input className={inputClass} aria-label="Bitiş tarihi" type="date"
        value={form.date_to} onChange={change('date_to')} /></label>
      <button className={buttonClass} type="submit" disabled={loading}>Filtrele</button>
    </form>
    {error && <p role="alert" className="text-red-700">{error}</p>}
    <div className="overflow-x-auto rounded border bg-white">
      <table className="w-full text-sm">
        <thead><tr>
          {['Tarih / saat', 'Olay', 'Kullanıcı', 'Denenen kimlik', 'E-posta', 'Ad Soyad', 'Rol', 'IP', 'Tarayıcı']
            .map(heading => <th key={heading} className="text-left p-2">{heading}</th>)}
        </tr></thead>
        <tbody>{data.items.map(row => <tr key={row.id}>
          {[formatAccessTime(row.created_at), accessEventLabels[row.event_type] || row.event_type, row.username, row.attempted_identifier,
            row.email, row.full_name, row.role, row.ip_address, row.user_agent]
            .map((value, index) => <td key={index} className="p-2 border-t break-all">{value || '—'}</td>)}
        </tr>)}</tbody>
      </table>
    </div>
    {loading && <p>Yükleniyor…</p>}
    {!loading && !data.items.length && <p>Kayıt bulunmuyor.</p>}
    <div className="flex gap-4 items-center">
      <button className={buttonClass} disabled={loading || query.page === 1}
        onClick={() => setQuery(previous => ({ ...previous, page: previous.page - 1 }))}>Önceki</button>
      <span>{query.page}. sayfa · {data.total} kayıt</span>
      <button className={buttonClass} disabled={loading || query.page * query.page_size >= data.total}
        onClick={() => setQuery(previous => ({ ...previous, page: previous.page + 1 }))}>Sonraki</button>
    </div>
  </div>;
}
