import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileUp,
  FlaskConical,
  Info,
  Save,
  ShieldAlert,
} from 'lucide-react';
import {
  downloadCytotoxicityReferenceSource,
  extractError,
  getCytotoxicityReportData,
  getCytotoxicityWorkspace,
  saveCytotoxicityPlate,
  saveCytotoxicityReferenceForm,
  uploadCytotoxicityReferenceSource,
  uploadRawScanBatch,
} from '../services/api';

const PHASE_META = {
  POLAR: { label: 'Polar Faz (FM.244 s.2 / FM.245 s.1 / FM.246 s.2)', defaultMedium: 'MEM + %10 FBS' },
  APOLAR: { label: 'Apolar Faz (FM.244 s.1 / FM.245 s.2 / FM.246 s.1)', defaultMedium: 'Susam Yağı / Apolar Ortam' },
};

const CANONICAL_GROUP_COORDS = {
  BLANK_TOP: ['A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'A7', 'A8', 'A9', 'A10', 'A11', 'A12'],
  BLANK_BOTTOM: ['H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'H7', 'H8', 'H9', 'H10', 'H11', 'H12'],
  BLANK_LEFT: ['B1', 'C1', 'D1', 'E1', 'F1', 'G1'],
  BLANK_RIGHT: ['B12', 'C12', 'D12', 'E12', 'F12', 'G12'],
  EXTRACTION_MEDIUM: ['B2', 'C2', 'D2', 'E2', 'F2', 'G2'],
  POSITIVE_CONTROL: ['B3', 'C3', 'D3', 'E3', 'F3', 'G3'],
  NEGATIVE_CONTROL: ['B4', 'C4', 'D4', 'E4', 'F4', 'G4'],
  TEST_100: ['B5', 'C5', 'D5', 'E5', 'F5', 'G5'],
  TEST_50: ['B6', 'C6', 'D6', 'E6', 'F6', 'G6'],
  TEST_25: ['B7', 'C7', 'D7', 'E7', 'F7', 'G7'],
  TEST_12_5: ['B8', 'C8', 'D8', 'E8', 'F8', 'G8'],
};

const ORDERED_EDITOR_GROUPS = [
  { key: 'EXTRACTION_MEDIUM', label: 'Ekstraksiyon Besiyeri (%100 Referans)', hint: '6 kuyucuk (örn. 0.651, 0.651, ...)' },
  { key: 'POSITIVE_CONTROL', label: 'Pozitif Kontrol', hint: '6 kuyucuk' },
  { key: 'NEGATIVE_CONTROL', label: 'Negatif Kontrol', hint: '6 kuyucuk' },
  { key: 'TEST_100', label: 'Test Özütü %100', hint: '6 kuyucuk' },
  { key: 'TEST_50', label: 'Test Özütü %50', hint: '6 kuyucuk' },
  { key: 'TEST_25', label: 'Test Özütü %25', hint: '6 kuyucuk' },
  { key: 'TEST_12_5', label: 'Test Özütü %12,5', hint: '6 kuyucuk' },
  { key: 'BLANK_LEFT', label: 'Blank Sol Kenar', hint: '6 kuyucuk (B1–G1)' },
  { key: 'BLANK_RIGHT', label: 'Blank Sağ Kenar', hint: '6 kuyucuk (B12–G12)' },
  { key: 'BLANK_TOP', label: 'Blank Üst Kenar', hint: '12 kuyucuk (A1–A12)' },
  { key: 'BLANK_BOTTOM', label: 'Blank Alt Kenar', hint: '12 kuyucuk (H1–H12)' },
];

export function parsePlateWellTokens(rawInput) {
  const raw = String(rawInput || '').trim();
  if (!raw) return [];
  const out = [];
  for (const part of raw.split(/[\s;]+/)) {
    const cleaned = part.replace(/^,+|,+$/g, '').trim();
    if (!cleaned) continue;
    if (/^[+-]?\d+,\d+$/.test(cleaned)) {
      out.push(cleaned.replace(',', '.'));
    } else if (cleaned.includes(',')) {
      for (const sub of cleaned.split(',')) {
        const s = sub.trim();
        if (s) out.push(s);
      }
    } else {
      out.push(cleaned);
    }
  }
  return out;
}

function extractGroupInputsFromPlate(plate) {
  const out = {};
  for (const g of ORDERED_EDITOR_GROUPS) {
    const coords = plate?.group_map?.[g.key] || [];
    const vals = coords.map((c) => plate?.wells?.[c]).filter((v) => v != null && v !== '');
    out[g.key] = vals.join('; ');
  }
  return out;
}

export default function CytotoxicityWorkspace({ study, overview, canEdit, onSaved }) {
  const [phase, setPhase] = useState('POLAR');
  const [ws, setWs] = useState(null);
  const [reportData, setReportData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const [plateDate, setPlateDate] = useState('');
  const [wavelength, setWavelength] = useState('570');
  const [readerDevice, setReaderDevice] = useState('');
  const [extractionMedium, setExtractionMedium] = useState(PHASE_META.POLAR.defaultMedium);
  const [groupInputs, setGroupInputs] = useState(() => extractGroupInputsFromPlate(null));
  const [changeReason, setChangeReason] = useState('');

  const syncFormForPhase = useCallback((workspaceData, nextPhase) => {
    const p = workspaceData?.plates?.[nextPhase] || null;
    setPlateDate(p?.plate_date || '');
    setWavelength(String(p?.wavelength_nm || 570));
    setReaderDevice(p?.reader_device || '');
    setExtractionMedium(p?.extraction_medium || PHASE_META[nextPhase].defaultMedium);
    setGroupInputs(extractGroupInputsFromPlate(p));
    setChangeReason('');
  }, []);

  const loadWorkspace = useCallback(async (targetPhase = phase) => {
    if (!study?.id) return;
    setLoading(true);
    setError('');
    try {
      const [wsRes, repRes] = await Promise.all([
        getCytotoxicityWorkspace(study.id),
        getCytotoxicityReportData(study.id),
      ]);
      setWs(wsRes.data);
      setReportData(repRes.data);
      syncFormForPhase(wsRes.data, targetPhase);
    } catch (err) {
      setError(extractError(err, 'Sitotoksisite çalışma alanı yüklenemedi.'));
    } finally {
      setLoading(false);
    }
  }, [study?.id, phase, syncFormForPhase]);

  useEffect(() => {
    setWs(null);
    setReportData(null);
    setPhase('POLAR');
    setError('');
    setNotice('');
    loadWorkspace('POLAR');
  }, [study?.id]);

  const handlePhaseChange = (nextPhase) => {
    setPhase(nextPhase);
    setError('');
    setNotice('');
    syncFormForPhase(ws, nextPhase);
  };

  const handleSavePlate = async (e) => {
    e.preventDefault();
    setError('');
    setNotice('');
    const wells = {};
    const groupMap = {};

    for (const g of ORDERED_EDITOR_GROUPS) {
      const tokens = parsePlateWellTokens(groupInputs[g.key]);
      if (!tokens.length) continue;
      const baseCoords = CANONICAL_GROUP_COORDS[g.key];
      if (tokens.length > baseCoords.length) {
        setError(`${g.label} için en fazla ${baseCoords.length} kuyucuk girilebilir.`);
        return;
      }
      const usedCoords = [];
      tokens.forEach((tok, idx) => {
        const wid = baseCoords[idx];
        wells[wid] = tok;
        usedCoords.push(wid);
      });
      if (usedCoords.length) {
        groupMap[g.key] = usedCoords;
      }
    }

    const existingPlate = ws?.plates?.[phase];
    if (existingPlate && !changeReason.trim()) {
      setError('Mevcut plaka kaydını yeni sürüm (v2+) olarak güncellemek için düzeltme gerekçesi zorunludur.');
      return;
    }

    setBusy(`${phase} FM.244/FM.245/FM.246 elektronik plaka kaydediliyor…`);
    try {
      const res = await saveCytotoxicityPlate(study.id, phase, {
        plate_date: plateDate || null,
        wavelength_nm: parseInt(wavelength, 10) || 570,
        reader_device: readerDevice.trim() || null,
        extraction_medium: extractionMedium.trim() || null,
        wells,
        group_map: groupMap,
        change_reason: changeReason.trim() || null,
      });
      setWs(res.data);
      syncFormForPhase(res.data, phase);
      const repRes = await getCytotoxicityReportData(study.id);
      setReportData(repRes.data);
      setNotice(`${phase} plaka v${res.data.plates?.[phase]?.current_version || 1} kaydedildi ve FM.244/245/246 özetleri güncellendi.`);
      if (onSaved) onSaved();
    } catch (err) {
      setError(extractError(err, 'Plaka kaydedilemedi.'));
    } finally {
      setBusy('');
    }
  };

  const handleUploadFmScan = async (formCode, file) => {
    if (!file) return;
    setBusy(`${formCode} tarama PDF yükleniyor ve elektronik kayıtlarla karşılaştırılıyor…`);
    setError('');
    setNotice('');
    try {
      await uploadRawScanBatch(study.id, file, formCode);
      await loadWorkspace(phase);
      setNotice(`${formCode} taraması yüklendi; İnceleme Bekleyenler sekmesinden ikinci kişi doğrulamasını yapabilirsiniz.`);
      if (onSaved) onSaved();
    } catch (err) {
      setError(extractError(err, `${formCode} taraması yüklenemedi.`));
    } finally {
      setBusy('');
    }
  };

  if (loading && !ws) {
    return <div className="p-6 text-xs text-[#667085]">Sitotoksisite MTT çalışma alanı yükleniyor…</div>;
  }

  const activePlate = ws?.plates?.[phase] || null;
  const computed = activePlate?.computed || null;

  return (
    <div data-testid="cytotoxicity-workspace" className="space-y-4">
      {busy && <div className="rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] px-3.5 py-2 text-xs font-medium text-[#6941C6]">{busy}</div>}
      {error && <div role="alert" className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2 text-xs font-medium text-[#B42318]">{error}</div>}
      {notice && <div className="rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] px-3.5 py-2 text-xs font-medium text-[#027A48]">{notice}</div>}

      <div className="rounded-xl border border-[#FEDF89] bg-[#FFFAEB] p-3.5 text-xs text-[#93370D] space-y-1">
        <div className="font-semibold flex items-center gap-1.5">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>In Vitro Sitotoksisite — MTT (L929) Taslak / Test Modu ({ws?.template_code} · {ws?.template_version})</span>
        </div>
        <p>
          Polar ve Apolar plakalar ayrı kaydedilir. FM.244 absorbansı, FM.245 canlılığı (%100 besiyeri referansına göre, yuvarlanmamış ham ortalamalardan),
          FM.246 geçerliliği (blank kontrolü) temsil eder. Rapor yalnız onaylı elektronik kayıtlardan beslenir; OCR, FM taraması ile elektronik kaydı karşılaştırır.
        </p>
      </div>

      {/* Polar / Apolar Phase Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex rounded-lg border border-[#EAECF0] bg-[#F9FAFB] p-1 gap-1">
          {(['POLAR', 'APOLAR']).map((ph) => {
            const pRec = ws?.plates?.[ph];
            return (
              <button
                key={ph}
                type="button"
                data-testid={`cyto-phase-tab-${ph}`}
                onClick={() => handlePhaseChange(ph)}
                className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition flex items-center gap-1.5 ${
                  phase === ph ? 'bg-[#7F56D9] text-white shadow-xs' : 'text-[#475467] hover:bg-white'
                }`}
              >
                <FlaskConical className="h-3.5 w-3.5" />
                <span>{ph === 'POLAR' ? 'Polar Faz' : 'Apolar Faz'}</span>
                <span className={`rounded-full px-1.5 py-0.2 text-[10px] ${phase === ph ? 'bg-white/20 text-white' : 'bg-[#EAECF0] text-[#344054]'}`}>
                  {pRec ? `v${pRec.current_version}` : 'Boş'}
                </span>
              </button>
            );
          })}
        </div>

        {/* OCR Scan Uploads for FM.244 / FM.245 / FM.246 */}
        {canEdit && (
          <div className="flex flex-wrap items-center gap-1.5">
            {['FM244', 'FM245', 'FM246'].map((fc) => (
              <label
                key={fc}
                className="cursor-pointer inline-flex items-center gap-1 rounded-lg border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#344054] hover:bg-[#F9FAFB]"
              >
                <FileUp className="h-3.5 w-3.5 text-[#6941C6]" />
                <span>{fc.replace('FM', 'FM.')} Tarama Yükle</span>
                <input
                  type="file"
                  accept=".pdf"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    e.target.value = '';
                    handleUploadFmScan(fc, f);
                  }}
                />
              </label>
            ))}
          </div>
        )}
      </div>

      {/* FM.244 Electronic Absorbance Form */}
      <form onSubmit={handleSavePlate} className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-3.5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#F2F4F7] pb-2.5">
          <div>
            <h4 className="text-sm font-semibold text-[#101828]">
              FM.244 — {PHASE_META[phase].label}
            </h4>
            <p className="text-[11px] text-[#667085]">
              Kuyucuk ham absorbanslarını tam ondalık hassasiyetle girin (boşluk veya noktalı virgülle ayırarak; Türkçe virgül ondalık desteklenir, örn. 0,651; 0,652).
            </p>
          </div>
          {activePlate && (
            <span className="inline-flex rounded-full border border-[#ABEFC6] bg-[#ECFDF3] px-2.5 py-0.5 text-[11px] font-semibold text-[#027A48]">
              Elektronik Kayıt v{activePlate.current_version}
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
          <label className="block">
            <span className="font-medium text-[#344054]">Ölçüm Tarihi</span>
            <input
              type="date"
              disabled={!canEdit}
              value={plateDate}
              onChange={(e) => setPlateDate(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-2.5 py-1.5"
            />
          </label>
          <label className="block">
            <span className="font-medium text-[#344054]">Dalga Boyu (nm)</span>
            <input
              type="number"
              disabled={!canEdit}
              value={wavelength}
              onChange={(e) => setWavelength(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-2.5 py-1.5"
            />
          </label>
          <label className="block">
            <span className="font-medium text-[#344054]">Plaka Okuyucu Cihaz</span>
            <input
              type="text"
              disabled={!canEdit}
              placeholder="örn. ELx800"
              value={readerDevice}
              onChange={(e) => setReaderDevice(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-2.5 py-1.5"
            />
          </label>
          <label className="block">
            <span className="font-medium text-[#344054]">Ekstraksiyon Besiyeri (%100 Ref.)</span>
            <input
              type="text"
              disabled={!canEdit}
              value={extractionMedium}
              onChange={(e) => setExtractionMedium(e.target.value)}
              className="mt-1 w-full rounded-lg border border-[#D0D5DD] px-2.5 py-1.5"
            />
          </label>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
          {ORDERED_EDITOR_GROUPS.map((g) => (
            <label key={g.key} className="block rounded-lg border border-[#F2F4F7] bg-[#FCFCFD] p-2.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-[#101828]">{g.label}</span>
                <span className="text-[10px] text-[#667085]">{g.hint}</span>
              </div>
              <input
                type="text"
                disabled={!canEdit}
                data-testid={`cyto-input-${phase}-${g.key}`}
                value={groupInputs[g.key] || ''}
                onChange={(e) => setGroupInputs((prev) => ({ ...prev, [g.key]: e.target.value }))}
                placeholder="örn. 0.551, 0.551, 0.551, 0.552, 0.552, 0.552"
                className="mt-1 w-full rounded border border-[#D0D5DD] bg-white px-2.5 py-1.5 font-mono text-xs"
              />
            </label>
          ))}
        </div>

        {activePlate && canEdit && (
          <label className="block text-xs">
            <span className="font-semibold text-[#B54708]">Düzeltme Gerekçesi (v{activePlate.current_version + 1} için zorunlu)</span>
            <input
              type="text"
              value={changeReason}
              onChange={(e) => setChangeReason(e.target.value)}
              placeholder="Güncelleme nedenini yazın (değişen alanlarda ikinci kişi doğrulaması sıfırlanır)"
              className="mt-1 w-full rounded-lg border border-[#FEDF89] bg-[#FFFAEB] px-3 py-1.5 text-xs"
            />
          </label>
        )}

        {canEdit && (
          <div className="flex justify-end">
            <button
              type="submit"
              data-testid={`cyto-save-plate-${phase}`}
              disabled={Boolean(busy)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#7F56D9] px-4 py-2 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              <span>{phase === 'POLAR' ? 'Polar Plakayı Kaydet' : 'Apolar Plakayı Kaydet'}</span>
            </button>
          </div>
        )}
      </form>

      {/* FM.245 Viability & FM.246 Validity (Strictly Separate Panels) */}
      {computed && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div data-testid={`cyto-fm245-panel-${phase}`} className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-2.5 shadow-xs">
            <div className="flex items-center justify-between">
              <h4 className="text-sm font-semibold text-[#101828]">FM.245 — Hücre Canlılığı (% Canlılık · {phase})</h4>
              <span className="text-[10px] font-semibold rounded-full border border-[#B2DDFF] bg-[#EFF8FF] px-2 py-0.5 text-[#175CD3]">
                Yuvarlanmamış Ham Ortalamadan
              </span>
            </div>
            <table className="w-full text-xs border-collapse">
              <thead>
                <tr className="border-b border-[#EAECF0] text-left text-[11px] text-[#667085]">
                  <th className="py-1.5">Grup</th>
                  <th className="py-1.5 text-right">Ort. OD (3dp)</th>
                  <th className="py-1.5 text-right">Canlılık %</th>
                </tr>
              </thead>
              <tbody>
                <tr className="border-b border-[#F2F4F7] bg-[#F9FAFB]">
                  <td className="py-1.5 font-medium text-[#344054]">Ekstraksiyon Besiyeri (Referans)</td>
                  <td className="py-1.5 text-right font-mono">{computed.fm245.extraction_medium_reference.mean_absorbance_3dp}</td>
                  <td className="py-1.5 text-right font-mono font-semibold text-[#027A48]">%100.00 (Ref.)</td>
                </tr>
                {Object.values(computed.fm245.groups).map((row) => (
                  <tr key={row.group_key} className="border-b border-[#F2F4F7]">
                    <td className="py-1.5 text-[#101828]">{row.label}</td>
                    <td className="py-1.5 text-right font-mono">{row.mean_absorbance_3dp}</td>
                    <td className={`py-1.5 text-right font-mono font-semibold ${'text-[#101828]'}`}>
                      %{row.viability_pct}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="text-[11px] text-[#475467] bg-[#F9FAFB] rounded-md p-2 border border-[#EAECF0]">
              <strong>%100 Ekstrakt Canlılığı:</strong>{' '}
              {computed.fm245.cytotoxicity_evaluation.primary_viability_pct == null
                ? 'Değerlendirilemedi — %100 ekstrakt ölçümü eksik.'
                : computed.fm245.cytotoxicity_evaluation.primary_viability_pct + '% · Eşik değerlendirmesi SOP.041 teyidini bekliyor.'}
            </p>
          </div>

          <div data-testid={`cyto-fm246-panel-${phase}`} className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-2.5 shadow-xs">
            <div className="flex items-center justify-between gap-2">
              <h4 className="text-sm font-semibold text-[#101828]">FM.246 — Geçerlilik & Blank Tanısı ({phase})</h4>
              <span className="text-[10px] font-semibold rounded-full border border-[#FEDF89] bg-[#FFFAEB] px-2 py-0.5 text-[#B54708]">
                SOP.041 Teyit Bekliyor
              </span>
            </div>
            <div className="space-y-1.5 text-xs text-[#344054]">
              <div className="flex justify-between rounded bg-[#F9FAFB] px-2.5 py-1.5 border border-[#EAECF0]">
                <span>Blank Ortalaması (Tüm Kuyular Eşit Ağırlık · n={computed.fm246.blank_well_count})</span>
                <strong className="font-mono">{computed.fm246.blank_all_wells_mean_3dp ?? '—'} OD</strong>
              </div>
              <div className="flex justify-between rounded bg-[#F9FAFB] px-2.5 py-1.5 border border-[#EAECF0]">
                <span>Blank Ortalaması (4 Kenar Grubu Eşit Ağırlık)</span>
                <strong className="font-mono">{computed.fm246.blank_four_edge_groups_mean_3dp ?? '—'} OD</strong>
              </div>
              <div className="flex justify-between rounded bg-[#F9FAFB] px-2.5 py-1.5 border border-[#EAECF0]">
                <span>Tüm blank ortalamasından sapma (taslak)</span>
                <div className="text-right tabular-nums">
                  {['left', 'right'].map((side) => {
                    const deviation = computed.fm246.edge_deviation_pct?.[side];
                    return (
                      <div key={side}>
                        {side === 'left' ? 'Sol' : 'Sağ'}{' · '}
                        Kuyu bazlı: {deviation?.all_wells == null ? '—' : deviation.all_wells + '%'}{' · '}
                        Dört kenar: {deviation?.four_edge_groups == null ? '—' : deviation.four_edge_groups + '%'}
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
            <p className="text-[11px] text-[#93370D] bg-[#FFFAEB] rounded-md p-2 border border-[#FEDF89]">
              <ShieldAlert className="h-3.5 w-3.5 inline mr-1" />
              {computed.fm246.note}
            </p>
          </div>
        </div>
      )}

      {/* Actionable Reference In Vitro Forms (FM.235–FM.243, FM.088, FM.027) */}
      {(ws?.reference_forms?.length || ws?.reference_forms_pending_confirmation?.length) > 0 && (
        <CytoReferenceFormsSection
          studyId={study.id}
          forms={ws.reference_forms?.length ? ws.reference_forms : ws.reference_forms_pending_confirmation}
          openDecisions={ws.open_decisions || []}
          canEdit={canEdit}
          onWorkspaceUpdated={(nextWs) => {
            setWs(nextWs);
            onSaved?.();
          }}
        />
      )}

      {/* Report Data Source Summary */}
      {reportData && (
        <div className="rounded-xl border border-[#EAECF0] bg-[#FCFCFD] p-3.5 text-xs text-[#475467] flex flex-wrap items-center justify-between gap-2">
          <div>
            <strong>Rapor Veri Beslemesi:</strong> Yalnız ikinci kişi tarafından doğrulanan elektronik kayıtlar (<code>is_verified=true</code>) aktarılır.
            Morfoloji durumu: <strong>{reportData.morphology?.status}</strong>.
          </div>
          <span className="inline-flex items-center gap-1 rounded-full border border-[#FEDF89] bg-[#FFFAEB] px-2.5 py-0.5 text-[11px] font-semibold text-[#B54708]">
            <CheckCircle2 className="h-3 w-3" /> Word Çıktısı Teyit Bekliyor (MTT &amp; Referans Veri Girişi Açık)
          </span>
        </div>
      )}
    </div>
  );
}

function CytoReferenceFormsSection({ studyId, forms, openDecisions, canEdit, onWorkspaceUpdated }) {
  const [expanded, setExpanded] = useState({});
  const [drafts, setDrafts] = useState({});
  const [reasons, setReasons] = useState({});
  const [busyCode, setBusyCode] = useState('');
  const [errByCode, setErrByCode] = useState({});
  const [okByCode, setOkByCode] = useState({});

  const toggle = (rf) => {
    setExpanded((prev) => ({ ...prev, [rf.form_code]: !prev[rf.form_code] }));
    setDrafts((prev) => (prev[rf.form_code] ? prev : { ...prev, [rf.form_code]: { ...(rf.fields || {}) } }));
  };

  const handleSave = async (rf) => {
    setBusyCode(rf.form_code);
    setErrByCode((prev) => ({ ...prev, [rf.form_code]: '' }));
    setOkByCode((prev) => ({ ...prev, [rf.form_code]: '' }));
    try {
      const { data } = await saveCytotoxicityReferenceForm(studyId, rf.form_code, {
        revision: rf.revision || 0,
        reason: reasons[rf.form_code] || '',
        fields: drafts[rf.form_code] || rf.fields || {},
      });
      setReasons((prev) => ({ ...prev, [rf.form_code]: '' }));
      setOkByCode((prev) => ({ ...prev, [rf.form_code]: `${rf.short_name} kaydedildi.` }));
      onWorkspaceUpdated(data);
    } catch (err) {
      setErrByCode((prev) => ({ ...prev, [rf.form_code]: extractError(err, 'Form kaydedilemedi.') }));
    } finally {
      setBusyCode('');
    }
  };

  const handleUpload = async (rf, file) => {
    if (!file) return;
    setBusyCode(rf.form_code);
    setErrByCode((prev) => ({ ...prev, [rf.form_code]: '' }));
    setOkByCode((prev) => ({ ...prev, [rf.form_code]: '' }));
    try {
      const { data } = await uploadCytotoxicityReferenceSource(
        studyId,
        rf.form_code,
        file,
        rf.revision || 0,
        reasons[rf.form_code] || ''
      );
      setReasons((prev) => ({ ...prev, [rf.form_code]: '' }));
      setOkByCode((prev) => ({ ...prev, [rf.form_code]: `${file.name} yüklendi.` }));
      onWorkspaceUpdated(data);
    } catch (err) {
      setErrByCode((prev) => ({ ...prev, [rf.form_code]: extractError(err, 'PDF yüklenemedi.') }));
    } finally {
      setBusyCode('');
    }
  };

  const handleDownload = async (rf) => {
    try {
      const res = await downloadCytotoxicityReferenceSource(studyId, rf.form_code, rf.source.digest);
      const url = URL.createObjectURL(res.data);
      const a = document.createElement('a');
      a.href = url;
      a.download = rf.source.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (err) {
      setErrByCode((prev) => ({ ...prev, [rf.form_code]: extractError(err, 'PDF indirilemedi.') }));
    }
  };

  return (
    <div data-testid="cyto-reference-forms" className="rounded-xl border border-[#EAECF0] bg-white p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="text-xs font-semibold text-[#101828] flex items-center gap-1.5">
          <Info className="h-3.5 w-3.5 text-[#6941C6]" />
          <span>In Vitro Destek ve Süreç Formları (FM.235–FM.243, FM.088, FM.027)</span>
        </div>
        <span className="text-[11px] text-[#667085]">
          Eşlenen alanlar dijital girilebilir; arşiv formları PDF olarak saklanır.
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        {forms.map((rf) => {
          const isOpen = Boolean(expanded[rf.form_code]);
          const isArchive = rf.storage_mode === 'ARCHIVE_SUPPORTING';
          const curDraft = drafts[rf.form_code] || rf.fields || {};
          return (
            <div
              key={rf.form_code}
              data-testid={`cyto-ref-card-${rf.form_code}`}
              className={`rounded-xl border p-3 space-y-2 ${isOpen ? 'md:col-span-2 border-[#D6BBFB] bg-[#FCFCFD]' : 'border-[#EAECF0] bg-white'}`}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <button
                    type="button"
                    onClick={() => toggle(rf)}
                    className="text-left font-semibold text-[#101828] hover:text-[#6941C6]"
                  >
                    {rf.label}
                  </button>
                  <div className="text-[11px] text-[#475467] mt-0.5">
                    <strong>Rapor Bölümü:</strong> {(rf.report_sections || []).join(' · ')}
                  </div>
                  <div className="text-[11px] text-[#667085] mt-0.5">
                    <strong>Etkilediği Aşama:</strong> {rf.stage_impact}
                  </div>
                </div>
                <span
                  className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                    isArchive
                      ? 'border-slate-300 bg-slate-100 text-slate-700'
                      : 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  }`}
                >
                  {isArchive ? 'Arşiv / Destek Belgesi' : 'Rapor Alanına Bağlı'}
                </span>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#475467] pt-1 border-t border-[#F2F4F7]">
                <span>
                  Dolu alan: <strong>{rf.filled_field_count || 0}/{rf.digital_fields_schema?.length || 0}</strong>
                  {' · '}
                  PDF: <strong>{rf.source ? `${rf.source.name} (${rf.source.count} s.)` : 'Yüklenmedi'}</strong>
                </span>
                <button
                  type="button"
                  onClick={() => toggle(rf)}
                  className="rounded-md border border-[#D0D5DD] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#344054] hover:bg-[#F9FAFB]"
                >
                  {isOpen ? 'Kapat' : canEdit ? 'Veri Gir / PDF Yükle' : 'İncele'}
                </button>
              </div>

              {rf.open_question && (
                <div className="rounded-md border border-[#FEDF89] bg-[#FFFAEB] px-2.5 py-1.5 text-[11px] text-[#93370D]">
                  <strong>Teyit Bekleyen Karar:</strong> {rf.open_question}
                </div>
              )}

              {errByCode[rf.form_code] && (
                <p className="rounded border border-[#FECDCA] bg-[#FEF3F2] px-2 py-1 text-[11px] text-[#B42318]">
                  {errByCode[rf.form_code]}
                </p>
              )}
              {okByCode[rf.form_code] && (
                <p className="rounded border border-[#ABEFC6] bg-[#ECFDF3] px-2 py-1 text-[11px] text-[#027A48]">
                  {okByCode[rf.form_code]}
                </p>
              )}

              {isOpen && (
                <div className="space-y-2.5 pt-2 border-t border-[#EAECF0]">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {(rf.digital_fields_schema || []).map((field) => (
                      <label key={field.key} className="block">
                        <span className="text-[11px] font-medium text-[#344054]">{field.label}</span>
                        <input
                          disabled={!canEdit || busyCode === rf.form_code}
                          value={curDraft[field.key] || ''}
                          onChange={(e) =>
                            setDrafts((prev) => ({
                              ...prev,
                              [rf.form_code]: { ...(prev[rf.form_code] || rf.fields || {}), [field.key]: e.target.value },
                            }))
                          }
                          className="mt-0.5 w-full rounded-lg border border-[#D0D5DD] bg-white px-2.5 py-1.5 text-xs"
                        />
                      </label>
                    ))}
                  </div>
                  {canEdit && (rf.revision || 0) > 0 && (
                    <input
                      value={reasons[rf.form_code] || ''}
                      onChange={(e) => setReasons((prev) => ({ ...prev, [rf.form_code]: e.target.value }))}
                      placeholder="Güncelleme / kaynak değiştirme gerekçesi"
                      className="w-full rounded-lg border border-[#FEDF89] bg-[#FFFAEB] px-2.5 py-1.5 text-xs"
                    />
                  )}
                  <div className="flex flex-wrap items-center gap-2">
                    {canEdit && (
                      <button
                        type="button"
                        disabled={busyCode === rf.form_code}
                        onClick={() => handleSave(rf)}
                        className="inline-flex items-center gap-1 rounded-lg bg-[#7F56D9] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#6941C6] disabled:opacity-50"
                      >
                        <Save className="h-3.5 w-3.5" />
                        <span>{rf.short_name} Alanlarını Kaydet</span>
                      </button>
                    )}
                    {canEdit && (
                      <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB]">
                        <FileUp className="h-3.5 w-3.5 text-[#6941C6]" />
                        <span>PDF Yükle</span>
                        <input
                          type="file"
                          accept=".pdf,application/pdf"
                          hidden
                          disabled={busyCode === rf.form_code}
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            if (f) handleUpload(rf, f);
                            e.target.value = '';
                          }}
                        />
                      </label>
                    )}
                    {rf.source && (
                      <button
                        type="button"
                        onClick={() => handleDownload(rf)}
                        className="text-xs font-medium text-[#6941C6] underline"
                      >
                        {rf.source.name} İndir
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {openDecisions.length > 0 && (
        <div className="rounded-lg border border-[#FEDF89] bg-[#FFFAEB] p-3 space-y-1">
          <div className="text-[11px] font-semibold text-[#7A2E0E]">
            Laboratuvar / QA Dönüşü Bekleyen Sitotoksisite Kararları ({openDecisions.length})
          </div>
          <ul className="list-disc pl-4 text-[11px] text-[#93370D] space-y-0.5">
            {openDecisions.map((d) => (
              <li key={d.form_code}>
                <strong>{d.label}:</strong> {d.question}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
