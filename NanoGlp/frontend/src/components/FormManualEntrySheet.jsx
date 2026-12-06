import React, { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, AlertTriangle, Clock, Save, ArrowLeft, Lock } from 'lucide-react';
import * as apiModule from '../services/api';
import { batchSaveManualRawEntries, extractError } from '../services/api';
import * as authModule from '../state/AuthContext';
import {
  clearSessionDraft,
  getTokenUserId,
  readSessionDraft,
  saveSessionDraft,
  setUnsavedWork,
} from '../utils/unsavedWorkGuard';

const UI_PILL_STYLE = {
  Planlandı: 'bg-[#F9FAFB] text-[#475467] border-[#EAECF0]',
  'Giriş Bekliyor': 'bg-[#EFF8FF] text-[#175CD3] border-[#B2DDFF]',
  Gecikti: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA]',
  'Tarama Bekliyor': 'bg-[#F9FAFB] text-[#344054] border-[#D0D5DD]',
  'İnceleme Bekliyor': 'bg-[#F9F5FF] text-[#6941C6] border-[#D6BBFB]',
  'Düzeltmeye İade Edildi': 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA]',
  'Yeniden Tarama Bekliyor': 'bg-[#FFFAEB] text-[#B54708] border-[#FEDF89]',
  'Kâğıt Düzeltme Süreci': 'bg-[#FFFAEB] text-[#B54708] border-[#FEDF89]',
  Doğrulandı: 'bg-[#ECFDF3] text-[#027A48] border-[#ABEFC6]',
};


export default function FormManualEntrySheet({
  studyId,
  studyCode,
  formCode,
  formTitle,
  pageKey,
  pageLabel,
  stepId = null,
  plannedDate = null,
  slots = [],
  onSaved,
  onClose,
  onDirtyChange,
}) {
  const slotsSignature = slots
    .map(
      (s) =>
        `${s.page_key || ''}|${s.row_key}|${s.field_key}|${s.manual_entry?.current_version ?? 0}|${s.manual_entry?.value ?? ''}`
    )
    .join(';;');

  const initialValues = useMemo(() => {
    const init = {};
    for (const s of slots) {
      const k = `${s.row_key}::${s.field_key}`;
      init[k] = s.manual_entry?.value ?? '';
    }
    return init;

  }, [slotsSignature]);

  const authCtx = authModule.useOptionalAuth ? authModule.useOptionalAuth() : null;
  const authUserId = authCtx?.user?.id ?? null;
  const draftKey = authUserId != null && studyId
    ? `nanoglp_draft_manual:u${authUserId}:${studyId}:${formCode}:${pageKey}`
    : '';
  const [values, setValues] = useState(initialValues);
  const [reasons, setReasons] = useState({});
  const [draftRestored, setDraftRestored] = useState(false);
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const saved = draftKey && authUserId != null ? readSessionDraft(draftKey, authUserId) : null;
    if (saved && saved.values && typeof saved.values === 'object') {
      setValues({ ...initialValues, ...saved.values });
      setReasons(saved.reasons && typeof saved.reasons === 'object' ? saved.reasons : {});
      setDraftRestored(true);
    } else {
      setValues(initialValues);
      setReasons({});
      setDraftRestored(false);
    }
  }, [slotsSignature, initialValues, draftKey, authUserId]);

  const isDirty = useMemo(() => {
    for (const s of slots) {
      const k = `${s.row_key}::${s.field_key}`;
      if (String(values[k] ?? '').trim() !== String(initialValues[k] ?? '').trim()) {
        return true;
      }
      if (String(reasons[k] ?? '').trim().length > 0) {
        return true;
      }
    }
    return false;
  }, [slots, values, initialValues, reasons]);

  useEffect(() => {
    if (onDirtyChange) onDirtyChange(isDirty);
    if (!draftKey || authUserId == null) return;
    setUnsavedWork(draftKey, isDirty);
    if (isDirty) {
      saveSessionDraft(draftKey, { values, reasons }, authUserId);
    } else {
      clearSessionDraft(draftKey);
    }
  }, [isDirty, onDirtyChange, draftKey, authUserId, values, reasons]);

  useEffect(() => {
    return () => {
      if (onDirtyChange) onDirtyChange(false);
      if (draftKey) setUnsavedWork(draftKey, false);
    };
  }, [onDirtyChange, draftKey]);


  const groupedRows = useMemo(() => {
    const order = [];
    const map = {};
    for (const sl of slots) {
      if (!map[sl.row_key]) {
        map[sl.row_key] = { row_key: sl.row_key, row_label: sl.row_label, fields: [] };
        order.push(map[sl.row_key]);
      }
      map[sl.row_key].fields.push(sl);
    }
    return order;
  }, [slots]);

  const entryBlockReason = useMemo(() => {
    const blockedSlot = slots.find((s) => s.entry_blocked && s.entry_block_reason);
    return blockedSlot ? blockedSlot.entry_block_reason : '';
  }, [slots]);

  const sharedBatchError = useMemo(() => {
    const errs = result?.errors || [];
    if (errs.length <= 1) return '';
    const uniqueMsgs = Array.from(new Set(errs.map((e) => String(e.error || '').trim()).filter(Boolean)));
    return uniqueMsgs.length === 1 ? uniqueMsgs[0] : '';
  }, [result]);

  const errorByKey = useMemo(() => {
    if (sharedBatchError) return {};
    const m = {};
    for (const e of result?.errors || []) {
      m[`${e.row_key}::${e.field_key}`] = e.error;
    }
    return m;
  }, [result, sharedBatchError]);

  const savedByKey = useMemo(() => {
    const m = {};
    for (const s of result?.saved || []) {
      m[`${s.row_key}::${s.field_key}`] = s;
    }
    return m;
  }, [result]);

  const missingSet = useMemo(() => {
    const st = new Set();
    for (const m of result?.missing_required || []) {
      st.add(`${m.row_key}::${m.field_key}`);
    }
    return st;
  }, [result]);

  const handleSave = async (e) => {
    e.preventDefault();
    if (saving || entryBlockReason) return;
    setSaving(true);
    setError('');
    setResult(null);
    try {
      if (authUserId != null && typeof localStorage !== 'undefined') {
        const activeSub = getTokenUserId(localStorage.getItem(apiModule.TOKEN_STORAGE_KEY || 'nanolab_glp_jwt'));
        if (activeSub && activeSub !== String(authUserId)) {
          setError('Aktif oturum başka bir kullanıcıya geçtiği için kayıt güvenlik nedeniyle durduruldu.');
          return;
        }
      }
      await apiModule.ensureFreshSsoToken?.(300, authUserId);
      const items = slots.map((sl) => {
        const k = `${sl.row_key}::${sl.field_key}`;
        return {
          page_key: sl.page_key || pageKey,
          row_key: sl.row_key,
          field_key: sl.field_key,
          raw_value: String(values[k] ?? '').trim(),
          unit: sl.unit || null,
          expected_version: sl.manual_entry?.current_version ?? null,
          reason: String(reasons[k] ?? '').trim() || null,
        };
      });
      const { data } = await batchSaveManualRawEntries(
        studyId,
        {
          form_code: formCode,
          page_key: pageKey,
          step_id: stepId,
          items,
        },
        authUserId
      );
      if (draftKey) {
        clearSessionDraft(draftKey);
        setUnsavedWork(draftKey, false);
      }
      setDraftRestored(false);
      setResult(data);
      if (onSaved) onSaved(data);
    } catch (err) {
      const detail = err?.response?.data?.detail;
      if (detail && typeof detail === 'object' && detail.message) {
        setError(detail.message);
      } else {
        setError(extractError(err, 'Kayıt gönderilemedi.'));
      }
    } finally {
      setSaving(false);
    }
  };

  const renderInput = (sl) => {
    const k = `${sl.row_key}::${sl.field_key}`;
    const val = values[k] ?? '';
    const hasErr = Boolean(errorByKey[k]);
    const isMissing = missingSet.has(k) && !val;
    const isDisabled = Boolean(entryBlockReason) || saving;
    const baseCls = `w-full rounded-lg border px-2.5 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-[#7F56D9]/20 focus:border-[#7F56D9] disabled:bg-[#F2F4F7] disabled:text-[#667085] disabled:cursor-not-allowed ${
      hasErr
        ? 'border-[#F04438] bg-[#FEF3F2]'
        : isMissing
        ? 'border-[#F79009] bg-[#FFFAEB]'
        : 'border-[#D0D5DD] bg-white'
    }`;

    if ((sl.value_type === 'enum' || sl.value_type === 'score_0_4') && Array.isArray(sl.options) && sl.options.length > 0) {
      return (
        <select
          disabled={isDisabled}
          data-testid={`manual-input-${sl.row_key}-${sl.field_key}`}
          value={val}
          onChange={(e) => setValues((p) => ({ ...p, [k]: e.target.value }))}
          className={baseCls}
        >
          <option value="">Seçiniz…</option>
          {sl.options.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      );
    }

    return (
      <input
        type="text"
        disabled={isDisabled}
        inputMode={sl.value_type === 'number' || sl.value_type === 'integer' ? 'decimal' : 'text'}
        data-testid={`manual-input-${sl.row_key}-${sl.field_key}`}
        placeholder={
                      sl.value_type === 'site_scores' ? '1–5. bölge: 0/1/0/0/0' :
                        sl.value_type === 'time_hhmm' ? 'HH:MM' :
                          sl.value_type === 'date_iso' ? 'GG.AA.YYYY' :
                            sl.unit ? `Değer (${sl.unit})` : 'Değer'
                    }
        value={val}
        onChange={(e) => setValues((p) => ({ ...p, [k]: e.target.value }))}
        className={`${baseCls} font-mono`}
      />
    );
  };

  return (
    <form
      onSubmit={handleSave}
      data-testid={`manual-entry-sheet-${formCode}-${pageKey}`}
      className="rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xs space-y-4 font-['Inter',sans-serif]"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#EAECF0] pb-3">
        {draftRestored && (
          <div
            data-testid="manual-entry-draft-restored-banner"
            className="w-full flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#FEDF89] bg-[#FFFAEB] px-3 py-2 text-xs text-[#B54708]"
          >
            <span>Kaydedilmemiş taslak verileriniz tarayıcı yedeklemesinden geri yüklendi; kontrol edip kaydedebilirsiniz.</span>
            <button
              type="button"
              onClick={() => {
                clearSessionDraft(draftKey);
                setValues(initialValues);
                setReasons({});
                setDraftRestored(false);
              }}
              className="font-semibold underline hover:text-[#93370D]"
            >
              Taslağı Temizle
            </button>
          </div>
        )}
        <div>
          <div className="flex flex-wrap items-center gap-2">
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                className="inline-flex items-center gap-1 rounded-md border border-[#D0D5DD] px-2 py-1 text-xs font-medium text-[#344054] hover:bg-[#F9FAFB]"
              >
                <ArrowLeft className="h-3.5 w-3.5" /> Geri
              </button>
            )}
            <span className="rounded-md bg-[#F9F5FF] px-2 py-0.5 font-mono text-xs font-semibold text-[#6941C6] border border-[#D6BBFB]">
              {studyCode}
            </span>
            <h3 className="text-sm font-semibold text-[#101828]">{formTitle}</h3>
          </div>
          <p className="mt-1 text-xs text-[#475467]">
            {pageLabel} · Planlanan tarih: <strong>{plannedDate || '—'}</strong> · Sisteme kayıt zamanı sunucu tarafından tesis saatine göre otomatik kaydedilir.
          </p>
        </div>

        <button
          type="submit"
          disabled={saving || Boolean(entryBlockReason)}
          data-testid="manual-sheet-save-btn"
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] px-4 py-2 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-45 disabled:cursor-not-allowed"
        >
          {entryBlockReason ? <Lock className="h-3.5 w-3.5" /> : <Save className="h-3.5 w-3.5" />}
          {saving ? 'Kaydediliyor…' : 'Kaydet'}
        </button>
      </div>

      {entryBlockReason && (
        <div
          data-testid="manual-sheet-entry-blocked"
          className="flex items-start gap-2.5 rounded-lg border border-[#FEDF89] bg-[#FFFAEB] px-3.5 py-3 text-xs text-[#B54708]"
        >
          <Lock className="h-4 w-4 shrink-0 mt-0.5" />
          <div>
            <div className="font-semibold text-[#93370D]">Veri girişi şu an kapalı</div>
            <p className="mt-0.5">{entryBlockReason}</p>
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2.5 text-xs font-medium text-[#B42318]">
          {error}
        </div>
      )}

      {result && (
        <div className="space-y-1.5">
          {result.saved_count > 0 && (
            <div
              data-testid="manual-sheet-saved-banner"
              className="flex items-center gap-2 rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] px-3.5 py-2 text-xs font-medium text-[#027A48]"
            >
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{result.saved_count} kayıt kaydedildi.</span>
            </div>
          )}
          {sharedBatchError ? (
            <div className="flex items-center gap-2 rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2 text-xs font-medium text-[#B42318]">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{sharedBatchError}</span>
            </div>
          ) : result.error_count > 0 ? (
            <div className="flex items-center gap-2 rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2 text-xs font-medium text-[#B42318]">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{result.error_count} satırda geçersiz değer var; lütfen kırmızı işaretli alanları kontrol edin.</span>
            </div>
          ) : null}
          {result.missing_required_count > 0 && (
            <div className="flex items-center gap-2 rounded-lg border border-[#FEDF89] bg-[#FFFAEB] px-3.5 py-2 text-xs font-medium text-[#B54708]">
              <Clock className="h-4 w-4 shrink-0" />
              <span>Bu formda boş bırakılmış {result.missing_required_count} zorunlu alan bulunuyor.</span>
            </div>
          )}
        </div>
      )}

      <div className="space-y-3">
        {groupedRows.map((grp) => (
          <div
            key={grp.row_key}
            className="rounded-lg border border-[#EAECF0] bg-[#FCFCFD] p-3.5 space-y-2.5"
          >
            <div className="text-xs font-semibold text-[#101828]">{grp.row_label}</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {grp.fields.map((sl) => {
                const k = `${sl.row_key}::${sl.field_key}`;
                const me = sl.manual_entry;
                const currentVal = String(values[k] ?? '').trim();
                const isModifiedExisting = Boolean(me && (currentVal !== me.value || me.entry_status === 'RETURNED'));
                const pillCls = UI_PILL_STYLE[sl.ui_status] || UI_PILL_STYLE['Giriş Bekliyor'];

                return (
                  <div key={k} className="space-y-1.5 rounded-lg border border-[#EAECF0] bg-white p-3">
                    <div className="flex items-center justify-between gap-2">
                      <label className="text-xs font-medium text-[#344054]">
                        {sl.field_label}
                        {sl.unit && <span className="ml-1 text-[#667085]">({sl.unit})</span>}
                        {sl.required && <span className="ml-0.5 text-[#D92D20]">*</span>}
                      </label>
                      <span className={`inline-flex rounded-full border px-2 py-0.5 text-[10px] font-medium ${pillCls}`}>
                        {sl.ui_status}
                      </span>
                    </div>

                    {renderInput(sl)}

                    {me && (
                      <div className="text-[11px] text-[#667085] space-y-0.5">
                        <div>
                          Sisteme kayıt: <strong className="text-[#344054]">{me.recorded_at_facility_display || me.facility_recorded_date}</strong>
                        </div>
                        {me.observed_date && (
                          <div>Ölçüm tarihi (doğrulanmış kaynak): {me.observed_date}</div>
                        )}
                        {me.is_late && (
                          <div className="font-semibold text-[#B54708]">Gecikmeli giriş (+{me.delay_days} gün)</div>
                        )}
                      </div>
                    )}

                    {sl.verification_status === 'RETURNED_TO_OPERATOR' && sl.active_verification?.reason && (
                      <div className="rounded border border-[#FECDCA] bg-[#FEF3F2] px-2 py-1 text-[11px] text-[#B42318]">
                        İade notu: {sl.active_verification.reason}
                      </div>
                    )}

                    {isModifiedExisting && (
                      <input
                        type="text"
                        placeholder="Düzeltme gerekçesi (zorunlu)"
                        value={reasons[k] || ''}
                        onChange={(e) => setReasons((p) => ({ ...p, [k]: e.target.value }))}
                        className="w-full rounded-md border border-[#D0D5DD] px-2 py-1 text-xs focus:border-[#7F56D9] focus:outline-none"
                      />
                    )}

                    {errorByKey[k] && <p className="text-[11px] font-medium text-[#B42318]">{errorByKey[k]}</p>}
                    {savedByKey[k] && (
                      <p className="text-[11px] font-medium text-[#027A48]">✓ Kaydedildi (v{savedByKey[k].version})</p>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </form>
  );
}
