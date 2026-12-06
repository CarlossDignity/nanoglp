import axios from 'axios';
import { ACTIVITY_STORAGE_KEY } from './activity';
import { decodeJwtPayload, getTokenUserId, hasUnsavedWork } from '../utils/unsavedWorkGuard';

export const TOKEN_STORAGE_KEY = 'nanolab_glp_jwt';
export const USER_STORAGE_KEY = 'nanolab_glp_user';

const DEFAULT_API_BASE = `${import.meta.env?.BASE_URL || '/'}api/v1`;

const api = axios.create({
  baseURL: import.meta.env?.VITE_API_URL || DEFAULT_API_BASE,
  headers: {
    'Content-Type': 'application/json',
  },
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_STORAGE_KEY);
  if (config._expectedUserId != null) {
    const activeSub = getTokenUserId(token);
    if (!activeSub || activeSub !== String(config._expectedUserId)) {
      const err = new Error('Aktif oturum başka bir kullanıcıya geçtiği için kayıt güvenlik nedeniyle durduruldu.');
      err.isUserChangedAbort = true;
      err.response = {
        status: 409,
        data: { detail: err.message },
      };
      return Promise.reject(err);
    }
  }
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const url = error?.config?.url || '';
    if (
      error?.response?.status === 401
      && !url.includes('/auth/login')
      && !url.includes('/auth/sso/')
    ) {
      if (hasUnsavedWork()) {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        window.dispatchEvent(new Event('nanolab:session-expired-preserve'));
      } else {
        localStorage.removeItem(TOKEN_STORAGE_KEY);
        localStorage.removeItem(USER_STORAGE_KEY);
        localStorage.removeItem(ACTIVITY_STORAGE_KEY);
        window.dispatchEvent(new Event('nanolab:unauthorized'));
      }
    }
    return Promise.reject(error);
  }
);


export const loginApi = (username, password) =>
  api.post('/auth/login', { username, password });
export const exchangeOdooSsoCode = (code, state) =>
  api.post('/auth/sso/odoo/exchange', { code, state });
export const refreshOdooSsoSession = () =>
  api.post('/auth/sso/odoo/refresh');
export const getOdooSsoStatus = () => api.get('/auth/sso/odoo/status');

let _inflightSsoRefresh = null;
let _inflightSsoRefreshToken = null;

export async function ensureFreshSsoToken(thresholdSeconds = 600, expectedUserId = null) {
  const requestToken = localStorage.getItem(TOKEN_STORAGE_KEY);
  const claims = decodeJwtPayload(requestToken);
  const requestSub = getTokenUserId(requestToken);
  if (expectedUserId != null && requestSub !== String(expectedUserId)) {
    return null;
  }
  if (!claims || claims.auth_source !== 'odoo_sso' || !claims.exp || !requestSub) {
    return requestToken;
  }
  const remaining = Number(claims.exp) - Math.floor(Date.now() / 1000);
  if (remaining > thresholdSeconds) {
    return requestToken;
  }
  if (remaining <= 0) {
    return null;
  }
  if (!_inflightSsoRefresh || _inflightSsoRefreshToken !== requestToken) {
    _inflightSsoRefreshToken = requestToken;
    _inflightSsoRefresh = refreshOdooSsoSession()
      .then((res) => {
        const nextToken = res?.data?.access_token;
        const nextUser = res?.data?.user;
        const nextSub = getTokenUserId(nextToken);
        const nextUserId = nextUser?.id != null ? String(nextUser.id) : nextSub;
        // Yarış koruması: refresh sırasında kullanıcı değiştiyse veya çıkış yapıldıysa eski yanıtı çöpe at.
        if (
          !nextToken
          || localStorage.getItem(TOKEN_STORAGE_KEY) !== requestToken
          || !nextSub
          || nextSub !== requestSub
          || nextUserId !== requestSub
        ) {
          return null;
        }
        localStorage.setItem(TOKEN_STORAGE_KEY, nextToken);
        if (nextUser) {
          localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(nextUser));
        }
        window.dispatchEvent(
          new CustomEvent('nanolab:token-refreshed', {
            detail: { token: nextToken, user: nextUser || null, userId: nextSub },
          })
        );
        return nextToken;
      })
      .catch(() => null)
      .finally(() => {
        if (_inflightSsoRefreshToken === requestToken) {
          _inflightSsoRefresh = null;
          _inflightSsoRefreshToken = null;
        }
      });
  }
  return _inflightSsoRefresh;
}
export const logoutApi = (sessionId) => api.post(
  '/auth/logout', sessionId ? { session_id: sessionId } : undefined, { timeout: 5000 }
);
export const openActivityApi = (sessionId, openingId) => api.post(
  '/auth/activity/open', { session_id: sessionId, opening_id: openingId }, { timeout: 5000 }
);
export const heartbeatActivityApi = (sessionId) => api.post(
  '/auth/activity/heartbeat', { session_id: sessionId }, { timeout: 5000 }
);
export const getAccessPresence = (params) => api.get('/access-logs/presence', { params });
export const getAccessLogs = (params) => api.get('/access-logs', { params });
export const getMe = () => api.get('/auth/me');
export const changePasswordApi = (currentPassword, newPassword) =>
  api.post('/auth/change-password', {
    current_password: currentPassword,
    new_password: newPassword,
  });


export const getUsers = () => api.get('/users');
export const getUsersSsoConfig = () => api.get('/users/sso-config');
export const getOdooDirectory = (q = '', limit = 50) =>
  api.get('/users/odoo-directory', { params: { q, limit } });
export const createUser = (data) => api.post('/users', data);
export const updateUser = (id, data) => api.put(`/users/${id}`, data);
export const deleteUser = (id) => api.delete(`/users/${id}`);
export const getRoles = () => api.get('/users/roles');
export const createRole = (data) => api.post('/users/roles', data);
export const updateRole = (roleCode, data) => api.put(`/users/roles/${roleCode}`, data);
export const deleteRole = (roleCode) => api.delete(`/users/roles/${roleCode}`);


export const getHealth = () => api.get('/health');
export const getStudies = () => api.get('/studies/');
export const createStudy = (data) => api.post('/studies/', data);
export const deleteStudy = (id, deleteLinkedSample = true) =>
  api.delete(`/studies/${id}`, { params: { delete_linked_sample: deleteLinkedSample } });
export const completeStudy = (id) => api.post(`/studies/${id}/complete`);
export const resetAllOperationalData = () => api.post('/studies/reset-all-data');

export const getMyNotifications = (params = {}) => api.get('/notifications/my', { params });
export const markNotificationRead = (alertId) => api.post(`/notifications/${alertId}/read`);
export const markAllNotificationsRead = () => api.post('/notifications/read-all');
export const getNotificationSettings = () => api.get('/notifications/settings');
export const updateNotificationSettings = (data) => api.put('/notifications/settings', data);
export const checkNotificationsNow = () => api.post('/notifications/check-now');
export const sendTestNotificationEmail = (payload = null) =>
  api.post(
    '/notifications/test-email',
    typeof payload === 'string' ? { target_email: payload } : (payload || {}),
  );
export const updatePersonnelContact = (id, data) => api.patch(`/personnel/${id}/contact`, data);
export const getPersonnel = () => api.get('/personnel/');
export const createPersonnel = (data) => api.post('/personnel/', data);
export const getEquipment = () => api.get('/equipment');
export const getRooms = () => api.get('/rooms');


export const getSummary = () => api.get('/planning/summary');
export const getTemplates = () => api.get('/planning/templates');
export const getCalibration = () => api.get('/planning/calibration');
export const updateCalibration = (data) => api.put('/planning/calibration', data);
export const getSteps = (params) => api.get('/planning/steps', { params });
export const getCalendar = () => api.get('/planning/calendar');

export const downloadOperationPlanExcel = async (params) => {
  const res = await api.get('/planning/export-excel', { params, responseType: 'blob' });
  const blob = new Blob([res.data], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = res.headers?.['content-disposition']?.match(/filename="([^"]+)"/)?.[1]
    || `operasyon-plani-${params.view}-${params.target_date}.xlsx`;
  try {
    document.body.appendChild(a);
    a.click();
  } finally {
    a.remove();
    window.URL.revokeObjectURL(url);
  }
};
export const getStudySchedule = (studyId) => api.get(`/planning/studies/${studyId}/schedule`);
export const previewSchedule = (data) => api.post('/planning/preview-schedule', data);
export const approveStudyPlan = (studyId) => api.post(`/planning/studies/${studyId}/approve`);
export const getBiologicalRevisionPreview = (studyId) =>
  api.get(`/planning/studies/${studyId}/revision-preview`);
export const approveBiologicalRevision = (studyId, data) =>
  api.post(`/planning/studies/${studyId}/approve-revision`, data);
export const getMyTasks = (targetDate) =>
  api.get('/planning/my-tasks', { params: targetDate ? { target_date: targetDate } : {} });
export const updateStepStatus = (stepId, data) =>
  api.patch(`/planning/steps/${stepId}/status`, data);
export const getDailyWorkload = (targetDate) =>
  api.get('/planning/workload', { params: { target_date: targetDate } });
export const getWeeklyWorkload = (targetDate) =>
  api.get('/planning/workload-weekly', { params: { target_date: targetDate } });
export const scheduleStudy = (data) => api.post('/planning/schedule-study', data);
export const checkPersonnelWorkload = (data) => api.post('/planning/check-workload', data);
export const getConflicts = (params) => api.get('/planning/conflicts', { params });
export const recomputeConflicts = () => api.post('/planning/recompute-conflicts');
export const resolveConflict = (id, data) => api.post(`/planning/conflicts/${id}/resolve`, data);
export const applyConflictResolution = (conflictId, data) =>
  api.post(`/planning/conflicts/${conflictId}/apply-resolution`, data);


export const exportStudyPlanDocx = (studyId) =>
  api.get(`/studies/${studyId}/export-study-plan`, { responseType: 'blob' });

export const getFm084 = (studyId) => api.get(`/studies/${studyId}/fm084`);

export const getStudyRawForms = (studyId) => api.get(`/studies/${studyId}/fm084/forms`);

export const uploadStudyRawForm = (studyId, formCode, file) => {
  const body = new FormData();
  body.append('file', file);
  return api.post(`/studies/${studyId}/fm084/forms/${formCode}`, body, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 180000,
  });
};

export const exportStudyDraftReport = (studyId) =>
  api.get(`/studies/${studyId}/fm084/draft`, { responseType: 'blob' });

export const getFm084Pdf = (studyId, documentId) =>
  api.get(`/studies/${studyId}/fm084/${documentId}/pdf`, { responseType: 'blob' });

export const uploadFm084 = (studyId, file) => {
  const body = new FormData();
  body.append('file', file);
  return api.post(`/studies/${studyId}/fm084`, body, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 180000,
  });
};

export const saveFm084Review = (studyId, documentId, rows) =>
  api.put(`/studies/${studyId}/fm084/${documentId}/review`, { rows });

export const saveStudySdWorkspace = (studyId, entries, expectedUserId = null) =>
  api.put(
    `/studies/${studyId}/fm084/sd-workspace`,
    { entries },
    expectedUserId != null ? { _expectedUserId: expectedUserId } : undefined
  );

export const exportFm084Draft = (studyId, documentId, rows = null) =>
  api.post(`/studies/${studyId}/fm084/${documentId}/draft`, rows ? { rows } : undefined, { responseType: 'blob' });


export const getRawStudyOverview = (studyId, params = {}) =>
  api.get(`/studies/${studyId}/raw-verification/overview`, { params });

export const getRawReviewQueue = (studyId) =>
  api.get(`/studies/${studyId}/raw-verification/review-queue`);

export const getRawVerificationWorkspace = (studyId, params = {}) =>
  api.get(`/studies/${studyId}/raw-verification/workspace`, { params });

export const createManualRawEntry = (studyId, data) =>
  api.post(`/studies/${studyId}/raw-verification/manual-entries`, data);

export const batchSaveManualRawEntries = (studyId, data, expectedUserId = null) =>
  api.post(
    `/studies/${studyId}/raw-verification/manual-entries/batch`,
    data,
    expectedUserId != null ? { _expectedUserId: expectedUserId } : undefined
  );

export const correctManualRawEntry = (studyId, entryId, data) =>
  api.post(`/studies/${studyId}/raw-verification/manual-entries/${entryId}/corrections`, data);

export const amendManualRawEntryDateEvidence = (studyId, entryId, data) =>
  api.post(`/studies/${studyId}/raw-verification/manual-entries/${entryId}/date-evidence`, data);

export const uploadRawScanBatch = (studyId, file, formCode = 'FM084') => {
  const body = new FormData();
  body.append('file', file);
  body.append('form_code', formCode);
  return api.post(`/studies/${studyId}/raw-verification/scan-batches`, body, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 180000,
  });
};

export const getRawScanBatchPdf = (studyId, batchId) =>
  api.get(`/studies/${studyId}/raw-verification/scan-batches/${batchId}/pdf`, { responseType: 'blob' });

export const retryRawScanBatchOcr = (studyId, batchId) =>
  api.post(`/studies/${studyId}/raw-verification/scan-batches/${batchId}/retry-ocr`, {}, { timeout: 180000 });

export const getRawScanPageImage = (studyId, batchId, pageNo) =>
  api.get(`/studies/${studyId}/raw-verification/scan-batches/${batchId}/pages/${pageNo}/image`, { responseType: 'blob' });

export const submitRawFieldReview = (studyId, data) =>
  api.post(`/studies/${studyId}/raw-verification/reviews`, data);

export const linkSharedRawSource = (studyId, data) =>
  api.post(`/studies/${studyId}/raw-verification/shared-sources`, data);

export const getRawReportTraceability = (studyId, params = {}) =>
  api.get(`/studies/${studyId}/raw-verification/report-traceability`, { params });

export const recordCustomerDraftApproval = (studyId, data) =>
  api.post(`/studies/${studyId}/raw-verification/draft-approvals`, data);

export const approveFinalReportRawData = (studyId, data = {}) =>
  api.post(`/studies/${studyId}/raw-verification/final-report-approve`, data);

export const downloadUnifiedDraftReportDocx = async (studyId, studyCode = '') => {
  const res = await api.get(`/studies/${studyId}/raw-verification/draft-report`, { responseType: 'blob' });
  const blob = new Blob([res.data], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safeCode = (studyCode || `Study_${studyId}`).replace(/[^A-Za-z0-9_.-]+/g, '_');
  a.href = url;
  a.download = `${safeCode}_Draft_Report.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => window.URL.revokeObjectURL(url), 5000);
};

export const downloadStudyPlanDocx = async (studyId, studyCode = '') => {
  const res = await exportStudyPlanDocx(studyId);
  const blob = new Blob([res.data], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safeCode = (studyCode || `Study_${studyId}`).replace(/[^A-Za-z0-9_.-]+/g, '_');
  a.href = url;
  a.download = `GLP_Study_Plan_Draft_${safeCode}.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => window.URL.revokeObjectURL(url), 5000);
};

export const downloadStudyReportDocx = async (studyId, studyCode = '') => {
  const res = await exportStudyDraftReport(studyId);
  const blob = new Blob([res.data], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  const safeCode = (studyCode || `Study_${studyId}`).replace(/[^A-Za-z0-9_.-]+/g, '_');
  a.href = url;
  a.download = `${safeCode}_Draft_Report.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => window.URL.revokeObjectURL(url), 5000);
};


export const uploadDocument = (file, onUploadProgress, dossierKey, dossierLabel) => {
  const form = new FormData();
  form.append('file', file);
  const params = {};
  if (dossierKey) params.dossier_key = dossierKey;
  if (dossierLabel) params.dossier_label = dossierLabel;
  return api.post('/documents/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    params,
    timeout: 180000,
    onUploadProgress,
  });
};
export const getDocuments = (params) => api.get('/documents', { params });
export const getDossiers = () => api.get('/documents/dossiers');
export const getDossier = (dossierKey) =>
  api.get('/documents/dossier', { params: dossierKey ? { dossier_key: dossierKey } : {} });
export const reparseDocument = (id) =>
  api.post(`/documents/${id}/reparse`, {}, { timeout: 180000 });
export const reparseAllDocuments = (params) =>
  api.post('/documents/reparse-all', {}, { params, timeout: 600000 });
export const deleteDocument = (id) => api.delete(`/documents/${id}`);


export const getRestrictions = () => api.get('/restrictions');
export const createRestriction = (data) => api.post('/restrictions', data);
export const updateRestriction = (id, data) => api.put(`/restrictions/${id}`, data);
export const deleteRestriction = (id) => api.delete(`/restrictions/${id}`);
export const previewRestrictionShift = (data) => api.post('/restrictions/preview-shift', data);
export const getRoomCapacities = () => api.get('/room-capacities');
export const updateRoomCapacity = (code, data) => api.put(`/room-capacities/${code}`, data);
export const getLongEquipment = () => api.get('/long-equipment');
export const updateLongEquipment = (code, data) => api.put(`/long-equipment/${code}`, data);


export const getSamples = () => api.get('/samples');
export const getNextSampleCode = () => api.get('/samples/next-code');
export const getSample = (id) => api.get(`/samples/${id}`);
export const createSample = (data) => api.post('/samples', data);
export const updateSample = (id, data) => api.put(`/samples/${id}`, data);
export const deleteSample = (id, cascadeStudy = true) =>
  api.delete(`/samples/${id}`, { params: { cascade_study: cascadeStudy } });
export const planSample = (id, data = {}) => api.post(`/samples/${id}/plan`, data, { timeout: 120000 });
export const autoScheduleAllSamples = () => api.post('/samples/auto-schedule-all', {}, { timeout: 300000 });
export const sampleWorkflowAction = (id, step, data) => api.post(`/samples/${id}/workflow/${step}`, data);
export const downloadSampleStudyPlan = async (sampleId, studyCode = '') => {
  const res = await api.get(`/samples/${sampleId}/study-plan-docx`, { responseType: 'blob', timeout: 180000 });
  const blob = new Blob([res.data], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  });
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `GLP_Study_Plan_Draft_${(studyCode || `Sample_${sampleId}`).replace(/[^A-Za-z0-9_.-]+/g, '_')}.docx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
};

export const getSampleDocuments = (id) => api.get(`/samples/${id}/documents`);
export const uploadSampleDocuments = (id, files, overwrite = false) => {
  const form = new FormData();
  Array.from(files).forEach((f) => form.append('files', f));
  return api.post(`/samples/${id}/documents`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    params: overwrite ? { overwrite: true } : {},
    timeout: 600000,
  });
};


export const extractBlobError = async (err, fallback = 'İşlem başarısız.') => {
  const data = err?.response?.data;
  if (data instanceof Blob) {
    try {
      const parsed = JSON.parse(await data.text());
      return extractError({ response: { data: parsed } }, fallback);
    } catch {
      return fallback;
    }
  }
  return extractError(err, fallback);
};


export const extractError = (err, fallback = 'Beklenmeyen bir hata oluştu.') => {
  const detail = err?.response?.data?.detail;
  if (!detail) return err?.message === 'Network Error' ? 'Backend servisine ulaşılamıyor (localhost:8000).' : fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join(' • ');
  if (typeof detail === 'object' && typeof detail.message === 'string') return detail.message;
  return fallback;
};

export default api;
