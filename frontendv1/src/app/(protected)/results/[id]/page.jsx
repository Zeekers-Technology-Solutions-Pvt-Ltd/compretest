'use client'

import { useEffect, useMemo, useState } from 'react'
import { useParams, useRouter } from 'next/navigation'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { Loading } from '../../../../components/Shared'
import QuestionText from '../../../../components/QuestionText'
import ErrorBoundary from '../../../../components/ErrorBoundary'
import { AnswerReview, gradeStatus, QuestionImage } from '../../../../components/QuestionAnswer'
import EmojiIcon from '@/components/EmojiIcon'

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
// Jump-grid colouring (classes defined in globals.css next to .q-dot).
const DOT_CLASS = {
  correct: 'answered',
  wrong: 'is-wrong',
  partial: 'is-partial',
  skipped: '',
  pending: 'is-partial',
}
const FILTERS = [
  { key: 'all', label: 'All' },
  { key: 'wrong', label: 'Wrong' },
  { key: 'skipped', label: 'Skipped' },
  { key: 'correct', label: 'Correct' },
  { key: 'partial', label: 'Partial' },
  { key: 'pending', label: 'Pending' },
]

// A 180-question NEET review used to render every card at once (slow, and
// no way to find the wrong ones). Cards now load in pages of this size.
const PAGE = 20

export default function Result() {
  const { id } = useParams()
  const { token } = useAuth()
  const router = useRouter()
  const [data, setData]     = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]   = useState('')
  const [filter, setFilter] = useState('all')
  const [visible, setVisible] = useState(PAGE)
  const [showJump, setShowJump] = useState(false)
  const [pendingJump, setPendingJump] = useState(null)

  useEffect(() => {
    api.resultDetail(token, id)
      .then(setData)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }, [id])

  // One row per question with its review status. When the admin hides
  // correct answers (show_answers off) only skipped/pending are shown --
  // same rule the per-card badge always used.
  const rows = useMemo(() => {
    if (!data || !Array.isArray(data.questions)) return []
    return data.questions.map((q, i) => {
      const chosen = data.answers?.[q.id]
      const rawStatus = data.answer_status?.[String(q.id)] ?? gradeStatus(q, chosen)
      const status = data.show_answers
        ? rawStatus
        : (rawStatus === 'skipped' || rawStatus === 'pending') ? rawStatus : null
      return { q, i, chosen, status }
    })
  }, [data])

  const counts = useMemo(() => {
    const c = { all: rows.length }
    for (const r of rows) if (r.status) c[r.status] = (c[r.status] || 0) + 1
    return c
  }, [rows])

  const filtered = useMemo(
    () => (filter === 'all' ? rows : rows.filter(r => r.status === filter)),
    [rows, filter]
  )

  // Scroll to a card once it has actually been rendered (the target may sit
  // beyond the currently loaded page, so we widen `visible` first).
  useEffect(() => {
    if (pendingJump == null) return
    const el = document.getElementById(`rq-${pendingJump}`)
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' })
      setPendingJump(null)
    }
  }, [pendingJump, visible, filter])

  if (loading) return <Loading />

  if (error || !data) return (
    <div className="page-wrap">
      <div className="glass-panel text-center p-12">
        <div className="text-3xl mb-4"><EmojiIcon value="❌" /></div>
        <h2 className="font-head font-bold mb-2">Result not found</h2>
        <p className="text-white/40 mb-6">{error}</p>
        <button className="btn btn-ghost" onClick={() => router.push('/results')}>← Back to Results</button>
      </div>
    </div>
  )

  const pct = data.total > 0 ? Math.round((data.score / data.total) * 100) : 0
  const grade = pct >= 80 ? { label: 'Excellent!', color: '#059669',  emoji: '🏆' }
    : pct >= 60          ? { label: 'Good Job!',   color: '#4f46e5',    emoji: '👍' }
    : pct >= 40          ? { label: 'Keep Trying',  color: '#d97706', emoji: '💪' }
    :                      { label: 'Needs Work',   color: '#dc2626',    emoji: '📚' }

  const shown = filtered.slice(0, visible)
  const remaining = filtered.length - shown.length
  const availableFilters = FILTERS.filter(f => f.key === 'all' || counts[f.key] > 0)

  const changeFilter = (key) => {
    setFilter(key)
    setVisible(PAGE)
  }

  const jumpTo = (index) => {
    // Show everything up to the target so its card exists, then scroll.
    setFilter('all')
    setVisible(v => Math.max(v, index + PAGE))
    setPendingJump(index)
    setShowJump(false)
  }

  return (
    <div className="page-wrap max-w-[760px]">

      {/* ── Score hero ── */}
      <div className="surface fade-up text-center p-6 sm:p-10 mb-8">
        <div className="text-4xl mb-2"><EmojiIcon value={grade.emoji} size="1.2em" /></div>
        <div className="font-head text-2xl font-extrabold mb-1" style={{ color: grade.color }}>
          {grade.label}
        </div>
        <div className="flex justify-center my-6">
          <div className="score-ring" style={{ borderColor: grade.color, boxShadow: `0 0 32px ${grade.color}45`, background: 'var(--bg3)' }}>
            <div className="score-num" style={{ color: grade.color }}>{pct}%</div>
            <div className="score-label font-semibold">score</div>
          </div>
        </div>
        <div className="body-text text-base font-medium">
          You scored <b className="heading-text">{data.score}</b> out of <b className="heading-text">{data.total}</b> questions
        </div>
        {data.show_results && data.max_points > 0 && (
          <div className="mt-1.5 text-sm body-text">
            Marks: <b className="heading-text">{data.obtained_points}</b> / {data.max_points}
          </div>
        )}
        {data.percentile != null && (
          <div className="mt-3 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full bg-[var(--accent-dim)] border border-[var(--accent)]/30 text-sm">
            <span className="body-text">You scored better than</span>
            <span className="font-head font-extrabold text-[var(--accent)]">{data.percentile}%</span>
            <span className="body-text">of test-takers</span>
          </div>
        )}
        <div className="mt-2.5 text-xs meta-text">
          Submitted: {new Date(data.submitted_at).toLocaleString()}
        </div>

        <div className="mt-6 flex flex-col sm:flex-row gap-2 justify-center">
          <button className="btn btn-ghost btn-sm" onClick={() => router.push('/results')}>← All Results</button>
          <button className="btn btn-ghost btn-sm" onClick={() => router.push('/analysis')}>My Analysis</button>
          <button className="btn btn-primary btn-sm" onClick={() => router.push('/quizzes')}>Take Another Quiz</button>
        </div>
      </div>

      {Array.isArray(data.questions) && data.questions.length > 0 && (
      <div className="fade-up-1 mb-4">
        <h2 className="font-head font-bold mb-3 heading-text">Question Review</h2>

        {/* Sticky toolbar: solid filled surface in both dark and light mode */}
        <div className="rounded-3xl border border-[var(--accent)]/40 bg-[var(--bg2)] p-3 mb-4 sticky top-2 z-30 shadow-2xl">
          <div className="flex items-center gap-2">
            <div className="flex flex-1 gap-2 overflow-x-auto pb-0.5 sidebar-nav-scroll">
              {availableFilters.map(f => {
                const isActive = filter === f.key
                return (
                  <button
                    key={f.key}
                    type="button"
                    onClick={() => changeFilter(f.key)}
                    className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all border shrink-0 ${
                      isActive
                        ? 'border-[var(--accent)] bg-[var(--accent-dim)] text-[var(--accent)] shadow-sm'
                        : 'border-[var(--border)] bg-[var(--bg3)] text-[var(--text2)] hover:text-[var(--text)] hover:border-[var(--border2)]'
                    }`}
                  >
                    <span>{f.label}</span>
                    <span className="opacity-80">{counts[f.key] || 0}</span>
                  </button>
                )
              })}
            </div>
            <button
              type="button"
              onClick={() => setShowJump(v => !v)}
              aria-expanded={showJump}
              className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all border shrink-0 ${
                showJump
                  ? 'border-[var(--accent)] bg-[var(--accent-dim)] text-[var(--accent)]'
                  : 'border-[var(--border2)] bg-[var(--bg3)] text-[var(--text)] hover:border-[var(--accent)]/50'
              }`}
            >
              {showJump ? '✕ Close' : '# Jump to'}
            </button>
          </div>

          {showJump && (
            <div className="mt-3 max-h-48 overflow-y-auto pr-1 sidebar-nav-scroll">
              <div className="q-nav">
                {rows.map(r => (
                  <button
                    key={r.q.id}
                    type="button"
                    className={`q-dot ${DOT_CLASS[r.status] || ''}`}
                    onClick={() => jumpTo(r.i)}
                    aria-label={`Question ${r.i + 1}${r.status ? `, ${r.status}` : ''}`}
                  >
                    {r.i + 1}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>

        <div className="flex flex-col gap-4">
          {shown.map(({ q, i, chosen, status }) => (
              <ErrorBoundary key={q.id} resetKey={q.id} fallback={
                <div id={`rq-${i}`} className="glass-panel p-6 scroll-mt-24">
                  <span className="text-[0.8rem] text-white/40 font-semibold">Q{i + 1}</span>
                  <div className="text-white/40 text-sm mt-2">This question couldn't be displayed.</div>
                </div>
              }>
              <div id={`rq-${i}`} className="glass-panel p-6 scroll-mt-24">
                <div className="flex justify-between items-center mb-3">
                  <div className="flex items-center gap-2.5">
                    <span className="text-[0.8rem] text-white/40 font-semibold">Q{i + 1}</span>
                    {q.year && (
                      <span className="text-[0.68rem] font-semibold px-1.5 py-0.5 rounded bg-accent-400/10 text-accent-400">{q.year}</span>
                    )}
                  </div>
                  {status && (
                    <span className={`text-xs font-bold ${STATUS_CLASS[status]}`}>
                      {STATUS_LABEL[status]}
                    </span>
                  )}
                </div>

                <div className="mb-3.5">
                  <QuestionText text={q.text} />
                </div>
                <QuestionImage src={q.image_url} />

                <AnswerReview q={q} given={chosen} showAnswers={!!data.show_answers} />

                {q.explanation && (
                  <div className="mt-3.5 p-3 bg-white/[0.04] rounded-xl text-[0.85rem] text-white/60 border-l-[3px] border-accent-400 leading-relaxed">
                    {q.explanation}
                  </div>
                )}
              </div>
              </ErrorBoundary>
          ))}

          {filtered.length === 0 && (
            <div className="glass-panel p-8 text-center text-white/40 text-sm">
              No questions in this filter.
            </div>
          )}

          {remaining > 0 && (
            <div className="flex flex-col sm:flex-row gap-2 justify-center">
              <button className="btn btn-ghost" onClick={() => setVisible(v => v + PAGE)}>
                Show next {Math.min(PAGE, remaining)} ({remaining} more)
              </button>
              {remaining > PAGE && (
                <button className="btn btn-ghost" onClick={() => setVisible(filtered.length)}>
                  Show all
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      )}

      <div className="flex flex-col sm:flex-row gap-2 fade-up-2 mt-6">
        <button className="btn btn-ghost"   onClick={() => router.push('/results')}>← All Results</button>
        <button className="btn btn-primary" onClick={() => router.push('/quizzes')}>Take Another Quiz</button>
      </div>
    </div>
  )
}
