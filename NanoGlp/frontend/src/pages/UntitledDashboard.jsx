import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  FlaskConical,
  ShieldAlert,
  ClipboardList,
  Lock,
  RefreshCw,
  ArrowUpRight,
  Droplets,
  User as UserIcon,
  CalendarClock,
  Clock,
  FileUp,
  TestTubes,
  CheckCircle2,
} from 'lucide-react';
import { computeWaterBathLoad } from './Dashboard';
import { getSummary, getSteps, getCalendar, getEquipment, extractError } from '../services/api';
import { fmtDateTime, fmtMinutes, fmtDateWeekday, relativeFromNow } from '../utils/format';
import { useAuth } from '../state/AuthContext';
import { usePreferences } from '../state/PreferencesContext';

const WATER_BATH_CODE = 'EQ-WB-001';

function UntitledSparkline({ stroke = '#7F56D9', fill = 'rgba(127,86,217,0.10)', points = '0,24 16,20 32,22 48,14 64,16 80,8 96,10 112,4' }) {
  return (
    <svg viewBox="0 0 112 30" className="w-24 h-8 overflow-visible shrink-0" aria-hidden="true">
      <polygon points={`0,30 ${points} 112,30`} fill={fill} />
      <polyline
        fill="none"
        stroke={stroke}
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={points}
      />
    </svg>
  );
}

function UntitledMetricCard({
  title,
  value,
  badgeText,
  badgeTone = 'brand',
  subtitle,
  icon: Icon,
  sparkStroke,
  sparkFill,
  sparkPoints,
  onClick,
  loading,
}) {
  const badgeClasses = {
    brand: 'bg-[#F9F5FF] text-[#6941C6] border-[#E9D7FE] dark:bg-[#7F56D9]/15 dark:text-[#D6BBFB] dark:border-[#7F56D9]/35',
    success: 'bg-[#ECFDF3] text-[#067647] border-[#ABEFC6] dark:bg-[#053321] dark:text-[#75E0A7] dark:border-[#085D3A]',
    error: 'bg-[#FEF3F2] text-[#B42318] border-[#FECDCA] dark:bg-[#55160C] dark:text-[#FDA29B] dark:border-[#912018]',
    warning: 'bg-[#FFFAEB] text-[#B54708] border-[#FEDF89] dark:bg-[#4E1D09] dark:text-[#FEC84B] dark:border-[#93370D]',
    gray: 'bg-[#F9FAFB] text-[#344054] border-[#EAECF0] dark:bg-[#1F242F] dark:text-[#CECFD2] dark:border-[#333741]',
  };
  const dotClasses = {
    brand: 'bg-[#7F56D9]',
    success: 'bg-[#17B26A]',
    error: 'bg-[#F04438]',
    warning: 'bg-[#F79009]',
    gray: 'bg-[#667085]',
  };

  return (
    <button
      type="button"
      onClick={onClick}
      className="group w-full text-left bg-white dark:bg-[#161B26] rounded-xl border border-[#EAECF0] dark:border-[#1F242F] p-5 shadow-[0_1px_2px_rgba(16,24,40,0.05)] hover:border-[#D6BBFB] dark:hover:border-[#7F56D9]/60 hover:shadow-[0_4px_12px_rgba(16,24,40,0.06)] transition-all flex flex-col justify-between gap-4"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div className="w-10 h-10 rounded-lg border border-[#EAECF0] dark:border-[#333741] bg-white dark:bg-[#1F242F] shadow-[0_1px_2px_rgba(16,24,40,0.05)] flex items-center justify-center shrink-0">
            <Icon className="w-5 h-5 text-[#344054] dark:text-[#CECFD2] group-hover:text-[#7F56D9] dark:group-hover:text-[#9E77ED] transition-colors" />
          </div>
          <span className="text-sm font-semibold text-[#101828] dark:text-[#F5F5F6] leading-snug truncate">
            {title}
          </span>
        </div>
        <ArrowUpRight className="w-4 h-4 text-[#98A2B3] group-hover:text-[#7F56D9] transition shrink-0 mt-0.5" />
      </div>

      <div className="flex items-end justify-between gap-3">
        <div className="space-y-2 min-w-0">
          {loading ? (
            <div className="h-9 w-20 rounded-md bg-[#F2F4F7] dark:bg-[#1F242F] animate-pulse" />
          ) : (
            <div className="text-[32px] leading-none font-semibold tracking-tight tabular-nums text-[#101828] dark:text-[#F5F5F6]">
              {value}
            </div>
          )}
          {badgeText && (
            <span
              className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium border ${badgeClasses[badgeTone] || badgeClasses.gray}`}
            >
              <span className={`w-1.5 h-1.5 rounded-full ${dotClasses[badgeTone] || dotClasses.gray}`} />
              {badgeText}
            </span>
          )}
        </div>
        <UntitledSparkline stroke={sparkStroke} fill={sparkFill} points={sparkPoints} />
      </div>

      {subtitle && (
        <p className="text-xs text-[#475467] dark:text-[#94969C] leading-relaxed border-t border-[#F2F4F7] dark:border-[#1F242F] pt-3">
          {subtitle}
        </p>
      )}
    </button>
  );
}

function UntitledCapacityMeter({ label, used, max }) {
  const pct = max > 0 ? Math.min(100, Math.round((used / max) * 100)) : 0;
  const over = used > max;
  const full = used === max && max > 0;
  const barColor = over ? 'bg-[#F04438]' : full ? 'bg-[#F79009]' : 'bg-[#7F56D9]';

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium text-[#344054] dark:text-[#CECFD2]">{label}</span>
        <span className="font-semibold tabular-nums text-[#101828] dark:text-[#F5F5F6]">
          {used} / {max} <span className="text-[#667085] font-normal">({pct}%)</span>
        </span>
      </div>
      <div className="h-2 w-full rounded-full bg-[#EAECF0] dark:bg-[#1F242F] overflow-hidden">
        <div
          className={`h-full rounded-full transition-all duration-300 ${barColor}`}
          style={{ width: `${over ? 100 : pct}%` }}
        />
      </div>
    </div>
  );
}

export default function UntitledDashboard({ onNavigate }) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { lang, t, formatStatusBadge } = usePreferences();
  const [summary, setSummary] = useState(null);
  const [milestones, setMilestones] = useState([]);
  const [studies, setStudies] = useState([]);
  const [waterBath, setWaterBath] = useState(null);
  const [days, setDays] = useState(14);
  const [includeAll, setIncludeAll] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, m, cal, eq] = await Promise.all([
        getSummary(),
        getSteps(
          includeAll
            ? { days, biological_only: true, include_all: true }
            : { days, biological_only: true, active_only: true }
        ),
        getCalendar().catch(() => null),
        getEquipment().catch(() => null),
      ]);
      setSummary(s.data);
      setStudies(cal?.data?.studies || []);
      const wb = (eq?.data || []).find((e) => e.code === WATER_BATH_CODE) || null;
      setWaterBath(wb);
      setMilestones(m.data || []);
    } catch (err) {
      setError(extractError(err, t('Dashboard verileri alınamadı.', 'Failed to fetch dashboard data.')));
    } finally {
      setLoading(false);
    }
  }, [days, includeAll, t]);

  useEffect(() => {
    load();
  }, [load]);

  const waterLoad = useMemo(() => computeWaterBathLoad(studies), [studies]);
  const openStudy = (studyId) => navigate('/planning', { state: { selectedStudyId: studyId } });

  const confirmedConflicts = summary?.confirmed_conflicts ?? summary?.critical_conflicts ?? 0;
  const polarMax = waterBath?.polar_capacity ?? 3;
  const nonPolarMax = waterBath?.non_polar_capacity ?? 1;

  const hour = new Date().getHours();
  const greetingPrefix =
    hour < 12
      ? t('Günaydın', 'Good morning')
      : hour < 18
      ? t('İyi çalışmalar', 'Good afternoon')
      : t('İyi Akşamlar', 'Good evening');
  const displayName = (user?.full_name || user?.username || '').trim();

  return (
    <div className="space-y-6">

      <div className="flex flex-wrap items-start justify-between gap-4 pb-5 border-b border-[#EAECF0] dark:border-[#1F242F]">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-[#101828] dark:text-[#F5F5F6]">
            {greetingPrefix}{displayName ? `, ${displayName}` : ''}
          </h1>
          <p className="text-sm text-[#475467] dark:text-[#94969C] mt-1">
            {new Date().toLocaleDateString(lang === 'en' ? 'en-US' : 'tr-TR', { dateStyle: 'full' })}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={load}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-semibold border border-[#D0D5DD] dark:border-[#333741] bg-white dark:bg-[#161B26] text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F] shadow-[0_1px_2px_rgba(16,24,40,0.05)] transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            <span>{t('Verileri Yenile', 'Refresh Data')}</span>
          </button>
          <button
            type="button"
            onClick={() => navigate('/planning')}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg text-xs font-semibold bg-[#7F56D9] hover:bg-[#6941C6] text-white shadow-[0_1px_2px_rgba(16,24,40,0.05)] transition"
          >
            <CalendarClock className="w-3.5 h-3.5" />
            <span>{t('Planlama Takvimi', 'Planning Calendar')}</span>
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-[#FEF3F2] border border-[#FECDCA] text-sm text-[#B42318]">
          {error}
        </div>
      )}


      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-5">
        <UntitledMetricCard
          title={t('Aktif / Devam Eden Çalışmalar', 'Active / Ongoing Studies')}
          value={summary?.active_studies ?? '—'}
          badgeText={t(`${summary?.draft_studies ?? 0} Taslak`, `${summary?.draft_studies ?? 0} Draft`)}
          badgeTone="brand"
          icon={FlaskConical}
          sparkStroke="#7F56D9"
          sparkFill="rgba(127, 86, 217, 0.12)"
          sparkPoints="0,24 18,19 36,21 54,13 72,15 90,8 112,5"
          loading={loading && !summary}
          onClick={() => navigate('/planning', { state: { focusDraft: true } })}
        />

        <UntitledMetricCard
          title={t('Taslak Raporu Geciken', 'Overdue Draft Reports')}
          value={summary?.ongoing_overdue_draft ?? '—'}
          badgeText={
            (summary?.ongoing_overdue_draft ?? 0) > 0
              ? t(
                  `${summary?.ongoing_in_customer_review ?? 0} Müşteri incelemesinde`,
                  `${summary?.ongoing_in_customer_review ?? 0} Customer Review`
                )
              : t(
                  `Gecikme Yok · ${summary?.ongoing_in_customer_review ?? 0} Müşteri incelemesinde`,
                  `No Delay · ${summary?.ongoing_in_customer_review ?? 0} Customer Review`
                )
          }
          badgeTone={(summary?.ongoing_overdue_draft ?? 0) > 0 ? 'error' : 'success'}
          icon={Clock}
          sparkStroke={(summary?.ongoing_overdue_draft ?? 0) > 0 ? '#F04438' : '#17B26A'}
          sparkFill={(summary?.ongoing_overdue_draft ?? 0) > 0 ? 'rgba(240, 68, 56, 0.12)' : 'rgba(23, 178, 106, 0.12)'}
          sparkPoints="0,18 18,16 36,19 54,14 72,15 90,11 112,10"
          loading={loading && !summary}
          onClick={() => navigate('/samples')}
        />

        <UntitledMetricCard
          title={t('Çözülmemiş Kritik Çakışmalar', 'Unresolved Critical Conflicts')}
          value={confirmedConflicts}
          badgeText={
            confirmedConflicts > 0
              ? t('İnceleme Gerekiyor', 'Needs Review')
              : t('Çakışma Yok', 'All Clear')
          }
          badgeTone={confirmedConflicts > 0 ? 'error' : 'success'}
          icon={ShieldAlert}
          sparkStroke={confirmedConflicts > 0 ? '#F04438' : '#17B26A'}
          sparkFill={confirmedConflicts > 0 ? 'rgba(240, 68, 56, 0.12)' : 'rgba(23, 178, 106, 0.12)'}
          sparkPoints={
            confirmedConflicts > 0
              ? '0,22 18,20 36,16 54,18 72,11 90,13 112,7'
              : '0,10 18,14 36,16 54,19 72,21 90,24 112,25'
          }
          loading={loading && !summary}
          onClick={() => onNavigate?.('conflicts')}
        />

        <UntitledMetricCard
          title={t('Bugünün Görevleri', "Today's Tasks")}
          value={summary?.todays_tasks ?? '—'}
          badgeText={t(
            `${summary?.total_planned_tasks ?? 0} Toplam Planlı`,
            `${summary?.total_planned_tasks ?? 0} Total Planned`
          )}
          badgeTone="gray"
          icon={ClipboardList}
          sparkStroke="#2E90FA"
          sparkFill="rgba(46, 144, 250, 0.10)"
          sparkPoints="0,20 18,17 36,22 54,15 72,12 90,14 112,9"
          loading={loading && !summary}
          onClick={() => navigate('/planning')}
        />
      </div>


      <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 items-start">

        <div className="xl:col-span-8 bg-white dark:bg-[#161B26] rounded-xl border border-[#EAECF0] dark:border-[#1F242F] shadow-[0_1px_2px_rgba(16,24,40,0.05)] overflow-hidden">
          <div className="px-6 py-4 border-b border-[#EAECF0] dark:border-[#1F242F] flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-lg bg-[#F9F5FF] dark:bg-[#7F56D9]/15 border border-[#E9D7FE] dark:border-[#7F56D9]/35 flex items-center justify-center">
                <Lock className="w-4 h-4 text-[#7F56D9] dark:text-[#9E77ED]" />
              </div>
              <div>
                <h2 className="text-[15px] font-semibold text-[#101828] dark:text-[#F5F5F6]">
                  {t('Biyolojik Kilometre Taşları', 'Biological Milestones')}
                </h2>
                <p className="text-xs text-[#475467] dark:text-[#94969C]">
                  {includeAll
                    ? t('Geçmiş ve taslak dahil tüm planlı adımlar', 'All scheduled steps including past and drafts')
                    : t(`Önümüzdeki ${days} gün içindeki aktif ve bekleyen adımlar`, `Active and pending steps in the next ${days} days`)}
                </p>
              </div>
            </div>


            <div className="flex flex-wrap items-center gap-2">
              <div className="inline-flex rounded-lg border border-[#D0D5DD] dark:border-[#333741] divide-x divide-[#D0D5DD] dark:divide-[#333741] overflow-hidden shadow-[0_1px_2px_rgba(16,24,40,0.05)] text-xs">
                <button
                  type="button"
                  onClick={() => setIncludeAll(false)}
                  className={`px-3 py-1.5 font-semibold transition ${
                    !includeAll
                      ? 'bg-[#F9F5FF] text-[#6941C6] dark:bg-[#7F56D9]/20 dark:text-[#D6BBFB]'
                      : 'bg-white dark:bg-[#161B26] text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]'
                  }`}
                >
                  {t('Aktif / Bekleyen', 'Active / Pending')}
                </button>
                <button
                  type="button"
                  onClick={() => setIncludeAll(true)}
                  className={`px-3 py-1.5 font-semibold transition ${
                    includeAll
                      ? 'bg-[#F9F5FF] text-[#6941C6] dark:bg-[#7F56D9]/20 dark:text-[#D6BBFB]'
                      : 'bg-white dark:bg-[#161B26] text-[#344054] dark:text-[#CECFD2] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]'
                  }`}
                >
                  {t('Tümü', 'All')}
                </button>
              </div>

              {!includeAll && (
                <div className="inline-flex rounded-lg border border-[#D0D5DD] dark:border-[#333741] divide-x divide-[#D0D5DD] dark:divide-[#333741] overflow-hidden text-xs">
                  {[7, 14, 30].map((d) => (
                    <button
                      key={d}
                      type="button"
                      onClick={() => setDays(d)}
                      className={`px-2.5 py-1.5 font-semibold transition ${
                        days === d
                          ? 'bg-[#F9FAFB] dark:bg-[#1F242F] text-[#101828] dark:text-white'
                          : 'bg-white dark:bg-[#161B26] text-[#667085] hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]'
                      }`}
                    >
                      {d}{lang === 'en' ? 'd' : 'g'}
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          {milestones.length === 0 ? (
            <div className="px-6 py-12 text-center space-y-3">
              <div className="w-11 h-11 rounded-xl border border-[#EAECF0] dark:border-[#333741] bg-[#F9FAFB] dark:bg-[#1F242F] flex items-center justify-center mx-auto">
                <CheckCircle2 className="w-5 h-5 text-[#667085]" />
              </div>
              <p className="text-sm font-medium text-[#101828] dark:text-[#F5F5F6]">
                {loading
                  ? t('Kayıtlar yükleniyor…', 'Loading records…')
                  : t('Gösterilecek biyolojik kilometre taşı bulunmuyor.', 'No biological milestones to display.')}
              </p>
              {!loading && !includeAll && (summary?.total_planned_tasks || 0) > 0 && (
                <button
                  type="button"
                  onClick={() => setIncludeAll(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[#F9F5FF] text-[#6941C6] border border-[#E9D7FE] hover:bg-[#F4EBFF] transition"
                >
                  {t(`Tüm Planlı Adımları Göster (${summary.total_planned_tasks})`, `Show All Scheduled Steps (${summary.total_planned_tasks})`)}
                </button>
              )}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-[#F9FAFB] dark:bg-[#0C111D]/60 border-b border-[#EAECF0] dark:border-[#1F242F]">
                  <tr className="text-[12px] font-medium text-[#475467] dark:text-[#94969C]">
                    <th className="text-left px-6 py-3">{t('Zaman', 'Time')}</th>
                    <th className="text-left px-6 py-3">{t('Çalışma', 'Study')}</th>
                    <th className="text-left px-6 py-3">{t('Görev', 'Task')}</th>
                    <th className="text-left px-6 py-3">{t('Sorumlu', 'Assignee')}</th>
                    <th className="text-left px-6 py-3">{t('Durum', 'Status')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#EAECF0] dark:divide-[#1F242F]">
                  {milestones.map((m) => (
                    <tr
                      key={m.id}
                      onClick={() => openStudy(m.study_id)}
                      className="hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]/60 cursor-pointer transition-colors"
                    >
                      <td className="px-6 py-3.5 whitespace-nowrap">
                        <p className="text-[13px] font-semibold text-[#101828] dark:text-[#F5F5F6] tabular-nums">
                          {fmtDateTime(m.planned_start)}
                        </p>
                        <p className="text-[11px] text-[#667085] dark:text-[#94969C]">
                          {fmtDateWeekday(m.planned_start)} · {relativeFromNow(m.planned_start)}
                        </p>
                      </td>
                      <td className="px-6 py-3.5 whitespace-nowrap">
                        <span className="font-mono text-xs font-semibold text-[#6941C6] dark:text-[#D6BBFB]">
                          {m.study_code}
                        </span>
                      </td>
                      <td className="px-6 py-3.5">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[11px] font-semibold px-1.5 py-0.5 rounded bg-[#F2F4F7] dark:bg-[#1F242F] text-[#344054] dark:text-[#CECFD2]">
                            {lang === 'en' ? 'D' : 'G'}{m.study_day}
                          </span>
                          <span className="text-[13px] font-medium text-[#101828] dark:text-[#F5F5F6]">
                            {t(m.step_name)}
                          </span>
                        </div>
                        <p className="text-[11px] text-[#667085] mt-0.5 tabular-nums">
                          {fmtMinutes(m.duration_minutes)} · ±{m.biological_tolerance_minutes} {lang === 'en' ? 'min' : 'dk'}
                        </p>
                      </td>
                      <td className="px-6 py-3.5">
                        {m.assignee_names?.length ? (
                          <div className="flex flex-wrap gap-1">
                            {m.assignee_names.map((n) => (
                              <span
                                key={n}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-[#F9FAFB] dark:bg-[#1F242F] text-[#344054] dark:text-[#CECFD2] border border-[#EAECF0] dark:border-[#333741]"
                              >
                                <UserIcon className="w-3 h-3 text-[#667085]" />
                                {t(n)}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="text-xs font-medium text-[#B42318]">{t('Atanmadı', 'Unassigned')}</span>
                        )}
                      </td>
                      <td className="px-6 py-3.5 whitespace-nowrap">
                        <span
                          className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${
                            m.status === 'COMPLETED'
                              ? 'bg-[#ECFDF3] text-[#067647] border-[#ABEFC6] dark:bg-[#053321] dark:text-[#75E0A7] dark:border-[#085D3A]'
                              : 'bg-[#F9FAFB] text-[#344054] border-[#EAECF0] dark:bg-[#1F242F] dark:text-[#CECFD2] dark:border-[#333741]'
                          }`}
                        >
                          <span
                            className={`w-1.5 h-1.5 rounded-full ${
                              m.status === 'COMPLETED' ? 'bg-[#17B26A]' : 'bg-[#667085]'
                            }`}
                          />
                          {formatStatusBadge(m.status)}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>


        <div className="xl:col-span-4 space-y-5">
          <div className="bg-white dark:bg-[#161B26] rounded-xl border border-[#EAECF0] dark:border-[#1F242F] p-5 shadow-[0_1px_2px_rgba(16,24,40,0.05)] space-y-4">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-lg bg-[#F9F5FF] dark:bg-[#7F56D9]/15 border border-[#E9D7FE] dark:border-[#7F56D9]/35 flex items-center justify-center shrink-0">
                  <Droplets className="w-5 h-5 text-[#7F56D9] dark:text-[#9E77ED]" />
                </div>
                <div>
                  <h3 className="text-sm font-semibold text-[#101828] dark:text-[#F5F5F6]">
                    {t('Su Banyosu Kapasitesi', 'Water Bath Capacity')}
                  </h3>
                  <p className="text-xs font-mono text-[#667085] dark:text-[#94969C]">
                    {waterBath?.code || WATER_BATH_CODE}
                  </p>
                </div>
              </div>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium bg-[#ECFDF3] text-[#067647] border border-[#ABEFC6] dark:bg-[#053321] dark:text-[#75E0A7] dark:border-[#085D3A]">
                <span className="w-1.5 h-1.5 rounded-full bg-[#17B26A]" />
                {t('Aktif', 'Active')}
              </span>
            </div>

            <div className="space-y-3.5 pt-1">
              <UntitledCapacityMeter
                label={t(`Polar Ekstraksiyon (Maks ${polarMax})`, `Polar Extraction (Max ${polarMax})`)}
                used={waterLoad.polarPeak}
                max={polarMax}
              />
              <UntitledCapacityMeter
                label={t(`Apolar Ekstraksiyon (Maks ${nonPolarMax})`, `Non-Polar Extraction (Max ${nonPolarMax})`)}
                used={waterLoad.nonPolarPeak}
                max={nonPolarMax}
              />
            </div>

            <p className="text-xs text-[#475467] dark:text-[#94969C] pt-2 border-t border-[#F2F4F7] dark:border-[#1F242F]">
              {waterLoad.windows.length > 0
                ? t(
                    `${waterLoad.studyCount} çalışmanın 72s ekstraksiyon (G4–G7) penceresindeki zirve doluluğu.`,
                    `Peak occupancy across ${waterLoad.studyCount} studies in the 72h extraction (D4–D7) window.`
                  )
                : t('Planlı ekstraksiyon (G4–G7) penceresi bulunmuyor.', 'No scheduled extraction (D4–D7) window found.')}
            </p>
          </div>


          <div className="bg-white dark:bg-[#161B26] rounded-xl border border-[#EAECF0] dark:border-[#1F242F] p-5 shadow-[0_1px_2px_rgba(16,24,40,0.05)] space-y-3">
            <h3 className="text-sm font-semibold text-[#101828] dark:text-[#F5F5F6]">
              {t('Hızlı Erişim', 'Quick Access')}
            </h3>
            <div className="space-y-2">
              {[
                { to: '/samples', label: t('Numune & Çalışma Takip', 'Sample & Study Tracking'), desc: t('11 adımlı iş akışı ve takip listesi', '11-step workflow and register'), icon: TestTubes },
                { to: '/planning', label: t('Çalışma Planlama & Takvim', 'Study Planning & Schedule'), desc: t('Canlı takvim önizleme ve çakışma kontrolü', 'Live schedule preview and conflict check'), icon: CalendarClock },
                { to: '/studies', label: t('GLP Çalışmaları & Raporlar', 'GLP Studies & Reports'), desc: t('Ham Veri ve Study Report (.docx)', 'Raw Data and Study Report (.docx)'), icon: FlaskConical },
              ].map((item) => {
                const IconComp = item.icon;
                return (
                  <button
                    key={item.to}
                    type="button"
                    onClick={() => navigate(item.to)}
                    className="w-full flex items-center justify-between gap-3 p-3 rounded-lg border border-[#EAECF0] dark:border-[#1F242F] hover:border-[#D6BBFB] dark:hover:border-[#7F56D9]/50 hover:bg-[#F9FAFB] dark:hover:bg-[#1F242F]/50 transition text-left"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <div className="w-8 h-8 rounded-lg bg-[#F9FAFB] dark:bg-[#1F242F] border border-[#EAECF0] dark:border-[#333741] flex items-center justify-center shrink-0">
                        <IconComp className="w-4 h-4 text-[#7F56D9] dark:text-[#9E77ED]" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-[#101828] dark:text-[#F5F5F6] truncate">{item.label}</p>
                        <p className="text-[11px] text-[#667085] dark:text-[#94969C] truncate">{item.desc}</p>
                      </div>
                    </div>
                    <ArrowUpRight className="w-4 h-4 text-[#98A2B3] shrink-0" />
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
