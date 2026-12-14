import React, { useEffect, useState } from 'react';
import * as api from '../services/api';

const ATTACHMENTS = {
  sample_photo: ['Numune fotoğrafı', 'Sample photo'],
  sds: ['Güvenlik bilgi formu (SDS/MSDS)', 'Safety data sheet (SDS/MSDS)'],
  composition: ['İçerik beyanı', 'Composition declaration'],
  declarations: ['Deklarasyonlar', 'Declarations'],
  sponsor_agreement: ['İmza öncesi sponsor sözleşmesi', 'Sponsor agreement for signature'],
  signed_agreement: ['İmzalı sponsor sözleşmesi', 'Signed sponsor agreement'],
  shipment_photo: ['Kargo fotoğrafı', 'Shipment photo'],
};
const STATUS = {
  preparation: ['Hazırlık', 'Preparation'],
  pending: ['Onay bekliyor', 'Awaiting approval'],
  approved: ['Sevke hazır', 'Ready to ship'],
  rejected: ['Düzeltme bekliyor', 'Changes requested'],
  dispatched: ['Edirne’ye sevk edildi', 'Shipped to Edirne'],
  received: ['Edirne’de teslim alındı', 'Received in Edirne'],
};
const SIGNERS = {
  preparer: ['Plan Hazırlayan (Dr. Anoop)', 'Plan Preparer (Dr. Anoop)'],
  receiving: ['Numune Kabul (Koray)', 'Sample Acceptance (Koray)'],
};
const buttonClass = 'inline-flex items-center rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:border-blue-400 hover:text-blue-800 disabled:opacity-50';
const primaryClass = 'rounded bg-blue-700 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-50';
const inputClass = 'w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900';

function Panel({ title, children }) {
  return <section className="space-y-3 rounded-lg border border-slate-200 p-3">
    <h4 className="text-[13px] font-semibold text-slate-800">{title}</h4>
    {children}
  </section>;
}

function dateText(value) {
  return value ? value.slice(0, 10).split('-').reverse().join('.') : '—';
}

export default function SampleShipment({ sample, t, client = api }) {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);
  const [form, setForm] = useState({});

  useEffect(() => {
    let active = true;
    setState(null);
    setForm({});
    setError('');
    client.getSampleShipment(sample.id).then(({ data }) => {
      if (active) setState(data);
    }).catch((err) => {
      if (active) setError(client.extractError(err, t('Sevkiyat kaydı açılamadı.', 'Shipment details could not be loaded.')));
    });
    return () => { active = false; };
  }, [sample.id, client, t]);

  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview.url);
  }, [preview]);

  async function run(request, previewFile) {
    setBusy(true);
    setError('');
    try {
      const { data } = await request();
      if (previewFile) setPreview({ ...previewFile, type: data.type, url: URL.createObjectURL(data) });
      else {
        setState((current) => ({ ...data, customer_documents: data.customer_documents ?? current.customer_documents }));
        setForm({});
      }
    } catch (err) {
      setError(client.extractError(err, t('İşlem tamamlanamadı.', 'The shipment action could not be completed.')));
      if (err?.response?.status === 409) {
        try {
          const latest = await client.getSampleShipment(sample.id);
          setState(latest.data);
        } catch {
          // Keep the original action error visible if refresh also fails.
        }
      }
    } finally {
      setBusy(false);
    }
  }

  function action(name, values = {}) {
    return run(() => client.updateSampleShipment(sample.id, { revision: state.revision, action: name, ...values }));
  }

  function attachment(kind, canUpload) {
    const file = state.attachments?.[kind];
    const label = t(...ATTACHMENTS[kind]);
    const photo = kind.endsWith('_photo');
    return <div key={kind} className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 py-2 first:border-t-0">
      <div className="min-w-0">
        <div className="text-xs font-medium text-slate-800">{label}</div>
        <div className="break-all text-xs text-slate-500">{file?.filename || '—'}</div>
      </div>
      <div className="flex gap-2">
        {file && <button type="button" className={buttonClass} disabled={busy}
          onClick={() => run(() => client.getSampleShipmentFile(sample.id, kind), { label, filename: file.filename })}>
          {t('Önizle', 'Preview')}
        </button>}
        {canUpload && <label className={buttonClass}>
          {file ? t('Yeni sürüm yükle', 'Upload new version') : t('Dosya yükle', 'Upload file')}
          <input className="sr-only" type="file" aria-label={label} disabled={busy}
            accept={photo ? '.jpg,.jpeg,.png' : '.pdf,.jpg,.jpeg,.png'}
            onChange={(event) => {
              const fileToUpload = event.target.files?.[0];
              event.target.value = '';
              if (fileToUpload) run(() => client.uploadSampleShipmentFile(sample.id, kind, state.revision, fileToUpload));
            }} />
        </label>}
      </div>
    </div>;
  }

  function field(key, label, fallback = '', type = 'text') {
    return <label className="block space-y-1 text-xs text-slate-600">
      <span>{label}</span>
      <input type={type} className={inputClass} value={form[key] ?? fallback} maxLength={key === 'reason' ? 500 : 100}
        onChange={(event) => setForm({ ...form, [key]: event.target.value })} />
    </label>;
  }

  function button(label, onClick, primary = false, disabled = false) {
    return <button type="button" className={primary ? primaryClass : buttonClass}
      disabled={busy || disabled} onClick={onClick}>{label}</button>;
  }

  const errorMessage = error && <p role="alert" className="rounded bg-red-50 p-2 text-xs text-red-800">{error}</p>;
  if (!state) return errorMessage || <p className="text-xs text-slate-600">{t('Yükleniyor…', 'Loading…')}</p>;
  const { permissions, status, approvals, sample_info: info } = state;
  const preparing = status === 'preparation' || status === 'rejected';
  const sales = preparing && permissions.sales;
  const preparer = preparing && permissions.preparer;
  const payment = sample.payment_status ?? state.sample?.payment_status;
  const reason = form.reason?.trim();
  const auditText = (entry) => entry ? `${entry.actor_name} · ${dateText(entry.date || entry.at)}` : '—';

  return <div className="space-y-3" data-testid="sales-shipment-panel">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h3 className="text-sm font-semibold text-slate-900">{t('Satış operasyon akışı', 'Sales operations workflow')}</h3>
      <span className="rounded border border-blue-200 bg-blue-50 px-2 py-1 text-xs font-medium text-blue-900">{t(...STATUS[status])}</span>
    </div>
    {errorMessage}
    <Panel title={t('Teklif ve numune hazırlığı', 'Quotation and sample preparation')}>
      <p className="text-xs text-slate-600">{t('Teklif onayı', 'Quotation approval')} · {auditText(state.quote)}</p>
      {sales && !state.quote && button(t('Teklif onayını kaydet', 'Record quotation approval'), () => action('quote'))}
      <div className="grid gap-3 sm:grid-cols-2">
        {sales ? <>
          {field('surface_area', t('Yüzey alanı ve birimi', 'Surface area and unit'), info?.surface_area ?? '')}
          {field('weight', t('Ağırlık ve birimi', 'Weight and unit'), info?.weight ?? '')}
        </> : <p className="text-xs text-slate-600">
          {t('Yüzey alanı', 'Surface area')} · {info?.surface_area || '—'}<br />
          {t('Ağırlık', 'Weight')} · {info?.weight || '—'}
        </p>}
        {preparer ? field('quantity', t('Gerekli numune miktarı ve birimi', 'Required sample quantity and unit'), state.quantity?.note ?? '') :
          <p className="text-xs text-slate-600">{t('Gerekli numune miktarı', 'Required sample quantity')} · {state.quantity?.note || '—'}</p>}
      </div>
      <div className="flex flex-wrap gap-2">
        {sales && button(t('Numune bilgilerini kaydet', 'Save sample details'), () => action('sample_info', {
          surface_area: form.surface_area ?? info?.surface_area, weight: form.weight ?? info?.weight,
        }))}
        {preparer && button(t('Miktarı kaydet', 'Save required quantity'), () =>
          action('quantity', { note: form.quantity ?? state.quantity?.note }), false, !(form.quantity ?? state.quantity?.note)?.trim())}
      </div>
    </Panel>
    <Panel title={t('Numune alımı ve sevkiyat', 'Sample intake and shipment')}>
      <p className="text-xs font-medium text-slate-800">
        {t('İstanbul → Edirne GLP Laboratuvarı', 'Istanbul → Edirne GLP Laboratory')}
      </p>
      <dl className="grid grid-cols-2 gap-2 text-xs text-slate-600">
        <div>
          <dt>{t('İstanbul’a beklenen geliş', 'Expected arrival in Istanbul')}</dt>
          <dd className="font-medium text-slate-800">{dateText(sample.expected_arrival_date ?? state.sample?.expected_arrival_date)}</dd>
        </div>
        <div>
          <dt>{t('İstanbul’a fiilî geliş', 'Actual arrival in Istanbul')}</dt>
          <dd className="font-medium text-slate-800">{dateText(sample.istanbul_arrival_date ?? state.sample?.istanbul_arrival_date)}</dd>
        </div>
      </dl>
    </Panel>
    <Panel title={t('Fotoğraf ve müşteri belgeleri', 'Photo and customer documents')}>
      {attachment('sample_photo', sales)}
      {!!state.customer_documents?.length && <ul className="space-y-2">
        {state.customer_documents.map((doc) => <li key={doc.id} className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="break-all">{doc.category_label && `${t(doc.category_label)} · `}{doc.filename}</span>
          {button(t('Önizle', 'Preview'), () => run(() => client.getShipmentCustomerDocument(sample.id, doc.id),
            { label: t('Müşteri belgesi', 'Customer document'), filename: doc.filename }))}
        </li>)}
      </ul>}
      {['sds', 'composition', 'declarations'].map((kind) => attachment(kind, sales))}
      {attachment('sponsor_agreement', preparer)}
      <p className="text-xs text-slate-600">{t('Belge incelemesi', 'Document review')} · {auditText(state.document_review)}</p>
      {preparer && button(t('Belge incelemesini tamamla', 'Complete document review'), () => action('document_review'))}
      {attachment('signed_agreement', sales)}
      {attachment('shipment_photo', sales)}
      <p className="text-xs text-slate-600">{t('Kargo etiketi · Koray Bey’in dikkatine', 'Shipment label · Attention: Mr. Koray')}</p>
      <p className="text-xs text-slate-600">{t('Ödeme durumu', 'Payment status')} · {payment ? t(payment) : '—'}</p>
    </Panel>
    <Panel title={t('Sevkiyat onayı ve Edirne teslimi', 'Shipment approval and receipt in Edirne')}>
      {state.rejection && <p className="rounded bg-amber-50 p-2 text-xs text-amber-900">
        {auditText(state.rejection)} · {state.rejection.reason}
      </p>}
      {sales && button(status === 'rejected' ? t('Tekrar onaya gönder', 'Resubmit for approval') :
        t('Sevkiyat onayına gönder', 'Submit for shipment approval'), () => action('submit'), true)}
      {(state.submission || approvals) && <div className="space-y-2">
        {Object.entries(SIGNERS).map(([role, label]) => <div key={role} className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span>{t(...label)} · {auditText(approvals?.[role])}</span>
          {status === 'pending' && !approvals?.[role] && permissions[`${role}_sign`] &&
            button(t('Onayla', 'Approve'), () => action(`approve_${role}`), true)}
        </div>)}
      </div>}
      {((status === 'pending' && (permissions.preparer_sign || permissions.receiving_sign)) ||
          (['pending', 'approved'].includes(status) && permissions.sales)) && <>
        {field('reason', t('İade veya geri çekme gerekçesi', 'Reason for return or withdrawal'))}
        <div className="flex flex-wrap gap-2">
          {status === 'pending' && Object.entries(SIGNERS).map(([role, label]) => permissions[`${role}_sign`] &&
            <React.Fragment key={role}>{button(`${t('Düzeltmeye gönder', 'Return for changes')} · ${t(...label)}`,
              () => action(`reject_${role}`, { note: reason }), false, !reason)}</React.Fragment>)}
          {permissions.sales && button(t('Onaydan geri çek', 'Withdraw approval request'), () => action('reopen', { note: reason }), false, !reason)}
        </div>
      </>}
      {status === 'approved' && permissions.sales && <>
        {field('dispatch_on', t('Fiilî sevk tarihi', 'Actual dispatch date'), '', 'date')}
        {button(t('Edirne’ye sevki kaydet', 'Record dispatch to Edirne'), () => action('dispatch', { date: form.dispatch_on }), true, !form.dispatch_on)}
      </>}
      {state.dispatch && <p className="text-xs text-slate-600">{t('Fiilî sevk', 'Actual dispatch')} · {auditText(state.dispatch)}</p>}
      {status === 'dispatched' && permissions.receiving && <>
        {field('receipt_on', t('Edirne’de fiilî teslim tarihi', 'Actual receipt date in Edirne'), '', 'date')}
        {button(t('Teslim aldım', 'Confirm receipt'), () => action('receipt', { date: form.receipt_on }), true, !form.receipt_on)}
      </>}
      {state.receipt && <p className="text-xs text-slate-600">{t('Edirne’de fiziksel teslim', 'Physical receipt in Edirne')} · {auditText(state.receipt)}</p>}
      {state.sample?.lab_arrival_date && <p className="text-xs text-slate-600">{t('Mevcut laboratuvar kabul tarihi', 'Existing laboratory acceptance date')} · {dateText(state.sample.lab_arrival_date)}</p>}
    </Panel>
    {preview && <div className="rounded-lg border border-slate-300 bg-slate-50 p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h4 className="break-all text-xs font-semibold">{preview.label} · {preview.filename}</h4>
        {button(t('Kapat', 'Close'), () => setPreview(null))}
      </div>
      {preview.type.startsWith('image/') &&
        <img className="mx-auto max-h-96 max-w-full object-contain" src={preview.url} alt={preview.label} />}
      <div className="mt-2 flex gap-2">
        {preview.type === 'application/pdf' && <a className={buttonClass} href={preview.url} target="_blank" rel="noopener noreferrer">
          {t('PDF’yi aç', 'Open PDF')}
        </a>}
        <a className={buttonClass} href={preview.url} download={preview.filename}>{t('İndir', 'Download')}</a>
      </div>
    </div>}
  </div>;
}
