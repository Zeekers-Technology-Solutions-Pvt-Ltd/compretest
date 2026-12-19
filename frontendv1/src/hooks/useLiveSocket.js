'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { resolveWsBase } from '../api/base'

// WebSockets connect straight to the backend (Next's rewrite proxy can't carry
// them) -- see resolveWsBase() in ../api/base.js.
function buildLiveWsUrl(code, token, link_token) {
  return `${resolveWsBase()}/live/ws/${code}?token=${token}&link=${link_token}`
}

const HEARTBEAT_INTERVAL_MS = 5000
// If no message (including our own ping's implicit round trip) has been
// seen from the server in this long, treat the socket as dead even if the
// browser hasn't fired onclose yet (common with flaky wifi / sleeping tabs).
const HEARTBEAT_TIMEOUT_MS = 12000
const RECONNECT_BASE_DELAY_MS = 1000
const RECONNECT_MAX_DELAY_MS = 15000

export function useLiveSocket() {
  const wsRef = useRef(null)
  const [connected, setConnected] = useState(false)
  const [reconnecting, setReconnecting] = useState(false)
  const [isAdmin, setIsAdmin] = useState(false)
  const [channelInfo, setChannelInfo] = useState(null) // { code, name, quiz_title }
  const [users, setUsers] = useState([])
  const [removedAttemptId, setRemovedAttemptId] = useState(null)
  const [quizState, setQuizState] = useState('waiting') // waiting | in_progress | finished
  const [question, setQuestion] = useState(null)
  const [correctIndex, setCorrectIndex] = useState(null)
  const [answerCounts, setAnswerCounts] = useState(null)
  const [answerTimes, setAnswerTimes] = useState(null) // [{ username, seconds }] for the just-ended question, admin-only
  const [avgAnswerTime, setAvgAnswerTime] = useState(null) // seconds, admin-only
  const [locked, setLocked] = useState(false)
  const [leaderboard, setLeaderboard] = useState([])
  const [explainQuestion, setExplainQuestion] = useState(null)
  const [error, setError] = useState('')
  // Host-only: proctoring events reported by participants (fullscreen
  // exit / tab switch / window blur), keyed by user_id -- see the
  // 'participant_violation' case above and sendProctoringEvent below.
  const [participantViolations, setParticipantViolations] = useState({})
  const [participantFrames, setParticipantFrames] = useState({})
  // Non-fatal, host-only heads-up (e.g. a live round's results failed to
  // save to the database even though the round itself finished normally --
  // see persist_warning in app/live_session_manager.py). Deliberately kept
  // separate from `error`, which the reconnect logic below treats as fatal
  // and disconnects on.
  const [warning, setWarning] = useState('')

  // Everything needed to open (or reopen) the socket, plus bookkeeping for
  // the heartbeat/reconnect loop. Kept in refs (not state) so timers always
  // see the latest values without having to be re-created on every render.
  const joinArgsRef = useRef(null) // { code, token, password, link_token }
  const heartbeatTimerRef = useRef(null)
  const watchdogTimerRef = useRef(null)
  const reconnectTimerRef = useRef(null)
  const reconnectAttemptsRef = useRef(0)
  const manuallyClosedRef = useRef(false)
  const lastSeenRef = useRef(0)

  const clearTimers = useCallback(() => {
    if (heartbeatTimerRef.current) {
      clearInterval(heartbeatTimerRef.current)
      heartbeatTimerRef.current = null
    }
    if (watchdogTimerRef.current) {
      clearInterval(watchdogTimerRef.current)
      watchdogTimerRef.current = null
    }
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current)
      reconnectTimerRef.current = null
    }
  }, [])

  const connectRef = useRef(() => {})

  const scheduleReconnect = useCallback(() => {
    if (manuallyClosedRef.current) return
    if (reconnectTimerRef.current) return // already scheduled

    const attempt = reconnectAttemptsRef.current
    const delay = Math.min(RECONNECT_BASE_DELAY_MS * 2 ** attempt, RECONNECT_MAX_DELAY_MS)
    reconnectAttemptsRef.current = attempt + 1
    setReconnecting(true)

    reconnectTimerRef.current = setTimeout(() => {
      reconnectTimerRef.current = null
      if (!manuallyClosedRef.current && joinArgsRef.current) {
        connectRef.current()
      }
    }, delay)
  }, [])

  const startHeartbeat = useCallback(() => {
    lastSeenRef.current = Date.now()

    heartbeatTimerRef.current = setInterval(() => {
      const ws = wsRef.current
      if (ws && ws.readyState === WebSocket.OPEN) {
        try {
          ws.send(JSON.stringify({ type: 'ping' }))
        } catch {
          /* send failed -- let the watchdog/onclose handle recovery */
        }
      }
    }, HEARTBEAT_INTERVAL_MS)

    // Since the channel isn't persistent (server can drop the socket
    // without a clean close frame reaching the client promptly), a
    // watchdog double-checks liveness independently of onclose.
    watchdogTimerRef.current = setInterval(() => {
      const ws = wsRef.current
      if (!ws) return
      const silentFor = Date.now() - lastSeenRef.current
      if (silentFor > HEARTBEAT_TIMEOUT_MS) {
        try { ws.close() } catch { /* ignore */ }
        // onclose below will pick up reconnection
      }
    }, HEARTBEAT_INTERVAL_MS)
  }, [])

  const connect = useCallback(() => {
    const args = joinArgsRef.current
    if (!args) return
    const { code, token, password, link_token } = args

    setError('')
    const ws = new WebSocket(buildLiveWsUrl(code, token, link_token))
    wsRef.current = ws

    ws.onopen = () => {
      setConnected(true)
      lastSeenRef.current = Date.now()
      ws.send(JSON.stringify({ type: 'join', password: password || undefined }))
      startHeartbeat()
      // Deliberately NOT resetting reconnectAttemptsRef/setReconnecting
      // here -- a raw TCP/WS open doesn't mean the join succeeded. If the
      // server accepts the socket and then immediately rejects/closes it
      // (bad token, evicted, channel gone, etc.), onopen still fires before
      // onclose, so resetting the backoff here caused the reconnect loop to
      // pin at RECONNECT_BASE_DELAY_MS forever instead of backing off --
      // see the 'joined' case below, which is the actual reconnect-success
      // signal.
    }

    ws.onmessage = (event) => {
      // Guard against a stale/superseded socket's handler still firing.
      // In dev, React StrictMode's double-invoke (mount -> cleanup ->
      // mount) can briefly leave two real connections alive for the same
      // user+channel -- the backend intentionally evicts the older one
      // (see _deliver_evict in app/live_session_manager.py), sending it a
      // fatal 'error' message before closing it. Without this check, that
      // OLD connection's onmessage closure -- which still points at the
      // same component's setError/setChannelInfo/etc, since StrictMode
      // reuses the same hook state across the double-invoke -- would wipe
      // out the state of the NEW, legitimate connection that replaced it,
      // kicking the user back to the join screen for no real reason.
      // Every other handler below (onclose) already has this same guard.
      if (wsRef.current !== ws) return

      lastSeenRef.current = Date.now()
      const msg = JSON.parse(event.data)
      switch (msg.type) {
        case 'joined':
          // The server has actually accepted this connection (token,
          // password, channel all checked out) -- this is the real signal
          // that the reconnect succeeded, not just the raw socket opening.
          setReconnecting(false)
          reconnectAttemptsRef.current = 0
          setChannelInfo(msg.channel)
          setIsAdmin(msg.is_admin)
          setQuizState(msg.channel.state)
          break
        case 'user_list':
          setUsers(msg.users)
          break
        case 'removed_submitted':
          setRemovedAttemptId(msg.attempt_id || -1)
          break
        case 'quiz_started':
          setQuizState('in_progress')
          setCorrectIndex(null)
          setLocked(false)
          break
        case 'question':
          setQuestion(msg)
          setCorrectIndex(null)
          setAnswerCounts(null)
          setAnswerTimes(null)
          setAvgAnswerTime(null)
          setLocked(false)
          break
        case 'question_locked':
          // Sent to participants: the round is over, but the correct answer
          // is withheld until the admin runs the explanation walkthrough.
          setLocked(true)
          break
        case 'question_ended':
          // Only the admin receives this (host-only review of the round).
          setCorrectIndex(msg.correct_index)
          setAnswerCounts(msg.counts || null)
          setAnswerTimes(msg.times || null)
          setAvgAnswerTime(msg.avg_time ?? null)
          setLocked(true)
          break
        case 'leaderboard':
          setLeaderboard(msg.scores)
          break
        case 'quiz_ended':
          setQuizState('finished')
          setLeaderboard(msg.final_leaderboard)
          // Quiz is over — clear the in-progress question so stale "current
          // question" UI (host view) doesn't linger after finish.
          setQuestion(null)
          setCorrectIndex(null)
          setAnswerCounts(null)
          setAnswerTimes(null)
          setAvgAnswerTime(null)
          setLocked(false)
          break
        case 'explain_question':
          setExplainQuestion(msg)
          break
        case 'ping':
          // Server-side liveness probe (e.g. seat-reclaim check) -- reply so
          // it doesn't mistake us for stale, but it's not user-facing state.
          try { ws.send(JSON.stringify({ type: 'pong' })) } catch { /* ignore */ }
          break
        case 'pong':
          break
        case 'error':
          // These are fatal/logic errors (bad password, channel gone, already
          // connected elsewhere) that the server follows with a close --
          // not a transient network blip -- so don't let the reconnect loop
          // keep hammering the same failure.
          manuallyClosedRef.current = true
          joinArgsRef.current = null
          clearTimers()
          setError(msg.message)
          break
        case 'persist_warning':
          // Non-fatal, host-only -- the round itself is fine and the socket
          // stays open; this just flags that saving the results to the
          // database failed. See useLiveSocket's `warning` state.
          setWarning(msg.message)
          break
        case 'participant_frame':
          setParticipantFrames(prev => ({
            ...prev,
            [msg.user_id]: {
              user_id: msg.user_id,
              username: msg.username,
              frame: msg.frame,
              face_count: msg.face_count,
              phone_detected: msg.phone_detected,
              updatedAt: Date.now(),
            },
          }))
          break
        case 'participant_violation':
          // Host-only -- a participant's client reported a proctoring
          // event (fullscreen exit / tab switch / window blur) via
          // sendProctoringEvent below. Keyed by user_id so LiveQuiz.jsx
          // can show a small per-participant badge instead of a growing
          // toast spam.
          setParticipantViolations(prev => ({
            ...prev,
            [msg.user_id]: {
              username: msg.username,
              event_type: msg.event_type,
              count: (prev[msg.user_id]?.count || 0) + 1,
            },
          }))
          break
      }
    }

    ws.onclose = () => {
      // Guard against a stale/superseded socket's onclose still firing --
      // same reasoning as the onmessage guard above. join() closes any
      // existing wsRef.current *before* opening a fresh socket, and resets
      // manuallyClosedRef to false for that fresh attempt (not knowing yet
      // whether the old socket's close event has fired). Without this
      // check, the OLD socket's onclose would see manuallyClosedRef still
      // false and call scheduleReconnect() on behalf of a connection that
      // was intentionally replaced -- opening a redundant extra socket a
      // second later, on top of the new one join() already opened. That
      // extra socket then gets evicted server-side (see
      // evict_other_connections/_deliver_evict in
      // app/live_session_manager.py), whose own close event schedules yet
      // another reconnect, and so on -- a self-sustaining ~1s reconnect
      // loop that never backs off, since each spurious attempt still
      // completes a real join (resetting reconnectAttemptsRef to 0) before
      // dying again.
      if (wsRef.current !== ws) return

      setConnected(false)
      clearTimers()
      wsRef.current = null
      if (!manuallyClosedRef.current) {
        scheduleReconnect()
      }
    }

    ws.onerror = () => {
      // Let onclose (which always follows onerror for a WebSocket) drive
      // the actual reconnect scheduling; this just avoids an unhandled
      // console error in some browsers.
    }
  }, [clearTimers, scheduleReconnect, startHeartbeat])

  useEffect(() => {
    connectRef.current = connect
  }, [connect])

  const join = useCallback((code, token, password, link_token) => {
    manuallyClosedRef.current = false
    reconnectAttemptsRef.current = 0
    joinArgsRef.current = { code, token, password, link_token }
    clearTimers()
    if (wsRef.current) {
      try { wsRef.current.close() } catch { /* ignore */ }
      wsRef.current = null
    }
    connect()
  }, [clearTimers, connect])

  const startQuiz = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: 'start_quiz' }))
  }, [])

  // `answer` shape depends on the question's type (see grade_live_answer in
  // app/live_session_manager.py): a plain option index for multiple_choice/
  // true_false, an array of indices for multiple_select, a {left: right}
  // object for matching, or a string for short_answer/essay. Previously
  // this only ever sent a single `option_index`, which is why anything
  // other than multiple_choice/true_false couldn't be answered in a live
  // round at all.
  const submitAnswer = useCallback((index, answer) => {
    wsRef.current?.send(JSON.stringify({ type: 'answer', index, answer }))
  }, [])

  const startExplain = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: 'start_explain' }))
  }, [])

  const explainNext = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: 'explain_next' }))
  }, [])

  const explainPrev = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: 'explain_prev' }))
  }, [])

  // Reports a proctoring event for THIS participant (see QuizProctoring.jsx
  // for the shared UI these pair with) -- the server logs it and forwards
  // a summary to the host (see the 'proctoring_event' handler in
  // app/routers/live.py). `count` is this client's own running tally so
  // the host sees it immediately without waiting on a second round trip.
  const sendProctoringEvent = useCallback((event_type, count) => {
    wsRef.current?.send(JSON.stringify({ type: 'proctoring_event', event_type, count }))
  }, [])

  // Tells the server this participant passed the QuizPermissions gate
  // (fullscreen/camera/ID checks) -- see LiveQuiz.jsx's onReady. Flips
  // this participant from "connected" to "ready" in the admin's
  // participant list (see LiveChannel.user_list() in
  // app/live_session_manager.py).
  const sendProctoringReady = useCallback(() => {
    wsRef.current?.send(JSON.stringify({ type: 'proctoring_ready' }))
  }, [])

  const leave = useCallback(() => {
    manuallyClosedRef.current = true
    joinArgsRef.current = null
    clearTimers()
    try { wsRef.current?.send(JSON.stringify({ type: 'leave' })) } catch { /* ignore */ }
    wsRef.current?.close()
  }, [clearTimers])

  useEffect(() => () => {
    manuallyClosedRef.current = true
    clearTimers()
    wsRef.current?.close()
  }, [clearTimers])

  return {
    connected, reconnecting, isAdmin, channelInfo, users, quizState, question,
    correctIndex, answerCounts, answerTimes, avgAnswerTime, locked, leaderboard, explainQuestion, error, warning,
    participantViolations, participantFrames, removedAttemptId,
    join, startQuiz, submitAnswer, leave, startExplain, explainNext, explainPrev, sendProctoringEvent, sendProctoringReady,
  }
}
