'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { api } from '../../api'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { Spinner } from '../../components/Shared'

const RESEND_COOLDOWN_SECONDS = 60

// Reached from /register (redirected straight here after account
// creation) or from /login (a password account that exists but hasn't
// verified yet -- see the 403 email_not_verified branch in Login.jsx).
// Uses window.location.search rather than the useSearchParams hook, same
// convention as Login.jsx's ?next= handling, since that needs no Suspense
// boundary around the page.
export default function VerifyEmail() {
  const { setSession } = useAuth()
  const toast = useToast()
  const router = useRouter()
  // Email comes from the sign-up / sign-in step (query string, or the copy we
  // keep in sessionStorage so a refresh does not lose it). When we already
  // know it, the person only has to type the code.
  const [email, setEmail] = useState(() => {
    if (typeof window === 'undefined') return ''
    return new URLSearchParams(window.location.search).get('email')
      || sessionStorage.getItem('pending_verify_email')
      || ''
  })
  const [editingEmail, setEditingEmail] = useState(false)
  const [otp, setOtp] = useState('')
  const [loading, setLoading] = useState(false)
  const [resending, setResending] = useState(false)
  const [error, setError] = useState('')
  const [cooldown, setCooldown] = useState(0)

  useEffect(() => {
    if (email) sessionStorage.setItem('pending_verify_email', email)
  }, [email])

  // A code was just sent by the previous step, so start the resend timer.
  useEffect(() => {
    if (email && typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('sent') === '1') setCooldown(30)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (cooldown <= 0) return
    const t = setInterval(() => setCooldown(c => (c > 0 ? c - 1 : 0)), 1000)
    return () => clearInterval(t)
  }, [cooldown])

  const submit = async e => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const data = await api.verifyEmail(email, otp)
      // Same Token shape as login()/loginWithGoogle() -- apply it directly
      // instead of sending them back to /login to sign in a second time.
      sessionStorage.removeItem('pending_verify_email')
      setSession(data)
      toast('Email verified!', 'success')
      router.replace(data.user.is_admin ? '/admin' : '/dashboard')
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  const resend = async () => {
    if (!email) {
      setError('Enter your email first')
      return
    }
    setError('')
    setResending(true)
    try {
      await api.resendOtp(email)
      toast('Verification code sent!', 'success')
      setCooldown(RESEND_COOLDOWN_SECONDS)
    } catch (e) {
      setError(e.message)
    } finally {
      setResending(false)
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-bg" />
      <div className="auth-card fade-up">
        <div className="auth-logo">Compre<span>Test</span></div>
        <div className="auth-subtitle">Verify your email</div>

        {error && <div className="auth-error">{error}</div>}

        {email && !editingEmail ? (
          <div className="verify-sent">
            <p>We sent a 6-digit code to</p>
            <strong>{email}</strong>
            <button type="button" className="verify-change" onClick={() => setEditingEmail(true)}>Use a different email</button>
          </div>
        ) : (
          <p className="text-sm text-white/50 -mt-3 mb-5 text-center">
            Enter your email and the 6-digit code we sent you to activate your account.
          </p>
        )}

        <form onSubmit={submit} className="flex flex-col gap-4">
          {(!email || editingEmail) && (
            <div className="input-group">
              <label className="input-label">Email</label>
              <input className="input" type="email" placeholder="you@example.com" value={email}
                onChange={e => setEmail(e.target.value)} required />
            </div>
          )}
          <div className="input-group">
            <label className="input-label">Verification code</label>
            <input
              className="input text-center tracking-[0.5em] text-lg"
              inputMode="numeric"
              pattern="[0-9]*"
              maxLength={6}
              placeholder="······"
              value={otp}
              onChange={e => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
              required
            />
          </div>
          <button className="btn btn-primary btn-lg w-full mt-2" type="submit" disabled={loading || otp.length !== 6}>
            {loading ? <Spinner sm /> : 'Verify & Continue'}
          </button>
        </form>

        <div className="auth-switch">
          Didn&apos;t get a code?{' '}
          <button
            type="button"
            className="text-accent-400 font-medium hover:text-accent-300 disabled:opacity-40 disabled:hover:text-accent-400"
            onClick={resend}
            disabled={resending || cooldown > 0}
          >
            {resending ? 'Sending…' : cooldown > 0 ? `Resend in ${cooldown}s` : 'Resend code'}
          </button>
        </div>

        <div className="auth-switch">
          Wrong email? <Link href="/register" onClick={() => sessionStorage.removeItem('pending_verify_email')}>Start over</Link>
        </div>
      </div>
    </div>
  )
}
