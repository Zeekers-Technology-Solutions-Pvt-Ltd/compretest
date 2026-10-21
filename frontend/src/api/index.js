let BASE = import.meta.env.VITE_API_URL || ''

// Guard against mixed-content blocking: if this page is loaded over https
// but VITE_API_URL resolved to http:// (a stale build that predates a
// build-time env var fix, or a misconfigured deploy), every fetch() call
// below would otherwise be silently blocked by the browser with a "Mixed
// Content" console error and no visible network request. Upgrading the
// scheme to match the page's own protocol is safe here since the backend
// is always expected to be reachable over https in any deployment that
// itself uses https. See the identical guard + rationale in ./client.js.
if (
  typeof window !== 'undefined' &&
  window.location.protocol === 'https:' &&
  BASE.startsWith('http://')
) {
  console.warn(
    `VITE_API_URL was set to "${BASE}" (http) but this page is served over https -- ` +
    `upgrading to https to avoid a mixed-content block. Rebuild the frontend with the correct VITE_API_URL.`
  )
  BASE = 'https://' + BASE.slice('http://'.length)
}

async function req(method, path, body, token) {
  const headers = { 'Content-Type': 'application/json' }
  if (token) headers['Authorization'] = `Bearer ${token}`
  const res = await fetch(BASE + path, {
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
    const message = typeof err.detail === 'string' ? err.detail : (err.detail?.message || 'Request failed')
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
  login: async (username, password) => {
    const form = new URLSearchParams({ username, password })
    const res = await fetch(BASE + '/auth/login', { method: 'POST', body: form })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Login failed' }))
      throw new Error(err.detail || 'Login failed')
    }
    return res.json()
  },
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
  adminUsers: (token) => req('GET', '/admin/users', null, token),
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
  // mpcashews question-bank import (app/routers/question_import.py) --
  // pulls every question from one mpcashews test into this org's
  // Question Bank (no quiz_id set, same landing spot as a CSV/AI import).
  importMpcashewsTest: (token, data) => req('POST', '/admin/question-bank/import/mpcashews', data, token),
  linkQuestionToQuiz: (token, quizId, questionId) => req('POST', `/admin/quizzes/${quizId}/questions/${questionId}/link`, null, token),
  unlinkQuestionFromQuiz: (token, quizId, questionId) => req('DELETE', `/admin/quizzes/${quizId}/questions/${questionId}/link`, null, token),
  reorderQuestions: (token, quizId, questionIds) => req('PUT', `/admin/quizzes/${quizId}/questions/reorder`, { question_ids: questionIds }, token),
  uploadQuestionImage: (token, questionId, file) => upload(token, `/admin/questions/${questionId}/image`, file),
  removeQuestionImage: (token, questionId) => req('DELETE', `/admin/questions/${questionId}/image`, null, token),
  uploadOptionImage: (token, questionId, optionIndex, file) => upload(token, `/admin/questions/${questionId}/options/${optionIndex}/image`, file),
  removeOptionImage: (token, questionId, optionIndex) => req('DELETE', `/admin/questions/${questionId}/options/${optionIndex}/image`, null, token),
  quizAttempts: (token, quizId) => req('GET', `/admin/quizzes/${quizId}/attempts`, null, token),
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
  // Exam taxonomy (Super Admin only -- see get_super_admin_user in
  // app/core/security.py and the "Exam taxonomy" section of app/routers/
  // admin.py). Platform-wide, not org-scoped -- backs both the public
  // /exams catalog AND the "select exam" field on the previous-year Paper
  // Ingestion feature (app/routers/paper_ingestion.py's ExamPaperSource.
  // exam_id) -- powers AdminExams.jsx.
  adminListExams: (token, category) => req('GET', `/admin/exams${category ? `?category=${category}` : ''}`, null, token),
  adminGetExam: (token, id) => req('GET', `/admin/exams/${id}`, null, token),
  createExam: (token, data) => req('POST', '/admin/exams', data, token),
  updateExam: (token, id, data) => req('PUT', `/admin/exams/${id}`, data, token),
  deleteExam: (token, id) => req('DELETE', `/admin/exams/${id}`, null, token),
  addExamSubject: (token, examId, data) => req('POST', `/admin/exams/${examId}/subjects`, data, token),
  updateExamSubject: (token, examId, subjectId, data) => req('PUT', `/admin/exams/${examId}/subjects/${subjectId}`, data, token),
  deleteExamSubject: (token, examId, subjectId) => req('DELETE', `/admin/exams/${examId}/subjects/${subjectId}`, null, token),
  // Previous-Year Paper Ingestion (Super Admin only -- see
  // get_super_admin_user in app/core/security.py) -- see
  // app/routers/paper_ingestion.py for the full flow: register -> fetch
  // -> parse -> review (approve/reject) each draft Question, with an
  // optional answer-key apply/auto-extract step. Powers AdminPapers.jsx.
  listAutoImportSources: (token) => req('GET', '/admin/papers/auto-import/sources', null, token),
  startAutoImport: (token, data) => req('POST', '/admin/papers/auto-import', data, token),
  startAutoImportBulk: (token, data) => req('POST', '/admin/papers/auto-import/bulk', data, token),
  registerPaper: (token, data) => req('POST', '/admin/papers', data, token),
  listPapers: (token, examId) => req('GET', `/admin/papers${examId ? `?exam_id=${examId}` : ''}`, null, token),
  getPaper: (token, id) => req('GET', `/admin/papers/${id}`, null, token),
  fetchPaper: (token, id) => req('POST', `/admin/papers/${id}/fetch`, null, token),
  parsePaper: (token, id, data) => req('POST', `/admin/papers/${id}/parse`, data, token),
  discardPaperDrafts: (token, id) => req('DELETE', `/admin/papers/${id}/questions/drafts`, null, token),
  deletePaper: (token, id, force) => req('DELETE', `/admin/papers/${id}${force ? '?force=true' : ''}`, null, token),
  applyPaperAnswerKey: (token, id, entries) => req('POST', `/admin/papers/${id}/answer-key`, { entries }, token),
  autoExtractPaperAnswerKey: (token, id, data) => req('POST', `/admin/papers/${id}/answer-key/auto-extract`, data || null, token),
  listPaperQuestions: (token, id) => req('GET', `/admin/papers/${id}/questions`, null, token),
  updatePaperQuestion: (token, paperId, questionId, data) => req('PUT', `/admin/papers/${paperId}/questions/${questionId}`, data, token),
  approvePaperQuestion: (token, paperId, questionId) => req('POST', `/admin/papers/${paperId}/questions/${questionId}/approve`, null, token),
  rejectPaperQuestion: (token, paperId, questionId) => req('POST', `/admin/papers/${paperId}/questions/${questionId}/reject`, null, token),
  // Exam Paper Builder (any admin-side user) -- see app/routers/
  // paper_templates.py. Upload a model paper -> AI works out its
  // structure -> generate a new paper section by section (NDJSON stream)
  // -> export as PDF/Word. generate accepts course_id (Course Management)
  // and k_levels (K1-K5) so the paper's CO sheet / K-level column are
  // filled from real data. Powers AdminPaperBuilder.jsx.
  listPaperTemplates: (token, examId) => req('GET', `/admin/paper-templates${examId ? `?exam_id=${examId}` : ''}`, null, token),
  getPaperTemplate: (token, id) => req('GET', `/admin/paper-templates/${id}`, null, token),
  uploadPaperTemplate: async (token, examId, name, file) => {
    const form = new FormData()
    form.append('exam_id', String(examId))
    if (name && name.trim()) form.append('name', name.trim())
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
  reanalyzePaperTemplate: (token, id) => req('POST', `/admin/paper-templates/${id}/reanalyze`, null, token),
  deletePaperTemplate: (token, id) => req('DELETE', `/admin/paper-templates/${id}`, null, token),
  // Streaming -- same NDJSON reader shape as generateAiQuestionsStream.
  // Events (see generate_paper in app/routers/paper_templates.py):
  //   start | section_start | question | skipped | section_done | error | done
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
      try { onEvent(JSON.parse(trimmed)) } catch { /* ignore a malformed/partial line */ }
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
  updatePaperDetails: (token, batchId, data) => req('PATCH', `/admin/ai/batches/${batchId}/paper-details`, data, token),
  exportPaperBatch: async (token, batchId, format, answers) => {
    const res = await fetch(BASE + `/admin/ai/batches/${batchId}/export?${new URLSearchParams({ format, answers: answers ? 'true' : 'false' })}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    if (!res.ok) {
      const err = await res.json().catch(() => ({ detail: 'Export failed' }))
      throw new Error(typeof err.detail === 'string' ? err.detail : 'Export failed')
    }
    return res.blob()
  },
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
  startQuiz: (token, id) => req('POST', `/user/quizzes/${id}/start`, {}, token),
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
  myGroups: (token) => req('GET', '/user/groups', null, token),
  groupInvite: (token, inviteToken) => req('GET', `/user/groups/invite/${inviteToken}`, null, token),
  joinGroupInvite: (token, inviteToken) => req('POST', '/user/groups/invite/join', { invite_token: inviteToken }, token),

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
