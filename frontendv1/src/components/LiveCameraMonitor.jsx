'use client'

import { useEffect, useRef } from 'react'
import { resolveApiBase } from '../api/base'
import { createGazeTracker } from '../utils/gazeTracker'

const INTERVAL_MS = 900
const CONFIRMATIONS = 2

export default function LiveCameraMonitor({ enabled, channelCode, token, onViolation }) {
  const videoRef = useRef(null)
  const countsRef = useRef({})
  const totalsRef = useRef({})
  const onViolationRef = useRef(onViolation)
  onViolationRef.current = onViolation

  useEffect(() => {
    if (!enabled || !channelCode || !token) return
    let stopped = false
    let stream = null
    let timer = null
    let busy = false
    let gazeTracker = null
    let gazeTimer = null

    const start = async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false })
        if (stopped) {
          stream.getTracks().forEach(t => t.stop())
          return
        }
        if (videoRef.current) {
          videoRef.current.srcObject = stream
          await videoRef.current.play().catch(() => {})
        }
      } catch {
        return
      }

      try {
        gazeTracker = await createGazeTracker({
          awayStreakThreshold: 2,
          onGazeAway: (meta) => onViolationRef.current?.('gaze_away', meta),
        })
        gazeTimer = setInterval(() => {
          if (!stopped && videoRef.current) gazeTracker?.sample(videoRef.current)
        }, 350)
      } catch {
        // Gaze model unavailable; face and phone checks continue normally
      }

      const canvas = document.createElement('canvas')
      canvas.width = 640
      canvas.height = 480
      const ctx = canvas.getContext('2d')
      const base = resolveApiBase()

      timer = setInterval(() => {
        if (stopped || busy || !videoRef.current || videoRef.current.readyState < 2) return
        busy = true
        ctx.drawImage(videoRef.current, 0, 0, canvas.width, canvas.height)
        canvas.toBlob(async (blob) => {
          if (!blob || stopped) {
            busy = false
            return
          }
          try {
            const form = new FormData()
            form.append('file', blob, 'live-frame.jpg')
            const res = await fetch(`${base}/live/${encodeURIComponent(channelCode)}/analyze-frame`, {
              method: 'POST',
              headers: { Authorization: `Bearer ${token}` },
              body: form,
            })
            if (res.ok) {
              const data = await res.json()
              const active = new Set(data.signals || [])
              for (const key of ['phone_detected', 'multiple_faces', 'face_not_detected', 'unknown_face']) {
                const needed = key === 'phone_detected' ? 1 : CONFIRMATIONS
                if (active.has(key)) {
                  countsRef.current[key] = (countsRef.current[key] || 0) + 1
                  if (countsRef.current[key] === needed) {
                    totalsRef.current[key] = (totalsRef.current[key] || 0) + 1
                    onViolationRef.current?.(key, totalsRef.current[key])
                  }
                } else {
                  countsRef.current[key] = 0
                }
              }
            }
          } catch {
            // ignore transient network errors
          } finally {
            busy = false
          }
        }, 'image/jpeg', 0.7)
      }, INTERVAL_MS)
    }

    start()

    return () => {
      stopped = true
      if (timer) clearInterval(timer)
      if (gazeTimer) clearInterval(gazeTimer)
      try { gazeTracker?.stop() } catch {}
      if (stream) stream.getTracks().forEach(t => t.stop())
    }
  }, [enabled, channelCode, token])

  // Not display:none: phone browsers stop decoding a hidden <video>, which is why
  // faces were never seen on mobile. Keep it rendered, invisible and off to the side.
  return (
    <video
      ref={videoRef}
      muted
      playsInline
      autoPlay
      aria-hidden="true"
      style={{ position: 'fixed', right: 0, bottom: 0, width: 160, height: 120, opacity: 0.01, pointerEvents: 'none', zIndex: -1 }}
    />
  )
}
