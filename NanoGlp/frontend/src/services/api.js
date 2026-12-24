import axios from 'axios';
import { ACTIVITY_STORAGE_KEY } from './activity';
import { reportSessionHeaders } from './sessionIdle';
import { reportServerBuildId } from './appVersion';

export const TOKEN_STORAGE_KEY = 'nanolab_glp_jwt';
export const USER_STORAGE_KEY = 'nanolab_glp_user';

export function purgeLegacyAuthStorage(storage = globalThis.localStorage) {
  try {
    storage?.removeItem?.(TOKEN_STORAGE_KEY);
    storage?.removeItem?.(USER_STORAGE_KEY);
  } catch {
    // Ignore storage stubs or restricted browser storage.
  }
}

purgeLegacyAuthStorage();

const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '/api/v1',
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
    'X-Requested-With': 'XMLHttpRequest',
  },
});

api.interceptors.request.use((config) => {
  config.withCredentials = true;
  if (!config.headers) config.headers = {};
  if (!config.headers['X-Requested-With']) {
    config.headers['X-Requested-With'] = 'XMLHttpRequest';
  }
  return config;
});

function readResponseHeader(headers, name) {
  if (!headers || typeof headers !== 'object') return null;
  if (typeof headers.get === 'function') {
    const val = headers.get(name);
    if (val !== undefined && val !== null) return val;
  }
  const lower = name.toLowerCase();
  if (headers[lower] !== undefined) return headers[lower];
  if (headers[name] !== undefined) return headers[name];
  const key = Object.keys(headers).find((k) => k.toLowerCase() === lower);
  return key ? headers[key] : null;
}

api.interceptors.response.use(
  (response) => {
    reportSessionHeaders(response?.headers);
    reportServerBuildId(readResponseHeader(response?.headers, 'x-app-build-id'));
    return response;
  },
  (error) => {
    reportSessionHeaders(error?.response?.headers);
    reportServerBuildId(readResponseHeader(error?.response?.headers, 'x-app-build-id'));
    const url = error?.config?.url || '';
    if (error?.response?.status === 401 && !url.includes('/auth/login')) {
      purgeLegacyAuthStorage();
      try {
        globalThis.localStorage?.removeItem?.(ACTIVITY_STORAGE_KEY);
      } catch {
        // Ignore storage stubs.
      }
      const reason = readResponseHeader(error?.response?.headers, 'x-auth-reason') || null;
      const detail = error?.response?.data?.detail;
      const message = typeof detail === 'string' ? detail : null;
      if (typeof globalThis.window?.dispatchEvent === 'function') {
        const evt = typeof globalThis.CustomEvent === 'function'
          ? new globalThis.CustomEvent('nanolab:unauthorized', { detail: { reason, message } })
          : new Event('nanolab:unauthorized');
        globalThis.window.dispatchEvent(evt);
      }
    }
    return Promise.reject(error);
  }
);


export const loginApi = (username, password) =>
  api.post('/auth/login', { username, password });
export const touchSessionApi = () =>
  api.post('/auth/touch', {}, { timeout: 5000 });
export const logoutApi = (sessionId, reason) => {
  const payload = {};
  if (sessionId) payload.session_id = sessionId;
  if (reason) payload.reason = reason;
  return api.post(
    '/auth/logout',
    Object.keys(payload).length ? payload : undefined,
    { timeout: 5000 }
  );
};
export const openActivityApi = (sessionId, openingId) => api.post(
  '/auth/activity/open', { session_id: sessionId, opening_id: openingId }, { timeout: 5000 }
);
export const heartbeatActivityApi = (sessionId) => api.post(
  '/auth/activity/heartbeat', { session_id: sessionId }, { timeout: 5000 }
);
export const getAccessPresence = (params, config = {}) =>
  api.get('/access-logs/presence', { ...config, params });
export const getAccessLogs = (params, config = {}) =>
  api.get('/access-logs', { ...config, params });
export const getAuditLogs = (params) => api.get('/audit-logs', { params });
export const getAuditLogFilters = () => api.get('/audit-logs/filters');
export const getMe = () => api.get('/auth/me');
export const changePasswordApi = (currentPassword, newPassword) =>
  api.post('/auth/change-password', {
    current_password: currentPassword,
    new_password: newPassword,
  });


export const getUsers = () => api.get('/users');
export const createUser = (data) => api.post('/users', data);
export const updateUser = (id, data) => api.put(`/users/${id}`, data);
export const deleteUser = (id) => api.delete(`/users/${id}`);
export const getRoles = () => api.get('/users/roles');
export const getPermissionCatalog = () => api.get('/users/permission-catalog');
export const getAuthTree = () => api.get('/users/auth-tree');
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

function saveExcelDownload(res, fallbackName) {
  const blob = new Blob([res.data], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = res.headers?.['content-disposition']?.match(/filename="([^"]+)"/)?.[1]
    || fallbackName;
  try {
    document.body.appendChild(a);
    a.click();
  } finally {
    a.remove();
    setTimeout(() => window.URL.revokeObjectURL(url), 5000);
  }
}

export const downloadOperationPlanExcel = async (params) => {
  const res = await api.get('/planning/export-excel', { params, responseType: 'blob' });
  saveExcelDownload(res, `operasyon-plani-${params.view}-${params.target_date}.xlsx`);
};
export const downloadSampleTrackingExcel = async () => {
  const res = await api.get('/samples/export-study-status', { responseType: 'blob' });
  saveExcelDownload(res, 'study-status.xlsx');
};
export const getStudySchedule = (studyId) => api.get(`/planning/studies/${studyId}/schedule`);
export const previewSchedule = (data) => api.post('/planning/preview-schedule', data);
export const approveStudyPlan = (studyId) => api.post(`/planning/studies/${studyId}/approve`);
export const requestScheduleRevision = (studyId, data) =>
  api.post(`/planning/studies/${studyId}/request-revision`, data);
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

export const saveStudySdWorkspace = (studyId, entries) =>
  api.put(`/studies/${studyId}/fm084/sd-workspace`, { entries });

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

export const batchSaveManualRawEntries = (studyId, data) =>
  api.post(`/studies/${studyId}/raw-verification/manual-entries/batch`, data);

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

export const getCytotoxicityWorkspace = (studyId) =>
  api.get(`/studies/${studyId}/cytotoxicity/workspace`);

export const saveCytotoxicityPlate = (studyId, solventPhase, data) =>
  api.put(`/studies/${studyId}/cytotoxicity/plates/${solventPhase}`, data);

export const getCytotoxicityReportData = (studyId) =>
  api.get(`/studies/${studyId}/cytotoxicity/report-data`);

export const saveCytotoxicityReferenceForm = (studyId, formCode, data) =>
  api.put(`/studies/${studyId}/cytotoxicity/reference-forms/${formCode}`, data);

export const uploadCytotoxicityReferenceSource = (studyId, formCode, file, revision = 0, reason = '') => {
  const form = new FormData();
  form.append('file', file);
  form.append('revision', String(revision));
  form.append('reason', reason);
  return api.post(`/studies/${studyId}/cytotoxicity/reference-forms/${formCode}/source`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};

export const downloadCytotoxicityReferenceSource = (studyId, formCode, digest) =>
  api.get(`/studies/${studyId}/cytotoxicity/reference-forms/${formCode}/source`, {
    params: { digest },
    responseType: 'blob',
  });

export const getStudyApprovals = (studyId, params = {}) =>
  api.get(`/studies/${studyId}/approvals`, { params });

export const actOnStudyApprovalStep = (studyId, stepId, data) =>
  api.post(`/studies/${studyId}/approvals/steps/${stepId}/act`, data);

export const createStudyApprovalVersion = (studyId, data) =>
  api.post(`/studies/${studyId}/approvals/versions`, data);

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
export const assignSampleStudyCode = (id, studyCode) =>
  api.put(`/samples/${id}/study-code`, { study_code: studyCode });
export const updateSampleRequestCode = (id, requestCode) =>
  api.put(`/samples/${id}/request-code`, { request_code: requestCode });
export const saveFm092Digital = (id, data) => api.put(`/samples/${id}/fm092/digital`, data);
export const getAcuteForm = (id, form) => api.get(`/samples/${id}/acute/${form}`);
export const saveAcuteDigital = (id, form, payload) => api.put(`/samples/${id}/acute/${form}/digital`, payload);
export const saveAcuteMetadata = (id, form, payload) => api.put(`/samples/${id}/acute/${form}/metadata`, payload);
export const verifyAcuteForm = (id, form, payload) => api.post(`/samples/${id}/acute/${form}/verify`, payload);
export const uploadAcuteSource = (id, code, file, revision, reason) => {
  const data = new FormData();
  data.append('file', file);
  data.append('revision', revision);
  data.append('reason', reason);
  return api.post(`/samples/${id}/acute/${code}/source`, data, { headers: { 'Content-Type': 'multipart/form-data' } });
};
export const downloadAcuteSource = (id, form, digest) =>
  api.get(`/samples/${id}/acute/${form}/source`, { params: { digest }, responseType: 'blob' });
export const getAcuteImage = (id, page, digest, form) =>
  api.get(`/samples/${id}/acute/${form}/pages/${page}/image`, { params: { digest }, responseType: 'blob' });
export const readAcutePage = (id, form, page, digest) =>
  api.post(`/samples/${id}/acute/${form}/pages/${page}/read`, null, { params: { digest } });
export const getFm092 = (id) => api.get(`/samples/${id}/fm092`);
export const verifyFm092 = (id, payload) => api.post(`/samples/${id}/fm092/verify`, payload);
export const getSensForm = (id, form) => api.get(`/samples/${id}/sensitization/${form}`);
export const saveSensDigital = (id, form, payload) => api.put(`/samples/${id}/sensitization/${form}/digital`, payload);
export const saveSensMetadata = (id, form, payload) => api.put(`/samples/${id}/sensitization/${form}/metadata`, payload);
export const verifySensForm = (id, form, payload) => api.post(`/samples/${id}/sensitization/${form}/verify`, payload);
export const uploadSensSource = (id, code, file, revision, reason) => {
  const data = new FormData();
  data.append('file', file);
  data.append('revision', revision);
  data.append('reason', reason);
  return api.post(`/samples/${id}/sensitization/${code}/source`, data, { headers: { 'Content-Type': 'multipart/form-data' } });
};
export const downloadSensSource = (id, form, digest) =>
  api.get(`/samples/${id}/sensitization/${form}/source`, { params: { digest }, responseType: 'blob' });
export const getSensImage = (id, page, digest, form) =>
  api.get(`/samples/${id}/sensitization/${form}/pages/${page}/image`, { params: { digest }, responseType: 'blob' });
export const readSensPage = (id, form, page, digest) =>
  api.post(`/samples/${id}/sensitization/${form}/pages/${page}/read`, null, { params: { digest } });
export const uploadFm092 = (id, file, revision, reason) => {
  const form = new FormData();
  form.append('file', file);
  form.append('revision', revision);
  form.append('reason', reason);
  return api.post(`/samples/${id}/fm092/source`, form, { headers: { 'Content-Type': 'multipart/form-data' } });
};
export const getFm092Image = (id, page, digest) =>
  api.get(`/samples/${id}/fm092/pages/${page}/image`, { params: { digest }, responseType: 'blob' });
export const readFm092 = (id, page, digest) =>
  api.post(`/samples/${id}/fm092/pages/${page}/read`, null, { params: { digest } });
export const saveFm092 = (id, page, data) => api.put(`/samples/${id}/fm092/pages/${page}`, data);
export const getSampleShipment = (id) => api.get(`/samples/${id}/shipment`);
export const updateSampleShipment = (id, data) => api.post(`/samples/${id}/shipment`, data);
export const uploadSampleShipmentFile = (id, kind, revision, file) => {
  const form = new FormData();
  form.append('revision', String(revision));
  form.append('file', file);
  return api.post(`/samples/${id}/shipment/files/${kind}`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};
export const getSampleShipmentFile = (id, kind) =>
  api.get(`/samples/${id}/shipment/files/${kind}`, { responseType: 'blob' });
export const getShipmentCustomerDocument = (id, documentId) =>
  api.get(`/samples/${id}/shipment/customer-documents/${documentId}`, { responseType: 'blob' });
export const getSampleSalesOps = (id) => api.get(`/samples/${id}/sales-ops`);
export const submitSalesOpsStep = (id, stepKey, data) => api.post(`/samples/${id}/sales-ops/step/${stepKey}`, data);
export const uploadSalesOpsFile = (id, stepKey, kind, revision, file) => {
  const form = new FormData();
  form.append('revision', String(revision));
  form.append('file', file);
  return api.post(`/samples/${id}/sales-ops/step/${stepKey}/files/${kind}`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};
export const getSalesOpsFile = (id, kind, index = 0) =>
  api.get(`/samples/${id}/sales-ops/files/${kind}`, { params: { index }, responseType: 'blob' });
export const deleteSalesOpsFile = (id, stepKey, kind, revision, index = 0) =>
  api.delete(`/samples/${id}/sales-ops/step/${stepKey}/files/${kind}`, { params: { revision, index } });
export const generateSalesOpsAgreement = (id, data) =>
  api.post(`/samples/${id}/sales-ops/step/06/generate-agreement`, data);
export const cancelSalesOps = (id, data) => api.post(`/samples/${id}/sales-ops/cancel`, data);
export const getSampleLabOps = (id) => api.get(`/samples/${id}/lab-ops`);
export const submitSampleLabOpsStep = (id, stepKey, data) =>
  api.post(`/samples/${id}/lab-ops/step/${stepKey}`, data);
export const uploadSampleLabOpsFile = (id, stepKey, kind, revision, file) => {
  const form = new FormData();
  form.append('revision', String(revision));
  form.append('file', file);
  return api.post(`/samples/${id}/lab-ops/step/${stepKey}/files/${kind}`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
};
export const getLabOpsFile = (id, kind) =>
  api.get(`/samples/${id}/lab-ops/files/${kind}`, { responseType: 'blob' });
export const deleteLabOpsFile = (id, stepKey, kind, revision) =>
  api.delete(`/samples/${id}/lab-ops/step/${stepKey}/files/${kind}`, { params: { revision } });
export const createSample = (data) => api.post('/samples', data);
export const createSampleUnderQuote = (quoteId, data) =>
  api.post(`/samples/quotes/${quoteId}/samples`, data);
export const createSiblingSampleFromSample = (sampleId, data) =>
  api.post(`/samples/${sampleId}/quote-samples`, data);
export const updateQuote = (quoteId, data) =>
  api.put(`/samples/quotes/${quoteId}`, data);
export const withdrawSampleTest = (sampleId, reason) =>
  api.post(`/samples/${sampleId}/withdraw-test`, { reason });
export const addSampleTest = (sampleId, data) =>
  api.post(`/samples/${sampleId}/add-test`, data);
export const updateSample = (id, data) => api.put(`/samples/${id}`, data);
export const deleteSample = (id, cascadeStudy = true) =>
  api.delete(`/samples/${id}`, { params: { cascade_study: cascadeStudy } });
export const bulkDeleteSamples = (sampleIds, cascadeStudy = true) =>
  api.post('/samples/bulk-delete', { sample_ids: sampleIds, cascade_study: cascadeStudy });
export const overrideSampleStatus = (id, status, reason = null, includeChildren = true) =>
  api.post(`/samples/${id}/manual-status`, { status, reason, include_children: includeChildren });
export const bulkUpdateSampleStatus = (sampleIds, status, reason = null, includeChildren = true) =>
  api.post('/samples/bulk-status', { sample_ids: sampleIds, status, reason, include_children: includeChildren });
export const overrideSampleReceiptStatus = (id, sampleStatus, reason = null, includeChildren = true) =>
  api.post(`/samples/${id}/manual-sample-status`, { sample_status: sampleStatus, reason, include_children: includeChildren });
export const bulkUpdateSampleReceiptStatus = (sampleIds, sampleStatus, reason = null, includeChildren = true) =>
  api.post('/samples/bulk-sample-status', { sample_ids: sampleIds, sample_status: sampleStatus, reason, include_children: includeChildren });
export const deleteSampleDocument = (sampleId, documentId) =>
  api.delete(`/samples/${sampleId}/documents/${documentId}`);
export const planSample = (id, data = {}) => api.post(`/samples/${id}/plan`, data, { timeout: 120000 });
export const autoScheduleAllSamples = () => api.post('/samples/auto-schedule-all', {}, { timeout: 300000 });
export const sampleWorkflowAction = (id, step, data) => api.post(`/samples/${id}/workflow/${step}`, data);
export const confirmRequestedTests = (id, token) =>
  api.post(`/samples/${id}/confirm-requested-tests`, { confirmation_token: token });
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
export const downloadTiisTestSource = (sampleId, documentId) =>
  api.get(`/samples/${sampleId}/documents/${documentId}/source`, { responseType: 'blob' });
export const reviewTiisTestMark = (sampleId, documentId, decision) =>
  api.post(`/samples/${sampleId}/documents/${documentId}/test-review`, decision);
export const uploadSampleDocuments = (id, files, overwrite = false, stepKey = null) => {
  const form = new FormData();
  Array.from(files).forEach((f) => form.append('files', f));
  const params = {};
  if (overwrite) params.overwrite = true;
  if (stepKey) params.step_key = stepKey;
  return api.post(`/samples/${id}/documents`, form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    params,
    timeout: 600000,
  });
};
export const uploadDraftSampleDocuments = (files, draftToken = null, options = {}) => {
  const form = new FormData();
  Array.from(files).forEach((f) => form.append('files', f));
  if (draftToken) form.append('draft_token', draftToken);
  if (options.runOcr === false) form.append('run_ocr', 'false');
  if (options.docRole) form.append('doc_role', options.docRole);
  return api.post('/samples/draft-documents', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    timeout: 600000,
  });
};
export const deleteDraftSampleDocument = (draftToken, fileId) =>
  api.delete(`/samples/draft-documents/${draftToken}/${fileId}`);
export const discardDraftSampleDocuments = (draftToken) =>
  api.delete(`/samples/draft-documents/${draftToken}`);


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
