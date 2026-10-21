'use client'

// A student's saved timed self-quizzes (GET /student/ai/quiz-sessions) as a
// table with a Review button per row (opens QuizReview). Shown on the AI
// Practice page and on My Results, so a timed quiz taken from AI Practice is
// part of the account's results. Renders nothing when there are no quizzes,
// or when the account can't use AI Practice (403), so it is safe to drop
// onto any student page.

import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'
import QuizReview from './QuizReview'

function fmtSecs(s) {
  if (s == null) return '—'
  if (s < 60) return `${Math.round(s)}s`
  return `${Math.floor(s / 60)}m ${String(Math.round(s % 60)).padStart(2, '0')}s`
}

// refreshKey: bump it to reload (e.g. right after a quiz is submitted).
// onLoaded(count): lets the parent know how many quizzes were found.
export default function AiQuizHistory({ refreshKey = 0, limit = 10, title = 'Your timed quizzes', subtitle = '', onLoaded }) {
  const { token } = useAuth()
  const [sessions, setSessions] = useState([])
  const [reviewId, setReviewId] = useState(null)

  useEffect(() => {
    let cancelled = false
    api.studentAiQuizSessions(token, `?limit=${limit}`)
      .then(rows => { if (!cancelled) { setSessions(rows); onLoaded?.(rows.length) } })
      .catch(() => { if (!cancelled) { setSessions([]); onLoaded?.(0) } })
    return () => { cancelled = true }
  }, [token, limit, refreshKey]) // eslint-disable-line react-hooks/exhaustive-deps

  if (sessions.length === 0) return null

  return (
    <section className="fade-up-2">
      <h2 className="font-head font-bold text-lg heading-text mb-1">{title}</h2>
      {subtitle && <p className="text-sm meta-text mb-4">{subtitle}</p>}
      {!subtitle && <div className="mb-3" />}
      <div className="card !p-0">
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Date</th><th>Questions</th><th>Score</th><th>Accuracy</th><th>Time used</th><th>Avg / question</th><th></th></tr>
            </thead>
            <tbody>
              {sessions.map(s => (
                <tr key={s.id}>
                  <td>{new Date(s.created_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}</td>
                  <td>{s.question_count} <span className="text-xs meta-text">({s.correct_count}✓ {s.wrong_count}✗ {s.skipped_count} skipped)</span></td>
                  <td className="font-medium">{s.score} / {s.max_score}</td>
                  <td>{s.accuracy != null ? `${s.accuracy}%` : '—'}</td>
                  <td>{fmtSecs(s.time_used_seconds)} <span className="text-xs meta-text">of {fmtSecs(s.time_limit_seconds)}</span></td>
                  <td>{fmtSecs(s.avg_seconds_per_question)}</td>
                  <td><button className="btn btn-ghost btn-sm" onClick={() => setReviewId(s.id)}>Review</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {reviewId && <QuizReview sessionId={reviewId} onClose={() => setReviewId(null)} />}
    </section>
  )
}
