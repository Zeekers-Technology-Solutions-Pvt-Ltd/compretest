'use client'

import { useEffect, useState } from 'react'
import * as XLSX from 'xlsx'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Spinner, Select, Modal } from '../../../../components/Shared'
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
    <div className="rounded-xl border border-white/10 bg-white/[0.03] overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="w-full flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-sm text-left transition-colors hover:bg-white/[0.04]"
      >
        <span className="capitalize font-medium">{group.type.replaceAll('_', ' ')}</span>
        <span className="flex items-center gap-2 text-white/45 text-xs">
          {showSeverity && <span className={`badge ${SEVERITY_BADGE[group.severity] || 'badge-gray'}`}>{group.severity}</span>}
          {group.totalScore > 0 && <span className="font-mono text-white/60">{Math.round(group.totalScore)} pts</span>}
          <span>{group.totalOccurrences} occurrence{group.totalOccurrences === 1 ? '' : 's'}</span>
          <span className="text-white/30">{open ? '▲ hide times' : '▼ show times'}</span>
        </span>
      </button>
      {open && (
        <div className="border-t border-white/10 px-3 py-2 grid gap-1.5 bg-black/10">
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
            <span className="absolute bottom-0 inset-x-0 bg-black/60 text-[0.65rem] text-white/80 px-1.5 py-0.5 capitalize truncate">
              {(item.event_type || item.evidence_type).replaceAll('_', ' ')}
            </span>
          </button>
        ))}
      </div>
      {lightbox && (
        <div
          className="fixed inset-0 z-50 bg-black/80 flex items-center justify-center p-6"
          onClick={() => setLightbox(null)}
        >
          <div className="max-w-3xl w-full">
            <img src={urls[lightbox.id]} alt={lightbox.event_type} className="w-full rounded-lg" />
            <div className="mt-2 text-sm text-white/70 flex justify-between flex-wrap gap-2">
              <span className="capitalize">{(lightbox.event_type || lightbox.evidence_type).replaceAll('_', ' ')}</span>
              <span>{new Date(lightbox.captured_at).toLocaleString()}</span>
            </div>
          </div>
        </div>
      )}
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

  const openDetail = async (id) => {
    setDetail(null)
    setActivity([])
    setIntegrity(null)
    setIntegrityEvents([])
    setEvidence([])
    try {
      setDetail(await api.adminAttemptResult(token, id))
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
            question list — offset below the fixed mobile header (h-14) on
            small screens, just below the page's own top padding on desktop. */}
        <button className="btn btn-ghost btn-sm mb-4 sticky top-16 md:top-4 z-30 backdrop-blur-md shadow-lg" onClick={() => setDetail(null)}>← Back</button>
        <div className="card">
          <h2 className="font-head text-xl font-bold mb-2">{detail.quiz_title}</h2>
          {/* AttemptResult (see app/routers/admin.py:admin_attempt_result)
              has no `student` field -- that was always undefined here,
              which is why this permanently showed "Unknown student".
              The actual name/username lives on `detail.user`, falling
              back to the guest name for public-link attempts. */}
          <div className="text-sm text-white/50 mb-6">{detail.user?.name || detail.user?.username || detail.guest_name || 'Unknown student'} · {detail.status}</div>
          <div className="grid gap-4">
            {(detail.questions || []).length === 0 ? (
              <div className="glass-panel p-4 text-sm text-white/45">
                This attempt has no questions recorded — the quiz's question bank/pool was likely empty when it was taken.
              </div>
            ) : detail.questions.map((question, idx) => {
              const seconds = detail.question_times?.[String(question.id)]
              const status = detail.answer_status?.[String(question.id)]
              return (
                <div key={question.id} className="glass-panel p-4">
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
                </div>
              )
            })}
          </div>
          <div className="mt-8">
            <h3 className="font-head text-lg font-semibold mb-3">Integrity review</h3>
            {!integrity ? (
              <div className="glass-panel p-4 text-sm text-white/45">No consent-based integrity session was recorded for this attempt.</div>
            ) : (
              <div className="glass-panel p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="font-medium">Risk signal: <span className="capitalize">{integrity.risk_level}</span></div>
                    <div className="text-xs text-white/45 mt-1">Score {Math.round(integrity.current_risk_score)}/100 · review signal only, not a cheating decision.</div>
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
                      <div key={ev.id} className="text-xs text-white/50">
                        <div className="flex flex-wrap justify-between gap-2">
                          <span>{new Date(ev.created_at).toLocaleTimeString()}</span>
                          {ev.risk_weight > 0 && <span>{Math.round(ev.risk_weight)} pts</span>}
                        </div>
                        {ev.metadata && Object.keys(ev.metadata).length > 0 && (
                          <pre className="mt-1 whitespace-pre-wrap break-words text-white/35">{JSON.stringify(ev.metadata, null, 2)}</pre>
                        )}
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
      <div className="card mb-4 flex flex-wrap gap-3" data-tutorial-id="results-filters">
        <input className="input" placeholder="Search student or test" value={q.search} onChange={e => setQ(prev => ({ ...prev, search: e.target.value, page: 1 }))} />
        <Select value={q.quiz_id} onChange={value => setQ(prev => ({ ...prev, quiz_id: value, page: 1 }))} className="min-w-[180px]" placeholder="All quizzes" options={[{ value: '', label: 'All quizzes' }, ...quizzes.map(quiz => ({ value: String(quiz.id), label: quiz.title }))]} />
        <Select value={q.status} onChange={value => setQ(prev => ({ ...prev, status: value, page: 1 }))} className="min-w-[160px]" options={[{ value: '', label: 'All status' }, { value: 'submitted', label: 'Submitted' }, { value: 'graded', label: 'Graded' }, { value: 'grading_pending', label: 'Grading Pending' }]} />
        <Select value={q.passed} onChange={value => setQ(prev => ({ ...prev, passed: value, page: 1 }))} className="min-w-[140px]" options={[{ value: '', label: 'Pass/Fail: All' }, { value: 'true', label: 'Pass' }, { value: 'false', label: 'Fail' }]} />
        <Select value={q.sort_by} onChange={value => setQ(prev => ({ ...prev, sort_by: value }))} className="min-w-[145px]" options={['date', 'name', 'score', 'percentage', 'duration', 'status'].map(value => ({ value, label: value[0].toUpperCase() + value.slice(1) }))} />
        <button className="btn btn-ghost" onClick={() => setQ(prev => ({ ...prev, sort_order: prev.sort_order === 'asc' ? 'desc' : 'asc' }))}>Sort {q.sort_order}</button>
        <button className="btn btn-ghost" onClick={exportCsv}>Export CSV</button>
        <button className="btn btn-ghost" onClick={exportExcel} disabled={exportingExcel}>{exportingExcel ? <Spinner sm /> : 'Export Excel'}</button>
        <button className="btn btn-ghost" onClick={openEmailModal}>Send Email{selected.size > 0 ? ` (${selected.size})` : ''}</button>
        <button className="btn btn-ghost" onClick={createAccounts} disabled={creatingAccounts}>{creatingAccounts ? <Spinner sm /> : `Create Accounts${selected.size > 0 ? ` (${selected.size})` : ''}`}</button>
        <button className="btn btn-primary" onClick={load}>{loading ? <Spinner sm /> : 'Refresh'}</button>
      </div>
      {loading ? <Loading /> : <div className="card p-0 table-wrap" data-tutorial-id="results-table">
        <table>
          <thead><tr>
            <th><input type="checkbox" checked={allSelected} onChange={toggleAll} /></th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('Student')}>Student{sortIndicator('Student')}</th>
            <th>Test</th>
            <th>Attempt</th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('Score')}>Score{sortIndicator('Score')}</th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('%')}>%{sortIndicator('%')}</th>
            <th>Pass</th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('Duration')}>Duration{sortIndicator('Duration')}</th>
            <th>Started</th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('Submitted')}>Submitted{sortIndicator('Submitted')}</th>
            <th className="cursor-pointer select-none" onClick={() => toggleSort('Status')}>Status{sortIndicator('Status')}</th>
          </tr></thead>
          <tbody>{rows.map(r => (
            <tr key={r.id} className="cursor-pointer" onClick={() => openDetail(r.id)}>
              <td onClick={e => e.stopPropagation()}><input type="checkbox" checked={selected.has(r.id)} onChange={() => toggleRow(r.id)} /></td>
              <td>{r.user?.username || r.guest_name || '—'}{!r.user && (r.guest_name || r.guest_email) ? <span className="badge-gray ml-2">Guest</span> : null}</td>
              <td>{r.quiz_title || '—'}</td><td>{r.attempt_number}</td><td>{fmtPoints(r.obtained_points) ?? r.score}/{fmtPoints(r.max_points) ?? fmtPoints(r.total_points) ?? r.total}</td><td>{Math.round(r.percentage || 0)}%</td><td>{r.passed == null ? '—' : r.passed ? 'Pass' : 'Fail'}</td><td>{Math.round((r.time_spent_seconds || 0)/60)}m</td><td>{r.started_at ? new Date(r.started_at).toLocaleString() : '—'}</td><td>{r.submitted_at ? new Date(r.submitted_at).toLocaleString() : '—'}</td><td>{r.status}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>}
      {emailModalOpen && (
        <Modal title={`Send result email${selected.size > 1 ? ` to ${selected.size} students` : ''}`} onClose={() => !sending && setEmailModalOpen(false)} size="large">
          <div className="grid gap-4">
            <p className="text-xs text-white/40">
              Placeholders are filled in per student when sent: {'{{name}}'}, {'{{quiz}}'}, {'{{score}}'}, {'{{max_points}}'}, {'{{percentage}}'}, {'{{passing_percentage}}'}, {'{{status}}'}. Edit the text below before sending — this is exactly what each recipient will get.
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
