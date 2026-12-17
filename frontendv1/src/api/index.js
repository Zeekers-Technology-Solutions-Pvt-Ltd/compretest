import { resolveApiBase } from './base'

// '/api' (proxied by next.config.ts) when NEXT_PUBLIC_API_URL is empty -- see ./base.js.
const BASE = resolveApiBase()

// fetch() rejects with an opaque TypeError ("Failed to fetch") when the
// backend is down, blocked by CORS, or the URL is wrong -- which used to
// surface as a silent/generic failure. Turn it into a clear message.
async function safeFetch(url, options) {
  try {
    return await fetch(url, options)
  } catch {
    const error = new Error(
      'Backend server unreachable. Please check your connection or try again in a moment.'
    )
    error.status = 0
    error.code = 'network'
    throw error
  }
}

// Builds a human-readable message from a failed response. FastAPI sends
// detail as a string (401/403/404), an array (422 validation) or an object.
function messageFor(status, detail, fallback) {
  // Prefer what the backend actually said (e.g. "Invalid credentials",
  // "Quiz not found") so existing pages keep their precise messages.
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail[0]?.msg) return detail[0].msg
  if (detail?.message) return detail.message
  // No JSON detail at all -> the response didn't come from our API handlers
  // (e.g. Next.js's own 404 page, or a proxy/gateway error).
  if (status === 404) {
    return 'Service not found (404). The API endpoint could not be reached -- check NEXT_PUBLIC_API_URL / the /api proxy (BACKEND_URL) configuration.'
  }
  if (status >= 500) {
    return `Server error (${status}). The backend may be down or unreachable -- please try again shortly.`
  }
  return fallback
}

async function req(method, path, body, token) {
  const headers = { 'Content-Type': 'application/json' }
  if (token) headers['Authorization'] = `Bearer ${token}`
  const res = await safeFetch(BASE + path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Request failed' }))
    // detail is sometimes a plain string, sometimes a structured object
    // (e.g. { message, attempt_id, status } from the lazy-expiry routes) —
    // keep both so callers that only read e.message keep working, while
    // callers that need the structured payload can read e.detail.
    const message = messageFor(res.status, err.detail, 'Request failed')
    const error = new Error(message)
    error.status = res.status
    error.detail = err.detail
    throw error
  }
  if (res.status === 204) return null
  return res.json()
}

async function upload(token, path, file) {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch(BASE + path, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: 'Upload failed' }))
    throw new Error(typeof err.detail === 'string' ? err.detail : 'Upload failed')
  }
  return res.json()
}

export const api = {
  // Auth
  register: (data) => req('POST', '/auth/register', data),
  // Self-register-or-login via Google Identity Services -- credential is
  // the ID token GoogleSignInButton gets back from Google. Returns the
  // same Token shape as login() ({access_token, user}); see POST
  // /auth/google in app/routers/auth.py.
  googleAuth: (credential) => req('POST', '/auth/google', { credential }),
  login: async (username, password) => {
    const form = new URLSearchParams({ username, password })
    const res = await safeFetch(BASE + '/auth/login', { method: 'POST', body: form })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Login failed' }))
      // detail is a plain string for a normal bad-credentials 401, but a
      // structured {code, email} object for the 403 unverified-email case
      // (see POST /auth/login in app/routers/auth.py) -- keep both on the
      // thrown Error like req()'s error.detail does below, so Login.jsx
      // can branch on e.detail?.code without re-parsing a stringified
      // message.
      const message = messageFor(res.status, err.detail, 'Login failed')
      const error = new Error(message)
      error.status = res.status
      error.detail = err.detail
      throw error
    }
    return res.json()
  },
  // Email verification for a password account (see POST /auth/register
  // above) -- verifyEmail returns the same Token shape as login()/
  // googleAuth() so the caller can log straight in on success; resendOtp
  // is a 204 with no body. See POST /auth/verify-email and
  // POST /auth/resend-otp in app/routers/auth.py.
  verifyEmail: (email, otp) => req('POST', '/auth/verify-email', { email, otp }),
  resendOtp: (email) => req('POST', '/auth/resend-otp', { email }),
  me: (token) => req('GET', '/auth/me', null, token),
  changePassword: (token, data) => req('PUT', '/auth/change-password', data, token),
  uploadProfilePicture: async (token, file) => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(BASE + '/auth/profile-picture', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Upload failed' }))
      throw new Error(err.detail || 'Upload failed')
    }
    return res.json()
  },

  // Admin - Organization (org admin only, role === 'admin' -- see
  // app/routers/organization.py). Org profile + manager management.
  getOrganization: (token) => req('GET', '/admin/organization', null, token),
  updateOrganization: (token, data) => req('PUT', '/admin/organization', data, token),
  uploadOrganizationLogo: (token, file) => upload(token, '/admin/organization/logo', file),
  removeOrganizationLogo: (token) => req('DELETE', '/admin/organization/logo', null, token),
  listManagers: (token) => req('GET', '/admin/managers', null, token),
  createManager: (token, data) => req('POST', '/admin/managers', data, token),
  deleteManager: (token, id) => req('DELETE', `/admin/managers/${id}`, null, token),
  getOrgEmailSettings: (token) => req('GET', '/admin/organization/email-settings', null, token),
  updateOrgEmailSettings: (token, data) => req('PUT', '/admin/organization/email-settings', data, token),
  testOrgEmailSettings: (token, toEmail) => req('POST', '/admin/organization/email-settings/test', { to_email: toEmail }, token),
  // Org-level email content customization (distinct from the SMTP
  // transport settings above) -- see GET/PUT/POST .../email-templates in
  // app/routers/organization.py. listEmailTemplates always returns all
  // three keys (quiz_invite/submission_ack/result), customized or not.
  listEmailTemplates: (token) => req('GET', '/admin/organization/email-templates', null, token),
  updateEmailTemplate: (token, templateKey, data) => req('PUT', `/admin/organization/email-templates/${templateKey}`, data, token),
  testEmailTemplate: (token, templateKey, toEmail) => req('POST', `/admin/organization/email-templates/${templateKey}/test`, { to_email: toEmail }, token),

  // Admin
  adminStats: (token) => req('GET', '/admin/stats', null, token),
  adminUsers: (token, params = '') => req('GET', `/admin/users${params}`, null, token),
  createStudent: (token, data) => req('POST', '/admin/users', data, token),
  updateStudent: (token, id, data) => req('PUT', `/admin/users/${id}`, data, token),
  deleteStudent: (token, id) => req('DELETE', `/admin/users/${id}`, null, token),
  importStudentsCsv: async (token, file) => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(BASE + '/admin/users/import-csv', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Import failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : (err.detail?.error || 'Import failed'))
    }
    return res.json()
  },
  downloadStudentImportTemplate: async (token) => {
    const res = await fetch(BASE + '/admin/users/import-template', {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Download failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Download failed')
    }
    return res.blob()
  },
  adminGroups: (token) => req('GET', '/admin/groups', null, token),
  createGroup: (token, data) => req('POST', '/admin/groups', data, token),
  updateGroup: (token, id, data) => req('PUT', `/admin/groups/${id}`, data, token),
  deleteGroup: (token, id) => req('DELETE', `/admin/groups/${id}`, null, token),
  createGroupInvite: (token, id, maxUses) => req('POST', `/admin/groups/${id}/invite`, maxUses ? { max_uses: maxUses } : null, token),
  regenerateGroupInvite: (token, id, maxUses) => req('POST', `/admin/groups/${id}/invite/regenerate`, maxUses ? { max_uses: maxUses } : null, token),
  revokeGroupInvite: (token, id) => req('DELETE', `/admin/groups/${id}/invite`, null, token),
  fetchGroupInviteQr: async (token, id, data) => {
    const res = await fetch(BASE + `/admin/groups/${id}/invite/qr?${new URLSearchParams({ data })}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'QR generation failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'QR generation failed')
    }
    return res.blob()
  },
  addGroupMember: (token, id, data) => req('POST', `/admin/groups/${id}/members`, data, token),
  removeGroupMember: (token, id, studentId) => req('DELETE', `/admin/groups/${id}/members/${studentId}`, null, token),
  quizAssignments: (token, quizId) => req('GET', `/admin/quizzes/${quizId}/assignments`, null, token),
  assignQuizToGroup: (token, quizId, data) => req('POST', `/admin/quizzes/${quizId}/assignments`, data, token),
  removeQuizAssignment: (token, assignmentId) => req('DELETE', `/admin/assignments/${assignmentId}`, null, token),
  adminQuizzes: (token, params = '') => req('GET', `/admin/quizzes${params}`, null, token),
  adminQuiz: (token, id) => req('GET', `/admin/quizzes/${id}`, null, token),
  quizAnalytics: (token, id) => req('GET', `/admin/quizzes/${id}/analytics`, null, token),
  quizLeaderboard: (token, id) => req('GET', `/admin/quizzes/${id}/leaderboard`, null, token),
  createQuiz: (token, data) => req('POST', '/admin/quizzes', data, token),
  updateQuiz: (token, id, data) => req('PUT', `/admin/quizzes/${id}`, data, token),
  deleteQuiz: (token, id) => req('DELETE', `/admin/quizzes/${id}`, null, token),
  addQuestion: (token, quizId, data) => req('POST', `/admin/quizzes/${quizId}/questions`, data, token),
  importQuestionsCsv: async (token, quizId, file) => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(BASE + `/admin/quizzes/${quizId}/questions/import-csv`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Import failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : (err.detail?.error || 'Import failed'))
    }
    return res.json()
  },
  downloadQuestionImportTemplate: async (token, quizId) => {
    const res = await fetch(BASE + `/admin/quizzes/${quizId}/questions/import-template`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Download failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Download failed')
    }
    return res.blob()
  },
  updateQuestion: (token, qId, data) => req('PUT', `/admin/questions/${qId}`, data, token),
  deleteQuestion: (token, qId) => req('DELETE', `/admin/questions/${qId}`, null, token),
  bulkDeleteQuestions: (token, questionIds) => req('POST', '/admin/questions/bulk-delete', { question_ids: questionIds }, token),
  // Question Bank (cross-quiz) — see app/routers/admin.py's "Question Bank"
  // section. list/link/unlink operate on the bank independent of any one
  // quiz's Question CRUD above.
  questionBank: (token, params = '') => req('GET', `/admin/question-bank${params}`, null, token),
  addBankQuestion: (token, data) => req('POST', '/admin/question-bank/questions', data, token),
  importBankQuestionsCsv: async (token, file) => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(BASE + '/admin/question-bank/import-csv', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Import failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : (err.detail?.error || 'Import failed'))
    }
    return res.json()
  },
  downloadBankQuestionImportTemplate: async (token) => {
    const res = await fetch(BASE + '/admin/question-bank/import-template', {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Download failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Download failed')
    }
    return res.blob()
  },
  // mpcashews import (Question Bank "Import from mpcashews" panel) --
  // see app/routers/question_import.py. previewMpcashewsTest is a
  // no-write dry run (GET, query params) the panel calls first so the
  // admin can see what a real import would do; importMpcashewsTest is
  // the actual write and returns created_ids/updated_ids so the panel
  // can immediately offer to link the results into a quiz.
  previewMpcashewsTest: (token, testId, courseId) => {
    const params = new URLSearchParams({ test_id: testId })
    if (courseId) params.set('course_id', courseId)
    return req('GET', `/admin/question-bank/import/mpcashews/preview?${params}`, null, token)
  },
  searchMpcashewsTests: (token, q, courseId) => {
    const params = new URLSearchParams({ q })
    if (courseId) params.set('course_id', courseId)
    return req('GET', `/admin/question-bank/import/mpcashews/tests?${params}`, null, token)
  },
  importMpcashewsTest: (token, data) => req('POST', '/admin/question-bank/import/mpcashews', data, token),
  linkQuestionToQuiz: (token, quizId, questionId) => req('POST', `/admin/quizzes/${quizId}/questions/${questionId}/link`, null, token),
  unlinkQuestionFromQuiz: (token, quizId, questionId) => req('DELETE', `/admin/quizzes/${quizId}/questions/${questionId}/link`, null, token),
  reorderQuestions: (token, quizId, questionIds) => req('PUT', `/admin/quizzes/${quizId}/questions/reorder`, { question_ids: questionIds }, token),
  uploadQuestionImage: (token, questionId, file) => upload(token, `/admin/questions/${questionId}/image`, file),
  removeQuestionImage: (token, questionId) => req('DELETE', `/admin/questions/${questionId}/image`, null, token),
  uploadOptionImage: (token, questionId, optionIndex, file) => upload(token, `/admin/questions/${questionId}/options/${optionIndex}/image`, file),
  removeOptionImage: (token, questionId, optionIndex) => req('DELETE', `/admin/questions/${questionId}/options/${optionIndex}/image`, null, token),
  quizAttempts: (token, quizId) => req('GET', `/admin/quizzes/${quizId}/attempts`, null, token),
  adminDeleteAttempt: (token, id) => req('DELETE', `/admin/attempts/${id}`, null, token),
  adminBulkDeleteAttempts: (token, ids) => req('POST', '/admin/attempts/bulk-delete', { ids }, token),
  adminAttempts: (token, params = '') => req('GET', `/admin/attempts${params}`, null, token),
  exportAttempts: async (token, params = '') => {
    const res = await fetch(BASE + `/admin/attempts/export${params}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Export failed' }))
      throw new Error(err.detail || 'Export failed')
    }
    return res.blob()
  },
  adminAttemptResult: (token, attemptId) => req('GET', `/admin/attempts/${attemptId}/result`, null, token),
  sendResultEmail: (token, data) => req('POST', '/admin/attempts/send-result-email', data, token),
  createGuestAccounts: (token, attemptIds) => req('POST', '/admin/attempts/create-guest-accounts', { attempt_ids: attemptIds }, token),
  adminAttemptActivity: (token, attemptId) => req('GET', `/admin/attempts/${attemptId}/activity`, null, token),
  adminAttemptIntegrity: (token, attemptId) => req('GET', `/proctoring/admin/attempts/${attemptId}`, null, token),
  adminAttemptIntegrityEvents: (token, attemptId) => req('GET', `/proctoring/admin/attempts/${attemptId}/events`, null, token),
  adminAttemptEvidence: (token, attemptId) => req('GET', `/proctoring/admin/attempts/${attemptId}/evidence`, null, token),
  fetchEvidenceImage: async (token, evidenceImageUrl) => {
    // evidenceImageUrl is the relative path returned in EvidenceOut.image_url
    // (e.g. "/proctoring/admin/evidence/123/image") -- the endpoint is
    // auth-gated and ownership-checked (see admin_evidence_image in
    // app/routers/proctoring.py), so it can't be used as a plain <img src>;
    // fetch it with the admin's token and hand back an object URL instead.
    const res = await fetch(BASE + evidenceImageUrl, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) throw new Error('Could not load evidence image')
    const blob = await res.blob()
    return URL.createObjectURL(blob)
  },
  proctoringDetectorStatus: (token) => req('GET', '/proctoring/admin/detector-status', null, token),
  adminLive: (token) => req('GET', '/admin/live', null, token),
  enablePublicLink: (token, quizId) => req('POST', `/admin/quizzes/${quizId}/public-link`, {}, token),
  disablePublicLink: (token, quizId) => req('DELETE', `/admin/quizzes/${quizId}/public-link`, null, token),
  // Bulk-generate public links -- quizIds explicit, or omit/pass [] to
  // target every audience === 'public_catalog' quiz the caller can see
  // (see POST /admin/quizzes/bulk-public-link in app/routers/admin.py).
  bulkEnablePublicLink: (token, quizIds = []) => req('POST', '/admin/quizzes/bulk-public-link', { quiz_ids: quizIds }, token),
  sendQuizLink: (token, quizId, userIds) => req('POST', `/admin/quizzes/${quizId}/send-link`, { user_ids: userIds }, token),
  gradingQueue: (token) => req('GET', '/admin/grading-queue', null, token),
  gradableAnswers: (token, attemptId) => req('GET', `/admin/attempts/${attemptId}/grade`, null, token),
  gradeAttempt: (token, attemptId, grades) => req('POST', `/admin/attempts/${attemptId}/grade`, { grades }, token),
  // AI-assisted grading suggestions (Grading Queue "AI Grade" toggle/button)
  // -- see POST /admin/attempts/{id}/grade/ai in app/routers/admin.py.
  // Purely advisory: returns {items: [{question_id, points, reasoning}]}
  // for the admin to review/edit before saving through gradeAttempt above.
  aiGradeAttempt: (token, attemptId, leniency) => req('POST', `/admin/attempts/${attemptId}/grade/ai`, { leniency }, token),

  // AI Question Generation (Admin AI Question Generator) — see
  // app/routers/ai_admin.py. generate calls Gemini and saves a batch of
  // draft questions; the review endpoints below let an admin edit/delete/
  // add/approve drafts (individually or as a whole batch) before they can
  // be picked up by the Question Bank / "add to quiz" flows.
  //
  // Course / Course-Outcome / Unit / Topic listing + authoring (app/
  // routers/courses.py) -- powers both the AI Question Generator/Chat
  // forms' academic-mapping dropdowns AND the Course Management page
  // (AdminCourses.jsx) that actually authors this structure.
  // adminCourses lists every course in the admin's org (id/name/code, for
  // the Course dropdown); adminCourse fetches one course's full detail
  // (outcomes for the CO dropdown + description, units with their topics
  // nested for the Unit -> Topic cascade) once it's selected. Every write
  // call below returns that same full-detail shape, so callers can just
  // replace their local course object with the response.
  adminCourses: (token) => req('GET', '/admin/courses', null, token),
  adminCourse: (token, id) => req('GET', `/admin/courses/${id}`, null, token),
  createCourse: (token, data) => req('POST', '/admin/courses', data, token),
  updateCourse: (token, id, data) => req('PATCH', `/admin/courses/${id}`, data, token),
  deleteCourse: (token, id) => req('DELETE', `/admin/courses/${id}`, null, token),
  createCourseOutcome: (token, courseId, data) => req('POST', `/admin/courses/${courseId}/outcomes`, data, token),
  updateCourseOutcome: (token, courseId, outcomeId, data) => req('PATCH', `/admin/courses/${courseId}/outcomes/${outcomeId}`, data, token),
  deleteCourseOutcome: (token, courseId, outcomeId) => req('DELETE', `/admin/courses/${courseId}/outcomes/${outcomeId}`, null, token),
  createSyllabusUnit: (token, courseId, data) => req('POST', `/admin/courses/${courseId}/units`, data, token),
  updateSyllabusUnit: (token, courseId, unitId, data) => req('PATCH', `/admin/courses/${courseId}/units/${unitId}`, data, token),
  deleteSyllabusUnit: (token, courseId, unitId) => req('DELETE', `/admin/courses/${courseId}/units/${unitId}`, null, token),
  createSyllabusTopic: (token, courseId, unitId, data) => req('POST', `/admin/courses/${courseId}/units/${unitId}/topics`, data, token),
  updateSyllabusTopic: (token, courseId, unitId, topicId, data) => req('PATCH', `/admin/courses/${courseId}/units/${unitId}/topics/${topicId}`, data, token),
  deleteSyllabusTopic: (token, courseId, unitId, topicId) => req('DELETE', `/admin/courses/${courseId}/units/${unitId}/topics/${topicId}`, null, token),
  // Assessment Types (admin-managed list -- see app/routers/assessment_types.py)
  // -- replaces the old hardcoded ASSESSMENT_TYPES array on
  // AdminAiQuestions.jsx / AdminAiChat.jsx. Org-scoped, same pattern as
  // the Course CRUD calls above.
  assessmentTypes: (token) => req('GET', '/admin/assessment-types', null, token),
  createAssessmentType: (token, data) => req('POST', '/admin/assessment-types', data, token),
  updateAssessmentType: (token, id, data) => req('PATCH', `/admin/assessment-types/${id}`, data, token),
  deleteAssessmentType: (token, id) => req('DELETE', `/admin/assessment-types/${id}`, null, token),
  // Syllabus Import / Parse (Import / Parse Syllabus button on Course
  // Management) -- see POST .../syllabus/parse and .../syllabus/save in
  // app/routers/courses.py. parseSyllabus never writes to the DB, it just
  // returns a Unit -> Topic preview {units, warnings, used_ai} for the
  // admin to review/edit; saveSyllabus persists whatever preview state the
  // admin confirms (only checked/kept topics) and returns the usual
  // CourseDetailOut shape, same as every other write endpoint here.
  parseSyllabus: (token, courseId, text, useAi) => req('POST', `/admin/courses/${courseId}/syllabus/parse`, { text, use_ai: !!useAi }, token),
  saveSyllabus: (token, courseId, units) => req('POST', `/admin/courses/${courseId}/syllabus/save`, { units }, token),
  generateAiQuestions: (token, data) => req('POST', '/admin/ai/generate', data, token),
  // Streaming variant -- POSTs to /admin/ai/generate/stream and reads the
  // response body as NDJSON (one JSON object per line), calling onEvent
  // for each line as it arrives so the caller can render questions live
  // instead of waiting for the whole batch. Event shapes match the
  // backend's event_stream() in app/routers/ai_admin.py:
  //   {type:'question', batch_id, question} | {type:'skipped', batch_id, reason}
  //   {type:'error', batch_id, message} | {type:'done', batch_id, requested_count, generated_count, skipped}
  generateAiQuestionsStream: async (token, data, onEvent) => {
    const res = await fetch(BASE + '/admin/ai/generate/stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify(data),
    })
    if (!res.ok || !res.body) {
      const err = await res.json().catch(() => ({ detail: 'Request failed' }))
      const message = typeof err.detail === 'string' ? err.detail : (err.detail?.message || 'Request failed')
      const error = new Error(message)
      error.status = res.status
      throw error
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    const flushLine = (line) => {
      const trimmed = line.trim()
      if (!trimmed) return
      try {
        onEvent(JSON.parse(trimmed))
      } catch {
        // ignore a malformed/partial line rather than killing the stream
      }
    }
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let newlineIndex
      while ((newlineIndex = buffer.indexOf('\n')) !== -1) {
        flushLine(buffer.slice(0, newlineIndex))
        buffer = buffer.slice(newlineIndex + 1)
      }
    }
    if (buffer) flushLine(buffer)
  },
  aiBatches: (token) => req('GET', '/admin/ai/batches', null, token),
  aiBatchQuestions: (token, batchId) => req('GET', `/admin/ai/batches/${batchId}/questions`, null, token),
  approveAiBatch: (token, batchId) => req('POST', `/admin/ai/batches/${batchId}/approve`, null, token),
  discardAiBatch: (token, batchId) => req('DELETE', `/admin/ai/batches/${batchId}`, null, token),
  // Turns a batch's already-approved questions straight into a Quiz --
  // the AI Generator page's equivalent of publishQuestionSet below. See
  // POST /admin/ai/batches/{id}/publish in app/routers/ai_admin.py.
  publishAiBatch: (token, batchId, data) => req('POST', `/admin/ai/batches/${batchId}/publish`, data, token),
  aiDrafts: (token, batchId) => req('GET', `/admin/ai/drafts${batchId ? `?batch_id=${batchId}` : ''}`, null, token),
  addAiDraft: (token, data) => req('POST', '/admin/ai/drafts', data, token),
  updateAiDraft: (token, questionId, data) => req('PUT', `/admin/ai/drafts/${questionId}`, data, token),
  deleteAiDraft: (token, questionId) => req('DELETE', `/admin/ai/drafts/${questionId}`, null, token),
  approveAiDraft: (token, questionId) => req('POST', `/admin/ai/drafts/${questionId}/approve`, null, token),

  // AI Question Chat (Admin AI Question Chat) -- see app/routers/ai_chat.py.
  // A conversational companion to the form generator above: each message
  // is turned into generate/update/delete actions against the
  // conversation's own batch. aiChatSendMessage runs one turn and returns
  // {conversation, assistant_message, questions} in one round trip.
  aiChatConversations: (token) => req('GET', '/admin/ai/chat', null, token),
  createAiChatConversation: (token, message, academic = {}) => req('POST', '/admin/ai/chat', { message, ...academic }, token),
  aiChatConversation: (token, id) => req('GET', `/admin/ai/chat/${id}`, null, token),
  deleteAiChatConversation: (token, id) => req('DELETE', `/admin/ai/chat/${id}`, null, token),
  aiChatSendMessage: (token, id, message, academic = {}) => req('POST', `/admin/ai/chat/${id}/messages`, { message, ...academic }, token),
  approveAiChatBatch: (token, id) => req('POST', `/admin/ai/chat/${id}/approve`, null, token),

  // Exam Paper Builder (upload a model paper for an exam -> Gemini works
  // out its structure -> admin corrects it -> generate a brand-new paper
  // in that pattern -> download as Word/PDF) -- see
  // app/routers/paper_templates.py. Generated papers land as normal AI
  // batches (aiBatches/aiBatchQuestions/approveAiBatch/discardAiBatch
  // above all work on them unchanged); exportAiBatchPaper below is the
  // print-ready Word/PDF download, and works for ANY AI batch, not just
  // ones generated from a template.
  listPaperTemplates: (token, examId) => req('GET', `/admin/paper-templates${examId ? `?exam_id=${examId}` : ''}`, null, token),
  getPaperTemplate: (token, id) => req('GET', `/admin/paper-templates/${id}`, null, token),
  uploadPaperTemplate: async (token, examId, name, file) => {
    const form = new FormData()
    form.append('exam_id', examId)
    if (name) form.append('name', name)
    form.append('file', file)
    const res = await fetch(BASE + '/admin/paper-templates', {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: form,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Upload failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Upload failed')
    }
    return res.json()
  },
  createManualPaperTemplate: (token, examId, data) => req('POST', `/admin/paper-templates/manual?exam_id=${examId}`, data, token),
  updatePaperTemplate: (token, id, data) => req('PUT', `/admin/paper-templates/${id}`, data, token),
  reanalyzePaperTemplate: (token, id) => req('POST', `/admin/paper-templates/${id}/reanalyze`, null, token),
  deletePaperTemplate: (token, id) => req('DELETE', `/admin/paper-templates/${id}`, null, token),
  downloadPaperTemplateFile: async (token, id) => {
    const res = await fetch(BASE + `/admin/paper-templates/${id}/file`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Download failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Download failed')
    }
    const blob = await res.blob()
    const disposition = res.headers.get('Content-Disposition') || ''
    const match = /filename\*=UTF-8''([^;]+)/.exec(disposition)
    const filename = match ? decodeURIComponent(match[1]) : 'template'
    return { blob, filename }
  },
  // Streams NDJSON as the paper is generated section by section -- see
  // POST /admin/paper-templates/{id}/generate in
  // app/routers/paper_templates.py for the exact event shapes
  // ({type:'start'|'section_start'|'question'|'skipped'|'section_done'|'error'|'done', ...}).
  // Same incremental-line-reading approach as generateAiQuestionsStream above.
  generatePaperStream: async (token, templateId, data, onEvent) => {
    const res = await fetch(BASE + `/admin/paper-templates/${templateId}/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
      body: JSON.stringify(data),
    })
    if (!res.ok || !res.body) {
      const err = await res.json().catch(() => ({ detail: 'Request failed' }))
      const message = typeof err.detail === 'string' ? err.detail : (err.detail?.message || 'Request failed')
      const error = new Error(message)
      error.status = res.status
      throw error
    }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    const flushLine = (line) => {
      const trimmed = line.trim()
      if (!trimmed) return
      try {
        onEvent(JSON.parse(trimmed))
      } catch {
        // ignore a malformed/partial line rather than killing the stream
      }
    }
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let newlineIndex
      while ((newlineIndex = buffer.indexOf('\n')) !== -1) {
        flushLine(buffer.slice(0, newlineIndex))
        buffer = buffer.slice(newlineIndex + 1)
      }
    }
    if (buffer) flushLine(buffer)
  },
  // Print-ready Word/PDF download for any AI batch (template-generated or
  // not) -- see GET /admin/ai/batches/{id}/export in
  // app/routers/paper_templates.py.
  exportAiBatchPaper: async (token, batchId, { format = 'pdf', answers = false, title } = {}) => {
    const params = new URLSearchParams({ format, answers: String(!!answers) })
    if (title) params.set('title', title)
    const res = await fetch(BASE + `/admin/ai/batches/${batchId}/export?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Export failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Export failed')
    }
    const blob = await res.blob()
    const disposition = res.headers.get('Content-Disposition') || ''
    const match = /filename\*=UTF-8''([^;]+)/.exec(disposition)
    const filename = match ? decodeURIComponent(match[1]) : `question_paper.${format}`
    return { blob, filename }
  },
  // Preview/edit a generated paper: getBatchPaper returns the paper as it
  // will print (sections + ordered questions), saveBatchPaper stores the
  // editor's arrangement -- see GET/PUT /admin/ai/batches/{id}/paper in
  // app/routers/paper_templates.py.
  getBatchPaper: (token, batchId) => req('GET', `/admin/ai/batches/${batchId}/paper`, null, token),
  saveBatchPaper: (token, batchId, data) => req('PUT', `/admin/ai/batches/${batchId}/paper`, data, token),

  // Question Sets (bank -> non-overlapping exam sets) — see
  // app/routers/admin.py's "Question Sets" section.
  generateQuestionSets: (token, data) => req('POST', '/admin/question-sets/generate', data, token),
  questionSets: (token, params = '') => req('GET', `/admin/question-sets${params}`, null, token),
  questionSet: (token, id) => req('GET', `/admin/question-sets/${id}`, null, token),
  publishQuestionSet: (token, id, data) => req('POST', `/admin/question-sets/${id}/publish`, data, token),

  // Live quiz channels
  createLiveChannel: (token, data) => req('POST', '/live/channels', data, token),
  listLiveChannels: (token) => req('GET', '/live/channels', null, token),
  closeLiveChannel: (token, code) => req('DELETE', `/live/channels/${code}`, null, token),

  // User
  userQuizzes: (token, params = '') => req('GET', `/user/quizzes${params}`, null, token),
  userQuiz: (token, id) => req('GET', `/user/quizzes/${id}`, null, token),
  testInstructions: (token, id) => req('GET', `/user/quizzes/${id}/instructions`, null, token),
  // scoringMode: optional "negative" | "no_negative" -- only meaningful
  // the first time an attempt is created for this quiz (see
  // AttemptStartRequest in app/schemas/quiz.py); a resumed attempt
  // ignores it since the mode is already locked in. Currently only ever
  // sent from the NEET negative-marking choice on the Test Instructions
  // screen (see TestInstructionsOut.exam_slug).
  startQuiz: (token, id, scoringMode) => req('POST', `/user/quizzes/${id}/start`, scoringMode ? { scoring_mode: scoringMode } : {}, token),
  saveAttemptProgress: (token, attemptId, data) => req('PUT', `/user/attempts/${attemptId}/progress`, data, token),
  recordAttemptEvent: (token, attemptId, data) => req('POST', `/user/attempts/${attemptId}/events`, data, token),
  enrollFace: (token, blob) => upload(token, '/proctoring/face/enroll', new File([blob], 'enroll.jpg', { type: blob.type || 'image/jpeg' })),
  faceStatus: (token, candidateId) => req('GET', `/proctoring/face/status/${candidateId}`, null, token),
  startProctoringSession: (token, attemptId) => req('POST', '/proctoring/sessions/start', { attempt_id: attemptId, consent: true }, token),
  recordProctoringEvent: (token, sessionId, data) => req('POST', `/proctoring/sessions/${sessionId}/events`, data, token),
  analyzeProctoringFrame: async (token, sessionId, blob) => {
    const form = new FormData()
    form.append('file', blob, 'proctoring-frame.jpg')
    const res = await fetch(BASE + `/proctoring/sessions/${sessionId}/frames`, { method: 'POST', headers: { Authorization: `Bearer ${token}` }, body: form })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Frame analysis failed' }))
      const error = new Error(typeof err.detail === 'string' ? err.detail : 'Frame analysis failed')
      error.status = res.status
      throw error
    }
    return res.json()
  },
  endProctoringSession: (token, sessionId) => req('POST', `/proctoring/sessions/${sessionId}/end`, {}, token),
  proctoringRisk: (token, sessionId) => req('GET', `/proctoring/sessions/${sessionId}/risk`, null, token),
  submitQuiz: (token, attemptId, answers, questionTimes = {}) => req('POST', `/user/attempts/${attemptId}/submit`, { answers, question_times: questionTimes }, token),
  myResults: (token) => req('GET', '/user/results', null, token),
  resultDetail: (token, id) => req('GET', `/user/results/${id}`, null, token),
  // Weak/strong subject & chapter breakdown for the current student against
  // one exam (e.g. "neet") -- see GET /user/exams/{slug}/insights in
  // app/routers/user.py. Powers the /progress/[examSlug] page below.
  examInsights: (token, slug) => req('GET', `/user/exams/${slug}/insights`, null, token),
  // Complete cross-exam student analysis ("My Analysis") -- see GET
  // /user/analysis / POST /user/analysis/ai-summary in
  // app/routers/user.py. studentAnalysis is the fast numeric page load;
  // studentAnalysisAiSummary is a separate opt-in POST (an "AI Analysis"
  // button) since it calls Gemini and can take a few seconds.
  studentAnalysis: (token) => req('GET', '/user/analysis', null, token),
  studentAnalysisAiSummary: (token) => req('POST', '/user/analysis/ai-summary', {}, token),
  // Student AI Practice (self-registered students generate their own NEET
  // practice questions) -- see app/routers/student_ai.py. Every question
  // carries exam_likelihood (0-100, how likely it is to appear in NEET)
  // and answer_confidence (0-100, how sure the system is the keyed answer
  // is right); a fresh question never includes correct_option/explanation
  // until answered or revealed (see answerStudentAiQuestion below).
  studentAiOptions: (token) => req('GET', '/student/ai/options', null, token),
  generateStudentAi: (token, data) => req('POST', '/student/ai/generate', data, token),
  studentAiWrittenGenerate: (token, body) => req('POST', '/student/ai/written/generate', body, token),
  studentAiWrittenReport: (token, id) => req('POST', `/student/ai/written/${id}/report`, null, token),
  studentAiWrittenDelete: (token, id) => req('DELETE', `/student/ai/written/${id}`, null, token),
  studentAiWrittenSubmit: (token, id, body) => req('POST', `/student/ai/written/${id}/submit`, body, token),
  studentAiWrittenList: (token, date) => req('GET', `/student/ai/written?date=${date}`, null, token),
  studentAiCalendar: (token, month) => req('GET', `/student/ai/calendar?month=${month}`, null, token),
  studentAiQuestions: (token, params = '') => req('GET', `/student/ai/questions${params}`, null, token),
  answerStudentAiQuestion: (token, id, data) => req('POST', `/student/ai/questions/${id}/answer`, data, token),
  reportStudentAiQuestion: (token, id) => req('POST', `/student/ai/questions/${id}/report`, null, token),
  deleteStudentAiQuestion: (token, id) => req('DELETE', `/student/ai/questions/${id}`, null, token),
  studentAiStats: (token) => req('GET', '/student/ai/stats', null, token),
  // Timed self-quiz history -- see POST/GET /student/ai/quiz-sessions in
  // app/routers/student_ai.py. create is called once when a SelfQuiz is
  // submitted: data = {items: [{question_id, selected_option|null, seconds}],
  // time_limit_seconds, time_used_seconds, negative_marking}.
  createStudentAiQuizSession: (token, data) => req('POST', '/student/ai/quiz-sessions', data, token),
  studentAiQuizSessions: (token, params = '') => req('GET', `/student/ai/quiz-sessions${params}`, null, token),
  studentAiQuizSession: (token, id) => req('GET', `/student/ai/quiz-sessions/${id}`, null, token),
  // Print-ready PDF/Word paper of the student's own AI questions (ids =
  // array of question ids, omit for the whole set) -- see GET
  // /student/ai/export in app/routers/student_ai.py. Same {blob, filename}
  // shape as exportAiBatchPaper above.
  exportStudentAiQuestions: async (token, { ids, written_ids, unified_order, format = 'pdf', answers = false, title } = {}) => {
    const params = new URLSearchParams({ format, answers: String(!!answers) })
    if (ids && ids.length) params.set('ids', ids.join(','))
    if (written_ids && written_ids.length) params.set('written_ids', written_ids.join(','))
    if (unified_order && unified_order.length) params.set('unified_order', unified_order.join(','))
    if (title) params.set('title', title)
    const res = await fetch(BASE + `/student/ai/export?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Export failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Export failed')
    }
    const blob = await res.blob()
    const disposition = res.headers.get('Content-Disposition') || ''
    const match = /filename\*=UTF-8''([^;]+)/.exec(disposition)
    const filename = match ? decodeURIComponent(match[1]) : `practice_questions.${format}`
    return { blob, filename }
  },

  myGroups: (token) => req('GET', '/user/groups', null, token),
  groupInvite: (token, inviteToken) => req('GET', `/user/groups/invite/${inviteToken}`, null, token),
  joinGroupInvite: (token, inviteToken) => req('POST', '/user/groups/invite/join', { invite_token: inviteToken }, token),
  // Open (self-join) groups -- see GET/POST /user/groups/open... in
  // app/routers/user.py. Any signed-in user, including self-registered
  // accounts with no organization, can list and join/leave them.
  openGroups: (token) => req('GET', '/user/groups/open', null, token),
  joinOpenGroup: (token, groupId) => req('POST', `/user/groups/open/${groupId}/join`, null, token),
  leaveOpenGroup: (token, groupId) => req('POST', `/user/groups/open/${groupId}/leave`, null, token),

  // Group chat -- see app/routers/group_chat.py. Chat is switched on per
  // group by the owner / org admin (setGroupChatEnabled); members and
  // managers can read/post only while it is on. groupChatMessages is used
  // both for the first load (no afterId) and for polling (afterId = last
  // seen message id); beforeId loads older history.
  groupChatStatus: (token) => req('GET', '/group-chat/groups', null, token),
  setGroupChatEnabled: (token, groupId, enabled) => req('PUT', `/group-chat/groups/${groupId}/enabled`, { enabled }, token),
  groupChatMessages: (token, groupId, { afterId, beforeId, limit } = {}) => {
    const params = new URLSearchParams()
    if (afterId) params.set('after_id', afterId)
    if (beforeId) params.set('before_id', beforeId)
    if (limit) params.set('limit', limit)
    const qs = params.toString()
    return req('GET', `/group-chat/groups/${groupId}/messages${qs ? `?${qs}` : ''}`, null, token)
  },
  postGroupChatMessage: (token, groupId, body) => req('POST', `/group-chat/groups/${groupId}/messages`, { body }, token),
  deleteGroupChatMessage: (token, groupId, messageId) => req('DELETE', `/group-chat/groups/${groupId}/messages/${messageId}`, null, token),

  // Public exam catalog (no auth) -- see app/routers/exams.py. Backs the
  // SiteHeader "Practice Tests" dropdown and the marketing homepage's
  // exam grid; the /exams/* pages themselves fetch this server-side via
  // src/lib/examCatalog.js instead, so this pair only exists for the
  // client-side header/homepage that render everywhere (including inside
  // the authenticated app shell).
  listExams: (category) => req('GET', `/exams${category ? `?category=${category}` : ''}`),
  getExam: (slug) => req('GET', `/exams/${slug}`),

  // Exam catalog authoring (Super Admin only -- role === 'super_admin',
  // see get_super_admin_user in app/core/security.py). Same underlying
  // Exam/ExamSubject rows the public pair above reads, just the writable
  // /admin/exams routes in app/routers/admin.py.
  adminListExams: (token, category) => req('GET', `/admin/exams${category ? `?category=${category}` : ''}`, null, token),
  adminGetExam: (token, id) => req('GET', `/admin/exams/${id}`, null, token),
  createExam: (token, data) => req('POST', '/admin/exams', data, token),
  updateExam: (token, id, data) => req('PUT', `/admin/exams/${id}`, data, token),
  deleteExam: (token, id) => req('DELETE', `/admin/exams/${id}`, null, token),
  addExamSubject: (token, examId, data) => req('POST', `/admin/exams/${examId}/subjects`, data, token),
  updateExamSubject: (token, examId, subjectId, data) => req('PUT', `/admin/exams/${examId}/subjects/${subjectId}`, data, token),
  deleteExamSubject: (token, examId, subjectId) => req('DELETE', `/admin/exams/${examId}/subjects/${subjectId}`, null, token),

  // Previous-year paper ingestion (Super Admin -- see
  // app/routers/paper_ingestion.py). register -> fetch -> parse turns a
  // public PDF URL into draft Questions grouped under an
  // AIQuestionBatch(source="paper_ocr"); the paperQuestions/
  // updatePaperQuestion/approve/reject group below is the dedicated
  // review surface for those draft questions (Platform → Papers).
  // Automatic Official Import -- Exam + Year only, resolver does the
  // rest server-side (see app/services/exam_sources/ +
  // app/services/auto_import.py + POST/GET /admin/papers/auto-import*
  // in app/routers/paper_ingestion.py). listAutoImportSources tells the
  // frontend which exams currently have a resolver, so the "Start
  // Automatic Import" panel only offers those; every other exam still
  // uses the manual "Register Paper" flow below unchanged.
  listAutoImportSources: (token) => req('GET', '/admin/papers/auto-import/sources', null, token),
  startAutoImport: (token, examId, year) => req('POST', '/admin/papers/auto-import', { exam_id: examId, year }, token),

  adminListPapers: (token, examId) => req('GET', `/admin/papers${examId ? `?exam_id=${examId}` : ''}`, null, token),
  adminGetPaper: (token, id) => req('GET', `/admin/papers/${id}`, null, token),
  registerPaper: (token, data) => req('POST', '/admin/papers', data, token),
  fetchPaper: (token, id) => req('POST', `/admin/papers/${id}/fetch`, null, token),
  parsePaper: (token, id, data) => req('POST', `/admin/papers/${id}/parse`, data || null, token),
  deletePaper: (token, id, force = false) => req('DELETE', `/admin/papers/${id}${force ? '?force=true' : ''}`, null, token),
  // Bulk-discards this paper's still-"draft" questions so a re-parse
  // (typically with force_page_images: true after a bad extraction) isn't
  // blocked by an old draft matching as a duplicate -- see DELETE
  // /admin/papers/{id}/questions/drafts in app/routers/paper_ingestion.py.
  // Never touches already-approved questions. Distinct from deletePaper
  // above, which only ever works on a paper with ZERO questions yet --
  // this is the one to use once a bad batch already exists.
  discardPaperDrafts: (token, id) => req('DELETE', `/admin/papers/${id}/questions/drafts`, null, token),
  applyPaperAnswerKey: (token, paperId, entries) => req('POST', `/admin/papers/${paperId}/answer-key`, { entries }, token),
  paperQuestions: (token, paperId) => req('GET', `/admin/papers/${paperId}/questions`, null, token),
  updatePaperQuestion: (token, paperId, questionId, data) => req('PUT', `/admin/papers/${paperId}/questions/${questionId}`, data, token),
  approvePaperQuestion: (token, paperId, questionId) => req('POST', `/admin/papers/${paperId}/questions/${questionId}/approve`, null, token),
  rejectPaperQuestion: (token, paperId, questionId) => req('POST', `/admin/papers/${paperId}/questions/${questionId}/reject`, null, token),

  // Super Admin -- platform-wide Organization lifecycle + self-registered
  // (org-less) student accounts. See app/routers/superadmin.py.
  superAdminOrganizations: (token) => req('GET', '/superadmin/organizations', null, token),
  createOrganization: (token, data) => req('POST', '/superadmin/organizations', data, token),
  setOrganizationStatus: (token, orgId, status) => req('PUT', `/superadmin/organizations/${orgId}/status`, { status }, token),
  superAdminPublicStudents: (token) => req('GET', '/superadmin/students', null, token),
  setPublicStudentActive: (token, userId, isActive) => req('PUT', `/superadmin/students/${userId}/active`, { is_active: isActive }, token),

  // Public link (no auth)
  publicQuiz: (slug) => req('GET', `/public/quizzes/${slug}`),
  publicStart: (slug, data) => req('POST', `/public/quizzes/${slug}/start`, data),
  // Guest face enrollment -- mirrors enrollFace above, just against the
  // public quiz slug + email instead of a user JWT (see POST
  // /public/quizzes/{slug}/face/enroll in app/routers/public.py). Called
  // from the QuizPermissions gate step, before any attempt/attempt-token
  // exists -- only reached when quiz.proctoring.face_identity is on.
  publicEnrollFace: async (slug, email, blob) => {
    const form = new FormData()
    form.append('file', new File([blob], 'enroll.jpg', { type: blob.type || 'image/jpeg' }))
    const res = await fetch(BASE + `/public/quizzes/${slug}/face/enroll?${new URLSearchParams({ email })}`, {
      method: 'POST',
      body: form,
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Face enrollment failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Face enrollment failed')
    }
    return res.json()
  },
  publicSubmit: (attemptToken, attemptId, answers, questionTimes = {}) => req('POST', `/public/attempts/${attemptId}/submit`, { answers, question_times: questionTimes }, attemptToken),
  publicResult: (attemptToken, attemptId) => req('GET', `/public/attempts/${attemptId}/result`, null, attemptToken),
  publicRecordEvent: (attemptToken, attemptId, data) => req('POST', `/public/attempts/${attemptId}/events`, data, attemptToken),

  // Guest proctoring session (mirrors startProctoringSession /
  // recordProctoringEvent / analyzeProctoringFrame / endProctoringSession /
  // proctoringRisk above, just scoped by the guest's attempt token instead
  // of a user JWT -- see the /public/attempts/{id}/proctoring/* routes in
  // app/routers/public.py). Camera-based frame signals -- including
  // face_identity once the guest has enrolled via publicEnrollFace above
  // -- now run for guests too when the quiz's proctoring config enables
  // them.
  publicStartProctoring: (attemptToken, attemptId) => req('POST', `/public/attempts/${attemptId}/proctoring/start`, { consent: true }, attemptToken),
  publicRecordProctoringEvent: (attemptToken, attemptId, data) => req('POST', `/public/attempts/${attemptId}/proctoring/events`, data, attemptToken),
  // Mirrors analyzeProctoringFrame above -- same multipart/JPEG-frame
  // contract, just against the guest attempt-token route (only ever
  // called when quiz.proctoring.camera is on -- see PublicTakeQuiz.jsx).
  publicAnalyzeProctoringFrame: async (attemptToken, attemptId, blob) => {
    const form = new FormData()
    form.append('file', blob, 'proctoring-frame.jpg')
    const res = await fetch(BASE + `/public/attempts/${attemptId}/proctoring/frames`, { method: 'POST', headers: { Authorization: `Bearer ${attemptToken}` }, body: form })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Frame analysis failed' }))
      const error = new Error(typeof err.detail === 'string' ? err.detail : 'Frame analysis failed')
      error.status = res.status
      throw error
    }
    return res.json()
  },
  publicEndProctoring: (attemptToken, attemptId) => req('POST', `/public/attempts/${attemptId}/proctoring/end`, {}, attemptToken),
  publicProctoringRisk: (attemptToken, attemptId) => req('GET', `/public/attempts/${attemptId}/proctoring/risk`, null, attemptToken),

  // Group invite -- no-login view + self-register-and-join (see
  // app/routers/public.py). Distinct from the authenticated groupInvite/
  // joinGroupInvite calls above, which stay for someone already logged in.
  publicGroupInvite: (inviteToken) => req('GET', `/public/groups/invite/${inviteToken}`),
  publicRegisterAndJoinGroup: (inviteToken, data) => req('POST', `/public/groups/invite/${inviteToken}/register`, data),

}
