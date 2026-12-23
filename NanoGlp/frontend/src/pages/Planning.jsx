import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  CalendarPlus,
  CheckCircle2,
  Loader2,
  ShieldCheck,
  Info,
  Lock,
  ChevronDown,
  ChevronRight,
  ChevronLeft,
  Files,
  Eye,
  Sparkles,
  X,
  AlertTriangle,
  FileDown,
  UserCheck,
  Calendar as CalendarIcon,
  Clock,
  Layers,
  CheckCheck,
  Edit3,
  Search,
  RefreshCw,
} from 'lucide-react';
import ConflictAlert from '../components/ConflictAlert';
import GanttChart from '../components/GanttChart';
import {
  scheduleStudy,
  previewSchedule,
  getTemplates,
  getPersonnel,
  getCalendar,
  getSamples,
  getStudySchedule,
  approveStudyPlan,
  requestScheduleRevision,
  getBiologicalRevisionPreview,
  approveBiologicalRevision,
  applyConflictResolution,
  recomputeConflicts,
  downloadStudyPlanDocx,
  downloadOperationPlanExcel,
  extractBlobError,
  extractError,
} from '../services/api';
import { getUserRoles, useAuth } from '../state/AuthContext';
import { usePreferences } from '../state/PreferencesContext';
import { fmtDateTime, fmtMinutes, fmtTime, todayISO, ROLE_SHORT } from '../utils/format';
import { directorIdFromDocument } from '../utils/planningIdentity';
import { getLifecycleBadge, hasProtocolCapability, isIntracutaneousProtocol } from '../utils/protocolReadiness';

const Chip = ({ children, tone = 'slate' }) => (
  <span
    className={`font-mono text-[11px] px-1.5 py-0.5 rounded ${
      tone === 'amber'
        ? 'bg-amber-50 text-amber-800 border border-amber-200'
        : tone === 'emerald'
          ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
          : 'bg-slate-100 text-slate-700'
    }`}
  >
    {children}
  </span>
);

const fmtIsoDate = (iso) => {
  if (!iso) return '—';
  const [y, m, d] = String(iso).slice(0, 10).split('-');
  return `${d}.${m}.${y}`;
};

const CAP_DOT = { OK: 'bg-emerald-500', FLEX: 'bg-amber-400', EXCEEDED: 'bg-red-500' };


function CapacityTags() {
  return null;
}

const DAY_NAMES_TR = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar'];

function resolveTemplateForSample(sample, tplList = []) {
  if (!sample) return '';
  const res = sample.template_resolution;
  if (res) {
    if (res.status === 'MATCHED_ACTIVE' && res.matched_template_code) {
      return !tplList.length || tplList.some((x) => x.code === res.matched_template_code)
        ? res.matched_template_code
        : '';
    }
    if (res.status === 'TEMPLATE_NOT_READY' || res.status === 'CONFIRMATION_REQUIRED') {
      return '';
    }
  }
  const code = sample.template_code || '';
  if (code && (!tplList.length || tplList.some((x) => x.code === code))) {
    return code;
  }
  return '';
}

function toMondayISO(isoDate) {
  if (!isoDate) return todayISO();
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  const day = dt.getDay();
  const diff = day === 0 ? -6 : 1 - day;
  dt.setDate(dt.getDate() + diff);
  const yy = dt.getFullYear();
  const mm = String(dt.getMonth() + 1).padStart(2, '0');
  const dd = String(dt.getDate()).padStart(2, '0');
  return `${yy}-${mm}-${dd}`;
}

import { getActiveLang } from '../i18n/translations';

function addDaysISO(isoDate, delta) {
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(y, m - 1, d + delta);
  const yy = dt.getFullYear();
  const mm = String(dt.getMonth() + 1).padStart(2, '0');
  const dd = String(dt.getDate()).padStart(2, '0');
  return `${yy}-${mm}-${dd}`;
}

function fmtShortDateTR(isoDate) {
  if (!isoDate) return '—';
  const [y, m, d] = isoDate.split('-').map(Number);
  const dt = new Date(y, m - 1, d);
  const loc = getActiveLang() === 'en' ? 'en-GB' : 'tr-TR';
  return dt.toLocaleDateString(loc, { day: '2-digit', month: 'short', weekday: 'short' });
}

function fmtWeekRangeTR(mondayIso) {
  if (!mondayIso) return '—';
  const sundayIso = addDaysISO(mondayIso, 6);
  const [y1, m1, d1] = mondayIso.split('-').map(Number);
  const [y2, m2, d2] = sundayIso.split('-').map(Number);
  const dt1 = new Date(y1, m1 - 1, d1);
  const dt2 = new Date(y2, m2 - 1, d2);
  const loc = getActiveLang() === 'en' ? 'en-GB' : 'tr-TR';
  return `${dt1.toLocaleDateString(loc, { day: '2-digit', month: 'short' })} – ${dt2.toLocaleDateString(loc, {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  })}`;
}

function awaitingPlanning(sample) {
  if (sample.request_only) return false;
  if (sample.legacy_archive || sample.legacy_ongoing) return false;
  if (['CANCELLED', 'COMPLETED'].includes(sample.status)) return false;
  if (sample.study?.status) return sample.study.status === 'DRAFT';
  return !sample.scheduled && !['ONGOING', 'REPORTING'].includes(sample.status);
}

export default function Planning({ onScheduled, mode = 'all' }) {
  const isPlanningOnly = mode === 'planning';
  const isCalendarOnly = mode === 'calendar';
  const { user, isReadOnly, hasRole, hasCapability } = useAuth();
  const canPreviewPlan = typeof hasCapability === 'function'
    ? (hasCapability('planning.preview_plan') || hasCapability('planning.prepare_schedule'))
    : hasRole('SYSADMIN', 'ADMIN', 'PLAN_PREPARER', 'GLP_LAB_MANAGER', 'TFM', 'STUDY_DIRECTOR');
  const canDraftPlan = typeof hasCapability === 'function'
    ? !isReadOnly && hasCapability('planning.prepare_schedule')
    : !isReadOnly && hasRole('SYSADMIN', 'ADMIN', 'PLAN_PREPARER', 'GLP_LAB_MANAGER', 'STUDY_DIRECTOR');
  const canResolveConflicts = typeof hasCapability === 'function'
    ? !isReadOnly && hasCapability('conflicts.resolve')
    : !isReadOnly && hasRole('SYSADMIN', 'ADMIN', 'TFM');
  const { t, tr, lang, formatStatusBadge } = usePreferences();
  const location = useLocation();
  const navigate = useNavigate();


  const [prefill, setPrefill] = useState(() => location.state?.prefill || null);

  const [templates, setTemplates] = useState([]);
  const [catalogTemplates, setCatalogTemplates] = useState([]);
  const [templateCode, setTemplateCode] = useState('');
  const [showTemplate, setShowTemplate] = useState(false);
  const [isFormOpen, setIsFormOpen] = useState(false);
  const [isStudiesListOpen, setIsStudiesListOpen] = useState(true);
  const [studySearchQuery, setStudySearchQuery] = useState('');
  const [studyStatusFilter, setStudyStatusFilter] = useState('ALL');
  const [studyCode, setStudyCode] = useState(() => location.state?.sampleToPlan?.study_code || prefill?.study_code || '');
  const selectionVersion = useRef(0);
  const previewRequest = useRef(0);
  const [trackingSamples, setTrackingSamples] = useState([]);
  const pendingSamples = useMemo(() => trackingSamples.filter(
    (sample) => !sample.study_code_pending && awaitingPlanning(sample)
  ), [trackingSamples]);
  const selectedSample = trackingSamples.find((sample) => sample.study_code === studyCode);
  const [startDate, setStartDate] = useState(
    () => location.state?.sampleToPlan?.dates?.start || location.state?.sampleToPlan?.planned_start || ''
  );
  const [livePreview, setLivePreview] = useState(null);
  const [lastCleanDate, setLastCleanDate] = useState(null);
  const [loadingLivePreview, setLoadingLivePreview] = useState(false);
  const [livePreviewError, setLivePreviewError] = useState(null);
  const [activeSds, setActiveSds] = useState(() => prefill?.sd_resolution?.active_sds || []);
  const [selectedSdId, setSelectedSdId] = useState(() => {
    if (prefill?.sd_resolution) return directorIdFromDocument(prefill.sd_resolution);
    return String(prefill?.study_director_id || '');
  });


  const [calendarData, setCalendarData] = useState({
    studies: [],
    all_steps: [],
    active_dates: [],
    active_weeks: [],
    default_focus_date: todayISO(),
    default_focus_week: toMondayISO(todayISO()),
  });
  const formStudy = calendarData.studies.find((study) => study.study_code === studyCode);
  const selectedSampleId = selectedSample?.id || formStudy?.tracking_sample_id;
  const activeSampleContext = selectedSample || (location.state?.sampleToPlan?.study_code === studyCode ? location.state.sampleToPlan : null);
  const selectedSampleResolution = activeSampleContext?.template_resolution || null;
  const studyCodePending = activeSampleContext?.study_code_pending;
  const isSelectedSampleBlocked = Boolean(studyCodePending ||
    (selectedSampleResolution &&
      (selectedSampleResolution.status === 'TEMPLATE_NOT_READY' ||
        selectedSampleResolution.status === 'CONFIRMATION_REQUIRED'))
  );
  const canSaveSelection = !isSelectedSampleBlocked && (selectedSample ? awaitingPlanning(selectedSample)
    : Boolean(selectedSampleId && formStudy?.study_status === 'DRAFT'));
  const [loadingCalendar, setLoadingCalendar] = useState(true);
  const [viewMode, setViewMode] = useState(() =>
    mode === 'calendar' ? (location.state?.calendarView === 'daily' ? 'daily' : 'weekly') : 'study'
  );
  const [weekStart, setWeekStart] = useState(() =>
    location.state?.focusWeek ? toMondayISO(location.state.focusWeek) : toMondayISO(todayISO())
  );
  const [dailyDate, setDailyDate] = useState(() => location.state?.focusDate || todayISO());
  const [calendarStudyFilter, setCalendarStudyFilter] = useState(() => location.state?.studyCode || 'ALL');
  const [initialFocusApplied, setInitialFocusApplied] = useState(() => Boolean(location.state?.focusWeek || location.state?.focusDate));

  useEffect(() => {
    if (mode === 'calendar') {
      setViewMode(location.state?.calendarView === 'daily' ? 'daily' : 'weekly');
      if (location.state?.focusWeek) {
        setWeekStart(toMondayISO(location.state.focusWeek));
        setInitialFocusApplied(true);
      }
      if (location.state?.focusDate) {
        setDailyDate(location.state.focusDate);
        setInitialFocusApplied(true);
      }
      if (location.state?.studyCode) {
        setCalendarStudyFilter(location.state.studyCode);
      }
    } else if (mode === 'planning') {
      setViewMode('study');
    }
  }, [mode, location.state?.calendarView, location.state?.focusWeek, location.state?.focusDate, location.state?.studyCode]);

  const [submitting, setSubmitting] = useState(false);
  const [approving, setApproving] = useState(false);
  const [revisionOpen, setRevisionOpen] = useState(false);
  const [revisionReason, setRevisionReason] = useState('');
  const [requestingRevision, setRequestingRevision] = useState(false);
  const [downloadingDocx, setDownloadingDocx] = useState(false);
  const [downloadingExcel, setDownloadingExcel] = useState(false);
  const [recomputingConflicts, setRecomputingConflicts] = useState(false);
  const [bioRevisionPreview, setBioRevisionPreview] = useState(null);
  const [loadingBioPreview, setLoadingBioPreview] = useState(false);
  const [approvingBioRevision, setApprovingBioRevision] = useState(false);
  const [bioRevisionReason, setBioRevisionReason] = useState('');
  const [bioRevisionError, setBioRevisionError] = useState(null);
  const [resolutionNotice, setResolutionNotice] = useState(null);
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const resultTrackingSample = trackingSamples.find((s) => s.study_code === result?.study_code);
  const isResultSampleBlocked = Boolean(
    resultTrackingSample?.template_resolution &&
      (resultTrackingSample.template_resolution.status === 'TEMPLATE_NOT_READY' ||
        resultTrackingSample.template_resolution.status === 'CONFIRMATION_REQUIRED')
  );
  const canApprovePlan = !isReadOnly && !isResultSampleBlocked && (
    typeof hasCapability === 'function'
      ? hasCapability('planning.lab_manager_approve')
      : hasRole('SYSADMIN', 'ADMIN', 'GLP_LAB_MANAGER')
  );

  const loadCalendar = useCallback(
    async (preferredStudyId = null) => {
      const version = selectionVersion.current;
      setLoadingCalendar(true);
      try {
        const res = await getCalendar();
        const data = res.data || {};
        setCalendarData({
          studies: data.studies || [],
          all_steps: data.all_steps || [],
          active_dates: data.active_dates || [],
          active_weeks: data.active_weeks || [],
          default_focus_date: data.default_focus_date || todayISO(),
          default_focus_week: data.default_focus_week || toMondayISO(todayISO()),
        });

        if (!initialFocusApplied) {
          if (data.default_focus_week) setWeekStart(data.default_focus_week);
          if (data.default_focus_date) setDailyDate(data.default_focus_date);
          setInitialFocusApplied(true);
        }

        const studiesList = data.studies || [];
        if (studiesList.length > 0 && selectionVersion.current === version) {
          const searchParams = new URLSearchParams(location.search || window.location.search || '');
          const queryStudyId = searchParams.get('study_id');
          const queryStudyCode = (searchParams.get('study_code') || '').trim().toUpperCase();
          const targetId =
            preferredStudyId ||
            (queryStudyId ? Number(queryStudyId) : null) ||
            (queryStudyCode
              ? studiesList.find((s) => [s.display_study_code, s.study_code].some((code) => code?.toUpperCase() === queryStudyCode))?.study_id
              : null) ||
            location.state?.selectedStudyId ||
            result?.study_id ||
            (location.state?.focusDraft
              ? studiesList.find((s) => s.study_status === 'DRAFT')?.study_id
              : null);

          const incomingCode = !preferredStudyId && (location.state?.sampleToPlan?.study_code || prefill?.study_code);
          const matched = incomingCode
            ? studiesList.find((s) => s.study_code === incomingCode)
            : (targetId && studiesList.find((s) => s.study_id === Number(targetId))) ||
              studiesList.find((s) => s.study_status === 'DRAFT' && s.steps?.length > 0) ||
              studiesList.find((s) => s.steps?.length > 0) ||
              studiesList[0];

          if (matched) {
            setResult(matched);
            getStudySchedule(matched.study_id)
              .then((detailRes) => {
                if (detailRes?.data) setResult((current) => current?.study_id === matched.study_id ? detailRes.data : current);
              })
              .catch(() => {});
            if (!prefill && !incomingCode) {
              if (matched.study_code) setStudyCode(matched.study_code);
              if (matched.acclimatization_start_date) setStartDate(matched.acclimatization_start_date);
              setTemplateCode(matched.template_code || matched.template?.code || '');
              setSelectedSdId(matched.study_director_id ? String(matched.study_director_id) : '');
            }
          }
        }
      } catch (err) {
        setError(extractError(err, 'Kalıcı operasyon takvimi yüklenemedi.'));
      } finally {
        setLoadingCalendar(false);
      }
    },
    [initialFocusApplied, location.state, location.search, result?.study_id, prefill]
  );

  const loadPendingSamples = useCallback(async () => {
    try {
      const res = await getSamples();
      const items = res.data?.items || res.data || [];
      const samples = Array.isArray(items) ? items.flatMap((item) => [item, ...(item.test_records || [])]) : [];
      setTrackingSamples(samples);
      return samples.filter(awaitingPlanning);
    } catch {
      setTrackingSamples([]);
      return [];
    }
  }, []);

  const selectSampleForPlanning = useCallback(
    (sample, sdsList = activeSds, tplList = templates) => {
      if (!sample) return;
      selectionVersion.current += 1;
      setStudyCode(sample.study_code);
      const study = calendarData.studies.find((s) => s.study_code === sample.study_code);
      setResult(study || null);
      if (sample.study?.id) {
        const version = selectionVersion.current;
        getStudySchedule(sample.study.id).then(({ data }) => {
          if (data && selectionVersion.current === version) setResult(data);
        }).catch(() => {});
      }
      setLivePreview(null);
      if (prefill && prefill.study_code !== sample.study_code) setPrefill(null);
      setIsFormOpen(true);
      setViewMode('study');
      setError(null);
      setLivePreviewError(null);

      setTemplateCode(resolveTemplateForSample(sample, tplList));
      if (sample.dates?.start || sample.planned_start) {
        setStartDate(sample.dates?.start || sample.planned_start);
      } else {
        setStartDate('');
      }
      setSelectedSdId('');
      if (sample.study_director_name && sdsList.length > 0) {
        const target = sample.study_director_name.trim().toLowerCase();
        const matchedSd = sdsList.find(
          (u) =>
            (u.full_name || '').trim().toLowerCase() === target ||
            (u.full_name || '').trim().toLowerCase().includes(target)
        );
        if (matchedSd) setSelectedSdId(String(matchedSd.id));
      }
    },
    [activeSds, templates, calendarData.studies, prefill]
  );

  useEffect(() => {
    let mountedSds = [];
    let mountedTpls = [];
    const incomingSample = location.state?.sampleToPlan || null;

    Promise.allSettled([getTemplates(), getPersonnel(), loadPendingSamples()]).then(([tplRes, persRes, pendRes]) => {
      if (tplRes.status === 'fulfilled') {
        mountedTpls = tplRes.value.data.templates || [];
        const mountedCatalog = tplRes.value.data.catalog_templates || mountedTpls;
        setTemplates(mountedTpls);
        setCatalogTemplates(mountedCatalog);
        if (incomingSample) {
          setTemplateCode(resolveTemplateForSample(incomingSample, mountedTpls));
        } else if (prefill?.template_code) {
          const exists = mountedTpls.some((t) => t.code === prefill.template_code);
          setTemplateCode(exists ? prefill.template_code : '');
        } else {
          setTemplateCode((prev) => (prev && mountedTpls.some((t) => t.code === prev) ? prev : ''));
        }
      } else {
        setError(extractError(tplRes.reason, 'Şablonlar alınamadı.'));
      }

      if (persRes.status === 'fulfilled') {
        mountedSds = (persRes.value.data || []).filter((p) => getUserRoles(p).includes('STUDY_DIRECTOR') && !getUserRoles(p).includes('TFM') && p.is_active !== false);
        if (mountedSds.length > 0) {
          setActiveSds(mountedSds);
        }
      }

      if (incomingSample && selectionVersion.current === 0) {
        selectSampleForPlanning(incomingSample, mountedSds, mountedTpls);
      } else if (pendRes.status === 'fulfilled' && (pendRes.value || []).length > 0) {
        setIsFormOpen(true);
      }
    });

    loadCalendar();
  }, []);

  const runLivePreview = useCallback(
    async (overrideDate = null) => {
      if (!canPreviewPlan) {
        setLivePreview(null);
        return;
      }
      const request = ++previewRequest.current;
      const version = selectionVersion.current;
      const isCurrent = () => request === previewRequest.current && version === selectionVersion.current;
      const targetStart = overrideDate || startDate;
      if (!selectedSampleId || isSelectedSampleBlocked || !templateCode || !targetStart) {
        setLoadingLivePreview(false);
        setLivePreview(null);
        return;
      }
      setLoadingLivePreview(true);
      setLivePreviewError(null);
      try {
        const existingMatch = calendarData.studies.find(
          (s) => (s.study_code || '').toUpperCase() === (studyCode || '').trim().toUpperCase()
        );
        const res = await previewSchedule({
          study_code: (studyCode || '').trim() || undefined,
          study_id: existingMatch?.study_id || undefined,
          sample_id: selectedSampleId || undefined,
          acclimatization_start_date: targetStart,
          template_code: templateCode,
          ...(selectedSdId ? { study_director_id: parseInt(selectedSdId, 10) } : {}),
          find_clean_suggestion: true,
        });
        if (isCurrent()) {
          setLivePreview(res.data || null);
          setLastCleanDate(res.data?.suggested_clean_date || null);
        }
      } catch (err) {
        if (!isCurrent()) return;
        setLivePreview(null);
        setLivePreviewError(extractError(err, 'Önizleme alınamadı.'));
      } finally {
        if (isCurrent()) setLoadingLivePreview(false);
      }
    },
    [canPreviewPlan, isSelectedSampleBlocked, templateCode, startDate, studyCode, selectedSampleId, selectedSdId, calendarData.studies]
  );

  useEffect(() => {
    if (!isFormOpen || !selectedSampleId || isSelectedSampleBlocked || !templateCode || !startDate) {
      previewRequest.current += 1;
      setLoadingLivePreview(false);
      setLivePreview(null);
      return;
    }
    const timer = setTimeout(() => {
      runLivePreview();
    }, 220);
    return () => {
      clearTimeout(timer);
      previewRequest.current += 1;
    };
  }, [isFormOpen, templateCode, startDate, studyCode, selectedSampleId, selectedSdId, runLivePreview]);

  const clearPrefill = () => {
    setPrefill(null);
    selectionVersion.current += 1;
    setResult(null);
    setLastCleanDate(null);
    setStudyCode('');
    setStartDate('');
    setSelectedSdId('');
    navigate(location.pathname, { replace: true, state: null });
  };

  const prefillEdited =
    prefill && (studyCode !== (prefill.study_code || '') || startDate !== (prefill.start_date || todayISO()));

  const allSelectableTemplates = catalogTemplates.length > 0 ? catalogTemplates : templates;
  const template = allSelectableTemplates.find((t) => t.code === templateCode) || templates.find((t) => t.code === templateCode);
  const selectedTemplateReadiness = livePreview?.protocol_readiness || template?.protocol_readiness || null;
  const canDraftSelectedProtocol = hasProtocolCapability(selectedTemplateReadiness, 'draft_schedule', true);
  const canApproveSelectedProtocol = hasProtocolCapability(selectedTemplateReadiness, 'operational_plan_approval', true);
  const resultReadiness =
    result?.protocol_readiness ||
    allSelectableTemplates.find((t) => t.code === (result?.template_code || result?.template?.code))?.protocol_readiness ||
    null;
  const resultLifecycleBadge = getLifecycleBadge(resultReadiness || result);
  const canApproveResultProtocol = hasProtocolCapability(resultReadiness, 'operational_plan_approval', true);
  const canExportResultPlanDocx = hasProtocolCapability(resultReadiness, 'study_plan_docx', true);

  const matchedFormStudy = useMemo(() => {
    const codeUpper = (studyCode || '').trim().toUpperCase();
    if (!codeUpper) return null;
    if (
      result &&
      (result.study_code || '').toUpperCase() === codeUpper &&
      result.acclimatization_start_date === startDate
    ) {
      return result;
    }
    return (
      calendarData.studies.find(
        (s) =>
          (s.study_code || '').toUpperCase() === codeUpper &&
          s.acclimatization_start_date === startDate
      ) || null
    );
  }, [studyCode, startDate, result, calendarData.studies]);


  const preview = useMemo(() => {
    if (!template || !startDate) return [];
    if (matchedFormStudy?.steps?.length === template.steps.length) {
      return template.steps.map((s, idx) => {
        const stStep = matchedFormStudy.steps[idx];
        const dt = stStep?.planned_start ? new Date(stStep.planned_start) : new Date(startDate);
        return {
          ...s,
          day: stStep?.study_day ?? s.day,
          date: dt,
          weekend: dt.getDay() === 0,
        };
      });
    }
    const [y, m, d] = startDate.split('-').map(Number);
    return template.steps.map((s) => {
      const dt = new Date(y, m - 1, d + s.day);
      return { ...s, date: dt, weekend: dt.getDay() === 0 };
    });
  }, [template, startDate, matchedFormStudy]);

  const weekendLocked = useMemo(() => {
    if (matchedFormStudy) {
      const activeWeekendConflicts = (matchedFormStudy.conflicts || []).filter(
        (c) => c.conflict_type === 'WEEKEND_OVERLAP'
      );
      if (activeWeekendConflicts.length === 0) return [];
    }
    return preview.filter((s) => s.weekend && s.is_biological_fixed_time);
  }, [preview, matchedFormStudy]);

  const commitSchedule = async (autoApprove = false) => {
    if (isReadOnly) return;
    if (!canDraftPlan || !canSaveSelection || isSelectedSampleBlocked || !startDate || !templateCode || !selectedSdId) return;
    setSubmitting(true);
    setError(null);
    setResolutionNotice(null);
    try {
      const dossierExtras = prefill
        ? {
            ...(prefill.source_document_id ? { source_document_id: prefill.source_document_id } : {}),
            ...(prefill.source_document_ids ? { source_document_ids: prefill.source_document_ids } : {}),
            ...(prefill.test_type ? { test_type: prefill.test_type } : {}),
            ...(prefill.guideline ? { guideline: prefill.guideline } : {}),
            ...(prefill.sponsor_name ? { sponsor_name: prefill.sponsor_name } : {}),
            ...(prefill.sponsor_contact ? { sponsor_contact: prefill.sponsor_contact } : {}),
            ...(prefill.test_item_name ? { test_item_name: prefill.test_item_name } : {}),
            ...(prefill.test_item_batch || prefill.lot_batch_no
              ? { test_item_batch: prefill.test_item_batch || prefill.lot_batch_no }
              : {}),
            ...(prefill.test_item_storage_condition || prefill.storage_conditions
              ? { test_item_storage_condition: prefill.test_item_storage_condition || prefill.storage_conditions }
              : {}),
            ...(prefill.manufacture_date ? { manufacture_date: prefill.manufacture_date } : {}),
            ...(prefill.expiry_date ? { expiry_date: prefill.expiry_date } : {}),
            ...(prefill.physical_state ? { physical_state: prefill.physical_state } : {}),
            ...(prefill.sterility ? { sterility: prefill.sterility } : {}),
            ...(prefill.extraction_polar !== undefined && prefill.extraction_polar !== null
              ? { extraction_polar: prefill.extraction_polar }
              : {}),
            ...(prefill.extraction_polar_solvent ? { extraction_polar_solvent: prefill.extraction_polar_solvent } : {}),
            ...(prefill.extraction_non_polar !== undefined && prefill.extraction_non_polar !== null
              ? { extraction_non_polar: prefill.extraction_non_polar }
              : {}),
            ...(prefill.extraction_non_polar_solvent
              ? { extraction_non_polar_solvent: prefill.extraction_non_polar_solvent }
              : {}),
            ...(prefill.extraction_ratio ? { extraction_ratio: prefill.extraction_ratio } : {}),
            ...(prefill.extraction_conditions ? { extraction_conditions: prefill.extraction_conditions } : {}),
            ...(prefill.animal_species_strain ? { animal_species_strain: prefill.animal_species_strain } : {}),
            ...(prefill.animal_count ? { animal_count: prefill.animal_count } : {}),
            ...(prefill.animal_birth_date ? { animal_birth_date: prefill.animal_birth_date } : {}),
            ...(prefill.requested_start_period ? { requested_start_period: prefill.requested_start_period } : {}),
            ...(prefill.dossier_metadata ? { dossier_metadata: prefill.dossier_metadata } : {}),
          }
        : {};
      const res = await scheduleStudy({
        sample_id: selectedSampleId,
        acclimatization_start_date: startDate,
        template_code: templateCode,
        auto_approve: Boolean(autoApprove),
        ...(selectedSdId ? { study_director_id: parseInt(selectedSdId, 10) } : {}),
        ...(prefill?.former_study_director_name
          ? { former_study_director_name: prefill.former_study_director_name }
          : {}),
        ...dossierExtras,
      });
      setResult(res.data);
      setLivePreview(null);
      if (res.data?.study_status === 'APPROVED') {
        setResolutionNotice(
          res.data.approval_message ||
            `'${res.data.study_code}' çalışma planı onaylandı ve Aktif Çalışmalar (APPROVED) listesine alındı.`
        );
        setIsFormOpen(false);
      } else {
        setResolutionNotice(
          t(
            `'${res.data?.study_code || studyCode.trim()}' taslak planı (DRAFT) kaydedildi.`,
            `Draft plan (DRAFT) saved for '${res.data?.study_code || studyCode.trim()}'.`
          )
        );
      }
      if (res.data?.acclimatization_start_date) {
        setDailyDate(res.data.acclimatization_start_date);
        setWeekStart(toMondayISO(res.data.acclimatization_start_date));
      }
      await Promise.all([loadCalendar(res.data?.study_id), loadPendingSamples()]);
      onScheduled?.();
    } catch (err) {
      setError(extractError(err, 'Planlama isteği başarısız oldu.'));
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    await runLivePreview();
  };

  const handleApplyResolution = async (conflictId, resolution) => {
    setError(null);
    setResolutionNotice(null);
    try {
      const res = await applyConflictResolution(conflictId, {
        action: resolution.action,
        ...(resolution.target_user_id ? { target_user_id: resolution.target_user_id } : {}),
      });
      setResult(res.data);
      if (res.data?.resolution_applied?.message) {
        setResolutionNotice(res.data.resolution_applied.message);
      }
      await loadCalendar(res.data?.study_id);
      onScheduled?.();
    } catch (err) {
      setError(extractError(err, 'Çözüm uygulanırken hata oluştu.'));
    }
  };

  const handleApproveStudy = async () => {
    if (!result?.study_id || !canApprovePlan) return;
    setApproving(true);
    setError(null);
    setResolutionNotice(null);
    try {
      const res = await approveStudyPlan(result.study_id);
      setResult(res.data);
      setResolutionNotice(
        res.data?.approval_message ||
          `'${result.display_study_code || result.study_code}' çalışma planı onaylandı ve Aktif Çalışmalar (APPROVED) listesine alındı.`
      );
      await Promise.all([loadCalendar(res.data?.study_id), loadPendingSamples()]);
      onScheduled?.();
    } catch (err) {
      setError(extractError(err, 'Çalışma planı onaylanırken hata oluştu.'));
    } finally {
      setApproving(false);
    }
  };

  const handleRequestScheduleRevision = async () => {
    if (!result?.study_id || !canApprovePlan || revisionReason.trim().length < 3) return;
    setRequestingRevision(true);
    setError(null);
    setResolutionNotice(null);
    try {
      const res = await requestScheduleRevision(result.study_id, { reason: revisionReason.trim() });
      setResult(res.data);
      setRevisionOpen(false);
      setRevisionReason('');
      setResolutionNotice(
        `'${result.display_study_code || result.study_code}' için tarih revizyon talebi Çalışma Yöneticisine iletildi.`
      );
      await loadCalendar(res.data?.study_id);
      onScheduled?.();
    } catch (err) {
      setError(extractError(err, 'Tarih revizyon talebi kaydedilirken hata oluştu.'));
    } finally {
      setRequestingRevision(false);
    }
  };

  const handleDownloadStudyPlan = async () => {
    if (!result?.study_id) return;
    setDownloadingDocx(true);
    setError(null);
    try {
      await downloadStudyPlanDocx(result.study_id, result.export_study_code || result.study_code);
    } catch (err) {
      setError(await extractBlobError(err, 'Study Plan (.docx) indirilemedi.'));
    } finally {
      setDownloadingDocx(false);
    }
  };

  const handleRecomputeAllConflicts = async () => {
    if (isReadOnly) return;
    setRecomputingConflicts(true);
    setError(null);
    setResolutionNotice(null);
    try {
      const res = await recomputeConflicts();
      const d = res.data || {};
      await loadCalendar(result?.study_id);
      if (result?.study_id) {
        const detail = await getStudySchedule(result.study_id).catch(() => null);
        if (detail?.data) setResult(detail.data);
      }
      onScheduled?.();
      setResolutionNotice(
        `Tüm çakışmalar yeniden hesaplandı: ${d.confirmed_conflicts ?? 0} gerçek çakışma, ${d.missing_info_conflicts ?? 0} eksik bilgi kaynaklı olası çakışma (${d.total_completed_steps ?? 0} geçmiş adım TAMAMLANDI).`
      );
    } catch (err) {
      setError(extractError(err, 'Çakışmalar yeniden hesaplanırken hata oluştu.'));
    } finally {
      setRecomputingConflicts(false);
    }
  };

  const handlePreviewBioRevision = async (targetStudyId = null) => {
    const sid = targetStudyId || result?.study_id;
    if (!sid) return;
    setLoadingBioPreview(true);
    setBioRevisionError(null);
    try {
      const res = await getBiologicalRevisionPreview(sid);
      setBioRevisionPreview(res.data || null);
    } catch (err) {
      setBioRevisionError(extractError(err, 'Biyolojik plan revizyonu önizlemesi alınamadı.'));
    } finally {
      setLoadingBioPreview(false);
    }
  };

  const handleApproveBioRevision = async () => {
    if (!result?.study_id || !canApprovePlan) return;
    const domVal =
      typeof document !== 'undefined'
        ? document.getElementById('bioRevisionReasonInput')?.value
        : '';
    const trimmedReason = (bioRevisionReason || domVal || '').trim();
    if (!trimmedReason) {
      setBioRevisionError('Biyolojik plan revizyonunu onaylamak için gerekçe girilmesi zorunludur.');
      return;
    }
    if (!bioRevisionPreview?.preview_token) {
      setBioRevisionError('Biyolojik plan revizyonunu onaylamadan önce güncel revizyon önizlemesi alınmalıdır.');
      return;
    }
    setApprovingBioRevision(true);
    setBioRevisionError(null);
    setError(null);
    setResolutionNotice(null);
    try {
      const res = await approveBiologicalRevision(result.study_id, {
        reason: trimmedReason,
        preview_token: bioRevisionPreview.preview_token,
      });
      if (res.data) {
        setResult(res.data);
      }
      setBioRevisionReason('');
      await handlePreviewBioRevision(result.study_id);
      await loadCalendar(result.study_id);
      onScheduled?.();
      setResolutionNotice(
        `'${result.display_study_code || result.study_code}' için SD biyolojik plan revizyonu onaylandı ve uygun bekleyen adımların yeni saatleri resmî takvime işlendi.`
      );
    } catch (err) {
      setBioRevisionError(extractError(err, 'Biyolojik plan revizyonu onaylanırken hata oluştu.'));
    } finally {
      setApprovingBioRevision(false);
    }
  };

  const syncFormWithStudy = (st) => {
    if (!st) return;
    if (st.study_code) setStudyCode(st.study_code);
    if (st.acclimatization_start_date) {
      setStartDate(st.acclimatization_start_date);
      setDailyDate(st.acclimatization_start_date);
      setWeekStart(toMondayISO(st.acclimatization_start_date));
    } else {
      setStartDate('');
    }
    const matchedSample = trackingSamples.find((s) => s.study_code === st.study_code);
    if (matchedSample) {
      setTemplateCode(resolveTemplateForSample(matchedSample, templates));
    } else {
      const tplCode = st.template_code || st.template?.code;
      setTemplateCode(tplCode || '');
    }
    setSelectedSdId(st.study_director_id ? String(st.study_director_id) : '');
    setLivePreviewError(null);
  };

  const handleSelectStudyCard = (st) => {
    selectionVersion.current += 1;
    setLivePreview(null);
    setLastCleanDate(null);
    if (prefill && prefill.study_code !== st.study_code) setPrefill(null);
    if (st?.study_id !== result?.study_id) {
      setBioRevisionPreview(null);
      setBioRevisionError(null);
      setBioRevisionReason('');
    }
    setResult(st);
    setError(null);
    setResolutionNotice(null);
    syncFormWithStudy(st);
    if (st?.study_id) {
      getStudySchedule(st.study_id)
        .then((detailRes) => {
          if (detailRes?.data) setResult((current) => current?.study_id === st.study_id ? detailRes.data : current);
        })
        .catch(() => {});
    }
  };

  const filteredStudiesList = useMemo(() => {
    const q = (studySearchQuery || '').trim().toLowerCase();
    return (calendarData.studies || []).filter((st) => {
      if (studyStatusFilter === 'DRAFT' && st.study_status !== 'DRAFT') return false;
      if (studyStatusFilter === 'APPROVED' && st.study_status === 'DRAFT') return false;
      if (studyStatusFilter === 'CRITICAL' && !(st.critical_conflicts > 0)) return false;
      if (!q) return true;
      const hay = `${st.display_study_code || ''} ${st.study_code || ''} ${st.title || ''} ${st.sponsor_name || ''} ${st.test_item_name || ''} ${st.study_director_name || ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [calendarData.studies, studySearchQuery, studyStatusFilter]);

  const studyFilterCounts = useMemo(() => {
    const list = calendarData.studies || [];
    return {
      ALL: list.length,
      DRAFT: list.filter((s) => s.study_status === 'DRAFT').length,
      APPROVED: list.filter((s) => s.study_status !== 'DRAFT').length,
      CRITICAL: list.filter((s) => s.critical_conflicts > 0).length,
    };
  }, [calendarData.studies]);

  const handleLoadIntoForm = (st) => {
    handleSelectStudyCard(st);
    setIsFormOpen(true);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const hasConflicts = result && result.total_conflicts > 0;
  const conflictStepIds = useMemo(
    () => new Set((result?.conflicts || []).flatMap((c) => c.step_ids || (c.step_id ? [c.step_id] : []))),
    [result]
  );


  const weekDays = useMemo(() => {
    const monday = toMondayISO(weekStart);
    return Array.from({ length: 7 }, (_, i) => {
      const iso = addDaysISO(monday, i);
      return {
        iso,
        dayName: DAY_NAMES_TR[i],
        isWeekend: i === 6,
      };
    });
  }, [weekStart]);

  const handleExportOperationPlan = async (view) => {
    setDownloadingExcel(true);
    setError(null);
    try {
      await downloadOperationPlanExcel({
        view,
        target_date:
          view === 'study'
            ? result?.acclimatization_start_date || dailyDate
            : view === 'weekly'
              ? toMondayISO(weekStart)
              : dailyDate,
        ...(view === 'study'
          ? { study_code: result?.study_code }
          : calendarStudyFilter === 'ALL'
            ? {}
            : { study_code: calendarStudyFilter }),
      });
    } catch (err) {
      setError(await extractBlobError(err, 'Operasyon planı Excel çıktısı indirilemedi.'));
    } finally {
      setDownloadingExcel(false);
    }
  };

  const calendarFilter = () => (
    <select
      aria-label="Operasyon planı çalışma filtresi"
      value={calendarStudyFilter}
      onChange={(e) => setCalendarStudyFilter(e.target.value)}
      className="border border-slate-300 rounded-md px-2.5 py-1.5 text-xs bg-white font-medium text-slate-700"
    >
      <option value="ALL">Tüm Çalışmalar ({calendarData.studies.length})</option>
      {calendarData.studies.map((st) => (
        <option key={st.study_id} value={st.study_code}>
          {st.display_study_code || st.study_code} {st.display_study_code && st.display_study_code !== st.study_code && st.title ? `· ${st.title}` : ''} ({st.study_status === 'DRAFT' ? 'TASLAK' : st.study_status || 'Bilinmiyor'})
        </option>
      ))}
    </select>
  );

  const exportPlanButton = (view) => (
    <button
      type="button"
      data-testid={`export-operation-${view}`}
      disabled={downloadingExcel || !(view === 'weekly' ? weekStart : dailyDate)}
      onClick={() => handleExportOperationPlan(view)}
      className="inline-flex items-center gap-1 border border-slate-300 rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
    >
      {downloadingExcel ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <FileDown className="w-3.5 h-3.5" />}
      Excel İndir (.xlsx)
    </button>
  );

  const filteredAllSteps = useMemo(() => {
    if (calendarStudyFilter === 'ALL') return calendarData.all_steps;
    return calendarData.all_steps.filter((s) => s.study_code === calendarStudyFilter);
  }, [calendarData.all_steps, calendarStudyFilter]);

  const stepsByDay = useMemo(() => {
    const map = {};
    for (const s of filteredAllSteps) {
      const d = (s.planned_start || '').slice(0, 10);
      if (!map[d]) map[d] = [];
      map[d].push(s);
    }
    return map;
  }, [filteredAllSteps]);


  const dailySteps = useMemo(() => stepsByDay[dailyDate] || [], [stepsByDay, dailyDate]);
  const hourlySlots = useMemo(() => {
    const hours = Array.from({ length: 11 }, (_, idx) => 8 + idx);
    return hours.map((h) => {
      const slotStart = new Date(`${dailyDate}T${String(h).padStart(2, '0')}:00:00`);
      const slotEnd = new Date(`${dailyDate}T${String(h + 1).padStart(2, '0')}:00:00`);
      const matching = dailySteps.filter((s) => {
        const ps = new Date(s.planned_start);
        const pe = new Date(s.planned_end);
        return ps < slotEnd && pe > slotStart;
      });
      return {
        hourLabel: `${String(h).padStart(2, '0')}:00`,
        steps: matching,
      };
    });
  }, [dailyDate, dailySteps]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">
            {isPlanningOnly ? 'Çalışma Planlama' : isCalendarOnly ? 'Takvim' : 'Çalışma Planlama & Takvim'}
          </h2>
        </div>


        <div className="flex flex-wrap items-center gap-2">
          {!isCalendarOnly && canResolveConflicts && (
            <button
              type="button"
              disabled={recomputingConflicts}
              onClick={handleRecomputeAllConflicts}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-900 bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800 shadow-xs transition disabled:opacity-60"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${recomputingConflicts ? 'animate-spin' : ''}`} />
              <span>{t('Çakışmaları Yeniden Hesapla', 'Recompute Conflicts')}</span>
            </button>
          )}
          {!isPlanningOnly && (
            <div className="inline-flex rounded-lg border border-slate-300 bg-white p-1 shadow-xs">
              {!isCalendarOnly && (
                <button
                  type="button"
                  onClick={() => setViewMode('study')}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition ${
                    viewMode === 'study'
                      ? 'bg-slate-900 text-white shadow-xs'
                      : 'text-slate-600 hover:bg-slate-100'
                  }`}
                >
                  <Layers className="w-3.5 h-3.5" />
                  <span>Çalışma Detay & Gantt</span>
                </button>
              )}
              <button
                type="button"
                onClick={() => setViewMode('weekly')}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition ${
                  viewMode === 'weekly'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <CalendarIcon className="w-3.5 h-3.5" />
                <span>Haftalık Master Takvim (Pzt–Paz)</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode('daily')}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold transition ${
                  viewMode === 'daily'
                    ? 'bg-slate-900 text-white shadow-xs'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <Clock className="w-3.5 h-3.5" />
                <span>Günlük Saatlik Akış (08:00–18:00)</span>
              </button>
            </div>
          )}
        </div>
      </div>


      {!isCalendarOnly && <div className="bg-white border border-slate-200 rounded-lg shadow-xs overflow-hidden">
        <button
          type="button"
          data-testid="toggle-studies-list-btn"
          onClick={() => setIsStudiesListOpen((v) => !v)}
          className="w-full px-4 py-3 flex flex-wrap items-center justify-between gap-2 text-left hover:bg-slate-50 transition"
        >
          <div className="flex items-center gap-2">
            {isStudiesListOpen ? (
              <ChevronDown className="w-4 h-4 text-slate-500" />
            ) : (
              <ChevronRight className="w-4 h-4 text-slate-500" />
            )}
            <CalendarIcon className="w-4 h-4 text-slate-500" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800">
              Kayıtlı & Taslak Çalışmalar ({calendarData.studies.length})
            </h3>
            {result?.study_code && (
              <span className="font-mono text-[11px] font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-700 border border-slate-200">
                Seçili: {result.display_study_code || result.study_code}
              </span>
            )}
          </div>
          <span className="text-[11px] text-slate-500">
            {isStudiesListOpen
              ? 'Paneli daraltmak için tıklayın'
              : 'Çalışma listesini, arama ve filtreleri açmak için tıklayın'}
          </span>
        </button>

        {isStudiesListOpen && (
          <div className="border-t border-slate-200 p-4 space-y-3">

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="relative flex-1 min-w-[240px] max-w-md">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={studySearchQuery}
                  onChange={(e) => setStudySearchQuery(e.target.value)}
                  placeholder="GLP kodu, test, sponsor ara..."
                  className="w-full border border-slate-300 rounded-md pl-8 pr-7 py-1.5 text-xs bg-white focus:outline-none focus:ring-2 focus:ring-slate-900"
                />
                {studySearchQuery && (
                  <button
                    type="button"
                    onClick={() => setStudySearchQuery('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
                    title="Aramayı temizle"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                {[
                  { key: 'ALL', label: 'Tümü' },
                  { key: 'DRAFT', label: 'Taslak' },
                  { key: 'APPROVED', label: 'Onaylı' },
                  { key: 'CRITICAL', label: 'Kritik Çakışmalı' },
                ].map((f) => {
                  const active = studyStatusFilter === f.key;
                  return (
                    <button
                      key={f.key}
                      type="button"
                      onClick={() => setStudyStatusFilter(f.key)}
                      className={`px-2.5 py-1 rounded-md text-xs font-semibold border transition ${
                        active
                          ? 'bg-slate-900 text-white border-slate-900'
                          : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                      }`}
                    >
                      {f.label} ({studyFilterCounts[f.key] ?? 0})
                    </button>
                  );
                })}
              </div>
            </div>

            {loadingCalendar && calendarData.studies.length === 0 ? (
              <p className="text-xs text-slate-400 py-2">Kayıtlı çalışmalar yükleniyor…</p>
            ) : filteredStudiesList.length === 0 ? (
              <p className="text-xs text-slate-500 py-2">
                Arama veya filtre kriterlerine uygun çalışma bulunamadı.
              </p>
            ) : (
              <div className="max-h-[420px] overflow-y-auto pr-1 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                {filteredStudiesList.map((st) => {
                  const isSelected = result?.study_id === st.study_id;
                  const isDraft = st.study_status === 'DRAFT';
                  return (
                    <div
                      key={st.study_id}
                      data-testid={`study-card-${st.study_code}`}
                      onClick={() => handleSelectStudyCard(st)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') handleSelectStudyCard(st);
                      }}
                      className={`cursor-pointer rounded-lg border p-3.5 transition text-left flex flex-col justify-between gap-2 ${
                        isSelected
                          ? 'border-blue-500 bg-blue-50/50 shadow-xs'
                          : 'border-slate-200 hover:border-blue-300 hover:bg-slate-50'
                      }`}
                    >
                      <div className="space-y-1.5 min-w-0">
                        <div className="flex items-start justify-between gap-2">
                          <span
                            className="font-mono text-xs font-bold text-slate-900 truncate max-w-[165px]"
                            title={st.display_study_code || st.study_code}
                          >
                            {st.display_study_code || st.study_code}
                          </span>
                          <div className="shrink-0 flex flex-wrap items-center justify-end gap-1">
                            {st.critical_conflicts > 0 ? (
                              <span className="shrink-0 text-[10px] font-bold px-2 py-0.5 rounded bg-red-600 text-white">
                                {st.critical_conflicts} KRİTİK
                              </span>
                            ) : st.warning_conflicts > 0 ? (
                              <span className="shrink-0 text-[10px] font-bold px-2 py-0.5 rounded bg-amber-500 text-white">
                                {st.warning_conflicts} UYARI
                              </span>
                            ) : (
                              <span className="shrink-0 text-[10px] font-semibold px-2 py-0.5 rounded border border-[#6ee7b7] bg-[#ecfdf5] text-[#065f46] dark:bg-[#062e22] dark:text-[#a7f3d0] dark:border-emerald-500/45">
                                Çakışmasız
                              </span>
                            )}
                            <span
                              className={`shrink-0 text-[10px] font-bold px-2 py-0.5 rounded border ${
                                isDraft
                                  ? 'bg-amber-50 text-amber-800 border-amber-300'
                                  : 'bg-[#ecfdf5] text-[#065f46] border-[#6ee7b7] dark:bg-[#062e22] dark:text-[#a7f3d0] dark:border-emerald-500/45'
                              }`}
                            >
                              {isDraft ? 'TASLAK' : 'ONAYLI'}
                            </span>
                          </div>
                        </div>

                        <p className="text-xs font-medium text-slate-700 truncate" title={st.title}>
                          {st.title}
                        </p>
                        {(st.template_code || st.template?.code) && (() => {
                          const stBadge = getLifecycleBadge(st.protocol_readiness || st);
                          return (
                            <div className="flex flex-wrap items-center gap-1">
                              <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded border ${stBadge.cls}`}>
                                {st.template_code || st.template?.code} · {stBadge.shortLabel}
                              </span>
                            </div>
                          );
                        })()}
                        {st.sponsor_name && (
                          <p className="text-[11px] text-slate-500 truncate">Sponsor: {st.sponsor_name}</p>
                        )}
                      </div>

                      <div className="pt-2 border-t border-slate-200/70 flex items-center justify-between text-[11px] text-slate-600">
                        <span>
                          Gün 0: <strong>{st.acclimatization_start_date}</strong> · {st.total_new_steps} adım
                        </span>
                        {isDraft && canPreviewPlan && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleLoadIntoForm(st);
                            }}
                            className="inline-flex items-center gap-1 text-blue-700 hover:underline font-medium shrink-0"
                            title="Bu taslağın kodunu ve tarihini yukarıdaki forma aktar"
                          >
                            <Edit3 className="w-3 h-3" />
                            <span>Forma Aktar</span>
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </div>}

      {isReadOnly && (
        <div className="flex items-center gap-2.5 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          <Eye className="w-4 h-4 text-amber-700 shrink-0" />
          <span>
            {canPreviewPlan
              ? 'Takvimi inceleyebilir ve farklı tarihler için plan önizlemesi yapabilirsiniz.'
              : 'Takvim, iş yükü ve çakışma bilgilerini görüntüleyebilirsiniz.'}

          </span>
        </div>
      )}

      {prefill && viewMode === 'study' && (
        <div className="rounded-lg border border-blue-300 bg-blue-50 px-4 py-3 text-xs text-blue-900">
          <div className="flex items-start gap-2.5">
            <Sparkles className="w-4 h-4 text-slate-500 shrink-0 mt-0.5" />
            <div className="flex-1 space-y-1">
              <p>
                <strong>
                  {prefill.from_dossier
                    ? 'Birleştirilmiş Çalışma Dosyası Özeti (Master Study Profile) aktarıldı:'
                    : 'Form belgeden otomatik dolduruldu:'}
                </strong>{' '}
                <span className="font-mono">{prefill.source_filename}</span>
                {prefill.source_document_id && !prefill.from_dossier && ` (Belge #${prefill.source_document_id})`}
                {prefill.test_type && <> · Test: <strong>{prefill.test_type}</strong></>}
                {prefill.guideline && <> · Kılavuz: <strong>{prefill.guideline}</strong></>}
              </p>
              {(prefill.sponsor_name ||
                prefill.test_item_name ||
                prefill.test_item_batch ||
                prefill.extraction_polar !== null ||
                prefill.extraction_non_polar !== null ||
                prefill.animal_species_strain) && (
                <div className="grid grid-cols-2 md:grid-cols-4 gap-2 pt-1.5 pb-1">
                  {prefill.sponsor_name && (
                    <div className="bg-white/80 rounded border border-blue-200 px-2.5 py-1.5">
                      <span className="block text-[10px] uppercase text-blue-600 font-semibold">Sponsor</span>
                      <span className="font-medium text-slate-800">{prefill.sponsor_name}</span>
                    </div>
                  )}
                  {prefill.test_item_name && (
                    <div className="bg-white/80 rounded border border-blue-200 px-2.5 py-1.5">
                      <span className="block text-[10px] uppercase text-blue-600 font-semibold">Test Maddesi & Lot</span>
                      <span className="font-medium text-slate-800">
                        {prefill.test_item_name}
                        {(prefill.test_item_batch || prefill.lot_batch_no) &&
                          ` (Lot: ${prefill.test_item_batch || prefill.lot_batch_no})`}
                      </span>
                    </div>
                  )}
                  {(prefill.extraction_polar !== null || prefill.extraction_non_polar !== null) && (
                    <div className="bg-white/80 rounded border border-blue-200 px-2.5 py-1.5">
                      <span className="block text-[10px] uppercase text-blue-600 font-semibold">Ekstraksiyon</span>
                      <span className="font-medium text-slate-800">
                        Polar:{' '}
                        {prefill.extraction_polar === true
                          ? `Evet (${prefill.extraction_polar_solvent || (isIntracutaneousProtocol(template) ? 'Salin' : 'Belirtilmedi')})`
                          : prefill.extraction_polar === false
                            ? 'Hayır'
                            : '—'}
                        {' · '}
                        Apolar:{' '}
                        {prefill.extraction_non_polar === true
                          ? `Evet (${prefill.extraction_non_polar_solvent || (isIntracutaneousProtocol(template) ? 'Yağ' : 'Belirtilmedi')})`
                          : prefill.extraction_non_polar === false
                            ? 'Hayır'
                            : '—'}
                      </span>
                    </div>
                  )}
                  {(prefill.animal_species_strain || prefill.animal_count) && (
                    <div className="bg-white/80 rounded border border-blue-200 px-2.5 py-1.5">
                      <span className="block text-[10px] uppercase text-blue-600 font-semibold">Hayvan Bilgisi</span>
                      <span className="font-medium text-slate-800">
                        {prefill.animal_species_strain || '—'}
                        {prefill.animal_count && ` (${prefill.animal_count})`}
                      </span>
                    </div>
                  )}
                </div>
              )}
              <p className="text-blue-800">
                Değerler yapay zeka önerisidir. Göndermeden önce belgeyle karşılaştırın; gönderim, tüm çalışma dosyası
                profilini çalışmaya kaydeder ve denetim izine işler.
              </p>
              {(prefill.sd_resolution?.requires_handover ||
                prefill.sd_resolution?.status === 'MULTIPLE_CANDIDATES' ||
                (prefill.sd_resolution?.candidates || []).length > 1) && (
                <div className="mt-2 rounded-md border border-amber-400 bg-amber-50 px-3 py-2.5 text-amber-950 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-start gap-2 flex-1 min-w-[260px]">
                    <UserCheck className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
                    <div className="space-y-1.5">
                      <span>
                        <strong>
                          {prefill.sd_resolution.status === 'MULTIPLE_CANDIDATES' ||
                          (prefill.sd_resolution.candidates || []).length > 1
                            ? 'Çalışma Direktörü Aday Seçimi Gerekli:'
                            : 'SD Devir Uyarısı:'}
                        </strong>{' '}
                        {prefill.sd_resolution.message}
                      </span>
                      {(prefill.sd_resolution.candidates || []).length > 0 && (
                        <ul data-testid="sd-candidate-sources" className="space-y-1 text-[11px] text-amber-900">
                          {prefill.sd_resolution.candidates.map((cand, idx) => (
                            <li
                              key={`${cand.source_doc_id || idx}-${cand.document_sd_name}`}
                              className="flex flex-wrap items-center gap-1.5"
                            >
                              <span className="font-semibold">{cand.document_sd_name}</span>
                              {cand.source_filename && (
                                <span className="font-mono px-1.5 py-0.5 rounded bg-white/90 border border-amber-300 text-slate-700">
                                  {cand.source_filename}
                                  {cand.source_page ? ` · Sayfa ${cand.source_page}` : ''}
                                </span>
                              )}
                              <span className="text-amber-800">
                                ({cand.matched_sd_name ? `Aktif SD: ${cand.matched_sd_name}` : 'Aktif personel listesinde yok'})
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                  {activeSds.length > 0 && (
                    <select
                      aria-label="Çalışmayı devralacak aktif SD"
                      value={selectedSdId}
                      onChange={(e) => setSelectedSdId(e.target.value)}
                      className="border border-amber-400 bg-white text-slate-900 font-semibold rounded px-2.5 py-1 text-xs"
                    >
                      <option value="">Atama yazısındaki SD'yi seçin</option>
                      {activeSds.map((sd) => (
                        <option key={sd.id} value={sd.id}>
                          {sd.full_name}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              )}
              {(prefill.evidence?.study_code || prefill.evidence?.requested_start_date) && (
                <ul className="text-[11px] text-blue-700 italic space-y-0.5 pt-0.5">
                  {prefill.evidence?.study_code && <li>“{prefill.evidence.study_code}”</li>}
                  {prefill.evidence?.requested_start_date && <li>“{prefill.evidence.requested_start_date}”</li>}
                </ul>
              )}
              {prefill.needs_review && (
                <p className="text-amber-800 font-medium flex items-center gap-1">
                  <AlertTriangle className="w-3.5 h-3.5" /> AI bu belge için manuel doğrulama önerdi.
                </p>
              )}
              {(!prefill.study_code || !prefill.start_date) && (
                <p className="text-amber-800 font-medium flex items-center gap-1">
                  <AlertTriangle className="w-3.5 h-3.5" /> Belgede bulunamayan alanları elle doldurun.
                </p>
              )}
              {prefillEdited && <p className="text-slate-600">Not: Önerilen değerlerden en az biri elle değiştirildi.</p>}
            </div>
            <button
              type="button"
              onClick={clearPrefill}
              className="text-blue-700 hover:text-blue-900"
              title="Ön doldurmayı temizle"
              aria-label="Ön doldurmayı temizle"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* Planlanmayı Bekleyen Çalışmalar (Numune Takip'ten) — Sadece TBY & SYSADMIN */}
      {viewMode === 'study' && canPreviewPlan && pendingSamples.length > 0 && (
        <div className="bg-white border border-[#D6BBFB] rounded-xl shadow-xs overflow-hidden">
          <div className="px-4 py-3 bg-[#F9F5FF] border-b border-[#E9D7FE] flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <CalendarPlus className="w-4 h-4 text-[#7F56D9]" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-[#6941C6]">
                Planlanmayı Bekleyen Çalışmalar (Numune Takip’ten) ({pendingSamples.length})
              </h3>
            </div>
            <button
              type="button"
              onClick={() => setViewMode('weekly')}
              className="text-xs font-semibold text-[#6941C6] hover:underline"
            >
              Haftalık Takvime Göz At →
            </button>
          </div>
          <div className="p-3 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2.5">
            {pendingSamples.map((sm) => {
              const isSelected = selectedSampleId === sm.id;
              return (
                <button
                  key={sm.id}
                  type="button"
                  onClick={() => selectSampleForPlanning(sm)}
                  className={`text-left rounded-lg border p-3 transition ${
                    isSelected
                      ? 'border-[#7F56D9] bg-[#F9F5FF] ring-1 ring-[#7F56D9]'
                      : 'border-[#EAECF0] bg-white hover:border-[#D6BBFB] hover:bg-[#FCFAFF]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold text-[#101828]">{sm.display_study_code || sm.study_code}</span>
                    <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-[#F4EBFF] text-[#6941C6]">
                      {sm.scheduled ? 'Taslak' : 'Planlamak İçin Seç →'}
                    </span>
                  </div>
                  <div className="mt-1 text-xs text-[#344054] truncate">
                    {sm.test_item_name || sm.requested_analysis || '—'}
                  </div>
                  <div className="mt-0.5 text-[11px] text-[#667085] truncate">
                    {sm.sponsor_name || '—'}
                    {sm.study_director_name ? ` · SD: ${sm.study_director_name}` : ''}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Tarih önizlemesi kaydetme veya onay gerektirmez. */}
      {viewMode === 'study' && canPreviewPlan && (
        <div className="bg-white border border-slate-200 rounded-xl shadow-xs overflow-hidden">
          <button
            type="button"
            onClick={() => setIsFormOpen((v) => !v)}
            className="w-full px-5 py-3.5 flex flex-wrap items-center justify-between gap-2 text-left hover:bg-slate-50 transition"
          >
            <div className="flex items-center gap-2 text-sm font-semibold text-[#6941C6]">
              {isFormOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
              <span>Planla & Tarih Önizle</span>
            </div>
            <div className="flex items-center gap-2 text-xs text-slate-500">
              {studyCode && (
                <span className="font-mono font-semibold px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                  {activeSampleContext?.official_study_code || formStudy?.display_study_code || studyCode}
                  {startDate ? ` · Gün 0: ${startDate}` : ''}
                </span>
              )}
              <span>{isFormOpen ? t('Paneli Daralt', 'Collapse Panel') : t('Formu Aç', 'Open Form')}</span>
            </div>
          </button>

          {isFormOpen && (
            <form onSubmit={handleSubmit} className="border-t border-slate-200">
              <div className="p-5 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 items-end">
                <div>
                  <dl>
                    <dt className="mb-1.5 text-xs font-medium text-slate-700">Seçili Çalışma</dt>
                    <dd id="studyCode" className="py-2 text-sm font-mono text-slate-900 cursor-default">
                      {(selectedSample || formStudy) && studyCode ? (activeSampleContext?.display_study_code || formStudy?.display_study_code || studyCode) : '—'}
                    </dd>
                  </dl>
                  {!selectedSampleId && (
                    <p className="mt-1.5 text-xs text-slate-600">
                      Planlamak için Numune &amp; Çalışma Takip’te açılmış, planlamaya uygun bir kayıt seçin.
                    </p>
                  )}
                </div>

                <div>
                  <label htmlFor="template" className="block text-xs font-medium text-slate-700 mb-1.5">
                    Test Şablonu
                  </label>
                  <select
                    id="template"
                    data-testid="planning-template-select"
                    value={isSelectedSampleBlocked ? '' : templateCode}
                    disabled={isSelectedSampleBlocked}
                    onChange={(e) => setTemplateCode(e.target.value)}
                    className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white disabled:bg-slate-50 disabled:text-slate-500 focus:outline-none focus:ring-2 focus:ring-[#7F56D9]"
                  >
                    <option value="">
                      {selectedSampleResolution?.status === 'CONFIRMATION_REQUIRED'
                        ? t('Çalışma eşleşmesi teyit bekliyor', 'Study match pending confirmation')
                        : selectedSampleResolution?.status === 'TEMPLATE_NOT_READY'
                        ? t('Planlama şablonu hazır değil', 'Planning template not ready')
                        : t('Şablon seçin', 'Select template')}
                    </option>
                    {allSelectableTemplates.map((tpl) => {
                      const badge = getLifecycleBadge(tpl);
                      const suffix = tpl.lifecycle_status && tpl.lifecycle_status !== 'PRODUCTION' ? ` [${badge.shortLabel}]` : '';
                      return (
                        <option key={tpl.code} value={tpl.code} disabled={tpl.lifecycle_status === 'NOT_READY'}>
                          {tpl.standard} — {tpl.title}{suffix}
                        </option>
                      );
                    })}
                  </select>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label htmlFor="startDate" className="block text-xs font-medium text-slate-700">
                      Deney Başlangıç Tarihi
                    </label>
                    <button
                      type="button"
                      onClick={() => setViewMode('weekly')}
                      className="text-[11px] font-medium text-[#6941C6] hover:underline"
                    >
                      Haftalık Takvime Göz At →
                    </button>
                  </div>
                  <input
                    id="startDate"
                    type="date"
                    required
                    value={startDate}
                    onChange={(e) => setStartDate(e.target.value)}
                    className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#7F56D9]"
                  />
                </div>

                <div>
                  <label htmlFor="studyDirector" className="block text-xs font-medium text-slate-700 mb-1.5">
                    Çalışma Yöneticisi (Atama Yazısı)
                  </label>
                  <select
                    id="studyDirector"
                    required
                    value={selectedSdId}
                    onChange={(e) => setSelectedSdId(e.target.value)}
                    className="w-full border border-slate-300 rounded-lg px-3 py-2 text-sm bg-white focus:outline-none focus:ring-2 focus:ring-[#7F56D9]"
                  >
                    <option value="">Çalışma Yöneticisini seçin</option>
                    {activeSds.map((sd) => (
                      <option key={sd.id} value={sd.id}>
                        {sd.full_name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {isSelectedSampleBlocked && (
                <div
                  data-testid="planning-template-blocked-notice"
                  className={`mx-5 mb-4 rounded-lg border px-3.5 py-2.5 text-xs ${
                    selectedSampleResolution?.status === 'CONFIRMATION_REQUIRED'
                      ? 'border-orange-300 bg-orange-50 text-orange-900'
                      : 'border-amber-300 bg-amber-50 text-amber-900'
                  }`}
                >
                  <p className="font-semibold">
                    {studyCodePending
                      ? t('Çalışma kodunu Test Birim Yöneticisi atamalıdır.', 'The Test Unit Manager must assign a study code.')
                      : selectedSampleResolution?.status === 'CONFIRMATION_REQUIRED'
                      ? t('Çalışma eşleşmesi teyit bekliyor', 'Study match pending confirmation')
                      : `${selectedSampleResolution.matched_test_label ? `${selectedSampleResolution.matched_test_label} — ` : ''}${t('Planlama şablonu hazır değil', 'Planning template not ready')}`}
                  </p>
                  {selectedSampleResolution?.reason && !studyCodePending && (
                    <p className="mt-0.5 text-[11px] opacity-90">{selectedSampleResolution.reason}</p>
                  )}
                </div>
              )}

              {/* Protokol Hazırlık Durumu Bandı (Taslak / Hazır Değil) */}
              {!isSelectedSampleBlocked && selectedTemplateReadiness && selectedTemplateReadiness.lifecycle_status !== 'PRODUCTION' && (
                <div className="px-5 pb-3">
                  <div
                    data-testid="planning-template-readiness-banner"
                    className={`rounded-xl border px-4 py-3 text-xs space-y-1.5 ${
                      selectedTemplateReadiness.lifecycle_status === 'DRAFT_TEST_MODE'
                        ? 'border-amber-300 bg-amber-50 text-amber-950'
                        : 'border-slate-300 bg-slate-100 text-slate-800'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold flex items-center gap-1.5">
                        <Lock className="w-3.5 h-3.5 shrink-0" />
                        {selectedTemplateReadiness.standard} — {selectedTemplateReadiness.title} ({selectedTemplateReadiness.template_version})
                      </span>
                      <span className="font-mono text-[10px] font-semibold px-2 py-0.5 rounded-full bg-white border border-current/20">
                        {selectedTemplateReadiness.readiness_status}
                      </span>
                    </div>
                    {selectedTemplateReadiness.blocking_reasons?.length > 0 && (
                      <p className="leading-relaxed">{selectedTemplateReadiness.blocking_reasons[0]}</p>
                    )}
                    {selectedTemplateReadiness.schedule_mode === 'DRAFT_PROVISIONAL' && (
                      <p className="text-[11px] opacity-90">
                        Sabit görev gün ofsetleri teyit beklediği için yalnızca deney başlangıç çapası ile taslak takvim oluşturulur; operasyonel onay ve resmî Word üretimi teyit sonrası açılır.
                      </p>
                    )}
                  </div>
                </div>
              )}

              {/* Canlı Uygunluk Önizleme Kutusu (Salt-Okunur — DB'ye Kaydetmez) */}
              <div className="px-5 pb-5 space-y-3">
                <div className="rounded-xl border border-[#EAECF0] bg-[#F9FAFB] p-4 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-[#101828]">
                      <Eye className="w-4 h-4 text-[#7F56D9]" />
                      <span>Canlı Uygunluk Önizlemesi</span>
                    </div>
                    <button
                      type="submit"
                      disabled={loadingLivePreview || !selectedSampleId || isSelectedSampleBlocked || !templateCode || !startDate}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white px-3 py-1.5 text-xs font-semibold text-[#344054] hover:bg-[#F9FAFB] disabled:opacity-50"
                    >
                      {loadingLivePreview ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <RefreshCw className="w-3.5 h-3.5" />
                      )}
                      {loadingLivePreview ? 'Önizleniyor…' : 'Uygunluğu Önizle'}
                    </button>
                  </div>

                  {livePreviewError && (
                    <div className="p-2.5 rounded-lg bg-[#FEF3F2] border border-[#FECDCA] text-xs text-[#B42318]">
                      {livePreviewError}
                    </div>
                  )}

                  {livePreview && (
                    <>
                      <div
                        className={`rounded-lg border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs ${
                          livePreview.is_clean
                            ? 'border-[#ABEFC6] bg-[#ECFDF3] text-[#027A48]'
                            : livePreview.critical_conflicts > 0 || livePreview.restricted
                            ? 'border-[#FECDCA] bg-[#FEF3F2] text-[#B42318]'
                            : 'border-[#FEDF89] bg-[#FFFAEB] text-[#B54708]'
                        }`}
                      >
                        <div className="flex items-center gap-2 font-semibold">
                          {livePreview.is_clean ? (
                            <CheckCircle2 className="w-4 h-4 shrink-0" />
                          ) : (
                            <AlertTriangle className="w-4 h-4 shrink-0" />
                          )}
                          <span>
                            {livePreview.is_clean
                              ? `Bu tarih tamamen uygun · 0 çakışma (${livePreview.steps?.length || 0} adım · Bitiş: ${livePreview.target_end_date})`
                              : `${livePreview.critical_conflicts} kritik çakışma · ${livePreview.warning_conflicts} uyarı tespit edildi`}
                          </span>
                        </div>
                        {livePreview.suggested_clean_date && (
                          <button
                            type="button"
                            onClick={() => setStartDate(livePreview.suggested_clean_date)}
                            className="inline-flex items-center gap-1.5 rounded-md bg-white border border-current/25 px-2.5 py-1 text-xs font-semibold hover:opacity-90"
                          >
                            <Sparkles className="w-3.5 h-3.5" />
                            Temiz Tarihi Dene ({livePreview.suggested_clean_date})
                          </button>
                        )}
                      </div>

                      {livePreview.restriction_notice && (
                        <div className="text-xs text-[#B42318] bg-[#FEF3F2] border border-[#FECDCA] rounded-lg px-3 py-2">
                          {livePreview.restriction_notice}
                        </div>
                      )}

                      {livePreview.conflicts?.length > 0 && (
                        <ul className="space-y-1.5">
                          {livePreview.conflicts.map((c, idx) => (
                            <li
                              key={idx}
                              className={`text-xs rounded-lg border px-3 py-2 ${
                                c.severity === 'CRITICAL'
                                  ? 'border-[#FECDCA] bg-white text-[#B42318]'
                                  : 'border-[#FEDF89] bg-white text-[#B54708]'
                              }`}
                            >
                              <span className="font-bold mr-1.5">[{c.severity}]</span>
                              <span className="font-semibold">{c.title}</span>
                              {c.reason && <p className="text-[11px] text-[#475467] mt-0.5">{c.reason}</p>}
                            </li>
                          ))}
                        </ul>
                      )}

                      {livePreview.steps?.length > 0 && (
                        <div className="overflow-x-auto rounded-lg border border-[#EAECF0] bg-white">
                          <table className="w-full text-xs">
                            <thead className="bg-[#F9FAFB] text-[#475467] uppercase tracking-wider text-[10px]">
                              <tr>
                                <th className="text-left px-3 py-2 font-semibold">Gün</th>
                                <th className="text-left px-3 py-2 font-semibold">Tarih</th>
                                <th className="text-left px-3 py-2 font-semibold">Adım</th>
                                <th className="text-left px-3 py-2 font-semibold">Saat / Süre</th>
                                <th className="text-left px-3 py-2 font-semibold">Atanan Personel</th>
                                <th className="text-left px-3 py-2 font-semibold">Durum</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-[#EAECF0]">
                              {livePreview.steps.map((st) => {
                                const dt = new Date(st.planned_start);
                                return (
                                  <tr
                                    key={st.step_order}
                                    className={st.has_conflict ? 'bg-[#FEF3F2]/50' : st.is_sunday ? 'bg-[#FFFAEB]/60' : ''}
                                  >
                                    <td className="px-3 py-2 font-mono font-semibold text-[#344054]">G{st.study_day}</td>
                                    <td className="px-3 py-2 whitespace-nowrap text-[#475467]">
                                      {dt.toLocaleDateString(lang === 'en' ? 'en-GB' : 'tr-TR', {
                                        weekday: 'short',
                                        day: '2-digit',
                                        month: '2-digit',
                                      })}
                                    </td>
                                    <td className="px-3 py-2 text-[#101828] font-medium">{st.step_name}</td>
                                    <td className="px-3 py-2 text-[#475467] whitespace-nowrap">
                                      {fmtTime(st.planned_start)} • {fmtMinutes(st.duration_minutes)}
                                    </td>
                                    <td className="px-3 py-2 text-[#344054]">
                                      {st.assignee_names?.length ? st.assignee_names.join(', ') : '—'}
                                    </td>
                                    <td className="px-3 py-2 whitespace-nowrap">
                                      {st.has_conflict ? (
                                        <span className="inline-flex rounded-full bg-[#FEF3F2] border border-[#FECDCA] px-2 py-0.5 text-[10px] font-semibold text-[#B42318]">
                                          ÇAKIŞMA
                                        </span>
                                      ) : st.is_sunday ? (
                                        <span className="inline-flex rounded-full bg-[#FFFAEB] border border-[#FEDF89] px-2 py-0.5 text-[10px] font-semibold text-[#B54708]">
                                          Pazar (Hafta Sonu)
                                        </span>
                                      ) : (
                                        <span className="inline-flex rounded-full bg-[#ECFDF3] border border-[#ABEFC6] px-2 py-0.5 text-[10px] font-semibold text-[#027A48]">
                                          Temiz
                                        </span>
                                      )}
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </>
                  )}
                </div>

                {/* Açık Kaydet / Onayla Aksiyonları */}
                <div className="flex flex-wrap items-center justify-end gap-3 pt-1">
                  <div className="flex flex-wrap items-center gap-2">
                    {canDraftPlan && (<button
                      type="button"
                      disabled={!canDraftPlan || !canDraftSelectedProtocol || submitting || !canSaveSelection || !templateCode || !startDate || !selectedSdId}
                      onClick={() => commitSchedule(false)}
                      title={!canDraftSelectedProtocol ? 'Bu test protokolü henüz taslak planlama için hazır değildir.' : undefined}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-[#D0D5DD] bg-white hover:bg-[#F9FAFB] disabled:opacity-45 text-[#344054] text-xs font-semibold px-4 py-2.5 transition"
                    >
                      {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CalendarPlus className="w-3.5 h-3.5" />}
                      Taslak Olarak Kaydet (DRAFT)
                    </button>)}
                    {canDraftPlan && hasRole('SYSADMIN', 'ADMIN') && (
                    <button
                      type="button"
                      disabled={
                        !canDraftPlan ||
                        !canApproveSelectedProtocol ||
                        submitting ||
                        !canSaveSelection ||
                        !templateCode ||
                        !startDate ||
                        !selectedSdId ||
                        (livePreview && !livePreview.can_approve_immediately)
                      }
                      onClick={() => commitSchedule(true)}
                      title={
                        !canApproveSelectedProtocol
                          ? 'Bu test şablonu için operasyonel plan onayı teyit bekleyen maddeler doğrulanana kadar kapalıdır.'
                          : 'Takvimi kilitler ve görevleri teknisyenlerin Bugünkü Görevlerim ekranına açar. Resmî Study Plan belge imzaları (SD·QA) Numune Takip’ten ayrıca takip edilir.'
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300 disabled:text-slate-500 text-white text-xs font-bold px-4 py-2.5 shadow-xs transition"
                    >
                      {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCheck className="w-4 h-4" />}
                      Operasyonel Takvimi Kaydet & Onayla
                    </button>
                    )}
                  </div>
                </div>
              </div>
            </form>
          )}
        </div>
      )}

      {error && <div className="p-4 rounded-md bg-red-50 border border-red-300 text-sm text-red-800">{error}</div>}

      {resolutionNotice && (
        <div className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-xs text-emerald-900 flex items-center gap-2.5">
          <CheckCircle2 className="w-4 h-4 text-emerald-700 shrink-0" />
          <span className="font-semibold">{resolutionNotice}</span>
        </div>
      )}


      {viewMode === 'study' && result && (
        <>

          <div className="rounded-lg border border-slate-200 bg-white p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-base font-bold text-slate-900">{result.display_study_code || result.study_code}</span>
                <span
                  className={`text-xs font-bold px-2.5 py-0.5 rounded border ${
                    result.study_status === 'DRAFT'
                      ? 'bg-amber-50 text-amber-800 border-amber-300'
                      : result.study_status === 'REPORTING'
                      ? 'bg-purple-50 text-purple-800 border-purple-300'
                      : result.study_status === 'CANCELLED'
                      ? 'bg-red-50 text-red-800 border-red-300'
                      : 'bg-emerald-50 text-emerald-800 border-emerald-300'
                  }`}
                >
                  {result.study_status === 'DRAFT'
                    ? 'TASLAK (DRAFT — Lab Müdürü Onayı Bekliyor)'
                    : result.study_status === 'REPORTING'
                    ? 'RAPOR AŞAMASINDA (REPORTING)'
                    : result.study_status === 'COMPLETED'
                    ? 'TAMAMLANDI (COMPLETED)'
                    : result.study_status === 'CANCELLED'
                    ? 'İPTAL EDİLDİ (CANCELLED)'
                    : 'ONAYLI / AKTİF (APPROVED)'}
                </span>
                {(result.template_code || result.template?.code) && (
                  <span
                    data-testid="planning-result-protocol-badge"
                    className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${resultLifecycleBadge.cls}`}
                  >
                    {result.template_code || result.template?.code}
                    {(result.template_version || resultReadiness?.template_version) ? ` · ${result.template_version || resultReadiness?.template_version}` : ''}
                    {' · '}
                    {resultLifecycleBadge.shortLabel}
                  </span>
                )}
                {result.study_director_name && (
                  <span className="text-xs text-slate-600">
                    · Aktif SD: <strong>{result.study_director_name}</strong>
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-600">
                {result.title || `${result.template?.standard} ${result.template?.title}`}
                {result.sponsor_name && <> · Sponsor: <strong>{result.sponsor_name}</strong></>}
                {result.test_item_name && <> · Test Maddesi: <strong>{result.test_item_name}</strong></>}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {result.study_status === 'DRAFT' && canApprovePlan && (
                <>
                  <button
                    type="button"
                    data-testid="planning-approve-study-btn"
                    disabled={!canApproveResultProtocol || approving || !calendarData.studies.some((s) => s.study_id === result.study_id && s.tracking_sample_id) || result.critical_conflicts > 0 || !result.steps?.length}
                    onClick={handleApproveStudy}
                    title={
                      !canApproveResultProtocol
                        ? 'Bu test şablonu için operasyonel plan onayı teyit bekleyen maddeler doğrulanana kadar kapalıdır.'
                        : result.critical_conflicts > 0
                        ? 'Planı onaylamak için önce aşağıdaki kritik çakışmaları çözün.'
                        : 'GLP Laboratuvar Müdürü onayıyla takvimi kilitler ve görevleri teknisyenlere açar.'
                    }
                    className="inline-flex items-center gap-2 bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300 disabled:text-slate-500 text-white text-xs font-bold px-4 py-2.5 rounded-lg shadow-xs transition"
                  >
                    {approving ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : !canApproveResultProtocol ? (
                      <Lock className="w-4 h-4" />
                    ) : (
                      <CheckCheck className="w-4 h-4" />
                    )}
                    <span>Çalışma Planını Onayla</span>
                  </button>
                  <button
                    type="button"
                    data-testid="planning-request-revision-btn"
                    disabled={requestingRevision}
                    onClick={() => setRevisionOpen((v) => !v)}
                    className="inline-flex items-center gap-1.5 border border-orange-300 bg-orange-50 hover:bg-orange-100 text-orange-900 text-xs font-semibold px-3.5 py-2.5 rounded-lg transition"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    <span>Tarih Revizyonu İste</span>
                  </button>
                </>
              )}

              <button
                type="button"
                data-testid="planning-download-study-plan-btn"
                disabled={downloadingDocx || !canExportResultPlanDocx}
                onClick={handleDownloadStudyPlan}
                title={
                  !canExportResultPlanDocx
                    ? 'Bu test şablonu için temiz Word Study Plan şablonu teyit beklediği için indirme kapalıdır.'
                    : 'Study Plan Taslağı İndir (.docx)'
                }
                className="inline-flex items-center gap-1.5 bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold px-4 py-2.5 rounded-lg shadow-xs transition disabled:opacity-50"
              >
                {downloadingDocx ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : !canExportResultPlanDocx ? (
                  <Lock className="w-3.5 h-3.5" />
                ) : (
                  <FileDown className="w-3.5 h-3.5" />
                )}
                <span>Study Plan Taslağı İndir (.docx)</span>
              </button>

              <button
                type="button"
                data-testid="download-study-schedule-xlsx"
                disabled={downloadingExcel || !result?.study_code}
                onClick={() => handleExportOperationPlan('study')}
                className="inline-flex items-center gap-1.5 border border-slate-300 bg-white hover:bg-slate-50 text-slate-800 text-xs font-semibold px-4 py-2.5 rounded-lg shadow-xs transition disabled:opacity-50"
              >
                {downloadingExcel ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <FileDown className="w-3.5 h-3.5" />
                )}
                <span>Study Schedule İndir (.xlsx)</span>
              </button>
            </div>
          </div>

          {result.schedule_review?.status === 'REVISION_REQUESTED' && (
            <div
              data-testid="planning-schedule-review-banner"
              className="rounded-lg border border-orange-300 bg-orange-50 px-4 py-3 text-xs text-orange-950 space-y-1"
            >
              <p className="font-semibold">GLP Laboratuvar Müdürü Tarih Revizyonu İstedi:</p>
              <p>{result.schedule_review.reason}</p>
              <p className="text-[11px] text-orange-700">
                {result.schedule_review.requested_by} · {fmtDateTime(result.schedule_review.requested_at)}
              </p>
            </div>
          )}

          {revisionOpen && result.study_status === 'DRAFT' && canApprovePlan && (
            <div
              data-testid="planning-request-revision-box"
              className="rounded-lg border border-orange-200 bg-orange-50/60 p-4 space-y-2.5 text-xs"
            >
              <p className="font-semibold text-orange-950">Tarih / Takvim Revizyon Talebi (Çalışma Yöneticisine)</p>
              <textarea
                rows={2}
                className="w-full rounded border border-orange-300 bg-white px-3 py-2 text-xs text-slate-900"
                placeholder="Revizyon gerekçesini yazın (ör. hayvan teslim takvimi nedeniyle 1 hafta ileri alınmalı)…"
                value={revisionReason}
                onChange={(e) => setRevisionReason(e.target.value)}
              />
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  data-testid="planning-request-revision-submit"
                  disabled={requestingRevision || revisionReason.trim().length < 3}
                  onClick={handleRequestScheduleRevision}
                  className="rounded-md bg-orange-700 hover:bg-orange-800 disabled:opacity-40 text-white font-semibold px-3.5 py-1.5"
                >
                  {requestingRevision ? 'Gönderiliyor…' : 'Revizyon Talebini Gönder'}
                </button>
                <button
                  type="button"
                  onClick={() => setRevisionOpen(false)}
                  className="rounded-md border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 font-medium px-3 py-1.5"
                >
                  Vazgeç
                </button>
              </div>
            </div>
          )}

          {resultReadiness && resultReadiness.lifecycle_status !== 'PRODUCTION' && (
            <div
              data-testid="planning-result-readiness-banner"
              className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-950 space-y-1.5"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 font-semibold">
                <span>
                  {resultReadiness.standard} — {resultLifecycleBadge.label} ({resultReadiness.template_version})
                </span>
                <span className="font-mono text-[10px] px-2 py-0.5 rounded bg-white border border-amber-300 text-amber-900">
                  {resultReadiness.readiness_status}
                </span>
              </div>
              {resultReadiness.blocking_reasons?.length > 0 && (
                <p>{resultReadiness.blocking_reasons[0]}</p>
              )}
              {resultReadiness.pending_confirmations?.length > 0 && (
                <div className="text-[11px] text-amber-900">
                  <strong>Teyit bekleyenler:</strong>{' '}
                  {resultReadiness.pending_confirmations.map((pc) => pc.title).join(' · ')}
                </div>
              )}
            </div>
          )}

          {result.auto_schedule_notice?.text && (
            <div className="bg-white border border-slate-200 border-l-2 border-l-amber-500 rounded-lg px-4 py-2.5 text-xs text-slate-800">
              {result.auto_schedule_notice.text}
            </div>
          )}
          <CapacityTags info={result.capacity_info} />

          {hasConflicts ? (
            <ConflictAlert
              conflicts={result.conflicts}
              steps={result.steps}
              isReadOnly={!canResolveConflicts}
              canDraftPlan={canDraftPlan && result.study_status === 'DRAFT'}
              suggestedCleanDate={
                livePreview?.suggested_clean_date ||
                lastCleanDate ||
                result.conflicts
                  ?.flatMap((c) => c.resolutions || [])
                  .find((r) => r?.suggested_date || r?.target_date)?.suggested_date ||
                result.conflicts
                  ?.flatMap((c) => c.resolutions || [])
                  .find((r) => r?.suggested_date || r?.target_date)?.target_date ||
                null
              }
              onTryCleanDate={(cleanDate) => {
                setIsFormOpen(true);
                setStartDate(cleanDate);
                runLivePreview(cleanDate);
              }}
              onApplyResolution={handleApplyResolution}
              title={
                result.critical_conflicts > 0
                  ? canResolveConflicts
                    ? `${result.display_study_code || result.study_code}: ${result.critical_conflicts} kritik çakışma — tek tık çözüm seçin`
                    : `${result.display_study_code || result.study_code}: ${result.critical_conflicts} kritik çakışma tespit edildi`
                  : canResolveConflicts
                    ? `${result.display_study_code || result.study_code}: ${result.warning_conflicts || result.total_conflicts} HAFTA SONU / MESAİ UYARISI — KARAR DESTEK SEÇENEKLERİ`
                    : `${result.display_study_code || result.study_code}: ${result.warning_conflicts || result.total_conflicts} HAFTA SONU / MESAİ UYARISI`
              }
            />
          ) : (
            <div className="rounded-lg border border-[#6ee7b7] bg-[#ecfdf5] dark:bg-[#062e22] dark:border-emerald-500/45 p-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <CheckCircle2 className="w-5 h-5 text-[#047857] dark:text-[#a7f3d0]" />
                <p className="text-sm text-[#065f46] dark:text-[#ecfdf5]">
                  <strong>{result.display_study_code || result.study_code}</strong> çakışmasız planlandı ({result.template?.standard}).{' '}
                  {result.total_new_steps} adım takvime yerleştirildi
                  {result.study_director_name && (
                    <>
                      {' '}
                      · Aktif SD: <strong>{result.study_director_name}</strong>
                    </>
                  )}
                  {result.study_status === 'DRAFT'
                    ? (!canApproveResultProtocol
                        ? '; geçici taslak takvim oluşturuldu (operasyonel onay ve resmî Word üretimi teyit beklemektedir).'
                        : '; onaylanarak aktif çalışmalara alınmaya hazırdır.')
                    : '; çalışma ONAYLI (APPROVED) statüsündedir.'}
                </p>
              </div>
            </div>
          )}


          {((result.source_deviations && result.source_deviations.length > 0) ||
            (result.revision_proposals && result.revision_proposals.length > 0) ||
            (result.ineligible_revision_steps && result.ineligible_revision_steps.length > 0) ||
            (result.biological_revisions && result.biological_revisions.length > 0) ||
            (result.steps || []).some((s) => s.actual_reference_time)) && (
            <div
              data-testid="bio-revision-section"
              className="bg-white border border-indigo-200 rounded-lg shadow-xs overflow-hidden"
            >
              <div className="px-5 py-3.5 bg-indigo-50/70 border-b border-indigo-200 flex flex-wrap items-center justify-between gap-3">
                <div className="space-y-0.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <Clock className="w-4 h-4 text-indigo-700" />
                    <h3 className="text-sm font-bold text-indigo-950">
                      Biyolojik Plan Revizyonu ve Referans Saat Sapma Yönetimi (SD Onayı)
                    </h3>
                    {result.revision_proposals?.length > 0 && (
                      <span className="text-[11px] font-bold px-2 py-0.5 rounded bg-amber-100 text-amber-900 border border-amber-300">
                        {result.revision_proposals.length} Uygun Adım Revizyon Bekliyor
                      </span>
                    )}
                    {(result.source_deviations || []).some((sd) => sd.sd_revision_approved) && (
                      <span
                        data-testid="bio-sd-approved-badge"
                        className="text-[11px] font-bold px-2 py-0.5 rounded bg-emerald-100 text-emerald-900 border border-emerald-300"
                      >
                        SD Onaylı Revizyon Uygulandı
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-slate-600">
                    Gerçek biyolojik referans saatine göre bağımlı gözlem adımlarının önerilen yeni saatlerini
                    önizleyin, engelleri denetleyin ve Çalışma Yöneticisi (SD) gerekçesiyle resmî takvime işleyin.
                  </p>
                </div>

                <button
                  type="button"
                  data-testid="preview-bio-revision-btn"
                  disabled={loadingBioPreview}
                  onClick={() => handlePreviewBioRevision(result.study_id)}
                  className="inline-flex items-center gap-1.5 bg-indigo-700 hover:bg-indigo-800 disabled:bg-slate-300 text-white text-xs font-semibold px-3.5 py-2 rounded-md shadow-xs transition"
                >
                  {loadingBioPreview ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Eye className="w-3.5 h-3.5" />
                  )}
                  <span>Revizyon Önizlemesi</span>
                </button>
              </div>

              <div className="p-5 space-y-4 text-xs">

                {(result.source_deviations || []).map((src) => (
                  <div
                    key={src.step_id || src.step_order}
                    data-testid="bio-source-summary"
                    className="rounded-md border border-slate-200 bg-slate-50 p-3.5 flex flex-wrap items-center justify-between gap-3"
                  >
                    <div className="space-y-1">
                      <div className="font-semibold text-slate-900">
                        Kaynak Referans Adımı: #{src.step_order} — {src.step_name}
                      </div>
                      <div className="flex flex-wrap items-center gap-3 text-slate-700">
                        <span>
                          Planlanan Referans:{' '}
                          <strong className="font-mono">{fmtDateTime(src.planned_reference_time)}</strong>
                        </span>
                        <span data-testid="bio-source-actual-ref">
                          Gerçek Kaynak Referans:{' '}
                          <strong className="font-mono text-indigo-900">
                            {fmtDateTime(src.actual_reference_time)}
                          </strong>
                        </span>
                        <span>
                          Tolerans: <strong>±{src.biological_tolerance_minutes} dk</strong>
                        </span>
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        data-testid="bio-source-deviation-badge"
                        className={`font-mono font-bold px-2.5 py-1 rounded border ${
                          src.exceeds_tolerance
                            ? 'bg-amber-50 text-amber-900 border-amber-300'
                            : 'bg-emerald-50 text-emerald-900 border-emerald-300'
                        }`}
                      >
                        Kaynak Sapma: {src.deviation_minutes > 0 ? `+${src.deviation_minutes}` : src.deviation_minutes} dk
                      </span>
                      <span className="text-[11px] text-slate-500 italic">
                        (Orijinal kaynak planı ve geçmiş sapma kaydı korunur)
                      </span>
                    </div>
                  </div>
                ))}


                {result.biological_revisions?.length > 0 && (
                  <div
                    data-testid="bio-revision-history"
                    className="rounded-md border border-emerald-300 bg-emerald-50/70 p-3.5 space-y-2"
                  >
                    <div className="font-bold text-emerald-950 flex items-center gap-1.5">
                      <CheckCircle2 className="w-4 h-4 text-emerald-700" />
                      <span>Kaydedilmiş SD Biyolojik Plan Revizyonu Kararı</span>
                    </div>
                    {result.biological_revisions.map((rev, idx) => (
                      <div
                        key={rev.revision_id || idx}
                        className="border-t border-emerald-200/80 pt-2 first:border-t-0 first:pt-0 text-emerald-950 space-y-1"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span>
                            Onaylayan: <strong>{rev.approved_by_name}</strong> ({rev.approved_by_role})
                          </span>
                          <span>·</span>
                          <span>
                            Kaynak Referans:{' '}
                            <strong className="font-mono">{fmtDateTime(rev.source_actual_reference_time)}</strong>
                          </span>
                          {rev.old_target_end_date !== rev.new_target_end_date && rev.new_target_end_date && (
                            <>
                              <span>·</span>
                              <span>
                                Çalışma Bitiş Tarihi:{' '}
                                <strong className="font-mono">
                                  {rev.old_target_end_date} → {rev.new_target_end_date}
                                </strong>
                              </span>
                            </>
                          )}
                        </div>
                        <div data-testid="bio-approved-reason" className="text-emerald-900">
                          SD Onay Gerekçesi: <strong>{rev.reason}</strong>
                        </div>
                      </div>
                    ))}
                  </div>
                )}

                {bioRevisionError && (
                  <div
                    data-testid="bio-revision-error"
                    className="rounded-md border border-red-300 bg-red-50 px-3.5 py-2.5 text-red-900 font-medium"
                  >
                    {bioRevisionError}
                  </div>
                )}


                {bioRevisionPreview && (
                  <div
                    data-testid="bio-revision-preview-panel"
                    className="rounded-md border border-indigo-200 bg-white p-4 space-y-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-2.5">
                      <div>
                        <h4 className="font-bold text-slate-900 text-xs">
                          Revizyon Önizlemesi — {bioRevisionPreview.study_code}
                        </h4>
                        <p className="text-[11px] text-slate-500">
                          Bu önizleme salt-okunurdur; onaylanana kadar resmî çalışma takvimini veya durumunu değiştirmez.
                        </p>
                      </div>
                      {bioRevisionPreview.target_end_date_changed && (
                        <span
                          data-testid="bio-preview-end-date"
                          className="font-mono text-[11px] font-bold px-2.5 py-1 rounded bg-indigo-50 text-indigo-900 border border-indigo-200"
                        >
                          Hedef Bitiş Tarihi: {bioRevisionPreview.current_target_end_date} →{' '}
                          {bioRevisionPreview.proposed_target_end_date}
                        </span>
                      )}
                    </div>


                    {bioRevisionPreview.all_dependent_steps?.length > 0 ? (
                      <div className="overflow-x-auto border border-slate-200 rounded-md">
                        <table className="w-full text-xs">
                          <thead className="bg-slate-50 text-slate-600 uppercase tracking-wider text-[11px]">
                            <tr>
                              <th className="text-left px-3 py-2 font-semibold">Adım</th>
                              <th className="text-left px-3 py-2 font-semibold">Durum</th>
                              <th className="text-left px-3 py-2 font-semibold">Çalışma Günü</th>
                              <th className="text-left px-3 py-2 font-semibold">Mevcut Plan (Başlangıç–Bitiş)</th>
                              <th className="text-left px-3 py-2 font-semibold">Önerilen Plan (Başlangıç–Bitiş)</th>
                              <th className="text-left px-3 py-2 font-semibold">Uygunluk / Neden</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {bioRevisionPreview.all_dependent_steps.map((st) => (
                              <tr
                                key={st.step_id || st.step_order}
                                data-testid={`bio-preview-step-row-${st.step_order}`}
                                className={st.eligible ? 'bg-indigo-50/30' : 'bg-slate-50 text-slate-500'}
                              >
                                <td className="px-3 py-2 font-medium text-slate-900">
                                  #{st.step_order} — {st.step_name}
                                </td>
                                <td className="px-3 py-2 font-mono">{st.status}</td>
                                <td
                                  data-testid={`bio-preview-day-${st.step_order}`}
                                  className="px-3 py-2 font-mono font-semibold"
                                >
                                  G{st.current_study_day}
                                  {st.day_changed && (
                                    <span className="ml-1 text-indigo-700 font-bold">
                                      → G{st.proposed_study_day} (Yeni Gün)
                                    </span>
                                  )}
                                </td>
                                <td className="px-3 py-2 font-mono whitespace-nowrap">
                                  {fmtDateTime(st.current_planned_start)} – {fmtTime(st.current_planned_end)}
                                </td>
                                <td
                                  data-testid={`bio-preview-proposed-${st.step_order}`}
                                  className="px-3 py-2 font-mono font-semibold text-indigo-900 whitespace-nowrap"
                                >
                                  {fmtDateTime(st.expected_start)} – {fmtTime(st.expected_end)}
                                </td>
                                <td className="px-3 py-2">
                                  {st.eligible ? (
                                    <span className="inline-flex items-center px-2 py-0.5 rounded bg-emerald-100 text-emerald-900 font-semibold">
                                      Güncellenmeye Uygun
                                    </span>
                                  ) : (
                                    <span
                                      data-testid={`bio-preview-ineligible-${st.step_order}`}
                                      className="inline-flex items-center px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-medium"
                                    >
                                      Değiştirilemez: {st.ineligible_reason}
                                    </span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="text-slate-600 italic">Bu çalışmada bağımlı biyolojik gözlem adımı bulunamadı.</p>
                    )}


                    {bioRevisionPreview.blocking_conflicts?.length > 0 ? (
                      <div
                        data-testid="bio-preview-blockers"
                        className="rounded-md border border-red-300 bg-red-50 p-3.5 space-y-2 text-red-950"
                      >
                        <div className="font-bold flex items-center gap-1.5 text-red-900">
                          <AlertTriangle className="w-4 h-4 shrink-0" />
                          <span>
                            Önerilen Yeni Saatlerde Kritik Planlama / Kapasite Engelleri (
                            {bioRevisionPreview.blocking_conflicts.length})
                          </span>
                        </div>
                        <ul className="list-disc list-inside space-y-1 text-red-900">
                          {bioRevisionPreview.blocking_conflicts.map((bc, idx) => (
                            <li key={idx}>
                              <strong>{bc.title}:</strong> {bc.description}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ) : (
                      <div
                        data-testid="bio-preview-no-blockers"
                        className="rounded-md border border-emerald-200 bg-emerald-50 px-3.5 py-2 text-emerald-900 flex items-center gap-2"
                      >
                        <CheckCircle2 className="w-4 h-4 text-emerald-700 shrink-0" />
                        <span>
                          Önerilen saatlerde kritik personel çakışması, 9 saat iş yükü aşımı, cihaz veya oda/kafes
                          kapasitesi engeli bulunmamaktadır.
                        </span>
                      </div>
                    )}


                    {canApprovePlan && (
                      <div className="border-t border-slate-200 pt-3.5 space-y-3">
                        <div>
                          <label
                            htmlFor="bioRevisionReasonInput"
                            className="block text-xs font-semibold text-slate-800 mb-1"
                          >
                            Çalışma Yöneticisi (SD) Revizyon Onay Gerekçesi (Zorunlu)
                          </label>
                          <input
                            id="bioRevisionReasonInput"
                            type="text"
                            data-testid="bio-revision-reason-input"
                            value={bioRevisionReason}
                            onChange={(e) => setBioRevisionReason(e.target.value)}
                            placeholder="Örn: Dozlama +180 dk geciktiği için 24/48/72. saat gözlemleri gerçek referansa göre revize edildi."
                            className="w-full border border-slate-300 rounded-md px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-600"
                          />
                        </div>
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[11px] text-slate-500">
                            {bioRevisionPreview.status_reason ||
                              `${bioRevisionPreview.affected_steps?.length || 0} uygun PENDING adım resmî takvimde güncellenecektir.`}
                          </span>
                          <button
                            type="button"
                            data-testid="approve-bio-revision-btn"
                            disabled={
                              approvingBioRevision ||
                              !bioRevisionPreview.can_approve_revision ||
                              !bioRevisionPreview.preview_token
                            }
                            onClick={handleApproveBioRevision}
                            className="inline-flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-700 disabled:bg-slate-300 disabled:text-slate-500 text-white text-xs font-bold px-4 py-2 rounded-md shadow-xs transition"
                          >
                            {approvingBioRevision ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <CheckCheck className="w-3.5 h-3.5" />
                            )}
                            <span>Revizyonu Onayla ve Takvime İşle</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          )}

          <div className="grid gap-2 text-xs text-slate-600 bg-white border border-slate-200 rounded-lg px-4 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-slate-500" />
              <span className="font-medium">Dokunulmayan onaylı çalışmalar:</span>
              {result.untouched_approved_studies?.length ? (
                result.untouched_approved_studies.map((c) => (
                  <Chip key={c} tone="emerald">
                    {c}
                  </Chip>
                ))
              ) : (
                <span className="italic">yok</span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Files className="w-4 h-4 text-slate-500" />
              <span className="font-medium">Kıyaslanan diğer taslaklar:</span>
              {result.compared_draft_studies?.length ? (
                result.compared_draft_studies.map((c) => (
                  <Chip key={c} tone="amber">
                    {c}
                  </Chip>
                ))
              ) : (
                <span className="italic">yok</span>
              )}
            </div>
            {result.superseded_conflicts > 0 && (
              <p className="text-slate-500">
                Önceki analizden {result.superseded_conflicts} çakışma kaydı “SUPERSEDED” notuyla kapatıldı (denetim
                izinde saklanır).
              </p>
            )}
          </div>

          <div className="bg-white border border-slate-200 rounded-lg shadow-xs">
            <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-800">
                Üretilen Takvim — {result.display_study_code || result.study_code} ({result.template?.standard} {result.template?.title})
              </h3>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    if (isPlanningOnly) {
                      navigate('/calendar', {
                        state: {
                          calendarView: 'weekly',
                          focusWeek: result.acclimatization_start_date
                            ? toMondayISO(result.acclimatization_start_date)
                            : undefined,
                          studyCode: result.study_code,
                        },
                      });
                      return;
                    }
                    if (result.acclimatization_start_date) {
                      setWeekStart(toMondayISO(result.acclimatization_start_date));
                    }
                    setViewMode('weekly');
                  }}
                  className="text-xs font-medium text-blue-700 hover:underline"
                >
                  Haftalık Master Takvimde Gör →
                </button>
              </div>
            </div>
            <div className="p-5">
              <GanttChart
                steps={result.steps}
                conflictStepIds={conflictStepIds}
                mode={hasConflicts ? 'conflict' : result.study_status === 'DRAFT' ? 'draft' : null}
                studyStatus={result.study_status}
                conflictCount={result.total_conflicts}
              />
            </div>
            <table className="w-full text-sm border-t border-slate-200">
              <thead className="bg-slate-50 text-xs uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="text-left px-5 py-2.5 font-semibold">Gün</th>
                  <th className="text-left px-5 py-2.5 font-semibold">Adım</th>
                  <th className="text-left px-5 py-2.5 font-semibold">Başlangıç</th>
                  <th className="text-left px-5 py-2.5 font-semibold">Süre</th>
                  <th className="text-left px-5 py-2.5 font-semibold">Atanan</th>
                  <th className="text-left px-5 py-2.5 font-semibold">Kilit</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {result.steps.map((s) => {
                  const flagged = conflictStepIds.has(s.id);
                  return (
                    <tr
                      key={s.id}
                      data-testid={`schedule-step-row-${s.step_order}`}
                      className={flagged ? 'bg-red-50' : ''}
                    >
                      <td
                        data-testid={`schedule-step-day-${s.step_order}`}
                        className="px-5 py-2.5 font-mono text-xs text-slate-600"
                      >
                        G{s.study_day}
                      </td>
                      <td className="px-5 py-2.5 text-slate-800">
                        <div>
                          {s.step_name}
                          {flagged && (
                            <span className="ml-2 text-[10px] font-bold text-white bg-red-600 px-1.5 py-0.5 rounded">
                              ÇAKIŞMA
                            </span>
                          )}
                        </div>
                        {s.actual_reference_time && (
                          <div
                            data-testid={`schedule-step-ref-${s.step_order}`}
                            className="mt-0.5 text-[11px] font-mono text-indigo-800"
                          >
                            Gerçek Ref: {fmtDateTime(s.actual_reference_time)} (
                            {s.reference_deviation_minutes > 0
                              ? `+${s.reference_deviation_minutes}`
                              : s.reference_deviation_minutes}{' '}
                            dk)
                          </div>
                        )}
                      </td>
                      <td
                        data-testid={`schedule-step-planned-${s.step_order}`}
                        className="px-5 py-2.5 text-xs text-slate-600 whitespace-nowrap font-mono"
                      >
                        {fmtDateTime(s.planned_start)} – {fmtTime(s.planned_end)}
                      </td>
                      <td className="px-5 py-2.5 text-xs text-slate-600">{fmtMinutes(s.duration_minutes)}</td>
                      <td className="px-5 py-2.5 text-xs text-slate-700">
                        {s.assignees.length ? (
                          s.assignees.map((a) => `${a.full_name} (${ROLE_SHORT[a.role] || a.role})`).join(', ')
                        ) : (
                          <span className="text-red-600 font-medium">Atanmadı</span>
                        )}
                      </td>
                      <td className="px-5 py-2.5 text-xs">
                        {s.is_biological_fixed_time ? (
                          <span className="text-blue-700 font-medium">
                            Biyolojik ±{s.biological_tolerance_minutes} dk
                          </span>
                        ) : (
                          <span className="text-slate-400">Esnek</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}


      {viewMode === 'weekly' && (
        <div className="bg-white border border-slate-200 rounded-lg shadow-xs overflow-hidden">
          <div className="p-4 border-b border-slate-200 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Haftalık Master Operasyon Takvimi ({fmtWeekRangeTR(weekStart)})
                </h3>
                <p className="text-xs text-slate-500">
                  Tüm çalışmaların (Taslak ve Onaylı) Pazartesi–Pazar görev dağılımı ve sorumlu personelleri.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {calendarFilter()}
                {exportPlanButton('weekly')}

                <button
                  type="button"
                  onClick={() => setWeekStart((w) => addDaysISO(w, -7))}
                  className="inline-flex items-center gap-1 border border-slate-300 rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <ChevronLeft className="w-3.5 h-3.5" /> Önceki Hafta
                </button>
                <input
                  type="date"
                  aria-label="Haftalık plan tarihi"
                  value={weekStart}
                  onChange={(e) => setWeekStart(toMondayISO(e.target.value))}
                  className="border border-slate-300 rounded-md px-2.5 py-1 text-xs"
                />
                <button
                  type="button"
                  onClick={() => setWeekStart((w) => addDaysISO(w, 7))}
                  className="inline-flex items-center gap-1 border border-slate-300 rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Sonraki Hafta <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {calendarData.active_weeks.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                <span className="text-[11px] font-semibold text-slate-500 mr-1">Görev Olan Haftalar:</span>
                {calendarData.active_weeks.map((wk) => {
                  const active = wk === toMondayISO(weekStart);
                  return (
                    <button
                      key={wk}
                      type="button"
                      onClick={() => setWeekStart(wk)}
                      className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition ${
                        active
                          ? 'bg-slate-900 text-white border-blue-700'
                          : 'bg-slate-50 text-slate-700 border-slate-300 hover:bg-blue-50 hover:border-blue-300'
                      }`}
                    >
                      {fmtWeekRangeTR(wk)}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-7 divide-y md:divide-y-0 md:divide-x divide-slate-200">
            {weekDays.map((wd) => {
              const daySteps = stepsByDay[wd.iso] || [];
              return (
                <div
                  key={wd.iso}
                  className={`min-h-[260px] flex flex-col ${wd.isWeekend ? 'bg-amber-50/30' : 'bg-white'}`}
                >
                  <div
                    className={`px-3 py-2.5 border-b border-slate-200 flex items-center justify-between ${
                      wd.isWeekend ? 'bg-amber-50/70' : 'bg-slate-50'
                    }`}
                  >
                    <div>
                      <p className={`text-xs font-bold ${wd.isWeekend ? 'text-amber-900' : 'text-slate-800'}`}>
                        {wd.dayName}
                      </p>
                      <p className="text-[11px] font-mono text-slate-500">{wd.iso}</p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setDailyDate(wd.iso);
                        setViewMode('daily');
                      }}
                      className="text-[10px] font-semibold px-2 py-0.5 rounded bg-white border border-slate-200 text-blue-700 hover:bg-blue-50"
                      title="Bu günün saatlik akışını aç"
                    >
                      {daySteps.length} görev
                    </button>
                  </div>

                  <div className="p-2.5 space-y-2 flex-1">
                    {daySteps.length === 0 ? (
                      <p className="text-[11px] text-slate-400 italic text-center py-8">Planlı görev yok</p>
                    ) : (
                      daySteps.map((s) => (
                        <div
                          key={s.id}
                          onClick={() => {
                            if (isCalendarOnly) {
                              navigate('/planning', { state: { selectedStudyId: s.study_id } });
                              return;
                            }
                            const found = calendarData.studies.find((st) => st.study_id === s.study_id);
                            if (found) {
                              handleSelectStudyCard(found);
                              setViewMode('study');
                            }
                          }}
                          className={`cursor-pointer rounded-lg border p-2.5 text-xs space-y-1.5 shadow-xs transition hover:shadow ${
                            s.has_conflict
                              ? 'border-red-400 bg-red-50'
                              : s.study_status === 'DRAFT'
                                ? 'border-amber-300 bg-amber-50/50'
                                : 'border-emerald-300 bg-emerald-50/50'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-1">
                            <span className="font-mono text-[10px] font-bold px-1.5 py-0.5 rounded bg-white border border-slate-200 text-slate-800">
                              {s.display_study_code || s.study_code}
                            </span>
                            <span className="text-[10px] font-semibold text-slate-600">
                              {fmtTime(s.planned_start)}–{fmtTime(s.planned_end)}
                            </span>
                          </div>
                          <p className="font-semibold text-slate-900 leading-snug flex items-start gap-1">
                            {s.is_biological_fixed_time && <Lock className="w-3 h-3 text-blue-700 shrink-0 mt-0.5" />}
                            <span>
                              G{s.study_day}: {s.step_name}
                            </span>
                          </p>
                          <p className="text-[11px] text-slate-600">
                            {s.assignee_names?.join(', ') || 'Atanmadı'} • {fmtMinutes(s.duration_minutes)}
                          </p>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}


      {viewMode === 'daily' && (
        <div className="bg-white border border-slate-200 rounded-lg shadow-xs overflow-hidden">
          <div className="p-4 border-b border-slate-200 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900">
                  Günlük Saatlik Operasyon Akışı — {fmtShortDateTR(dailyDate)} ({dailyDate})
                </h3>
                <p className="text-xs text-slate-500">
                  08:00 – 18:00 mesai dilimlerinde yürütülen tüm GLP çalışma adımları, süreleri ve personel atamaları. Excel çıktısı seçilen günün tamamını kapsar.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {calendarFilter()}
                {exportPlanButton('daily')}
                <button
                  type="button"
                  onClick={() => setDailyDate((d) => addDaysISO(d, -1))}
                  className="inline-flex items-center gap-1 border border-slate-300 rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <ChevronLeft className="w-3.5 h-3.5" /> Önceki Gün
                </button>
                <input
                  type="date"
                  aria-label="Günlük plan tarihi"
                  value={dailyDate}
                  onChange={(e) => setDailyDate(e.target.value)}
                  className="border border-slate-300 rounded-md px-2.5 py-1 text-xs"
                />
                <button
                  type="button"
                  onClick={() => setDailyDate((d) => addDaysISO(d, 1))}
                  className="inline-flex items-center gap-1 border border-slate-300 rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Sonraki Gün <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>

            {calendarData.active_dates.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                <span className="text-[11px] font-semibold text-slate-500 mr-1">Görev Olan Tarihlere Git:</span>
                {calendarData.active_dates.map((dt) => {
                  const active = dt === dailyDate;
                  return (
                    <button
                      key={dt}
                      type="button"
                      onClick={() => setDailyDate(dt)}
                      className={`text-[11px] font-medium px-2.5 py-1 rounded-full border transition ${
                        active
                          ? 'bg-slate-900 text-white border-blue-700'
                          : 'bg-slate-50 text-slate-700 border-slate-300 hover:bg-blue-50 hover:border-blue-300'
                      }`}
                    >
                      {fmtShortDateTR(dt)}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className="divide-y divide-slate-100">
            {hourlySlots.map((slot) => (
              <div key={slot.hourLabel} className="grid grid-cols-[90px_1fr] items-stretch">
                <div className="px-4 py-3 bg-slate-50 border-r border-slate-200 font-mono text-xs font-semibold text-slate-600 flex items-center">
                  {slot.hourLabel}
                </div>
                <div className="p-2.5 flex flex-wrap gap-2 items-center min-h-[52px]">
                  {slot.steps.length === 0 ? (
                    <span className="text-[11px] text-slate-300 pl-2">—</span>
                  ) : (
                    slot.steps.map((s) => (
                      <div
                        key={`${slot.hourLabel}-${s.id}`}
                        onClick={() => {
                          if (isCalendarOnly) {
                            navigate('/planning', { state: { selectedStudyId: s.study_id } });
                            return;
                          }
                          const found = calendarData.studies.find((st) => st.study_id === s.study_id);
                          if (found) {
                            handleSelectStudyCard(found);
                            setViewMode('study');
                          }
                        }}
                        className={`cursor-pointer rounded-lg border px-3 py-2 text-xs flex flex-wrap items-center gap-3 shadow-xs ${
                          s.has_conflict
                            ? 'border-red-400 bg-red-50 text-red-950'
                            : s.study_status === 'DRAFT'
                              ? 'border-amber-300 bg-amber-50 text-slate-900'
                              : 'border-emerald-300 bg-emerald-50 text-slate-900'
                        }`}
                      >
                        <span className="font-mono font-bold text-[11px] px-1.5 py-0.5 rounded bg-white border border-slate-200">
                          {s.display_study_code || s.study_code}
                        </span>
                        <span className="font-semibold flex items-center gap-1">
                          {s.is_biological_fixed_time && <Lock className="w-3.5 h-3.5 text-slate-500" />}
                          G{s.study_day}: {s.step_name}
                        </span>
                        <span className="text-slate-600">
                          {fmtTime(s.planned_start)}–{fmtTime(s.planned_end)} ({fmtMinutes(s.duration_minutes)})
                        </span>
                        <span className="font-medium text-blue-800">
                          👤 {s.assignee_names?.join(', ') || 'Atanmadı'}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
