'use client'

import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import EmojiIcon from '@/components/EmojiIcon'

const NETWORK_WARN_TYPES = ['slow-2g', '2g']

const STATUS_CONFIG = {
  idle: {
    icon: '○',
    color: 'text-white/35',
    bg: 'bg-white/[0.04]',
    border: 'border-white/[0.08]',
    dot: 'bg-white/30',
  },
  pending: {
    icon: '◌',
    color: 'text-amber-300',
    bg: 'bg-amber-400/[0.06]',
    border: 'border-amber-400/15',
    dot: 'bg-amber-400',
  },
  ok: {
    icon: '✓',
    color: 'text-emerald-300',
    bg: 'bg-emerald-400/[0.06]',
    border: 'border-emerald-400/15',
    dot: 'bg-emerald-400',
  },
  warn: {
    icon: '!',
    color: 'text-amber-300',
    bg: 'bg-amber-400/[0.06]',
    border: 'border-amber-400/15',
    dot: 'bg-amber-400',
  },
  error: {
    icon: '×',
    color: 'text-rose-300',
    bg: 'bg-rose-400/[0.06]',
    border: 'border-rose-400/15',
    dot: 'bg-rose-400',
  },
}

// Compact icon-only tile used in the mobile top row -- icon colored by
// status (green = ok, red = error, amber = pending/warn, gray = idle),
// with the permission name as a tiny label underneath instead of the
// full StatusRow (icon + name + status word + detail sentence), since
// that's what's blowing out mobile height.
function StatusIcon({ icon, label, status }) {
  const current = STATUS_CONFIG[status] ?? STATUS_CONFIG.idle

  return (
    <div
      className={`flex flex-1 flex-col items-center gap-0.5 rounded-lg border px-1 py-1.5 ${current.bg} ${current.border}`}
    >
      <span className={`text-base leading-none ${current.color}`}>
        <EmojiIcon value={icon} />
      </span>
      <span className={`text-[8px] font-semibold uppercase tracking-wide leading-none ${current.color}`}>
        {label}
      </span>
    </div>
  )
}

function StatusRow({ icon, label, status, detail }) {
  const config = STATUS_CONFIG

  const current = config[status] ?? config.idle

  return (
    <div
      className={`group flex items-center gap-2 rounded-2xl border px-3 py-2.5 transition-all duration-200 sm:gap-4 sm:px-4 sm:py-4 ${current.bg} ${current.border}`}
    >
      {/* Icon — desktop only, sits to the left of the row */}
      <div
        className={`hidden h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-black/20 text-xl sm:flex ${current.color}`}
      >
        <EmojiIcon value={icon} />
      </div>

      {/* Content */}
      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between gap-3">
          <span className="flex min-w-0 items-center gap-2 text-sm font-semibold text-white/90">
            {/* Icon — mobile only, inline in the top row, colored by
                permission status (green = ok, red = error, amber =
                pending/warn) instead of taking a separate row. */}
            <span
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-black/20 text-sm sm:hidden ${current.color}`}
            >
              <EmojiIcon value={icon} />
            </span>
            <span className="truncate">{label}</span>
          </span>

          <span
            className={`flex shrink-0 items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider ${current.color}`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${current.dot} ${
                status === 'pending' ? 'animate-pulse' : ''
              }`}
            />
            {status === 'idle' ? 'Waiting' : status}
          </span>
        </div>

        {detail && (
          <p className="mt-1 hidden text-xs leading-relaxed text-white/40 sm:block">
            {detail}
          </p>
        )}
      </div>
    </div>
  )
}

export default function QuizPermissions({
  onReady,
  requireCamera = false,
  // Defaults true so any caller that doesn't pass this (there shouldn't
  // be any left, but this keeps old behavior if one's missed) still gets
  // the original always-enforce-fullscreen flow.
  requireFullscreen = true,
  integrityConsent = false,
  onIntegrityConsentChange,
  enableFaceEnroll = false,
  token = null,
  // Guest counterpart of `token` -- when there's no user JWT (public quiz
  // link), the guest's photo is enrolled against (slug, email) instead
  // (see api.publicEnrollFace / POST /public/quizzes/{slug}/face/enroll
  // in app/routers/public.py). Passed together from PublicTakeQuiz.jsx,
  // once guestInfo has been captured at the name/email gate.
  guestSlug = null,
  guestEmail = null,
}) {
  const [fsStatus, setFsStatus] = useState('idle')
  const [camStatus, setCamStatus] = useState('idle')
  const [netStatus, setNetStatus] = useState('idle')

  const [fsError, setFsError] = useState('')
  const [camError, setCamError] = useState('')
  const [netDetail, setNetDetail] = useState('')

  const [checking, setChecking] = useState(false)

  const streamRef = useRef(null)
  const videoRef = useRef(null)
  const canvasRef = useRef(null)

  const [faceStatus, setFaceStatus] = useState('idle')
  const [faceError, setFaceError] = useState('')
  const [facePreview, setFacePreview] = useState(null)

  // ─────────────────────────────────────────────────────────────
  // Network
  // ─────────────────────────────────────────────────────────────

  useEffect(() => {
    const conn =
      navigator.connection ||
      navigator.mozConnection ||
      navigator.webkitConnection

    if (!conn) {
      setNetStatus('warn')
      setNetDetail('Network information is unavailable.')
      return
    }

    const type = conn.effectiveType

    if (NETWORK_WARN_TYPES.includes(type)) {
      setNetStatus('warn')
      setNetDetail(`Slow connection detected (${type}). Quiz may lag.`)
    } else {
      setNetStatus('ok')
      setNetDetail(`${type} connection looks good.`)
    }
  }, [])

  // ─────────────────────────────────────────────────────────────
  // Fullscreen
  // ─────────────────────────────────────────────────────────────

  // The Fullscreen API on arbitrary (non-<video>) elements isn't
  // supported at all on iOS Safari, and is missing/flaky in some
  // Android WebViews and in-app browsers (Instagram/Facebook/etc).
  // Previously requestFullscreen() would just throw there, fsStatus
  // stayed 'error' forever, and since canProceed requires fsOk, the
  // student could never pass this screen on those devices -- so on
  // mobile they never reached TakeQuiz at all (not the camera preview,
  // not the submit button, nothing). Feature-detect up front and treat
  // "not supported" as an automatic pass instead of a dead end.
  const el = typeof document !== 'undefined' ? document.documentElement : null
  const fullscreenSupported = !!(
    el && (
      el.requestFullscreen ||
      el.webkitRequestFullscreen ||
      el.webkitRequestFullScreen ||
      el.mozRequestFullScreen ||
      el.msRequestFullscreen
    )
  )

  useEffect(() => {
    if (!fullscreenSupported) {
      setFsStatus('ok')
      setFsError('')
      return
    }
    const onFsChange = () => {
      if (document.fullscreenElement) {
        setFsStatus('ok')
        setFsError('')
      } else if (fsStatus === 'ok') {
        setFsStatus('error')
        setFsError(
          'You exited fullscreen. Please re-enter fullscreen to continue.'
        )
      }
    }

    document.addEventListener('fullscreenchange', onFsChange)

    return () => {
      document.removeEventListener('fullscreenchange', onFsChange)
    }
  }, [fsStatus, fullscreenSupported])

  // ─────────────────────────────────────────────────────────────
  // Camera cleanup
  // ─────────────────────────────────────────────────────────────

  useEffect(() => {
    return () => {
      streamRef.current?.getTracks().forEach((track) => track.stop())
    }
  }, [])

  // ─────────────────────────────────────────────────────────────
  // Attach camera stream
  // ─────────────────────────────────────────────────────────────

  useEffect(() => {
    const video = videoRef.current
    const stream = streamRef.current

    if (!video || !stream) return

    if (video.srcObject !== stream) {
      video.srcObject = stream
      video.muted = true
      video.playsInline = true

      video.play().catch(() => {})
    }
  }, [camStatus, enableFaceEnroll, requireCamera, facePreview])

  // ─────────────────────────────────────────────────────────────
  // Request fullscreen
  // ─────────────────────────────────────────────────────────────

  const requestFullscreen = async () => {
    if (!fullscreenSupported) {
      // Nothing to request -- the feature-detect effect above already
      // marks this 'ok' so the flow isn't blocked on this device.
      return
    }

    setFsStatus('pending')
    setFsError('')

    try {
      const target = document.documentElement
      const request =
        target.requestFullscreen ||
        target.webkitRequestFullscreen ||
        target.webkitRequestFullScreen ||
        target.mozRequestFullScreen ||
        target.msRequestFullscreen

      await request.call(target)

      setFsStatus('ok')
      setFsError('')
    } catch (e) {
      setFsStatus('error')
      setFsError(
        e?.message ||
          'Fullscreen permission was denied. Please allow fullscreen.'
      )
    }
  }

  // ─────────────────────────────────────────────────────────────
  // Request camera
  // ─────────────────────────────────────────────────────────────

  const requestCamera = async () => {
    setCamStatus('pending')
    setCamError('')

    if (
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia
    ) {
      const insecure = window.isSecureContext === false

      setCamStatus(requireCamera ? 'error' : 'warn')

      setCamError(
        insecure
          ? 'Camera requires HTTPS or localhost.'
          : 'Camera is not supported in this browser.'
      )

      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: true,
        audio: false,
      })

      streamRef.current = stream

      setCamStatus('ok')
      setCamError('')
    } catch (e) {
      const msg =
        e?.name === 'NotAllowedError'
          ? 'Camera permission denied. Please allow camera access.'
          : e?.name === 'NotFoundError'
            ? 'No camera was found on this device.'
            : e?.message || 'Camera access failed.'

      setCamStatus(requireCamera ? 'error' : 'warn')
      setCamError(msg)
    }
  }

  // ─────────────────────────────────────────────────────────────
  // Run checks
  // ─────────────────────────────────────────────────────────────

  const runChecks = async () => {
    setChecking(true)

    await requestFullscreen()

    if (requireCamera || enableFaceEnroll) {
      await requestCamera()
    }

    setChecking(false)
  }

  // ─────────────────────────────────────────────────────────────
  // Face capture
  // ─────────────────────────────────────────────────────────────

  const captureFace = () => {
    const video = videoRef.current

    if (!video || video.readyState < 2) return

    const canvas =
      canvasRef.current || document.createElement('canvas')

    canvasRef.current = canvas

    canvas.width = video.videoWidth || 480
    canvas.height = video.videoHeight || 360

    canvas
      .getContext('2d')
      ?.drawImage(video, 0, 0, canvas.width, canvas.height)

    setFacePreview(canvas.toDataURL('image/jpeg', 0.85))
    setFaceStatus('captured')
    setFaceError('')
  }

  const retakeFace = () => {
    setFacePreview(null)
    setFaceStatus('idle')
    setFaceError('')
  }

  // ─────────────────────────────────────────────────────────────
  // Confirm face
  // ─────────────────────────────────────────────────────────────

  const confirmFace = async () => {
    const canvas = canvasRef.current

    // Either an authenticated token or a guest (slug, email) pair is
    // needed to know which enroll endpoint to hit -- see the two
    // branches below.
    const isGuest = !token && guestSlug && guestEmail
    if (!canvas || (!token && !isGuest)) return

    setFaceStatus('uploading')

    canvas.toBlob(
      async (blob) => {
        if (!blob) {
          setFaceStatus('error')
          setFaceError(
            'Could not read the captured photo. Please retake it.'
          )
          return
        }

        try {
          if (isGuest) {
            await api.publicEnrollFace(guestSlug, guestEmail, blob)
          } else {
            await api.enrollFace(token, blob)
          }

          setFaceStatus('ok')
          setFaceError('')
        } catch (e) {
          setFaceStatus('error')
          setFaceError(
            e.message ||
              'Could not save your ID photo. Please retake it.'
          )
        }
      },
      'image/jpeg',
      0.85
    )
  }

  // ─────────────────────────────────────────────────────────────
  // Ready state
  // ─────────────────────────────────────────────────────────────

  // Easy-mode quizzes don't require fullscreen at all -- don't block
  // start on it, though the button below still lets a student turn it on
  // voluntarily.
  const fsOk = !requireFullscreen || fsStatus === 'ok'
  const camOk = !requireCamera || camStatus === 'ok'

  const faceOk =
    !enableFaceEnroll ||
    !camOk ||
    faceStatus === 'ok'

  const canProceed =
    fsOk &&
    camOk &&
    faceOk &&
    integrityConsent

  // ─────────────────────────────────────────────────────────────
  // UI
  // ─────────────────────────────────────────────────────────────

  return (
    <div className="flex h-dvh w-full items-center overflow-y-auto px-2 py-1.5 sm:min-h-dvh sm:h-auto sm:items-start sm:px-6 sm:py-8 lg:px-8">
      <div className="mx-auto w-full max-w-6xl">

        {/* Header */}
        {/* <div className="mb-6 text-center">
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-white/10 bg-white/[0.05] text-2xl shadow-xl"><EmojiIcon value="🛡️" /></div>

          <h1 className="font-head text-2xl font-bold tracking-tight text-white sm:text-3xl">
            Ready to start?
          </h1>

          <p className="mx-auto mt-2 max-w-xl text-sm leading-relaxed text-white/45">
            Let&apos;s make sure your device is ready before you begin the
            quiz.
          </p>
        </div> */}

        {/* Main Card */}
        <div className="permissions-card overflow-hidden rounded-2xl border border-white/10 bg-[#101116]/90 shadow-2xl backdrop-blur-xl sm:rounded-3xl">

          <div className="grid lg:grid-cols-[0.85fr_1.15fr]">

            {/* ═══════════════════════════════════════════════════════
                LEFT — PERMISSIONS
            ═══════════════════════════════════════════════════════ */}

            <section className="border-b border-white/10 p-2 sm:p-8 lg:border-b-0 lg:border-r">
              
              <div className="mb-1.5 sm:mb-6">
                <div className="mb-1 hidden text-xs font-bold uppercase tracking-[0.18em] text-white/30 sm:block">
                  Step 01
                </div>

                <h2 className="text-base font-semibold text-white sm:text-lg">
                  Device permissions
                </h2>

                <p className="mt-1 hidden text-sm text-white/40 sm:block">
                  Check the requirements before entering the quiz.
                </p>
              </div>

              {/* Mobile: icons only, one row, no text list --
                  fullscreen | camera | id | network, each colored by
                  status. Desktop keeps the full detailed rows below. */}
              <div className="flex gap-1 sm:hidden">
                <StatusIcon icon="⛶" label="Screen" status={fsStatus} />

                {requireCamera && (
                  <StatusIcon icon="📷" label="Camera" status={camStatus} />
                )}

                {enableFaceEnroll && camOk && (
                  <StatusIcon
                    icon="🪪"
                    label="ID"
                    status={
                      faceStatus === 'ok'
                        ? 'ok'
                        : faceStatus === 'error'
                          ? 'error'
                          : faceStatus === 'uploading'
                            ? 'pending'
                            : 'idle'
                    }
                  />
                )}

                <StatusIcon icon="📶" label="Network" status={netStatus} />
              </div>

              <div className="hidden space-y-1.5 sm:block sm:space-y-3">

                <StatusRow
                  icon="⛶"
                  label="Fullscreen"
                  status={fsStatus}
                  detail={
                    fsError ||
                    (fsStatus === 'ok'
                      ? (fullscreenSupported
                          ? 'Fullscreen is active.'
                          : 'Not supported on this device — continuing without it.')
                      : (requireFullscreen
                          ? 'Required to prevent switching windows.'
                          : 'Optional for this test — turn it on if you\'d like fewer distractions.'))
                  }
                />

                {requireCamera && (
                  <StatusRow
                    icon="📷"
                    label="Camera"
                    status={camStatus}
                    detail={
                      camError ||
                      (camStatus === 'ok'
                        ? 'Camera access granted.'
                        : 'Required for proctoring.')
                    }
                  />
                )}

                {enableFaceEnroll && camOk && (
                  <StatusRow
                    icon="🪪"
                    label="Identity photo"
                    status={
                      faceStatus === 'ok'
                        ? 'ok'
                        : faceStatus === 'error'
                          ? 'error'
                          : faceStatus === 'uploading'
                            ? 'pending'
                            : 'idle'
                    }
                    detail={
                      faceError ||
                      (faceStatus === 'ok'
                        ? 'Identity photo saved.'
                        : 'A clear face photo is required.')
                    }
                  />
                )}

                <StatusRow
                  icon="📶"
                  label="Network"
                  status={netStatus}
                  detail={
                    netDetail || 'Checking your connection...'
                  }
                />

              </div>

              {/* Error / warning messages */}
              <div className="mt-2 space-y-1.5 sm:mt-5 sm:space-y-2">

                {fsStatus === 'error' && (
                  <div className="rounded-xl border border-rose-400/15 bg-rose-400/[0.06] px-3 py-2 text-[11px] leading-snug text-rose-300 sm:rounded-2xl sm:px-4 sm:py-3 sm:text-xs sm:leading-relaxed">
                    <span className="mr-2"><EmojiIcon value="⚠" /></span>
                    {fsError}
                  </div>
                )}

                {camStatus === 'warn' && camError && (
                  <div className="rounded-xl border border-amber-400/15 bg-amber-400/[0.06] px-3 py-2 text-[11px] leading-snug text-amber-300 sm:rounded-2xl sm:px-4 sm:py-3 sm:text-xs sm:leading-relaxed">
                    <span className="mr-2"><EmojiIcon value="⚠" /></span>
                    {camError}
                  </div>
                )}

                {netStatus === 'warn' && (
                  <div className="rounded-xl border border-amber-400/15 bg-amber-400/[0.06] px-3 py-2 text-[11px] leading-snug text-amber-300 sm:rounded-2xl sm:px-4 sm:py-3 sm:text-xs sm:leading-relaxed">
                    <span className="mr-2"><EmojiIcon value="⚠" /></span>
                    {netDetail}
                  </div>
                )}

              </div>

              {/* Permission CTA */}
              {!fsOk && (
                <button
                  type="button"
                  onClick={runChecks}
                  disabled={
                    checking ||
                    fsStatus === 'pending' ||
                    camStatus === 'pending'
                  }
                  className="mt-2 flex w-full items-center justify-center gap-2 rounded-xl border border-white/10 bg-white/[0.07] px-4 py-2.5 text-xs font-semibold text-white transition-all hover:bg-white/[0.11] hover:border-white/20 disabled:cursor-not-allowed disabled:opacity-50 sm:mt-6 sm:rounded-2xl sm:px-5 sm:py-3.5 sm:text-sm"
                >
                  {checking ? (
                    <>
                      <span className="animate-spin">◌</span>
                      Checking permissions...
                    </>
                  ) : (
                    <>
                      <EmojiIcon value="🔒" />
                      Grant permissions
                    </>
                  )}
                </button>
              )}

              {/* Voluntary fullscreen -- this quiz doesn't require
                  fullscreen (fsOk is already true), but a student can
                  still choose to turn it on for fewer distractions. Only
                  offered when it's actually supported and not already
                  active; once active, the StatusRow above already shows
                  "Fullscreen is active." so this button disappears. */}
              {fsOk && !requireFullscreen && fullscreenSupported && fsStatus !== 'ok' && (
                <button
                  type="button"
                  onClick={requestFullscreen}
                  disabled={fsStatus === 'pending'}
                  className="mt-2 flex w-full items-center justify-center gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-4 py-2.5 text-xs font-semibold text-white/50 transition-all hover:bg-white/[0.07] hover:text-white/80 disabled:cursor-not-allowed disabled:opacity-50 sm:mt-6 sm:rounded-2xl sm:px-5 sm:py-3.5 sm:text-sm"
                >
                  {fsStatus === 'pending' ? (
                    <>
                      <span className="animate-spin">◌</span>
                      Entering fullscreen...
                    </>
                  ) : (
                    <>
                      ⛶
                      Enter fullscreen (optional)
                    </>
                  )}
                </button>
              )}

              <div className="mt-3 hidden rounded-2xl border border-white/[0.07] bg-white/[0.025] p-4 sm:mt-6 sm:block">
                <div className="flex gap-3">
                  <div className="text-lg"><EmojiIcon value="🔐" /></div>

                  <div>
                    <p className="text-xs font-semibold text-white/70">
                      Your privacy matters
                    </p>

                    <p className="mt-1 text-[11px] leading-relaxed text-white/30">
                      Camera access is used only for the integrity
                      checks required by this quiz.
                    </p>
                  </div>
                </div>
              </div>
            </section>

            {/* ═══════════════════════════════════════════════════════
                RIGHT — CAMERA / START
            ═══════════════════════════════════════════════════════ */}

            <section className="p-2 sm:p-8">

              <div className="mb-1.5 hidden sm:mb-6 sm:block">
                <div className="mb-1 hidden text-xs font-bold uppercase tracking-[0.18em] text-white/30 sm:block">
                  Step 02
                </div>

                <h2 className="text-base font-semibold text-white sm:text-lg">
                  Identity &amp; quiz start
                </h2>

                <p className="mt-1 hidden text-sm text-white/40 sm:block">
                  Complete the final checks to start your quiz.
                </p>
              </div>

              {/* Camera section */}
              {enableFaceEnroll && camOk ? (
                <div className="rounded-2xl border border-white/10 bg-black/20 p-2 sm:rounded-3xl sm:p-5">

                  <div className="mb-2 hidden sm:mb-4 sm:block">
                    <div className="flex items-center justify-between">
                      <div>
                        <p className="text-sm font-semibold text-white/90">
                          Identity verification
                        </p>

                        <p className="mt-1 text-xs text-white/35">
                          Look directly at the camera in good lighting.
                        </p>
                      </div>

                      <div className="rounded-full border border-emerald-400/15 bg-emerald-400/[0.07] px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-emerald-300">
                        Secure
                      </div>
                    </div>
                  </div>

                  {/* Camera -- capped aspect ratio + max-height on mobile
                      instead of aspect-video so a tall phone viewport
                      doesn't have to grow the whole card (and push the
                      capture button off-screen) just to fit a widescreen
                      frame; sm+ still gets the full aspect-video frame. */}
                  <div className="relative aspect-[4/3] max-h-[18vh] w-full overflow-hidden rounded-xl border border-white/10 bg-[#07080a] sm:aspect-video sm:max-h-none sm:rounded-2xl">

                    <video
                      ref={videoRef}
                      muted
                      playsInline
                      className="h-full w-full object-cover"
                      style={{
                        display: facePreview ? 'none' : 'block',
                        transform: 'scaleX(-1)',
                      }}
                    />

                    {facePreview && (
                      <img
                        src={facePreview}
                        alt="Captured ID"
                        className="h-full w-full object-cover"
                        style={{
                          transform: 'scaleX(-1)',
                        }}
                      />
                    )}

                    {/* Face frame */}
                    {!facePreview && (
                      <div className="pointer-events-none absolute inset-0 flex items-center justify-center">

                        <div className="relative h-[72%] w-[38%] max-w-[190px] min-w-[130px] rounded-[45%] border-2 border-white/50">

                          <div className="absolute -left-1 -top-1 h-6 w-6 rounded-tl-xl border-l-2 border-t-2 border-white" />
                          <div className="absolute -right-1 -top-1 h-6 w-6 rounded-tr-xl border-r-2 border-t-2 border-white" />
                          <div className="absolute -bottom-1 -left-1 h-6 w-6 rounded-bl-xl border-b-2 border-l-2 border-white" />
                          <div className="absolute -bottom-1 -right-1 h-6 w-6 rounded-br-xl border-b-2 border-r-2 border-white" />

                        </div>

                      </div>
                    )}

                    {/* Camera status */}
                    <div className="absolute bottom-3 left-3 flex items-center gap-2 rounded-full border border-white/10 bg-black/60 px-3 py-1.5 backdrop-blur-md">
                      <span
                        className={`h-2 w-2 rounded-full ${
                          camStatus === 'ok'
                            ? 'bg-emerald-400'
                            : 'bg-amber-400'
                        }`}
                      />

                      <span className="camera-status-pill-text text-[10px] font-semibold text-white/70">
                        {camStatus === 'ok'
                          ? 'Camera active'
                          : 'Camera waiting'}
                      </span>
                    </div>

                  </div>

                  {/* Face error */}
                  {faceStatus === 'error' && faceError && (
                    <div className="mt-3 rounded-xl border border-rose-400/15 bg-rose-400/[0.06] px-3 py-2.5 text-xs text-rose-300">
                      {faceError}
                    </div>
                  )}

                  {/* Capture controls */}
                  <div className="mt-1.5 sm:mt-4">

                    {faceStatus === 'idle' && (
                      <button
                        type="button"
                        onClick={captureFace}
                        className="flex w-full items-center justify-center gap-2 rounded-xl bg-white px-4 py-2 text-xs font-bold text-black shadow-lg transition-all hover:scale-[1.01] hover:bg-white/90 active:scale-[0.99] sm:rounded-2xl sm:px-5 sm:py-3.5 sm:text-sm"
                      >
                        <EmojiIcon value="📸" />
                        Capture photo
                      </button>
                    )}

                    {(faceStatus === 'captured' ||
                      faceStatus === 'error') && (
                      <div className="grid grid-cols-2 gap-1.5 sm:gap-2">

                        <button
                          type="button"
                          onClick={retakeFace}
                          className="rounded-xl border border-white/10 bg-white/[0.05] px-3 py-2 text-xs font-semibold text-white/70 transition-all hover:bg-white/[0.09] hover:text-white sm:rounded-2xl sm:px-4 sm:py-3.5 sm:text-sm"
                        >
                          ↺ Retake
                        </button>

                        <button
                          type="button"
                          onClick={confirmFace}
                          className="rounded-xl bg-white px-3 py-2 text-xs font-bold text-black transition-all hover:bg-white/90 sm:rounded-2xl sm:px-4 sm:py-3.5 sm:text-sm"
                        >
                          ✓ Use photo
                        </button>

                      </div>
                    )}

                    {faceStatus === 'uploading' && (
                      <button
                        type="button"
                        disabled
                        className="flex w-full items-center justify-center gap-2 rounded-xl bg-white/70 px-4 py-2 text-xs font-bold text-black disabled:cursor-not-allowed sm:rounded-2xl sm:px-5 sm:py-3.5 sm:text-sm"
                      >
                        <span className="animate-spin">◌</span>
                        Saving photo...
                      </button>
                    )}

                    {faceStatus === 'ok' && (
                      <div className="flex items-center justify-center gap-2 rounded-xl border border-emerald-400/15 bg-emerald-400/[0.07] px-4 py-2 text-xs font-semibold text-emerald-300 sm:rounded-2xl sm:py-3.5 sm:text-sm">
                        <span>✓</span>
                        Identity photo saved
                      </div>
                    )}

                  </div>
                </div>
              ) : (
                <div className="flex min-h-[56px] items-center justify-center rounded-2xl border border-dashed border-white/10 bg-white/[0.02] sm:min-h-[280px] sm:rounded-3xl">
                  <div className="text-center">
                    <div className="mx-auto mb-2 hidden h-14 w-14 items-center justify-center rounded-2xl bg-white/[0.05] text-2xl sm:mb-3 sm:flex"><EmojiIcon value="🛡️" /></div>

                    <p className="text-xs font-semibold text-white/70 sm:text-sm">
                      No identity photo required
                    </p>

                    <p className="mt-1 hidden max-w-xs text-xs leading-relaxed text-white/30 sm:block">
                      Complete the permissions on the left to continue.
                    </p>
                  </div>
                </div>
              )}

              {/* Consent */}
              <label
                className={`mt-2 flex cursor-pointer gap-2.5 rounded-xl border p-2 transition-all sm:mt-5 sm:gap-3 sm:rounded-2xl sm:p-4 ${
                  integrityConsent
                    ? 'border-emerald-400/20 bg-emerald-400/[0.06]'
                    : 'border-white/10 bg-white/[0.025] hover:border-white/20 hover:bg-white/[0.04]'
                }`}
              >
                <input
                  type="checkbox"
                  checked={integrityConsent}
                  onChange={(e) =>
                    onIntegrityConsentChange?.(
                      e.target.checked
                    )
                  }
                  className="mt-0.5 h-5 w-5 shrink-0 cursor-pointer accent-emerald-400"
                />

                {/* Full legal text stays for sm+; mobile gets a single
                    short line so the label doesn't eat the screen --
                    the checkbox + label heading is still enough for
                    informed consent at a glance, full text is one tap
                    (checking the box) away from being read via desktop
                    or by rotating, and legally the acknowledgement text
                    is unchanged, just visually deferred. */}
                <span className="text-xs leading-relaxed text-white/50">
                  <strong className="font-semibold text-white/80">
                    Integrity acknowledgement
                  </strong>

                  <span className="block text-[11px] text-white/40 sm:hidden">
                    Camera frames + browser signals monitored. Not stored{enableFaceEnroll ? '; ID photo compared live.' : '.'}
                  </span>

                  <span className="hidden sm:inline">
                    <br />
                    I understand that this exam periodically sends
                    temporary camera frames for face-count and phone
                    detection and records limited browser integrity
                    signals. Frames are not stored
                    {enableFaceEnroll
                      ? '. My captured ID photo is stored encrypted and compared with live frames during the exam.'
                      : '; no biometric identity matching is used.'}
                  </span>
                </span>
              </label>

              {/* Start Quiz */}
              <div className="mt-2 sm:mt-5">

                {!fsOk ? (
                  <button
                    type="button"
                    onClick={runChecks}
                    disabled={checking}
                    className="group flex w-full items-center justify-center gap-2 rounded-xl border border-white/10 bg-white/[0.06] px-4 py-2.5 text-xs font-bold text-white transition-all hover:bg-white/[0.1] disabled:cursor-not-allowed disabled:opacity-50 sm:gap-3 sm:rounded-2xl sm:px-5 sm:py-4 sm:text-sm"
                  >
                    <EmojiIcon value="🔒" />
                    Complete permissions first
                  </button>
                ) : enableFaceEnroll &&
                  camOk &&
                  faceStatus !== 'ok' ? (
                  <button
                    type="button"
                    disabled
                    className="w-full cursor-not-allowed rounded-xl bg-white/[0.06] px-4 py-2.5 text-xs font-bold text-white/30 sm:rounded-2xl sm:px-5 sm:py-4 sm:text-sm"
                  >
                    Capture your ID photo to continue
                  </button>
                ) : !integrityConsent ? (
                  <button
                    type="button"
                    disabled
                    className="w-full cursor-not-allowed rounded-xl bg-white/[0.06] px-4 py-2.5 text-xs font-bold text-white/30 sm:rounded-2xl sm:px-5 sm:py-4 sm:text-sm"
                  >
                    Accept the integrity notice to continue
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={onReady}
                    disabled={!canProceed}
                    className="group flex w-full items-center justify-center gap-2 rounded-xl bg-white px-4 py-2.5 text-xs font-bold text-black shadow-xl transition-all duration-200 hover:scale-[1.01] hover:bg-white/90 active:scale-[0.99] sm:gap-3 sm:rounded-2xl sm:px-5 sm:py-4 sm:text-sm"
                  >
                    <span><EmojiIcon value="🚀" /></span>
                    Start Quiz
                    <span className="transition-transform group-hover:translate-x-1">
                      →
                    </span>
                  </button>
                )}

                {/* Optional camera skip */}
                {!requireCamera &&
                  camStatus === 'warn' &&
                  fsOk && (
                    <button
                      type="button"
                      onClick={onReady}
                      className="mt-2 w-full rounded-2xl px-4 py-3 text-xs font-semibold text-white/35 transition-colors hover:text-white/60"
                    >
                      Continue without camera →
                    </button>
                  )}

              </div>

              <p className="mt-2 hidden text-center text-[10px] leading-relaxed text-white/20 sm:mt-5 sm:block">
                Your quiz activity may be monitored for integrity
                purposes. Please remain in fullscreen mode throughout
                the quiz.
              </p>

            </section>
          </div>
        </div>

      </div>
    </div>
  )
}