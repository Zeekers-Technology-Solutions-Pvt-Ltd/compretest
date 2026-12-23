'use client'

import { useEffect, useState, useCallback, useRef } from 'react'
import { useParams, useRouter, useSearchParams } from 'next/navigation'
import { api } from '../../../../../api'
import { useAuth } from '../../../../../context/AuthContext'
import { useToast } from '../../../../../context/ToastContext'
import { useData } from '../../../../../context/DataContext'
import { Loading, Spinner } from '../../../../../components/Shared'
import QuizPermissions from '../../../../../components/QuizPermissions'
import DeviceRestrictedNotice from '../../../../../components/DeviceRestrictedNotice'
import { isDeviceAllowed } from '../../../../../utils/deviceDetect'
import QuestionText from '../../../../../components/QuestionText'
import QuestionPalette from '../../../../../components/QuestionPalette'
import { AnswerInput, isAnswered, QuestionImage } from '../../../../../components/QuestionAnswer'
import { shuffleOptions } from '../../../../../utils/shuffle'
import { createGazeTracker, GazeTrackerUnavailable } from '../../../../../utils/gazeTracker'
import {
  Timer,
  QuitDialog,
  TabSwitchOverlay,
  PreStartCountdown,
  MultiMonitorGate,
  TAB_COUNTDOWN_SECS,
  FULLSCREEN_STYLE_TAG,
} from '../../../../../components/QuizProctoring'
import EmojiIcon from '@/components/EmojiIcon'

const draftKey = (attemptId) => `quiz-draft:${attemptId}`

// Tracks, per user+quiz, whether this student has already completed
// ID-photo enrollment for THIS quiz. Recapturing/re-uploading an ID photo
// every time the page reloads or the student reconnects mid-exam (network
// blip, accidental refresh, tab crash) makes no sense -- the point of
// face_identity is a ONE-TIME reference photo compared against live
// frames for the rest of the attempt, not a repeat-per-reconnect step.
// Mirrors the same fix already applied in LiveQuiz.jsx.
const FACE_ENROLLED_PREFIX = 'takeQuiz:faceEnrolled:'

function faceEnrolledKey(userId, quizId) {
  return `${FACE_ENROLLED_PREFIX}${userId}:${quizId}`
}

function loadFaceEnrolled(userId, quizId) {
  if (!userId || !quizId) return false
  try {
    return localStorage.getItem(faceEnrolledKey(userId, quizId)) === '1'
  } catch {
    return false
  }
}

function saveFaceEnrolled(userId, quizId) {
  if (!userId || !quizId) return
  try {
    localStorage.setItem(faceEnrolledKey(userId, quizId), '1')
  } catch {
  }
}

const PROCTORING_FRAME_INTERVAL_MS = Math.max(
  1000,
  Number(process.env.NEXT_PUBLIC_PROCTORING_FRAME_INTERVAL_SECONDS || 0.9) * 1000
)

const GAZE_SAMPLE_INTERVAL_MS = 350

// ─────────────────────────────────────────────────────────────────────────────
// Main component
// ─────────────────────────────────────────────────────────────────────────────

export default function TakeQuiz() {
  const { id } = useParams()
  const { token, user } = useAuth()
  const router = useRouter()
  const toast = useToast()
  const { myResults } = useData()
  const searchParams = useSearchParams()
  // Set on the Test Instructions screen's NEET negative-marking choice
  // (see ScoringModeChoice in ../page.jsx) and only meaningful the first
  // time this attempt is created -- resuming an existing attempt ignores
  // it since the mode is already locked in server-side. Read once via a
  // ref rather than `searchParams.get(...)` inline in beginAttempt, so it
  // doesn't become a changing dependency that could re-trigger the start
  // call.
  const scoringModeRef = useRef(searchParams.get('scoring_mode'))

  const [quiz, setQuiz] = useState(null)
  const [attempt, setAttempt] = useState(null)
  const [answers, setAnswers] = useState({})
  const answersRef = useRef(answers)
  answersRef.current = answers
  const [bookmarks, setBookmarks] = useState([])
  const [current, setCurrent] = useState(0)

  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)
  const [integrityConsent, setIntegrityConsent] = useState(false)
  // Gates attempt start on a single-display check -- see MultiMonitorGate
  // in QuizProctoring.jsx. Stays false (blocking) only while this quiz's
  // resolved proctoring config has multi_monitor on AND a second display
  // is actually detected; otherwise the render-time check below skips
  // straight past it.
  const [monitorOk, setMonitorOk] = useState(false)

  const [proctoringSessionId, setProctoringSessionId] = useState(null)

  const [starting, setStarting] = useState(false)
  const [syncing, setSyncing] = useState(false)

  const startAttemptedRef = useRef(false)
  const startRetryRef = useRef(null)

  // Set to true right before the app itself calls exitFullscreen() (submit,
  // auto-submit on expiry, etc). The fullscreenchange listener below checks
  // this so it doesn't mistake our own intentional exit for the student
  // leaving fullscreen and pop the "Exited fullscreen" quit dialog on top
  // of an already-submitting/already-finished attempt.
  const intentionalExitRef = useRef(false)

  // ───────────────────────────────────────────────────────────────────────────
  // Per-question time tracking
  // ───────────────────────────────────────────────────────────────────────────

  const questionTimesRef = useRef({})
  const questionStartRef = useRef(null)


  const frameTimerRef = useRef(null)
  const cameraStreamRef = useRef(null)
  const cameraPreviewRef = useRef(null)

  const detectorErrorRef = useRef(false)
  const detectorErrorNotifiedRef = useRef(false)
  const detectorRetryTimeoutRef = useRef(null)


  const [cameraStatus, setCameraStatus] = useState('idle')


  const [showQuestionList, setShowQuestionList] = useState(false)


  const [showQuit, setShowQuit] = useState(false)


  const [tabCount, setTabCount] = useState(0)
  const [tabOverlay, setTabOverlay] = useState(false)
  const [tabCountdown, setTabCountdown] = useState(TAB_COUNTDOWN_SECS)

  const tabCountRef = useRef(0)
  const tabTimerRef = useRef(null)



  useEffect(() => {
    let cancelled = false

    setLoading(true)

    api.userQuiz(token, id)
      .then((q) => {
        if (!cancelled) {
          setQuiz(q)
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setError(e.message)
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false)
        }
      })

    return () => {
      cancelled = true
    }
  }, [id, token])


  const requireSingleMonitor = !!quiz?.proctoring?.multi_monitor

  const beginAttempt = useCallback(async () => {
    if (startAttemptedRef.current) return

    startAttemptedRef.current = true
    setStarting(true)

    try {
      const a = await api.startQuiz(token, id, scoringModeRef.current)

      const ordered = (a.questions || []).map((question) => {
        if (
          !quiz?.randomize_answers ||
          ![
            'multiple_choice',
            'true_false',
            'multiple_select',
          ].includes(question.question_type)
        ) {
          return question
        }

        const { options, order } = shuffleOptions(question.options)

        return {
          ...question,
          options,
          optionOrder: order,
        }
      })

      setQuiz((prev) => ({
        ...prev,
        questions: ordered,
        question_count:
          ordered.length || prev?.question_count,
      }))

      setAttempt(a)

      if (integrityConsent) {
        api.startProctoringSession(token, a.id)
          .then((session) => {
            setProctoringSessionId(session.id)
          })
          .catch(() => {
            toast(
              'Integrity monitoring could not be started. Your exam can continue.',
              'info'
            )
          })
      }

      const savedDraft = (() => {
        try {
          return JSON.parse(
            localStorage.getItem(draftKey(a.id)) || 'null'
          )
        } catch {
          return null
        }
      })()

      const backendAnswers = a.answers
        ? Object.fromEntries(
            Object.entries(a.answers).map(([k, v]) => [
              Number(k),
              v,
            ])
          )
        : {}

      const backendBookmarks = a.bookmarks || []

      setAnswers(
        savedDraft?.answers || backendAnswers
      )

      setBookmarks(
        savedDraft?.bookmarks || backendBookmarks
      )

      if (savedDraft?.current != null) {
        setCurrent(savedDraft.current)
      }
    } catch (e) {
      if (e.status === 403) {
        startAttemptedRef.current = false

        startRetryRef.current = setTimeout(
          () => beginAttempt(),
          1500
        )

        return
      }

      setError(e.message)
    } finally {
      setStarting(false)
    }
  }, [
    id,
    token,
    quiz,
    integrityConsent,
    toast,
  ])

  useEffect(() => {
    if (
      !ready ||
      !quiz ||
      attempt ||
      starting
    ) {
      return
    }

    if (requireSingleMonitor && !monitorOk) {
      return
    }

    const startAt = quiz.scheduled_start

    if (
      startAt &&
      new Date(startAt).getTime() > Date.now()
    ) {
      return
    }

    beginAttempt()
  }, [
    ready,
    quiz,
    attempt,
    starting,
    beginAttempt,
    requireSingleMonitor,
    monitorOk,
  ])

  useEffect(() => {
    return () => clearTimeout(startRetryRef.current)
  }, [])

  const flushCurrentQuestionTime = useCallback(() => {
    const s = questionStartRef.current

    if (!s) return

    const elapsed =
      (Date.now() - s.startedAt) / 1000

    questionTimesRef.current[s.qId] =
      (questionTimesRef.current[s.qId] || 0) +
      elapsed

    questionStartRef.current = null
  }, [])

  const snapshotQuestionTimes = useCallback(() => {
    const snap = {
      ...questionTimesRef.current,
    }

    const s = questionStartRef.current

    if (s) {
      snap[s.qId] =
        (snap[s.qId] || 0) +
        (Date.now() - s.startedAt) / 1000
    }

    return snap
  }, [])

  useEffect(() => {
    if (
      !attempt ||
      !quiz?.questions?.length
    ) {
      return
    }

    const q = quiz.questions[current]

    if (!q) return

    questionStartRef.current = {
      qId: q.id,
      startedAt: Date.now(),
    }

    return () => {
      flushCurrentQuestionTime()
    }
  }, [
    current,
    attempt,
    quiz,
    flushCurrentQuestionTime,
  ])


  const persistDraft = useCallback(
    (
      nextAnswers,
      nextBookmarks,
      nextCurrent
    ) => {
      if (!attempt?.id) return

      try {
        localStorage.setItem(
          draftKey(attempt.id),
          JSON.stringify({
            answers: nextAnswers,
            bookmarks: nextBookmarks,
            current: nextCurrent,
            updatedAt: Date.now(),
          })
        )
      } catch {
      }
    },
    [attempt]
  )


  const handleExpired = useCallback(
    (err) => {
      if (err?.status !== 410) {
        return false
      }

      toast(
        err.message ||
          'Time is up. Your test was submitted automatically.',
        'info'
      )

      myResults.refresh()

      const attemptId =
        err.detail?.attempt_id ||
        attempt?.id

      router.push(
        attemptId
          ? `/results/${attemptId}/submitted`
          : '/results'
      )

      return true
    },
    [
      attempt,
      router,
      toast,
      myResults,
    ]
  )


  const flushDraft = useCallback(
    async (
      nextAnswers = answers,
      nextBookmarks = bookmarks,
      nextCurrent = current
    ) => {
      if (!attempt?.id) return

      setSyncing(true)

      try {
        const res =
          await api.saveAttemptProgress(
            token,
            attempt.id,
            {
              answers: nextAnswers,
              bookmarks: nextBookmarks,
              question_times:
                snapshotQuestionTimes(),
            }
          )

        setAttempt(res)

        persistDraft(
          nextAnswers,
          nextBookmarks,
          nextCurrent
        )

        return true
      } catch (error) {
        if (!handleExpired(error)) {
          persistDraft(
            nextAnswers,
            nextBookmarks,
            nextCurrent
          )
        }

        return false
      } finally {
        setSyncing(false)
      }
    },
    [
      attempt,
      token,
      answers,
      bookmarks,
      current,
      handleExpired,
      persistDraft,
      snapshotQuestionTimes,
    ]
  )


  // Heartbeat/risk-poll intervals below read through this ref instead of
  // depending on `flushDraft` directly. `flushDraft` is a useCallback whose
  // own deps include `answers`/`bookmarks`/`current` -- which change on
  // every answer selection and every question navigation. Depending on it
  // directly meant this effect tore down and restarted its setInterval on
  // every single input change, so the 20s heartbeat almost never actually
  // reached 20s of uninterrupted time -- it kept getting reset back to 0.
  const flushDraftRef = useRef(flushDraft)
  useEffect(() => {
    flushDraftRef.current = flushDraft
  }, [flushDraft])

  useEffect(() => {
    if (
      !ready ||
      !attempt ||
      !quiz?.duration_minutes
    ) {
      return
    }

    const heartbeat = setInterval(() => {
      flushDraftRef.current().catch(() => {})
    }, 20000)

    return () => clearInterval(heartbeat)
  }, [
    ready,
    attempt,
    quiz,
  ])

  useEffect(() => {
    if (!attempt?.id) return

    persistDraft(
      answers,
      bookmarks,
      current
    )
  }, [
    attempt,
    answers,
    bookmarks,
    current,
    persistDraft,
  ])


  const MAX_PROCTORING_VIOLATIONS = 3
  const submitRef = useRef(null)
  const [violationInfo, setViolationInfo] = useState({ title: 'Tab switch detected', message: 'Leaving the quiz tab is recorded as a proctoring event.' })
  const focusLostRef = useRef(false)

  const dismissTabOverlay = useCallback(() => {
    clearInterval(tabTimerRef.current)

    setTabOverlay(false)
    setTabCountdown(
      TAB_COUNTDOWN_SECS
    )
    focusLostRef.current = false
  }, [])

  const triggerViolation = useCallback((title, message) => {
    tabCountRef.current += 1
    const nextCount = tabCountRef.current
    setTabCount(nextCount)
    setViolationInfo({ title, message })
    setTabOverlay(true)
    setTabCountdown(TAB_COUNTDOWN_SECS)
    clearInterval(tabTimerRef.current)

    if (nextCount >= MAX_PROCTORING_VIOLATIONS) {
      toast('Maximum proctoring violations reached. Submitting exam automatically.', 'error')
      setTimeout(() => {
        submitRef.current?.()
      }, 1500)
      return
    }

    let remaining = TAB_COUNTDOWN_SECS
    tabTimerRef.current = setInterval(() => {
      remaining -= 1
      setTabCountdown(remaining)
      if (remaining <= 0) {
        dismissTabOverlay()
      }
    }, 1000)
  }, [dismissTabOverlay, toast])

  const handleFocusLoss = useCallback((reason) => {
    if (!ready || !quiz?.proctoring?.tab_switch_detect) return
    if (focusLostRef.current) return 

    focusLostRef.current = true

    tabCountRef.current += 1

    setTabCount(
      tabCountRef.current
    )

    if (attempt) {
      api.recordAttemptEvent(
        token,
        attempt.id,
        {
          event_type:
            'tab_visibility_changed',
          metadata: {
            count: tabCountRef.current,
            reason,
            hidden: document.hidden,
          },
        }
      ).catch(() => {})

      if (proctoringSessionId) {
        api.recordProctoringEvent(
          token,
          proctoringSessionId,
          {
            event_type: reason === 'window_blurred' ? 'window_blurred' : 'tab_switched',
            metadata: {
              count: tabCountRef.current,
              reason,
            },
          }
        ).catch(() => {})
      }
    }

    // Same three-strike rule as the camera checks: tab switches and window
    // blurs count towards it too, and the third one submits the exam.
    if (tabCountRef.current >= MAX_PROCTORING_VIOLATIONS) {
      setViolationInfo({
        title: 'Maximum violations reached',
        message: 'You left the exam window too many times. Your exam is being submitted automatically.',
      })
      setTabOverlay(true)
      clearInterval(tabTimerRef.current)
      toast('Maximum proctoring violations reached. Submitting exam automatically.', 'error')
      setTimeout(() => { submitRef.current?.() }, 1500)
      return
    }

    setViolationInfo({
      title: 'Tab switch detected',
      message: 'Leaving the quiz tab is recorded as a proctoring event.',
    })
    setTabOverlay(true)

    setTabCountdown(
      TAB_COUNTDOWN_SECS
    )

    clearInterval(
      tabTimerRef.current
    )

    let remaining =
      TAB_COUNTDOWN_SECS

    tabTimerRef.current =
      setInterval(() => {
        remaining -= 1

        setTabCountdown(remaining)

        if (remaining <= 0) {
          dismissTabOverlay()
        }
      }, 1000)
  }, [
    ready,
    quiz,
    dismissTabOverlay,
    attempt,
    token,
    proctoringSessionId,
  ])

  useEffect(() => {
    if (
      !attempt?.id ||
      !ready
    ) {
      return
    }

    const onVisibility = () => {
      if (document.hidden) {
        handleFocusLoss('tab_hidden')
      } else {
        api.recordAttemptEvent(
          token,
          attempt.id,
          {
            event_type: 'tab_visible',
            metadata: {
              hidden: false,
              visibilityState:
                document.visibilityState,
            },
          }
        ).catch(() => {})
      }
    }

    document.addEventListener(
      'visibilitychange',
      onVisibility
    )

    return () =>
      document.removeEventListener(
        'visibilitychange',
        onVisibility
      )
  }, [
    attempt,
    ready,
    token,
    handleFocusLoss,
  ])

  // window 'blur' -- alt-tab / switching to another app while the tab
  // technically stays "visible" in some browsers.
  useEffect(() => {
    if (!ready || !quiz?.proctoring?.tab_switch_detect) return

    const onWindowBlur = () => handleFocusLoss('window_blurred')

    window.addEventListener('blur', onWindowBlur)

    return () => window.removeEventListener('blur', onWindowBlur)
  }, [ready, quiz, handleFocusLoss])

  // document.hasFocus() poll -- fallback for browsers/webviews that don't
  // fire blur/visibilitychange promptly. Skipped while document.hidden is
  // already true (the visibilitychange effect above already covers that).
  useEffect(() => {
    if (!ready || !quiz?.proctoring?.tab_switch_detect) return

    const id = setInterval(() => {
      if (!document.hidden && document.hasFocus && !document.hasFocus()) {
        handleFocusLoss('focus_poll')
      }
    }, 1500)

    return () => clearInterval(id)
  }, [ready, quiz, handleFocusLoss])

  // ───────────────────────────────────────────────────────────────────────────
  // Proctoring events
  // ───────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    if (
      !ready ||
      !proctoringSessionId
    ) {
      return
    }

    const log = (event_type) =>
      api.recordProctoringEvent(
        token,
        proctoringSessionId,
        { event_type }
      ).catch(() => {})

    const onFullscreen = () => {
      if (!document.fullscreenElement) {
        // Our own intentional exit (submit/auto-submit) -- the other
        // fullscreenchange listener (Fullscreen section, below) is what
        // consumes/resets this flag, so skip logging a violation here too
        // without touching it, otherwise whichever listener runs second
        // would miss its own check.
        if (intentionalExitRef.current) return
        log('fullscreen_exited')
      }
    }

    // window_blurred is now logged from handleFocusLoss above (which also
    // surfaces the overlay + counts it), so it isn't duplicated here.
    const onCopy = () =>
      log('copy_attempt')

    const onPaste = () =>
      log('paste_attempt')

    document.addEventListener(
      'fullscreenchange',
      onFullscreen
    )

    document.addEventListener(
      'copy',
      onCopy
    )

    document.addEventListener(
      'paste',
      onPaste
    )

    return () => {
      document.removeEventListener(
        'fullscreenchange',
        onFullscreen
      )

      document.removeEventListener(
        'copy',
        onCopy
      )

      document.removeEventListener(
        'paste',
        onPaste
      )
    }
  }, [
    ready,
    proctoringSessionId,
    token,
  ])

  // ───────────────────────────────────────────────────────────────────────────
  // Camera proctoring
  //
  // IMPORTANT:
  // The camera is still active.
  // The video element is invisible.
  // No camera UI/status is displayed.
  // ───────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    if (
      !ready ||
      !proctoringSessionId ||
      !integrityConsent ||
      !quiz?.proctoring?.camera
    ) {
      return
    }

    let cancelled = false
    let starting = false

    const video =
      cameraPreviewRef.current

    if (!video) return

    video.muted = true
    video.playsInline = true

    const canvas =
      document.createElement('canvas')

    const sendFrame = () => {
      if (
        cancelled ||
        detectorErrorRef.current ||
        video.readyState < 2
      ) {
        return
      }

      const width = Math.min(
        640,
        video.videoWidth || 640
      )

      const height = Math.round(
        width *
          (
            (video.videoHeight || 480) /
            (video.videoWidth || 640)
          )
      )

      canvas.width = width
      canvas.height = height

      canvas
        .getContext('2d')
        ?.drawImage(
          video,
          0,
          0,
          width,
          height
        )

      canvas.toBlob(
        (blob) => {
          if (!blob || cancelled) {
            return
          }

          api
            .analyzeProctoringFrame(
              token,
              proctoringSessionId,
              blob
            )
            .then((res) => {
              detectorErrorRef.current = false
              const alerts = {
                phone_detected: ['Mobile phone detected', 'Mobile phones are prohibited during this exam. Put your phone away immediately.'],
                multiple_faces: ['Multiple faces detected', 'Only you may be visible in the camera frame during the exam.'],
                face_not_detected: ['Face not visible', 'Your face left the camera frame. Sit centered in front of your camera.'],
                unknown_face: ['Face mismatch detected', 'The face in frame does not match your enrolled verification photo.'],
              }
              const confirmed = Array.isArray(res?.confirmed_events) ? res.confirmed_events : []
              confirmed.forEach((evt) => {
                if (alerts[evt]) {
                  triggerViolation(alerts[evt][0], alerts[evt][1])
                }
              })
            })
            .catch((error) => {
              if (error.status === 503) {
                // Pause sending for a bit rather than giving up for the
                // rest of the exam -- a single 503 (detector cold-loading,
                // a brief backend restart, etc.) used to permanently
                // disable camera-based proctoring for this whole attempt,
                // silently, since this flag was never reset. Now it just
                // backs off and the next scheduled sendFrame() (or the
                // retry below) will find out if the detector is back.
                detectorErrorRef.current = true

                if (!detectorErrorNotifiedRef.current) {
                  detectorErrorNotifiedRef.current = true
                  toast(
                    'Camera detection is temporarily unavailable. Retrying automatically.',
                    'info'
                  )
                }

                clearTimeout(detectorRetryTimeoutRef.current)
                detectorRetryTimeoutRef.current = setTimeout(() => {
                  detectorErrorRef.current = false
                }, 30000)
              }
            })
        },
        'image/jpeg',
        0.72
      )
    }

    // Acquires (or re-acquires) the camera stream. Split out of the mount
    // logic below so it can also be called again later -- mobile browsers
    // commonly kill the camera track outright when the tab is backgrounded
    // or the student switches to another app. Previously that silently
    // stopped proctoring frames for the rest of the exam: nothing ever
    // listened for the track dying or for the tab becoming visible again,
    // so the camera was never re-requested once the student came back.
    const startCamera = () => {
      if (cancelled || starting) return
      starting = true

      navigator.mediaDevices
        .getUserMedia({
          video: {
            facingMode: 'user',
            width: {
              ideal: 640,
            },
            height: {
              ideal: 480,
            },
          },
          audio: false,
        })
        .then((stream) => {
          starting = false

          if (cancelled) {
            stream
              .getTracks()
              .forEach((track) =>
                track.stop()
              )

            return
          }

          cameraStreamRef.current
            ?.getTracks()
            .forEach((track) => {
              track.onended = null
              track.stop()
            })

          cameraStreamRef.current =
            stream

          video.srcObject = stream

          // If the browser ends this track on its own (backgrounded tab,
          // OS revokes the camera, etc.), re-acquire immediately rather
          // than leaving proctoring silently dead.
          stream.getVideoTracks().forEach((track) => {
            track.onended = () => {
              if (cancelled) return
              setCameraStatus('idle')
              startCamera()
            }
          })

          video
            .play()
            .then(() => {
              setCameraStatus('active')

              sendFrame()

              clearInterval(
                frameTimerRef.current
              )

              frameTimerRef.current =
                setInterval(
                  sendFrame,
                  PROCTORING_FRAME_INTERVAL_MS
                )
            })
            .catch(() => {})
        })
        .catch(() => {
          starting = false

          setCameraStatus(
            'unavailable'
          )

          toast(
            'Camera stream could not be started for proctoring checks.',
            'info'
          )
        })
    }

    startCamera()

    // When the tab/app regains focus, verify the camera is still actually
    // live -- some mobile browsers end the track while backgrounded without
    // ever firing the track's own 'ended' event promptly, so this is a
    // second line of defense on top of track.onended above.
    const onVisibility = () => {
      if (document.hidden || cancelled) return

      const track =
        cameraStreamRef.current?.getVideoTracks?.()[0]

      if (!track || track.readyState !== 'live') {
        startCamera()
      }
    }

    document.addEventListener(
      'visibilitychange',
      onVisibility
    )

    return () => {
      cancelled = true

      document.removeEventListener(
        'visibilitychange',
        onVisibility
      )

      clearInterval(
        frameTimerRef.current
      )

      clearTimeout(detectorRetryTimeoutRef.current)

      cameraStreamRef.current
        ?.getTracks()
        .forEach((track) => {
          track.onended = null
          track.stop()
        })

      cameraStreamRef.current =
        null
    }
  }, [
    ready,
    proctoringSessionId,
    integrityConsent,
    quiz,
    token,
    toast,
  ])

  // ───────────────────────────────────────────────────────────────────────────
  // Online reconnect
  // ───────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    const onOnline = () => {
      flushDraft().catch(() => {})
    }

    window.addEventListener(
      'online',
      onOnline
    )

    return () =>
      window.removeEventListener(
        'online',
        onOnline
      )
  }, [flushDraft])

  // ───────────────────────────────────────────────────────────────────────────
  // Gaze tracking
  // ───────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    if (
      !ready ||
      !proctoringSessionId ||
      !integrityConsent ||
      !quiz?.proctoring?.camera
    ) {
      return
    }

    let cancelled = false
    let tracker = null
    let intervalId = null

    const reportGazeEvent = (
      metadata
    ) => {
      if (!attempt) return
      toast('Proctoring alert: Please keep your eyes on the exam screen.', 'error')

      api.recordAttemptEvent(
        token,
        attempt.id,
        {
          event_type: 'gaze_away',
          metadata,
        }
      ).catch(() => {})

      api.recordProctoringEvent(
        token,
        proctoringSessionId,
        {
          event_type: 'gaze_away',
          metadata,
        }
      ).catch(() => {})

      // Show warning-only overlay (does not increment strike count)
      setViolationInfo({
        title: 'Eyes off the screen',
        message: 'Please keep your eyes on the exam screen.',
      })
      setTabOverlay(true)
      setTabCountdown(3)
      clearInterval(tabTimerRef.current)
      let left = 3
      tabTimerRef.current = setInterval(() => {
        left -= 1
        setTabCountdown(left)
        if (left <= 0) {
          clearInterval(tabTimerRef.current)
          setTabOverlay(false)
        }
      }, 1000)
    }

    createGazeTracker({
      awayStreakThreshold: 2,
      onGazeAway: ({
        outLeft,
        outRight,
      } = {}) =>
        reportGazeEvent({
          outLeft,
          outRight,
        }),
    })
      .then((t) => {
        if (cancelled) {
          t.stop()
          return
        }

        tracker = t

        intervalId = setInterval(() => {
          tracker?.sample(
            cameraPreviewRef.current
          )
        }, GAZE_SAMPLE_INTERVAL_MS)
      })
      .catch((error) => {
        if (
          error instanceof
          GazeTrackerUnavailable
        ) {
          // Fail open.
          return
        }
      })

    return () => {
      cancelled = true

      clearInterval(intervalId)

      tracker?.stop()
    }
  }, [
    ready,
    proctoringSessionId,
    integrityConsent,
    quiz,
    attempt,
    token,
  ])

  // ───────────────────────────────────────────────────────────────────────────
  // Multi-monitor detection
  // ───────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    if (
      !ready ||
      !attempt ||
      !quiz?.proctoring?.multi_monitor
    ) {
      return
    }

    if (
      typeof window.screen?.isExtended !==
      'boolean'
    ) {
      return
    }

    const reportIfExtended = () => {
      if (!window.screen.isExtended) {
        return
      }

      api.recordAttemptEvent(
        token,
        attempt.id,
        {
          event_type:
            'multi_monitor_detected',
          metadata: {
            source:
              'screen.isExtended',
          },
        }
      ).catch(() => {})

      if (proctoringSessionId) {
        api.recordProctoringEvent(
          token,
          proctoringSessionId,
          {
            event_type:
              'multi_monitor_detected',
            metadata: {
              source:
                'screen.isExtended',
            },
          }
        ).catch(() => {})
      }
    }

    reportIfExtended()

    const intervalId =
      setInterval(
        reportIfExtended,
        15000
      )

    return () =>
      clearInterval(intervalId)
  }, [
    ready,
    attempt,
    quiz,
    proctoringSessionId,
    token,
  ])

  // ───────────────────────────────────────────────────────────────────────────
  // Submit
  // ───────────────────────────────────────────────────────────────────────────

  const submit = useCallback(
    async () => {
      if (submitting) return

      setSubmitting(true)

      // Stop camera-based proctoring capture immediately -- otherwise the
      // frame-send interval (frameTimerRef) can fire again after
      // endProctoringSession() below has already ended the session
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
        await document
          .exitFullscreen()
          .catch(() => {})
      }

      try {
        flushCurrentQuestionTime()

        // Previously this awaited a PUT progress-save (flushDraft) AND a
        // separate POST 'test_submitted' event, both sequentially, before
        // even calling submitQuiz -- three round trips end-to-end. Neither
        // was actually needed on the critical path: submitQuiz's own
        // request body already carries the authoritative, freshest
        // answers + question_times (React state, not a server round
        // trip), and the backend already logs its own 'test_submitted'
        // AttemptActivity row inside submit_quiz (see app/routers/user.py)
        // -- the client-side one here was a pure duplicate. Fire the
        // progress save in the background (still a useful resume-point
        // safety net if submitQuiz itself fails) without blocking submit
        // on it.
        flushDraft().catch(() => {})

        const result =
          await api.submitQuiz(
            token,
            attempt.id,
            answersRef.current,
            questionTimesRef.current
          )

        if (proctoringSessionId) {
          api.endProctoringSession(
            token,
            proctoringSessionId
          ).catch(() => {})
        }

        try {
          localStorage.removeItem(
            draftKey(attempt.id)
          )
        } catch {}

        myResults.refresh()

        toast(
          'Quiz submitted!',
          'success'
        )

        router.push(
          `/results/${result.id}/submitted`
        )
      } catch (e) {
        if (handleExpired(e)) {
          return
        }

        toast(
          e.message,
          'error'
        )

        setSubmitting(false)
      }
    },
    [
      attempt,
      answers,
      submitting,
      handleExpired,
      flushDraft,
      flushCurrentQuestionTime,
      myResults,
      router,
      token,
      toast,
      proctoringSessionId,
    ]
  )

  useEffect(() => {
    submitRef.current = submit
  }, [submit])

  // NOTE: risk-score polling (GET /proctoring/sessions/:id/risk) has been
  // removed from the student-facing client entirely -- no periodic risk
  // request is made from this page anymore, and there is no client-side
  // auto-submit-on-high-risk behavior. Risk is still computed and stored
  // server-side from the proctoring events this page logs (tab switches,
  // fullscreen exits, camera frames, etc.); it's just no longer fetched
  // or acted on here. Auto-submit still happens on timer expiry only.

  // ───────────────────────────────────────────────────────────────────────────
  // Fullscreen
  // ───────────────────────────────────────────────────────────────────────────

  useEffect(() => {
    // Easy-mode quizzes don't require fullscreen at all -- only strict/
    // manual quizzes with it turned on ever pop the "you left fullscreen"
    // quit dialog.
    if (!ready || !quiz?.proctoring?.fullscreen) return

    const onFsChange = () => {
      if (!document.fullscreenElement) {
        // We exited fullscreen ourselves (submit/auto-submit) -- not a
        // violation, don't show the quit dialog. Consume the flag so a
        // later, genuine exit still gets caught.
        if (intentionalExitRef.current) {
          intentionalExitRef.current = false
          return
        }
        setShowQuit(true)
      }
    }

    document.addEventListener(
      'fullscreenchange',
      onFsChange
    )

    return () =>
      document.removeEventListener(
        'fullscreenchange',
        onFsChange
      )
  }, [ready, quiz])

  const handleStay = async () => {
    setShowQuit(false)

    try {
      await document.documentElement
        .requestFullscreen()
    } catch {
      // Leave if fullscreen fails.
    }
  }

  const handleQuit = () => {
    setShowQuit(false)
    submit()
  }

  // ───────────────────────────────────────────────────────────────────────────
  // Cleanup
  // ───────────────────────────────────────────────────────────────────────────

  useEffect(
    () => () =>
      clearInterval(
        tabTimerRef.current
      ),
    []
  )

  useEffect(() => {
    if (!ready) return

    document.body.classList.add(
      'quiz-active'
    )

    return () =>
      document.body.classList.remove(
        'quiz-active'
      )
  }, [ready])

  useEffect(() => {
    return () => {
      clearInterval(
        tabTimerRef.current
      )

      if (
        document.fullscreenElement
      ) {
        document.exitFullscreen()
          .catch(() => {})
      }
    }
  }, [])

  // ───────────────────────────────────────────────────────────────────────────
  // Answer selection
  // ───────────────────────────────────────────────────────────────────────────

  // Typing in an essay / coding / short-answer box must stay instant: the text goes into
  // state at once, while the draft backup, "answer changed" event and server save are
  // batched into one call after the student pauses for a moment.
  answersRef.current = answers
  const textTimerRef = useRef(null)
  const savedTextRef = useRef({})
  const select = (q, value) => {
    if (!['essay', 'coding', 'short_answer'].includes(q.question_type)) { selectNow(q, value); return }
    const next = { ...answersRef.current, [q.id]: value }
    answersRef.current = next
    setAnswers(next)
    clearTimeout(textTimerRef.current)
    textTimerRef.current = setTimeout(() => {
      const before = savedTextRef.current[q.id]
      savedTextRef.current[q.id] = value
      persistDraft(next, bookmarks, current)
      if (before && before !== value) {
        api.recordAttemptEvent(token, attempt.id, { event_type: 'answer_changed', metadata: { question_id: q.id, question_type: q.question_type } }).catch(() => {})
      }
      api.saveAttemptProgress(token, attempt.id, { answers: next, bookmarks, question_times: snapshotQuestionTimes() })
        .catch((error) => { if (!handleExpired(error)) persistDraft(next, bookmarks, current) })
    }, 900)
  }

  const selectNow = (
    q,
    value
  ) => {
    setAnswers((previous) => {
      const prevVal = previous[q.id]
      const hadPrevious = prevVal !== undefined && prevVal !== null && prevVal !== ''
      const actuallyChanged = hadPrevious && JSON.stringify(prevVal) !== JSON.stringify(value)
      const next = {
        ...previous,
        [q.id]: value,
      }

      persistDraft(
        next,
        bookmarks,
        current
      )

      if (actuallyChanged) {
        api.recordAttemptEvent(
          token,
          attempt.id,
          {
            event_type:
              'answer_changed',
            metadata: {
              question_id: q.id,
              question_type:
                q.question_type,
            },
          }
        ).catch(() => {})
      }

      api.saveAttemptProgress(
        token,
        attempt.id,
        {
          answers: next,
          bookmarks,
          question_times:
            snapshotQuestionTimes(),
        }
      )
        .then((res) =>
          setAttempt(res)
        )
        .catch((error) => {
          if (
            !handleExpired(error)
          ) {
            persistDraft(
              next,
              bookmarks,
              current
            )
          }
        })

      return next
    })
  }

  // ───────────────────────────────────────────────────────────────────────────
  // Bookmark
  // ───────────────────────────────────────────────────────────────────────────

  const toggleBookmark = (
    q
  ) => {
    setBookmarks((previous) => {
      const next = previous.includes(
        q.id
      )
        ? previous.filter(
            (x) => x !== q.id
          )
        : [
            ...previous,
            q.id,
          ]

      persistDraft(
        answers,
        next,
        current
      )

      api.recordAttemptEvent(
        token,
        attempt.id,
        {
          event_type:
            'question_bookmarked',
          metadata: {
            question_id: q.id,
            bookmarked:
              next.includes(q.id),
          },
        }
      ).catch(() => {})

      api.saveAttemptProgress(
        token,
        attempt.id,
        {
          answers,
          bookmarks: next,
          question_times:
            snapshotQuestionTimes(),
        }
      )
        .then((res) =>
          setAttempt(res)
        )
        .catch((error) => {
          if (
            !handleExpired(error)
          ) {
            persistDraft(
              answers,
              next,
              current
            )
          }
        })

      return next
    })
  }

  // ───────────────────────────────────────────────────────────────────────────
  // Loading
  // ───────────────────────────────────────────────────────────────────────────

  if (loading) {
    return <Loading />
  }

  if (error) {
    return (
      <div className="page-wrap">
        <div className="glass-panel text-center p-12">
          <div className="text-3xl mb-4"><EmojiIcon value="🔒" /></div>

          <h2 className="font-head font-bold mb-2">
            Access Restricted
          </h2>

          <p className="text-white/40 mb-6">
            {error}
          </p>

          <button
            className="btn btn-ghost"
            onClick={() =>
              router.push('/quizzes')
            }
          >
            ← Back to Quizzes
          </button>
        </div>
      </div>
    )
  }

  // ───────────────────────────────────────────────────────────────────────────
  // Permissions
  // ───────────────────────────────────────────────────────────────────────────

  if (!ready) {
    // Device-availability gate runs before any proctoring permission
    // prompt -- see app/services/device_config.py on the backend,
    // surfaced here as quiz.device_restriction.
    if (quiz && !isDeviceAllowed(quiz.device_restriction)) {
      return (
        <DeviceRestrictedNotice
          deviceRestriction={quiz.device_restriction}
          onBack={() => router.push('/quizzes')}
        />
      )
    }

    // Gate every proctoring permission prompt on this quiz's own resolved
    // config (easy/strict/manual -- see app/services/proctoring_config.py
    // on the backend, surfaced here as quiz.proctoring). Previously this
    // unconditionally demanded camera access on every quiz regardless of
    // mode.
    const proctoring = quiz?.proctoring || {}
    // Skip re-capturing the ID photo on a reload/reconnect that already
    // enrolled one earlier for this quiz -- see faceEnrolledKey above.
    // Fullscreen/camera-permission itself still has to be re-granted each
    // reload (the browser doesn't persist that across page loads), just
    // not the actual photo capture + upload step.
    const faceEnrollRequired = !!proctoring.camera
    return (
      <QuizPermissions
        onReady={() => {
          setReady(true)
          if (faceEnrollRequired) {
            saveFaceEnrolled(user?.id, id)
          }
        }}
        requireCamera={!!proctoring.camera}
        requireFullscreen={!!proctoring.fullscreen}
        integrityConsent={
          integrityConsent
        }
        onIntegrityConsentChange={
          setIntegrityConsent
        }
        enableFaceEnroll={faceEnrollRequired}
        token={token}
      />
    )
  }

  // ───────────────────────────────────────────────────────────────────────────
  // Multi-monitor gate -- blocks starting at all (not just logs an event
  // after the fact) if a second/extended display is connected. Sits
  // between the permissions screen and the scheduled-quiz wait/attempt
  // start below.
  // ───────────────────────────────────────────────────────────────────────────

  if (requireSingleMonitor && !monitorOk) {
    return (
      <MultiMonitorGate
        onReady={() => setMonitorOk(true)}
      />
    )
  }

  // ───────────────────────────────────────────────────────────────────────────
  // Scheduled quiz waiting
  // ───────────────────────────────────────────────────────────────────────────

  if (
    !attempt &&
    quiz.scheduled_start &&
    new Date(
      quiz.scheduled_start
    ).getTime() > Date.now()
  ) {
    return (
      <PreStartCountdown
        startAt={
          quiz.scheduled_start
        }
        onStart={
          beginAttempt
        }
      />
    )
  }

  if (!attempt) {
    return (
      <Loading
        label="Starting your test…"
      />
    )
  }

  // Defensive guard: an attempt can come back with zero questions if the
  // quiz's underlying question bank/pool is empty or misconfigured (e.g.
  // a random_question_count larger than the available pool). Previously
  // nothing checked for this -- quiz.questions[current] resolved to
  // undefined and the very next line down (q.text) threw, which the
  // route's ErrorBoundary caught and replaced with a generic "Something
  // went wrong" screen. Surface a clear, specific message instead.
  if (!quiz.questions || quiz.questions.length === 0) {
    return (
      <div className="page-wrap">
        <div className="glass-panel text-center p-12">
          <div className="text-3xl mb-4"><EmojiIcon value="📭" /></div>
          <h2 className="font-head font-bold mb-2">No questions in this test</h2>
          <p className="text-white/40 mb-6">
            This test doesn't have any questions attached yet. Please contact your instructor or test administrator.
          </p>
          <button
            className="btn btn-ghost"
            onClick={() => router.push('/quizzes')}
          >
            ← Back to Quizzes
          </button>
        </div>
      </div>
    )
  }

  const q =
    quiz.questions[current]

  const answered =
    quiz.questions.filter(
      (qq) =>
        isAnswered(
          qq,
          answers[qq.id]
        )
    ).length

  const total =
    quiz.questions.length


  return (
    <>
      {showQuit && (
        <QuitDialog
          onStay={handleStay}
          onQuit={handleQuit}
          submitting={submitting}
        />
      )}

      {tabOverlay && (
        <TabSwitchOverlay
          count={tabCount}
          countdown={tabCountdown}
          title={violationInfo.title}
          message={violationInfo.message}
          maxViolations={MAX_PROCTORING_VIOLATIONS}
        />
      )}

      <style>
        {FULLSCREEN_STYLE_TAG}
      </style>

      {/* Invisible camera source.
          This stays mounted so frame analysis and gaze tracking
          continue working on both mobile and desktop. */}
      {proctoringSessionId && (
        <video
          ref={cameraPreviewRef}
          className="fixed w-px h-px opacity-0 pointer-events-none"
          muted
          playsInline
          aria-hidden="true"
        />
      )}

      <div className={`page-wrap ${total > 60 ? 'max-w-[1100px]' : 'max-w-[860px]'}`}>

        {/* Mobile header */}
        <div className="relative flex md:hidden items-center justify-between gap-3 mb-4">

          <button
            className="btn btn-ghost btn-sm !px-3"
            onClick={() =>
              setShowQuestionList(
                (v) => !v
              )
            }
            aria-expanded={
              showQuestionList
            }
          >
            {showQuestionList
              ? '✕ Close'
              : `☰ Q${current + 1}/${total}`}
          </button>

          <button
            className="btn btn-primary btn-sm !px-4"
            onClick={submit}
            disabled={
              submitting ||
              syncing
            }
          >
            {submitting ||
            syncing ? (
              <Spinner sm />
            ) : (
              `Submit (${answered}/${total})`
            )}
          </button>

          {showQuestionList && (
            <div className="absolute left-0 top-full mt-2 w-full glass-panel p-4 z-50 flex max-h-[70vh] flex-col">

              <div className="text-xs text-white/40 font-semibold tracking-wide uppercase mb-3 shrink-0">
                Questions
              </div>

              <QuestionPalette
                questions={quiz.questions}
                answers={answers}
                bookmarks={bookmarks}
                current={current}
                allowNavigation={quiz.allow_navigation}
                allowBookmarking={quiz.allow_bookmarking}
                onSelect={(i) => {
                  setCurrent(i)
                  setShowQuestionList(false)
                }}
              />
            </div>
          )}
        </div>

        {/* Quiz header */}
        <div className="flex flex-wrap justify-between items-start gap-3 fade-up mb-6">

          <div className="min-w-0">

            <h1 className="font-head font-extrabold text-[1.15rem] sm:text-[1.4rem] break-words">
              {quiz.title}
            </h1>

          </div>

          <Timer
            end={
              quiz.duration_minutes
                ? new Date(
                    new Date(
                      attempt.started_at
                    ).getTime() +
                      quiz.duration_minutes *
                        60000
                  ).toISOString()
                : quiz.scheduled_end
            }
            onExpire={
              submit
            }
          />

        </div>

        {/* Progress */}
        <div className="fade-up-1 mb-6">

          <div className="flex justify-between items-center mb-2 text-[0.8rem] text-white/40">
            <span>
              Question {current + 1} of {total}
            </span>

            <span>
              {answered}/{total} answered
            </span>
          </div>

          <div className="progress-bar">
            <div
              className="progress-fill"
              style={{
                width: `${
                  ((current + 1) /
                    total) *
                  100
                }%`,
              }}
            />
          </div>

        </div>

        {/* Question + sidebar. Big papers (NEET, 180 Qs) get a wider palette. */}
        <div className={`grid grid-cols-1 gap-6 items-start ${
          total > 60
            ? 'md:grid-cols-[1fr_320px]'
            : 'md:grid-cols-[1fr_200px]'
        }`}>

          {/* Question */}
          <div className="fade-up-2">

            <div className="glass-panel p-6 mb-4">

              <div className="flex items-start justify-between gap-3 mb-3.5">

                <div className="text-xs text-white/40 font-semibold tracking-wide uppercase">

                  Q{current + 1}

                  {q.year && (
                    <span className="ml-2 text-accent-400 opacity-80">
                      · {q.year}
                    </span>
                  )}

                </div>

                {quiz.allow_bookmarking && (
                  <button
                    className={`btn btn-ghost btn-sm !px-3 shrink-0 ${
                      bookmarks.includes(
                        q.id
                      )
                        ? '!text-amber-300 !border-amber-400/40 !bg-amber-400/10'
                        : ''
                    }`}
                    onClick={() =>
                      toggleBookmark(q)
                    }
                    title={
                      bookmarks.includes(
                        q.id
                      )
                        ? 'Remove bookmark'
                        : 'Bookmark this question'
                    }
                  >
                    {bookmarks.includes(
                      q.id
                    )
                      ? '★ Bookmarked'
                      : '☆ Bookmark'}
                  </button>
                )}

              </div>

              <QuestionText
                text={q.text}
              />

              <QuestionImage
                src={q.image_url}
              />

            </div>

            <div className="flex flex-col gap-2.5">
              <AnswerInput
                q={q}
                value={
                  answers[q.id]
                }
                onChange={(val) =>
                  select(q, val)
                }
              />
            </div>

            {/* Navigation */}
            <div className="flex gap-3 mt-6">

              <button
                className="btn btn-ghost flex-1 sm:flex-initial"
                onClick={() =>
                  setCurrent(
                    (c) => c - 1
                  )
                }
                disabled={
                  current === 0 ||
                  !quiz.allow_navigation
                }
              >
                ← Previous
              </button>

              {current <
              total - 1 ? (
                <button
                  className="btn btn-primary flex-1 sm:flex-initial"
                  onClick={() =>
                    setCurrent(
                      (c) => c + 1
                    )
                  }
                >
                  Next →
                </button>
              ) : (
                <button
                  className="btn btn-primary flex-1 sm:flex-initial"
                  onClick={submit}
                  disabled={
                    submitting
                  }
                >
                  {submitting ? (
                    <Spinner sm />
                  ) : (
                    '✓ Submit Quiz'
                  )}
                </button>
              )}

            </div>
          </div>

          {/* Desktop sidebar: sticky and at most one viewport tall, so the
              number grid scrolls INSIDE it and the Submit button never
              drops below the fold (this used to grow to ~1000px at 180 Qs). */}
          <div className="glass-panel fade-up-3 hidden md:flex md:flex-col p-4 md:sticky md:top-4 md:max-h-[calc(100vh-2rem)]">

            <div className="text-xs text-white/40 font-semibold tracking-wide uppercase mb-3 shrink-0">
              Questions
            </div>

            <QuestionPalette
              className="flex-1"
              questions={quiz.questions}
              answers={answers}
              bookmarks={bookmarks}
              current={current}
              allowNavigation={quiz.allow_navigation}
              allowBookmarking={quiz.allow_bookmarking}
              onSelect={setCurrent}
            />

            <button
              className="btn btn-primary w-full mt-3 shrink-0"
              onClick={submit}
              disabled={
                submitting ||
                syncing
              }
            >
              {submitting ||
              syncing ? (
                <Spinner sm />
              ) : (
                `Submit (${answered}/${total})`
              )}
            </button>

          </div>

        </div>
      </div>
    </>
  )
}