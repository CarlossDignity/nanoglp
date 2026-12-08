export function getFacilityTodayIso(referenceToday) {
  if (typeof referenceToday === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(referenceToday)) {
    return referenceToday;
  }
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Europe/Istanbul',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(new Date());
  } catch {
    return new Date().toISOString().slice(0, 10);
  }
}

export function defaultDraftEntryType(dateIso, todayIso) {
  if (!dateIso || !todayIso) return '';
  if (dateIso > todayIso) return 'planned';
  if (dateIso < todayIso) return 'actual';
  return '';
}

export function isFutureDraftDate(dateIso, todayIso) {
  return Boolean(dateIso && todayIso && dateIso > todayIso);
}

export function isPastDraftDate(dateIso, todayIso) {
  return Boolean(dateIso && todayIso && dateIso < todayIso);
}

export function isTodayDraftDate(dateIso, todayIso) {
  return Boolean(dateIso && todayIso && dateIso === todayIso);
}

export function formatDraftVariance(varianceDays, t = (tr) => tr) {
  if (varianceDays === null || varianceDays === undefined || Number.isNaN(Number(varianceDays))) {
    return null;
  }
  const n = Number(varianceDays);
  if (n > 0) {
    return { text: t(`${n} gün geç`, `${n} days late`), tone: 'late' };
  }
  if (n < 0) {
    const abs = Math.abs(n);
    return { text: t(`${abs} gün erken`, `${abs} days early`), tone: 'early' };
  }
  return { text: t('Zamanında', 'On time'), tone: 'ontime' };
}
