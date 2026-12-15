'use client'

import { useEffect, useRef, useState } from 'react'
import EmojiIcon from '@/components/EmojiIcon'

// Shared proctoring UI — used by both the authenticated TakeQuiz flow and
// the guest PublicTakeQuiz flow so the two never drift from each other.

export const TAB_COUNTDOWN_SECS = 10

// Injected once (via <style>{FULLSCREEN_STYLE_TAG}</style>) while a quiz is
// active so the app shell doesn't compete with the fullscreen quiz surface.
// Toggled by adding/removing the `quiz-active` class on <body>.
// Only used by TakeQuiz — it's rendered inside AppShell (Sidebar <aside>,
// MobileHeader <header>, BottomNav #bottom-nav, content in <main>).
// PublicTakeQuiz is a standalone route outside AppShell, so it has nothing
// to hide and doesn't import this.
export const FULLSCREEN_STYLE_TAG = `
  body.quiz-active aside,
  body.quiz-active header,
  body.quiz-active #bottom-nav {
    display: none !important;
  }
  body.quiz-active main {
    margin: 0 !important;
    padding: 2rem 1rem 1.5rem !important;
    max-width: 100% !important;
  }
`

// ── Timer ────────────────────────────────────────────────────────────────
// Counts down to `end` (ISO timestamp) and calls onExpire() once, when the
// remaining time hits zero. Re-derives from `end` every tick rather than
// keeping its own countdown state, so it stays correct even if the tab was
// backgrounded and setInterval throttled.
export function Timer({ end, onExpire }) {
  const [remaining, setRemaining] = useState(() => Math.max(0, new Date(end).getTime() - Date.now()))

  // onExpire (usually `submit`) commonly gets a new function identity on
  // almost every render of the parent -- TakeQuiz.jsx/PublicTakeQuiz.jsx's
  // `submit` is a useCallback that depends on `answers`, which changes on
  // every answer selection. Depending on `onExpire` directly meant this
  // effect tore down and rebuilt its setInterval on every answer, and --
  // more importantly -- `firedExpire` is reinitialized to `false` on every
  // rebuild, so a rebuild landing right at expiry could let onExpire fire
  // more than once. Reading it through a ref avoids both problems.
  const onExpireRef = useRef(onExpire)
  useEffect(() => {
    onExpireRef.current = onExpire
  }, [onExpire])

  useEffect(() => {
    if (!end) return
    let firedExpire = false
    const tick = () => {
      const ms = Math.max(0, new Date(end).getTime() - Date.now())
      setRemaining(ms)
      if (ms <= 0 && !firedExpire) {
        firedExpire = true
        onExpireRef.current?.()
      }
    }
    tick()
    const id = setInterval(tick, 1000)
    return () => clearInterval(id)
  }, [end])

  const totalSecs = Math.floor(remaining / 1000)
  const hrs = Math.floor(totalSecs / 3600)
  const mins = Math.floor((totalSecs % 3600) / 60)
  const secs = totalSecs % 60
  const label = hrs > 0
    ? `${hrs}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
    : `${mins}:${String(secs).padStart(2, '0')}`

  const low = totalSecs <= 60
  const warn = !low && totalSecs <= 300

  return (
    <div
      className={[
        'flex items-center gap-2 rounded-full px-4 py-2 font-head font-bold text-sm shrink-0 border',
        low ? 'bg-rose-500/15 border-rose-500/30 text-rose-300 animate-pulse'
          : warn ? 'bg-amber-500/15 border-amber-500/30 text-amber-300'
            : 'bg-white/[0.05] border-white/10 text-white/80',
      ].join(' ')}
    >
      ⏱ {label}
    </div>
  )
}

// ── PreStartCountdown ───────────────────────────────────────────────────
// Shown after fullscreen/camera permissions are granted but before a
// quiz's scheduled_start has actually arrived — a "waiting room" with a
// live reverse countdown (59, 58, 57…) like a real placement exam, so the
// timed attempt (and its duration clock) only actually begins once the
// clock hits zero. Re-derives the remaining time from `startAt` every
// tick (same pattern as Timer above) so it can't drift if the tab is
// backgrounded, and fires `onStart` exactly once.
export function PreStartCountdown({ startAt, onStart }) {
  const [remaining, setRemaining] = useState(() => Math.max(0, Math.ceil((new Date(startAt).getTime() - Date.now()) / 1000)))

  // Same ref pattern as Timer's onExpireRef above -- keeps this effect's
  // setInterval independent of onStart's identity, and keeps `fired` from
  // being able to reset right at the countdown's zero point.
  const onStartRef = useRef(onStart)
  useEffect(() => {
    onStartRef.current = onStart
  }, [onStart])

  useEffect(() => {
    if (!startAt) {
      onStartRef.current?.()
      return
    }
    let fired = false
    const tick = () => {
      const secs = Math.max(0, Math.ceil((new Date(startAt).getTime() - Date.now()) / 1000))
      setRemaining(secs)
      if (secs <= 0 && !fired) {
        fired = true
        onStartRef.current?.()
      }
    }
    tick()
    const id = setInterval(tick, 250)
    return () => clearInterval(id)
  }, [startAt])

  return (
    <div className="page-wrap max-w-[480px]">
      <div className="glass-panel p-10 text-center fade-up">
        <div className="text-4xl mb-3">⏳</div>
        <h2 className="font-head font-bold text-xl text-white/90 mb-2">Get ready…</h2>
        <p className="text-sm text-white/45 mb-7">
          You're all set. The test will begin automatically the moment the clock hits zero. Stay in fullscreen.
        </p>
        <div className="font-head font-extrabold text-6xl text-accent-300" style={{ fontVariantNumeric: 'tabular-nums' }}>
          {remaining}
        </div>
        <p className="text-xs text-white/30 mt-4">second{remaining === 1 ? '' : 's'} remaining</p>
      </div>
    </div>
  )
}

// ── MultiMonitorGate ─────────────────────────────────────────────────────
// Shown after fullscreen/camera permissions are granted (and after the
// name/email gate for guests) but before the attempt itself is created --
// blocks a student from starting at all if a second/extended display is
// currently connected, rather than the previous behaviour (TakeQuiz.jsx /
// PublicTakeQuiz.jsx "Multi-monitor detection" effects) which only ever
// logged a 'multi_monitor_detected' proctoring event AFTER the exam had
// already started -- useful for review, but did nothing to stop the
// student from using a second screen throughout the whole attempt.
//
// Uses the Window Management API's screen.isExtended (boolean, no
// permission prompt needed just to read it) -- same feature already used
// by the post-hoc detection this replaces/complements. Where it isn't
// supported (Safari, most mobile browsers, older Chromium) there's no way
// to know, so -- consistent with the fullscreen feature-detect fallback in
// QuizPermissions.jsx -- this treats "unsupported" as an automatic pass
// rather than a dead end that blocks students on those browsers forever.
//
// Polls every 2s while blocked so a student who unplugs/disables the
// second display doesn't need to manually retry -- it clears itself and
// calls onReady the moment screen.isExtended goes false. A manual Recheck
// button is also offered for an immediate check without waiting for the
// poll.
export function MultiMonitorGate({ onReady }) {
  const supported = typeof window !== 'undefined' && typeof window.screen?.isExtended === 'boolean'
  const [blocked, setBlocked] = useState(false)
  const [checked, setChecked] = useState(false)

  const check = () => {
    if (!supported) {
      onReady?.()
      return
    }
    if (window.screen.isExtended) {
      setBlocked(true)
      setChecked(true)
    } else {
      onReady?.()
    }
  }

  useEffect(() => {
    check()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!blocked) return
    const id = setInterval(check, 2000)
    return () => clearInterval(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [blocked])

  if (!checked) {
    // Nothing to show while the (synchronous, near-instant) initial check
    // runs -- avoids a one-frame flash of the blocked screen for students
    // who only have one display.
    return null
  }

  return (
    <div className="page-wrap max-w-[480px]">
      <div className="glass-panel p-10 text-center fade-up">
        <div className="text-4xl mb-3"><EmojiIcon value="🖥️🖥️" /></div>
        <h2 className="font-head font-bold text-xl text-white/90 mb-2">Extra display detected</h2>
        <p className="text-sm text-white/45 mb-7">
          This quiz doesn't allow a second monitor or extended display. Please
          disconnect or disable any additional screens, then try again.
        </p>
        <button className="btn btn-primary w-full" onClick={check}>
          I've disconnected it · Recheck
        </button>
        <p className="text-xs text-white/30 mt-4">Checking automatically every couple seconds…</p>
      </div>
    </div>
  )
}

// ── QuitDialog ───────────────────────────────────────────────────────────
// Shown when the student exits fullscreen (Esc / browser chrome). They can
// re-enter fullscreen and keep going, or quit — which submits whatever's
// answered so far.
export function QuitDialog({ onStay, onQuit, submitting }) {
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-space-950/80 backdrop-blur-md p-4 animate-[fadeUp_0.25s_ease-out]">
      <div className="glass-panel w-full max-w-sm p-7 text-center shadow-glass-lg">
        <div className="text-3xl mb-3"><EmojiIcon value="⚠️" /></div>
        <h2 className="font-head font-bold text-lg text-white/90 mb-2">Exited fullscreen</h2>
        <p className="text-sm text-white/50 mb-6">
          The quiz requires fullscreen mode. Return to fullscreen to keep going, or quit now to submit your answers as they are.
        </p>
        <div className="flex gap-3">
          <button className="btn btn-ghost flex-1" onClick={onQuit} disabled={submitting}>
            {submitting ? 'Submitting…' : 'Quit & Submit'}
          </button>
          <button className="btn btn-primary flex-1" onClick={onStay} disabled={submitting}>
            Return to Quiz
          </button>
        </div>
      </div>
    </div>
  )
}

// ── TabSwitchOverlay ─────────────────────────────────────────────────────
// Shown briefly whenever the student switches away from the tab. Auto
// dismisses after TAB_COUNTDOWN_SECS — this is a warning, not a block; the
// actual violation is logged to the backend by the caller.
export function TabSwitchOverlay({ count, countdown, title = 'Tab switch detected', message = 'Leaving the quiz tab is recorded as a proctoring event.', maxViolations = 3 }) {
  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/85 backdrop-blur-lg p-4 animate-[fadeUp_0.2s_ease-out]">
      <div className="glass-panel w-full max-w-sm p-7 text-center shadow-glass-lg border border-rose-500/30">
        <div className="text-3xl mb-3"><EmojiIcon value="⚠️" /></div>
        <h2 className="font-head font-bold text-lg text-rose-300 mb-2">{title}</h2>
        <p className="text-sm text-white/70 mb-2">
          {message}
        </p>
        <p className="text-xs text-white/50 mb-4">
          Violation{count > 1 ? 's' : ''} this attempt: <b className="text-rose-300">{count} / {maxViolations}</b>
          {count >= maxViolations ? ' — Auto-submitting exam…' : ' (auto-submits at limit)'}
        </p>
        <div className="text-xs text-white/40">Resuming in {countdown}s…</div>
      </div>
    </div>
  )
}
