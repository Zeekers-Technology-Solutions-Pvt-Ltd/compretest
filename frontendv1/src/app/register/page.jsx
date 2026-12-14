'use client'

import { useState } from 'react'
import PasswordInput from '@/components/PasswordInput'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { api } from '../../api'
import { useAuth } from '../../context/AuthContext'
import { useToast } from '../../context/ToastContext'
import { Spinner } from '../../components/Shared'
import GoogleSignInButton from '../../components/GoogleSignInButton'

export default function Register() {
  const { loginWithGoogle } = useAuth()
  const toast = useToast()
  const router = useRouter()
  const [form, setForm] = useState({ name: '', username: '', email: '', password: '' })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [googleLoading, setGoogleLoading] = useState(false)

  const handleGoogleCredential = async (credential) => {
    setError('')
    setGoogleLoading(true)
    try {
      // Google sign-in creates the account and logs in in one step, so
      // there's no separate "please log in" hop here like the password
      // form below.
      const user = await loginWithGoogle(credential)
      toast('Welcome!', 'success')
      router.replace(user.is_admin ? '/admin' : '/dashboard')
    } catch (e) {
      setError(e.message)
    } finally {
      setGoogleLoading(false)
    }
  }

  const submit = async e => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      await api.register(form)
      toast('Account created! Check your email for a verification code.', 'success')
      sessionStorage.setItem('pending_verify_email', form.email)
      router.push(`/verify-email?email=${encodeURIComponent(form.email)}&sent=1`)
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  const busy = loading || googleLoading

  return (
    <div className="auth-page">
      <div className="auth-bg" />
      <div className="auth-card fade-up">
        <div className="auth-logo">Compre<span>Test</span></div>
        <div className="auth-subtitle">Create your account</div>

        {error && <div className="auth-error">{error}</div>}

        <GoogleSignInButton onCredential={handleGoogleCredential} disabled={busy} />

        <div className="auth-divider"><span>or sign up with email</span></div>

        <form onSubmit={submit} className="flex flex-col gap-4">
          <div className="input-group">
            <label className="input-label">Full name</label>
            <input className="input" placeholder="Your name" value={form.name}
              onChange={e => setForm(f => ({ ...f, name: e.target.value }))} required />
          </div>
          <div className="input-group">
            <label className="input-label">Username</label>
            <input className="input" placeholder="choose_a_username" value={form.username}
              onChange={e => setForm(f => ({ ...f, username: e.target.value }))} required />
          </div>
          <div className="input-group">
            <label className="input-label">Email</label>
            <input className="input" type="email" placeholder="you@example.com" value={form.email}
              onChange={e => setForm(f => ({ ...f, email: e.target.value }))} required />
          </div>
          <div className="input-group">
            <label className="input-label">Password</label>
            <PasswordInput className="input"  placeholder="••••••••" value={form.password}
              onChange={e => setForm(f => ({ ...f, password: e.target.value }))} required />
          </div>
          <button className="btn btn-primary btn-lg w-full mt-2" type="submit" disabled={busy}>
            {loading ? <Spinner sm /> : 'Create Account'}
          </button>
        </form>

        <div className="auth-switch">
          Already have an account? <Link href="/login">Sign In</Link>
        </div>
      </div>
    </div>
  )
}
