'use client'

import { getDeviceType } from '../utils/deviceDetect'
import EmojiIcon from '@/components/EmojiIcon'

// Shown instead of QuizPermissions when the quiz's admin-configured
// device_restriction excludes the device the student is currently on --
// see app/services/device_config.py / Quiz.device_restriction on the
// backend, resolved client-side via utils/deviceDetect.js.
export default function DeviceRestrictedNotice({ deviceRestriction, onBack }) {
  const allowedLabels = Object.entries(deviceRestriction || {})
    .filter(([, allowed]) => allowed)
    .map(([key]) => key[0].toUpperCase() + key.slice(1))

  return (
    <div className="min-h-screen w-full px-4 py-8 sm:px-6 lg:px-8 flex items-center justify-center">
      <div className="mx-auto w-full max-w-md text-center rounded-3xl border border-white/10 bg-[#101116]/90 p-8 shadow-2xl backdrop-blur-xl">
        <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl border border-white/10 bg-white/[0.05] text-2xl"><EmojiIcon value="🚫" /></div>

        <h1 className="font-head text-xl font-bold tracking-tight text-white">
          This device isn&apos;t allowed for this quiz
        </h1>

        <p className="mx-auto mt-2 text-sm leading-relaxed text-white/45">
          The quiz admin has restricted which devices can be used.
          {allowedLabels.length > 0 && (
            <> Allowed: <span className="text-white/70">{allowedLabels.join(', ')}</span>.</>
          )}
        </p>

        <p className="mt-3 text-xs text-white/30">
          Please switch to an allowed device and reopen this quiz.
        </p>

        {onBack && (
          <button type="button" onClick={onBack} className="btn btn-ghost mt-6">
            ← Back
          </button>
        )}
      </div>
    </div>
  )
}
