'use client'

import { useEffect, useMemo, useState, useCallback, useRef } from 'react'

import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'

import { Loading, DiffBadge, Modal, Spinner, Select, EmptyState } from '../../../../components/Shared'
import AssessmentTypeManagerModal from '../../../../components/AssessmentTypeManagerModal'
import QuestionEditor, { QUESTION_TYPES, questionTypeLabel } from '../../../../components/QuestionEditor'
import QuestionText, { renderMathText, MathText } from '../../../../components/QuestionText'
import TourButton from '../../../../components/tutorial/TourButton'
import { aiQuestionsTutorialSteps } from '../../../../components/tutorial/aiQuestionsTutorialSteps'
import { api } from '../../../../api'
import EmojiIcon from '@/components/EmojiIcon'

const KEYS = ['A', 'B', 'C', 'D']
const DIFFICULTIES = ['easy', 'medium', 'hard']
const K_LEVELS = ['K1', 'K2', 'K3', 'K4', 'K5']

// ============================================================
// READ-ONLY ANSWER SUMMARY (mirrors AdminQuestionBank's QuestionSummary --
// duplicated here rather than imported since that component isn't
// exported from a page module)
// ============================================================

function AnswerSummary({ q }) {
  const type = q.question_type || 'multiple_choice'

  if (type === 'multiple_choice' || type === 'true_false') {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.375rem' }}>
        {(q.options || []).map((opt, index) => {
          const correct = q.correct_option === index
          return (
            <div key={index} style={{
              display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.375rem 0.625rem',
              background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
              border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
              borderRadius: 6, fontSize: '0.8rem',
            }}>
              <span style={{
                width: 20, height: 20, borderRadius: 4, flexShrink: 0,
                background: correct ? 'var(--accent2)' : 'var(--card2)',
                color: correct ? '#0a0a0f' : 'var(--text3)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontSize: '0.65rem', fontWeight: 700, fontFamily: 'var(--font-head)',
              }}>{KEYS[index] || index + 1}</span>
              <span style={{
                color: correct ? 'var(--accent2)' : 'var(--text2)', flex: 1,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              }}>{renderMathText(opt, `mc-opt-${index}`)}</span>
            </div>
          )
        })}
      </div>
    )
  }

  if (type === 'multiple_select') {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.375rem' }}>
        {(q.options || []).map((opt, index) => {
          const correct = (q.correct_options || []).includes(index)
          return (
            <div key={index} style={{
              display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.375rem 0.625rem',
              background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
              border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
              borderRadius: 6, fontSize: '0.8rem',
            }}>
              <span style={{
                width: 20, height: 20, borderRadius: 4, flexShrink: 0,
                background: correct ? 'var(--accent2)' : 'var(--card2)',
                color: correct ? '#0a0a0f' : 'var(--text3)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontSize: '0.65rem', fontWeight: 700,
              }}>{correct ? '✓' : ''}</span>
              <span style={{
                color: correct ? 'var(--accent2)' : 'var(--text2)', flex: 1,
                overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
              }}>{renderMathText(opt, `ms-opt-${index}`)}</span>
            </div>
          )
        })}
      </div>
    )
  }

  if (type === 'short_answer') {
    return (
      <div style={{ fontSize: '0.8rem', color: 'var(--text2)' }}>
        <div style={{ marginBottom: '0.25rem', color: 'var(--text3)', fontSize: '0.72rem', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
          Accepted answers
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.375rem' }}>
          {(q.expected_answers || []).map((answer, index) => (
            <span key={index} style={{ padding: '0.25rem 0.625rem', background: 'var(--bg3)', border: '1px solid var(--border)', borderRadius: 999, fontSize: '0.78rem' }}>
              <MathText text={answer} />
            </span>
          ))}
        </div>
      </div>
    )
  }

  if (type === 'essay') {
    return <div style={{ fontSize: '0.8rem', color: 'var(--text3)', fontStyle: 'italic' }}>Free-text response — graded manually.</div>
  }

  if (type === 'matching') {
    const { left = [], right = [], correct_mapping = {} } = q.matching_data || {}
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
        {left.map((item, index) => (
          <div key={index} style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontSize: '0.8rem' }}>
            <span style={{ color: 'var(--text2)', lineHeight: 1.7 }}><MathText text={item} /></span>
            <span style={{ color: 'var(--text3)' }}>→</span>
            <span style={{ color: 'var(--accent2)', lineHeight: 1.7 }}>{right[correct_mapping[index]] !== undefined ? <MathText text={right[correct_mapping[index]]} /> : '—'}</span>
          </div>
        ))}
      </div>
    )
  }

  return null
}

// ============================================================
// QUESTION EDITOR MODAL (edit a draft, or add a new one to a batch)
// ============================================================

function DraftEditorModal({ draft, batchId, token, toast, categories, onClose, onSaved }) {
  const submit = async payload => {
    try {
      if (draft) {
        await api.updateAiDraft(token, draft.id, payload)
        toast('Draft updated!', 'success')
      } else {
        await api.addAiDraft(token, { ...payload, generation_batch_id: batchId })
        toast('Question added to batch!', 'success')
      }
      onSaved()
    } catch (error) {
      toast(error.message || 'Unable to save question', 'error')
    }
  }

  return (
    <Modal title={draft ? 'Edit Draft Question' : 'Add Question to Batch'} onClose={onClose} size="wide">
      <QuestionEditor initial={draft} onSubmit={submit} onCancel={onClose} toast={toast} categories={categories} />
    </Modal>
  )
}

// ============================================================
// DRAFT ROW
// ============================================================

function DraftRow({ q, token, toast, onChanged, onEdit }) {
  const [busy, setBusy] = useState(false)
  const isApproved = q.status === 'approved'

  const approve = async () => {
    setBusy(true)
    try {
      await api.approveAiDraft(token, q.id)
      toast('Question approved', 'success')
      onChanged()
    } catch (error) {
      toast(error.message || 'Unable to approve question', 'error')
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    const confirmed = window.confirm('Delete this draft question? This cannot be undone.')
    if (!confirmed) return
    setBusy(true)
    try {
      await api.deleteAiDraft(token, q.id)
      toast('Draft deleted', 'success')
      onChanged()
    } catch (error) {
      toast(error.message || 'Unable to delete question', 'error')
      setBusy(false)
    }
  }

  return (
    <div className="card" style={{ padding: '1rem' }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.75rem', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
        <div style={{ flex: 1, minWidth: 220 }}>
          <QuestionText text={q.text} className="question-list-body" />
        </div>
        <div style={{ display: 'flex', gap: '0.375rem', flexWrap: 'wrap', flexShrink: 0 }}>
          <span className="badge badge-gray">{questionTypeLabel(q.question_type)}</span>
          {q.difficulty && <DiffBadge level={q.difficulty} />}
          {q.points != null && <span className="badge badge-gray">{q.points} pt{q.points === 1 ? '' : 's'}</span>}
          {q.topic && <span className="badge badge-gray">{q.topic}</span>}
          {q.co_code && <span className="badge badge-gray">{q.co_code}</span>}
          {q.k_level && <span className="badge badge-gray">{q.k_level}</span>}
          {q.assessment_type && <span className="badge badge-gray">{q.assessment_type}</span>}
          {(q.tags || []).map(tag => (
            <span key={tag} className="badge badge-gray" style={{ color: 'var(--accent2)' }}>{tag}</span>
          ))}
          {isApproved ? (
            <span className="badge-blue">Approved</span>
          ) : (
            <span className="badge badge-gray" style={{ color: 'var(--accent2)' }}>Draft</span>
          )}
        </div>
      </div>

      <AnswerSummary q={q} />

      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem', marginTop: '0.875rem' }}>
        {!isApproved && (
          <>
            <button className="btn btn-ghost btn-sm" onClick={onEdit} disabled={busy}>
              Edit
            </button>
            <button className="btn btn-ghost btn-sm" onClick={remove} disabled={busy}>
              {busy ? <Spinner sm /> : 'Delete'}
            </button>
            <button className="btn btn-primary btn-sm" onClick={approve} disabled={busy}>
              {busy ? <Spinner sm /> : '✓ Approve'}
            </button>
          </>
        )}
      </div>
    </div>
  )
}

// ============================================================
// PUBLISH-AS-QUIZ MODAL (mirrors AdminQuestionSets.jsx's PublishModal --
// turns a batch's already-approved questions straight into a Quiz)
// ============================================================

function PublishBatchModal({ batch, token, toast, onClose, onPublished }) {
  const [title, setTitle] = useState(batch.subject || 'AI Generated Quiz')
  const [scheduledStart, setScheduledStart] = useState('')
  const [scheduledEnd, setScheduledEnd] = useState('')
  const [saving, setSaving] = useState(false)

  const submit = async () => {
    if (!title.trim()) {
      toast('Title is required', 'error')
      return
    }
    setSaving(true)
    try {
      const quiz = await api.publishAiBatch(token, batch.id, {
        title: title.trim(),
        scheduled_start: scheduledStart ? new Date(scheduledStart).toISOString() : null,
        scheduled_end: scheduledEnd ? new Date(scheduledEnd).toISOString() : null,
      })
      toast('Batch published as a quiz!', 'success')
      onPublished(batch.id, quiz)
    } catch (error) {
      toast(error.message || 'Unable to publish batch', 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title="Publish batch as Quiz" onClose={onClose}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
        <div className="input-group">
          <label className="input-label">Quiz title</label>
          <input className="input" value={title} onChange={e => setTitle(e.target.value)} />
        </div>

        <div className="ai-q-publish-grid">
          <div className="input-group">
            <label className="input-label">Scheduled start (optional)</label>
            <input className="input" type="datetime-local" value={scheduledStart} onChange={e => setScheduledStart(e.target.value)} />
          </div>
          <div className="input-group">
            <label className="input-label">Scheduled end (optional)</label>
            <input className="input" type="datetime-local" value={scheduledEnd} onChange={e => setScheduledEnd(e.target.value)} />
          </div>
        </div>

        <p style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>
          Only this batch's already-approved questions are included — any drafts still awaiting
          review are left out. The quiz is created as a draft; duration, passing percentage, and
          audience can be configured afterwards from Quizzes.
        </p>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem' }}>
          <button className="btn btn-ghost" onClick={onClose} disabled={saving}>Cancel</button>
          <button className="btn btn-primary" onClick={submit} disabled={saving}>
            {saving ? <Spinner sm /> : 'Publish'}
          </button>
        </div>
      </div>
    </Modal>
  )
}

// ============================================================
// MAIN
// ============================================================

export default function AdminAiQuestions() {
  const { token } = useAuth()
  const toast = useToast()

  // ── generate form ──
  // Subject is derived from the selected Course below (courses ARE the
  // subjects in this system, so a separate free-text Subject field was
  // redundant). Category/Tags were dropped too for the same reason.
  const [difficulty, setDifficulty] = useState('medium')
  const [questionCount, setQuestionCount] = useState(10)
  const [selectedTypes, setSelectedTypes] = useState(['multiple_choice'])
  const [marks, setMarks] = useState('')
  const [generating, setGenerating] = useState(false)
  const [lastSkipped, setLastSkipped] = useState([])

  // ── academic mapping (Course / Course Outcome / K-Level / Assessment) ──
  const [courses, setCourses] = useState([])
  const [courseId, setCourseId] = useState('')
  const [courseDetail, setCourseDetail] = useState(null)
  const [loadingCourseDetail, setLoadingCourseDetail] = useState(false)
  const [assessmentType, setAssessmentType] = useState('')
  // Admin-managed list (see app/models/assessment_type.py /
  // app/routers/assessment_types.py) -- replaces the old hardcoded
  // ASSESSMENT_TYPES array. manageTypesOpen opens
  // AssessmentTypeManagerModal, whose onChange keeps this list in sync
  // without a full page refetch.
  const [assessmentTypes, setAssessmentTypes] = useState([])
  const [manageTypesOpen, setManageTypesOpen] = useState(false)

  // ── unit/topic allocation rules ──
  // Replaces the old single Unit + Topic dropdowns. Each rule points at a
  // unit/topic from the selected course with its own question count,
  // marks, AND its own Course Outcome override, so one Generate click can
  // cover several units/topics/COs -- e.g. matching a real CAT paper where
  // Part-A questions are split across CO1/CO2/CO3 instead of every
  // generated question landing under whichever single CO is picked up top.
  // A row left on "default" falls back to the top-level CO select. Leave
  // the whole rules list empty to fall back to a single plain generation
  // using the count/marks fields below.
  const [rules, setRules] = useState([])
  const rulesIdRef = useRef(0)

  // ── batches ──
  const [batches, setBatches] = useState([])
  const [loadingBatches, setLoadingBatches] = useState(true)
  const [activeBatchId, setActiveBatchId] = useState(null)
  const [discardingBatch, setDiscardingBatch] = useState(false)
  const [approvingBatch, setApprovingBatch] = useState(false)

  // ── active batch's questions ──
  const [batchQuestions, setBatchQuestions] = useState([])
  const [loadingQuestions, setLoadingQuestions] = useState(false)

  // ── modals ──
  const [editingDraft, setEditingDraft] = useState(null)
  const [addingDraft, setAddingDraft] = useState(false)
  const [publishingBatch, setPublishingBatch] = useState(false)

  // ── categories (autocomplete for the question editor) ──
  const [categories, setCategories] = useState([])

  // Guards the batch-switch effect below from clobbering live-streamed
  // questions with a fetch of whatever's saved so far -- setActiveBatchId
  // gets called mid-stream (to switch tabs to the new batch), which would
  // otherwise also trigger loadBatchQuestions and overwrite/duplicate the
  // list that's streaming in.
  const streamingRef = useRef(false)

  // ── auto-scroll while streaming (Claude/ChatGPT style: follow the
  // bottom as new questions arrive, but stop the moment the admin
  // scrolls up on their own, and only resume on the next generate run) ──
  const bottomRef = useRef(null)
  const autoScrollRef = useRef(true)

  useEffect(() => {
    const handleScroll = () => {
      const distanceFromBottom =
        document.documentElement.scrollHeight - (window.scrollY + window.innerHeight)
      autoScrollRef.current = distanceFromBottom < 150
    }
    window.addEventListener('scroll', handleScroll, { passive: true })
    return () => window.removeEventListener('scroll', handleScroll)
  }, [])

  useEffect(() => {
    if (!generating) return
    if (!autoScrollRef.current) return
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [batchQuestions, generating])

  const loadBatches = useCallback(async () => {
    if (!token) return
    setLoadingBatches(true)
    try {
      const data = await api.aiBatches(token)
      const list = Array.isArray(data) ? data : []
      setBatches(list)
      setActiveBatchId(current => (current && list.some(b => b.id === current)) ? current : (list[0]?.id ?? null))
    } catch (error) {
      toast(error.message || 'Unable to load AI question batches', 'error')
    } finally {
      setLoadingBatches(false)
    }
  }, [token, toast])

  const loadBatchQuestions = useCallback(async (batchId) => {
    if (!token || !batchId) { setBatchQuestions([]); return }
    setLoadingQuestions(true)
    try {
      const data = await api.aiBatchQuestions(token, batchId)
      setBatchQuestions(Array.isArray(data) ? data : [])
    } catch (error) {
      toast(error.message || 'Unable to load batch questions', 'error')
    } finally {
      setLoadingQuestions(false)
    }
  }, [token, toast])

  useEffect(() => { loadBatches() }, [loadBatches])
  useEffect(() => {
    if (streamingRef.current) return // a stream is actively populating batchQuestions itself
    loadBatchQuestions(activeBatchId)
  }, [activeBatchId, loadBatchQuestions])

  // Best-effort category autocomplete list -- non-blocking, matches the
  // pattern in AdminQuestionSets.jsx.
  useEffect(() => {
    if (!token) return
    api.questionBank(token)
      .then(data => {
        const list = Array.isArray(data) ? data : data?.questions || []
        setCategories([...new Set(list.map(q => q.category).filter(Boolean))])
      })
      .catch(() => {})
  }, [token])

  // Every course in the admin's organization -- populates the Course
  // dropdown's option list.
  useEffect(() => {
    if (!token) return
    api.adminCourses(token)
      .then(data => setCourses(Array.isArray(data) ? data : []))
      .catch(() => {})
  }, [token])

  // Org's Assessment Type list -- populates the Assessment Type dropdown's
  // option list (see AssessmentTypeManagerModal for add/rename/delete).
  useEffect(() => {
    if (!token) return
    api.assessmentTypes(token)
      .then(list => setAssessmentTypes(Array.isArray(list) ? list : []))
      .catch(() => {})
  }, [token])

  // Course Outcomes + Units/Topics for whichever course is currently
  // selected. Every dependent selection (unit/topic/CO) is reset the
  // moment the course changes so a stale value from a previous course can
  // never be carried into the generate request.
  useEffect(() => {
    setRules([]) // unit/topic rows reference the previous course's units -- clear them
    if (!courseId) { setCourseDetail(null); return }
    let cancelled = false
    setLoadingCourseDetail(true)
    api.adminCourse(token, courseId)
      .then(data => { if (!cancelled) setCourseDetail(data) })
      .catch(error => {
        if (cancelled) return
        toast(error.message || 'Unable to load course details', 'error')
        setCourseDetail(null)
      })
      .finally(() => { if (!cancelled) setLoadingCourseDetail(false) })
    return () => { cancelled = true }
  }, [courseId, token])

  const courseOptions = useMemo(
    () => courses.map(c => ({ value: String(c.id), label: c.code ? `${c.name} (${c.code})` : c.name })),
    [courses]
  )
  const courseOutcomes = courseDetail?.outcomes || []
  const courseUnits = courseDetail?.units || []
  const coOptions = useMemo(
    () => courseOutcomes.map(co => ({ value: co.code, label: co.code })),
    [courseOutcomes]
  )
  const unitOptions = useMemo(
    () => courseUnits.map(u => ({ value: String(u.id), label: `Unit ${u.unit_no}: ${u.title}` })),
    [courseUnits]
  )
  // Topic options for one rule row -- looked up by whichever unit that
  // specific row has selected (different rows can point at different units).
  const topicOptionsForUnit = useCallback((uId) => {
    const unit = courseUnits.find(u => String(u.id) === String(uId))
    return (unit?.topics || []).map(t => ({ value: t.title, label: t.title }))
  }, [courseUnits])

  // CO options for one rule row -- narrowed to whatever COs are actually
  // mapped to that row's selected unit (Course Management's "Maps to"
  // chips -- see AdminCourses.jsx / SyllabusUnit.co_codes). Falls back to
  // every CO on the course when no unit is picked yet, or when the picked
  // unit has no CO mapping defined (older/unconfigured courses), so this
  // never blocks generation -- it only narrows the choices once a mapping
  // actually exists.
  const coOptionsForUnit = useCallback((uId) => {
    const unit = courseUnits.find(u => String(u.id) === String(uId))
    const mapped = unit?.co_codes || []
    if (!uId || mapped.length === 0) return coOptions
    return coOptions.filter(opt => mapped.includes(opt.value))
  }, [courseUnits, coOptions])

  // Subject sent to the generator is just the selected course's name --
  // there's no separate Subject field anymore.
  const selectedCourse = useMemo(
    () => courses.find(c => String(c.id) === String(courseId)) || null,
    [courses, courseId]
  )
  const subjectLabel = selectedCourse
    ? (selectedCourse.code ? `${selectedCourse.name} (${selectedCourse.code})` : selectedCourse.name)
    : ''

  const addRule = () => {
    setRules(current => [...current, { id: ++rulesIdRef.current, unitId: '', topic: '', tag: '', coCode: '', kLevel: '', count: 5, marks: marks || '' }])
  }
  const updateRule = (id, patch) => {
    setRules(current => current.map(r => (r.id === id ? { ...r, ...patch } : r)))
  }
  const removeRule = (id) => {
    setRules(current => current.filter(r => r.id !== id))
  }
  const rulesTotalCount = useMemo(() => rules.reduce((sum, r) => sum + (Number(r.count) || 0), 0), [rules])

  const activeBatch = useMemo(() => batches.find(b => b.id === activeBatchId) || null, [batches, activeBatchId])

  const toggleType = (value) => {
    setSelectedTypes(current => current.includes(value) ? current.filter(t => t !== value) : [...current, value])
  }

  const generate = async () => {
    if (!courseId) { toast('Select a course', 'error'); return }
    if (!selectedTypes.length) { toast('Select at least one question type', 'error'); return }

    // Two modes:
    //  - no rows in "Unit / topic allocation": one plain generation using
    //    the Number of questions / Marks per question fields below, same
    //    behaviour as before.
    //  - rows present: one generation call per row, each with its own
    //    topic + question count + marks, so a single Generate click can
    //    pull questions from several units/topics with different marks.
    const jobs = rules.length > 0
      ? rules.map(r => ({
          topic: r.topic || null,
          question_count: Number(r.count) || 0,
          marks: r.marks !== '' ? Number(r.marks) : null,
          // Each row now carries its own CO -- there's no top-level CO
          // select to fall back to anymore, so a row with nothing picked
          // simply generates without a CO filter.
          co_code: r.coCode || null,
          // Same for K-Level -- no top-level default anymore, each row's
          // own K-Level select (or lack of one) is authoritative.
          k_level: r.kLevel || null,
          // Stamped onto every question this row generates (Question.tags)
          // -- the SAME field Question Sets' "Unit tag" rule matches
          // against (see unit_tag in AdminQuestionSets.jsx / generate_sets
          // in app/services/question_bank.py). Without this, AI-generated
          // questions had no tag at all and could never be pulled into a
          // Question Set by unit -- only questions added by hand (which
          // have a Tags field) could.
          tags: r.tag && r.tag.trim() ? [r.tag.trim()] : [],
        }))
      : [{ topic: null, question_count: Number(questionCount), marks: marks !== '' ? Number(marks) : null, co_code: null, k_level: null, tags: [] }]

    if (jobs.some(j => j.question_count < 1)) {
      toast('Every unit/topic row needs at least 1 question', 'error')
      return
    }
    const totalRequested = jobs.reduce((sum, j) => sum + j.question_count, 0)
    if (totalRequested > 50) {
      toast('Total question count across all rows must be 50 or fewer', 'error')
      return
    }

    setGenerating(true)
    setLastSkipped([])
    // Clear whatever the previously-active batch had on screen right away
    // -- otherwise it sits there looking like it belongs to the new run
    // until the first streamed question arrives.
    setBatchQuestions([])
    streamingRef.current = true
    autoScrollRef.current = true // always follow the bottom for a fresh run, even if the admin had scrolled away during a previous one

    // Local (non-state) accumulators the onEvent callback closes over --
    // avoids relying on stale state between rapid-fire stream events.
    // liveQuestions accumulates ACROSS jobs so multi-row runs render as one
    // continuous stream instead of the list getting reset between rows.
    let streamBatchId = null
    let liveQuestions = []
    let liveSkipped = []

    try {
      for (const job of jobs) {
        await api.generateAiQuestionsStream(token, {
          subject: subjectLabel,
          difficulty,
          question_count: job.question_count,
          question_types: selectedTypes,
          // Academic mapping -- re-validated server-side against the DB
          // before Gemini is ever called (see validate_academic_mapping in
          // app/services/academic_mapping.py).
          course_id: Number(courseId),
          topic: job.topic,
          co_code: job.co_code,
          k_level: job.k_level,
          assessment_type: assessmentType || null,
          marks: job.marks,
          tags: job.tags,
          // Groups every row's questions into the SAME batch instead of a
          // new one per row -- see POST /admin/ai/generate/stream in
          // app/routers/ai_admin.py, which re-validates this as an owned
          // batch before appending to it.
          ...(streamBatchId ? { batch_id: streamBatchId } : {}),
        }, (event) => {
          if (event.type === 'question') {
            if (streamBatchId === null) {
              // First question of the run -- switch the active tab to it
              // immediately so the rest stream straight into view.
              streamBatchId = event.batch_id
              setActiveBatchId(streamBatchId)
            }
            liveQuestions = [...liveQuestions, event.question]
            setBatchQuestions(liveQuestions)
          } else if (event.type === 'skipped') {
            liveSkipped = [...liveSkipped, event.reason]
            setLastSkipped(liveSkipped)
          } else if (event.type === 'error') {
            toast(event.message || 'Generation failed', 'error')
          } else if (event.type === 'done') {
            const label = job.topic ? ` for "${job.topic}"` : ''
            toast(`Generated ${event.generated_count} of ${event.requested_count} questions${label}.`, event.generated_count > 0 ? 'success' : 'error')
          }
        })
      }
    } catch (error) {
      toast(error.message || 'Unable to generate questions', 'error')
    } finally {
      setGenerating(false)
      streamingRef.current = false
      // Reconcile with the server (accurate batch metadata/status/counts,
      // and picks up the batch even if it failed before any question streamed).
      await loadBatches()
      if (streamBatchId) {
        setActiveBatchId(streamBatchId)
        await loadBatchQuestions(streamBatchId)
      }
    }
  }

  const approveAll = async () => {
    if (!activeBatch) return
    setApprovingBatch(true)
    try {
      const response = await api.approveAiBatch(token, activeBatch.id)
      toast(`Approved ${response.approved_count} question${response.approved_count === 1 ? '' : 's'}.`, 'success')
      await loadBatches()
      await loadBatchQuestions(activeBatch.id)
    } catch (error) {
      toast(error.message || 'Unable to approve batch', 'error')
    } finally {
      setApprovingBatch(false)
    }
  }

  const discardBatch = async () => {
    if (!activeBatch) return
    const confirmed = window.confirm('Discard this batch? Every draft question still awaiting review will be permanently deleted. Already-approved questions are kept.')
    if (!confirmed) return
    setDiscardingBatch(true)
    try {
      await api.discardAiBatch(token, activeBatch.id)
      toast('Batch discarded', 'success')
      await loadBatches()
    } catch (error) {
      toast(error.message || 'Unable to discard batch', 'error')
    } finally {
      setDiscardingBatch(false)
    }
  }

  const refreshActive = () => {
    loadBatches()
    if (activeBatchId) loadBatchQuestions(activeBatchId)
  }

  const draftCount = activeBatch?.draft_count ?? 0

  return (
    <div className="page-wrap">
      <div style={{ marginBottom: '1.5rem', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.75rem', flexWrap: 'wrap' }}>
        <div>
          <h1 className="page-title" style={{ marginBottom: 0 }}>AI Question Generator</h1>
          <p className="page-sub" style={{ marginTop: '0.25rem' }}>
            Generate a batch of draft questions with Gemini, review each one, then approve the ones worth keeping —
            only approved questions show up in the Question Bank.
          </p>
        </div>
        <TourButton steps={aiQuestionsTutorialSteps} storageKey="cm_ai_questions_tour_seen_v1" />
      </div>

      {/* GENERATE FORM */}
      <div className="card" data-tutorial-id="ai-gen-form" style={{ padding: '1.25rem', marginBottom: '1.5rem' }}>
        <h3 style={{ marginTop: 0, fontFamily: 'var(--font-head)' }}>Generate Questions</h3>

        {/* Neither Course Outcome nor K-Level is picked at the top level --
            a course maps to several COs, and question sets commonly mix
            K-Levels within one paper, so there's no single sensible default
            for the whole batch. Both are chosen per-row in the Unit/Topic
            allocation table below instead. */}
        <div className="ai-q-toprow">
          <Select
            label="Course"
            value={courseId}
            onChange={setCourseId}
            options={courseOptions}
            placeholder="Select a course"
          />
          <Select
            label="Difficulty"
            value={difficulty}
            onChange={setDifficulty}
            options={DIFFICULTIES.map(value => ({ value, label: value[0].toUpperCase() + value.slice(1) }))}
          />
          <Select
            label="Assessment type"
            value={assessmentType}
            onChange={setAssessmentType}
            options={assessmentTypes.map(t => ({ value: t.name, label: t.name }))}
            placeholder="Select assessment"
          />
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '0.875rem', marginTop: '-0.5rem' }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setManageTypesOpen(true)}>
            Manage assessment types
          </button>
        </div>

        {/* UNIT / TOPIC / CO ALLOCATION -- leave empty for a plain generation
            using the count/marks fields below. Add rows to split the batch
            across specific units/topics/COs, each with its own question
            count, marks, and CO override (e.g. 4 CO1 questions worth 2
            marks from Unit 1, plus 6 CO2 questions worth 1 mark from Unit 3,
            in a single Generate click -- mirrors a real CAT paper's mixed
            CO1/CO2/CO3 layout instead of dumping every question under one CO). */}
        <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.25rem' }}>
          Unit / topic / CO allocation (optional)
        </div>
        <div style={{ fontSize: '0.76rem', color: 'var(--text3)', marginBottom: '0.5rem' }}>
          Give a row a Tag to pull these questions into a Question Set later -- Tag is the same
          field Question Sets' "Unit tag" rule matches against, so it doesn't have to match the
          Topic name exactly.
        </div>

        {rules.length > 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem', marginBottom: '0.875rem' }}>
            {rules.map(rule => (
              <div key={rule.id} className="card ai-q-rule-row">
                <Select
                  label="Unit"
                  value={rule.unitId}
                  onChange={value => {
                    // Switching units can invalidate whatever CO this row had --
                    // keep it if the new unit still maps to it (or has no
                    // mapping at all, i.e. "any CO" stays valid), otherwise
                    // clear it so the row doesn't silently keep a CO that no
                    // longer applies to the newly-selected unit.
                    const newUnit = courseUnits.find(u => String(u.id) === String(value))
                    const newMapped = newUnit?.co_codes || []
                    const coStillValid = newMapped.length === 0 || newMapped.includes(rule.coCode)
                    updateRule(rule.id, { unitId: value, topic: '', coCode: coStillValid ? rule.coCode : '' })
                  }}
                  options={unitOptions}
                  placeholder={loadingCourseDetail ? 'Loading…' : 'Select unit'}
                />
                <Select
                  label="Topic"
                  value={rule.topic}
                  onChange={value => updateRule(rule.id, {
                    topic: value,
                    // Defaults the tag to the topic name so this row is
                    // immediately usable in a Question Set rule without an
                    // extra step -- only when the admin hasn't already typed
                    // a tag of their own for this row.
                    tag: rule.tag ? rule.tag : value,
                  })}
                  options={topicOptionsForUnit(rule.unitId)}
                  placeholder={rule.unitId ? 'Select topic' : 'Select a unit first'}
                  disabled={!rule.unitId}
                />
                <div className="input-group">
                  <label className="input-label">Tag</label>
                  <input
                    className="input"
                    value={rule.tag}
                    onChange={e => updateRule(rule.id, { tag: e.target.value })}
                    placeholder="e.g. unit1"
                  />
                </div>
                <Select
                  label="CO"
                  value={rule.coCode}
                  onChange={value => updateRule(rule.id, { coCode: value })}
                  options={coOptionsForUnit(rule.unitId)}
                  placeholder="Any / none"
                />
                <Select
                  label="K-Level"
                  value={rule.kLevel}
                  onChange={value => updateRule(rule.id, { kLevel: value })}
                  options={K_LEVELS.map(value => ({ value, label: value }))}
                  placeholder="Any / none"
                />
                <div className="input-group">
                  <label className="input-label">Questions</label>
                  <input
                    className="input" type="number" min={1} max={50}
                    value={rule.count}
                    onChange={e => updateRule(rule.id, { count: Number(e.target.value) || 1 })}
                  />
                </div>
                <div className="input-group">
                  <label className="input-label">Marks</label>
                  <input
                    className="input" type="number" min={0.5} step={0.5}
                    value={rule.marks}
                    onChange={e => updateRule(rule.id, { marks: e.target.value })}
                    placeholder="opt."
                  />
                </div>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeRule(rule.id)} title="Remove row"><EmojiIcon value="🗑️" /></button>
              </div>
            ))}
            <div style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>
              Total: {rulesTotalCount} question{rulesTotalCount === 1 ? '' : 's'} across {rules.length} row{rules.length === 1 ? '' : 's'}
              {' '}({rules.map(r => r.coCode || 'no CO').join(', ')}).
              {rulesTotalCount > 50 && <span style={{ color: 'var(--accent-hard, #f87171)' }}> Over the 50-question limit.</span>}
            </div>
          </div>
        )}

        {/* Add button sits right after the rules list (not up in the header)
            so adding another row never requires scrolling back up past
            whatever rows are already there -- it's always right where the
            admin's eyes already are, whether the list is empty or has ten
            rows in it. */}
        <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '1rem' }}>
          <button type="button" className="btn btn-ghost btn-sm" onClick={addRule} disabled={!courseId}>
            + Add unit / topic
          </button>
        </div>

        <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.5rem' }}>
          Question types (distributed evenly across the batch)
        </div>

        <div data-tutorial-id="ai-gen-types" style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '1rem' }}>
          {QUESTION_TYPES.map(t => (
            <button
              key={t.value}
              type="button"
              className={selectedTypes.includes(t.value) ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'}
              onClick={() => toggleType(t.value)}
            >
              <EmojiIcon value={t.icon} /> {t.label}
            </button>
          ))}
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button className="btn btn-primary" onClick={generate} disabled={generating}>
            {generating ? <Spinner sm /> : 'Generate Questions'}
          </button>
        </div>

        {lastSkipped.length > 0 && (
          <div className="p-3 bg-white/[0.04] rounded-xl text-[0.8rem] text-white/60 border-l-[3px] border-accent-400 leading-relaxed mt-3">
            <div style={{ marginBottom: '0.25rem', fontWeight: 600 }}>
              {lastSkipped.length} question{lastSkipped.length === 1 ? '' : 's'} were skipped:
            </div>
            <ul style={{ margin: 0, paddingLeft: '1.1rem' }}>
              {lastSkipped.map((reason, i) => <li key={i}>{reason}</li>)}
            </ul>
          </div>
        )}
      </div>

      {/* BATCH TABS */}
      {loadingBatches ? (
        <Loading />
      ) : batches.length === 0 ? (
        <EmptyState icon="✨" title="No batches yet" sub="Fill out the form above and generate your first batch of AI questions." />
      ) : (
        <>
          <div data-tutorial-id="ai-batch-tabs" style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem', flexWrap: 'wrap' }}>
            {batches.map(b => (
              <button
                key={b.id}
                className={activeBatchId === b.id ? 'btn btn-primary btn-sm' : 'btn btn-ghost btn-sm'}
                onClick={() => setActiveBatchId(b.id)}
              >
                {b.subject} ({b.draft_count} draft{b.draft_count === 1 ? '' : 's'}
                {b.approved_count > 0 ? `, ${b.approved_count} approved` : ''})
              </button>
            ))}
          </div>

          {activeBatch && (
            <div className="card" data-tutorial-id="ai-batch-actions" style={{ padding: '1.125rem', marginBottom: '1rem' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                <div style={{ flex: 1, minWidth: 200 }}>
                  <div style={{ fontFamily: 'var(--font-head)', fontWeight: 700 }}>{activeBatch.subject}</div>
                  <div style={{ fontSize: '0.8rem', color: 'var(--text3)', marginTop: '0.125rem' }}>
                    {activeBatch.requested_count} requested · {activeBatch.generated_count} generated ·{' '}
                    {(activeBatch.question_types || []).map(questionTypeLabel).join(', ')}
                  </div>
                </div>
                <DiffBadge level={activeBatch.difficulty} />
                <span className="badge badge-gray">{activeBatch.status}</span>
                {activeBatch.topic && <span className="badge badge-gray">{activeBatch.topic}</span>}
                {activeBatch.co_code && <span className="badge badge-gray">{activeBatch.co_code}</span>}
                {activeBatch.k_level && <span className="badge badge-gray">{activeBatch.k_level}</span>}
                {activeBatch.assessment_type && <span className="badge badge-gray">{activeBatch.assessment_type}</span>}
                {activeBatch.error_message && (
                  <span className="badge badge-gray" style={{ color: 'var(--accent-hard, #f87171)' }}>{activeBatch.error_message}</span>
                )}
                <button className="btn btn-ghost btn-sm" onClick={() => setAddingDraft(true)}>+ Add question</button>
                <button className="btn btn-ghost btn-sm" onClick={discardBatch} disabled={discardingBatch}>
                  {discardingBatch ? <Spinner sm /> : 'Discard batch'}
                </button>
                <button className="btn btn-primary btn-sm" onClick={approveAll} disabled={approvingBatch || draftCount === 0}>
                  {approvingBatch ? <Spinner sm /> : `Approve all (${draftCount})`}
                </button>
                {activeBatch.quiz_id ? (
                  <span className="badge badge-gray" style={{ color: 'var(--accent2)' }}>
                    Published → Quiz #{activeBatch.quiz_id}
                  </span>
                ) : (
                  <button
                    className="btn btn-primary btn-sm"
                    onClick={() => setPublishingBatch(true)}
                    disabled={(activeBatch.approved_count ?? 0) === 0}
                    title={(activeBatch.approved_count ?? 0) === 0 ? 'Approve at least one question first' : undefined}
                  >
                    Publish as Quiz
                  </button>
                )}
              </div>
            </div>
          )}

          {loadingQuestions ? (
            <Loading />
          ) : batchQuestions.length === 0 ? (
            generating ? (
              <div className="card" style={{ padding: '2rem', textAlign: 'center', color: 'var(--text3)' }}>
                <Spinner /> 
                <div style={{ marginTop: '0.75rem' }}>Generating questions live — they'll appear here one by one…</div>
              </div>
            ) : (
              <EmptyState icon="🗂️" title="No questions in this batch" />
            )
          ) : (
            <div data-tutorial-id="ai-batch-questions" style={{ display: 'flex', flexDirection: 'column', gap: '0.875rem' }}>
              {batchQuestions.map(q => (
                <DraftRow
                  key={q.id}
                  q={q}
                  token={token}
                  toast={toast}
                  onChanged={refreshActive}
                  onEdit={() => setEditingDraft(q)}
                />
              ))}
            </div>
          )}

          {/* Scroll anchor -- the effect above scrollIntoView()s this as
              each new question streams in, so the page follows along like
              a chat UI. Present at the end of every branch above so there's
              always something to anchor to once a batch is active. */}
          <div ref={bottomRef} />
        </>
      )}

      {editingDraft && (
        <DraftEditorModal
          draft={editingDraft}
          batchId={activeBatchId}
          token={token}
          toast={toast}
          categories={categories}
          onClose={() => setEditingDraft(null)}
          onSaved={() => { setEditingDraft(null); refreshActive() }}
        />
      )}

      {addingDraft && (
        <DraftEditorModal
          draft={null}
          batchId={activeBatchId}
          token={token}
          toast={toast}
          categories={categories}
          onClose={() => setAddingDraft(false)}
          onSaved={() => { setAddingDraft(false); refreshActive() }}
        />
      )}

      {manageTypesOpen && (
        <AssessmentTypeManagerModal
          token={token}
          toast={toast}
          onClose={() => setManageTypesOpen(false)}
          onChange={setAssessmentTypes}
        />
      )}

      {publishingBatch && activeBatch && (
        <PublishBatchModal
          batch={activeBatch}
          token={token}
          toast={toast}
          onClose={() => setPublishingBatch(false)}
          onPublished={() => { setPublishingBatch(false); loadBatches() }}
        />
      )}
    </div>
  )
}
