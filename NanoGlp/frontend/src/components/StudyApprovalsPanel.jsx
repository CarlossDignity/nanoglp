import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Info,
  Plus,
  RotateCcw,
  Send,
  ShieldCheck,
  UserCheck,
  XCircle,
} from 'lucide-react';
import {
  actOnStudyApprovalStep,
  createStudyApprovalVersion,
  extractError,
  getStudyApprovals,
} from '../services/api';

const STATUS_BADGE = {
  APPROVED: 'border-[#ABEFC6] bg-[#ECFDF3] text-[#027A48]',
  PENDING: 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708]',
  REJECTED: 'border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]',
  REVOKED: 'border-[#D0D5DD] bg-[#F9FAFB] text-[#475467]',
};

const STATUS_LABEL = {
  APPROVED: 'Onaylandı',
  PENDING: 'Bekliyor',
  REJECTED: 'Reddedildi',
  REVOKED: 'Geri Alındı',
};

const STAGE_ORDER = ['PLAN_APPROVAL', 'REPORT_APPROVAL', 'CUSTOMER_DISPATCH'];

function formatFacilityTimestamp(iso) {
  if (!iso) return '—';
  const raw = String(iso).trim();
  const normalized = /(?:Z|[+-]\d{2}:\d{2})$/i.test(raw) ? raw : `${raw}Z`;
  const dt = new Date(normalized);
  if (Number.isNaN(dt.getTime())) return raw;
  return dt.toLocaleString('tr-TR', { timeZone: 'Europe/Istanbul' });
}

export default function StudyApprovalsPanel({ study, onChanged }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [versionFilter, setVersionFilter] = useState({});
  const [actionStep, setActionStep] = useState(null);
  const [actionType, setActionType] = useState('APPROVE');
  const [decisionNote, setDecisionNote] = useState('');
  const [approverName, setApproverName] = useState('');
  const [externalRef, setExternalRef] = useState('');
  const [recipient, setRecipient] = useState('');

  const loadApprovals = useCallback(async (versionsOverride = null) => {
    if (!study?.id) return;
    setLoading(true);
    setError('');
    try {
      const vf = versionsOverride || versionFilter;
      const params = {};
      if (vf.PLAN_APPROVAL) params.plan_version = vf.PLAN_APPROVAL;
      if (vf.REPORT_APPROVAL) params.report_version = vf.REPORT_APPROVAL;
      if (vf.CUSTOMER_DISPATCH) params.dispatch_version = vf.CUSTOMER_DISPATCH;
      const res = await getStudyApprovals(study.id, params);
      setData(res.data);
    } catch (err) {
      setError(extractError(err, 'Onay iş akışı yüklenemedi.'));
    } finally {
      setLoading(false);
    }
  }, [study?.id, versionFilter]);

  useEffect(() => {
    setData(null);
    setActionStep(null);
    setVersionFilter({});
    loadApprovals({});
  }, [study?.id]);

  const openActionForm = (step, nextAction) => {
    setActionStep(step);
    setActionType(nextAction);
    setDecisionNote('');
    setApproverName('');
    setExternalRef('');
    setRecipient('');
    setError('');
    setNotice('');
  };

  const submitAction = async (e) => {
    e.preventDefault();
    if (!actionStep) return;
    setBusy('Onay kaydı işleniyor…');
    setError('');
    setNotice('');
    try {
      const payload = {
        action: actionType,
        decision_note: decisionNote.trim() || undefined,
        approver_name: approverName.trim() || undefined,
        external_reference: externalRef.trim() || undefined,
        metadata: recipient.trim() ? { recipient: recipient.trim() } : undefined,
      };
      const res = await actOnStudyApprovalStep(study.id, actionStep.id, payload);
      setData(res.data);
      setActionStep(null);
      setNotice(`${actionStep.role_label} adımı (${actionStep.document_version}) güncellendi.`);
      if (onChanged) onChanged();
    } catch (err) {
      setError(extractError(err, 'Onay işlemi kaydedilemedi.'));
    } finally {
      setBusy('');
    }
  };

  const handleNewVersion = async (stageKey, existingVersions = []) => {
    const nextNum = existingVersions.reduce((acc, v) => {
      const m = String(v).match(/(\d+)/);
      return Math.max(acc, m ? parseInt(m[1], 10) : 0);
    }, 0) + 1;
    const nextVer = `v${nextNum}`;
    setBusy(`${nextVer} sürümü oluşturuluyor…`);
    setError('');
    setNotice('');
    try {
      const res = await createStudyApprovalVersion(study.id, {
        workflow_stage: stageKey,
        document_version: nextVer,
      });
      setData(res.data);
      setVersionFilter((prev) => ({ ...prev, [stageKey]: nextVer }));
      setNotice(`${stageKey} için ${nextVer} belge sürümü açıldı; önceki sürüm korundu.`);
      if (onChanged) onChanged();
    } catch (err) {
      setError(extractError(err, 'Yeni belge sürümü oluşturulamadı.'));
    } finally {
      setBusy('');
    }
  };

  if (loading && !data) {
    return <div className="p-6 text-xs text-[#667085]">Onay iş akışı yükleniyor…</div>;
  }

  if (!data) {
    return (
      <div className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] p-4 text-xs text-[#B42318]">
        {error || 'Onay bilgisi alınamadı.'}
      </div>
    );
  }

  if (data.mode === 'PROTOCOL_NOT_READY') {
    return (
      <div data-testid="approvals-not-ready-banner" className="rounded-xl border border-[#FEDF89] bg-[#FFFAEB] p-4 space-y-2 text-xs text-[#93370D]">
        <div className="font-semibold flex items-center gap-1.5">
          <AlertTriangle className="h-4 w-4" />
          Protokol Onay Akışı Henüz Hazır Değil ({data.template_code} · {data.template_version})
        </div>
        {(data.protocol_readiness?.blocking_reasons || []).map((r, i) => (
          <p key={i}>{r}</p>
        ))}
      </div>
    );
  }

  return (
    <div data-testid="study-approvals-panel" className="space-y-4">
      {busy && <div className="rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] px-3 py-2 text-xs text-[#6941C6]">{busy}</div>}
      {error && <div role="alert" className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3 py-2 text-xs text-[#B42318]">{error}</div>}
      {notice && <div className="rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] px-3 py-2 text-xs text-[#027A48]">{notice}</div>}

      <div className="rounded-xl border border-[#B2DDFF] bg-[#EFF8FF] p-3.5 text-xs text-[#175CD3] space-y-1">
        <div className="font-semibold flex items-center gap-1.5">
          <Info className="h-4 w-4 shrink-0" />
          <span>Onay Politikası ve Olay Ayrımı ({data.template_code} · {data.template_version})</span>
        </div>
        <p>{data.policies?.separate_events_note}</p>
        {data.mode === 'TRACEABLE_WORKFLOW' && (
          <>
            <p className="text-[#93370D] bg-[#FFFAEB] border border-[#FEDF89] rounded-md px-2.5 py-1.5 mt-1">
              <strong>Teyit Bekleyen Sıra Kuralı:</strong> {data.policies?.sequence_policy_note}
            </p>
            <p className="text-[#93370D] bg-[#FFFAEB] border border-[#FEDF89] rounded-md px-2.5 py-1.5">
              <strong>Teyit Bekleyen Sponsor Yetki Modeli:</strong> {data.policies?.sponsor_policy_note}
            </p>
          </>
        )}
      </div>

      {STAGE_ORDER.map((stageKey) => {
        const stg = data.stages?.[stageKey];
        if (!stg) return null;
        return (
          <div
            key={stageKey}
            data-testid={`approval-stage-${stageKey}`}
            className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-3 shadow-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#F2F4F7] pb-2.5">
              <div className="flex items-center gap-2">
                {stageKey === 'CUSTOMER_DISPATCH' ? (
                  <Send className="h-4 w-4 text-[#6941C6]" />
                ) : (
                  <ShieldCheck className="h-4 w-4 text-[#027A48]" />
                )}
                <div>
                  <h4 className="text-sm font-semibold text-[#101828]">{stg.title}</h4>
                  <p className="text-[11px] text-[#667085]">
                    Aktif Belge Sürümü: <strong className="font-mono">{stg.active_version}</strong> ·{' '}
                    Durum: <strong>{stg.all_approved ? 'Tümü Onaylı' : 'Tamamlanmadı'}</strong>
                    {stageKey === 'CUSTOMER_DISPATCH' && data.mode === 'TRACEABLE_WORKFLOW' && ' · Resmî rapor gönderimi kapalı.'}
                  </p>
                </div>
              </div>

              {data.mode === 'TRACEABLE_WORKFLOW' && (
                <div className="flex flex-wrap items-center gap-2">
                  {(stg.versions || []).length > 1 && (
                    <select
                      aria-label={`${stageKey} sürüm seçici`}
                      value={stg.active_version}
                      onChange={(e) => {
                        const nextVf = { ...versionFilter, [stageKey]: e.target.value };
                        setVersionFilter(nextVf);
                        loadApprovals(nextVf);
                      }}
                      className="rounded-lg border border-[#D0D5DD] bg-white px-2.5 py-1 text-xs text-[#344054]"
                    >
                      {(stg.versions || []).map((v) => (
                        <option key={v} value={v}>
                          Sürüm {v}
                        </option>
                      ))}
                    </select>
                  )}
                  {data.can_create_version !== false && (
                    <button
                      type="button"
                      data-testid={`new-approval-version-${stageKey}`}
                      disabled={Boolean(busy)}
                      onClick={() => handleNewVersion(stageKey, stg.versions || [])}
                      className="inline-flex items-center gap-1 rounded-lg border border-[#D0D5DD] bg-white px-2.5 py-1 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB]"
                    >
                      <Plus className="h-3.5 w-3.5" /> Yeni Belge Sürümü
                    </button>
                  )}
                </div>
              )}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {(stg.steps || []).map((step) => {
                const badgeCls = STATUS_BADGE[step.status] || STATUS_BADGE.PENDING;
                const isSelected = actionStep && actionStep.id === step.id;
                return (
                  <div
                    key={`${stageKey}-${step.role_code}-${step.document_version}`}
                    data-testid={`approval-step-${stageKey}-${step.role_code}`}
                    className="rounded-lg border border-[#EAECF0] bg-[#FCFCFD] p-3 space-y-2"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-xs font-semibold text-[#101828] flex items-center gap-1.5">
                          <UserCheck className="h-3.5 w-3.5 text-[#6941C6]" />
                          <span>{step.role_label}</span>
                        </div>
                        <div className="text-[11px] text-[#667085] mt-0.5 font-mono">
                          {step.document_type} · {step.document_version} · {step.role_code}
                        </div>
                      </div>
                      <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${badgeCls}`}>
                        {step.status === 'APPROVED' ? <CheckCircle2 className="h-3 w-3" /> : step.status === 'REJECTED' ? <XCircle className="h-3 w-3" /> : <Clock className="h-3 w-3" />}
                        {STATUS_LABEL[step.status] || step.status}
                      </span>
                    </div>

                    <div className="text-[11px] text-[#475467] space-y-0.5">
                      <div>
                        <strong>Onaylayan:</strong> {step.approver_name || '—'}
                        {step.is_external_recorded && (
                          <span className="ml-1.5 inline-flex rounded bg-[#FFFAEB] border border-[#FEDF89] px-1.5 py-0.2 text-[10px] text-[#B54708]">
                            Harici Kayıt (İşleyen: {step.recorded_by_name})
                          </span>
                        )}
                      </div>
                      <div>
                        <strong>Tarih:</strong> {formatFacilityTimestamp(step.approved_at)}
                      </div>
                      {step.external_reference && (
                        <div>
                          <strong>Dış Referans:</strong> {step.external_reference}
                        </div>
                      )}
                      {step.decision_note && (
                        <div>
                          <strong>Not:</strong> {step.decision_note}
                        </div>
                      )}
                    </div>

                    {data.mode === 'TRACEABLE_WORKFLOW' && step.id != null && (
                      step.can_act ? (
                        <div className="flex flex-wrap items-center gap-1.5 pt-1">
                          {step.status !== 'APPROVED' && step.can_approve !== false && (
                            <button
                              type="button"
                              data-testid={`approve-btn-${stageKey}-${step.role_code}`}
                              onClick={() => openActionForm(step, 'APPROVE')}
                              className="rounded-md bg-[#027A48] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#05603A]"
                            >
                              {step.role_code === 'CUSTOMER_DISPATCH' ? 'Taslak Gönderimi Kaydet' : step.role_code === 'SPONSOR' ? 'Harici Sponsor Onayı Gir' : 'Onayla'}
                            </button>
                          )}
                          {step.status === 'APPROVED' && (
                            <button
                              type="button"
                              onClick={() => openActionForm(step, 'REVOKE')}
                              className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1 text-[11px] font-medium text-[#344054] hover:bg-[#F9FAFB]"
                            >
                              <RotateCcw className="h-3 w-3" /> Geri Al
                            </button>
                          )}
                          {step.status === 'PENDING' && step.role_code !== 'CUSTOMER_DISPATCH' && (
                            <button
                              type="button"
                              onClick={() => openActionForm(step, 'REJECT')}
                              className="rounded-md border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-1 text-[11px] font-semibold text-[#B42318]"
                            >
                              Reddet
                            </button>
                          )}
                        </div>
                      ) : (
                        <p className="text-[10px] text-[#667085] pt-1">{step.can_act_reason}</p>
                      )
                    )}

                    {isSelected && (
                      <form onSubmit={submitAction} className="mt-2 rounded-lg border border-[#D6BBFB] bg-white p-2.5 space-y-2 text-xs">
                        <div className="font-semibold text-[#53389E]">
                          {actionType === 'APPROVE' ? 'Onay Kaydı' : actionType === 'REJECT' ? 'Ret Kararı' : 'Onayı Geri Al'} — {step.role_label}
                        </div>
                        {actionType === 'APPROVE' && step.role_code === 'SPONSOR' && (
                          <input
                            type="text"
                            required
                            placeholder="Sponsor onaylayan kişi adı (zorunlu)"
                            value={approverName}
                            onChange={(e) => setApproverName(e.target.value)}
                            className="w-full rounded border border-[#D0D5DD] px-2.5 py-1.5 text-xs"
                          />
                        )}
                        {actionType === 'APPROVE' && (step.role_code === 'SPONSOR' || step.role_code === 'CUSTOMER_DISPATCH') && (
                          <input
                            type="text"
                            required
                            placeholder="Dış referans / e-posta veya imzalı belge no (zorunlu)"
                            value={externalRef}
                            onChange={(e) => setExternalRef(e.target.value)}
                            className="w-full rounded border border-[#D0D5DD] px-2.5 py-1.5 text-xs"
                          />
                        )}
                        {actionType === 'APPROVE' && step.role_code === 'CUSTOMER_DISPATCH' && (
                          <input
                            type="text"
                            placeholder="Alıcı e-posta / firma bilgisi (opsiyonel)"
                            value={recipient}
                            onChange={(e) => setRecipient(e.target.value)}
                            className="w-full rounded border border-[#D0D5DD] px-2.5 py-1.5 text-xs"
                          />
                        )}
                        <input
                          type="text"
                          required={actionType === 'REJECT'}
                          placeholder={actionType === 'REJECT' ? 'Ret gerekçesi (zorunlu)' : 'Not / açıklama (opsiyonel)'}
                          value={decisionNote}
                          onChange={(e) => setDecisionNote(e.target.value)}
                          className="w-full rounded border border-[#D0D5DD] px-2.5 py-1.5 text-xs"
                        />
                        <div className="flex items-center gap-2">
                          <button
                            type="submit"
                            disabled={Boolean(busy)}
                            className="rounded-md bg-[#6941C6] px-3 py-1 text-xs font-semibold text-white hover:bg-[#53389E]"
                          >
                            Kaydet
                          </button>
                          <button
                            type="button"
                            onClick={() => setActionStep(null)}
                            className="rounded-md border border-[#D0D5DD] bg-white px-3 py-1 text-xs text-[#344054]"
                          >
                            Vazgeç
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        );
      })}
    </div>
  );
}
