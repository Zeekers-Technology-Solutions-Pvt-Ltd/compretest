'use client'

// Self-generated quiz session -- a student picks some of their own AI
// practice questions and takes them as a timed test (pick -> setup ->
// run -> result). Used from both the AI Practice page (with the
// questions already ticked there) and the Quizzes page (starts at the
// picker).
//
// No new backend: when the session is submitted, every question is sent
// through the existing POST /student/ai/questions/{id}/answer endpoint
// (api.answerStudentAiQuestion), which records the attempt for My
// Analysis / AI Practice stats and returns the correct option +
// explanation. Nothing about the answer key is shown before then.
//
// Marking follows NEET: +4 correct, -1 wrong (optional), 0 unattempted.

import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { Loading, EmptyState, Spinner, Select, DiffBadge, SubjectTag } from './Shared'
import QuestionText, { MathText } from './QuestionText'
import { appConfirm, appPrompt } from '@/components/AppDialog'

const LETTERS = ['A', 'B', 'C', 'D', 'E', 'F']
const MARK_CORRECT = 4
const MARK_WRONG = 1
const MAX_PICK = 100
const SAVE_BATCH = 8

const DIFF_FILTERS = [
  { value: '', label: 'Any difficulty' },
  { value: 'easy', label: 'Easy' },
  { value: 'medium', label: 'Medium' },
  { value: 'hard', label: 'Hard' },
]
const STATUS_FILTERS = [
  { value: 'all', label: 'All questions' },
  { value: 'unattempted', label: 'Not attempted' },
  { value: 'wrong', label: 'Answered wrong' },
  { value: 'correct', label: 'Answered correctly' },
]

function clock(sec) {
  const s = Math.max(0, Math.round(sec))
  const m = Math.floor(s / 60)
  return `${String(m).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

// ── 1. Pick questions ──────────────────────────────────────────────────
function PickStage({ token, toast, onNext, onCancel }) {
  const [pool, setPool] = useState(null)
  const [blocked, setBlocked] = useState('')
  const [diff, setDiff] = useState('')
  const [status, setStatus] = useState('all')
  const [picked, setPicked] = useState(() => new Map())

  useEffect(() => {
    let cancelled = false
    setPool(null)
    const p = new URLSearchParams({ limit: String(MAX_PICK), offset: '0', status })
    if (diff) p.set('difficulty', diff)
    api.studentAiQuestions(token, `?${p}`)
      .then(rows => { if (!cancelled) setPool(rows) })
      .catch(e => {
        if (cancelled) return
        if (e.status === 403) setBlocked(e.message || 'Self-generated quizzes are only available to self-registered student accounts.')
        else { toast(e.message || 'Could not load your questions', 'error'); setPool([]) }
      })
    return () => { cancelled = true }
  }, [token, diff, status]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (q) => setPicked(prev => {
    const next = new Map(prev)
    if (next.has(q.id)) next.delete(q.id)
    else if (next.size < MAX_PICK) next.set(q.id, q)
    return next
  })
  const selectVisible = () => setPicked(prev => {
    const next = new Map(prev)
    for (const q of pool || []) { if (next.size < MAX_PICK) next.set(q.id, q) }
    return next
  })

  if (blocked) {
    return (
      <div className="sheet-body">
        <EmptyState icon="🔒" title="Not available for this account" sub={blocked} />
      </div>
    )
  }

  return (
    <>
      <div className="sheet-body flex flex-col gap-4">
        <p className="text-sm body-text">
          Pick the AI-generated questions you want in your quiz (up to {MAX_PICK}). You&apos;ll answer them against a timer, and see your score and explanations at the end.
        </p>
        <div className="flex flex-wrap gap-3">
          <Select value={status} options={STATUS_FILTERS} onChange={setStatus} className="min-w-[11rem]" />
          <Select value={diff} options={DIFF_FILTERS} onChange={setDiff} className="min-w-[10rem]" />
          <button className="btn btn-ghost btn-sm" onClick={selectVisible} disabled={!pool?.length}>Select all shown</button>
          <button className="btn btn-ghost btn-sm" onClick={() => setPicked(new Map())} disabled={picked.size === 0}>Clear</button>
        </div>

        {pool === null ? <Loading /> : pool.length === 0 ? (
          <EmptyState icon="🧠" title="No questions here" sub="Generate some on the AI Practice page first, or change the filters." />
        ) : (
          <div className="flex flex-col gap-2">
            {pool.map(q => {
              const on = picked.has(q.id)
              return (
                <label
                  key={q.id}
                  className={`flex items-start gap-3 rounded-xl border p-3 cursor-pointer transition-all duration-150 ${on ? 'border-accent-400/60 bg-white/[0.08]' : 'border-white/10 bg-white/[0.03] hover:bg-white/[0.06]'}`}
                >
                  <input type="checkbox" className="mt-1" checked={on} onChange={() => toggle(q)} />
                  <div className="flex-1 min-w-0 flex flex-col gap-1.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <DiffBadge level={q.difficulty} />
                      <SubjectTag subject={q.subject} />
                      <SubjectTag subject={q.chapter} />
                    </div>
                    <div className="text-sm body-text leading-[1.6] line-clamp-3"><MathText text={q.text} /></div>
                  </div>
                </label>
              )
            })}
          </div>
        )}
      </div>
      <div className="sheet-footer">
        <button className="btn btn-ghost" onClick={onCancel}>Cancel</button>
        <button className="btn btn-primary" disabled={picked.size === 0} onClick={() => onNext([...picked.values()])}>
          Continue with {picked.size} question{picked.size === 1 ? '' : 's'} →
        </button>
      </div>
    </>
  )
}

// ── 2. Setup (duration + marking) ──────────────────────────────────────
function SetupStage({ questions, onStart, onBack }) {
  const n = questions.length
  const durationOptions = useMemo(() => {
    const set = new Set([Math.ceil(n * 0.75), n, Math.ceil(n * 1.5), n * 2].map(v => Math.max(1, v)))
    return [...set].sort((a, b) => a - b).map(v => ({ value: v, label: `${v} minute${v === 1 ? '' : 's'}` }))
  }, [n])
  const [minutes, setMinutes] = useState(Math.max(1, n))
  const [negative, setNegative] = useState(true)

  return (
    <>
      <div className="sheet-body flex flex-col gap-4">
        <div className="surface p-4 flex flex-col gap-1">
          <div className="text-sm font-semibold heading-text">{n} question{n === 1 ? '' : 's'} selected</div>
          <div className="text-xs meta-text">
            {[...new Set(questions.map(q => q.subject))].join(' · ')}
          </div>
        </div>
        <Select label="Time allowed" value={minutes} options={durationOptions} onChange={v => setMinutes(Number(v))} />
        <label className="flex items-center gap-2 text-sm body-text cursor-pointer">
          <input type="checkbox" checked={negative} onChange={e => setNegative(e.target.checked)} />
          Negative marking: +{MARK_CORRECT} correct, −{MARK_WRONG} wrong
        </label>
        <ul className="text-xs meta-text flex flex-col gap-1">
          <li>› The timer starts when you press Start. When it hits zero the quiz is submitted automatically.</li>
          <li>› Answers and explanations stay hidden until you submit.</li>
          <li>› Your answers are saved to your AI Practice history and analysis.</li>
        </ul>
      </div>
      <div className="sheet-footer">
        <button className="btn btn-ghost" onClick={onBack}>Back</button>
        <button className="btn btn-primary" onClick={() => onStart({ minutes, negative })}>Start quiz</button>
      </div>
    </>
  )
}

// ── 3. Run the timed session ───────────────────────────────────────────
function RunStage({ token, questions, minutes, negative, onDone }) {
  const toast = useToast()
  const [idx, setIdx] = useState(0)
  const [answers, setAnswers] = useState({})
  const [left, setLeft] = useState(minutes * 60)
  const [submitting, setSubmitting] = useState(false)

  const answersRef = useRef(answers)
  answersRef.current = answers
  const leftRef = useRef(left)
  leftRef.current = left
  const times = useRef({})
  const enteredAt = useRef(Date.now())
  const submitted = useRef(false)

  const flushTime = () => {
    const q = questions[idx]
    if (!q) return
    times.current[q.id] = (times.current[q.id] || 0) + (Date.now() - enteredAt.current) / 1000
    enteredAt.current = Date.now()
  }

  const go = (next) => {
    if (next < 0 || next >= questions.length || next === idx) return
    flushTime()
    setIdx(next)
  }

  const finish = async (auto = false) => {
    if (submitted.current) return
    if (!auto) {
      const unanswered = questions.length - Object.keys(answersRef.current).length
      if (unanswered > 0 && !await appConfirm(`${unanswered} question${unanswered === 1 ? ' is' : 's are'} unanswered. Submit anyway?`)) return
    }
    submitted.current = true
    flushTime()
    setSubmitting(true)

    const results = {}
    let failed = 0
    for (let i = 0; i < questions.length; i += SAVE_BATCH) {
      const chunk = questions.slice(i, i + SAVE_BATCH)
      await Promise.all(chunk.map(async q => {
        try {
          const sel = answersRef.current[q.id]
          const secs = Math.min(3600, Math.round((times.current[q.id] || 0) * 10) / 10)
          results[q.id] = await api.answerStudentAiQuestion(token, q.id, { selected_option: sel ?? null, seconds: secs })
        } catch {
          failed++
        }
      }))
    }
    if (failed) toast(`${failed} answer${failed === 1 ? '' : 's'} couldn't be saved or checked`, 'error')
    const usedSeconds = minutes * 60 - Math.max(0, leftRef.current)
    // Keep a record of the whole quiz (score, time used) for the history list.
    // Best-effort: the result screen works without it.
    try {
      await api.createStudentAiQuizSession(token, {
        items: questions.map(q => ({
          question_id: q.id,
          selected_option: answersRef.current[q.id] ?? null,
          seconds: Math.min(3600, Math.round((times.current[q.id] || 0) * 10) / 10),
        })),
        time_limit_seconds: minutes * 60,
        time_used_seconds: usedSeconds,
        negative_marking: !!negative,
      })
    } catch {
      toast('Your quiz result was shown but could not be added to your quiz history', 'error')
    }
    onDone({ results, answers: answersRef.current, times: { ...times.current }, usedSeconds })
  }

  useEffect(() => {
    const t = setInterval(() => setLeft(l => l - 1), 1000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    if (left <= 0) finish(true)
  }, [left]) // eslint-disable-line react-hooks/exhaustive-deps

  const q = questions[idx]
  const answeredCount = Object.keys(answers).length
  const low = left <= 60

  return (
    <>
      <div className="sheet-body flex flex-col gap-4">
        <div className="flex items-center justify-between gap-3">
          <span className="text-xs meta-text">Question {idx + 1} of {questions.length} · {answeredCount} answered</span>
          <span className={`timer ${low ? 'danger' : left <= 300 ? 'warning' : ''}`}>⏱ {clock(left)}</span>
        </div>

        <div className="q-nav">
          {questions.map((x, i) => (
            <button
              key={x.id}
              type="button"
              className={`q-dot ${i === idx ? 'current' : answers[x.id] !== undefined ? 'answered' : ''}`}
              onClick={() => go(i)}
              disabled={submitting}
            >
              {i + 1}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <SubjectTag subject={q.subject} />
          <SubjectTag subject={q.chapter} />
        </div>
        <QuestionText text={q.text} className="text-[0.95rem]" />

        <div className="flex flex-col gap-2">
          {q.options.map((opt, i) => {
            const selected = answers[q.id] === i
            return (
              <button
                key={i}
                type="button"
                disabled={submitting}
                className={`option-btn ${selected ? 'selected' : ''}`}
                onClick={() => setAnswers(a => (a[q.id] === i ? Object.fromEntries(Object.entries(a).filter(([k]) => Number(k) !== q.id)) : { ...a, [q.id]: i }))}
              >
                <span className="option-key">{LETTERS[i] ?? i + 1}</span>
                <span className="flex-1 text-left leading-[1.7]"><MathText text={opt} /></span>
              </button>
            )
          })}
        </div>
        <p className="text-xs meta-text">Tap the selected option again to clear your answer.</p>
      </div>

      <div className="sheet-footer">
        <button className="btn btn-ghost" onClick={() => go(idx - 1)} disabled={idx === 0 || submitting}>← Prev</button>
        {idx < questions.length - 1 ? (
          <button className="btn btn-ghost" onClick={() => go(idx + 1)} disabled={submitting}>Next →</button>
        ) : null}
        <button className="btn btn-primary" onClick={() => finish(false)} disabled={submitting}>
          {submitting ? <><Spinner sm /> Submitting…</> : 'Submit quiz'}
        </button>
      </div>
    </>
  )
}

// ── 4. Result + review ─────────────────────────────────────────────────
function ResultStage({ questions, session, negative, onRetake, onClose }) {
  const { results, answers, usedSeconds, times = {} } = session

  const rows = questions.map(q => {
    const sel = answers[q.id]
    const res = results[q.id]
    let state = 'skipped'
    if (sel !== undefined) state = !res ? 'unchecked' : res.is_correct ? 'correct' : 'wrong'
    return { q, sel, res, state }
  })
  const correct = rows.filter(r => r.state === 'correct').length
  const wrong = rows.filter(r => r.state === 'wrong').length
  const skipped = rows.filter(r => r.state === 'skipped').length
  const score = correct * MARK_CORRECT - (negative ? wrong * MARK_WRONG : 0)
  const max = questions.length * MARK_CORRECT
  const attempted = correct + wrong
  const accuracy = attempted ? Math.round((correct / attempted) * 100) : null

  const stateBadge = {
    correct: ['badge-easy', '✓ Correct'],
    wrong: ['badge-hard', '✗ Wrong'],
    skipped: ['badge-gray', 'Skipped'],
    unchecked: ['badge-medium', 'Not checked'],
  }

  return (
    <>
      <div className="sheet-body flex flex-col gap-5">
        <div className="stats-grid">
          <div className="stat-card">
            <div className="stat-label">Score</div>
            <div className="stat-value">{score}<span className="text-base meta-text"> / {max}</span></div>
            <div className="stat-sub">{negative ? `+${MARK_CORRECT} / −${MARK_WRONG} marking` : `+${MARK_CORRECT} per correct answer`}</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Correct · Wrong · Skipped</div>
            <div className="stat-value">{correct} · {wrong} · {skipped}</div>
            <div className="stat-sub">{accuracy != null ? `${accuracy}% accuracy on attempted` : 'Nothing attempted'}</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Time used</div>
            <div className="stat-value">{clock(usedSeconds)}</div>
            <div className="stat-sub">{questions.length} questions · avg {clock(usedSeconds / Math.max(1, questions.length))} each</div>
          </div>
        </div>

        <div className="flex flex-col gap-4">
          {rows.map(({ q, sel, res, state }, n) => (
            <div key={q.id} className="surface p-4 flex flex-col gap-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs font-semibold meta-text">Q{n + 1}</span>
                <SubjectTag subject={q.subject} />
                <SubjectTag subject={q.chapter} />
                <span className="text-xs meta-text ml-auto" title="Time you spent on this question">⏱ {clock(times[q.id] || 0)}</span>
                <span className={stateBadge[state][0]}>{stateBadge[state][1]}</span>
              </div>
              <QuestionText text={q.text} className="text-[0.95rem]" />
              <div className="flex flex-col gap-2">
                {q.options.map((opt, i) => {
                  const isCorrect = res && i === res.correct_option
                  const isChosenWrong = res && i === sel && i !== res.correct_option
                  const cls = isCorrect
                    ? 'border-emerald-400/60 bg-emerald-400/10'
                    : isChosenWrong
                      ? 'border-rose-400/60 bg-rose-400/10'
                      : 'border-white/10 bg-white/[0.02] opacity-70'
                  return (
                    <div key={i} className={`flex items-start gap-3 rounded-xl border px-4 py-3 text-sm ${cls}`}>
                      <span className="shrink-0 font-head font-bold meta-text">{LETTERS[i] ?? i + 1}</span>
                      <span className="body-text leading-[1.7] flex-1"><MathText text={opt} /></span>
                      {i === sel && <span className="text-[0.7rem] meta-text whitespace-nowrap">Your answer</span>}
                    </div>
                  )
                })}
              </div>
              {res?.explanation && (
                <p className="text-sm body-text leading-[1.8] border-t pt-3" style={{ borderColor: 'var(--border)' }}>
                  <span className="font-semibold heading-text">Explanation: </span>
                  <MathText text={res.explanation} />
                </p>
              )}
            </div>
          ))}
        </div>
      </div>
      <div className="sheet-footer">
        <button className="btn btn-ghost" onClick={onRetake}>Retake these questions</button>
        <button className="btn btn-primary" onClick={onClose}>Done</button>
      </div>
    </>
  )
}

// ── Shell ──────────────────────────────────────────────────────────────
// preselected: question objects already chosen elsewhere (AI Practice
// page) -- skips straight to setup. onClose(didFinish) lets the caller
// refresh its own list/stats after a submitted session.
export default function SelfQuiz({ preselected = null, onClose }) {
  const { token } = useAuth()
  const toast = useToast()
  const hasPre = !!(preselected && preselected.length)

  const [stage, setStage] = useState(hasPre ? 'setup' : 'pick')
  const [questions, setQuestions] = useState(hasPre ? preselected : [])
  const [config, setConfig] = useState({ minutes: 1, negative: true })
  const [session, setSession] = useState(null)
  const [runKey, setRunKey] = useState(0)

  const titles = { pick: 'Self-generated quiz', setup: 'Quiz setup', run: 'Quiz in progress', result: 'Your result' }

  const requestClose = async () => {
    if (stage === 'run' && !await appConfirm('Leave the quiz? Your answers so far will be lost.')) return
    onClose?.(stage === 'result')
  }

  return (
    <div className="sheet-overlay" style={{ zIndex: 60 }}>
      <div className="sheet-panel" style={{ maxWidth: 820, background: 'var(--bg2)', border: '1px solid var(--border)' }}>
        <div className="sheet-handle" />
        <div className="sheet-head">
          <h2 className="font-head font-bold text-base heading-text">{titles[stage]}</h2>
          <button className="btn btn-ghost btn-sm" onClick={requestClose}>✕</button>
        </div>

        {stage === 'pick' && (
          <PickStage
            token={token}
            toast={toast}
            onCancel={() => onClose?.(false)}
            onNext={(qs) => { setQuestions(qs); setStage('setup') }}
          />
        )}
        {stage === 'setup' && (
          <SetupStage
            questions={questions}
            onBack={() => (hasPre ? onClose?.(false) : setStage('pick'))}
            onStart={(cfg) => { setConfig(cfg); setSession(null); setRunKey(k => k + 1); setStage('run') }}
          />
        )}
        {stage === 'run' && (
          <RunStage
            key={runKey}
            token={token}
            questions={questions}
            minutes={config.minutes}
            negative={config.negative}
            onDone={(s) => { setSession(s); setStage('result') }}
          />
        )}
        {stage === 'result' && session && (
          <ResultStage
            questions={questions}
            session={session}
            negative={config.negative}
            onRetake={() => setStage('setup')}
            onClose={() => onClose?.(true)}
          />
        )}
      </div>
    </div>
  )
}
