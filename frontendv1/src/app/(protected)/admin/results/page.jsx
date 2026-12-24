'use client'

import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import * as XLSX from 'xlsx'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Spinner, Select, Modal } from '../../../../components/Shared'
import { appConfirm } from '../../../../components/AppDialog'
import QuestionText from '../../../../components/QuestionText'
import { AnswerReview } from '../../../../components/QuestionAnswer'
import TourButton from '../../../../components/tutorial/TourButton'
import { resultsTutorialSteps } from '../../../../components/tutorial/resultsTutorialSteps'

// Points are accumulated on the backend from per-question float math
// (partial credit, negative marking), which routinely produces binary
// floating-point artifacts like 1.8685999999999998 for what is really
// "1.87" -- rendering that raw overflows/wraps the Score table cell.
// Round to 2dp and let JS's own number formatting drop trailing zeros
// (1.8686 -> 1.87, 2 -> 2, 1.5 -> 1.5).
const fmtPoints = (n) => (n == null ? n : Math.round(n * 100) / 100)

const STATUS_LABEL = {
  correct: '✓ Correct',
  partial: '◐ Partial',
  wrong: '✗ Wrong',
  skipped: '— Skipped',
  pending: '⏳ Pending review',
}
const STATUS_CLASS = {
  correct: 'text-accent-400',
  partial: 'text-amber-400',
  wrong: 'text-rose-400',
  skipped: 'text-white/40',
  pending: 'text-amber-400',
}

const DEFAULT_EMAIL_SUBJECT = 'Your result for {{quiz}}'
const DEFAULT_EMAIL_BODY = `Hi {{name}},

Here are your results for "{{quiz}}":

Score: {{score}}/{{max_points}} ({{percentage}}%)
Passing mark: {{passing_percentage}}%
Result: {{status}}

Thanks for taking the test.`

const SEVERITY_RANK = { low: 0, medium: 1, high: 2 }
const SEVERITY_BADGE = { high: 'badge-hard', medium: 'badge-medium', low: 'badge-blue' }

function groupByType(events) {
  const map = new Map()
  for (const ev of events) {
    if (!map.has(ev.event_type)) {
      map.set(ev.event_type, { type: ev.event_type, severity: ev.severity || 'low', items: [], totalOccurrences: 0, totalScore: 0 })
    }
    const group = map.get(ev.event_type)
    const occurrences = ev.occurrence_count || 1
    group.items.push(ev)
    group.totalOccurrences += occurrences
    group.totalScore += (ev.risk_weight || 0) * occurrences
    if (SEVERITY_RANK[ev.severity] > SEVERITY_RANK[group.severity]) {
      group.severity = ev.severity
    }
  }
  return Array.from(map.values()).sort((a, b) => b.totalScore - a.totalScore || b.totalOccurrences - a.totalOccurrences)
}

function EventTypeGroup({ group, renderItem, showSeverity }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="rounded-2xl border border-[var(--border2)] bg-[var(--card)] overflow-hidden shadow-sm">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="w-full flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm text-left transition-colors hover:bg-[var(--bg3)]"
      >
        <span className="capitalize font-semibold heading-text">{group.type.replaceAll('_', ' ')}</span>
        <span className="flex items-center gap-2.5 meta-text text-xs">
          {showSeverity && <span className={`badge ${SEVERITY_BADGE[group.severity] || 'badge-gray'}`}>{group.severity}</span>}
          {group.totalScore > 0 && <span className="font-mono font-semibold text-[var(--text2)]">{Math.round(group.totalScore)} pts</span>}
          <span>{group.totalOccurrences} occurrence{group.totalOccurrences === 1 ? '' : 's'}</span>
          <span className="font-medium text-[var(--accent)]">{open ? '▲ hide times' : '▼ show times'}</span>
        </span>
      </button>
      {open && (
        <div className="border-t border-[var(--border)] px-4 py-3 grid gap-2.5 bg-[var(--bg3)]/50">
          {group.items
            .slice()
            .sort((a, b) => new Date(a.started_at || a.created_at) - new Date(b.started_at || b.created_at))
            .map(renderItem)}
        </div>
      )}
    </div>
  )
}

function EvidenceGallery({ token, evidence }) {
  const [urls, setUrls] = useState({})
  const [loadingIds, setLoadingIds] = useState(() => new Set())
  const [lightbox, setLightbox] = useState(null)

  const loadImage = async (item) => {
    if (urls[item.id] || loadingIds.has(item.id)) return
    setLoadingIds(prev => new Set(prev).add(item.id))
    try {
      const url = await api.fetchEvidenceImage(token, item.image_url)
      setUrls(prev => ({ ...prev, [item.id]: url }))
    } catch {
      // Leave it unset -- the thumbnail shows a "couldn't load" placeholder.
    } finally {
      setLoadingIds(prev => {
        const next = new Set(prev)
        next.delete(item.id)
        return next
      })
    }
  }

  // Load thumbnails as they scroll into view isn't worth the complexity
  // here (evidence lists are short -- one frame per confirmed event) --
  // just kick off every fetch once, in parallel.
  useEffect(() => {
    evidence.forEach(loadImage)
    return () => {
      // Revoke object URLs on unmount/refresh so we don't leak memory
      // across attempt detail views.
      Object.values(urls).forEach(URL.revokeObjectURL)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [evidence])

  if (evidence.length === 0) return null

  return (
    <div className="mt-4">
      <div className="text-xs uppercase tracking-wide text-white/40 mb-2">Captured evidence ({evidence.length})</div>
      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
        {evidence.map(item => (
          <button
            key={item.id}
            type="button"
            onClick={() => urls[item.id] && setLightbox(item)}
            className="relative aspect-video rounded-lg overflow-hidden border border-white/10 bg-black/20 flex items-center justify-center"
          >
            {urls[item.id] ? (
              <img src={urls[item.id]} alt={item.event_type || 'Evidence frame'} className="w-full h-full object-cover" />
            ) : loadingIds.has(item.id) ? (
              <Spinner sm />
            ) : (
              <span className="text-xs text-white/30">Unavailable</span>
            )}
            <span className="absolute bottom-0 inset-x-0 px-2 py-1 capitalize truncate font-semibold" style={{ color: '#fff', fontSize: '0.72rem', background: 'linear-gradient(to top, rgba(2,6,23,0.92), rgba(2,6,23,0.55) 70%, transparent)', textShadow: '0 1px 2px rgba(0,0,0,0.6)' }}>
              {(item.event_type || item.evidence_type).replaceAll('_', ' ')}
            </span>
          </button>
        ))}
      </div>
      {lightbox && typeof document !== 'undefined' && createPortal(
        <div
          className="fixed inset-0 z-[9999] bg-slate-950/70 backdrop-blur-md flex items-center justify-center p-4 sm:p-6"
          onClick={() => setLightbox(null)}
        >
          <div
            className="max-w-3xl w-full rounded-3xl border border-[var(--border2)] bg-[var(--bg2)] p-4 sm:p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-3 mb-3">
              <div className="text-base font-head font-bold heading-text capitalize">
                {(lightbox.event_type || lightbox.evidence_type).replaceAll('_', ' ')}
              </div>
              <button
                type="button"
                onClick={() => setLightbox(null)}
                className="btn btn-ghost btn-sm"
                aria-label="Close image preview"
              >
                ✕ Close
              </button>
            </div>
            <img src={urls[lightbox.id]} alt={lightbox.event_type} className="w-full max-h-[72vh] object-contain rounded-2xl border border-[var(--border)] bg-black/40" />
            <div className="mt-3 text-xs meta-text flex justify-between flex-wrap gap-2">
              <span>Captured webcam evidence</span>
              <span>{new Date(lightbox.captured_at).toLocaleString()}</span>
            </div>
          </div>
        </div>,
        document.body
      )}
    </div>
  )
}

const ATTEMPT_STATUS_LABEL = {
  grading_pending: ['Needs grading', 'is-warn'],
  ai_graded: ['AI graded, review', 'is-info'],
  graded: ['Graded', 'is-pass'],
  submitted: ['Graded (auto)', 'is-pass'],
  auto_submitted: ['Auto-submitted', 'is-warn'],
}
function StatusPill({ status }) {
  const [label, cls] = ATTEMPT_STATUS_LABEL[status] || [status, 'is-na']
  return <span className={`status-pill ${cls}`}>{label}</span>
}

/* Inline marks + feedback for one essay / coding answer. Saving always records a
   teacher decision; once every written answer is covered the student can see it. */
function WrittenGrader({ item, token, attemptId, onSaved, toast }) {
  const [points, setPoints] = useState(item.current_points ?? '')
  const [feedback, setFeedback] = useState(item.current_feedback || '')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    setPoints(item.current_points ?? '')
    setFeedback(item.current_feedback || '')
  }, [item.current_points, item.current_feedback, item.grade_source])
  const isAi = item.grade_source === 'ai'
  const isTeacher = item.grade_source === 'teacher'

  const suggest = async () => {
    setBusy(true)
    try {
      const res = await api.aiGradeAttempt(token, attemptId, 'strict')
      const s = (res.items || []).find(x => x.question_id === item.question_id)
      if (s) { setPoints(s.points); setFeedback(s.reasoning || '') } else toast('No AI suggestion for this answer', 'error')
    } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }
  const save = async () => {
    const value = Number(points)
    if (points === '' || Number.isNaN(value) || value < 0 || value > item.points) { toast(`Marks must be between 0 and ${item.points}`, 'error'); return }
    setBusy(true)
    try {
      await api.gradeAttempt(token, attemptId, [{ question_id: item.question_id, points: value, feedback: feedback.trim() || null }])
      toast('Marks saved', 'success')
      await onSaved()
    } catch (e) { toast(e.message, 'error') } finally { setBusy(false) }
  }

  return (
    <div className="written-grader">
      <div className="written-grader-head">
        <span className="written-grader-title">Marks for this answer</span>
        {isTeacher && <span className="status-pill is-pass">Reviewed by teacher</span>}
        {isAi && <span className="status-pill is-info">AI mark, needs review</span>}
        {!item.grade_source && <span className="status-pill is-warn">Not marked yet</span>}
      </div>
      {item.model_answer && (
        <details className="written-grader-key"><summary>Model answer / grading key</summary><pre>{item.model_answer}</pre></details>
      )}
      <div className="written-grader-row">
        <div className="input-group" style={{ maxWidth: 140 }}>
          <label className="input-label">Marks (max {item.points})</label>
          <input className="input" type="number" min="0" max={item.points} step="0.5" value={points} onChange={e => setPoints(e.target.value)} />
        </div>
        <div className="input-group" style={{ flex: 1, minWidth: 220 }}>
          <label className="input-label">Feedback to student</label>
          <input className="input" value={feedback} onChange={e => setFeedback(e.target.value)} placeholder="Optional" />
        </div>
      </div>
      <div className="flex gap-2 flex-wrap">
        <button className="btn btn-primary btn-sm" onClick={save} disabled={busy}>{isAi ? 'Approve and save' : 'Save marks'}</button>
        {!item.grade_source && <button className="btn btn-ghost btn-sm" onClick={suggest} disabled={busy}>Suggest with AI</button>}
      </div>
    </div>
  )
}

export default function AdminResults() {
  const { token } = useAuth()
  const toast = useToast()
  const [rows, setRows] = useState([])
  const [quizzes, setQuizzes] = useState([])
  const [loading, setLoading] = useState(true)
  const [detail, setDetail] = useState(null)
  const [grading, setGrading] = useState({})
  const [activity, setActivity] = useState([])
  const [activityLoading, setActivityLoading] = useState(false)
  const [integrity, setIntegrity] = useState(null)
  const [integrityEvents, setIntegrityEvents] = useState([])
  const [evidence, setEvidence] = useState([])
  const [q, setQ] = useState({ search: '', status: '', quiz_id: '', passed: '', sort_by: 'date', sort_order: 'desc', page: 1, limit: 20 })
  const [selected, setSelected] = useState(() => new Set())
  const [emailModalOpen, setEmailModalOpen] = useState(false)
  const [emailForm, setEmailForm] = useState({ subject: DEFAULT_EMAIL_SUBJECT, body: DEFAULT_EMAIL_BODY })
  const [sending, setSending] = useState(false)
  const [creatingAccounts, setCreatingAccounts] = useState(false)

  const allSelected = rows.length > 0 && rows.every(r => selected.has(r.id))
  const toggleRow = (id) => {
    setSelected(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }
  const toggleAll = () => {
    setSelected(prev => {
      if (rows.every(r => prev.has(r.id))) return new Set()
      const next = new Set(prev)
      rows.forEach(r => next.add(r.id))
      return next
    })
  }

  const removeResults = async (ids) => {
    if (!ids.length) { toast('Select at least one result first', 'error'); return }
    const ok = await appConfirm(
      `Delete ${ids.length === 1 ? 'this result' : `${ids.length} results`}? ` +
      'It will also disappear from the student\'s own Results page, together with its answers and proctoring record. This cannot be undone.'
    )
    if (!ok) return
    try {
      const res = ids.length === 1 ? await api.adminDeleteAttempt(token, ids[0]) : await api.adminBulkDeleteAttempts(token, ids)
      toast(`${res.deleted} result${res.deleted === 1 ? '' : 's'} deleted`, 'success')
      setSelected(new Set())
      await load()
    } catch (e) {
      toast(e.message || 'Could not delete', 'error')
    }
  }

  const openEmailModal = () => {
    if (selected.size === 0) {
      toast('Select at least one result first', 'error')
      return
    }
    setEmailForm({ subject: DEFAULT_EMAIL_SUBJECT, body: DEFAULT_EMAIL_BODY })
    setEmailModalOpen(true)
  }

  const sendEmails = async () => {
    if (!emailForm.subject.trim() || !emailForm.body.trim()) {
      toast('Subject and body are required', 'error')
      return
    }
    setSending(true)
    try {
      const res = await api.sendResultEmail(token, {
        attempt_ids: Array.from(selected),
        subject: emailForm.subject,
        body: emailForm.body,
      })
      const sentCount = res.results.filter(r => r.sent).length
      const failed = res.results.filter(r => !r.sent)
      if (failed.length === 0) {
        toast(`Sent to ${sentCount} recipient${sentCount === 1 ? '' : 's'}`, 'success')
      } else {
        toast(`Sent ${sentCount}, ${failed.length} failed (${failed[0].error})`, sentCount ? 'info' : 'error')
      }
      setEmailModalOpen(false)
      setSelected(new Set())
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setSending(false)
    }
  }

  const createAccounts = async () => {
    if (selected.size === 0) {
      toast('Select at least one result first', 'error')
      return
    }
    const guestIds = rows.filter(r => selected.has(r.id) && !r.user).map(r => r.id)
    if (guestIds.length === 0) {
      toast('None of the selected results are guest submissions', 'error')
      return
    }
    setCreatingAccounts(true)
    try {
      const res = await api.createGuestAccounts(token, guestIds)
      const created = res.results.filter(r => r.created).length
      const linked = res.results.filter(r => r.linked && !r.created).length
      const failed = res.results.filter(r => r.error && !r.linked)
      const parts = []
      if (created) parts.push(`${created} account${created === 1 ? '' : 's'} created`)
      if (linked) parts.push(`${linked} linked to existing account${linked === 1 ? '' : 's'}`)
      if (failed.length) parts.push(`${failed.length} failed`)
      toast(parts.join(', ') || 'No accounts created', failed.length && !created && !linked ? 'error' : 'success')
      await load()
      setSelected(new Set())
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setCreatingAccounts(false)
    }
  }

  // Quiz list for the filter dropdown — loaded once, independent of the
  // attempts query itself.
  useEffect(() => {
    api.adminQuizzes(token).then(setQuizzes).catch(() => setQuizzes([]))
  }, [])

  const load = async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams()
      params.set('limit', q.limit)
      params.set('offset', (q.page - 1) * q.limit)
      if (q.search) params.set('search', q.search)
      if (q.status) params.set('status', q.status)
      if (q.quiz_id) params.set('quiz_id', q.quiz_id)
      if (q.passed) params.set('passed', q.passed)
      params.set('sort_by', q.sort_by)
      params.set('sort_order', q.sort_order)
      setRows(await api.adminAttempts(token, `?${params.toString()}`))
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setLoading(false)
    }
  }
  // status/quiz/sort/page changes should reload immediately; search is
  // debounced so we don't fire a request on every keystroke.
  useEffect(() => { load() }, [q.page, q.limit, q.sort_by, q.sort_order, q.quiz_id, q.status, q.passed])
  useEffect(() => {
    const timer = setTimeout(() => load(), 400)
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.search])

  useEffect(() => {
    const onPopState = () => {
      setDetail(null)
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  // After saving marks: refresh the open result in place (no reset, no new history entry),
  // so the page stays exactly where the teacher is working.
  const refreshDetail = async (id) => {
    const [fresh, g] = await Promise.all([api.adminAttemptResult(token, id), api.gradableAnswers(token, id)])
    setDetail(fresh)
    setGrading(Object.fromEntries((g.items || []).map(i => [i.question_id, i])))
    load()
  }

  const openDetail = async (id) => {
    setDetail(null)
    setActivity([])
    setIntegrity(null)
    setIntegrityEvents([])
    setEvidence([])
    try {
      window.history.pushState({ resultDetail: id }, '')
      setDetail(await api.adminAttemptResult(token, id))
      api.gradableAnswers(token, id).then(g => setGrading(Object.fromEntries((g.items || []).map(i => [i.question_id, i])))).catch(() => setGrading({}))
      setActivityLoading(true)
      const [attemptActivity, integrityResult, integrityEventResult, evidenceResult] = await Promise.all([
        api.adminAttemptActivity(token, id),
        api.adminAttemptIntegrity(token, id).catch(() => null),
        api.adminAttemptIntegrityEvents(token, id).catch(() => []),
        api.adminAttemptEvidence(token, id).catch(() => []),
      ])
      setActivity(attemptActivity)
      setIntegrity(integrityResult)
      setIntegrityEvents(integrityEventResult)
      setEvidence(evidenceResult)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setActivityLoading(false)
    }
  }

  const exportCsv = async () => {
    try {
      const params = new URLSearchParams()
      if (q.search) params.set('search', q.search)
      if (q.status) params.set('status', q.status)
      if (q.quiz_id) params.set('quiz_id', q.quiz_id)
      if (q.passed) params.set('passed', q.passed)
      params.set('sort_by', q.sort_by)
      params.set('sort_order', q.sort_order)
      const blob = await api.exportAttempts(token, `?${params.toString()}`)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'results-export.csv'
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  // Excel export runs against the same filters/sort as the on-screen table,
  // but re-fetches with a high limit instead of reusing `rows` -- `rows` is
  // just the current page (q.limit, default 20), and "export" should mean
  // every matching result, not just what's visible. There's no backend
  // .xlsx endpoint (only /admin/attempts/export, which is CSV), so this
  // builds the workbook client-side with the `xlsx` package.
  const [exportingExcel, setExportingExcel] = useState(false)
  const exportExcel = async () => {
    setExportingExcel(true)
    try {
      const params = new URLSearchParams()
      if (q.search) params.set('search', q.search)
      if (q.status) params.set('status', q.status)
      if (q.quiz_id) params.set('quiz_id', q.quiz_id)
      if (q.passed) params.set('passed', q.passed)
      params.set('sort_by', q.sort_by)
      params.set('sort_order', q.sort_order)
      params.set('limit', '100000')
      params.set('offset', '0')
      const allRows = await api.adminAttempts(token, `?${params.toString()}`)
      const sheetData = allRows.map(r => ({
        Student: r.user?.username || r.guest_name || '—',
        Test: r.quiz_title || '—',
        Attempt: r.attempt_number,
        Score: fmtPoints(r.obtained_points) ?? r.score,
        'Max Points': fmtPoints(r.max_points) ?? fmtPoints(r.total_points) ?? r.total,
        Percentage: Math.round(r.percentage || 0),
        'Pass/Fail': r.passed == null ? '—' : r.passed ? 'Pass' : 'Fail',
        'Duration (min)': Math.round((r.time_spent_seconds || 0) / 60),
        Started: r.started_at ? new Date(r.started_at).toLocaleString() : '—',
        Submitted: r.submitted_at ? new Date(r.submitted_at).toLocaleString() : '—',
        Status: r.status,
      }))
      const worksheet = XLSX.utils.json_to_sheet(sheetData)
      const workbook = XLSX.utils.book_new()
      XLSX.utils.book_append_sheet(workbook, worksheet, 'Results')
      XLSX.writeFile(workbook, 'results-export.xlsx')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setExportingExcel(false)
    }
  }

  // Column headers double as sort controls -- clicking one sets it as the
  // active sort column (starting descending), or flips direction if it's
  // already the active column. Keeps the header UI in sync with the same
  // q.sort_by/q.sort_order state the dropdown + "Sort asc/desc" button use.
  const SORTABLE_COLUMNS = { Student: 'name', Score: 'score', '%': 'percentage', Duration: 'duration', Submitted: 'date', Status: 'status' }
  const toggleSort = (column) => {
    const key = SORTABLE_COLUMNS[column]
    if (!key) return
    setQ(prev => ({
      ...prev,
      sort_by: key,
      sort_order: prev.sort_by === key ? (prev.sort_order === 'asc' ? 'desc' : 'asc') : 'desc',
    }))
  }
  const sortIndicator = (column) => {
    const key = SORTABLE_COLUMNS[column]
    if (!key || q.sort_by !== key) return null
    return q.sort_order === 'asc' ? ' ▲' : ' ▼'
  }

  if (detail) {
    return (
      <div className="page-wrap">
        {/* Sticky so it stays reachable while scrolling through a long
            question list. Offset below the fixed mobile header (h-14) on
            small screens, just below the page's own top padding on desktop. */}

        <div className="card">
          <h2 className="font-head text-xl font-bold mb-2">{detail.quiz_title}</h2>
          {/* AttemptResult (see app/routers/admin.py:admin_attempt_result)
              has no `student` field -- that was always undefined here,
              which is why this permanently showed "Unknown student".
              The actual name/username lives on `detail.user`, falling
              back to the guest name for public-link attempts. */}
          <div className="text-sm text-white/50 mb-6">
            {detail.user?.name || detail.user?.username || detail.guest_name || 'Unknown student'}
            {(detail.user?.email || detail.guest_email) && (
              <span className="text-white/40"> · {detail.user?.email || detail.guest_email}</span>
            )}
            {' · '}<StatusPill status={detail.status} />
          </div>
          <div className="grid gap-4">
            {(detail.questions || []).length === 0 ? (
              <div className="glass-panel p-4 text-sm text-white/45">
                This attempt has no questions recorded. The quiz's question bank/pool was likely empty when it was taken.
              </div>
            ) : detail.questions.map((question, idx) => {
              const seconds = detail.question_times?.[String(question.id)]
              const status = detail.answer_status?.[String(question.id)]
              return (
                <div key={question.id} className="surface p-4">
                  <div className="mb-2 flex justify-between items-center text-xs text-white/40">
                    <span>Q{idx + 1} · {question.question_type}</span>
                    <div className="flex items-center gap-3">
                      {seconds != null && <span>⏱ {Math.round(seconds)}s</span>}
                      {status && <span className={`text-xs font-bold ${STATUS_CLASS[status]}`}>{STATUS_LABEL[status]}</span>}
                    </div>
                  </div>
                  <QuestionText text={question.text} />
                  {/* Previously ran the looked-up answer through
                      JSON.parse(JSON.stringify(...)) as a deep-clone --
                      unnecessary here (AnswerReview never mutates its
                      `given` prop) and it crashed outright whenever a
                      question was skipped: JSON.stringify(undefined) is
                      the literal value undefined, and JSON.parse coerces
                      that to the string "undefined", which isn't valid
                      JSON. Passing the looked-up value straight through
                      is both simpler and safe for a skipped/undefined
                      answer. */}
                  <div className="mt-3"><AnswerReview q={question} given={detail.answers?.[question.id] ?? detail.answers?.[String(question.id)]} /></div>
                  {['essay', 'coding'].includes(question.question_type) && grading[question.id] && (detail.answers?.[question.id] ?? detail.answers?.[String(question.id)]) && (
                    <WrittenGrader item={grading[question.id]} token={token} attemptId={detail.id} toast={toast} onSaved={() => refreshDetail(detail.id)} />
                  )}
                </div>
              )
            })}
          </div>
          <div className="mt-8">
            <h3 className="font-head text-lg font-semibold mb-3">Integrity review</h3>
            {!integrity ? (
              <div className="surface p-4 text-sm meta-text">No consent-based integrity session was recorded for this attempt.</div>
            ) : (
              <div className="surface p-5">
                <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[var(--border)]">
                  <div>
                    <div className="font-head font-bold text-base heading-text">Risk signal: <span className="capitalize">{integrity.risk_level}</span></div>
                    <div className="text-xs meta-text mt-1">Score {Math.round(integrity.current_risk_score)}/100 · review signal only, not a cheating decision.</div>
                  </div>
                  <span className={`badge ${integrity.risk_level === 'high' ? 'badge-hard' : integrity.risk_level === 'medium' ? 'badge-medium' : integrity.risk_level === 'low' ? 'badge-blue' : 'badge-gray'}`}>{integrity.risk_level}</span>
                </div>
                {integrityEvents.length > 0 && <div className="mt-4 grid gap-2">
                  {groupByType(integrityEvents).map(group => (
                    <EventTypeGroup
                      key={group.type}
                      group={group}
                      showSeverity
                      renderItem={(event) => (
                        <div key={event.id} className="flex flex-wrap justify-between gap-2 text-xs text-white/50">
                          <span>
                            {new Date(event.started_at).toLocaleTimeString()}
                            {event.ended_at ? ` – ${new Date(event.ended_at).toLocaleTimeString()}` : ''}
                          </span>
                          <span>{event.occurrence_count} occurrence{event.occurrence_count === 1 ? '' : 's'}{event.duration_seconds ? ` · ${Math.round(event.duration_seconds)}s` : ''}{event.risk_weight ? ` · ${Math.round(event.risk_weight * event.occurrence_count)} pts` : ''}</span>
                        </div>
                      )}
                    />
                  ))}
                </div>}
                <EvidenceGallery token={token} evidence={evidence} />
              </div>
            )}
          </div>
          <div className="mt-8">
            <h3 className="font-head text-lg font-semibold mb-3">Activity timeline</h3>
            {activityLoading ? (
              <Loading />
            ) : activity.length === 0 ? (
              <div className="text-sm text-white/40">No activity recorded.</div>
            ) : (
              <div className="grid gap-2">
                {groupByType(activity).map(group => (
                  <EventTypeGroup
                    key={group.type}
                    group={group}
                    renderItem={(ev) => (
                      <div key={ev.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--border)] bg-[var(--card)] px-3 py-2 text-xs">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono font-semibold heading-text">{new Date(ev.created_at).toLocaleTimeString()}</span>
                          {ev.metadata && Object.keys(ev.metadata).length > 0 && Object.entries(ev.metadata).map(([k, v]) => (
                            <span key={k} className="inline-flex items-center gap-1 rounded-md border border-[var(--border)] bg-[var(--bg3)] px-2 py-0.5 text-[11px] text-[var(--text2)]">
                              <span className="opacity-70 capitalize">{k.replace(/_/g, ' ')}:</span>
                              <span className="font-semibold heading-text">{typeof v === 'boolean' ? (v ? 'Yes' : 'No') : String(v)}</span>
                            </span>
                          ))}
                        </div>
                        {ev.risk_weight > 0 && <span className="font-mono font-semibold text-rose-400">+{Math.round(ev.risk_weight)} pts</span>}
                      </div>
                    )}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="page-wrap">
      <div className="page-header fade-up flex justify-between items-start gap-3">
        <div>
          <h1 className="page-title">Results</h1>
          <p className="page-sub">Search, sort, and review all submitted attempts</p>
        </div>
        <TourButton steps={resultsTutorialSteps} storageKey="cm_results_tour_seen_v1" />
      </div>
      <div className="card mb-4 space-y-3" data-tutorial-id="results-filters">
        <input className="input w-full" placeholder="Search student or test" value={q.search} onChange={e => setQ(prev => ({ ...prev, search: e.target.value, page: 1 }))} />
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <Select value={q.quiz_id} onChange={value => setQ(prev => ({ ...prev, quiz_id: value, page: 1 }))} className="w-full" placeholder="All quizzes" options={[{ value: '', label: 'All quizzes' }, ...quizzes.map(quiz => ({ value: String(quiz.id), label: quiz.title }))]} />
          <Select value={q.status} onChange={value => setQ(prev => ({ ...prev, status: value, page: 1 }))} className="w-full" options={[{ value: '', label: 'All status' }, { value: 'submitted', label: 'Submitted' }, { value: 'graded', label: 'Graded' }, { value: 'ai_graded', label: 'AI graded, review' }, { value: 'grading_pending', label: 'Needs grading' }]} />
          <Select value={q.passed} onChange={value => setQ(prev => ({ ...prev, passed: value, page: 1 }))} className="w-full" options={[{ value: '', label: 'Pass/Fail: All' }, { value: 'true', label: 'Pass' }, { value: 'false', label: 'Fail' }]} />
          <Select value={q.sort_by} onChange={value => setQ(prev => ({ ...prev, sort_by: value }))} className="w-full" options={['date', 'name', 'score', 'percentage', 'duration', 'status'].map(value => ({ value, label: value[0].toUpperCase() + value.slice(1) }))} />
        </div>
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <button className="btn btn-ghost" onClick={() => setQ(prev => ({ ...prev, sort_order: prev.sort_order === 'asc' ? 'desc' : 'asc' }))}>Sort {q.sort_order}</button>
        <button className="btn btn-ghost" onClick={exportCsv}>Export CSV</button>
        <button className="btn btn-ghost" onClick={exportExcel} disabled={exportingExcel}>{exportingExcel ? <Spinner sm /> : 'Export Excel'}</button>
        <button className="btn btn-ghost" onClick={openEmailModal}>Send Email{selected.size > 0 ? ` (${selected.size})` : ''}</button>
        <button className="btn btn-danger" onClick={() => removeResults([...selected])} disabled={selected.size === 0}>Delete{selected.size > 0 ? ` (${selected.size})` : ''}</button>
        <button className="btn btn-ghost" onClick={createAccounts} disabled={creatingAccounts}>{creatingAccounts ? <Spinner sm /> : `Create Accounts${selected.size > 0 ? ` (${selected.size})` : ''}`}</button>
        <button className="btn btn-primary" onClick={load}>{loading ? <Spinner sm /> : 'Refresh'}</button>
        </div>
      </div>
      {loading ? <Loading /> : <div className="card p-0 overflow-hidden" data-tutorial-id="results-table">
        <div className="table-wrap" style={{ scrollbarWidth: "thin" }}>
        <table className="w-full text-xs [&_th]:!px-2 [&_th]:!py-2.5 [&_td]:!px-2 [&_td]:!py-2.5 [&_th:first-child]:!pl-4 [&_td:first-child]:!pl-4 [&_th]:align-middle [&_td]:align-middle">
          <thead><tr>
            <th className="w-12 !pl-4 !pr-2 !text-center"><input type="checkbox" className="block mx-auto" checked={allSelected} onChange={toggleAll} /></th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('Student')}>Student{sortIndicator('Student')}</th>
            <th className="max-w-[140px]">Test</th>
            <th className="!text-center">Att.</th>
            <th className="!text-center cursor-pointer select-none" onClick={() => toggleSort('Score')}>Score{sortIndicator('Score')}</th>
            <th className="!text-center cursor-pointer select-none" onClick={() => toggleSort('%')}>%{sortIndicator('%')}</th>
            <th className="!text-center">Result</th>
            <th className="!text-center">Integrity</th>
            <th className="!text-center cursor-pointer select-none" onClick={() => toggleSort('Duration')}>Time{sortIndicator('Duration')}</th>
            <th>Started</th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('Submitted')}>Submitted{sortIndicator('Submitted')}</th>
            <th className="!text-center cursor-pointer select-none" onClick={() => toggleSort('Status')}>Status{sortIndicator('Status')}</th>
            <th className="!text-center">Action</th>
          </tr></thead>
          <tbody>{rows.map(r => (
            <tr key={r.id} className="cursor-pointer" onClick={() => openDetail(r.id)}>
              <td className="w-12 !pl-4 !pr-2 text-center" onClick={e => e.stopPropagation()}><input type="checkbox" className="block mx-auto" checked={selected.has(r.id)} onChange={() => toggleRow(r.id)} /></td>
              <td className="whitespace-nowrap font-medium">{r.user?.username || r.guest_name || '—'}{!r.user && (r.guest_name || r.guest_email) ? <span className="badge-gray ml-1.5">Guest</span> : null}</td>
              <td className="max-w-[140px] leading-snug">{r.quiz_title || '—'}</td>
              <td className="text-center whitespace-nowrap">{r.attempt_number}</td>
              <td className="text-center whitespace-nowrap">{fmtPoints(r.obtained_points) ?? r.score}/{fmtPoints(r.max_points) ?? fmtPoints(r.total_points) ?? r.total}</td>
              <td className="text-center whitespace-nowrap">{Math.round(r.percentage || 0)}%</td>
              <td className="text-center whitespace-nowrap"><span className={`result-pill ${r.passed == null ? 'is-na' : r.passed ? 'is-pass' : 'is-fail'}`}>{r.passed == null ? 'N/A' : r.passed ? 'Pass' : 'Fail'}</span></td>
              <td className="text-center whitespace-nowrap">{r.risk_level == null ? <span className="risk-pill risk-none">Not proctored</span> : <span className={`risk-pill risk-${r.risk_level}`} title={`Risk score ${Math.round(r.risk_score || 0)}`}>{r.risk_level === 'normal' ? 'Clean' : r.risk_level === 'high' ? 'Malpractice: high' : r.risk_level === 'medium' ? 'Suspicious: medium' : 'Low risk'}</span>}</td>
              <td className="text-center whitespace-nowrap">{Math.round((r.time_spent_seconds || 0)/60)}m</td>
              <td className="leading-tight whitespace-nowrap text-xs">{r.started_at ? <><div className="font-medium">{new Date(r.started_at).toLocaleDateString()}</div><div className="opacity-60">{new Date(r.started_at).toLocaleTimeString()}</div></> : '—'}</td>
              <td className="leading-tight whitespace-nowrap text-xs">{r.submitted_at ? <><div className="font-medium">{new Date(r.submitted_at).toLocaleDateString()}</div><div className="opacity-60">{new Date(r.submitted_at).toLocaleTimeString()}</div></> : '—'}</td>
              <td className="text-center whitespace-nowrap"><StatusPill status={r.status} /></td>
              <td className="text-center whitespace-nowrap" onClick={e => e.stopPropagation()}><button className="btn btn-danger btn-sm" onClick={() => removeResults([r.id])}>Delete</button></td>
            </tr>
          ))}</tbody>
        </table>
        </div>
      </div>}
      {emailModalOpen && (
        <Modal title={`Send result email${selected.size > 1 ? ` to ${selected.size} students` : ''}`} onClose={() => !sending && setEmailModalOpen(false)} size="large">
          <div className="grid gap-4">
            <p className="text-xs text-white/40">
              Placeholders are filled in per student when sent: {'{{name}}'}, {'{{quiz}}'}, {'{{score}}'}, {'{{max_points}}'}, {'{{percentage}}'}, {'{{passing_percentage}}'}, {'{{status}}'}. Edit the text below before sending. This is exactly what each recipient will get.
            </p>
            <div>
              <label className="input-label">Subject</label>
              <input
                className="input"
                value={emailForm.subject}
                onChange={e => setEmailForm(prev => ({ ...prev, subject: e.target.value }))}
              />
            </div>
            <div>
              <label className="input-label">Body</label>
              <textarea
                className="input"
                rows={10}
                value={emailForm.body}
                onChange={e => setEmailForm(prev => ({ ...prev, body: e.target.value }))}
              />
            </div>
            <div className="flex justify-end gap-2">
              <button className="btn btn-ghost" onClick={() => setEmailModalOpen(false)} disabled={sending}>Cancel</button>
              <button className="btn btn-primary" onClick={sendEmails} disabled={sending}>
                {sending ? <Spinner sm /> : `Send to ${selected.size} recipient${selected.size === 1 ? '' : 's'}`}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
