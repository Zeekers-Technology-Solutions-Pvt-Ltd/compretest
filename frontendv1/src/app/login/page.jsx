'use client'

import { useState } from 'react'
import PasswordInput from '@/components/PasswordInput'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { Spinner } from '../../components/Shared'
import GoogleSignInButton from '../../components/GoogleSignInButton'

export default function Login() {
  const { login, loginWithGoogle } = useAuth()
  const toast = useToast()
  const router = useRouter()
  const nextPath = typeof window === 'undefined' ? null : new URLSearchParams(window.location.search).get('next')
  const [form, setForm] = useState({ username: '', password: '' })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [googleLoading, setGoogleLoading] = useState(false)

  // One place for every failed sign-in: inline alert (stays visible) plus a
  // toast. e.message already says exactly what happened -- "Invalid
  // credentials", "Backend server unreachable...", "Server error (500)...".
  const showError = (e) => {
    const message = e?.message || 'Sign-in failed. Please try again.'
    setError(message)
    toast(message, 'error')
  }

  const goToDest = (user) => {
    // Same next-path handling as the password flow below.
    router.replace(nextPath || (user.is_admin ? '/admin' : '/dashboard'))
  }

  const handleGoogleCredential = async (credential) => {
    setError('')
    setGoogleLoading(true)
    try {
      const user = await loginWithGoogle(credential)
      toast('Welcome!', 'success')
      goToDest(user)
    } catch (e) {
      showError(e)
    } finally {
      setGoogleLoading(false)
    }
  }

  const submit = async e => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const user = await login(form.username, form.password)
      toast('Welcome back!', 'success')
      // If they arrived here via a shared link (e.g. /live/:code/:link_token)
      // that redirected them to log in first (see (protected)/layout.jsx's
      // ?next= redirect), send them back to it instead of the default
      // dashboard.
      goToDest(user)
    } catch (e) {
      // Structured 403 from POST /auth/login (see app/routers/auth.py) --
      // this account exists and the password was right, it just hasn't
      // verified its email yet. Send them to finish that instead of just
      // showing a red error banner they can't act on.
      if (e.detail?.code === 'email_not_verified') {
        toast('Please verify your email to continue.', 'info')
        router.push(`/verify-email?email=${encodeURIComponent(e.detail.email)}`)
        return
      }
      showError(e)
    } finally {
      setLoading(false)
    }
  }

  const busy = loading || googleLoading

  return (
    <div className="auth-page">
      <div className="auth-bg" />
      <div className="auth-card fade-up">
        <div className="auth-logo"><img src="/logo-icon.png" alt="" width="56" height="56" style={{ display: 'block', margin: '0 auto 0.5rem' }} />Compre<span>Test</span></div>
        <div className="auth-subtitle">Sign in to continue learning</div>

        {error && <div className="auth-error" role="alert" aria-live="assertive">{error}</div>}

        <GoogleSignInButton onCredential={handleGoogleCredential} disabled={busy} />

        <div className="auth-divider"><span>or continue with email</span></div>

        <form onSubmit={submit} className="flex flex-col gap-4">
          <div className="input-group">
            <label className="input-label">Username</label>
            <input className="input" placeholder="your_username" value={form.username}
              onChange={e => setForm(f => ({ ...f, username: e.target.value }))} required />
          </div>
          <div className="input-group">
            <label className="input-label">Password</label>
            <PasswordInput className="input"  placeholder="••••••••" value={form.password}
              onChange={e => setForm(f => ({ ...f, password: e.target.value }))} required />
          </div>
          <button className="btn btn-primary btn-lg w-full mt-2" type="submit" disabled={busy}>
            {loading ? <Spinner sm /> : 'Sign In'}
          </button>
        </form>

        <div className="auth-switch">
          Don&apos;t have an account? <Link href="/register">Create one</Link>
        </div>

        <div className="auth-switch">
          Just browsing? <Link href="/exams">Try a free practice test</Link>
        </div>
      </div>
    </div>
  )
}
