'use client'

// Review of one past timed self-quiz (opened from the "Your timed quizzes"
// table on the AI Practice page). Loads GET /student/ai/quiz-sessions/{id}:
// every question with the student's answer, the correct option, the
// explanation and the time spent on it.

import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { Loading, EmptyState, DiffBadge, SubjectTag } from './Shared'
import QuestionText, { MathText } from './QuestionText'

const LETTERS = ['A', 'B', 'C', 'D', 'E', 'F']

function clock(sec) {
  const s = Math.max(0, Math.round(sec || 0))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

export default function QuizReview({ sessionId, onClose }) {
  const { token } = useAuth()
  const toast = useToast()
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let cancelled = false
    api.studentAiQuizSession(token, sessionId)
      .then(d => { if (!cancelled) setData(d) })
      .catch(e => {
        if (cancelled) return
        toast(e.message || 'Could not load this quiz', 'error')
        setFailed(true)
      })
    return () => { cancelled = true }
  }, [token, sessionId]) // eslint-disable-line react-hooks/exhaustive-deps

  // Portal to <body>: the parent section has a fade-up animation (fill-mode
  // 'both' keeps a transform on it), which turns position:fixed into
  // "fixed relative to that section" -- the overlay then only covered the
  // table and the panel spilled off the top of the screen.
  return createPortal(
    <div className="sheet-overlay" style={{ zIndex: 60 }}>
      <div className="sheet-panel" style={{ maxWidth: 820, background: 'var(--bg2)', border: '1px solid var(--border)' }}>
        <div className="sheet-handle" />
        <div className="sheet-head">
          <h2 className="font-head font-bold text-base heading-text">✨ Quiz review</h2>
          <button className="btn btn-ghost btn-sm" onClick={onClose}>✕</button>
        </div>

        <div className="sheet-body flex flex-col gap-5">
          {failed ? (
            <EmptyState icon="⚠️" title="Couldn't load this quiz" sub="Close this and try again." />
          ) : !data ? (
            <Loading />
          ) : (
            <>
              <div className="stats-grid">
                <div className="stat-card">
                  <div className="stat-label">Score</div>
                  <div className="stat-value">{data.score}<span className="text-base meta-text"> / {data.max_score}</span></div>
                  <div className="stat-sub">{data.negative_marking ? '+4 / −1 marking' : '+4 per correct answer'}</div>
                </div>
                <div className="stat-card">
                  <div className="stat-label">Correct · Wrong · Skipped</div>
                  <div className="stat-value">{data.correct_count} · {data.wrong_count} · {data.skipped_count}</div>
                  <div className="stat-sub">{data.accuracy != null ? `${data.accuracy}% accuracy on attempted` : 'Nothing attempted'}</div>
                </div>
                <div className="stat-card">
                  <div className="stat-label">Time used</div>
                  <div className="stat-value">{clock(data.time_used_seconds)}</div>
                  <div className="stat-sub">of {clock(data.time_limit_seconds)} allowed</div>
                </div>
              </div>

              {data.removed_count > 0 && (
                <p className="text-xs meta-text">
                  {data.removed_count} question{data.removed_count === 1 ? ' from this quiz was' : 's from this quiz were'} removed from your practice set, so {data.removed_count === 1 ? 'it isn' : 'they aren'}&apos;t shown below (the score above still counts {data.removed_count === 1 ? 'it' : 'them'}).
                </p>
              )}

              <div className="flex flex-col gap-4">
                {data.items.map((it, n) => {
                  const state = it.selected_option == null ? 'skipped' : it.is_correct ? 'correct' : 'wrong'
                  const badge = {
                    correct: ['badge-easy', '✓ Correct'],
                    wrong: ['badge-hard', '✗ Wrong'],
                    skipped: ['badge-gray', 'Skipped'],
                  }[state]
                  return (
                    <div key={it.question_id} className="surface p-4 flex flex-col gap-3">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-xs font-semibold meta-text">Q{n + 1}</span>
                        <DiffBadge level={it.difficulty} />
                        <SubjectTag subject={it.subject} />
                        <SubjectTag subject={it.chapter} />
                        <span className="text-xs meta-text ml-auto" title="Time you spent on this question">⏱ {clock(it.seconds)}</span>
                        <span className={badge[0]}>{badge[1]}</span>
                      </div>
                      <QuestionText text={it.text} className="text-[0.95rem]" />
                      <div className="flex flex-col gap-2">
                        {it.options.map((opt, i) => {
                          const cls = i === it.correct_option
                            ? 'border-emerald-400/60 bg-emerald-400/10'
                            : i === it.selected_option
                              ? 'border-rose-400/60 bg-rose-400/10'
                              : 'border-white/10 bg-white/[0.02] opacity-70'
                          return (
                            <div key={i} className={`flex items-start gap-3 rounded-xl border px-4 py-3 text-sm ${cls}`}>
                              <span className="shrink-0 font-head font-bold meta-text">{LETTERS[i] ?? i + 1}</span>
                              <span className="body-text leading-[1.7] flex-1"><MathText text={opt} /></span>
                              {i === it.selected_option && <span className="text-[0.7rem] meta-text whitespace-nowrap">Your answer</span>}
                            </div>
                          )
                        })}
                      </div>
                      {it.explanation && (
                        <p className="text-sm body-text leading-[1.8] border-t pt-3" style={{ borderColor: 'var(--border)' }}>
                          <span className="font-semibold heading-text">Explanation: </span>
                          <MathText text={it.explanation} />
                        </p>
                      )}
                    </div>
                  )
                })}
              </div>
            </>
          )}
        </div>

        <div className="sheet-footer">
          <button className="btn btn-primary" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>,
    document.body
  )
}
