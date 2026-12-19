'use client'

import { useEffect, useState, useCallback, useRef } from 'react'
import { useParams, useRouter } from 'next/navigation'
import { api } from '../../../api'
import { useAuth } from '../../../context/AuthContext'
import { useToast } from '../../../context/ToastContext'
import { Loading, Spinner } from '../../../components/Shared'
import QuizPermissions from '../../../components/QuizPermissions'
import DeviceRestrictedNotice from '../../../components/DeviceRestrictedNotice'
import { isDeviceAllowed } from '../../../utils/deviceDetect'
import QuestionText from '../../../components/QuestionText'
import QuestionPalette from '../../../components/QuestionPalette'
import { AnswerInput, AnswerReview, gradeStatus, isAnswered, QuestionImage } from '../../../components/QuestionAnswer'
import { shuffleOptions } from '../../../utils/shuffle'
import { createGazeTracker, GazeTrackerUnavailable } from '../../../utils/gazeTracker'
import { Timer, QuitDialog, TabSwitchOverlay, PreStartCountdown, MultiMonitorGate, TAB_COUNTDOWN_SECS } from '../../../components/QuizProctoring'
import EmojiIcon from '@/components/EmojiIcon'

// Same cadence as TakeQuiz.jsx's camera frame capture.
const PROCTORING_FRAME_INTERVAL_MS = Math.max(
  1000,
  Number(process.env.NEXT_PUBLIC_PROCTORING_FRAME_INTERVAL_SECONDS || 1.5) * 1000
)
const GAZE_SAMPLE_INTERVAL_MS = 700

// Multi-monitor re-check interval -- same cadence as TakeQuiz.jsx.
const MULTI_MONITOR_POLL_MS = 15000

// Tracks, per quiz link + guest email, whether this guest has already
// completed ID-photo enrollment for THIS quiz. Recapturing/re-uploading an
// ID photo every time the page reloads or the guest reconnects mid-exam
// (network blip, accidental refresh, tab crash) makes no sense -- the
// point of face_identity is a ONE-TIME reference photo compared against
// live frames for the rest of the attempt, not a repeat-per-reconnect
// step. Mirrors the same fix already applied in LiveQuiz.jsx / TakeQuiz.jsx.
const FACE_ENROLLED_PREFIX = 'publicTakeQuiz:faceEnrolled:'

function faceEnrolledKey(slug, email) {
  return `${FACE_ENROLLED_PREFIX}${slug}:${email}`
}

function loadFaceEnrolled(slug, email) {
  if (!slug || !email) return false
  try {
    return localStorage.getItem(faceEnrolledKey(slug, email)) === '1'
  } catch {
    return false
  }
}

function saveFaceEnrolled(slug, email) {
  if (!slug || !email) return
  try {
    localStorage.setItem(faceEnrolledKey(slug, email), '1')
  } catch {
  }
}

function clearFaceEnrolled(slug, email) {
  if (!slug || !email) return
  try {
    localStorage.removeItem(faceEnrolledKey(slug, email))
  } catch {
  }
}

// Standalone page — no auth, no sidebar/shell. Anyone with the public link
// lands here directly (see App.jsx: /public/:slug is outside the auth wall).
//
// Mirrors the proctoring + shuffling behaviour of the authenticated
// TakeQuiz flow (fullscreen gate, tab-switch detection, answer shuffling,
// duration timer) so a guest attempt is held to the same integrity/settings
// contract as a logged-in one — see app/routers/public.py for the matching
// backend-side deadline enforcement and proctoring event log.
export default function PublicTakeQuiz() {
  const { slug } = useParams()
  const router = useRouter()
  const toast = useToast()
  // A logged-in visitor should take this catalog quiz as themselves --
  // scored against their account, showing up in their own Results/
  // Dashboard/Progress -- rather than through the guest name/email gate
  // below. can_user_access_quiz (app/services/quiz_access.py) already lets
  // any authenticated user start a public_catalog quiz by id through the
  // ordinary authenticated flow (POST /user/quizzes/{id}/start, the same
  // route (protected)/quiz/[id]/take/page.jsx uses) with no assignment or
  // organization membership required -- so once we know who's asking and
  // which quiz this public slug maps to, redirect there instead of ever
  // showing the guest gate.
  const { user, loading: authLoading } = useAuth()

  const [quiz, setQuiz]           = useState(null)
  const [loading, setLoading]     = useState(true)
  const [error, setError]         = useState('')

  // gate (name/email) → taking (permissions, then optional wait-room
  // countdown, then questions) → result. The attempt itself is no longer
  // created on the gate form submit — see beginAttempt below — so a
  // scheduled-start quiz doesn't spend its duration clock (or hit the
  // backend's 403) while the guest is still granting fullscreen.
  const [stage, setStage]         = useState('gate')
  const [name, setName]           = useState('')
  const [email, setEmail]         = useState('')
  const [guestInfo, setGuestInfo] = useState(null)   // {name, email} captured at the gate
  const [starting, setStarting]   = useState(false)
  const [startError, setStartError] = useState('')
  const [ready, setReady]         = useState(false)
  const [integrityConsent, setIntegrityConsent] = useState(false)
  // Gates attempt start on a single-display check -- see MultiMonitorGate
  // in QuizProctoring.jsx.
  const [monitorOk, setMonitorOk] = useState(false)
  const startAttemptedRef = useRef(false)
  const startRetryRef     = useRef(null)
  // Same per-question timing approach as TakeQuiz.jsx, minus the
  // progress-autosave wiring (guests have no PUT .../progress endpoint) —
  // this accumulator is only read once, at final submit.
  const questionTimesRef = useRef({})
  const questionStartRef = useRef(null)

  const [attempt, setAttempt]     = useState(null)   // PublicAttemptOut (has attempt_token)
  const [questions, setQuestions] = useState([])
  const [answers, setAnswers]     = useState({})
  const answersRef = useRef({})
  const [bookmarks, setBookmarks] = useState([])
  const [current, setCurrent]     = useState(0)
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult]       = useState(null)

  // quit dialog — shown when user presses Esc / exits fullscreen
  const [showQuit, setShowQuit]   = useState(false)

  // tab-switch overlay
  const [tabCount, setTabCount]         = useState(0)
  const [tabOverlay, setTabOverlay]     = useState(false)
  const [overlayMeta, setOverlayMeta]   = useState({ title: 'Tab switch detected', message: 'Leaving the quiz tab is recorded as a proctoring event.' })
  const [tabCountdown, setTabCountdown] = useState(TAB_COUNTDOWN_SECS)
  const tabCountRef = useRef(0)
  const tabTimerRef = useRef(null)

  // Guest proctoring session -- see api.publicStartProctoring. Camera
  // signals stay off for guests (backend forces that regardless of quiz
  // config); browser-observed signals (tab switch, window blur,
  // fullscreen exit, multi-monitor, copy/paste) are still logged to it.
  const [proctoringSessionId, setProctoringSessionId] = useState(null)

  // ── Camera / proctoring ──────────────────────────────────────────────
  // Same approach as TakeQuiz.jsx: an invisible <video> stays mounted so
  // frame analysis and gaze tracking keep running; no camera UI/status is
  // shown to the guest. Only active at all when this quiz's resolved
  // proctoring config has `camera` on (see quiz.proctoring below) -- most
  // public links won't.
  const frameTimerRef = useRef(null)
  const cameraStreamRef = useRef(null)
  const cameraPreviewRef = useRef(null)
  const detectorErrorRef = useRef(false)
  const detectorErrorNotifiedRef = useRef(false)
  const detectorRetryTimeoutRef = useRef(null)

  useEffect(() => {
    api.publicQuiz(slug)
      .then(setQuiz)
      .catch(e => setError(e.message))
      .finally(() => setLoading(false))
  }, [slug])

  // Fires once both the quiz (has .id) and the auth check have resolved --
  // see the redirect rationale in the comment above.
  useEffect(() => {
    if (authLoading || loading || !quiz || !user) return
    router.replace(`/quiz/${quiz.id}/take`)
  }, [authLoading, loading, quiz, user, router])

  const requireSingleMonitor = !!quiz?.proctoring?.multi_monitor

  // Gate submit no longer calls /start — it just captures who's taking
  // the quiz and moves into the permissions/countdown stage. This mirrors
  // TakeQuiz.jsx: the attempt (and its server-side duration clock) is only
  // created once fullscreen is granted AND any scheduled_start has
  // actually arrived — previously this fired immediately on form submit,
  // which started a scheduled quiz's clock (or hit the backend's 403)
  // before the guest had even granted fullscreen.
  const submitGate = (e) => {
    e.preventDefault()
    if (!name.trim()) {
      toast('Please enter your name', 'error')
      return
    }
    if (!email.trim()) {
      toast('Please enter your email', 'error')
      return
    }
    setGuestInfo({ name: name.trim(), email: email.trim() })
    setStage('taking')
  }

  const beginAttempt = useCallback(async () => {
    if (startAttemptedRef.current || !guestInfo) return
    startAttemptedRef.current = true
    setStarting(true)
    try {
      const a = await api.publicStart(slug, guestInfo)
      // Same option-shuffling contract as TakeQuiz: only when the quiz has
      // randomize_answers on, and only for question types with options.
      // The backend always scores by original option index — optionOrder
      // is a display-only mapping, resolved back in QuestionAnswer.jsx.
      const ordered = (a.questions || []).map(question => {
        if (!quiz?.randomize_answers || !['multiple_choice', 'true_false', 'multiple_select'].includes(question.question_type)) return question
        const { options, order } = shuffleOptions(question.options)
        return { ...question, options, optionOrder: order }
      })
      setQuestions(ordered)
      setAttempt(a)

      // Start the risk-scored proctoring session -- mirrors TakeQuiz.jsx's
      // startProctoringSession call, gated on the same integrity-consent
      // checkbox surfaced in QuizPermissions below. Best-effort: a guest's
      // exam still proceeds even if this fails.
      if (integrityConsent) {
        api.publicStartProctoring(a.attempt_token, a.id)
          .then(session => setProctoringSessionId(session.id))
          .catch(() => {
            toast('Integrity monitoring could not be started. Your exam can continue.', 'info')
          })
      }
    } catch (e) {
      // Only the "not started yet" 403 is transient -- right at the
      // scheduled boundary the guest's own countdown can fire a beat
      // before the server agrees it's time (clock drift), so that one
      // retries shortly instead of surfacing a scary error for something
      // that resolves itself in a second or two. Every other 403 (quiz
      // time ended, retakes disallowed, max attempts reached) is
      // permanent -- retrying those forever just hammers /start every
      // 1.5s with the same rejection, so they fall through to
      // setStartError below instead.
      const isNotStartedYet = e.status === 403 && e.detail?.message === 'Quiz not started yet'
      if (isNotStartedYet) {
        startAttemptedRef.current = false
        startRetryRef.current = setTimeout(() => beginAttempt(), 1500)
        return
      }
      toast(e.message || 'Unable to start quiz.', 'error')
      setStartError(e.message)
    } finally {
      setStarting(false)
    }
  }, [slug, guestInfo, quiz, integrityConsent, toast])

  // Once permissions are granted, either start immediately (no scheduled
  // wait needed) or let the PreStartCountdown screen below call
  // beginAttempt itself once its countdown hits zero.
  useEffect(() => {
    if (!ready || !quiz || !guestInfo || attempt || starting || startError) return
    if (requireSingleMonitor && !monitorOk) return
    const startAt = quiz.scheduled_start
    if (startAt && new Date(startAt).getTime() > Date.now()) return
    beginAttempt()
  }, [ready, quiz, guestInfo, attempt, starting, startError, beginAttempt, requireSingleMonitor, monitorOk])

  useEffect(() => () => clearTimeout(startRetryRef.current), [])

  const flushCurrentQuestionTime = useCallback(() => {
    const s = questionStartRef.current
    if (!s) return
    const elapsed = (Date.now() - s.startedAt) / 1000
    questionTimesRef.current[s.qId] = (questionTimesRef.current[s.qId] || 0) + elapsed
    questionStartRef.current = null
  }, [])

  useEffect(() => {
    if (!attempt || !questions.length) return
    const q = questions[current]
    if (!q) return
    questionStartRef.current = { qId: q.id, startedAt: Date.now() }
    return () => flushCurrentQuestionTime()
  }, [current, attempt, questions, flushCurrentQuestionTime])

  const select = (q, value) => {
    setAnswers(prev => {
      const next = { ...prev, [q.id]: value }
      answersRef.current = next
      return next
    })
  }

  // Bookmarking has no server-side persistence for guests (there's no
  // progress-save endpoint on the public router, unlike the authenticated
  // flow's PUT /user/attempts/{id}/progress) — it's local-only for the
  // duration of the attempt, same lifetime as `answers` above. Only
  // rendered/toggleable at all when quiz.allow_bookmarking is on.
  const toggleBookmark = (q) => {
    setBookmarks(prev => {
      const next = prev.includes(q.id) ? prev.filter(x => x !== q.id) : [...prev, q.id]
      if (attempt) {
        api.publicRecordEvent(attempt.attempt_token, attempt.id, {
          event_type: 'question_bookmarked',
          metadata: { question_id: q.id, bookmarked: next.includes(q.id) },
        }).catch(() => {})
      }
      return next
    })
  }

  const submit = useCallback(async () => {
    if (submitting || !attempt) return
    setSubmitting(true)

    // Stop camera-based proctoring capture immediately -- otherwise the
    // frame-send interval (frameTimerRef) can fire again after
    // publicEndProctoring() below has already ended the session
    // server-side, causing a stray frame-analysis fetch error against a
    // session that no longer accepts frames.
    clearInterval(frameTimerRef.current)
    cameraStreamRef.current
      ?.getTracks()
      .forEach((track) => {
        track.onended = null
        track.stop()
      })
    cameraStreamRef.current = null

    if (document.fullscreenElement) {
      intentionalExitRef.current = true
      await document.exitFullscreen().catch(() => {})
    }
    try {
      flushCurrentQuestionTime()
      // publicSubmit's own request body already carries the freshest
      // answers + question_times, and submit_public_attempt already logs
      // its own 'test_submitted' AttemptActivity row server-side (see
      // app/routers/public.py) -- the separate client-side event call that
      // used to sit here awaited was a pure duplicate network round trip
      // on the critical submit path, removed.
      const r = await api.publicSubmit(attempt.attempt_token, attempt.id, answersRef.current, questionTimesRef.current)

      if (proctoringSessionId) {
        api.publicEndProctoring(attempt.attempt_token, attempt.id).catch(() => {})
      }

      setResult(r)
      setStage('result')
      clearFaceEnrolled(slug, guestInfo?.email)
      toast('Quiz submitted!', 'success')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setSubmitting(false)
    }
  }, [attempt, answers, submitting, toast, flushCurrentQuestionTime, proctoringSessionId])

  // NOTE: risk-score polling (GET /proctoring/.../risk) has been removed
  // from this guest-facing client entirely -- no periodic risk request is
  // made from this page anymore, and there is no client-side
  // auto-submit-on-high-risk behavior. Risk is still computed and stored
  // server-side from the proctoring events this page logs (tab switches,
  // fullscreen exits, etc.); it's just no longer fetched or acted on here.

  // ── fullscreen change — show quit dialog if guest escapes ─────────────
  // Only enforced when this quiz's resolved proctoring config actually
  // requires fullscreen (easy-mode links don't).
  useEffect(() => {
    if (!ready || !quiz?.proctoring?.fullscreen) return
    const onFsChange = () => {
      if (!document.fullscreenElement) {
        if (intentionalExitRef.current) {
          intentionalExitRef.current = false
          return
        }
        setShowQuit(true)
      }
    }
    document.addEventListener('fullscreenchange', onFsChange)
    return () => document.removeEventListener('fullscreenchange', onFsChange)
  }, [ready, quiz])

  const handleStay = async () => {
    setShowQuit(false)
    try {
      await document.documentElement.requestFullscreen()
    } catch {
      // don't lock the guest out if this fails
    }
  }

  const handleQuit = () => {
    setShowQuit(false)
    submit()
  }

  // ── focus-loss detection (tab switch / alt-tab / window blur) ─────────
  // See the longer note in TakeQuiz.jsx for why three signals (visibility-
  // change, window blur, and a hasFocus() poll) are used, and why none of
  // them can see a system-level overlay drawn over the browser by another
  // app (e.g. Android's Assistant "circle to search") -- that's an OS
  // sandboxing guarantee no website can see around; the practical fix for
  // exams where that matters is disallowing mobile via device_restriction.
  const focusLostRef = useRef(false)

  // Same purpose as TakeQuiz.jsx's intentionalExitRef: set right before
  // this component calls exitFullscreen() itself (on submit), so the
  // fullscreenchange listener below doesn't mistake our own intentional
  // exit for the guest leaving fullscreen and pop the quit dialog.
  const intentionalExitRef = useRef(false)

  const dismissTabOverlay = useCallback(() => {
    clearInterval(tabTimerRef.current)
    setTabOverlay(false)
    setTabCountdown(TAB_COUNTDOWN_SECS)
    focusLostRef.current = false
  }, [])

  const MAX_VIOLATION_STRIKES = 3
  const VIOLATION_TITLES = {
    phone_detected: 'Mobile phone detected',
    object_detected: 'Prohibited object detected',
    multiple_faces: 'Multiple faces detected',
    multi_face: 'Multiple faces detected',
    no_face: 'Face not detected',
    face_missing: 'Face not detected',
    face_mismatch: 'Face mismatch detected',
    gaze_away: 'Gaze away detected',
  }
  const registerViolation = useCallback((message, reason) => {
    tabCountRef.current += 1
    setTabCount(tabCountRef.current)
    const count = tabCountRef.current
    const title = VIOLATION_TITLES[reason] || 'Proctoring violation detected'
    if (count >= MAX_VIOLATION_STRIKES) {
      toast(`${message} (Strike ${count}/${MAX_VIOLATION_STRIKES}) — Quiz auto-submitted.`, 'error')
      clearInterval(tabTimerRef.current)
      setTabOverlay(false)
      submit()
      return
    }
    setOverlayMeta({ title, message })
    setTabOverlay(true)
    setTabCountdown(TAB_COUNTDOWN_SECS)
    clearInterval(tabTimerRef.current)
    let remaining = TAB_COUNTDOWN_SECS
    tabTimerRef.current = setInterval(() => {
      remaining -= 1
      setTabCountdown(remaining)
      if (remaining <= 0) dismissTabOverlay()
    }, 1000)
    toast(`${message} (Warning ${count}/${MAX_VIOLATION_STRIKES})`, 'warning')
  }, [toast, submit, dismissTabOverlay])

  const handleFocusLoss = useCallback((reason) => {
    if (!ready || !quiz?.proctoring?.tab_switch_detect) return
    if (focusLostRef.current) return
    focusLostRef.current = true
    tabCountRef.current += 1
    setTabCount(tabCountRef.current)
    if (attempt) {
      api.publicRecordEvent(attempt.attempt_token, attempt.id, {
        event_type: 'tab_visibility_changed',
        metadata: { count: tabCountRef.current, reason, hidden: document.hidden },
      }).catch(() => {})
    }
    if (tabCountRef.current >= MAX_VIOLATION_STRIKES) {
      toast(`Tab switch / focus loss detected (Strike ${tabCountRef.current}/${MAX_VIOLATION_STRIKES}) — Quiz auto-submitted.`, 'error')
      clearInterval(tabTimerRef.current)
      setTabOverlay(false)
      submit()
      return
    }
    toast(`Warning ${tabCountRef.current}/${MAX_VIOLATION_STRIKES}: Do not leave the exam tab.`, 'warning')
    setOverlayMeta({ title: 'Tab switch detected', message: 'Leaving the quiz tab is recorded as a proctoring event.' })
    setTabOverlay(true)
    setTabCountdown(TAB_COUNTDOWN_SECS)
    clearInterval(tabTimerRef.current)
    let remaining = TAB_COUNTDOWN_SECS
    tabTimerRef.current = setInterval(() => {
      remaining -= 1
      setTabCountdown(remaining)
      if (remaining <= 0) dismissTabOverlay()
    }, 1000)
  }, [ready, quiz, dismissTabOverlay, attempt, toast, submit])

  // Tab hidden → routed through handleFocusLoss so it both logs the event
  // AND surfaces the overlay + violation counter (mirrors the TakeQuiz fix —
  // previously this only logged silently and the overlay/counter never fired
  // for guests). Tab visible again is just informational.
  useEffect(() => {
    if (!attempt?.id || !ready) return
    const onVisibility = () => {
      if (document.hidden) {
        handleFocusLoss('tab_hidden')
      } else {
        api.publicRecordEvent(attempt.attempt_token, attempt.id, {
          event_type: 'tab_visible',
          metadata: { hidden: false, visibilityState: document.visibilityState },
        }).catch(() => {})
      }
    }
    document.addEventListener('visibilitychange', onVisibility)
    return () => document.removeEventListener('visibilitychange', onVisibility)
  }, [attempt, ready, handleFocusLoss])

  // window 'blur' -- previously not wired at all for guests, so alt-tabbing
  // to another app without the tab itself becoming "hidden" went completely
  // undetected here.
  useEffect(() => {
    if (!ready || !quiz?.proctoring?.tab_switch_detect) return
    const onWindowBlur = () => handleFocusLoss('window_blurred')
    window.addEventListener('blur', onWindowBlur)
    return () => window.removeEventListener('blur', onWindowBlur)
  }, [ready, quiz, handleFocusLoss])

  // document.hasFocus() poll -- fallback for browsers/webviews that don't
  // fire blur/visibilitychange promptly.
  useEffect(() => {
    if (!ready || !quiz?.proctoring?.tab_switch_detect) return
    const id = setInterval(() => {
      if (!document.hidden && document.hasFocus && !document.hasFocus()) {
        handleFocusLoss('focus_poll')
      }
    }, 1500)
    return () => clearInterval(id)
  }, [ready, quiz, handleFocusLoss])

  useEffect(() => () => clearInterval(tabTimerRef.current), [])

  // ── risk-scored proctoring events (fullscreen exit, copy/paste) ───────
  // Mirrors TakeQuiz.jsx's "Proctoring events" effect. window_blurred/
  // tab_switched are already logged (and counted/overlaid) from
  // handleFocusLoss above, so they aren't duplicated here.
  useEffect(() => {
    if (!ready || !proctoringSessionId || !attempt) return

    const log = (event_type) =>
      api.publicRecordProctoringEvent(attempt.attempt_token, attempt.id, { event_type }).catch(() => {})

    const onFullscreen = () => {
      if (!document.fullscreenElement) {
        // Our own intentional exit (submit/auto-submit) -- the other
        // fullscreenchange listener above is what consumes/resets this
        // flag, so skip logging a violation here without touching it.
        if (intentionalExitRef.current) return
        log('fullscreen_exited')
      }
    }
    const onCopy = () => log('copy_attempt')
    const onPaste = () => log('paste_attempt')

    document.addEventListener('fullscreenchange', onFullscreen)
    document.addEventListener('copy', onCopy)
    document.addEventListener('paste', onPaste)
    return () => {
      document.removeEventListener('fullscreenchange', onFullscreen)
      document.removeEventListener('copy', onCopy)
      document.removeEventListener('paste', onPaste)
    }
  }, [ready, proctoringSessionId, attempt])

  // ── multi-monitor detection ────────────────────────────────────────────
  useEffect(() => {
    if (!ready || !attempt || !quiz?.proctoring?.multi_monitor) return
    if (typeof window.screen?.isExtended !== 'boolean') return

    const reportIfExtended = () => {
      if (!window.screen.isExtended) return
      api.publicRecordEvent(attempt.attempt_token, attempt.id, {
        event_type: 'multi_monitor_detected',
        metadata: { source: 'screen.isExtended' },
      }).catch(() => {})
      if (proctoringSessionId) {
        api.publicRecordProctoringEvent(attempt.attempt_token, attempt.id, {
          event_type: 'multi_monitor_detected',
          metadata: { source: 'screen.isExtended' },
        }).catch(() => {})
      }
    }

    reportIfExtended()
    const intervalId = setInterval(reportIfExtended, MULTI_MONITOR_POLL_MS)
    return () => clearInterval(intervalId)
  }, [ready, attempt, quiz, proctoringSessionId])

  // ── camera proctoring ───────────────────────────────────────────────
  // Mirrors TakeQuiz.jsx's camera capture effect. The camera stays
  // active and the video element is invisible -- no camera UI/status is
  // shown to the guest. Only runs when this quiz's resolved proctoring
  // config has `camera` on (see quiz.proctoring / guest_proctoring in
  // app/routers/public.py) -- most public links won't.
  useEffect(() => {
    if (!ready || !proctoringSessionId || !integrityConsent || !quiz?.proctoring?.camera) return

    let cancelled = false
    let starting = false
    const video = cameraPreviewRef.current
    if (!video) return

    video.muted = true
    video.playsInline = true

    const canvas = document.createElement('canvas')

    const sendFrame = () => {
      if (cancelled || detectorErrorRef.current || video.readyState < 2 || !attempt) return

      const width = Math.min(640, video.videoWidth || 640)
      const height = Math.round(width * ((video.videoHeight || 480) / (video.videoWidth || 640)))
      canvas.width = width
      canvas.height = height
      canvas.getContext('2d')?.drawImage(video, 0, 0, width, height)

      canvas.toBlob((blob) => {
        if (!blob || cancelled || !attempt) return
        api.publicAnalyzeProctoringFrame(attempt.attempt_token, attempt.id, blob)
          .then((res) => {
            detectorErrorRef.current = false
            const events = res?.confirmed_events || []
            for (const ev of events) {
              const t = typeof ev === 'string' ? ev : (ev?.event_type || '')
              if (t === 'phone_detected' || t === 'object_detected') {
                registerViolation('Warning: Mobile phone or prohibited object detected.', t)
              } else if (t === 'multiple_faces' || t === 'multi_face') {
                registerViolation('Warning: More than one person detected in frame.', t)
              } else if (t === 'no_face' || t === 'face_missing') {
                registerViolation('Warning: Your face is not visible in the camera.', t)
              } else if (t === 'face_mismatch') {
                registerViolation('Warning: Face does not match the enrolled candidate.', t)
              } else if (t) {
                registerViolation(`Warning: Proctoring alert (${t.replaceAll('_', ' ')}).`, t)
              }
            }
          })
          .catch((error) => {
            if (error.status === 503) {
              detectorErrorRef.current = true
              if (!detectorErrorNotifiedRef.current) {
                detectorErrorNotifiedRef.current = true
                toast('Camera detection is temporarily unavailable. Retrying automatically.', 'info')
              }
              clearTimeout(detectorRetryTimeoutRef.current)
              detectorRetryTimeoutRef.current = setTimeout(() => {
                detectorErrorRef.current = false
              }, 30000)
            }
          })
      }, 'image/jpeg', 0.72)
    }

    // Acquires (or re-acquires) the camera stream -- mobile browsers commonly
    // kill the camera track when the tab is backgrounded / the guest switches
    // apps. Previously that silently stopped proctoring frames for the rest
    // of the attempt: nothing listened for the track dying or for the tab
    // becoming visible again, so the camera was never re-requested on resume.
    const startCamera = () => {
      if (cancelled || starting) return
      starting = true

      navigator.mediaDevices
        .getUserMedia({ video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false })
        .then((stream) => {
          starting = false
          if (cancelled) {
            stream.getTracks().forEach((track) => track.stop())
            return
          }
          cameraStreamRef.current?.getTracks().forEach((track) => {
            track.onended = null
            track.stop()
          })
          cameraStreamRef.current = stream
          video.srcObject = stream

          // If the browser ends this track on its own (backgrounded tab,
          // OS revokes the camera, etc.), re-acquire immediately rather than
          // leaving proctoring silently dead for the rest of the attempt.
          stream.getVideoTracks().forEach((track) => {
            track.onended = () => {
              if (cancelled) return
              startCamera()
            }
          })

          video.play()
            .then(() => {
              sendFrame()
              clearInterval(frameTimerRef.current)
              frameTimerRef.current = setInterval(sendFrame, PROCTORING_FRAME_INTERVAL_MS)
            })
            .catch(() => {})
        })
        .catch(() => {
          starting = false
          toast('Camera stream could not be started for proctoring checks.', 'info')
        })
    }

    startCamera()

    // When the tab/app regains focus, verify the camera is still actually
    // live -- a second line of defense on top of track.onended above for
    // browsers that don't fire it promptly.
    const onVisibility = () => {
      if (document.hidden || cancelled) return
      const track = cameraStreamRef.current?.getVideoTracks?.()[0]
      if (!track || track.readyState !== 'live') {
        startCamera()
      }
    }
    document.addEventListener('visibilitychange', onVisibility)

    return () => {
      cancelled = true
      document.removeEventListener('visibilitychange', onVisibility)
      clearInterval(frameTimerRef.current)
      clearTimeout(detectorRetryTimeoutRef.current)
      cameraStreamRef.current?.getTracks().forEach((track) => {
        track.onended = null
        track.stop()
      })
      cameraStreamRef.current = null
    }
  }, [ready, proctoringSessionId, integrityConsent, quiz, attempt, toast])

  // ── gaze tracking ────────────────────────────────────────────────
  // Mirrors TakeQuiz.jsx's gaze tracker -- reports how often the guest
  // looks away from the screen while a camera-based proctoring session
  // is active.
  useEffect(() => {
    if (!ready || !proctoringSessionId || !integrityConsent || !quiz?.proctoring?.camera) return

    let cancelled = false
    let tracker = null
    let intervalId = null

    const reportGazeEvent = (metadata) => {
      if (!attempt) return
      api.publicRecordEvent(attempt.attempt_token, attempt.id, { event_type: 'gaze_away', metadata }).catch(() => {})
      api.publicRecordProctoringEvent(attempt.attempt_token, attempt.id, { event_type: 'gaze_away', metadata }).catch(() => {})
      setOverlayMeta({ title: 'Eyes off the screen', message: 'Please keep your eyes on the exam screen.' })
      setTabOverlay(true)
      setTabCountdown(3)
      clearInterval(tabTimerRef.current)
      let left = 3
      tabTimerRef.current = setInterval(() => {
        left -= 1
        setTabCountdown(left)
        if (left <= 0) dismissTabOverlay()
      }, 1000)
    }

    createGazeTracker({
      awayStreakThreshold: 2,
      onGazeAway: ({ outLeft, outRight } = {}) => reportGazeEvent({ outLeft, outRight }),
    })
      .then((t) => {
        if (cancelled) {
          t.stop()
          return
        }
        tracker = t
        intervalId = setInterval(() => {
          tracker?.sample(cameraPreviewRef.current)
        }, 350)
      })
      .catch((error) => {
        if (error instanceof GazeTrackerUnavailable) {
          // Fail open.
          return
        }
      })

    return () => {
      cancelled = true
      clearInterval(intervalId)
      tracker?.stop()
    }
  }, [ready, proctoringSessionId, integrityConsent, quiz, attempt])

  // exit fullscreen on unmount
  useEffect(() => {
    return () => {
      clearInterval(tabTimerRef.current)
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
    }
  }, [])

  if (loading) return <Loading />

  if (error || !quiz) {
    return (
      <div className="page-wrap max-w-[520px] mx-auto pt-16">
        <div className="glass-panel text-center p-12">
          <div className="text-3xl mb-4"><EmojiIcon value="🔒" /></div>
          <h2 className="font-head font-bold mb-2">Link unavailable</h2>
          <p className="text-white/40">{error || 'This quiz link could not be found.'}</p>
        </div>
      </div>
    )
  }

  // ── name/email gate ────────────────────────────────────────────────────
  // Logged-in visitors never see this -- either auth is still resolving,
  // or the redirect effect above is about to send them to the
  // authenticated take-quiz flow. Only shown once we're sure there's no
  // logged-in user.
  if (stage === 'gate') {
    if (authLoading || user) {
      return <Loading />
    }
    return (
      <div className="page-wrap max-w-[520px] mx-auto pt-16">
        <div className="glass-panel fade-up p-8">
          <h1 className="font-head font-extrabold text-xl mt-2 mb-2">{quiz.title}</h1>
          {quiz.description && <p className="text-sm text-white/50 mb-3">{quiz.description}</p>}
          {quiz.instructions && (
            <div className="p-3 bg-white/[0.04] rounded-xl text-[0.85rem] text-white/60 border-l-[3px] border-accent-400 leading-relaxed mb-4">
              {quiz.instructions}
            </div>
          )}
          <p className="text-xs text-white/40 mb-6">{quiz.question_count ?? quiz.questions?.length ?? 0} questions · No account needed</p>

          <form onSubmit={submitGate} className="flex flex-col gap-3">
            <input
              className="input"
              placeholder="Your name"
              value={name}
              onChange={e => setName(e.target.value)}
              autoFocus
            />
            <input
              className="input"
              placeholder="Email"
              type="email"
              required
              value={email}
              onChange={e => setEmail(e.target.value)}
            />
            <button className="btn btn-primary w-full">
              Start Quiz →
            </button>
          </form>
        </div>
      </div>
    )
  }

  // ── result ──────────────────────────────────────────────────────────────
  // Respects the quiz's own show_results / allow_question_review settings
  // (see app/routers/public.py: submit_public_attempt already zeroes out
  // score/percentage/passed and strips questions/answers server-side when
  // those are off — this just renders whatever comes back accordingly,
  // same three-tier behaviour as the authenticated Result.jsx page).
  if (stage === 'result' && result) {
    const showResults = quiz.show_results !== false
    const showReview = showResults && quiz.allow_question_review && (result.questions?.length ?? 0) > 0

    if (!showResults) {
      return (
        <div className="page-wrap max-w-[520px] mx-auto pt-16">
          <div className="glass-panel fade-up text-center p-10">
            <div className="text-4xl mb-3"><EmojiIcon value="✅" /></div>
            <h2 className="font-head font-bold text-xl text-white/90 mb-2">Quiz submitted!</h2>
            <p className="text-white/50">Your answers have been recorded. Results for this quiz aren't shown to test-takers.</p>
          </div>
        </div>
      )
    }

    const pct = result.percentage ?? (result.total > 0 ? Math.round((result.score / result.total) * 100) : 0)

    // Build a numeric-keyed answers map the same way Result.jsx does, for
    // AnswerReview/gradeStatus below.
    const reviewAnswers = {}
    for (const [k, v] of Object.entries(result.answers || {})) {
      reviewAnswers[Number(k)] = v
    }

    return (
      <div className="page-wrap max-w-[760px] mx-auto pt-16">
        <div className="glass-panel fade-up text-center p-10 mb-8">
          <div className="text-4xl mb-3"><EmojiIcon value={pct >= 60 ? '🏆' : '📚'} /></div>
          <div className="font-head text-2xl font-extrabold mb-4 text-accent-300">{pct}%</div>
          <div className="text-white/60">
            You scored <b className="text-white/90">{result.score}</b> out of <b className="text-white/90">{result.total}</b>
          </div>
          {result.passed !== null && (
            <div className={`mt-3 font-semibold ${result.passed ? 'text-emerald-300' : 'text-rose-400'}`}>
              {result.passed ? '✓ Passed' : '✗ Did not pass'}
            </div>
          )}
        </div>

        {showReview && (
          <div className="fade-up-1 mb-4">
            <h2 className="font-head font-bold mb-4">Question Review</h2>
            <div className="flex flex-col gap-4">
              {result.questions.map((rq, i) => {
                const chosen = reviewAnswers[rq.id]
                // Prefer the server's per-question status -- see the same
                // note in Result.jsx. gradeStatus() is only a fallback.
                const rawStatus = result.answer_status?.[String(rq.id)] ?? gradeStatus(rq, chosen)
                // Never show correct/wrong/partial when the quiz hides the
                // answer key -- only skipped/pending are safe to reveal.
                const status = result.show_answers
                  ? rawStatus
                  : (rawStatus === 'skipped' || rawStatus === 'pending') ? rawStatus : null
                const label = status && { correct: '✓ Correct', partial: '◐ Partial', wrong: '✗ Wrong', skipped: '— Skipped', pending: '⏳ Pending review' }[status]
                const cls = status && { correct: 'text-accent-400', partial: 'text-amber-400', wrong: 'text-rose-400', skipped: 'text-white/40', pending: 'text-amber-400' }[status]
                return (
                  <div key={rq.id} className="glass-panel p-6">
                    <div className="flex justify-between items-center mb-3">
                      <span className="text-[0.8rem] text-white/40 font-semibold">Q{i + 1}</span>
                      {status && <span className={`text-xs font-bold ${cls}`}>{label}</span>}
                    </div>
                    <div className="mb-3.5"><QuestionText text={rq.text} /></div>
                    <QuestionImage src={rq.image_url} />
                    <AnswerReview q={rq} given={chosen} showAnswers={Boolean(result.show_answers)} />
                    {result.show_answers && rq.explanation && (
                      <div className="mt-3.5 p-3 bg-white/[0.04] rounded-xl text-[0.85rem] text-white/60 border-l-[3px] border-accent-400 leading-relaxed">
                        {rq.explanation}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        )}
      </div>
    )
  }

  // ── proctoring permissions gate (fullscreen + camera check) ────────────
  // Runs BEFORE the attempt is created now (see beginAttempt above) — the
  // attempt/timer only starts server-side once fullscreen is granted.
  if (!ready) {
    // Device-availability gate runs before any proctoring permission
    // prompt -- see app/services/device_config.py on the backend,
    // surfaced here as quiz.device_restriction.
    if (!isDeviceAllowed(quiz.device_restriction)) {
      return <DeviceRestrictedNotice deviceRestriction={quiz.device_restriction} />
    }

    // Camera-based checks now follow this quiz's resolved proctoring
    // config, same as the authenticated flow -- ProctoringSession.user_id
    // is nullable for guests (see app/models/proctoring.py) and the
    // multi_face/object_detection frame signals work the same way.
    // face_identity is also available for guests now: when the quiz has
    // it on, this step captures + enrolls a reference photo against
    // (slug, guestInfo.email) via POST /public/quizzes/{slug}/face/enroll
    // (see guest_proctoring in app/routers/public.py and build_guest_key
    // in app/services/face_service.py) -- the same photo that
    // ingest_camera_frame later compares live frames against. Fullscreen
    // follows the quiz's own resolved config as before.
    // Skip re-capturing the ID photo on a reload/reconnect that already
    // enrolled one earlier for this quiz link + guest email -- see
    // faceEnrolledKey above. Fullscreen/camera-permission itself still has
    // to be re-granted each reload (the browser doesn't persist that
    // across page loads), just not the actual photo capture + upload step.
    const faceEnrollRequired = !!quiz?.proctoring?.camera && !!quiz?.proctoring?.face_identity
    const alreadyEnrolled = loadFaceEnrolled(slug, guestInfo?.email)
    return (
      <QuizPermissions
        onReady={() => {
          setReady(true)
          if (faceEnrollRequired) {
            saveFaceEnrolled(slug, guestInfo?.email)
          }
        }}
        requireCamera={!!quiz?.proctoring?.camera}
        requireFullscreen={!!quiz?.proctoring?.fullscreen}
        integrityConsent={integrityConsent}
        onIntegrityConsentChange={setIntegrityConsent}
        enableFaceEnroll={faceEnrollRequired && !alreadyEnrolled}
        guestSlug={slug}
        guestEmail={guestInfo?.email}
      />
    )
  }

  if (startError) {
    return (
      <div className="page-wrap max-w-[520px] mx-auto pt-16">
        <div className="glass-panel text-center p-12">
          <div className="text-3xl mb-4"><EmojiIcon value="🔒" /></div>
          <h2 className="font-head font-bold mb-2">Couldn't start the quiz</h2>
          <p className="text-white/40">{startError}</p>
        </div>
      </div>
    )
  }

  // Multi-monitor gate -- blocks starting at all (not just logs an event
  // after the fact) if a second/extended display is connected while this
  // link's quiz requires a single display. Runs after permissions, before
  // the scheduled-quiz wait/attempt start below.
  if (requireSingleMonitor && !monitorOk) {
    return (
      <MultiMonitorGate
        onReady={() => setMonitorOk(true)}
      />
    )
  }

  // Permissions are granted but the quiz's scheduled_start hasn't arrived
  // yet — hold here with a live reverse countdown instead of starting the
  // attempt (and its duration clock) early. beginAttempt() fires itself
  // once the countdown hits zero.
  if (!attempt && quiz.scheduled_start && new Date(quiz.scheduled_start).getTime() > Date.now()) {
    return <PreStartCountdown startAt={quiz.scheduled_start} onStart={beginAttempt} />
  }

  if (!attempt) {
    return <Loading label="Starting your test…" />
  }

  // Defensive guard: an attempt can come back with zero questions if the
  // quiz's underlying question bank/pool is empty or misconfigured (e.g.
  // a random_question_count larger than the available pool). Previously
  // nothing checked for this -- questions[current] resolved to undefined
  // and the very next line down (q.text) threw, which got caught by the
  // page's ErrorBoundary and replaced with a generic "Something went
  // wrong" screen. Surface a clear, specific message instead.
  if (!questions || questions.length === 0) {
    return (
      <div className="page-wrap max-w-[520px] mx-auto pt-16">
        <div className="glass-panel text-center p-12">
          <div className="text-3xl mb-4"><EmojiIcon value="📭" /></div>
          <h2 className="font-head font-bold mb-2">No questions in this test</h2>
          <p className="text-white/40">
            This test doesn't have any questions attached yet. Please contact whoever shared this link with you.
          </p>
        </div>
      </div>
    )
  }

  // ── taking the quiz ────────────────────────────────────────────────────
  const q = questions[current]
  const answered = questions.filter(qq => isAnswered(qq, answers[qq.id])).length
  const total = questions.length

  return (
    <>
      {showQuit && (
        <QuitDialog onStay={handleStay} onQuit={handleQuit} submitting={submitting} />
      )}
      {tabOverlay && (
        <TabSwitchOverlay count={tabCount} countdown={tabCountdown} title={overlayMeta.title} message={overlayMeta.message} maxViolations={MAX_VIOLATION_STRIKES} />
      )}

      {/* Invisible camera source -- same as TakeQuiz.jsx, only mounted
          when a camera-based proctoring session is active. */}
      {proctoringSessionId && quiz?.proctoring?.camera && (
        <video
          ref={cameraPreviewRef}
          className="fixed w-px h-px opacity-0 pointer-events-none"
          muted
          playsInline
          aria-hidden="true"
        />
      )}

    <div className={`page-wrap mx-auto pt-8 ${total > 60 ? 'max-w-[1040px]' : 'max-w-[860px]'}`}>
      <div className="flex flex-wrap justify-between items-start gap-3 fade-up mb-6">
        <div className="min-w-0">
          <h1 className="font-head font-extrabold text-[1.15rem] sm:text-[1.4rem] break-words">{quiz.title}</h1>
        </div>
        {quiz.duration_minutes || quiz.scheduled_end ? (
          <Timer
            end={quiz.duration_minutes
              ? new Date(new Date(attempt.started_at).getTime() + quiz.duration_minutes * 60000).toISOString()
              : quiz.scheduled_end}
            onExpire={submit}
          />
        ) : null}
      </div>

      <div className="fade-up-1 mb-6">
        <div className="flex justify-between items-center mb-2 text-[0.8rem] text-white/40">
          <span>Question {current + 1} of {total}</span>
          <span>{answered}/{total} answered</span>
        </div>
        <div className="progress-bar">
          <div className="progress-fill" style={{ width: `${((current + 1) / total) * 100}%` }} />
        </div>
      </div>

      <div className={`grid grid-cols-1 gap-6 items-start ${total > 60 ? 'md:grid-cols-[1fr_250px]' : 'md:grid-cols-[1fr_200px]'}`}>
        <div className="fade-up-2">
          <div className="glass-panel p-6 mb-4">
            <div className="flex items-start justify-between gap-3 mb-3.5">
              <div className="text-xs text-white/40 font-semibold tracking-wide uppercase">Q{current + 1}</div>
              {quiz.allow_bookmarking && (
                <button
                  className={`btn btn-ghost btn-sm !px-3 shrink-0 ${bookmarks.includes(q.id) ? '!text-amber-300 !border-amber-400/40 !bg-amber-400/10' : ''}`}
                  onClick={() => toggleBookmark(q)}
                  title={bookmarks.includes(q.id) ? 'Remove bookmark' : 'Bookmark this question'}
                >
                  {bookmarks.includes(q.id) ? '★ Bookmarked' : '☆ Bookmark'}
                </button>
              )}
            </div>
            <QuestionText text={q.text} />
            <QuestionImage src={q.image_url} />
          </div>

          <div className="flex flex-col gap-2.5">
            <AnswerInput q={q} value={answers[q.id]} onChange={val => select(q, val)} />
          </div>

          <div className="flex gap-3 mt-6">
            <button
              className="btn btn-ghost flex-1 sm:flex-initial"
              onClick={() => setCurrent(c => c - 1)}
              disabled={current === 0 || !quiz.allow_navigation}
            >← Previous</button>
            {current < total - 1
              ? <button className="btn btn-primary flex-1 sm:flex-initial" onClick={() => setCurrent(c => c + 1)}>Next →</button>
              : <button className="btn btn-primary flex-1 sm:flex-initial" onClick={submit} disabled={submitting}>
                  {submitting ? <Spinner sm /> : '✓ Submit Quiz'}
                </button>
            }
          </div>
        </div>

        {/* Sidebar: bounded height, the number grid scrolls inside it so the
            Submit button stays visible even on a 180-question paper. */}
        <div className="glass-panel fade-up-3 p-4 flex flex-col max-h-[75vh] md:sticky md:top-4 md:max-h-[calc(100vh-2rem)]">
          <div className="text-xs text-white/40 font-semibold tracking-wide uppercase mb-3 shrink-0">Questions</div>
          <QuestionPalette
            className="flex-1"
            questions={questions}
            answers={answers}
            bookmarks={bookmarks}
            current={current}
            allowNavigation={quiz.allow_navigation}
            allowBookmarking={quiz.allow_bookmarking}
            onSelect={setCurrent}
          />
          <button className="btn btn-primary w-full mt-3 shrink-0" onClick={submit} disabled={submitting}>
            {submitting ? <Spinner sm /> : `Submit (${answered}/${total})`}
          </button>
        </div>
      </div>
    </div>
    </>
  )
}
