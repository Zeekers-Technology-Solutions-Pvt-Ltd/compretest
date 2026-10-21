// Classifies the current browser as 'mobile' | 'tablet' | 'desktop', for
// gating a quiz's per-device-type availability (Quiz.device_restriction --
// see app/services/device_config.py on the backend). Heuristic, client-side
// only -- same trust level as the rest of the pre-start checks in
// QuizPermissions.jsx (fullscreen/camera), not a hard security boundary.
export function getDeviceType() {
  if (typeof navigator === 'undefined') return 'desktop'

  const ua = navigator.userAgent || ''

  // iPadOS 13+ reports as a Mac in the UA string but exposes multi-touch,
  // which real desktop Macs don't.
  const isIpadOS = ua.includes('Macintosh') && navigator.maxTouchPoints > 1

  const isTabletUA = /iPad|Android(?!.*Mobile)/i.test(ua) || isIpadOS
  const isMobileUA = /iPhone|iPod|Android.*Mobile|Windows Phone|BlackBerry|IEMobile|Opera Mini/i.test(ua)

  if (isTabletUA) return 'tablet'
  if (isMobileUA) return 'mobile'

  // Fallback for UAs that don't clearly say either way: use viewport width
  // as a rough tablet/mobile split so an unrecognized touch device still
  // lands somewhere sensible.
  const width = typeof window !== 'undefined' ? window.innerWidth : 1280
  if (width <= 480) return 'mobile'
  if (width <= 1024 && 'ontouchstart' in window) return 'tablet'

  return 'desktop'
}

// deviceRestriction is the {"desktop": bool, "tablet": bool, "mobile": bool}
// dict from quiz.device_restriction. Missing/undefined is treated as
// "everything allowed" so quizzes that predate this feature never block.
export function isDeviceAllowed(deviceRestriction) {
  if (!deviceRestriction) return true
  const type = getDeviceType()
  return deviceRestriction[type] !== false
}
