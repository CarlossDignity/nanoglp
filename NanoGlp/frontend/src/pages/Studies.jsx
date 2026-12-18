import React, { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import {
  Plus,
  Search,
  Calendar,
  User,
  FileDown,
  Loader2,
  X,
  Lock,
  ExternalLink,
  AlertTriangle,
  Clock,
  Trash2,
} from 'lucide-react';
import {
  createStudy,
  deleteStudy,
  resetAllOperationalData,
  downloadStudyPlanDocx,
  downloadStudyReportDocx,
  downloadUnifiedDraftReportDocx,
  downloadOperationPlanExcel,
  getStudySchedule,
  getTemplates,
  extractError,
  extractBlobError,
} from '../services/api';
import { getUserRoles, useAuth } from '../state/AuthContext';
import { usePreferences } from '../state/PreferencesContext';
import StudyRawDataModal from '../components/StudyRawDataModal';
import { fmtMinutes, fmtTime, todayISO, ROLE_SHORT } from '../utils/format';
import {
  getActionAvailabilityList,
  getLifecycleBadge,
  getProtocolCode,
  getProtocolVersion,
  hasProtocolCapability,
  isIntracutaneousProtocol,
} from '../utils/protocolReadiness';


const STEP_STATUS_BADGE = {
  PENDING: { label: 'Bekliyor', cls: 'bg-slate-100 text-slate-700 border-slate-200' },
  IN_PROGRESS: { label: 'Devam Ediyor', cls: 'bg-blue-50 text-blue-800 border-blue-200' },
  COMPLETED: { label: 'Tamamlandı', cls: 'bg-emerald-50 text-emerald-800 border-emerald-200' },
};

function fmtDateTR(iso) {
  if (!iso) return '—';
  const s = String(iso).slice(0, 10);
  const [y, m, d] = s.split('-');
  if (!y || !m || !d) return s;
  return `${d}.${m}.${y}`;
}

export default function Studies({ studies = [], personnel = [], onRefresh }) {
  const { user, isReadOnly, canWriteScreen, hasCapability } = useAuth();
  const canOpenPlanning = !isReadOnly && (typeof canWriteScreen === 'function' ? canWriteScreen('planning') : true);
  const roles = getUserRoles(user);
  const canCreateStudy = !isReadOnly && (
    typeof hasCapability === 'function'
      ? hasCapability('studies.manage_direct')
      : (roles.some(r => ['SYSADMIN', 'ADMIN'].includes(r)) ||
         !roles.some(r => ['TFM', 'STUDY_DIRECTOR', 'PLANNING_COORDINATOR', 'PLAN_PREPARER'].includes(r)))
  );
  const isYigit =
    ['yigit', 'yigit.kadir'].includes(String(user?.username || '').trim().toLowerCase()) &&
    getUserRoles(user).includes('SYSADMIN');
  const { formatStatusBadge } = usePreferences();
  const navigate = useNavigate();
  const [showModal, setShowModal] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedStudyId = searchParams.get('study_id');
  const [deletingStudy, setDeletingStudy] = useState(null);
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [actionNotice, setActionNotice] = useState('');
  const [actionError, setActionError] = useState('');
  const [downloadingId, setDownloadingId] = useState(null);
  const [planErrors, setPlanErrors] = useState({});
  const [reportDownloads, setReportDownloads] = useState({});
  const [catalogTemplates, setCatalogTemplates] = useState([]);
  const [fm084Study, setFm084Study] = useState(null);
  const [fm084InitialTab, setFm084InitialTab] = useState('ham_veriler');
  const [scheduleModalStudy, setScheduleModalStudy] = useState(null);
  const [scheduleDetail, setScheduleDetail] = useState(null);
  const [loadingSchedule, setLoadingSchedule] = useState(false);
  const [scheduleError, setScheduleError] = useState(null);
  const [formData, setFormData] = useState({
    study_code: '',
    template_code: 'ISO_10993_23_IC',
    title: '',
    sponsor_name: '',
    test_item_name: '',
    test_item_batch: '',
    test_item_storage_condition: '+4°C Soğuk Muhafaza',
    study_director_id: '',
    qa_officer_id: '',
    status: 'DRAFT',
    description: '',
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const handleOpenCreateModal = async () => {
    setShowModal(true);
    if (catalogTemplates.length === 0) {
      try {
        const res = await getTemplates();
        setCatalogTemplates(res.data?.catalog_templates || res.data?.templates || []);
      } catch {
        setCatalogTemplates([]);
      }
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const payload = {
        ...formData,
        study_director_id: parseInt(formData.study_director_id, 10),
        qa_officer_id: formData.qa_officer_id ? parseInt(formData.qa_officer_id, 10) : null,
      };
      await createStudy(payload);
      setShowModal(false);
      setFormData({
        study_code: '',
        template_code: 'ISO_10993_23_IC',
        title: '',
        sponsor_name: '',
        test_item_name: '',
        test_item_batch: '',
        test_item_storage_condition: '+4°C Soğuk Muhafaza',
        study_director_id: '',
        qa_officer_id: '',
        status: 'DRAFT',
        description: '',
      });
      if (onRefresh) onRefresh();
    } catch (err) {
      setError(err.response?.data?.detail || 'Çalışma eklenirken hata oluştu.');
    } finally {
      setLoading(false);
    }
  };

  const directors = personnel.filter(
    (p) =>
      getUserRoles(p).includes('STUDY_DIRECTOR') &&
      String(p.username || '').toLowerCase() !== 'yigit' &&
      p.is_active !== false
  );

  const handleOpenScheduleModal = async (study) => {
    setScheduleModalStudy(study);
    setScheduleDetail(null);
    setScheduleError(null);
    setLoadingSchedule(true);
    try {
      const res = await getStudySchedule(study.id);
      setScheduleDetail(res.data || null);
    } catch (err) {
      setScheduleError(extractError(err, 'Çalışma takvimi alınamadı.'));
    } finally {
      setLoadingSchedule(false);
    }
  };

  const handleCloseScheduleModal = () => {
    setScheduleModalStudy(null);
    setScheduleDetail(null);
    setScheduleError(null);
  };

  const handleConfirmDeleteStudy = async () => {
    if (!deletingStudy || deleteBusy) return;
    setDeleteBusy(true);
    setActionError('');
    setActionNotice('');
    try {
      await deleteStudy(deletingStudy.id, true);
      setActionNotice(`'${deletingStudy.study_code}' GLP çalışması ve bağlı tüm verileri silindi.`);
      setDeletingStudy(null);
      if (onRefresh) onRefresh();
    } catch (err) {
      setActionError(extractError(err, 'Çalışma silinemedi.'));
    } finally {
      setDeleteBusy(false);
    }
  };

  const handleConfirmResetAll = async () => {
    if (deleteBusy) return;
    setDeleteBusy(true);
    setActionError('');
    setActionNotice('');
    try {
      const { data } = await resetAllOperationalData();
      setActionNotice(
        `Tüm veriler sıfırlandı (${data.studies_deleted} çalışma, ${data.samples_deleted} numune kaydı, ${data.documents_deleted} belge silindi).`
      );
      setResetConfirmOpen(false);
      if (onRefresh) onRefresh();
    } catch (err) {
      setActionError(extractError(err, 'Veriler sıfırlanamadı.'));
    } finally {
      setDeleteBusy(false);
    }
  };

  const filteredStudies = useMemo(() => {
    const candidates = selectedStudyId ? studies.filter((study) => String(study.id) === selectedStudyId) : studies;
    const q = searchQuery.trim().toLocaleLowerCase('tr-TR');
    if (!q) return candidates;
    return candidates.filter((study) => {
      const fields = [
        study.display_study_code || study.study_code,
        study.sponsor_name,
        study.title,
        study.test_item_name,
        study.test_item_batch,
        study.guideline,
        study.test_type,
        study.study_director?.full_name,
      ];
      return fields.some((val) =>
        String(val || '').toLocaleLowerCase('tr-TR').includes(q)
      );
    });
  }, [studies, searchQuery, selectedStudyId]);

  return (
    <div className="space-y-6">
      {selectedStudyId && (
        <button type="button" onClick={() => setSearchParams({})} className="text-sm font-medium text-purple-700">
          Tüm GLP çalışmalarını göster
        </button>
      )}
      <div className="flex flex-wrap justify-between items-center gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-800">GLP Çalışmaları</h2>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative w-72 sm:w-80">
            <Search className="w-4 h-4 text-[#667085] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              data-testid="studies-search-input"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Çalışma kodu, sponsor, test maddesi ara…"
              className="w-full rounded-lg border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] pl-9 pr-8 py-2 text-xs text-[#101828] dark:text-[#F5F5F6] placeholder:text-[#667085] shadow-xs focus:border-[#7F56D9] focus:outline-none focus:ring-2 focus:ring-[#7F56D9]/20 transition"
            />
            {searchQuery && (
              <button
                type="button"
                aria-label="Aramayı temizle"
                onClick={() => setSearchQuery('')}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#667085] hover:text-[#101828] dark:hover:text-white"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
          {isYigit && (
            <button
              type="button"
              data-testid="studies-reset-all-btn"
              onClick={() => setResetConfirmOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3 py-2 text-xs font-semibold text-[#B42318] hover:bg-[#FEE4E2] transition"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Tüm Verileri Sıfırla</span>
            </button>
          )}
          {canCreateStudy && (
            <button
              onClick={handleOpenCreateModal}
              className="bg-slate-900 hover:bg-slate-800 text-white px-4 py-2 rounded-lg text-xs font-semibold flex items-center space-x-2 shadow-xs transition"
            >
              <Plus className="w-4 h-4" />
              <span>Yeni GLP Çalışması Başlat</span>
            </button>
          )}
        </div>
      </div>

      {actionError && (
        <div className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3.5 py-2.5 text-xs font-medium text-[#B42318]">
          {actionError}
        </div>
      )}
      {actionNotice && (
        <div className="rounded-lg border border-[#ABEFC6] bg-[#ECFDF3] px-3.5 py-2.5 text-xs font-medium text-[#027A48]">
          {actionNotice}
        </div>
      )}

      {filteredStudies.length === 0 ? (
        <div className="rounded-xl border border-[#EAECF0] dark:border-[#1F242F] bg-white dark:bg-[#0C111D] p-10 text-center space-y-2">
          <p className="text-sm font-medium text-[#344054] dark:text-[#CECFD2]">
            {searchQuery.trim()
              ? `“${searchQuery.trim()}” aramasıyla eşleşen GLP çalışması bulunamadı.`
              : 'Henüz kayıtlı GLP çalışması bulunmuyor.'}
          </p>
          {searchQuery.trim() && (
            <button
              type="button"
              onClick={() => setSearchQuery('')}
              className="text-xs font-semibold text-[#7F56D9] hover:underline"
            >
              Aramayı temizle
            </button>
          )}
        </div>
      ) : (
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {filteredStudies.map((study) => {
          const readiness = study.protocol_readiness || null;
          const protoCode = getProtocolCode(study);
          const protoVersion = getProtocolVersion(study);
          const lifecycleBadge = getLifecycleBadge(study);
          const isIc = isIntracutaneousProtocol(study);
          const canPlanDocx = hasProtocolCapability(readiness, 'study_plan_docx', true);
          const canReportDocx = hasProtocolCapability(readiness, 'draft_report_docx', true);
          const isNonProd = Boolean(readiness && readiness.lifecycle_status !== 'PRODUCTION');
          const actionAvailability = getActionAvailabilityList(readiness);
          return (
          <div key={study.id} data-testid={`study-card-${study.display_study_code || study.study_code}`} className="bg-white border border-slate-200 rounded-lg p-5 shadow-xs space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[10px] font-bold text-blue-700 uppercase bg-blue-50 px-2 py-0.5 rounded border border-blue-200">
                    {study.display_study_code || study.study_code}
                  </span>
                  {protoCode && (
                    <span
                      data-testid={`study-card-protocol-${study.id}`}
                      className={`text-[10px] font-semibold px-2 py-0.5 rounded border ${lifecycleBadge.cls}`}
                    >
                      {protoCode}{protoVersion ? ` · ${protoVersion}` : ''} · {lifecycleBadge.shortLabel}
                    </span>
                  )}
                </div>
                <h3 className="font-bold text-slate-900 text-sm mt-1">{study.title}</h3>
              </div>
              <span className="shrink-0 px-2 py-0.5 rounded-full text-[10px] font-bold bg-blue-50 text-blue-700 border border-blue-200">
                {formatStatusBadge(study.status)}
              </span>
            </div>

            {isNonProd && (
              <div
                data-testid={`study-card-readiness-${study.id}`}
                className={`rounded-lg border px-2.5 py-2 text-[11px] space-y-0.5 ${
                  readiness.lifecycle_status === 'DRAFT_TEST_MODE'
                    ? 'border-amber-200 bg-amber-50 text-amber-900'
                    : 'border-slate-200 bg-slate-50 text-slate-700'
                }`}
              >
                <div className="font-semibold flex items-center justify-between gap-1">
                  <span>{lifecycleBadge.label}</span>
                  <span className="font-mono text-[10px]">{readiness.readiness_status}</span>
                </div>
                {actionAvailability.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-0.5">
                    {actionAvailability.map((act) => (
                      <span
                        key={act.key}
                        title={act.reason}
                        className={`rounded-full border px-1.5 py-0.5 text-[10px] font-medium ${
                          act.available
                            ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                            : 'border-amber-200 bg-white text-amber-900'
                        }`}
                      >
                        {act.label}: {act.statusLabel}
                      </span>
                    ))}
                  </div>
                )}
                {readiness.blocking_reasons?.[0] && (
                  <p className="leading-snug">{readiness.blocking_reasons[0]}</p>
                )}
              </div>
            )}

            <div className="space-y-1.5 text-xs text-slate-600">
              <p><strong>Sponsor:</strong> {study.sponsor_name || 'Belirtilmedi'}</p>
              <p>
                <strong>Test Maddesi:</strong> {study.test_item_name}{' '}
                {study.test_item_batch && (
                  <span className="font-mono text-[11px] bg-slate-100 px-1.5 py-0.5 rounded text-slate-700">
                    Lot: {study.test_item_batch}
                  </span>
                )}
              </p>
              <p><strong>Saklama:</strong> {study.test_item_storage_condition || 'Oda Sıcaklığı'}</p>
              {(study.guideline || study.test_type) && (
                <p>
                  <strong>Kılavuz / Test:</strong> {[study.guideline, study.test_type].filter(Boolean).join(' — ')}
                </p>
              )}
              {(study.extraction_polar !== null && study.extraction_polar !== undefined) ||
              (study.extraction_non_polar !== null && study.extraction_non_polar !== undefined) ? (
                <p>
                  <strong>Ekstraksiyon:</strong>{' '}
                  Polar: {study.extraction_polar ? `Evet (${study.extraction_polar_solvent || (isIc ? 'Salin' : 'Belirtilmedi')})` : 'Hayır'}
                  {' · '}
                  Apolar: {study.extraction_non_polar ? `Evet (${study.extraction_non_polar_solvent || (isIc ? 'Yağ' : 'Belirtilmedi')})` : 'Hayır'}
                </p>
              ) : null}
              {(study.animal_species_strain || study.animal_count) && (
                <p>
                  <strong>Hayvan Modeli:</strong> {study.animal_species_strain || '—'}{' '}
                  {study.animal_count && `(${study.animal_count})`}
                </p>
              )}
            </div>

            <div className="pt-2 border-t border-slate-100 flex items-center justify-between text-[11px] text-slate-500">
              <span className="flex items-center space-x-1">
                <User className="w-3.5 h-3.5 text-slate-400" />
                <span>
                  SD: {study.study_director?.full_name || `#${study.study_director_id}`}
                </span>
              </span>
              <span>Adım Sayısı: {study.steps ? study.steps.length : 0}</span>
            </div>

            <div className="pt-1 flex flex-col gap-2">
              <button
                type="button"
                onClick={() => handleOpenScheduleModal(study)}
                className="w-full inline-flex items-center justify-center gap-1.5 text-xs font-semibold text-slate-800 bg-slate-100 hover:bg-slate-200 border border-slate-300 rounded-lg px-3 py-2 transition"
              >
                <Calendar className="w-3.5 h-3.5 text-slate-600" />
                <span>Takvimde Görüntüle</span>
              </button>
              <button
                type="button"
                data-testid={`study-plan-docx-btn-${study.id}`}
                disabled={downloadingId === study.id || !canPlanDocx}
                title={
                  !canPlanDocx
                    ? 'Bu test şablonu için temiz Word Study Plan şablonu henüz doğrulanmadığından indirme kapalıdır.'
                    : 'Study Plan Taslağı İndir (.docx)'
                }
                onClick={async () => {
                  setDownloadingId(study.id);
                  setPlanErrors((prev) => ({ ...prev, [study.id]: '' }));
                  try {
                    await downloadStudyPlanDocx(study.id, study.export_study_code || study.study_code);
                  } catch (err) {
                    const msg = await extractBlobError(err, 'Study Plan (.docx) indirilemedi.');
                    setPlanErrors((prev) => ({ ...prev, [study.id]: msg }));
                  } finally {
                    setDownloadingId(null);
                  }
                }}
                className="w-full inline-flex items-center justify-center gap-1.5 text-xs font-semibold text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg px-3 py-2 transition disabled:opacity-50"
              >
                {downloadingId === study.id ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : !canPlanDocx ? (
                  <Lock className="w-3.5 h-3.5" />
                ) : (
                  <FileDown className="w-3.5 h-3.5" />
                )}
                <span>Study Plan Taslağı İndir (.docx)</span>
              </button>
              {!canPlanDocx && readiness?.action_availability?.study_plan_docx?.reason && (
                <p className="text-[11px] text-amber-800 px-1">
                  Plan (.docx) kapalı: {readiness.action_availability.study_plan_docx.reason}
                </p>
              )}
              {planErrors[study.id] && (
                <p className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3 py-2 text-xs text-[#B42318]">
                  {planErrors[study.id]}
                </p>
              )}
              <button
                type="button"
                onClick={async () => {
                  try {
                    await downloadOperationPlanExcel({
                      view: 'study',
                      target_date: study.acclimatization_start_date || study.target_start_date || todayISO(),
                      study_code: study.study_code,
                    });
                  } catch {

                  }
                }}
                className="w-full inline-flex items-center justify-center gap-1.5 text-xs font-semibold text-emerald-800 bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 rounded-lg px-3 py-2 transition"
              >
                <FileDown className="w-3.5 h-3.5" />
                <span>Study Schedule İndir (.xlsx)</span>
              </button>
              <div className="grid grid-cols-3 gap-1.5">
                <button
                  type="button"
                  data-testid={`study-ham-veriler-btn-${study.id}`}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#D6BBFB] bg-[#F9F5FF] px-2.5 py-2 text-xs font-semibold text-[#6941C6] hover:bg-[#F4EBFF] transition"
                  onClick={() => {
                    setFm084InitialTab('ham_veriler');
                    setFm084Study(study);
                  }}
                >
                  <span>Ham Veriler</span>
                </button>
                <button
                  type="button"
                  data-testid={`study-onaylar-btn-${study.id}`}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100 transition"
                  onClick={() => {
                    setFm084InitialTab('onaylar');
                    setFm084Study(study);
                  }}
                >
                  <span>Onaylar</span>
                </button>
                <button
                  type="button"
                  data-testid={`study-rapor-btn-${study.id}`}
                  className="inline-flex items-center justify-center gap-1 rounded-lg border border-[#D0D5DD] bg-white px-2.5 py-2 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB] transition"
                  onClick={() => {
                    setFm084InitialTab('rapor');
                    setFm084Study(study);
                  }}
                >
                  <span>Rapor</span>
                </button>
              </div>
              <button
                type="button"
                data-testid={`study-report-docx-btn-${study.id}`}
                disabled={reportDownloads[study.id]?.pending || !canReportDocx}
                title={
                  !canReportDocx
                    ? (readiness?.action_availability?.draft_report_docx?.reason || 'Bu test şablonu için resmî Word rapor üretimi henüz açılmamıştır.')
                    : 'Study Report İndir (.docx)'
                }
                onClick={async () => {
                  setReportDownloads(current => ({ ...current, [study.id]: { pending: true } }));
                  let error = '';
                  try {
                    if (isIc) {
                      await downloadStudyReportDocx(study.id, study.export_study_code || study.study_code);
                    } else {
                      await downloadUnifiedDraftReportDocx(study.id, study.export_study_code || study.study_code);
                    }
                  } catch (err) {
                    error = await extractBlobError(err, 'Taslak rapor indirilemedi.');
                  } finally {
                    setReportDownloads(current => ({ ...current, [study.id]: { pending: false, error } }));
                  }
                }}
                className="w-full inline-flex items-center justify-center gap-1.5 text-xs font-semibold text-indigo-700 bg-indigo-50 hover:bg-indigo-100 border border-indigo-200 rounded-lg px-3 py-2 transition disabled:opacity-50"
              >
                {reportDownloads[study.id]?.pending ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : !canReportDocx ? (
                  <Lock className="w-3.5 h-3.5" />
                ) : (
                  <FileDown className="w-3.5 h-3.5" />
                )}
                <span>Study Report İndir (.docx)</span>
              </button>
              {!canReportDocx && (
                <p className="text-[11px] text-amber-800 px-1">
                  Taslak rapor kapalı: {readiness?.action_availability?.draft_report_docx?.reason || readiness?.blocking_reasons?.[0] || 'Temiz Word şablonu teyit bekliyor.'}
                </p>
              )}
              {reportDownloads[study.id]?.error && (
                <p role="alert" className="rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3 py-2 text-xs text-[#B42318]">
                  {reportDownloads[study.id].error}
                </p>
              )}
              {isYigit && (
                <button
                  type="button"
                  data-testid={`delete-study-btn-${study.id}`}
                  onClick={() => setDeletingStudy(study)}
                  className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-[#FECDCA] bg-[#FEF3F2] px-3 py-1.5 text-xs font-semibold text-[#B42318] hover:bg-[#FEE4E2] transition"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Çalışmayı Sil</span>
                </button>
              )}
            </div>
          </div>
          );
        })}
      </div>
      )}

      {deletingStudy && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
          <div className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4">
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#FECDCA] bg-[#FEF3F2] text-[#D92D20]">
                <Trash2 className="h-4 w-4" />
              </div>
              <div>
                <h4 className="text-sm font-semibold text-[#101828]">
                  Çalışmayı Sil — {deletingStudy.study_code}
                </h4>
                <p className="mt-1 text-xs text-[#475467]">
                  Bu GLP çalışması, bağlı Numune Takip kaydı, takvim adımları, çakışmalar, manuel ham veriler, taramalar ve belgeler kalıcı olarak silinecek. Devam etmek istiyor musunuz?
                </p>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={deleteBusy}
                onClick={() => setDeletingStudy(null)}
                className="rounded-lg border border-[#D0D5DD] bg-white px-3.5 py-2 text-xs font-semibold text-[#344054]"
              >
                Vazgeç
              </button>
              <button
                type="button"
                disabled={deleteBusy}
                onClick={handleConfirmDeleteStudy}
                className="rounded-lg bg-[#D92D20] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#B42318] disabled:opacity-50"
              >
                {deleteBusy ? 'Siliniyor…' : 'Kalıcı Olarak Sil'}
              </button>
            </div>
          </div>
        </div>
      )}

      {resetConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#101828]/55 p-4">
          <div className="w-full max-w-md rounded-xl border border-[#EAECF0] bg-white p-5 shadow-xl space-y-4">
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-[#FECDCA] bg-[#FEF3F2] text-[#D92D20]">
                <AlertTriangle className="h-4 w-4" />
              </div>
              <div>
                <h4 className="text-sm font-semibold text-[#101828]">Tüm Çalışma ve Numune Verilerini Sıfırla</h4>
                <p className="mt-1 text-xs text-[#475467]">
                  Sistemdeki <strong>tüm GLP çalışmaları, Numune Takip kayıtları, takvim adımları, çakışmalar, ham veriler, taramalar ve yüklenen belgeler</strong> kalıcı olarak silinecektir. Kullanıcılar, roller, cihazlar, odalar ve ayarlar korunur.
                </p>
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                disabled={deleteBusy}
                onClick={() => setResetConfirmOpen(false)}
                className="rounded-lg border border-[#D0D5DD] bg-white px-3.5 py-2 text-xs font-semibold text-[#344054]"
              >
                Vazgeç
              </button>
              <button
                type="button"
                disabled={deleteBusy}
                onClick={handleConfirmResetAll}
                className="rounded-lg bg-[#D92D20] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#B42318] disabled:opacity-50"
              >
                {deleteBusy ? 'Sıfırlanıyor…' : 'Evet, Tüm Verileri Sıfırla'}
              </button>
            </div>
          </div>
        </div>
      )}
      {fm084Study && (
        <StudyRawDataModal
          key={`${fm084Study.id}-${fm084InitialTab}`}
          study={fm084Study}
          initialView={fm084InitialTab}
          onClose={() => setFm084Study(null)}
        />
      )}

      {showModal && (
        <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-lg shadow-xl max-w-lg w-full p-6 border border-slate-200 max-h-[90vh] overflow-y-auto">
            <h3 className="text-base font-bold text-slate-900 mb-4">Yeni GLP Çalışması Tanımla</h3>
            {error && <div className="p-3 mb-3 bg-red-50 text-red-700 rounded-lg text-xs">{error}</div>}
            <form onSubmit={handleSubmit} className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-700 font-medium mb-1">Çalışma Kodu *</label>
                  <input
                    type="text"
                    required
                    value={formData.study_code}
                    onChange={(e) => setFormData({ ...formData, study_code: e.target.value })}
                    className="w-full border border-slate-300 rounded-lg p-2 focus:ring-2 focus:ring-blue-500 focus:outline-none"
                    placeholder="GLP-2026-EDR-001"
                  />
                </div>
                <div>
                  <label className="block text-slate-700 font-medium mb-1">Sponsor / Müşteri</label>
                  <input
                    type="text"
                    value={formData.sponsor_name}
                    onChange={(e) => setFormData({ ...formData, sponsor_name: e.target.value })}
                    className="w-full border border-slate-300 rounded-lg p-2 focus:ring-2 focus:ring-blue-500 focus:outline-none"
                    placeholder="Nanolab Pharma"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-700 font-medium mb-1">Test Şablonu *</label>
                <select
                  value={formData.template_code}
                  onChange={(e) => setFormData({ ...formData, template_code: e.target.value })}
                  className="w-full border border-slate-300 rounded-lg p-2 focus:ring-2 focus:ring-blue-500 focus:outline-none bg-white"
                >
                  {(catalogTemplates.length > 0
                    ? catalogTemplates
                    : [
                        { code: 'ISO_10993_23_IC', standard: 'ISO 10993-23', title: 'İntrakütanöz Reaktivite Testi', lifecycle_status: 'PRODUCTION' },
                        { code: 'ISO_10993_5_CYTO', standard: 'ISO 10993-5', title: 'İn Vitro Sitotoksisite (MTT - L929)', lifecycle_status: 'DRAFT_TEST_MODE' },
                      ]
                  ).map((tpl) => {
                    const badge = getLifecycleBadge(tpl);
                    const suffix = tpl.lifecycle_status && tpl.lifecycle_status !== 'PRODUCTION' ? ` [${badge.shortLabel}]` : '';
                    return (
                      <option key={tpl.code} value={tpl.code}>
                        {tpl.standard} — {tpl.title}{suffix}
                      </option>
                    );
                  })}
                </select>
              </div>

              <div>
                <label className="block text-slate-700 font-medium mb-1">Çalışma Başlığı *</label>
                <input
                  type="text"
                  required
                  value={formData.title}
                  onChange={(e) => setFormData({ ...formData, title: e.target.value })}
                  className="w-full border border-slate-300 rounded-lg p-2 focus:ring-2 focus:ring-blue-500 focus:outline-none"
                  placeholder="In Vitro Sitotoksisite Testi (OECD 10993-5)"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-700 font-medium mb-1">Test Maddesi / Örnek *</label>
                  <input
                    type="text"
                    required
                    value={formData.test_item_name}
                    onChange={(e) => setFormData({ ...formData, test_item_name: e.target.value })}
                    className="w-full border border-slate-300 rounded-lg p-2 focus:ring-2 focus:ring-blue-500 focus:outline-none"
                    placeholder="Biyopolimer İmplant Örneği"
                  />
                </div>
                <div>
                  <label className="block text-slate-700 font-medium mb-1">Lot / Parti No</label>
                  <input
                    type="text"
                    value={formData.test_item_batch}
                    onChange={(e) => setFormData({ ...formData, test_item_batch: e.target.value })}
                    className="w-full border border-slate-300 rounded-lg p-2 focus:ring-2 focus:ring-blue-500 focus:outline-none"
                    placeholder="BATCH-2026-X"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-700 font-medium mb-1">Çalışma Yöneticisi (Study Director) *</label>
                <select
                  required
                  value={formData.study_director_id}
                  onChange={(e) => setFormData({ ...formData, study_director_id: e.target.value })}
                  className="w-full border border-slate-300 rounded-lg p-2 focus:ring-2 focus:ring-blue-500 focus:outline-none bg-white"
                >
                  <option value="">Seçiniz...</option>
                  {directors.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.full_name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex justify-end space-x-2 pt-4 border-t border-slate-200">
                <button
                  type="button"
                  onClick={() => setShowModal(false)}
                  className="px-3 py-2 border border-slate-300 text-slate-600 rounded-lg hover:bg-slate-50 font-medium"
                >
                  İptal
                </button>
                <button
                  type="submit"
                  disabled={loading}
                  className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-white rounded-lg font-medium shadow-xs transition"
                >
                  {loading ? 'Oluşturuluyor...' : 'Çalışmayı Kaydet'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}


      {scheduleModalStudy && (
        <div
          className="fixed inset-0 bg-slate-900/50 z-50 flex items-center justify-center p-4"
          onClick={handleCloseScheduleModal}
        >
          <div
            className="bg-white rounded-lg shadow-xl border border-slate-200 max-w-4xl w-full max-h-[90vh] flex flex-col overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >

            <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 bg-slate-50/70">
              <div className="flex flex-wrap items-center gap-2">
                <Calendar className="w-4 h-4 text-slate-600" />
                <span className="font-mono text-sm font-bold text-slate-900">
                  {scheduleModalStudy.display_study_code || scheduleModalStudy.study_code}
                </span>
                <span className="text-[11px] font-bold px-2 py-0.5 rounded border bg-white text-slate-700 border-slate-300">
                  {formatStatusBadge(scheduleDetail?.study_status || scheduleModalStudy.status)}
                </span>
                <span className="text-xs font-medium text-slate-600 truncate max-w-md">
                  — {scheduleDetail?.title || scheduleModalStudy.title}
                </span>
              </div>

              <div className="flex items-center gap-2">
                {canOpenPlanning && (
                  <button
                    type="button"
                    onClick={() => {
                      const targetId = scheduleModalStudy.id;
                      handleCloseScheduleModal();
                      navigate('/planning', { state: { selectedStudyId: targetId } });
                    }}
                    className="inline-flex items-center gap-1 text-xs font-medium text-blue-700 hover:text-blue-900 hover:underline px-2 py-1 rounded"
                    title="Çoklu Çalışma Planlama ekranında düzenlemek için aç"
                  >
                    <span>Master Planlamada Düzenle</span>
                    <ExternalLink className="w-3.5 h-3.5" />
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleCloseScheduleModal}
                  className="p-1.5 rounded-md text-slate-500 hover:text-slate-800 hover:bg-slate-200/60"
                  aria-label="Kapat"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>


            <div className="p-5 overflow-y-auto space-y-4 flex-1">

              <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs">
                <div className="border border-slate-200 rounded-md p-2.5 bg-slate-50/50">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    GLP Kodu
                  </span>
                  <span className="font-mono font-bold text-slate-900 mt-0.5 block">
                    {scheduleModalStudy.display_study_code || scheduleModalStudy.study_code}
                  </span>
                </div>
                <div className="border border-slate-200 rounded-md p-2.5 bg-slate-50/50">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Test Türü / Şablon
                  </span>
                  <span className="font-medium text-slate-800 mt-0.5 block truncate" title={scheduleDetail?.template?.title || scheduleModalStudy.test_type || scheduleModalStudy.title}>
                    {scheduleDetail?.template
                      ? `${scheduleDetail.template.standard} — ${scheduleDetail.template.title}`
                      : scheduleModalStudy.test_type || scheduleModalStudy.title}
                  </span>
                </div>
                <div className="border border-slate-200 rounded-md p-2.5 bg-slate-50/50">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Sponsor
                  </span>
                  <span className="font-medium text-slate-800 mt-0.5 block truncate" title={scheduleDetail?.sponsor_name || scheduleModalStudy.sponsor_name || 'Belirtilmedi'}>
                    {scheduleDetail?.sponsor_name || scheduleModalStudy.sponsor_name || 'Belirtilmedi'}
                  </span>
                </div>
                <div className="border border-slate-200 rounded-md p-2.5 bg-slate-50/50">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Çalışma Yöneticisi (SD)
                  </span>
                  <span className="font-medium text-slate-800 mt-0.5 block truncate">
                    {scheduleDetail?.study_director_name ||
                      scheduleModalStudy.study_director?.full_name ||
                      `#${scheduleModalStudy.study_director_id}`}
                  </span>
                </div>
                <div className="border border-slate-200 rounded-md p-2.5 bg-slate-50/50">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Başlangıç (Gün 0)
                  </span>
                  <span className="font-mono font-semibold text-slate-900 mt-0.5 block">
                    {fmtDateTR(scheduleDetail?.acclimatization_start_date || scheduleModalStudy.acclimatization_start_date)}
                  </span>
                </div>
                <div className="border border-slate-200 rounded-md p-2.5 bg-slate-50/50">
                  <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                    Bitiş / Rapor Hedefi
                  </span>
                  <span className="font-mono font-semibold text-slate-900 mt-0.5 block">
                    {fmtDateTR(scheduleDetail?.target_end_date || scheduleModalStudy.target_end_date)}
                  </span>
                </div>
              </div>


              {scheduleDetail?.auto_schedule_notice?.text && (
                <div className="rounded-md border border-slate-200 border-l-4 border-l-amber-500 bg-amber-50/50 px-3.5 py-2.5 text-xs text-slate-800 flex items-start gap-2">
                  <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                  <span>{scheduleDetail.auto_schedule_notice.text}</span>
                </div>
              )}

              {scheduleError && (
                <div className="p-3 rounded-md bg-red-50 border border-red-200 text-xs text-red-700">
                  {scheduleError}
                </div>
              )}


              {loadingSchedule ? (
                <div className="py-12 flex items-center justify-center gap-2 text-xs text-slate-500">
                  <Loader2 className="w-4 h-4 animate-spin text-slate-600" />
                  <span>Çalışma takvimi ve biyolojik adımlar yükleniyor…</span>
                </div>
              ) : !scheduleDetail?.steps || scheduleDetail.steps.length === 0 ? (
                <div className="border border-slate-200 rounded-lg p-8 text-center space-y-2 bg-slate-50/40">
                  <Clock className="w-5 h-5 text-slate-400 mx-auto" />
                  <p className="text-xs font-medium text-slate-700">
                    Bu çalışma için henüz adım bazlı biyolojik takvim oluşturulmamış.
                  </p>
                  {canOpenPlanning && (
                    <p className="text-[11px] text-slate-500">
                      Sağ üstteki <strong>Master Planlamada Düzenle</strong> bağlantısından veya Numune & Çalışma Takip ekranından otomatik takvim oluşturabilirsiniz.
                    </p>
                  )}
                </div>
              ) : (
                <div className="border border-slate-200 rounded-lg overflow-hidden">
                  <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-800">
                      Biyolojik Adım Takvimi ({scheduleDetail.steps.length} Adım)
                    </span>
                    <span className="text-[11px] text-slate-500">
                      Kritik Çakışma: <strong>{scheduleDetail.critical_conflicts ?? 0}</strong> · Uyarı:{' '}
                      <strong>{scheduleDetail.warning_conflicts ?? 0}</strong>
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs">
                      <thead className="bg-slate-50/80 text-[11px] uppercase tracking-wider text-slate-500 border-b border-slate-200">
                        <tr>
                          <th className="text-left px-3.5 py-2.5 font-semibold">Gün</th>
                          <th className="text-left px-3.5 py-2.5 font-semibold">Tarih</th>
                          <th className="text-left px-3.5 py-2.5 font-semibold">Adım Adı</th>
                          <th className="text-left px-3.5 py-2.5 font-semibold">Saat / Süre</th>
                          <th className="text-left px-3.5 py-2.5 font-semibold">Atanan Personel</th>
                          <th className="text-left px-3.5 py-2.5 font-semibold">Cihaz / Kilit</th>
                          <th className="text-left px-3.5 py-2.5 font-semibold">Durum</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {scheduleDetail.steps.map((st) => {
                          const stBadge = STEP_STATUS_BADGE[st.status] || STEP_STATUS_BADGE.PENDING;
                          return (
                            <tr key={st.id} className="hover:bg-slate-50/70">
                              <td className="px-3.5 py-2.5 font-mono font-bold text-slate-800 whitespace-nowrap">
                                G{st.study_day}
                              </td>
                              <td className="px-3.5 py-2.5 font-mono text-slate-600 whitespace-nowrap">
                                {fmtDateTR(st.planned_start)}
                              </td>
                              <td className="px-3.5 py-2.5 font-medium text-slate-900">
                                {st.step_name}
                              </td>
                              <td className="px-3.5 py-2.5 font-mono text-slate-600 whitespace-nowrap">
                                {fmtTime(st.planned_start)}–{fmtTime(st.planned_end)} ({fmtMinutes(st.duration_minutes)})
                              </td>
                              <td className="px-3.5 py-2.5 text-slate-700">
                                {st.assignees && st.assignees.length > 0 ? (
                                  st.assignees
                                    .map((a) => `${a.full_name} (${ROLE_SHORT[a.role] || a.role})`)
                                    .join(', ')
                                ) : (
                                  <span className="text-slate-400 italic">Atanmadı</span>
                                )}
                              </td>
                              <td className="px-3.5 py-2.5 text-slate-600 whitespace-nowrap">
                                {st.equipment_id ? (
                                  <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 mr-1.5">
                                    {st.equipment_code || (isIntracutaneousProtocol(scheduleDetail || scheduleModalStudy) ? 'EQ-WB-001' : `Cihaz #${st.equipment_id}`)}
                                  </span>
                                ) : null}
                                {st.is_biological_fixed_time ? (
                                  <span className="inline-flex items-center gap-1 text-blue-700 font-medium">
                                    <Lock className="w-3 h-3" /> ±{st.biological_tolerance_minutes} dk
                                  </span>
                                ) : (
                                  <span className="text-slate-400">Esnek</span>
                                )}
                              </td>
                              <td className="px-3.5 py-2.5 whitespace-nowrap">
                                <span
                                  className={`text-[10px] font-semibold px-2 py-0.5 rounded border ${stBadge.cls}`}
                                >
                                  {stBadge.label}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>


            <div className="px-5 py-3 border-t border-slate-200 bg-slate-50/70 flex flex-wrap items-center justify-between gap-2">
              {(() => {
                const modalCanPlanDocx = hasProtocolCapability(
                  scheduleDetail?.protocol_readiness || scheduleModalStudy.protocol_readiness,
                  'study_plan_docx',
                  true
                );
                return (
              <button
                type="button"
                disabled={downloadingId === scheduleModalStudy.id || !modalCanPlanDocx}
                title={!modalCanPlanDocx ? 'Bu test şablonu için temiz Word Study Plan şablonu henüz doğrulanmadığından indirme kapalıdır.' : undefined}
                onClick={async () => {
                  setDownloadingId(scheduleModalStudy.id);
                  setScheduleError(null);
                  try {
                    await downloadStudyPlanDocx(scheduleModalStudy.id, scheduleModalStudy.export_study_code || scheduleModalStudy.study_code);
                  } catch (err) {
                    setScheduleError(await extractBlobError(err, 'Study Plan (.docx) indirilemedi.'));
                  } finally {
                    setDownloadingId(null);
                  }
                }}
                className="inline-flex items-center gap-1.5 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold px-4 py-2 rounded-md shadow-xs transition disabled:opacity-50"
              >
                {downloadingId === scheduleModalStudy.id ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : !modalCanPlanDocx ? (
                  <Lock className="w-3.5 h-3.5" />
                ) : (
                  <FileDown className="w-3.5 h-3.5" />
                )}
                <span>Study Plan İndir (.docx)</span>
              </button>
                );
              })()}

              <button
                type="button"
                onClick={handleCloseScheduleModal}
                className="px-4 py-2 border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold rounded-md"
              >
                Kapat
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
