// Client-side gaze tracking for exam proctoring.
//
// Runs entirely in the browser using MediaPipe's FaceLandmarker (WASM +
// a small pretrained model, loaded lazily from a CDN — no backend model,
// no frames ever leave the browser for this check). Uses the built-in
// eye-gaze blendshape scores (eyeLookOutLeft/Right) rather than raw iris
// geometry math, which is far more robust to head angle and lighting.
//
// This is a heuristic signal, same spirit as the rest of this app's
// proctoring events (see app/services/risk_score.py) — a review flag,
// never an automated finding of misconduct on its own.

let visionModulePromise = null

function loadVisionModule() {
  if (!visionModulePromise) {
    // Dynamic import from a CDN — deliberately not bundled, since the
    // wasm+model payload is multiple MB and most quizzes never need it
    // (gaze tracking is opt-in per quiz via the caller).
    visionModulePromise = import(
      /* webpackIgnore: true */ 'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs'
    )
  }
  return visionModulePromise
}

const GAZE_SCORE_THRESHOLD = 0.5 // 0..1 blendshape confidence; conservative so normal reading doesn't trip it
const DEFAULT_AWAY_STREAK = 3    // consecutive samples before reporting (debounce against blinks/quick glances)

export class GazeTrackerUnavailable extends Error {}

/**
 * Creates a tracker bound to a live <video> element. Call `sample()`
 * periodically (e.g. every 600-800ms) from an interval — each call runs
 * one inference pass and returns { away, faceFound } or null if the
 * video isn't ready yet. onGazeAway/onGazeBack fire once per debounced
 * transition, not once per sample.
 */
export async function createGazeTracker({ onGazeAway, onGazeBack, awayStreakThreshold = DEFAULT_AWAY_STREAK } = {}) {
  let FaceLandmarker, FilesetResolver
  try {
    ;({ FaceLandmarker, FilesetResolver } = await loadVisionModule())
  } catch (e) {
    throw new GazeTrackerUnavailable('Could not load the gaze-tracking model (offline or blocked CDN?)')
  }

  const filesetResolver = await FilesetResolver.forVisionTasks(
    'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm'
  )
  const faceLandmarker = await FaceLandmarker.createFromOptions(filesetResolver, {
    baseOptions: {
      modelAssetPath: 'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task',
      delegate: 'GPU',
    },
    outputFaceBlendshapes: true,
    outputFacialTransformationMatrixes: false,
    runningMode: 'VIDEO',
    numFaces: 1,
  })

  let awayStreak = 0
  let awayReported = false
  let stopped = false

  function sample(videoEl) {
    if (stopped || !videoEl || videoEl.readyState < 2 || videoEl.videoWidth === 0) return null
    let result
    try {
      result = faceLandmarker.detectForVideo(videoEl, performance.now())
    } catch {
      return null
    }
    const shapes = result?.faceBlendshapes?.[0]?.categories
    if (!shapes || shapes.length === 0) {
      // No face in frame — the camera-frame face_not_detected signal
      // already covers this case server-side; don't double-report here.
      awayStreak = 0
      return { away: false, faceFound: false }
    }

    const byName = {}
    for (const c of shapes) byName[c.categoryName] = c.score
    const outLeft = byName.eyeLookOutLeft || 0
    const outRight = byName.eyeLookOutRight || 0
    const away = Math.max(outLeft, outRight) > GAZE_SCORE_THRESHOLD

    if (away) {
      awayStreak += 1
      if (awayStreak >= awayStreakThreshold && !awayReported) {
        awayReported = true
        onGazeAway?.({ outLeft, outRight })
      }
    } else {
      awayStreak = 0
      if (awayReported) {
        awayReported = false
        onGazeBack?.()
      }
    }
    return { away, faceFound: true, outLeft, outRight }
  }

  function stop() {
    stopped = true
    try { faceLandmarker.close() } catch {}
  }

  return { sample, stop }
}
