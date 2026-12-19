'use client'

import { useEffect, useState } from 'react'
import PasswordInput from '@/components/PasswordInput'
import QRCode from 'react-qr-code'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { useLiveSocket } from '../../../../hooks/useLiveSocket'
import { Loading, Spinner, CopyButton, Select } from '../../../../components/Shared'
import { useData } from '../../../../context/DataContext'
import { QuestionImage } from '../../../../components/QuestionAnswer'
import QuestionText, { MathText } from '../../../../components/QuestionText'
import EmojiIcon from '@/components/EmojiIcon'
// Falls back to the current origin when NEXT_PUBLIC_APP_URL isn't set (it's missing
// from .env.production), and is normalized to always end in exactly one
// slash so the concatenation below can't produce "...comlive/CODE" or
// "...com//live/CODE".
const FRONTEND_BASE = (process.env.NEXT_PUBLIC_APP_URL || (typeof window !== 'undefined' ? window.location.origin : '')).replace(/\/*$/, '/')
// ── Step 0: if this admin already has an open channel (e.g. they got
// disconnected, refreshed, or navigated away mid-session), let them
// reclaim it as host instead of being forced into creating a new one.
function MyChannelsPanel({ token,link, userId, toast, onRejoined,onCopy, refreshTick }) {
  const [channels, setChannels] = useState([])
  const [loading, setLoading] = useState(true)
  const [pending, setPending] = useState(null) // code currently being rejoined
  const [passwords, setPasswords] = useState({}) // code -> password draft

  useEffect(() => {
    let cancelled = false
    api.listLiveChannels(token)
      .then(list => {
        if (cancelled) return
        // Include 'finished' channels too -- a channel stays finished for
        // the entire post-quiz explain walkthrough, and the admin needs a
        // way back in if they reload mid-walkthrough. The channel is only
        // truly gone once they explicitly close it (which removes it from
        // the store entirely, so it won't show up here regardless).
        setChannels(list.filter(c => c.admin_user_id === userId))
      })
      .catch(() => { /* silent. This panel is a convenience, not critical path */ })
      .finally(() => !cancelled && setLoading(false))
    return () => { cancelled = true }
  }, [token, userId, refreshTick])

  const rejoin = (ch) => {
    setPending(ch.code)
    onRejoined(ch, passwords[ch.code] || '')
  }

  if (loading || channels.length === 0) return null

  return (
    <div className="glass-panel fade-up max-w-[480px] mb-5 p-6">
      <div className="flex items-center justify-between mb-3">
        <div className="text-xs text-white/40 font-semibold tracking-wide uppercase">
          Rejoin a channel you're already hosting
        </div>
        {link && <CopyButton value={link} label="Copy link" />}
      </div>
      <div className="flex flex-col gap-2.5">
        {channels.map(ch => (
          <div key={ch.code} className="flex flex-col gap-2 px-3 py-2.5 bg-white/[0.04] border border-white/10 rounded-lg">
            <div className="flex justify-between items-center">
              <div>
                <div className="font-semibold text-white/90">{ch.name} <span className="text-white/40 font-normal">· {ch.code}</span></div>
                <div className="text-[0.78rem] text-white/40">{ch.quiz_title} · {ch.participant_count} connected · {ch.state}</div>
              </div>
              <button className="btn btn-primary btn-sm" disabled={pending === ch.code} onClick={() => rejoin(ch)}>
                {pending === ch.code ? <Spinner sm /> : 'Rejoin as host'}
              </button>
            </div>
            {ch.locked && (
              <PasswordInput
                className="input"
                placeholder="Channel password"
                value={passwords[ch.code] || ''}
                onChange={e => setPasswords(p => ({ ...p, [ch.code]: e.target.value }))}
              />
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

// ── Step 1: pick a quiz, name the channel, optionally lock it ──────────────
function CreateChannelForm({ token, toast, onCreated }) {
  const [quizzes, setQuizzes] = useState([])
  const [loading, setLoading] = useState(true)
  const [quizId, setQuizId] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [timePerQuestion, setTimePerQuestion] = useState(20)
  // Live-session overrides — default to Fixed scoring (same marks for
  // every correct answer, no time weighting) with the leaderboard visible;
  // the host can switch to a time-based mode before opening the room.
  const [scoringMode, setScoringMode] = useState('fixed')
  const [showLeaderboard, setShowLeaderboard] = useState(true)
  const [creating, setCreating] = useState(false)

  useEffect(() => {
    api.adminQuizzes(token, '?quiz_type=live')
      .then(qs => {
        setQuizzes(qs)
        if (qs.length) setQuizId(String(qs[0].id))
      })
      .catch(e => toast(e.message, 'error'))
      .finally(() => setLoading(false))
  }, [])

  const create = async () => {
    if (!name.trim()) return toast('Channel name is required', 'error')
    if (!quizId) return toast('Pick a quiz', 'error')
    setCreating(true)
    try {
      const channel = await api.createLiveChannel(token, {
        name,
        quiz_id: Number(quizId),
        password: password || null,
        time_per_question: Number(timePerQuestion) || 20,
        scoring_mode: scoringMode,
        show_leaderboard: showLeaderboard,
      })
      onCreated(channel, password)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setCreating(false)
    }
  }

  if (loading) return <Loading />

  if (quizzes.length === 0) {
    return (
      <div className="text-center py-12 text-white/40">
        <div className="text-3xl mb-3"><EmojiIcon value="📡" /></div>
        You need at least one quiz marked as "Live" type (with questions) before starting a live channel.
        Set a quiz's type to Live from the Manage Quizzes page.
      </div>
    )
  }

  return (
    <div className="glass-panel fade-up max-w-[480px] p-6">
      <div className="flex flex-col gap-4">
        <Select label="Quiz" value={quizId} onChange={setQuizId}
          options={quizzes.map(q => ({ value: String(q.id), label: `${q.title} (${q.question_count ?? 0} questions)` }))} />
        <div className="input-group">
          <label className="input-label">Channel name</label>
          <input className="input" value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Period 3 – Live Round" />
        </div>
        <div className="input-group">
          <label className="input-label">Password (optional)</label>
          <input className="input" value={password} onChange={e => setPassword(e.target.value)} placeholder="Leave blank for an open channel" />
        </div>
        <div className="input-group">
          <label className="input-label">Seconds per question</label>
          <input className="input" type="number" min={5} value={timePerQuestion} onChange={e => setTimePerQuestion(e.target.value)} />
        </div>
        <Select
          label="Scoring mode"
          value={scoringMode}
          onChange={setScoringMode}
          options={[
            { value: 'fixed', label: 'Fixed. The same marks for every correct answer, regardless of speed' },
            { value: 'time_bonus', label: 'Time bonus. Marks increased by 10% for every second answered early, up to 100% extra' },
            { value: 'time_penalty', label: 'Time penalty. Marks reduced by 10% for every second of delay' },
            { value: 'neet', label: 'NEET style. Flat +1 for correct, −1 for wrong, no time weighting' },
          ]}
        />
        <Select
          label="Show leaderboard to participants"
          value={String(showLeaderboard)}
          onChange={value => setShowLeaderboard(value === 'true')}
          options={[
            { value: 'true', label: 'Yes. Participants see live rankings + final results' },
            { value: 'false', label: 'No. Only the host sees the leaderboard' },
          ]}
        />
        <button className="btn btn-primary w-full" onClick={create} disabled={creating}>
          {creating ? <Spinner sm /> : 'Create channel & open room'}
        </button>
      </div>
    </div>
  )
}

// ── Step 2: the live room (host view) ───────────────────────────────────────
function ExplainPanel({ q, onPrev, onNext }) {
  const total = q.counts.reduce((a, b) => a + b, 0)
  const times = (q.times || []).filter(t => t.seconds != null).sort((a, b) => a.seconds - b.seconds)
  return (
    <div className="glass-panel fade-up p-6">
      <div className="flex justify-between items-center mb-3">
        <div className="text-xs text-white/40 font-semibold tracking-wide uppercase">
          Review · Question {q.index + 1} of {q.total}
        </div>
        {q.avg_time != null && (
          <span className="text-xs text-white/40">⏱ Avg {q.avg_time}s</span>
        )}
      </div>
      <div className="mb-3.5"><QuestionText text={q.text} /></div>
      <QuestionImage src={q.image_url} />
      <div className="flex flex-col gap-2">
        {q.options.map((opt, i) => {
          const count = q.counts[i] || 0
          const pct = total ? Math.round((count / total) * 100) : 0
          const isCorrect = i === q.correct_option
          return (
            <div key={i} className={`relative overflow-hidden px-3 py-2 rounded-md flex justify-between items-center gap-2 border ${isCorrect ? 'bg-emerald-400/10 border-emerald-400/40' : 'bg-white/[0.04] border-white/10'}`}>
              <span className="leading-relaxed"><MathText text={opt} /></span>
              <div className="flex items-center gap-2">
                {q.option_images?.[i] && (
                  <img src={q.option_images[i]} alt={`Option ${i + 1}`} className="w-10 h-10 object-cover rounded" />
                )}
                <span className="font-head font-bold">{count} · {pct}%</span>
              </div>
            </div>
          )
        })}
      </div>
      {times.length > 0 && (
        <div className="mt-3.5">
          <div className="text-xs text-white/40 font-semibold tracking-wide uppercase mb-2">Time to answer</div>
          <div className="flex flex-col gap-1">
            {times.map(t => (
              <div key={t.username} className="flex justify-between text-[0.8rem] text-white/60 px-3 py-1.5 bg-white/[0.03] border border-white/10 rounded-md">
                <span>{t.username}</span>
                <span className="font-head font-bold text-white/80">{t.seconds}s</span>
              </div>
            ))}
          </div>
        </div>
      )}
      {q.explanation && (
        <div className="mt-3.5 p-3 bg-white/[0.04] border border-white/10 rounded-md text-[0.85rem] text-white/60">
          <span className="leading-relaxed"><MathText text={q.explanation} /></span>
        </div>
      )}
      <div className="flex justify-between mt-5">
        <button className="btn btn-ghost" onClick={onPrev} disabled={q.index === 0}>← Previous</button>
        <button className="btn btn-primary" onClick={onNext} disabled={q.index >= q.total - 1}>Next →</button>
      </div>
    </div>
  )
}

// Fullscreen QR view -- rendered as a fixed full-viewport overlay (same
// idea as a video player's fullscreen mode: the QR becomes the only thing
// on screen, sized as large as the viewport allows, so it can be read from
// across a room or scanned off a projector). Escape/backdrop/✕ all close it.
function QrFullscreenOverlay({ link, channelCode, onClose }) {
  useEffect(() => {
    const onKeyDown = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  return (
    <div
      role="presentation"
      onClick={onClose}
      className="fixed inset-0 z-[100] flex flex-col items-center justify-center gap-6 p-6 bg-black/90 backdrop-blur-sm fade-up"
    >
      <button
        type="button"
        onClick={onClose}
        aria-label="Close fullscreen QR code"
        className="absolute top-4 right-4 w-11 h-11 rounded-full flex items-center justify-center bg-white/10 border border-white/15 text-white hover:bg-white/20"
      >
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="w-5 h-5" aria-hidden="true">
          <path d="M18 6 6 18M6 6l12 12" />
        </svg>
      </button>

      {/* Stop propagation so tapping the card itself (or copying the link
          below it) doesn't close the overlay -- only the dark backdrop or
          the ✕/Escape do. */}
      <div
        role="presentation"
        onClick={e => e.stopPropagation()}
        className="flex flex-col items-center gap-5 max-w-full"
      >
        <div className="bg-white p-6 rounded-3xl shadow-glass-lg">
          <QRCode
            value={link}
            size={256}
            style={{ height: 'auto', width: 'min(72vw, 72vh, 480px)', maxWidth: '100%' }}
          />
        </div>
        <div className="flex flex-col items-center gap-1 text-center">
          <span className="font-head font-extrabold text-2xl tracking-[0.1em] text-white">{channelCode}</span>
          <span className="text-sm text-white/50 break-all">{link}</span>
        </div>
        <CopyButton value={link} label="Copy join link" />
      </div>
    </div>
  )
}

function HostRoom({ socket,link, channel, token,onCopy, toast, onReset }) {
  const {
    users, quizState, question, correctIndex, avgAnswerTime, answerTimes, leaderboard, startQuiz, leave,
    explainQuestion, startExplain, explainNext, explainPrev,
  } = socket
  const [closing, setClosing] = useState(false)
  const [showCameraMonitor, setShowCameraMonitor] = useState(false)
  const [monitorPage, setMonitorPage] = useState(0)
  const [expandedUserId, setExpandedUserId] = useState(null)
  const participantFrames = socket?.participantFrames || {}
  const participantViolations = socket?.participantViolations || {}
  const [qrFullscreen, setQrFullscreen] = useState(false)
  const readyCount = users.filter(u => u.is_admin || u.ready).length


  const doReset = async () => {
    setClosing(true)
    try {
      await api.closeLiveChannel(token, channel.code)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      leave()
      onReset()
    }
  }

  return (
    <div className="flex flex-col gap-6 max-w-[880px]">
      <div className="glass-panel fade-up p-6">
        <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto] gap-6">
          <div>
            <div className="flex justify-between items-start mb-2">
              <div>
                <div className="text-xs text-white/40 font-semibold tracking-wide uppercase mb-1">
                  Join code
                </div>
                <div className="flex items-center gap-3">
                  <span className="font-head font-extrabold text-3xl tracking-[0.1em] text-white">{channel.code}</span>
                  <CopyButton value={channel.code} label="Copy code" />
                </div>
                {link && (
                  <div className="mt-2.5">
                    <CopyButton value={link} label="Copy join link" />
                  </div>
                )}
              </div>
              <span className={`badge ${channel.locked ? 'badge-gray' : 'badge-blue'}`}>
                {channel.locked ? 'Password protected' : 'Open'}
              </span>
            </div>
            <div className="text-white/40 text-sm">{channel.quiz_title}</div>
            {(channel.scoring_mode || channel.show_leaderboard !== undefined) && (
              <div className="flex gap-2 mt-2 flex-wrap">
                {channel.scoring_mode && (
                  <span className="badge badge-gray" style={{ fontSize: '0.68rem' }}>
                    Scoring: {channel.scoring_mode.replace('_', ' ')}
                  </span>
                )}
                {channel.show_leaderboard !== undefined && (
                  <span className="badge badge-gray" style={{ fontSize: '0.68rem' }}>
                    Leaderboard: {channel.show_leaderboard ? 'visible to participants' : 'host only'}
                  </span>
                )}
              </div>
            )}
          </div>

          {/* Right-side column: full join link as a scannable QR code --
              participants on their own phones can join without typing the
              code or the URL. Tap/click to blow it up fullscreen (see the
              modal below) for scanning from across a room -- a 112px thumb
              often isn't readable from a projector or a few metres away.
              Kept on a white backing regardless of theme since a QR code
              needs strong contrast to scan reliably. */}
          {link && (
            <div className="flex sm:flex-col items-center gap-3 sm:gap-2 sm:pl-6 sm:border-l sm:border-white/10 sm:min-w-[9.5rem]">
              <button
                type="button"
                onClick={() => setQrFullscreen(true)}
                aria-label="View QR code fullscreen"
                className="bg-white p-2.5 rounded-xl shrink-0 cursor-zoom-in transition-transform duration-150 hover:scale-105 active:scale-95"
              >
                <QRCode value={link} size={112} style={{ height: 'auto', maxWidth: '100%', width: '112px' }} />
              </button>
              <button
                type="button"
                onClick={() => setQrFullscreen(true)}
                className="text-[0.68rem] text-white/40 hover:text-white/70 text-center underline decoration-dotted underline-offset-2"
              >
                Tap to view fullscreen
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Fullscreen QR overlay -- big enough to scan from across a room
          (e.g. projected on a screen). Closes on backdrop click, the ✕
          button, or Escape. */}
      {qrFullscreen && link && (
        <QrFullscreenOverlay link={link} channelCode={channel.code} onClose={() => setQrFullscreen(false)} />
      )}

      <div className="surface fade-up-1 p-6">
        <div className="flex flex-wrap justify-between items-center gap-2 border-b border-[var(--border)] pb-3.5 mb-4">
          <div className="flex items-center gap-2.5">
            <span className="text-xs font-head font-bold uppercase tracking-wider heading-text">
              Participants
            </span>
            <span className="inline-flex items-center rounded-full border border-[var(--border2)] bg-[var(--bg3)]/70 px-2.5 py-0.5 text-[0.7rem] font-semibold meta-text">
              Connected {users.length} · Ready {readyCount}
            </span>
          </div>
          {quizState === 'in_progress' && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border2)] bg-[var(--accent-dim)] px-3 py-0.5 text-xs font-semibold" style={{ color: 'var(--accent)' }}>
              <span className="live-dot" /> LIVE · Q{question ? question.index + 1 : '?'}/{question?.total ?? '?'}
            </span>
          )}
          {quizState === 'finished' && <span className="badge badge-gray">Finished</span>}
        </div>
        <div className="flex flex-col gap-2">
          {users.map(u => {
            const isReady = u.is_admin || u.ready
            const initial = (u.username || '?').trim().charAt(0).toUpperCase()
            return (
              <div
                key={u.user_id}
                className="flex justify-between items-center gap-3 rounded-2xl border border-[var(--border2)] bg-[var(--bg3)]/55 px-4 py-2.5"
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span
                    className="w-8 h-8 rounded-full flex items-center justify-center text-xs font-head font-bold shrink-0"
                    style={{ background: 'var(--accent-dim)', color: 'var(--accent)' }}
                  >
                    {initial}
                  </span>
                  <span className="font-semibold text-sm heading-text truncate">{u.username}</span>
                  {u.is_admin && (
                    <span
                      className="inline-flex items-center rounded-full border border-[var(--border2)] bg-[var(--accent-dim)] px-2.5 py-0.5 text-[0.68rem] font-semibold shrink-0"
                      style={{ color: 'var(--accent)' }}
                    >
                      Host
                    </span>
                  )}
                  {!u.is_admin && (
                    <span
                      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[0.68rem] font-semibold shrink-0 ${
                        isReady
                          ? 'border-emerald-500/35 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
                          : 'border-amber-500/35 bg-amber-500/12 text-amber-700 dark:text-amber-300'
                      }`}
                      title={isReady ? 'Passed permissions/ID checks' : 'Still completing fullscreen/camera/ID checks'}
                    >
                      {isReady ? '✓ Ready' : '◌ Verifying…'}
                    </span>
                  )}
                </div>
                {!u.is_admin && (
                  <span className="inline-flex items-center rounded-full border border-[var(--border2)] bg-[var(--card)] px-3 py-0.5 font-head font-bold text-xs heading-text shrink-0">
                    {u.score} <span className="meta-text font-normal ml-1">pts</span>
                  </span>
                )}
              </div>
            )
          })}
        </div>
      </div>

      {quizState === 'waiting' && (
        <button className="btn btn-primary w-full" onClick={startQuiz} disabled={users.length < 2}>
          {users.length < 2
            ? 'Waiting for at least one participant…'
            : readyCount < users.length
              ? `Start quiz (${users.length - readyCount} still verifying)`
              : 'Start quiz'}
        </button>
      )}

      {question && quizState === 'in_progress' && (
        <div className="glass-panel fade-up-2 p-6">
          <div className="flex justify-between items-center mb-2">
            <div className="text-xs font-medium text-slate-500 dark:text-white/40">Current question</div>
            <button
              type="button"
              onClick={() => { setMonitorPage(0); setExpandedUserId(null); setShowCameraMonitor(true) }}
              className="btn btn-secondary text-xs py-1 px-2.5"
            >
              Monitor cameras ({Object.keys(participantFrames || {}).length})
            </button>
            {avgAnswerTime != null && (
              <span className="text-xs text-white/40">⏱ Avg {avgAnswerTime}s</span>
            )}
          </div>
          <div className="mb-3"><QuestionText text={question.text} /></div>
          <QuestionImage src={question.image_url} />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            {question.options.map((opt, i) => (
              <div key={i} className={`px-3 py-2.5 rounded-lg text-[0.85rem] border flex items-center gap-2.5 transition-colors ${correctIndex === i ? 'bg-emerald-50 border-emerald-400 text-emerald-800 dark:bg-emerald-400/10 dark:border-emerald-400/40 dark:text-emerald-300' : 'bg-slate-50/80 border-slate-200 text-slate-700 dark:bg-white/[0.04] dark:border-white/10 dark:text-white/70'}`}>
                <span className={`w-6 h-6 rounded-md text-xs font-semibold flex items-center justify-center shrink-0 border ${correctIndex === i ? 'bg-emerald-500 text-white border-emerald-500' : 'bg-white border-slate-200 text-slate-500 dark:bg-white/10 dark:border-white/15 dark:text-white/70'}`}>
                  {String.fromCharCode(65 + i)}
                </span>
                {question.option_images?.[i] && (
                  <img src={question.option_images[i]} alt={`Option ${i + 1}`} className="w-8 h-8 object-cover rounded shrink-0" />
                )}
                <span className="leading-relaxed"><MathText text={opt} /></span>
              </div>
            ))}
          </div>
          {answerTimes && answerTimes.some(t => t.seconds != null) && (
            <div className="flex flex-col gap-1 mt-3">
              {answerTimes.filter(t => t.seconds != null).sort((a, b) => a.seconds - b.seconds).map(t => (
                <div key={t.username} className="flex justify-between text-[0.78rem] text-white/50 px-2.5 py-1 bg-white/[0.03] border border-white/10 rounded-md">
                  <span>{t.username}</span>
                  <span className="font-semibold text-white/70">{t.seconds}s</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {leaderboard.length > 0 && (
        <div className="glass-panel fade-up-3 p-6">
          <div className="flex items-center justify-between gap-3 mb-3 pb-2.5 border-b border-[var(--border)]">
            <div className="text-xs font-semibold uppercase tracking-wider meta-text">Leaderboard</div>
            <span className="text-xs meta-text">{leaderboard.length} participant{leaderboard.length === 1 ? '' : 's'}</span>
          </div>
          <ol className="flex flex-col gap-2 pl-0 list-none">
            {leaderboard.map((s, i) => (
              <li
                key={s.username}
                className="flex items-center justify-between gap-4 px-4 py-3 rounded-2xl border transition-colors"
                style={{
                  background: i === 0 ? 'rgba(251,191,36,0.10)' : 'var(--bg3)',
                  borderColor: i === 0 ? 'rgba(251,191,36,0.35)' : 'var(--border)',
                }}
              >
                <div className="flex items-center gap-3 min-w-0">
                  <span
                    className="w-7 h-7 rounded-full flex items-center justify-center text-xs font-head font-bold shrink-0 border"
                    style={
                      i === 0
                        ? { background: 'rgba(251,191,36,0.20)', borderColor: 'rgba(251,191,36,0.45)', color: '#b45309' }
                        : { background: 'var(--card2)', borderColor: 'var(--border)' }
                    }
                  >
                    {i + 1}
                  </span>
                  <span className="font-medium truncate heading-text">{s.username}</span>
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  {typeof s.correct_answers === 'number' && (
                    <span className="text-xs meta-text">{s.correct_answers} correct</span>
                  )}
                  <span className="font-head font-bold text-sm px-2.5 py-0.5 rounded-lg bg-[var(--accent-dim)] text-[var(--accent)]">
                    {s.score} pts
                  </span>
                </div>
              </li>
            ))}
          </ol>
        </div>
      )}

      {quizState === 'finished' && (
        explainQuestion ? (
          <ExplainPanel q={explainQuestion} onPrev={explainPrev} onNext={explainNext} />
        ) : (
          <button className="btn btn-primary w-full" onClick={startExplain}>
            Start explanation walkthrough
          </button>
        )
      )}

      <button className="btn btn-ghost" onClick={doReset} disabled={closing}>
        {closing ? <Spinner sm /> : '← Close this channel & start a new one'}
      </button>
      {showCameraMonitor && (() => {
        const candidates = users.filter(u => !u.is_admin)
        const PAGE_SIZE = 6
        const totalPages = Math.max(1, Math.ceil(candidates.length / PAGE_SIZE))
        const safePage = Math.min(monitorPage, totalPages - 1)
        const slice = candidates.slice(safePage * PAGE_SIZE, safePage * PAGE_SIZE + PAGE_SIZE)
        const expanded = expandedUserId ? candidates.find(u => u.user_id === expandedUserId) : null
        const expFrame = expanded ? participantFrames?.[expanded.user_id] : null
        const expViol = expanded ? participantViolations?.[expanded.user_id] : null
        return (
          <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
            <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-white/10 rounded-2xl shadow-2xl w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden">
              <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-white/10">
                <div className="flex items-center gap-3">
                  {expanded && (
                    <button
                      type="button"
                      onClick={() => setExpandedUserId(null)}
                      className="btn btn-secondary text-xs py-1 px-2.5"
                    >
                      ← Back to grid
                    </button>
                  )}
                  <h3 className="text-sm font-semibold tracking-wide text-slate-800 dark:text-white uppercase">
                    {expanded ? expanded.username : 'CANDIDATE MONITORING'}
                  </h3>
                  {!expanded && (
                    <span className="text-xs px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 dark:bg-white/10 dark:text-white/70">
                      {candidates.length} participant{candidates.length === 1 ? '' : 's'}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => { setShowCameraMonitor(false); setExpandedUserId(null) }}
                  className="btn btn-secondary text-xs py-1 px-2.5"
                >
                  Close
                </button>
              </div>

              <div className="p-5 overflow-y-auto flex-1">
                {expanded ? (
                  <div className="flex flex-col items-center gap-3">
                    <div className="relative w-full max-w-2xl aspect-[4/3] bg-slate-100 dark:bg-slate-800 rounded-xl overflow-hidden border border-slate-200 dark:border-white/10 flex items-center justify-center">
                      {expFrame?.frame ? (
                        <img src={expFrame.frame} alt={expanded.username} className="w-full h-full object-cover" />
                      ) : (
                        <span className="text-sm text-slate-400">Waiting for camera feed…</span>
                      )}
                      <div className="absolute top-3 right-3 flex items-center gap-2">
                        {expFrame?.phone_detected && (
                          <span className="px-2.5 py-1 rounded-full text-xs font-semibold bg-red-500 text-white">Phone detected</span>
                        )}
                        {expViol?.event_type && (
                          <span className="px-2.5 py-1 rounded-full text-xs font-semibold bg-amber-500 text-white">
                            {expViol.event_type.replaceAll('_', ' ')}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                    {slice.length === 0 ? (
                      <div className="col-span-full py-12 text-center text-sm text-slate-400">
                        No participants connected yet.
                      </div>
                    ) : slice.map(u => {
                      const f = participantFrames?.[u.user_id]
                      const v = participantViolations?.[u.user_id]
                      const hasAlert = Boolean(f?.phone_detected || (f && f.face_count !== 1) || v?.event_type)
                      return (
                        <button
                          key={u.user_id}
                          type="button"
                          onClick={() => setExpandedUserId(u.user_id)}
                          className={`group relative aspect-[4/3] rounded-xl overflow-hidden border text-left transition-all ${hasAlert ? 'border-amber-400 ring-2 ring-amber-400/20' : 'border-slate-200 dark:border-white/10 hover:border-indigo-400'}`}
                        >
                          {f?.frame ? (
                            <img src={f.frame} alt={u.username} className="w-full h-full object-cover" />
                          ) : (
                            <div className="w-full h-full bg-slate-100 dark:bg-slate-800 flex items-center justify-center text-xs text-slate-400">
                              No camera feed
                            </div>
                          )}
                          <div className="absolute top-2 right-2">
                            <span className={`px-2 py-0.5 rounded text-[10px] font-semibold uppercase ${f?.phone_detected ? 'bg-red-500 text-white' : hasAlert ? 'bg-amber-500 text-white' : 'bg-emerald-500 text-white'}`}>
                              {f?.phone_detected ? 'Alert' : hasAlert ? 'Check' : 'Live'}
                            </span>
                          </div>
                          <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-slate-900/80 via-slate-900/40 to-transparent px-3 py-2 flex items-center justify-between">
                            <span className="text-xs font-medium text-white truncate">{u.username}</span>
                            <span className="text-[10px] text-white/80">Click to expand</span>
                          </div>
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>

              {!expanded && totalPages > 1 && (
                <div className="flex items-center justify-between px-5 py-3 border-t border-slate-200 dark:border-white/10 bg-slate-50/70 dark:bg-slate-900">
                  <button
                    type="button"
                    disabled={safePage === 0}
                    onClick={() => setMonitorPage(p => Math.max(0, p - 1))}
                    className="btn btn-secondary text-xs py-1 px-3 disabled:opacity-40"
                  >
                    ← Prev slide
                  </button>
                  <span className="text-xs text-slate-500 dark:text-white/50">
                    Slide {safePage + 1} of {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={safePage >= totalPages - 1}
                    onClick={() => setMonitorPage(p => Math.min(totalPages - 1, p + 1))}
                    className="btn btn-secondary text-xs py-1 px-3 disabled:opacity-40"
                  >
                    Next slide →
                  </button>
                </div>
              )}
            </div>
          </div>
        )
      })()}

    </div>
  )
}

// ── Page ─────────────────────────────────────────────────────────────────────
export default function AdminLive() {
  const { token, user } = useAuth()
  const {link,setLink} =useData()
  const toast = useToast()
  const socket = useLiveSocket()
  const [channel, setChannel] = useState(null)
  // Bumped whenever a channel is created/closed so MyChannelsPanel refetches.
  const [refreshTick, setRefreshTick] = useState(0)

  const handleCreated = (created, password) => {
    setChannel(created)
    const link=FRONTEND_BASE+"live/"+created.code+"/"+created.link_token // FRONTEND_BASE always ends in "/" now
    console.log("link is",link)
    setLink(link)
    socket.join(created.code, token, password)
    setRefreshTick(t => t + 1)
  }

  // Reclaiming an existing channel — same join flow as creating one, just
  // sourced from the channel summary instead of the create-channel response.
  // summary.link_token now comes back from GET /live/channels for any
  // channel this admin owns (see list_channels in app/routers/live.py) --
  // without rebuilding `link` here, the "Copy join link"/QR code would stay
  // stuck on whatever the *previous* session's link was (or blank) after an
  // exit + rejoin, since nothing else ever repopulates the global `link`
  // outside of handleCreated.
  const handleRejoined = (summary, password) => {
    setChannel(summary)
    if (summary.link_token) {
      setLink(FRONTEND_BASE + "live/" + summary.code + "/" + summary.link_token)
    }
    socket.join(summary.code, token, password)
  }

  const handleReset = () => {
    setChannel(null)
    setRefreshTick(t => t + 1)

  }

  useEffect(() => {
    if (socket.error) toast(socket.error, 'error')
  }, [socket.error])

  useEffect(() => {
    // Non-fatal: the round finished fine, but saving one or more results
    // to the database failed (see persist_warning in
    // app/live_session_manager.py). Surfaced loudly since it doesn't show
    // up anywhere else -- the in-memory leaderboard looks identical either
    // way.
    if (socket.warning) toast(socket.warning, 'error')
  }, [socket.warning])

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">Live Quiz</h1>
        <p className="page-sub">Host a live, synchronized round for an existing quiz</p>
      </div>

      {!channel ? (
        <>
          {user && (
            <MyChannelsPanel
              token={token}
              link={link}
              userId={user.id}
              toast={toast}
              onRejoined={handleRejoined}
              refreshTick={refreshTick}
            />
          )}
          <CreateChannelForm token={token} toast={toast} onCreated={handleCreated} />
        </>
      ) : (
        <HostRoom socket={socket} channel={channel} link={link} token={token} toast={toast} onReset={handleReset} />
      )}

    </div>
  )
}
