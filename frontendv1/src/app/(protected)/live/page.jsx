'use client'

import { useEffect, useState, useRef } from 'react'
import PasswordInput from '@/components/PasswordInput'
import { useAuth } from '../../../context/AuthContext'
import { useToast } from '../../../context/ToastContext'
import { useLiveSocket } from '../../../hooks/useLiveSocket'
import { useParams } from 'next/navigation'
import { shuffleIndices } from '../../../utils/shuffle'
import { QuestionImage } from '../../../components/QuestionAnswer'
import QuestionText, { MathText } from '../../../components/QuestionText'
import DeviceRestrictedNotice from '../../../components/DeviceRestrictedNotice'
import { isDeviceAllowed } from '../../../utils/deviceDetect'
import { Select, Spinner } from '../../../components/Shared'
import LiveCameraMonitor from '../../../components/LiveCameraMonitor'
import QuizPermissions from '../../../components/QuizPermissions'
import {
  QuitDialog,
  TabSwitchOverlay,
  MultiMonitorGate,
  TAB_COUNTDOWN_SECS,
  FULLSCREEN_STYLE_TAG,
} from '../../../components/QuizProctoring'
const KEYS = ['A', 'B', 'C', 'D', 'E', 'F']


const STORAGE_PREFIX = 'liveQuiz:lastChannel:'

function loadStoredChannel(userId) {
  if (!userId) return null
  try {
    const raw = localStorage.getItem(STORAGE_PREFIX + userId)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function saveStoredChannel(userId, data) {
  if (!userId) return
  try {
    localStorage.setItem(STORAGE_PREFIX + userId, JSON.stringify(data))
  } catch {
  }
}

function clearStoredChannel(userId) {
  if (!userId) return
  try {
    localStorage.removeItem(STORAGE_PREFIX + userId)
  } catch {
  }
}

// Tracks, per user+channel, whether this participant has already
// completed ID-photo enrollment for THIS live channel. Recapturing/
// re-uploading an ID photo every time someone reconnects mid-exam
// (network blip, accidental refresh, tab crash) makes no sense -- the
// point of face_identity is a ONE-TIME reference photo compared against
// live frames for the rest of the attempt, not a repeat-per-reconnect
// step. Without this, every reconnect after the quiz had already started
// sent the participant back through QuizPermissions' camera-capture flow
// from scratch, mid-exam, which is both pointless (the server already
// has their enrolled photo from the first pass) and disruptive.
const FACE_ENROLLED_PREFIX = 'liveQuiz:faceEnrolled:'

function faceEnrolledKey(userId, code) {
  return `${FACE_ENROLLED_PREFIX}${userId}:${code}`
}

function loadFaceEnrolled(userId, code) {
  if (!userId || !code) return false
  try {
    return localStorage.getItem(faceEnrolledKey(userId, code)) === '1'
  } catch {
    return false
  }
}

function saveFaceEnrolled(userId, code) {
  if (!userId || !code) return
  try {
    localStorage.setItem(faceEnrolledKey(userId, code), '1')
  } catch {
  }
}

function clearFaceEnrolled(userId, code) {
  if (!userId || !code) return
  try {
    localStorage.removeItem(faceEnrolledKey(userId, code))
  } catch {
  }
}

function ResumeCard({ channelName, onResume, onJoinDifferent, resuming }) {
  return (
    <div className="glass-panel fade-up max-w-[420px] my-8 mx-auto p-6">
      <div className="flex flex-col gap-4">
        <div>
          <div className="text-xs text-white/40 font-semibold tracking-wide uppercase mb-1">
            You were in a live quiz
          </div>
          <h2 className="font-head font-bold">
            {channelName || 'Live quiz'}
          </h2>
          <div className="text-white/40 text-sm mt-1">
            Looks like you got disconnected. You're still logged in, so you can jump right back in.
          </div>
        </div>
        <button className="btn btn-primary w-full" onClick={onResume} disabled={resuming}>
          {resuming ? 'Resuming…' : 'Resume live quiz'}
        </button>
        <button className="btn btn-ghost w-full" onClick={onJoinDifferent}>
          Join a different channel instead
        </button>
      </div>
    </div>
  )
}

function JoinForm({ onJoin }) {
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')

  return (
    <div className="glass-panel fade-up max-w-[420px] my-8 mx-auto p-6">
      <div className="flex flex-col gap-4">
        <div className="input-group">
          <label className="input-label">Channel code</label>
          <input
            className="input font-head font-bold tracking-[0.1em]"
            value={code}
            onChange={e => setCode(e.target.value.toUpperCase())}
            placeholder="e.g. 7F3K2Q"
          />
        </div>
        <div className="input-group">
          <label className="input-label">Password (if the host set one)</label>
          <PasswordInput className="input" value={password} onChange={e => setPassword(e.target.value)} />
        </div>
        <button className="btn btn-primary w-full" disabled={!code.trim()} onClick={() => onJoin(code.trim(), password)}>
          Join live quiz
        </button>
      </div>
    </div>
  )
}

function WaitingRoom({ channelInfo, users, isAdmin, participantViolations }) {
  const readyCount = users.filter(u => u.is_admin || u.ready).length
  return (
    <div className="min-h-[70vh] flex items-center justify-center px-4 py-8">
      <div className="surface fade-up w-full max-w-[540px] p-6 sm:p-7 flex flex-col gap-5">
        <div className="flex items-start justify-between gap-3 border-b border-[var(--border)] pb-4">
          <div className="min-w-0">
            <span className="inline-flex items-center gap-2 rounded-full border border-[var(--border2)] bg-[var(--accent-dim)] px-3 py-1 text-[0.68rem] font-semibold uppercase tracking-wider mb-2" style={{ color: 'var(--accent)' }}>
              <span className="live-dot" /> Live Lobby
            </span>
            <h2 className="font-head font-extrabold text-xl sm:text-2xl heading-text truncate">{channelInfo.name}</h2>
            <p className="text-sm meta-text mt-0.5 truncate">{channelInfo.quiz_title}</p>
          </div>
          <div className="shrink-0 text-right">
            <div className="text-[0.68rem] font-semibold uppercase tracking-wider meta-text">Ready</div>
            <div className="font-head font-extrabold text-lg heading-text">{readyCount}/{users.length}</div>
          </div>
        </div>

        <div>
          <div className="flex items-center justify-between mb-2.5">
            <span className="text-xs font-semibold uppercase tracking-wider meta-text">
              Participants ({users.length})
            </span>
            <span className="text-xs meta-text">
              {readyCount} ready
            </span>
          </div>
          <div className="flex flex-col gap-2 max-h-64 overflow-y-auto pr-0.5">
            {users.map(u => {
              const violation = isAdmin && participantViolations?.[u.user_id]
              const isReady = u.is_admin || u.ready
              const initial = (u.username || '?').trim().charAt(0).toUpperCase()
              return (
                <div
                  key={u.user_id}
                  className="flex items-center justify-between gap-3 rounded-2xl border border-[var(--border2)] bg-[var(--bg3)]/55 px-3.5 py-2.5"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span
                      className="w-8 h-8 rounded-full flex items-center justify-center text-xs font-head font-bold shrink-0"
                      style={{ background: 'var(--accent-dim)', color: 'var(--accent)' }}
                    >
                      {initial}
                    </span>
                    <span className="font-semibold text-sm heading-text truncate">{u.username}</span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {violation && (
                      <span
                        className="inline-flex items-center rounded-full border border-rose-500/35 bg-rose-500/12 px-2.5 py-0.5 text-[0.68rem] font-bold text-rose-600 dark:text-rose-300"
                        title={`${violation.event_type} × ${violation.count}`}
                      >
                        {violation.count}
                      </span>
                    )}
                    {!u.is_admin && (
                      <span
                        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[0.7rem] font-semibold ${
                          isReady
                            ? 'border-emerald-500/35 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
                            : 'border-amber-500/35 bg-amber-500/12 text-amber-700 dark:text-amber-300'
                        }`}
                        title={isReady ? 'Passed permissions/ID checks' : 'Still completing fullscreen/camera/ID checks'}
                      >
                        {isReady ? '✓ Ready' : '◌ Verifying…'}
                      </span>
                    )}
                    {u.is_admin && (
                      <span
                        className="inline-flex items-center rounded-full border border-[var(--border2)] bg-[var(--accent-dim)] px-2.5 py-0.5 text-[0.7rem] font-semibold"
                        style={{ color: 'var(--accent)' }}
                      >
                        Host
                      </span>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        </div>

        <div className="rounded-2xl border border-[var(--border2)] bg-[var(--bg3)]/45 px-4 py-3 flex items-center justify-center gap-2.5 text-sm body-text">
          <Spinner sm />
          <span>Waiting for the host to start the quiz…</span>
        </div>
      </div>
    </div>
  )
}

function LiveQuestionCard({ question, locked, onAnswer, order }) {
  const type = question.question_type || 'multiple_choice'
  // Shape of `selected` depends on the question type: number for
  // multiple_choice/true_false, number[] for multiple_select, an
  // {leftIndex: rightIndex} map for matching, string for short_answer/essay.
  // Only multiple_choice/true_false auto-submits on click (locking
  // immediately, same as before); the other types build up an in-progress
  // answer locally and require the explicit "Submit answer" button, since
  // the server only accepts ONE `answer` message per question per
  // participant (see the "answer" handler in app/routers/live.py) — sending
  // one message per checkbox toggle would lock in whatever was selected
  // first.
  const emptyValue = type === 'multiple_select' ? [] : type === 'matching' ? {} : type === 'short_answer' || (type === 'essay' || type === 'coding') ? '' : null
  const [selected, setSelected] = useState(emptyValue)
  const [submitted, setSubmitted] = useState(false)
  const [timeLeft, setTimeLeft] = useState(question.time_limit)

  useEffect(() => {
    setSelected(emptyValue)
    setSubmitted(false)
    setTimeLeft(question.time_limit)
    const t = setInterval(() => setTimeLeft(s => Math.max(0, s - 1)), 1000)
    return () => clearInterval(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [question.id])

  const disabled = locked || submitted

  // Whatever the student has typed or ticked is sent one second before the clock
  // runs out, so a half-finished answer is never lost when the next question starts.
  const liveRef = useRef({})
  liveRef.current = { selected, submitted, locked, type, index: question.index, onAnswer }
  const hasContent = (v) => (Array.isArray(v) ? v.length > 0 : v && typeof v === 'object' ? Object.keys(v).length > 0 : typeof v === 'string' ? v.trim() !== '' : false)
  useEffect(() => {
    if (timeLeft > 1) return
    const r = liveRef.current
    if (r.submitted || r.locked || r.type === 'multiple_choice' || r.type === 'true_false' || !hasContent(r.selected)) return
    setSubmitted(true)
    r.onAnswer(r.index, r.selected)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [timeLeft])

  // `displayIdx` is the on-screen (shuffled) position. `order[displayIdx]` is
  // the ORIGINAL option index, which is what we report to the server so
  // scoring/leaderboard stay correct regardless of this client's shuffle.
  const pickSingle = (displayIdx) => {
    if (disabled) return
    setSelected(displayIdx)
    setSubmitted(true)
    onAnswer(question.index, order[displayIdx])
  }

  const toggleMulti = (origIdx) => {
    if (disabled) return
    setSelected(prev => {
      const arr = Array.isArray(prev) ? prev : []
      return arr.includes(origIdx) ? arr.filter(x => x !== origIdx) : [...arr, origIdx]
    })
  }

  const submitMulti = () => {
    if (disabled || !Array.isArray(selected) || selected.length === 0) return
    setSubmitted(true)
    onAnswer(question.index, selected)
  }

  const setMatch = (leftIdx, rightIdx) => {
    if (disabled) return
    setSelected(prev => ({ ...(prev && typeof prev === 'object' ? prev : {}), [leftIdx]: rightIdx }))
  }

  const matchComplete = Object.keys(selected || {}).length === (question.matching_data?.left?.length || 0) && (question.matching_data?.left?.length || 0) > 0

  const submitMatch = () => {
    if (disabled || !matchComplete) return
    setSubmitted(true)
    onAnswer(question.index, selected)
  }

  const submitText = () => {
    if (disabled || typeof selected !== 'string' || !selected.trim()) return
    setSubmitted(true)
    onAnswer(question.index, selected)
  }

  return (
    <div className="card fade-up" style={{ maxWidth: 640, margin: '0 auto' }}>
      <div className="flex justify-between items-center" style={{ marginBottom: '0.75rem', fontSize: '0.8rem', color: 'var(--text3)' }}>
        <span>Question {question.index + 1} of {question.total}</span>
        <span className={timeLeft <= 5 ? 'timer danger' : 'timer'}>⏱ {timeLeft}s</span>
      </div>
      <div style={{ fontSize: '1.05rem', marginBottom: '1rem' }}><QuestionText text={question.text} /></div>
      <QuestionImage src={question.image_url} />

      {(type === 'multiple_choice' || type === 'true_false') && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem' }}>
          {order.map((origIdx, displayIdx) => (
            <button
              key={displayIdx}
              className={`option-btn ${selected === displayIdx ? 'selected' : ''}`}
              onClick={() => pickSingle(displayIdx)}
              disabled={disabled}
            >
              <span className="option-key">{KEYS[displayIdx]}</span>
              <span style={{ flex: 1, textAlign: 'left', lineHeight: 1.7 }}><MathText text={question.options[origIdx]} /></span>
              {question.option_images?.[origIdx] && (
                <img src={question.option_images[origIdx]} alt={`Option ${KEYS[displayIdx]}`} style={{ width: 56, height: 56, objectFit: 'cover', borderRadius: 6 }} />
              )}
            </button>
          ))}
        </div>
      )}

      {type === 'multiple_select' && (
        <>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem' }}>
            {order.map((origIdx, displayIdx) => {
              const isSelected = Array.isArray(selected) && selected.includes(origIdx)
              return (
                <button
                  key={displayIdx}
                  className={`option-btn ${isSelected ? 'selected' : ''}`}
                  onClick={() => toggleMulti(origIdx)}
                  disabled={disabled}
                >
                  <span className="option-key">{isSelected ? '✓' : KEYS[displayIdx]}</span>
                  <span style={{ flex: 1, textAlign: 'left', lineHeight: 1.7 }}><MathText text={question.options[origIdx]} /></span>
                  {question.option_images?.[origIdx] && (
                    <img src={question.option_images[origIdx]} alt={`Option ${KEYS[displayIdx]}`} style={{ width: 56, height: 56, objectFit: 'cover', borderRadius: 6 }} />
                  )}
                </button>
              )
            })}
          </div>
          <p style={{ fontSize: '0.75rem', color: 'var(--text3)', marginTop: '0.5rem' }}>Select every answer that applies, then submit.</p>
          <button className="btn btn-primary w-full" style={{ marginTop: '0.5rem' }} onClick={submitMulti} disabled={disabled || !Array.isArray(selected) || selected.length === 0}>
            {submitted ? 'Answer submitted' : 'Submit answer'}
          </button>
        </>
      )}

      {type === 'matching' && (
        <>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem' }}>
            {(question.matching_data?.left || []).map((item, i) => (
              <div key={i} className="flex items-center gap-3 flex-wrap">
                <span style={{ flex: 1, minWidth: 140, color: 'var(--text2)', fontSize: '0.9rem', lineHeight: 1.7 }}><MathText text={item} /></span>
                <span style={{ color: 'var(--text3)' }}>→</span>
                <Select
                  className="flex-1"
                  style={{ minWidth: 160 }}
                  value={String(selected?.[i] ?? '')}
                  onChange={next => setMatch(i, Number(next))}
                  placeholder="Select match…"
                  disabled={disabled}
                  options={(question.matching_data?.right || []).map((r, j) => ({ value: String(j), label: r }))}
                />
              </div>
            ))}
          </div>
          <button className="btn btn-primary w-full" style={{ marginTop: '1rem' }} onClick={submitMatch} disabled={disabled || !matchComplete}>
            {submitted ? 'Answer submitted' : 'Submit answer'}
          </button>
        </>
      )}

      {(type === 'short_answer' || (type === 'essay' || type === 'coding')) && (
        <>
          {(type === 'essay' || type === 'coding') ? (
            <textarea
              className="input"
              rows={6}
              value={selected || ''}
              onChange={e => !disabled && setSelected(e.target.value)}
              placeholder="Write your response..."
              disabled={disabled}
              style={{ resize: 'vertical' }}
            />
          ) : (
            <input
              className="input"
              value={selected || ''}
              onChange={e => !disabled && setSelected(e.target.value)}
              placeholder="Type your answer..."
              disabled={disabled}
            />
          )}
          <button className="btn btn-primary w-full" style={{ marginTop: '1rem' }} onClick={submitText} disabled={disabled || typeof selected !== 'string' || !selected.trim()}>
            {submitted ? 'Answer submitted' : 'Submit answer'}
          </button>
        </>
      )}

      {locked && (
        <div style={{ marginTop: '1rem', textAlign: 'center', fontSize: '0.8rem', color: 'var(--text3)' }}>
          Answers locked. The correct answer will be revealed in the review after the quiz.
        </div>
      )}
      {submitted && !locked && (
        <div style={{ marginTop: '1rem', textAlign: 'center', fontSize: '0.8rem', color: 'var(--text3)' }}>
          Answer submitted. Waiting for the round to end…
        </div>
      )}
    </div>
  )
}

function ExplainCard({ q, isAdmin, onPrev, onNext, order }) {
  const type = q.question_type || 'multiple_choice'
  const counts = q.counts || []
  const total = counts.reduce((a, b) => a + b, 0)

  // Theme-safe vote-count fill: color-mix against the current theme's text
  // (dark theme: white-ish; light theme: slate) instead of a hardcoded
  // rgba(255,255,255,...) overlay that was invisible/washed-out once the
  // light theme's near-white card background shipped.
  const fillFor = (isCorrect) => isCorrect
    ? 'color-mix(in srgb, var(--accent2) 14%, transparent)'
    : 'color-mix(in srgb, var(--text) 6%, transparent)'

  return (
    <div className="card fade-up" style={{ maxWidth: 640, margin: '0 auto' }}>
      <div className="flex justify-between items-center" style={{ marginBottom: '0.75rem', fontSize: '0.8rem', color: 'var(--text3)' }}>
        <span>Review · Question {q.index + 1} of {q.total}</span>
      </div>
      <div style={{ fontSize: '1.05rem', marginBottom: '1rem' }}><QuestionText text={q.text} /></div>
      <QuestionImage src={q.image_url} />

      {(type === 'multiple_choice' || type === 'true_false') && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem' }}>
          {order.map((origIdx, displayIdx) => {
            const count = counts[origIdx] || 0
            const pct = total ? Math.round((count / total) * 100) : 0
            const isCorrect = origIdx === q.correct_option
            return (
              <div key={displayIdx} className={`option-btn cursor-default ${isCorrect ? 'correct' : ''}`} style={{ position: 'relative', overflow: 'hidden' }}>
                <div style={{ position: 'absolute', inset: 0, width: `${pct}%`, background: fillFor(isCorrect), zIndex: 0 }} />
                <span className="option-key" style={{ position: 'relative' }}>{KEYS[displayIdx]}</span>
                <span style={{ flex: 1, textAlign: 'left', position: 'relative', lineHeight: 1.7 }}><MathText text={q.options[origIdx]} /></span>
                {q.option_images?.[origIdx] && (
                  <img src={q.option_images[origIdx]} alt={`Option ${KEYS[displayIdx]}`} style={{ position: 'relative', width: 48, height: 48, objectFit: 'cover', borderRadius: 6 }} />
                )}
                <span style={{ position: 'relative', fontFamily: 'var(--font-head)', fontWeight: 700 }}>{count} · {pct}%</span>
              </div>
            )
          })}
        </div>
      )}

      {type === 'multiple_select' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem' }}>
          {order.map((origIdx, displayIdx) => {
            const count = counts[origIdx] || 0
            const pct = total ? Math.round((count / total) * 100) : 0
            const isCorrect = (q.correct_options || []).includes(origIdx)
            return (
              <div key={displayIdx} className={`option-btn cursor-default ${isCorrect ? 'correct' : ''}`} style={{ position: 'relative', overflow: 'hidden' }}>
                <div style={{ position: 'absolute', inset: 0, width: `${pct}%`, background: fillFor(isCorrect), zIndex: 0 }} />
                <span className="option-key" style={{ position: 'relative' }}>{isCorrect ? '✓' : KEYS[displayIdx]}</span>
                <span style={{ flex: 1, textAlign: 'left', position: 'relative', lineHeight: 1.7 }}><MathText text={q.options[origIdx]} /></span>
                {q.option_images?.[origIdx] && (
                  <img src={q.option_images[origIdx]} alt={`Option ${KEYS[displayIdx]}`} style={{ position: 'relative', width: 48, height: 48, objectFit: 'cover', borderRadius: 6 }} />
                )}
                <span style={{ position: 'relative', fontFamily: 'var(--font-head)', fontWeight: 700 }}>{count} · {pct}%</span>
              </div>
            )
          })}
        </div>
      )}

      {type === 'matching' && (() => {
        // matching_data arrives as an already-parsed object here (see
        // explain_payload in app/live_session_manager.py), but tolerate a
        // JSON string too in case older/inconsistent data slips through --
        // same defensive handling as AnswerReview in QuestionAnswer.jsx.
        let raw = q.matching_data
        if (typeof raw === 'string') {
          try { raw = JSON.parse(raw) } catch { raw = {} }
        }
        const { left = [], right = [], correct_mapping = {} } = raw || {}
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.625rem' }}>
            {left.map((item, i) => {
              const rightIdx = correct_mapping[i]
              return (
                <div key={i} className="option-btn cursor-default correct">
                  <span style={{ flex: 1, textAlign: 'left', lineHeight: 1.7 }}><MathText text={item} /> → {right[rightIdx] != null ? <MathText text={right[rightIdx]} /> : '—'}</span>
                </div>
              )
            })}
          </div>
        )
      })()}

      {(type === 'short_answer' || (type === 'essay' || type === 'coding')) && (
        <div style={{ fontSize: '0.85rem', color: 'var(--text2)' }}>
          {type === 'short_answer' && (q.expected_answers?.length > 0) && (
            <div style={{ lineHeight: 1.7 }}>Accepted answers: <MathText text={q.expected_answers.join(', ')} /></div>
          )}
          {(type === 'essay' || type === 'coding') && <div>Manually reviewed. Not auto-scored.</div>}
        </div>
      )}

      {q.explanation && (
        <div style={{ marginTop: '1rem', padding: '0.75rem', background: 'var(--bg3)', border: '1px solid var(--border)', borderRadius: 6, fontSize: '0.875rem', lineHeight: 1.8, color: 'var(--text2)' }}>
          <MathText text={q.explanation} />
        </div>
      )}
      {isAdmin && (
        <div className="flex justify-between" style={{ marginTop: '1.25rem' }}>
          <button className="btn btn-ghost" onClick={onPrev} disabled={q.index === 0}>← Previous</button>
          <button className="btn btn-primary" onClick={onNext} disabled={q.index >= q.total - 1}>Next →</button>
        </div>
      )}
    </div>
  )
}

function LeaderboardCard({ scores, finished, showCorrect = false }) {
  return (
    <div className="surface fade-up w-full max-w-2xl mx-auto p-6 my-4">
      <div className="flex items-center justify-between gap-3 mb-4 pb-3 border-b border-[var(--border)]">
        <div>
          <h2 className="font-head text-xl font-bold heading-text">
            {finished ? 'Final results' : 'Live Leaderboard'}
          </h2>
          <p className="text-xs meta-text mt-0.5">{scores.length} participant{scores.length === 1 ? '' : 's'}</p>
        </div>
        {finished && <span className="badge-blue">Completed</span>}
      </div>
      <ol className="flex flex-col gap-2.5 pl-0 list-none">
        {scores.map((s, i) => (
          <li
            key={s.username}
            className="flex items-center justify-between gap-4 px-4 py-3 rounded-2xl border transition-colors"
            style={{
              background: i === 0 && finished ? 'rgba(251,191,36,0.10)' : 'var(--bg3)',
              borderColor: i === 0 && finished ? 'rgba(251,191,36,0.35)' : 'var(--border)',
            }}
          >
            <div className="flex items-center gap-3 min-w-0">
              <span className="w-7 h-7 rounded-full flex items-center justify-center text-xs font-head font-bold shrink-0 bg-[var(--card2)] border border-[var(--border)]">
                {i + 1}
              </span>
              <span className="font-medium truncate heading-text">{s.username}</span>
            </div>
            <div className="flex items-center gap-4 shrink-0">
              {showCorrect && typeof s.correct_answers === 'number' && (
                <span className="text-xs meta-text">{s.correct_answers} correct</span>
              )}
              <span className="font-head font-bold text-base px-2.5 py-0.5 rounded-lg bg-[var(--accent-dim)] text-[var(--accent)]">
                {s.score} pts
              </span>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

export default function LiveQuiz() {
  const { token, user } = useAuth()
  const toast = useToast()
  const socket = useLiveSocket()
  const [joined, setJoined] = useState(false)
  const [resuming, setResuming] = useState(false)
  // Per-question option shuffle order, cached by question index so the same
  // client sees a stable shuffled order for a given question across the
  // "answer" phase and the later "explain" (review) phase. This does not
  // persist across reconnects/resumes by design — a fresh shuffle each time
  // is fine since it's purely cosmetic and doesn't affect scoring.
  const orderCacheRef = useRef({})
  const getOptionOrder = (q) => {
    if (!q) return []
    const key = q.index
    if (!orderCacheRef.current[key] || orderCacheRef.current[key].length !== q.options.length) {
      orderCacheRef.current[key] = shuffleIndices(q.options.length)
    }
    return orderCacheRef.current[key]
  }

  const [resumable, setResumable] = useState(() => loadStoredChannel(user?.id))

  // Tracks the channel code actually used to join, for keying the
  // face-enrollment memory above -- `resumable`/`code` (route param) cover
  // most paths but not all (e.g. a fresh JoinForm submission), so this is
  // set from every join path (handleJoin, handleResume, the link
  // auto-join effect) rather than derived.
  const joinedCodeRef = useRef(null)

  const handleJoin = (code, password) => {
    saveStoredChannel(user?.id, { code, password: password || '', name: null })
    joinedCodeRef.current = code
    socket.join(code, token, password)
    setJoined(true)
  }

  const handleResume = () => {
    if (!resumable) return
    setResuming(true)
    joinedCodeRef.current = resumable.code
    socket.join(resumable.code, token, resumable.password)
    setJoined(true)
  }

  const handleJoinDifferent = () => {
    clearStoredChannel(user?.id)
    setResumable(null)
  }

  useEffect(() => {
    if (socket.error) {
      toast(socket.error, 'error')
      setJoined(false)
      setResuming(false)
      clearStoredChannel(user?.id)
      setResumable(null)
      setProctoringReady(false)
      setIntegrityConsent(false)
      setMonitorOk(false)
    }
  }, [socket.error])

  useEffect(() => {
    if (joined && socket.channelInfo && user?.id) {
      const existing = loadStoredChannel(user.id) || {}
      saveStoredChannel(user.id, { ...existing, name: socket.channelInfo.name })
    }
  }, [joined, socket.channelInfo, user?.id])


  const {code,link_token}=useParams()

  // Guards against React.StrictMode's dev-only double-invoke of effects
  // (mount -> cleanup -> mount, synchronously, using the SAME closure) --
  // `joined` state hasn't committed yet by the second invocation, so
  // checking `!joined` alone let socket.join() fire twice for one real
  // join, opening two WebSocket connections that immediately evicted each
  // other (see the fatal-error-on-evict change in live_session_manager.py).
  // A ref mutates synchronously, so the second invocation sees it's
  // already been done and skips.
  const autoJoinedRef = useRef(false)
  useEffect(() => {
    if (code && link_token && token && !autoJoinedRef.current) {
      autoJoinedRef.current = true
      saveStoredChannel(user?.id, { code, password: '', name: null })
      joinedCodeRef.current = code
      socket.join(code, token, null, link_token)
      setJoined(true)
    }

    // StrictMode's dev-only double-invoke (mount -> cleanup -> mount) runs
    // this cleanup between the two mounts. useLiveSocket's own unmount
    // effect unconditionally closes the socket and sets manuallyClosedRef
    // when that happens, which permanently disables reconnect. Resetting
    // the guard here lets the second (real) mount call socket.join() again
    // -- join() itself resets manuallyClosedRef -- instead of leaving the
    // ref permanently "already joined" while the underlying socket is
    // actually dead.
    return () => {
      autoJoinedRef.current = false
    }
  }, [code, link_token, token])

  // ───────────────────────────────────────────────────────────────────────
  // Proctoring (mirrors TakeQuiz.jsx's flow, adapted to a live channel):
  // the channel's quiz.proctoring config (easy/manual/strict -- see
  // app/services/proctoring_config.py) is only known once `joined` arrives
  // with channelInfo.proctoring (snapshotted server-side at channel
  // creation), so the permissions gate below renders AFTER the WS join
  // rather than before it -- there's no other way to know what to require
  // beforehand. The host never takes the quiz, so this gate is participant-
  // only; "before room join" for a participant means before they see the
  // waiting room / any question content, which is what this blocks.
  // ───────────────────────────────────────────────────────────────────────
  const [proctoringReady, setProctoringReady] = useState(false)
  const [integrityConsent, setIntegrityConsent] = useState(false)
  // Gates the waiting room/questions on a single-display check -- see
  // MultiMonitorGate in QuizProctoring.jsx.
  const [monitorOk, setMonitorOk] = useState(false)
  const [showQuit, setShowQuit] = useState(false)
  const [tabCount, setTabCount] = useState(0)
  const [tabOverlay, setTabOverlay] = useState(false)
  const [tabCountdown, setTabCountdown] = useState(TAB_COUNTDOWN_SECS)
  const tabCountRef = useRef(0)
  const tabTimerRef = useRef(null)
  const focusLostRef = useRef(false)
  const intentionalExitRef = useRef(false)

  const channelProctoring = socket.channelInfo?.proctoring || {}
  const proctoringActive = proctoringReady && !socket.isAdmin

  const dismissTabOverlay = () => {
    clearInterval(tabTimerRef.current)
    setTabOverlay(false)
    setTabCountdown(TAB_COUNTDOWN_SECS)
    focusLostRef.current = false
  }

  // Third strike of any kind (tab, window, phone, extra face, no face): the
  // result is saved by the server and the participant leaves the round.
  const [violationNotice, setViolationNotice] = useState(null)
  const [removed, setRemoved] = useState(false)
  const removeForViolations = () => {
    setViolationNotice({ title: 'Maximum violations reached', message: 'Your result is being saved and you are leaving the live quiz.' })
    setTabOverlay(true)
    clearInterval(tabTimerRef.current)
    socket.sendProctoringEvent('auto_submitted', tabCountRef.current)
    setRemoved(true)
    clearStoredChannel(user?.id)
    clearFaceEnrolled(user?.id, joinedCodeRef.current)
    setTimeout(() => { try { socket.leave?.() } catch {} }, 4000)
  }

  const handleCameraViolation = (eventType) => {
    if (tabCountRef.current >= 3) return
    const copy = {
      phone_detected: ['Phone detected', 'A phone is visible on camera. Put it away.'],
      multiple_faces: ['More than one person detected', 'Only you may be in front of the camera.'],
      face_not_detected: ['Face not visible', 'Keep your face clearly visible to the camera.'],
      unknown_face: ['Different person detected', 'The person on camera does not match your ID photo.'],
      gaze_away: ['Eyes off the screen', 'Please keep your eyes on the exam screen.'],
    }[eventType] || ['Proctoring warning', 'Please follow the exam rules.']
    if (eventType === 'gaze_away') {
      socket.sendProctoringEvent('gaze_away', tabCountRef.current)
      setViolationNotice({ title: copy[0], message: copy[1] })
      setTabOverlay(true)
      setTabCountdown(3)
      clearInterval(tabTimerRef.current)
      let left = 3
      tabTimerRef.current = setInterval(() => {
        left -= 1
        setTabCountdown(left)
        if (left <= 0) { clearInterval(tabTimerRef.current); setTabOverlay(false); setViolationNotice(null) }
      }, 1000)
      return
    }
    tabCountRef.current += 1
    setTabCount(tabCountRef.current)
    socket.sendProctoringEvent(eventType, tabCountRef.current)
    if (tabCountRef.current >= 3) { removeForViolations(); return }
    setViolationNotice({ title: copy[0], message: copy[1] })
    setTabOverlay(true)
    setTabCountdown(TAB_COUNTDOWN_SECS)
    clearInterval(tabTimerRef.current)
    let remaining = TAB_COUNTDOWN_SECS
    tabTimerRef.current = setInterval(() => {
      remaining -= 1
      setTabCountdown(remaining)
      if (remaining <= 0) { clearInterval(tabTimerRef.current); setTabOverlay(false); setViolationNotice(null) }
    }, 1000)
  }

  const handleFocusLoss = (reason) => {
    if (!proctoringActive || !channelProctoring.tab_switch_detect) return
    if (focusLostRef.current) return
    focusLostRef.current = true

    tabCountRef.current += 1
    setTabCount(tabCountRef.current)
    socket.sendProctoringEvent(
      reason === 'window_blurred' ? 'window_blurred' : 'tab_switched',
      tabCountRef.current
    )

    if (tabCountRef.current >= 3) { removeForViolations(); return }

    setTabOverlay(true)
    setTabCountdown(TAB_COUNTDOWN_SECS)
    clearInterval(tabTimerRef.current)
    let remaining = TAB_COUNTDOWN_SECS
    tabTimerRef.current = setInterval(() => {
      remaining -= 1
      setTabCountdown(remaining)
      if (remaining <= 0) dismissTabOverlay()
    }, 1000)
  }

  useEffect(() => {
    if (!proctoringActive || !channelProctoring.tab_switch_detect) return
    const onVisibility = () => { if (document.hidden) handleFocusLoss('tab_hidden') }
    const onBlur = () => handleFocusLoss('window_blurred')
    document.addEventListener('visibilitychange', onVisibility)
    window.addEventListener('blur', onBlur)
    return () => {
      document.removeEventListener('visibilitychange', onVisibility)
      window.removeEventListener('blur', onBlur)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [proctoringActive, channelProctoring.tab_switch_detect])

  // document.hasFocus() poll -- fallback for browsers/webviews that don't
  // fire blur/visibilitychange promptly (some in-app/WebView browsers,
  // some multi-monitor OS window managers). Ported over from TakeQuiz.jsx,
  // which already had this same fallback -- this live-quiz flow was
  // missing it, so a switch that those browsers don't announce via the
  // events above went completely undetected here even though the
  // self-paced flow already caught it. Skipped while document.hidden is
  // already true (the visibilitychange effect above already covers that).
  useEffect(() => {
    if (!proctoringActive || !channelProctoring.tab_switch_detect) return
    const id = setInterval(() => {
      if (!document.hidden && document.hasFocus && !document.hasFocus()) {
        handleFocusLoss('focus_poll')
      }
    }, 1500)
    return () => clearInterval(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [proctoringActive, channelProctoring.tab_switch_detect])

  useEffect(() => {
    if (!proctoringActive || !channelProctoring.fullscreen) return
    const onFsChange = () => {
      if (!document.fullscreenElement) {
        if (intentionalExitRef.current) {
          intentionalExitRef.current = false
          return
        }
        socket.sendProctoringEvent('fullscreen_exited')
        setShowQuit(true)
      }
    }
    document.addEventListener('fullscreenchange', onFsChange)
    return () => document.removeEventListener('fullscreenchange', onFsChange)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [proctoringActive, channelProctoring.fullscreen])

  useEffect(() => {
    if (!proctoringActive) return
    document.body.classList.add('quiz-active')
    return () => document.body.classList.remove('quiz-active')
  }, [proctoringActive])

  useEffect(() => () => clearInterval(tabTimerRef.current), [])

  const handleStay = async () => {
    setShowQuit(false)
    try {
      intentionalExitRef.current = false
      await document.documentElement.requestFullscreen()
    } catch {
      // Leave if fullscreen fails -- same fallback as TakeQuiz.jsx.
    }
  }

  const handleQuit = () => {
    setShowQuit(false)
    if (document.fullscreenElement) {
      intentionalExitRef.current = true
      document.exitFullscreen().catch(() => {})
    }
    clearStoredChannel(user?.id)
    clearFaceEnrolled(user?.id, joinedCodeRef.current)
    socket.leave()
    setJoined(false)
    setProctoringReady(false)
    setIntegrityConsent(false)
    setMonitorOk(false)
  }

  if (!joined) {
    return (
      <div className="page-wrap">
        {resumable ? (
          <ResumeCard
            channelName={resumable.name}
            onResume={handleResume}
            onJoinDifferent={handleJoinDifferent}
            resuming={resuming}
          />
        ) : (
          <JoinForm onJoin={handleJoin} />
        )}
      </div>
    )
  }

  const {
    channelInfo, users, quizState, question, locked, leaderboard,
    explainQuestion, isAdmin, submitAnswer, explainNext, explainPrev,
    participantViolations,
  } = socket

  // Device-availability gate -- the host who created this quiz already
  // passed the same check in the admin quiz form; this only ever blocks a
  // participant joining from a device the admin restricted, and is skipped
  // for the host itself since the host never "takes" the quiz. Snapshotted
  // on the channel at creation time (see app/live_session_manager.py /
  // app/routers/live.py) -- see app/services/device_config.py for the
  // resolution behind Quiz.device_restriction.
  if (channelInfo && !isAdmin && !isDeviceAllowed(channelInfo.device_restriction)) {
    return (
      <div className="page-wrap">
        <DeviceRestrictedNotice deviceRestriction={channelInfo.device_restriction} />
      </div>
    )
  }

  // Proctoring gate -- same permissions screen TakeQuiz.jsx uses, driven
  // by this channel's snapshotted quiz.proctoring config, blocking a
  // participant from the waiting room/questions until fullscreen/camera
  // (whichever this quiz's mode actually requires) are granted.
  if (channelInfo && !isAdmin && !proctoringReady) {
    const faceEnrollRequired = !!channelProctoring.camera && !!channelProctoring.face_identity
    // Skip re-capturing the ID photo on a reconnect/resume that already
    // enrolled one earlier in this same channel -- see faceEnrolledKey
    // above. Fullscreen/camera-permission itself still has to be
    // re-granted each reload (the browser doesn't persist that across
    // page loads), just not the actual photo capture + upload step.
    const alreadyEnrolled = loadFaceEnrolled(user?.id, joinedCodeRef.current || channelInfo.code)
    return (
      <QuizPermissions
        onReady={() => {
          // Tell the server so the admin's participant list can show this
          // student as actually ready, not just connected (see
          // useLiveSocket.js / app/live_session_manager.py Participant.ready).
          socket.sendProctoringReady()
          setProctoringReady(true)
          if (faceEnrollRequired) {
            saveFaceEnrolled(user?.id, joinedCodeRef.current || channelInfo.code)
          }
        }}
        requireCamera={!!channelProctoring.camera}
        requireFullscreen={!!channelProctoring.fullscreen}
        integrityConsent={integrityConsent}
        onIntegrityConsentChange={setIntegrityConsent}
        enableFaceEnroll={faceEnrollRequired && !alreadyEnrolled}
        token={token}
      />
    )
  }

  // Multi-monitor gate -- blocks a participant from the waiting room/
  // questions at all (not just logs an event after the fact) if a
  // second/extended display is connected, mirroring TakeQuiz.jsx /
  // PublicTakeQuiz.jsx. Only enforced when this channel's snapshotted
  // proctoring config has multi_monitor on; the host is never gated
  // since it never takes the quiz.
  if (channelInfo && !isAdmin && !!channelProctoring.multi_monitor && !monitorOk) {
    return (
      <MultiMonitorGate
        onReady={() => setMonitorOk(true)}
      />
    )
  }

  if (removed) {
    const resultHref = socket.removedAttemptId && socket.removedAttemptId > 0
      ? `/results/${socket.removedAttemptId}`
      : '/results'
    return (
      <div className="page-wrap">
        <div className="glass-panel fade-up max-w-[460px] my-12 mx-auto p-6 text-center">
          <h2 className="text-xl font-semibold mb-2">Test submitted</h2>
          <p className="text-sm text-white/60 mb-5">
            Your answers have been recorded.
          </p>
          <a className="btn btn-primary w-full inline-block" href={resultHref}>
            View results
          </a>
        </div>
      </div>
    )
  }

  return (
    <div className="page-wrap">
      {showQuit && (
        <QuitDialog onStay={handleStay} onQuit={handleQuit} />
      )}
      {tabOverlay && (
        <TabSwitchOverlay count={tabCount} countdown={tabCountdown} {...(violationNotice || {})} />
      )}
      {proctoringActive && <style>{FULLSCREEN_STYLE_TAG}</style>}
      {proctoringActive && !!channelProctoring.camera && (
        <LiveCameraMonitor
          enabled={proctoringActive && !!channelProctoring.camera}
          channelCode={channelInfo?.code || ''}
          token={token}
          onViolation={(eventType) => handleCameraViolation(eventType)}
        />
      )}
      {explainQuestion ? (
        <ExplainCard q={explainQuestion} isAdmin={isAdmin} onPrev={explainPrev} onNext={explainNext} order={getOptionOrder(explainQuestion)} />
      ) : quizState === 'finished' ? (
        <LeaderboardCard scores={leaderboard} finished showCorrect={isAdmin} />
      ) : quizState === 'waiting' || !question ? (
        channelInfo && (
          <WaitingRoom
            channelInfo={channelInfo}
            users={users}
            isAdmin={isAdmin}
            participantViolations={participantViolations}
          />
        )
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
          <LiveQuestionCard question={question} locked={locked} onAnswer={submitAnswer} order={getOptionOrder(question)} />
          {leaderboard.length > 0 && <LeaderboardCard scores={leaderboard} showCorrect={isAdmin} />}
        </div>
      )}
    </div>
  )
}
