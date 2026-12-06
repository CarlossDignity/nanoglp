import React, { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Save } from 'lucide-react';
import * as apiModule from '../services/api';
import { getStudyRawForms, saveStudySdWorkspace, extractError } from '../services/api';
import * as authModule from '../state/AuthContext';
import {
  clearSessionDraft,
  getTokenUserId,
  readSessionDraft,
  saveSessionDraft,
  setUnsavedWork,
} from '../utils/unsavedWorkGuard';

const inputClass =
  'w-full min-w-20 rounded-lg border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-sm text-[#101828] focus:border-[#7F56D9] focus:outline-none focus:ring-2 focus:ring-[#7F56D9]/15';

const SD_FIELD_KEYS = [
  'sponsor_name',
  'sponsor_address',
  'intended_use_en',
  'study_initiation_date',
  'study_completion_date',
  'sd_signature_date',
  'dosing_clock_time',
  'prep_hours_before_dosing',
  'extract_usage_window',
  'positive_control_study_code',
  'positive_control_completion_date',
  'positive_control_mean_score',
  'study_plan_amendment',
  'no_study_plan_amendments_confirmed',
  'study_deviations',
  'no_study_deviations_confirmed',
  'monitoring_scientist_name',
  'monitoring_scientist_email',
  'monitoring_scientist_phone',
  'sd_phone',
  'sd_email',
  'study_personnel_names',
  'water_analysis_applicable',
  'feed_analysis_applicable',
  'sd_mortality_clinical_interpretation',
  'sd_body_weight_interpretation',
  'sd_dermal_toxicological_interpretation',
  'sd_conclusion_verification',
];

function buildSdDraftFromSources(rs) {
  const fields = rs?.sd_workspace?.fields || {};
  const draft = {};
  for (const key of SD_FIELD_KEYS) {
    const rec = fields[key] || {};
    draft[key] = {
      value: rec.value !== undefined && rec.value !== null ? String(rec.value) : '',
      basis: rec.basis !== undefined && rec.basis !== null ? String(rec.basis) : '',
      touched: false,
    };
  }
  return draft;
}

export default function SdReportWorkspace({ study, onGoToReport, onSaved }) {
  const authCtx = authModule.useOptionalAuth ? authModule.useOptionalAuth() : null;
  const authUserId = authCtx?.user?.id ?? null;
  const sdDraftKey = authUserId != null && study?.id ? `nanoglp_draft_sd:u${authUserId}:${study.id}` : '';
  const [reportSources, setReportSources] = useState(null);
  const [sdDraft, setSdDraft] = useState({});
  const [sdDirty, setSdDirty] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const applyReportSources = useCallback((rs) => {
    if (!rs) return;
    setReportSources(rs);
    const baseDraft = buildSdDraftFromSources(rs);
    const savedDraft = sdDraftKey && authUserId != null ? readSessionDraft(sdDraftKey, authUserId) : null;
    if (savedDraft && typeof savedDraft === 'object' && Object.keys(savedDraft).length > 0) {
      setSdDraft({ ...baseDraft, ...savedDraft });
      setSdDirty(true);
      setNotice('Kaydedilmemiş SD taslak alanları geri yüklendi; kontrol edip kaydedebilirsiniz.');
    } else {
      setSdDraft(baseDraft);
      setSdDirty(false);
    }
  }, [sdDraftKey, authUserId]);

  useEffect(() => {
    if (!sdDraftKey || authUserId == null) return;
    setUnsavedWork(sdDraftKey, sdDirty);
    if (sdDirty) {
      saveSessionDraft(sdDraftKey, sdDraft, authUserId);
    } else {
      clearSessionDraft(sdDraftKey);
    }
  }, [sdDraftKey, authUserId, sdDirty, sdDraft]);

  useEffect(() => {
    return () => {
      if (sdDraftKey) setUnsavedWork(sdDraftKey, false);
    };
  }, [sdDraftKey]);

  const loadWorkspace = useCallback(async () => {
    if (!study?.id) return;
    setLoading(true);
    setError('');
    try {
      const { data } = await getStudyRawForms(study.id);
      if (data) applyReportSources(data);
    } catch (err) {
      setError(extractError(err, 'SD rapor alanları yüklenemedi.'));
    } finally {
      setLoading(false);
    }
  }, [study?.id, applyReportSources]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  const changeSdField = (fieldKey, prop, val) => {
    setSdDraft((prev) => ({
      ...prev,
      [fieldKey]: {
        value: prev[fieldKey]?.value ?? '',
        basis: prev[fieldKey]?.basis ?? '',
        ...prev[fieldKey],
        [prop]: val,
        touched: true,
      },
    }));
    setSdDirty(true);
    setNotice('');
  };

  const applySdPreset = (updates) => {
    setSdDraft((prev) => {
      const next = { ...prev };
      for (const [fieldKey, { value, basis }] of Object.entries(updates)) {
        next[fieldKey] = {
          value: String(value ?? ''),
          basis: String(basis ?? prev[fieldKey]?.basis ?? ''),
          touched: true,
        };
      }
      return next;
    });
    setSdDirty(true);
    setNotice('');
  };

  async function saveSdWorkspace() {
    if (saving) return;
    const savedFields = reportSources?.sd_workspace?.fields || {};
    const entries = [];
    for (const [fieldKey, item] of Object.entries(sdDraft)) {
      if (!item) continue;
      const prevRec = savedFields[fieldKey] || {};
      const valTrim = String(item.value ?? '').trim();
      const basisTrim = String(item.basis ?? '').trim();
      const prevVal = String(prevRec.value ?? '').trim();
      const prevBasis = String(prevRec.basis ?? '').trim();
      if (item.touched || valTrim !== prevVal || (valTrim && basisTrim !== prevBasis)) {
        if (!valTrim && !prevVal) continue;
        entries.push({
          field_key: fieldKey,
          value: valTrim,
          basis: basisTrim,
        });
      }
    }
    if (entries.length === 0) {
      setNotice('Kaydedilecek yeni bir değişiklik yok.');
      return;
    }
    setSaving(true);
    setError('');
    setNotice('');
    try {
      if (authUserId != null && typeof localStorage !== 'undefined') {
        const activeSub = getTokenUserId(localStorage.getItem(apiModule.TOKEN_STORAGE_KEY || 'nanolab_glp_jwt'));
        if (activeSub && activeSub !== String(authUserId)) {
          setError('Aktif oturum başka bir kullanıcıya geçtiği için kayıt güvenlik nedeniyle durduruldu.');
          return;
        }
      }
      await apiModule.ensureFreshSsoToken?.(300, authUserId);
      const { data } = await saveStudySdWorkspace(study.id, entries, authUserId);
      if (sdDraftKey) {
        clearSessionDraft(sdDraftKey);
        setUnsavedWork(sdDraftKey, false);
      }
      const nextSources = data?.report_sources || (data?.sd_workspace ? data : null);
      if (nextSources) applyReportSources(nextSources);
      setSdDirty(false);
      setNotice('SD rapor alanları kaydedildi.');
      onSaved?.();
    } catch (err) {
      setError(extractError(err, 'SD alanları kaydedilemedi.'));
    } finally {
      setSaving(false);
    }
  }

  const sdWs = reportSources?.sd_workspace || null;
  const savedSdFields = sdWs?.fields || {};

  const renderSdAuditMeta = (fieldKey) => {
    const rec = savedSdFields[fieldKey];
    if (!rec || (!rec.saved_at && !rec.is_stale && !(rec.history?.length))) return null;
    return (
      <div className="mt-1.5 space-y-1 text-xs">
        {rec.is_stale && (
          <div
            data-testid={`sd-stale-warning-${fieldKey}`}
            className="rounded-md border border-[#FECDCA] bg-[#FEF3F2] px-2.5 py-1.5 font-semibold text-[#B42318]"
          >
            Uyarı: Çalışmanın skor veya tartım verileri değiştiği için önceki SD onayı geçmişe alındı ve bu alan yeniden incelemeye açıldı (NEEDS_REVIEW).
          </div>
        )}
        {rec.saved_at && !rec.is_stale && (
          <div
            data-testid={`sd-saved-meta-${fieldKey}`}
            className="rounded-md border border-[#ABEFC6] bg-[#ECFDF3] px-2.5 py-1.5 text-[#067647]"
          >
            <span className="font-semibold">Kayıtlı Karar ({rec.study_code || study.study_code}):</span>{' '}
            Dayanak: <em>{rec.basis}</em> · Kaydeden: <strong>{rec.saved_by_name}</strong> ({rec.saved_by_role}) · Zaman:{' '}
            <span className="font-mono">{rec.saved_at}</span>
          </div>
        )}
        {Array.isArray(rec.history) && rec.history.length > 0 && (
          <details className="rounded-md border border-[#EAECF0] bg-[#F9FAFB] px-2.5 py-1.5 text-[#475467]">
            <summary className="cursor-pointer font-semibold">Önceki Onay Geçmişi ({rec.history.length})</summary>
            <ul className="mt-1 list-disc pl-4 space-y-1">
              {rec.history.map((h, i) => (
                <li key={i}>
                  <span className="font-mono">{h.saved_at || '—'}</span> · <strong>{h.saved_by_name || 'SD'}</strong> · Değer: <em>{h.value}</em> · Dayanak: {h.basis}
                  {h.stale_reason ? ` (${h.stale_reason})` : ''}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    );
  };

  if (loading && !sdWs) {
    return (
      <div className="rounded-xl border border-[#EAECF0] bg-white p-8 text-center text-sm text-[#475467]">
        SD rapor alanları yükleniyor…
      </div>
    );
  }

  if (!sdWs) {
    return (
      <div className="rounded-xl border border-[#FECDCA] bg-[#FEF3F2] p-4 text-xs text-[#B42318]">
        {error || 'SD rapor alanları yüklenemedi.'}
      </div>
    );
  }

  return (
    <div data-testid="sd-workspace-panel" className="space-y-4">
      {error && (
        <div role="alert" className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2.5 text-xs font-medium text-[#B42318]">
          {error}
        </div>
      )}
      {notice && (
        <div role="status" className="rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] px-3.5 py-2.5 text-xs font-medium text-[#027A48] flex items-center gap-1.5">
          <CheckCircle2 className="h-3.5 w-3.5" />
          {notice}
        </div>
      )}

      <div className="rounded-xl border border-[#EAECF0] bg-white px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="text-xs text-[#475467]">
          <span className="font-semibold text-[#101828]">Atanmış SD:</span> {sdWs.study_director_name || '—'}
          {' · '}
          <span className="font-semibold text-[#101828]">Nihai Çalışma Planı:</span>{' '}
          {sdWs.study_plan_linked ? (
            <span className="inline-flex items-center rounded-md bg-[#ECFDF3] border border-[#ABEFC6] px-2 py-0.5 font-semibold text-[#027A48]">
              Bağlı ({sdWs.study_plan_filename})
            </span>
          ) : (
            <button
              type="button"
              onClick={() => onGoToReport?.()}
              className="rounded-md border border-[#D6BBFB] bg-[#F9F5FF] px-2 py-0.5 font-semibold text-[#6941C6] hover:bg-[#F4EBFF]"
            >
              Rapor Sekmesinden Plan Yükle →
            </button>
          )}
        </div>
        <button
          type="button"
          data-testid="sd-workspace-save-btn-top"
          disabled={saving}
          onClick={saveSdWorkspace}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-50"
        >
          <Save className="h-3.5 w-3.5" />
          {saving ? 'Kaydediliyor…' : 'SD Alanlarını Kaydet'}
        </button>
      </div>

      <div data-sd-field="sponsor_address" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
        <div className="font-semibold text-[#101828]">
          1. Kapak Sayfası & Bölüm 4 — Sponsor Unvanı ve Adresi
          {sdWs.has_sponsor_conflict && (
            <span className="ml-2 rounded bg-[#FFFAEB] border border-[#FEDF89] px-2 py-0.5 text-xs font-semibold text-[#B54708]">
              Kaynaklar Arası Sponsor Ayrışması Var — SD Seçimi Gerekli
            </span>
          )}
        </div>
        {(sdWs.sponsor_candidates || []).length > 0 && (
          <div className="mt-2 grid gap-2 sm:grid-cols-2">
            {sdWs.sponsor_candidates.map((cand, i) => (
              <div key={i} className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-2.5 text-xs">
                <div className="font-semibold text-[#101828]">{cand.document} · {cand.role}</div>
                <div className="mt-0.5 text-[#475467]"><strong>Unvan:</strong> {cand.sponsor_name}</div>
                <div className="text-[#475467]"><strong>Adres:</strong> {cand.sponsor_address}</div>
                <button
                  type="button"
                  data-testid={`select-sponsor-candidate-${cand.source_key}`}
                  onClick={() =>
                    applySdPreset({
                      sponsor_name: { value: cand.sponsor_name, basis: `${cand.document} — ${cand.role}` },
                      sponsor_address: { value: cand.sponsor_address, basis: `${cand.document} — ${cand.role}` },
                    })
                  }
                  className="mt-1.5 rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1 font-semibold text-[#344054] hover:bg-[#F9FAFB]"
                >
                  Bu Sponsor Kaydını Seç
                </button>
              </div>
            ))}
          </div>
        )}
        <div className="mt-2.5 grid gap-2.5 sm:grid-cols-3">
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Sponsor Unvanı</label>
            <input
              data-testid="sd-input-sponsor_name"
              className={inputClass}
              value={sdDraft.sponsor_name?.value || ''}
              onChange={(e) => changeSdField('sponsor_name', 'value', e.target.value)}
              placeholder="Sponsor unvanı"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Sponsor Adresi</label>
            <input
              data-testid="sd-input-sponsor_address"
              className={inputClass}
              value={sdDraft.sponsor_address?.value || ''}
              onChange={(e) => changeSdField('sponsor_address', 'value', e.target.value)}
              placeholder="Sponsor adresi"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Dayanak / Kaynak Belge</label>
            <input
              data-testid="sd-basis-sponsor_address"
              className={inputClass}
              value={sdDraft.sponsor_address?.basis || ''}
              onChange={(e) => {
                changeSdField('sponsor_address', 'basis', e.target.value);
                changeSdField('sponsor_name', 'basis', e.target.value);
              }}
              placeholder="Örn. TIIS Sayfa 1 Sponsor Bilgileri"
            />
          </div>
        </div>
        {renderSdAuditMeta('sponsor_address')}
      </div>

      <div data-sd-field="intended_use_en" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
        <div className="font-semibold text-[#101828]">2. Bölüm 6.1 (Table 9) — Intended Use (Ürünün İngilizce Kullanım Amacı)</div>
        <div className="mt-2 grid gap-2 rounded-lg bg-[#F9FAFB] p-2.5 text-xs text-[#475467] sm:grid-cols-2">
          <div>
            <strong>Ham Türkçe Kaynak (TIIS):</strong>{' '}
            <span data-testid="intended-use-raw-tr" className="font-mono">{sdWs.intended_use_info?.raw_tr || 'TBD'}</span>
          </div>
          <div>
            <strong>Nihai Çalışma Planı İngilizce Kaynak:</strong>{' '}
            <span data-testid="intended-use-plan-en" className="font-mono">{sdWs.intended_use_info?.plan_en || 'Plan bağlanmadı (TBD)'}</span>
          </div>
        </div>
        {sdWs.intended_use_info?.suggested_en && (
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] p-2.5 text-xs">
            <div>
              <strong>İngilizce Öneri:</strong> <em>{sdWs.intended_use_info.suggested_en}</em>
            </div>
            <button
              type="button"
              data-testid="approve-suggestion-intended_use_en"
              onClick={() =>
                applySdPreset({
                  intended_use_en: {
                    value: sdWs.intended_use_info.suggested_en,
                    basis:
                      sdWs.intended_use_info.plan_en && sdWs.intended_use_info.plan_en !== 'TBD'
                        ? `${sdWs.study_plan_filename || 'Nihai Çalışma Planı'} Bölüm 5.1 Intended Use`
                        : 'TIIS Türkçe kullanım amacı kaydının SD onaylı İngilizce karşılığı',
                  },
                })
              }
              className="rounded-md border border-[#D6BBFB] bg-white px-2.5 py-1 font-semibold text-[#6941C6] hover:bg-[#F4EBFF]"
            >
              İngilizce Öneriyi Onayla
            </button>
          </div>
        )}
        <div className="mt-2.5 grid gap-2.5 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Rapora Yazılacak İngilizce Intended Use</label>
            <input
              data-testid="sd-input-intended_use_en"
              className={inputClass}
              value={sdDraft.intended_use_en?.value || ''}
              onChange={(e) => changeSdField('intended_use_en', 'value', e.target.value)}
              placeholder="The syringe is intended for use during the PRP procedure."
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Dayanak / Kaynak</label>
            <input
              data-testid="sd-basis-intended_use_en"
              className={inputClass}
              value={sdDraft.intended_use_en?.basis || ''}
              onChange={(e) => changeSdField('intended_use_en', 'basis', e.target.value)}
              placeholder="Nihai Çalışma Planı Bölüm 5.1 veya TIIS SD İngilizce Onayı"
            />
          </div>
        </div>
        {renderSdAuditMeta('intended_use_en')}
      </div>

      <div data-sd-field="study_initiation_date" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
        <div className="font-semibold text-[#101828]">
          3. Bölüm 4 (Table 7) & Bölüm 2 — Study Initiation Date, Study Completion Date ve SD İmza Tarihi
        </div>
        {(sdWs.initiation_date_candidates || []).length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {sdWs.initiation_date_candidates.map((c, idx) => (
              <button
                key={idx}
                type="button"
                data-testid={`select-init-date-${idx}`}
                onClick={() =>
                  applySdPreset({
                    study_initiation_date: { value: c.date, basis: c.source },
                  })
                }
                className="rounded-md border border-[#D0D5DD] bg-[#F9FAFB] px-2.5 py-1 text-xs font-semibold text-[#344054] hover:bg-[#F2F4F7]"
              >
                {c.date} ({c.source}) Seç
              </button>
            ))}
          </div>
        )}
        <div className="mt-2.5 grid gap-2.5 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Study Initiation Date (Plan SD İmza Tarihi)</label>
            <input
              data-testid="sd-input-study_initiation_date"
              className={inputClass}
              value={sdDraft.study_initiation_date?.value || ''}
              onChange={(e) => changeSdField('study_initiation_date', 'value', e.target.value)}
              placeholder="GG.AA.YYYY (Örn. 15.09.2026)"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Initiation Date Dayanağı</label>
            <input
              data-testid="sd-basis-study_initiation_date"
              className={inputClass}
              value={sdDraft.study_initiation_date?.basis || ''}
              onChange={(e) => changeSdField('study_initiation_date', 'basis', e.target.value)}
              placeholder="Nihai Çalışma Planı Bölüm 25 SD İmza Kaydı"
            />
          </div>
        </div>
        {renderSdAuditMeta('study_initiation_date')}

        <div data-sd-field="study_completion_date" className="mt-3 grid gap-2.5 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Study Completion Date (Nihai Rapor SD İmza Tarihi)</label>
            <input
              data-testid="sd-input-study_completion_date"
              className={inputClass}
              value={sdDraft.study_completion_date?.value || ''}
              onChange={(e) => changeSdField('study_completion_date', 'value', e.target.value)}
              placeholder="Taslakta boş/TBD bırakılabilir"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Completion Date Dayanağı</label>
            <input
              data-testid="sd-basis-study_completion_date"
              className={inputClass}
              value={sdDraft.study_completion_date?.basis || ''}
              onChange={(e) => changeSdField('study_completion_date', 'basis', e.target.value)}
              placeholder="Nihai Rapor (Final Study Report) SD İmza Kaydı"
            />
          </div>
        </div>
        {renderSdAuditMeta('study_completion_date')}

        <div data-sd-field="sd_signature_date" className="mt-3 grid gap-2.5 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Bölüm 2 (Table 1) — SD Beyan İmza Tarihi</label>
            <input
              data-testid="sd-input-sd_signature_date"
              className={inputClass}
              value={sdDraft.sd_signature_date?.value || ''}
              onChange={(e) => changeSdField('sd_signature_date', 'value', e.target.value)}
              placeholder="Taslakta boş/TBD bırakılabilir"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">SD Beyan İmza Dayanağı</label>
            <input
              data-testid="sd-basis-sd_signature_date"
              className={inputClass}
              value={sdDraft.sd_signature_date?.basis || ''}
              onChange={(e) => changeSdField('sd_signature_date', 'basis', e.target.value)}
              placeholder="Bölüm 2 SD GLP Uyum Beyanı İmza Kaydı"
            />
          </div>
        </div>
        {renderSdAuditMeta('sd_signature_date')}
      </div>

      <div data-sd-field="prep_hours_before_dosing" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
        <div className="font-semibold text-[#101828]">
          4. Bölüm 10.5 — Tıraş–Uygulama Aralığı (Preparation of animals) & Bölüm 10.3 — Ekstrakt Kullanım Süresi
        </div>
        <div className="mt-2 rounded-lg bg-[#F9FAFB] p-2.5 text-xs text-[#475467]">
          <div>
            <strong>FM.219 Kırpma Kayıtları:</strong>{' '}
            {(sdWs.prep_interval_info?.clipping_records || []).join(' · ') || 'FM.219 yüklenmedi'}
          </div>
          <div>
            <strong>FM.219 Uygulama Tarihi:</strong> {sdWs.prep_interval_info?.dosing_date || 'TBD'}
            {' · '}<strong>Hesaplanan Öneri:</strong> {sdWs.prep_interval_info?.suggested_hours || 'Fiilî uygulama saati bekleniyor (TBD)'}
          </div>
        </div>
        <div className="mt-2.5 grid gap-2.5 sm:grid-cols-3">
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Fiilî Uygulama Saati (Opsiyonel)</label>
            <input
              data-testid="sd-input-dosing_clock_time"
              className={inputClass}
              value={sdDraft.dosing_clock_time?.value || ''}
              onChange={(e) => changeSdField('dosing_clock_time', 'value', e.target.value)}
              placeholder="Örn. 09:10"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Bölüm 10.5 Tıraş–Uygulama Süresi</label>
            <input
              data-testid="sd-input-prep_hours_before_dosing"
              className={inputClass}
              value={sdDraft.prep_hours_before_dosing?.value || ''}
              onChange={(e) => changeSdField('prep_hours_before_dosing', 'value', e.target.value)}
              placeholder="Örn. 17 hours"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-[#344054] mb-1">Tıraş–Uygulama Süresi Dayanağı</label>
            <input
              data-testid="sd-basis-prep_hours_before_dosing"
              className={inputClass}
              value={sdDraft.prep_hours_before_dosing?.basis || ''}
              onChange={(e) => {
                changeSdField('prep_hours_before_dosing', 'basis', e.target.value);
                changeSdField('dosing_clock_time', 'basis', e.target.value);
              }}
              placeholder="FM.219 kırpma saati ve uygulama kaydı"
            />
          </div>
        </div>
        {renderSdAuditMeta('prep_hours_before_dosing')}

        <div data-sd-field="extract_usage_window" className="mt-3 border-t border-[#EAECF0] pt-3">
          <div className="text-xs text-[#475467]">
            <strong>Bölüm 10.3 Ekstraksiyon Bitişi (FM.225):</strong>{' '}
            {sdWs.extract_usage_info?.extraction_end_date || 'TBD'} {sdWs.extract_usage_info?.extraction_end_time || ''}
          </div>
          <div className="mt-2 grid gap-2.5 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-[#344054] mb-1">Ekstrakt Kullanım Süresi (used within X of preparation)</label>
              <input
                data-testid="sd-input-extract_usage_window"
                className={inputClass}
                value={sdDraft.extract_usage_window?.value || ''}
                onChange={(e) => changeSdField('extract_usage_window', 'value', e.target.value)}
                placeholder="Örn. 24 minutes"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-[#344054] mb-1">Ekstrakt Kullanım Süresi Dayanağı</label>
              <input
                data-testid="sd-basis-extract_usage_window"
                className={inputClass}
                value={sdDraft.extract_usage_window?.basis || ''}
                onChange={(e) => changeSdField('extract_usage_window', 'basis', e.target.value)}
                placeholder="FM.225 bitiş saati ve uygulama saati kaydı"
              />
            </div>
          </div>
          {renderSdAuditMeta('extract_usage_window')}
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div data-sd-field="positive_control" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
          <div className="font-semibold text-[#101828]">5. Bölüm 6.3 — Pozitif Kontrol Çalışması</div>
          <div className="mt-2.5 space-y-2.5">
            <div>
              <label className="block text-xs font-medium text-[#344054] mb-1">Pozitif Kontrol Çalışma Kodu</label>
              <input
                data-testid="sd-input-positive_control_study_code"
                className={inputClass}
                value={sdDraft.positive_control_study_code?.value || ''}
                onChange={(e) => changeSdField('positive_control_study_code', 'value', e.target.value)}
                placeholder="Örn. GLP2026-022"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="block text-xs font-medium text-[#344054] mb-1">Tamamlanma Tarihi</label>
                <input
                  data-testid="sd-input-positive_control_completion_date"
                  className={inputClass}
                  value={sdDraft.positive_control_completion_date?.value || ''}
                  onChange={(e) => changeSdField('positive_control_completion_date', 'value', e.target.value)}
                  placeholder="GG.AA.YYYY"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-[#344054] mb-1">Ortalama Skor</label>
                <input
                  data-testid="sd-input-positive_control_mean_score"
                  className={inputClass}
                  value={sdDraft.positive_control_mean_score?.value || ''}
                  onChange={(e) => changeSdField('positive_control_mean_score', 'value', e.target.value)}
                  placeholder="Örn. 4.18"
                />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-[#344054] mb-1">Pozitif Kontrol Dayanağı</label>
              <input
                data-testid="sd-basis-positive_control"
                className={inputClass}
                value={sdDraft.positive_control_study_code?.basis || ''}
                onChange={(e) => {
                  changeSdField('positive_control_study_code', 'basis', e.target.value);
                  changeSdField('positive_control_completion_date', 'basis', e.target.value);
                  changeSdField('positive_control_mean_score', 'basis', e.target.value);
                }}
                placeholder="Nihai Çalışma Planı Bölüm 5.3 / Rapor Kaydı"
              />
            </div>
          </div>
          {renderSdAuditMeta('positive_control_study_code')}
        </div>

        <div data-sd-field="study_plan_amendment" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
          <div className="font-semibold text-[#101828]">6. Bölüm 17 — Çalışma Planı Değişikliği (Amendment)</div>
          <div className="mt-2">
            <button
              type="button"
              data-testid="confirm-no-amendments-btn"
              onClick={() =>
                applySdPreset({
                  no_study_plan_amendments_confirmed: {
                    value: 'true',
                    basis: 'Çalışma Direktörü (SD) plan değişikliği yapılmadığı teyidi',
                  },
                  study_plan_amendment: {
                    value: 'No amendments were made to the study plan.',
                    basis: 'Çalışma Direktörü (SD) plan değişikliği yapılmadığı teyidi',
                  },
                })
              }
              className="rounded-md border border-[#D0D5DD] bg-[#F9FAFB] px-2.5 py-1 text-xs font-semibold text-[#344054] hover:bg-[#F2F4F7]"
            >
              Değişiklik Yapılmadığını Teyit Et
            </button>
          </div>
          <div className="mt-2 space-y-2">
            <div>
              <label className="block text-xs font-medium text-[#344054] mb-1">Bölüm 17 Metni</label>
              <input
                data-testid="sd-input-study_plan_amendment"
                className={inputClass}
                value={sdDraft.study_plan_amendment?.value || ''}
                onChange={(e) => changeSdField('study_plan_amendment', 'value', e.target.value)}
                placeholder="No amendments were made to the study plan."
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-[#344054] mb-1">Dayanak</label>
              <input
                data-testid="sd-basis-study_plan_amendment"
                className={inputClass}
                value={sdDraft.study_plan_amendment?.basis || ''}
                onChange={(e) => changeSdField('study_plan_amendment', 'basis', e.target.value)}
                placeholder="Çalışma Direktörü (SD) inceleme teyidi"
              />
            </div>
          </div>
          {renderSdAuditMeta('study_plan_amendment')}

          <div data-sd-field="study_deviations" className="mt-3 border-t border-[#EAECF0] pt-3">
            <div className="font-semibold text-[#101828]">6b. Bölüm 18 — Çalışma Planından Sapmalar (Deviations)</div>
            <div className="mt-1.5">
              <button
                type="button"
                data-testid="confirm-no-deviations-btn"
                onClick={() =>
                  applySdPreset({
                    no_study_deviations_confirmed: {
                      value: 'true',
                      basis: 'Çalışma Direktörü (SD) çalışma süresince sapma görülmediği teyidi',
                    },
                    study_deviations: {
                      value: 'No deviations were observed during the Study period.',
                      basis: 'Çalışma Direktörü (SD) çalışma süresince sapma görülmediği teyidi',
                    },
                  })
                }
                className="rounded-md border border-[#D0D5DD] bg-[#F9FAFB] px-2.5 py-1 text-xs font-semibold text-[#344054] hover:bg-[#F2F4F7]"
              >
                Sapma Görülmediğini Teyit Et
              </button>
            </div>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              <input
                data-testid="sd-input-study_deviations"
                className={inputClass}
                value={sdDraft.study_deviations?.value || ''}
                onChange={(e) => changeSdField('study_deviations', 'value', e.target.value)}
                placeholder="No deviations were observed during the Study period."
              />
              <input
                data-testid="sd-basis-study_deviations"
                className={inputClass}
                value={sdDraft.study_deviations?.basis || ''}
                onChange={(e) => changeSdField('study_deviations', 'basis', e.target.value)}
                placeholder="Dayanak: Sapma kontrol teyidi"
              />
            </div>
            {renderSdAuditMeta('study_deviations')}
          </div>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div data-sd-field="monitoring_scientist" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
          <div className="font-semibold text-[#101828]">7. Bölüm 20 — Monitoring Scientist (Sponsor Temsilcisi)</div>
          <div className="mt-2.5 space-y-2">
            <input
              data-testid="sd-input-monitoring_scientist_name"
              className={inputClass}
              value={sdDraft.monitoring_scientist_name?.value || ''}
              onChange={(e) => changeSdField('monitoring_scientist_name', 'value', e.target.value)}
              placeholder="Ad Soyad"
            />
            <input
              data-testid="sd-input-monitoring_scientist_email"
              className={inputClass}
              value={sdDraft.monitoring_scientist_email?.value || ''}
              onChange={(e) => changeSdField('monitoring_scientist_email', 'value', e.target.value)}
              placeholder="E-posta"
            />
            <input
              data-testid="sd-input-monitoring_scientist_phone"
              className={inputClass}
              value={sdDraft.monitoring_scientist_phone?.value || ''}
              onChange={(e) => changeSdField('monitoring_scientist_phone', 'value', e.target.value)}
              placeholder="Telefon"
            />
            <input
              data-testid="sd-basis-monitoring_scientist"
              className={inputClass}
              value={sdDraft.monitoring_scientist_name?.basis || ''}
              onChange={(e) => {
                changeSdField('monitoring_scientist_name', 'basis', e.target.value);
                changeSdField('monitoring_scientist_email', 'basis', e.target.value);
                changeSdField('monitoring_scientist_phone', 'basis', e.target.value);
              }}
              placeholder="Dayanak: Nihai Çalışma Planı Bölüm 23"
            />
          </div>
          {renderSdAuditMeta('monitoring_scientist_name')}
        </div>

        <div data-sd-field="sd_contact" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
          <div className="font-semibold text-[#101828]">8. Bölüm 5 (Table 8) — SD İletişimi & Doğrulanmış Çalışma Personeli</div>
          <div className="mt-2.5 space-y-2">
            <div className="grid grid-cols-2 gap-2">
              <input
                data-testid="sd-input-sd_phone"
                className={inputClass}
                value={sdDraft.sd_phone?.value || ''}
                onChange={(e) => changeSdField('sd_phone', 'value', e.target.value)}
                placeholder="SD Telefon"
              />
              <input
                data-testid="sd-input-sd_email"
                className={inputClass}
                value={sdDraft.sd_email?.value || ''}
                onChange={(e) => changeSdField('sd_email', 'value', e.target.value)}
                placeholder="SD E-posta"
              />
            </div>
            <div data-sd-field="study_personnel_names">
              <input
                data-testid="sd-input-study_personnel_names"
                className={inputClass}
                value={sdDraft.study_personnel_names?.value || ''}
                onChange={(e) => changeSdField('study_personnel_names', 'value', e.target.value)}
                placeholder="Fiilen çalışan personel ad(lar)ı"
              />
            </div>
            <input
              data-testid="sd-basis-study_personnel_names"
              className={inputClass}
              value={sdDraft.study_personnel_names?.basis || sdDraft.sd_phone?.basis || ''}
              onChange={(e) => {
                changeSdField('study_personnel_names', 'basis', e.target.value);
                changeSdField('sd_phone', 'basis', e.target.value);
                changeSdField('sd_email', 'basis', e.target.value);
              }}
              placeholder="Dayanak: FM.225 / FM.084 uygulayıcı imza kaydı ve SD profili"
            />
          </div>
          {renderSdAuditMeta('study_personnel_names')}
        </div>
      </div>

      <div data-sd-field="water_analysis_applicable" className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm">
        <div data-sd-field="feed_analysis_applicable">
          <div className="font-semibold text-[#101828]">9. Çizimler ve Ekler (Figure-1, Appendix-2 Su Analizi, Appendix-3 Yem Analizi)</div>
          <div className="mt-2.5 grid gap-2.5 sm:grid-cols-3 text-xs">
            <div className="rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] p-2.5 text-[#067647]">
              <strong>Figure-1 (Table 13):</strong> Mevcut (Arrangement of the Injection Sites — ISO 10993-23)
            </div>
            <div className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-2.5">
              <label className="flex items-center gap-2 font-semibold text-[#344054]">
                <input
                  type="checkbox"
                  data-testid="sd-checkbox-water_analysis_applicable"
                  checked={sdDraft.water_analysis_applicable?.value === 'true'}
                  onChange={(e) => changeSdField('water_analysis_applicable', 'value', e.target.checked ? 'true' : 'false')}
                />
                Appendix-2: Su Analizi Raporunu Ekle
              </label>
              <input
                data-testid="sd-basis-water_analysis_applicable"
                className={`${inputClass} mt-1.5`}
                value={sdDraft.water_analysis_applicable?.basis || ''}
                onChange={(e) => changeSdField('water_analysis_applicable', 'basis', e.target.value)}
                placeholder="Dayanak: Su analizi raporu tarih/geçerlilik teyidi"
              />
            </div>
            <div className="rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-2.5">
              <label className="flex items-center gap-2 font-semibold text-[#344054]">
                <input
                  type="checkbox"
                  data-testid="sd-checkbox-feed_analysis_applicable"
                  checked={sdDraft.feed_analysis_applicable?.value === 'true'}
                  onChange={(e) => changeSdField('feed_analysis_applicable', 'value', e.target.checked ? 'true' : 'false')}
                />
                Appendix-3: Yem Analizi Raporunu Ekle
              </label>
              <input
                data-testid="sd-basis-feed_analysis_applicable"
                className={`${inputClass} mt-1.5`}
                value={sdDraft.feed_analysis_applicable?.basis || ''}
                onChange={(e) => changeSdField('feed_analysis_applicable', 'basis', e.target.value)}
                placeholder="Dayanak: Yem analizi sertifikası lot/geçerlilik teyidi"
              />
            </div>
          </div>
          {renderSdAuditMeta('water_analysis_applicable')}
          {renderSdAuditMeta('feed_analysis_applicable')}
        </div>
      </div>

      <div className="rounded-xl border border-[#EAECF0] bg-white p-4 text-sm space-y-3">
        <div className="font-semibold text-[#101828]">10. Bilimsel Yorum ve Sonuç Doğrulama Alanları</div>
        {[
          {
            key: 'sd_mortality_clinical_interpretation',
            title: 'Bölüm 13.1 & 13.2 — Mortalite ve Klinik Gözlem Yorumu (FM.090 / FM.091)',
            defaultBasis: 'FM.090 ve FM.091 doğrulanmış klinik gözlem kayıtları SD bilimsel değerlendirmesi',
          },
          {
            key: 'sd_body_weight_interpretation',
            title: 'Bölüm 13.3 — Vücut Ağırlığı Değişimi Fizyolojik Yorumu (FM.084)',
            defaultBasis: 'FM.084 doğrulanmış tartım tablosu SD fizyolojik değerlendirmesi',
          },
          {
            key: 'sd_dermal_toxicological_interpretation',
            title: `Bölüm 13.4 — Dermal Gözlem Toksikolojik Yorumu (Polar: ${sdWs.skin_scores_summary?.final_polar_score ?? 'TBD'} [${sdWs.skin_scores_summary?.polar_interpretation ?? 'TBD'}] / Non-polar: ${sdWs.skin_scores_summary?.final_nonpolar_score ?? 'TBD'} [${sdWs.skin_scores_summary?.nonpolar_interpretation ?? 'TBD'}])`,
            defaultBasis: 'FM.180 ve FM.177 doğrulanmış dermal skorların ISO 10993-23 kriterine göre SD değerlendirmesi',
          },
          {
            key: 'sd_conclusion_verification',
            title: 'Bölüm 15 — Conclusion (Nihai Sonuç Yargısı SD Doğrulaması)',
            defaultBasis: 'Bölüm 15 Nihai Sonuç yargısının doğrulanmış Polar ve Non-polar skorlarla SD onayı',
          },
        ].map(({ key, title, defaultBasis }) => {
          const rec = savedSdFields[key] || {};
          const suggested = rec.suggested_value || '';
          return (
            <div key={key} data-sd-field={key} className="rounded-lg border border-[#EAECF0] p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-[#101828]">{title}</span>
                {suggested && (
                  <button
                    type="button"
                    data-testid={`approve-suggestion-${key}`}
                    onClick={() =>
                      applySdPreset({
                        [key]: {
                          value: suggested,
                          basis: sdDraft[key]?.basis || defaultBasis,
                        },
                      })
                    }
                    className="rounded-md border border-[#D6BBFB] bg-[#F9F5FF] px-2.5 py-1 text-xs font-semibold text-[#6941C6] hover:bg-[#F4EBFF]"
                  >
                    Öneriyi Onayla ve Kopyala
                  </button>
                )}
              </div>
              {suggested && (
                <div className="mt-1.5 rounded-md bg-[#F9FAFB] p-2 text-xs text-[#475467]">
                  <strong>Kaynak Veriye Dayalı Öneri:</strong> <em>{suggested}</em>
                </div>
              )}
              <div className="mt-2 grid gap-2 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <textarea
                    rows={2}
                    data-testid={`sd-input-${key}`}
                    className={inputClass}
                    value={sdDraft[key]?.value || ''}
                    onChange={(e) => changeSdField(key, 'value', e.target.value)}
                    placeholder="Çalışma Direktörü bilimsel yorumu / doğrulaması"
                  />
                </div>
                <div>
                  <input
                    data-testid={`sd-basis-${key}`}
                    className={inputClass}
                    value={sdDraft[key]?.basis || ''}
                    onChange={(e) => changeSdField(key, 'basis', e.target.value)}
                    placeholder="Dayanak (Zorunlu)"
                  />
                </div>
              </div>
              {renderSdAuditMeta(key)}
            </div>
          );
        })}
      </div>

      <div className="flex flex-wrap items-center justify-end gap-3 pt-1">
        {sdDirty && (
          <span className="text-xs font-medium text-[#B54708]">
            Kaydedilmemiş değişiklikler var.
          </span>
        )}
        <button
          type="button"
          data-testid="sd-workspace-save-btn"
          disabled={saving}
          onClick={saveSdWorkspace}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] px-4 py-2 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-50"
        >
          <Save className="h-3.5 w-3.5" />
          {saving ? 'Kaydediliyor…' : 'SD Alanlarını Kaydet'}
        </button>
      </div>
    </div>
  );
}
