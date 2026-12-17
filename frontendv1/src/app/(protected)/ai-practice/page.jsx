'use client'

// AI Practice -- students generate their own practice questions for any exam
// questions. Backed by app/routers/student_ai.py (GET /student/ai/options,
// POST /student/ai/generate, GET /student/ai/questions, POST
// .../questions/{id}/answer|report, DELETE .../questions/{id}, GET
// /student/ai/stats) via the studentAi* helpers in src/api/index.js.
//
// A fresh question never carries its answer: correct_option/explanation
// only come back from the answer call (or once a question in the history
// list has been answered/revealed), so nothing here can leak the key
// early. exam_likelihood is an AI estimate, not a guarantee -- the
// disclaimer from /options is always shown on the page.
//
// The backend returns 403 for org students (unless
// STUDENT_AI_ALLOW_ORG_STUDENTS is on) and for non-students; that is
// rendered as an explanatory empty state instead of a broken page.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../../../context/AuthContext'
import { useToast } from '../../../context/ToastContext'
import { api } from '../../../api'
import { Loading, EmptyState, Spinner, Select, DiffBadge, SubjectTag } from '../../../components/Shared'
import QuestionText, { MathText } from '../../../components/QuestionText'
import SelfQuiz from '../../../components/SelfQuiz'
import AiQuizHistory from '../../../components/AiQuizHistory'
import { PracticeCalendar, WrittenPractice, ymd } from '../../../components/PracticeExtras'

const PAGE_SIZE = 20
const OPTION_LETTERS = ['A', 'B', 'C', 'D']

const STATUS_FILTERS = [
  { value: 'all', label: 'All questions' },
  { value: 'unattempted', label: 'Not attempted' },
  { value: 'attempted', label: 'Attempted' },
  { value: 'correct', label: 'Answered correctly' },
  { value: 'wrong', label: 'Answered wrong' },
]

const DIFF_FILTERS = [
  { value: '', label: 'Any difficulty' },
  { value: 'easy', label: 'Easy' },
  { value: 'medium', label: 'Medium' },
  { value: 'hard', label: 'Hard' },
]

const REPEAT_FILTERS = [
  { value: '', label: 'Repeated or not' },
  { value: 'repeated', label: 'Repeated only' },
]

const LIKELIHOOD_BADGE = { High: 'badge-blue', Medium: 'badge-medium', Low: 'badge-gray' }

function fmtSecs(s) {
  if (s == null) return '—'
  if (s < 60) return `${Math.round(s)}s`
  return `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, '0')}s`
}

// One plain-language takeaway from the time numbers (null when there is nothing clear to say).
function speedInsight(t) {
  if (!t || t.tracked < 5 || t.avg_correct_seconds == null || t.avg_wrong_seconds == null) return null
  if (t.avg_wrong_seconds < t.avg_correct_seconds * 0.7) {
    return 'You answer wrong questions noticeably faster than the ones you get right. You may be rushing or guessing. Try slowing down a little.'
  }
  if (t.avg_wrong_seconds > t.avg_correct_seconds * 1.4) {
    return 'You spend much longer on questions you end up getting wrong. When you are stuck, mark it, move on and come back if time is left.'
  }
  return null
}

// Same red/amber/green bar as My Analysis / My Progress.
function AccuracyBar({ value }) {
  const pct = value == null ? 0 : Math.max(0, Math.min(100, value))
  const color = value == null ? 'bg-white/15' : pct < 50 ? 'bg-rose-400' : pct < 75 ? 'bg-amber-400' : 'bg-emerald-400'
  return (
    <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
      <div className={`h-full rounded-full transition-all duration-300 ease-out ${color}`} style={{ width: `${pct}%` }} />
    </div>
  )
}

function StatRow({ label, accuracy, attempted, correct }) {
  return (
    <div className="surface p-4 flex flex-col gap-2">
      <div className="flex justify-between items-center gap-2">
        <span className="text-sm font-semibold heading-text capitalize">{label}</span>
        <span className="text-xs meta-text">{accuracy != null ? `${accuracy}%` : '—'}</span>
      </div>
      <AccuracyBar value={accuracy} />
      <div className="text-xs meta-text">{correct} of {attempted} correct</div>
    </div>
  )
}

const MARKS_BY_DIFF = { easy: 1, medium: 2, hard: 3 }

function CollapsibleQuestion({ q, children }) {
  const [open, setOpen] = useState(false)
  const status = !q.attempted ? { label: 'Not attempted', cls: 'result-pill is-na' }
    : q.last_correct ? { label: 'Correct', cls: 'result-pill is-pass' } : { label: 'Wrong', cls: 'result-pill is-fail' }
  return (
    <div className="practice-item surface">
      <button type="button" className="practice-item-head" onClick={() => setOpen(o => !o)} aria-expanded={open}>
        <span className="practice-item-kind">MCQ</span>
        <span className="practice-item-title">{String(q.text).replace(/\s+/g, ' ').slice(0, 110)}</span>
        <span className="practice-item-meta">
          <span className="text-xs meta-text capitalize">{q.difficulty} · {MARKS_BY_DIFF[q.difficulty] || 1} mark{(MARKS_BY_DIFF[q.difficulty] || 1) === 1 ? '' : 's'}</span>
          <span className={status.cls}>{status.label}</span>
        </span>
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={`practice-chevron ${open ? 'is-open' : ''}`} aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {open && <div className="practice-item-body" style={{ padding: 0, borderTop: '1px solid var(--border)' }}>{children}</div>}
    </div>
  )
}

function QuestionCard({ q, token, toast, onAnswered, onDeleted, selected, onToggleSelect }) {
  const [result, setResult] = useState(() =>
    q.revealed
      ? { selected_option: null, correct_option: q.correct_option, explanation: q.explanation, is_correct: q.last_correct, attempted: q.attempted }
      : null
  )
  const [busy, setBusy] = useState(false)
  const [reported, setReported] = useState(!!q.reported)
  const startedAt = useRef(Date.now())

  const submit = async (option) => {
    if (busy || result) return
    setBusy(true)
    try {
      const seconds = Math.min(3600, Math.round((Date.now() - startedAt.current) / 100) / 10)
      const res = await api.answerStudentAiQuestion(token, q.id, { selected_option: option, seconds })
      setResult({ ...res, attempted: option !== null, seconds })
      onAnswered?.()
    } catch (e) {
      toast(e.message || 'Could not save your answer', 'error')
    } finally {
      setBusy(false)
    }
  }

  const retry = () => {
    startedAt.current = Date.now()
    setResult(null)
  }

  const report = async () => {
    try {
      await api.reportStudentAiQuestion(token, q.id)
      setReported(true)
      toast('Thanks. This question has been flagged', 'success')
    } catch (e) {
      toast(e.message || 'Could not report this question', 'error')
    }
  }

  const remove = async () => {
    try {
      await api.deleteStudentAiQuestion(token, q.id)
      onDeleted(q.id)
    } catch (e) {
      toast(e.message || 'Could not remove this question', 'error')
    }
  }

  const optionClass = (i) => {
    const base = 'w-full text-left flex items-start gap-3 rounded-xl border px-4 py-3 text-sm transition-all duration-200'
    if (!result) return `${base} border-white/10 bg-white/[0.03] hover:bg-white/[0.08] hover:border-white/20 ${busy ? 'opacity-60' : ''}`
    if (i === result.correct_option) return `${base} border-emerald-400/60 bg-emerald-400/10`
    if (i === result.selected_option) return `${base} border-rose-400/60 bg-rose-400/10`
    return `${base} border-white/10 bg-white/[0.02] opacity-60`
  }

  const attempted = result?.attempted
  const verdict = result
    ? !attempted
      ? { text: 'Answer revealed', cls: 'badge-gray' }
      : result.is_correct
        ? { text: '✓ Correct', cls: 'badge-easy' }
        : { text: '✗ Wrong', cls: 'badge-hard' }
    : null

  return (
    <div className="surface fade-up flex flex-col gap-4 p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-1.5">
        <label className="flex items-center gap-1.5 text-xs meta-text cursor-pointer mr-1" title="Select for export or a timed quiz">
          <input type="checkbox" checked={!!selected} onChange={() => onToggleSelect?.(q)} />
          Select
        </label>
        <DiffBadge level={q.difficulty} />
        <SubjectTag subject={q.subject} />
        <SubjectTag subject={q.chapter} />
        <span className={LIKELIHOOD_BADGE[q.likelihood_label] || 'badge-gray'} title="AI estimate of how likely this kind of question is to appear in the exam">
          Exam likelihood: {q.likelihood_label} ({q.exam_likelihood}%)
        </span>
        {q.syllabus_status === 'beyond_syllabus' && (
          <span className="badge-medium" title="This question goes beyond the syllabus. Useful for stretch practice, unlikely to appear as-is">Beyond syllabus</span>
        )}
        {q.repeat_count > 0 && (
          <span className="badge-medium" title="How many times the AI wrote this same (or a near-identical) question again for you">
            AI repeated this {q.repeat_count}×
          </span>
        )}
        {q.repeat_of_id && (
          <span className="badge-gray" title="This question repeats one you already have">Repeat of an earlier question</span>
        )}
        {verdict && <span className={`${verdict.cls} ml-auto`}>{verdict.text}</span>}
      </div>

      <QuestionText text={q.text} className="text-[0.95rem]" />

      <div className="flex flex-col gap-2">
        {q.options.map((opt, i) => (
          <button key={i} type="button" className={optionClass(i)} onClick={() => submit(i)} disabled={busy || !!result}>
            <span className="shrink-0 font-head font-bold meta-text">{OPTION_LETTERS[i] ?? i + 1}</span>
            <span className="body-text leading-[1.7]"><MathText text={opt} /></span>
          </button>
        ))}
      </div>

      {result && (
        <div className="rounded-xl border p-4 flex flex-col gap-2" style={{ borderColor: 'var(--border)' }}>
          <div className="text-sm heading-text">
            <span className="font-semibold">Correct answer: </span>
            {OPTION_LETTERS[result.correct_option] ?? result.correct_option + 1}
          </div>
          {result.explanation && <p className="text-sm body-text leading-[1.8]"><MathText text={result.explanation} /></p>}
          <div className="text-xs meta-text">Answer confidence: {q.answer_confidence}%{q.verified ? ' · double-checked' : ''}{result.attempted && result.seconds != null ? ` · Time taken: ${fmtSecs(result.seconds)}` : ''}</div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 pt-3 border-t" style={{ borderColor: 'var(--border)' }}>
        {!result && (
          <button className="btn btn-ghost btn-sm" onClick={() => submit(null)} disabled={busy}>Show answer</button>
        )}
        {result && (
          <button className="btn btn-ghost btn-sm" onClick={retry}>Try again</button>
        )}
        <div className="ml-auto flex items-center gap-2">
          <button className="btn btn-ghost btn-sm" onClick={report} disabled={reported}>
            {reported ? 'Reported' : 'Report'}
          </button>
          <button className="btn btn-ghost btn-sm" onClick={remove}>Remove</button>
        </div>
      </div>
    </div>
  )
}

export default function AiPractice() {
  const { token } = useAuth()
  const toast = useToast()

  const [options, setOptions] = useState(null)
  const [stats, setStats] = useState(null)
  const [blocked, setBlocked] = useState('')

  // Generator form
  const [subject, setSubject] = useState('')
  const [chapter, setChapter] = useState('')
  const [customTopic, setCustomTopic] = useState('')
  const [practiceMode, setPracticeMode] = useState('custom')
  const [exam, setExam] = useState('General practice')
  const [difficulty, setDifficulty] = useState('medium')
  const [count, setCount] = useState(5)
  const [focusWeak, setFocusWeak] = useState(false)
  const [avoidRepeats, setAvoidRepeats] = useState(true)
  const [generating, setGenerating] = useState(false)
  const [notes, setNotes] = useState([])

  // History list
  const [questions, setQuestions] = useState([])
  const today = ymd(new Date())
  const [practiceDate, setPracticeDate] = useState(today)
  const [listLoading, setListLoading] = useState(true)
  const [hasMore, setHasMore] = useState(false)
  const [diffFilter, setDiffFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [repeatFilter, setRepeatFilter] = useState('')
  const [reloadKey, setReloadKey] = useState(0)

  // Selection (for export + self-generated quiz). Holds the question
  // objects themselves so a selection survives filter changes.
  const [selected, setSelected] = useState(() => new Map())
  const [quizOpen, setQuizOpen] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportFormat, setExportFormat] = useState('pdf')
  const [exportAnswers, setExportAnswers] = useState(false)

  const toggleSelect = (q) => setSelected(prev => {
    const next = new Map(prev)
    if (next.has(q.id)) next.delete(q.id)
    else next.set(q.id, q)
    return next
  })
  const selectAllShown = () => setSelected(prev => {
    const next = new Map(prev)
    questions.forEach(q => next.set(q.id, q))
    return next
  })

  // Downloads the selected questions (or the whole practice set when none
  // are ticked) as a print-ready PDF / Word paper -- same builder the
  // admin Paper Builder export uses, see GET /student/ai/export.
  const exportQuestions = async () => {
    if (exporting) return
    setExporting(true)
    try {
      const ids = [...selected.keys()].sort((a, b) => a - b)
      const { blob, filename } = await api.exportStudentAiQuestions(token, { ids, format: exportFormat, answers: exportAnswers })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      toast('Question paper downloaded', 'success')
    } catch (e) {
      toast(e.message || 'Could not export the questions', 'error')
    } finally {
      setExporting(false)
    }
  }

  const loadStats = useCallback(() => {
    api.studentAiStats(token).then(setStats).catch(() => {})
  }, [token])

  const [sessionsKey, setSessionsKey] = useState(0)   // bump to reload the timed-quiz history

  // Options (subjects/chapters/quota) + stats, once.
  useEffect(() => {
    api.studentAiOptions(token)
      .then(o => {
        setOptions(o)
        setSubject(prev => prev || o.subjects[0]?.name || '')
        setCount(c => Math.min(c, o.max_per_request || 10))
      })
      .catch(e => {
        if (e.status === 403) setBlocked(e.message || 'AI Practice is only available to self-registered student accounts.')
        else setBlocked(e.message || 'Could not load AI Practice')
      })
    loadStats()
  }, [token, loadStats])

  const buildParams = useCallback((offset) => {
    const p = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset), status: statusFilter })
    if (diffFilter) p.set('difficulty', diffFilter)
    if (repeatFilter) p.set('repeats', repeatFilter)
    p.set('date', practiceDate)
    return `?${p}`
  }, [diffFilter, statusFilter, repeatFilter, practiceDate])

  // (Re)load the first page whenever a filter changes or a generate finishes.
  useEffect(() => {
    if (blocked) return
    let cancelled = false
    setListLoading(true)
    api.studentAiQuestions(token, buildParams(0))
      .then(rows => {
        if (cancelled) return
        setQuestions(rows)
        setHasMore(rows.length === PAGE_SIZE)
      })
      .catch(e => { if (!cancelled && e.status !== 403) toast(e.message || 'Could not load your questions', 'error') })
      .finally(() => { if (!cancelled) setListLoading(false) })
    return () => { cancelled = true }
  }, [token, buildParams, reloadKey, blocked]) // eslint-disable-line react-hooks/exhaustive-deps

  const loadMore = async () => {
    setListLoading(true)
    try {
      const rows = await api.studentAiQuestions(token, buildParams(questions.length))
      setQuestions(prev => [...prev, ...rows.filter(r => !prev.some(p => p.id === r.id))])
      setHasMore(rows.length === PAGE_SIZE)
    } catch (e) {
      toast(e.message || 'Could not load more questions', 'error')
    } finally {
      setListLoading(false)
    }
  }

  const chapters = useMemo(
    () => options?.subjects.find(s => s.name === subject)?.chapters ?? [],
    [options, subject]
  )
  const subjectOptions = useMemo(
    () => (options?.subjects ?? []).map(s => ({ value: s.name, label: s.name })),
    [options]
  )
  const chapterOptions = useMemo(
    () => [{ value: '', label: 'Whole subject (all chapters)' }, ...chapters.map(c => ({ value: c, label: c }))],
    [chapters]
  )
  const countOptions = useMemo(
    () => Array.from({ length: options?.max_per_request || 10 }, (_, i) => ({ value: i + 1, label: `${i + 1} question${i ? 's' : ''}` })),
    [options]
  )

  const quota = options?.quota
  const remaining = quota?.remaining ?? 0
  const overQuota = quota ? count > remaining : false

  const changeSubject = (name) => {
    setSubject(name)
    setChapter('')   // chapters differ per subject
  }

  const generate = async () => {
    if (generating) return
    setGenerating(true)
    setNotes([])
    try {
      const trimmedTopic = practiceMode === 'custom' ? customTopic.trim() : ''
      if (practiceMode === 'custom' && !trimmedTopic) {
        toast('Enter a topic, subject, or prompt first', 'error')
        setGenerating(false)
        return
      }
      const res = await api.generateStudentAi(token, {
        exam,
        subject: practiceMode === 'custom' ? (exam === 'NEET-UG' ? (subject || 'General') : exam) : subject,
        difficulty,
        chapter: trimmedTopic ? null : (chapter || null),
        custom_topic: trimmedTopic || null,
        count,
        focus_weak_areas: focusWeak && !chapter && !trimmedTopic,
        avoid_repeats: avoidRepeats,
      })
      setOptions(o => ({ ...o, quota: res.quota }))
      const extra = []
      if (res.generated_count < res.requested_count) {
        extra.push(`Generated ${res.generated_count} of ${res.requested_count} · ${res.dropped_count} didn't pass the quality checks.`)
      }
      setNotes([...(res.notes || []), ...extra])
      // Jump back to the unfiltered list so the new questions are visible.
      setDiffFilter('')
      setStatusFilter('all')
      setRepeatFilter('')
      setReloadKey(k => k + 1)
      loadStats()
      toast(`${res.generated_count} new question${res.generated_count === 1 ? '' : 's'} ready`, 'success')
    } catch (e) {
      toast(e.message || 'Could not generate questions', 'error')
      // A 429 means the local quota view is stale -- refresh it.
      if (e.status === 429) api.studentAiOptions(token).then(setOptions).catch(() => {})
    } finally {
      setGenerating(false)
    }
  }

  const handleDeleted = (id) => {
    setQuestions(prev => prev.filter(q => q.id !== id))
    setSelected(prev => {
      if (!prev.has(id)) return prev
      const next = new Map(prev)
      next.delete(id)
      return next
    })
    loadStats()
  }

  if (blocked) {
    return (
      <div className="page-wrap">
        <EmptyState icon="🔒" title="AI Practice isn't available for this account" sub={blocked} />
      </div>
    )
  }
  if (!options) return <Loading />

  const diffMeta = options.difficulties || []

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">AI Practice</h1>
        <p className="page-sub">Practice any subject, course topic, or custom prompt with AI-generated questions tailored to your difficulty level.</p>
      </div>

      {/* Overview */}
      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4 fade-up-1">
        <div className="surface p-5 flex items-center gap-4">
          <span className="icon-chip" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
              <circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" />
            </svg>
          </span>
          <div className="min-w-0">
            <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">Questions left today</div>
            <div className="font-head font-extrabold text-2xl leading-tight heading-text">{quota.remaining}</div>
            <div className="text-xs meta-text truncate">{quota.used} of {quota.daily_limit} used in the last 24h</div>
          </div>
        </div>
        <div className="surface p-5 flex items-center gap-4">
          <span className="icon-chip" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
              <rect x="5" y="4" width="14" height="17" rx="2" /><path d="M9 4.5V3h6v1.5M9 10h6M9 14h6M9 18h3" />
            </svg>
          </span>
          <div className="min-w-0">
            <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">Generated</div>
            <div className="font-head font-extrabold text-2xl leading-tight heading-text">{stats?.generated ?? '—'}</div>
            <div className="text-xs meta-text truncate">in your practice set</div>
          </div>
        </div>
        <div className="surface p-5 flex items-center gap-4">
          <span className="icon-chip" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
              <path d="M4 19V5M4 19h16" /><path d="m7 15 4-4 3 2 5-6" />
            </svg>
          </span>
          <div className="min-w-0">
            <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">Accuracy</div>
            <div className="font-head font-extrabold text-2xl leading-tight heading-text">
              {stats?.overall?.accuracy != null ? (
                <>
                  {stats.overall.accuracy}
                  <span className="text-base font-semibold meta-text ml-0.5">%</span>
                </>
              ) : '—'}
            </div>
            <div className="text-xs meta-text truncate">{stats ? `${stats.overall.correct} of ${stats.overall.attempted} attempted` : 'Answer questions to track'}</div>
          </div>
        </div>
      </section>

      {/* Generator */}
      <section className="surface p-5 flex flex-col gap-4 fade-up-1">
        <h2 className="font-head font-bold text-base heading-text">Generate questions</h2>

        <div>
          <Select
            label="Exam"
            value={exam}
            options={(options?.exams || [{ value: 'General practice', label: 'Any other exam or subject' }, { value: 'NEET-UG', label: 'NEET-UG' }]).map(e => ({ value: e.value, label: e.label }))}
            onChange={v => { setExam(v); if (v !== 'NEET-UG') setPracticeMode('custom') }}
            disabled={generating}
          />
        </div>

        <div className="flex flex-col gap-3 rounded-2xl border border-[var(--border2)] bg-[var(--bg3)]/40 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide meta-text">What do you want to practice?</span>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => setPracticeMode('custom')}
                disabled={generating}
                className={`btn btn-sm ${practiceMode === 'custom' ? 'btn-primary' : 'btn-ghost'}`}
              >
                Custom Topic / Prompt
              </button>
              {exam === 'NEET-UG' && <button
                type="button"
                onClick={() => setPracticeMode('course')}
                disabled={generating}
                className={`btn btn-sm ${practiceMode === 'course' ? 'btn-primary' : 'btn-ghost'}`}
              >
                NEET Syllabus
              </button>}
            </div>
          </div>

          {practiceMode === 'custom' ? (
            <div className="input-group !mb-0">
              <label className="input-label">Enter any topic, course subject, keyword, or prompt</label>
              <input
                type="text"
                className="input"
                placeholder="e.g. Thermodynamics, Indian Polity, SQL Joins, Quantitative Aptitude, React Hooks..."
                value={customTopic}
                onChange={e => setCustomTopic(e.target.value)}
                disabled={generating}
              />
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Select label="Subject" value={subject} options={subjectOptions} onChange={changeSubject} disabled={generating} />
              <Select label={chapters.length ? `Topic / Chapter (optional) · ${chapters.length} available` : 'Topic / Chapter (optional)'} value={chapter} options={chapterOptions} onChange={setChapter} disabled={generating} />
            </div>
          )}
        </div>

        <div>
          <label className="input-label">Difficulty</label>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {diffMeta.map(d => {
              const selected = difficulty === d.level
              return (
                <button
                  key={d.level}
                  type="button"
                  onClick={() => setDifficulty(d.level)}
                  disabled={generating}
                  className={`w-full text-left rounded-2xl p-4 transition-all duration-200 ${
                    selected
                      ? 'border-2 border-[var(--accent)] bg-[var(--accent-dim)] shadow-sm'
                      : 'border border-[var(--border2)] bg-[var(--card)] hover:border-[var(--accent)]/50 hover:bg-[var(--bg3)]/50'
                  }`}
                >
                  <div className={`text-sm font-head font-bold ${selected ? 'text-[var(--accent)]' : 'heading-text'}`}>{d.label}</div>
                  <div className="text-xs meta-text mt-1 leading-relaxed">{d.description}</div>
                </button>
              )
            })}
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 items-end">
          <Select label="How many" value={count} options={countOptions} onChange={setCount} disabled={generating} />
          <label className={`flex items-center gap-2 text-sm body-text ${chapter ? 'opacity-50' : 'cursor-pointer'}`}>
            <input
              type="checkbox"
              checked={focusWeak && !chapter}
              onChange={e => setFocusWeak(e.target.checked)}
              disabled={!!chapter || generating}
            />
            Focus on my weak chapters
          </label>
          <label className="flex items-center gap-2 text-sm body-text cursor-pointer" title="Skip any question the AI has already written for you (even reworded). Skipped repeats are counted on the original question.">
            <input
              type="checkbox"
              checked={avoidRepeats}
              onChange={e => setAvoidRepeats(e.target.checked)}
              disabled={generating}
            />
            Avoid repeated questions
          </label>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button className="btn btn-primary" onClick={generate} disabled={generating || !subject || overQuota || remaining <= 0}>
            {generating ? <><Spinner sm /> Generating…</> : 'Generate'}
          </button>
          {generating && <span className="text-xs meta-text">Writing and double-checking each question. This can take up to a minute.</span>}
          {!generating && remaining <= 0 && <span className="text-xs meta-text">Daily limit reached. It frees up gradually over the next 24 hours.</span>}
          {!generating && remaining > 0 && overQuota && <span className="text-xs meta-text">Only {remaining} question{remaining === 1 ? '' : 's'} left today. Pick a smaller number.</span>}
        </div>

        {notes.length > 0 && (
          <ul className="flex flex-col gap-1.5">
            {notes.map((n, i) => (
              <li key={i} className="text-sm body-text flex gap-2">
                <span className="shrink-0" style={{ color: 'var(--accent)' }}>›</span>
                <span>{n}</span>
              </li>
            ))}
          </ul>
        )}

        <p className="text-xs meta-text">{options.disclaimer}</p>
      </section>

      {/* Stats breakdown */}
      {stats?.overall?.attempted > 0 && (
        <>
          <section className="fade-up-2">
            <h2 className="font-head font-bold text-lg heading-text mb-4">Accuracy by difficulty</h2>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              {stats.by_difficulty.map(d => (
                <StatRow key={d.level} label={d.level} accuracy={d.accuracy} attempted={d.attempted} correct={d.correct} />
              ))}
            </div>
            {stats.by_exam_likelihood.length > 0 && (
              <>
                <h3 className="text-xs font-semibold uppercase tracking-wider meta-text mt-5 mb-3">Accuracy by exam relevance</h3>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  {stats.by_exam_likelihood.map(l => (
                    <StatRow key={l.label} label={`${l.label} relevance`} accuracy={l.accuracy} attempted={l.attempted} correct={l.correct} />
                  ))}
                </div>
              </>
            )}
            {stats.by_subject.filter(s => s.subject !== 'General').length > 0 && (
              <>
                <h3 className="text-xs font-semibold uppercase tracking-wider meta-text mt-5 mb-3">Accuracy by subject or topic</h3>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                  {stats.by_subject.filter(s => s.subject !== 'General').map(s => (
                    <StatRow key={s.subject} label={s.subject} accuracy={s.accuracy} attempted={s.attempted} correct={s.correct} />
                  ))}
                </div>
              </>
            )}
          </section>

          {stats.time && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">Time spent</h2>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div className="surface p-5 flex items-center gap-4">
                  <span className="icon-chip" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
                      <circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" />
                    </svg>
                  </span>
                  <div className="min-w-0">
                    <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">Avg time per question</div>
                    <div className="font-head font-extrabold text-2xl leading-tight heading-text">{fmtSecs(stats.time.avg_seconds)}</div>
                    <div className="text-xs meta-text truncate">across {stats.time.tracked} timed answers</div>
                  </div>
                </div>
                <div className="surface p-5 flex items-center gap-4">
                  <span className="icon-chip" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
                      <circle cx="12" cy="12" r="9" /><path d="m8.5 12.5 2.5 2.5 4.5-5" />
                    </svg>
                  </span>
                  <div className="min-w-0">
                    <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">When you get it right</div>
                    <div className="font-head font-extrabold text-2xl leading-tight heading-text">{fmtSecs(stats.time.avg_correct_seconds)}</div>
                    <div className="text-xs meta-text truncate">average time</div>
                  </div>
                </div>
                <div className="surface p-5 flex items-center gap-4">
                  <span className="icon-chip" aria-hidden="true">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
                      <circle cx="12" cy="12" r="9" /><path d="m15 9-6 6M9 9l6 6" />
                    </svg>
                  </span>
                  <div className="min-w-0">
                    <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">When you get it wrong</div>
                    <div className="font-head font-extrabold text-2xl leading-tight heading-text">{fmtSecs(stats.time.avg_wrong_seconds)}</div>
                    <div className="text-xs meta-text truncate">average time</div>
                  </div>
                </div>
              </div>
              {speedInsight(stats.time) && (
                <p className="text-sm body-text mt-3">{speedInsight(stats.time)}</p>
              )}
              {(stats.time.by_difficulty.length > 0 || stats.time.by_subject.length > 0) && (
                <>
                <h3 className="text-xs font-semibold uppercase tracking-wider meta-text mt-5 -mb-1">Average time per question</h3>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mt-3">
                  {stats.time.by_difficulty.map(d => (
                    <div key={d.level} className="surface p-4 flex justify-between items-center gap-2">
                      <span className="text-sm font-semibold heading-text capitalize">{d.level}</span>
                      <span className="text-sm body-text">{fmtSecs(d.avg_seconds)} <span className="text-xs meta-text">avg · {d.attempted} q</span></span>
                    </div>
                  ))}
                  {stats.time.by_subject.filter(s => s.subject !== 'General').map(s => (
                    <div key={s.subject} className="surface p-4 flex justify-between items-center gap-2">
                      <span className="text-sm font-semibold heading-text">{s.subject}</span>
                      <span className="text-sm body-text">{fmtSecs(s.avg_seconds)} <span className="text-xs meta-text">avg · {s.attempted} q</span></span>
                    </div>
                  ))}
                </div>
                </>
              )}
              {stats.time.slowest_chapters.length > 0 && (
                <>
                  <h2 className="font-head font-bold text-lg heading-text mt-6 mb-4">Slowest topics</h2>
                  <div className="surface p-0 overflow-hidden">
                    <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Chapter</th>
                          <th>Subject</th>
                          <th>Attempted</th>
                          <th>Avg time</th>
                          <th>Accuracy</th>
                        </tr>
                      </thead>
                      <tbody>
                        {stats.time.slowest_chapters.map(c => {
                          const acc = c.accuracy
                          const accCls = acc == null
                            ? 'meta-text'
                            : acc >= 80
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : acc >= 60
                                ? 'text-indigo-600 dark:text-indigo-400'
                                : 'text-amber-600 dark:text-amber-400'
                          return (
                            <tr key={`${c.subject}-${c.chapter}`}>
                              <td className="font-semibold heading-text">{c.chapter}</td>
                              <td>
                                <span className="inline-flex items-center rounded-full border border-[var(--border2)] bg-[var(--bg3)]/70 px-2.5 py-0.5 text-xs font-medium body-text">
                                  {c.subject}
                                </span>
                              </td>
                              <td className="font-medium body-text">{c.attempted} <span className="text-xs meta-text">q</span></td>
                              <td className="font-head font-bold heading-text">{fmtSecs(c.avg_seconds)}</td>
                              <td>
                                <span className={`font-head font-extrabold ${accCls}`}>
                                  {acc != null ? `${acc}%` : '—'}
                                </span>
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>
                  </div>
                </>
              )}
            </section>
          )}

          {stats.weak_chapters.length > 0 && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">Chapters to revisit</h2>
              <div className="card !p-0">
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr><th>Chapter</th><th>Subject</th><th>Attempted</th><th>Accuracy</th></tr>
                    </thead>
                    <tbody>
                      {stats.weak_chapters.map(w => (
                        <tr key={`${w.subject}-${w.chapter}`}>
                          <td className="font-medium">{w.chapter}</td>
                          <td>{w.subject}</td>
                          <td>{w.attempted}</td>
                          <td>{w.accuracy != null ? `${w.accuracy}%` : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          )}
        </>
      )}

      {/* Past timed quizzes (also listed on My Results) */}
      <AiQuizHistory refreshKey={sessionsKey} />

      <WrittenPractice token={token} toast={toast} exam={exam} date={practiceDate} today={today} />

      <PracticeCalendar token={token} selected={practiceDate} onSelect={setPracticeDate} />

      {/* Question list */}
      <section className="fade-up-2 flex flex-col gap-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="font-head font-bold text-lg heading-text">Your questions</h2>
            <p className="text-xs meta-text mt-1">{practiceDate === today ? "Today's questions. A new list starts every day." : `Questions from ${practiceDate}`}</p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Select value={statusFilter} options={STATUS_FILTERS} onChange={setStatusFilter} className="min-w-[11rem]" />
            <Select value={diffFilter} options={DIFF_FILTERS} onChange={setDiffFilter} className="min-w-[10rem]" />
            <Select value={repeatFilter} options={REPEAT_FILTERS} onChange={setRepeatFilter} className="min-w-[10rem]" />
          </div>
        </div>

        {questions.length > 0 && (
          <div className="surface p-3 flex flex-wrap items-center gap-3">
            <span className="text-sm body-text">{selected.size} selected</span>
            <button className="btn btn-ghost btn-sm" onClick={selectAllShown}>Select all shown</button>
            <button className="btn btn-ghost btn-sm" onClick={() => setSelected(new Map())} disabled={selected.size === 0}>Clear</button>
            <div className="ml-auto flex flex-wrap items-center gap-3">
              <label className="flex items-center gap-2 text-sm body-text cursor-pointer">
                <input type="checkbox" checked={exportAnswers} onChange={e => setExportAnswers(e.target.checked)} />
                Include answer key
              </label>
              <Select
                value={exportFormat}
                options={[{ value: 'pdf', label: 'PDF' }, { value: 'docx', label: 'Word (.docx)' }]}
                onChange={setExportFormat}
                className="min-w-[8.5rem]"
              />
              <button className="btn btn-ghost btn-sm" onClick={exportQuestions} disabled={exporting}>
                {exporting ? <Spinner sm /> : selected.size ? `Export ${selected.size} selected` : 'Export all'}
              </button>
              <button className="btn btn-primary btn-sm" onClick={() => setQuizOpen(true)} disabled={selected.size === 0}>
                ⏱ Take as timed quiz
              </button>
            </div>
          </div>
        )}

        {listLoading && questions.length === 0 ? (
          <Loading />
        ) : questions.length === 0 ? (
          <EmptyState
            icon="🧠"
            title={statusFilter === 'all' && !diffFilter ? 'No questions yet' : 'Nothing matches these filters'}
            sub={statusFilter === 'all' && !diffFilter ? 'Pick a subject and difficulty above, then hit Generate.' : 'Try a different filter, or generate more questions.'}
          />
        ) : (
          <>
            <div className="flex flex-col gap-4">
              {questions.map(q => (
                <CollapsibleQuestion key={q.id} q={q}>
                  <QuestionCard
                    q={q}
                    token={token}
                    toast={toast}
                    onAnswered={loadStats}
                    onDeleted={handleDeleted}
                    selected={selected.has(q.id)}
                    onToggleSelect={toggleSelect}
                  />
                </CollapsibleQuestion>
              ))}
            </div>
            {hasMore && (
              <div className="flex justify-center">
                <button className="btn btn-ghost" onClick={loadMore} disabled={listLoading}>
                  {listLoading ? <Spinner sm /> : 'Load more'}
                </button>
              </div>
            )}
          </>
        )}
      </section>

      {quizOpen && (
        <SelfQuiz
          preselected={[...selected.values()].sort((a, b) => a.id - b.id)}
          onClose={(finished) => {
            setQuizOpen(false)
            if (finished) {
              setReloadKey(k => k + 1)
              loadStats()
              setSessionsKey(k => k + 1)
            }
          }}
        />
      )}
    </div>
  )
}
