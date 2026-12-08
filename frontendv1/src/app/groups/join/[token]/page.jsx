'use client'

import { useEffect, useState } from 'react'
import PasswordInput from '@/components/PasswordInput'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Spinner } from '../../../../components/Shared'
import EmojiIcon from '@/components/EmojiIcon'

// Standalone route (no AppShell) — same pattern as PublicTakeQuiz.jsx —
// since this page has to work for someone with no account and no logged-in
// chrome (sidebar/nav) to show them. A signed-in visitor sees a lighter
// "Join Group" version of the same card; an anonymous visitor sees invite
// details plus an inline "create account & join" form. See
// app/routers/public.py's "Group invite" section for the no-login
// endpoints this drives, and app/routers/user.py for the authenticated
// ones still used when `user` is present.
export default function GroupInvite() {
  const { user, token, setSession } = useAuth()
  const { token: inviteToken } = useParams()
  const router = useRouter()
  const toast = useToast()

  const [invite, setInvite] = useState(null)
  const [loading, setLoading] = useState(true)
  const [joining, setJoining] = useState(false)

  const [form, setForm] = useState({ name: '', username: '', email: '', password: '' })
  const [registering, setRegistering] = useState(false)
  const [formError, setFormError] = useState('')

  useEffect(() => {
    const fetchInvite = user
      ? api.groupInvite(token, inviteToken)
      : api.publicGroupInvite(inviteToken)
    fetchInvite.then(setInvite).catch(e => toast(e.message, 'error')).finally(() => setLoading(false))
  }, [user, token, inviteToken])

  const join = async () => {
    setJoining(true)
    try {
      await api.joinGroupInvite(token, inviteToken)
      toast('Joined group', 'success')
      router.push('/groups')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setJoining(false)
    }
  }

  const registerAndJoin = async (e) => {
    e.preventDefault()
    setFormError('')
    setRegistering(true)
    try {
      const data = await api.publicRegisterAndJoinGroup(inviteToken, form)
      setSession(data)
      toast(`Welcome, ${data.user.name}! You've joined ${invite.group_name}.`, 'success')
      router.push('/dashboard')
    } catch (e) {
      setFormError(e.message)
    } finally {
      setRegistering(false)
    }
  }

  if (loading) return <Loading />

  if (!invite) {
    return (
      <div className="page-wrap">
        <div className="glass-panel p-10 text-center">
          <h1 className="font-head text-xl font-bold mb-2">Invite not found</h1>
          <p className="text-sm text-white/40 mb-4">This link may be disabled, expired, or already used up.</p>
          <button className="btn btn-ghost mt-4" onClick={() => router.push('/')}>Go back</button>
        </div>
      </div>
    )
  }

  return (
    <div className="page-wrap max-w-[720px]">
      <div className="glass-panel p-8 text-center">
        <div className="text-4xl mb-4"><EmojiIcon value="👥" /></div>
        <h1 className="font-head text-2xl font-bold mb-2">{invite.group_name}</h1>
        <p className="text-white/45 mb-4">{invite.description || 'No description'}</p>
        <div className="text-sm text-white/40 mb-8">
          Shared by {invite.owner_name || 'your teacher'} · {invite.member_count} current member{invite.member_count === 1 ? '' : 's'}
        </div>

        {user ? (
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <button className="btn btn-primary" onClick={join} disabled={joining}>
              {joining ? <Spinner sm /> : 'Join Group'}
            </button>
            <button className="btn btn-ghost" onClick={() => router.push('/dashboard')}>Cancel</button>
          </div>
        ) : (
          <div className="max-w-sm mx-auto text-left">
            <div className="text-sm font-semibold text-white/70 mb-4 text-center">
              Create an account to join this group
            </div>

            {formError && <div className="auth-error mb-3">{formError}</div>}

            <form onSubmit={registerAndJoin} className="flex flex-col gap-4">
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
              <button className="btn btn-primary btn-lg w-full mt-2" type="submit" disabled={registering}>
                {registering ? <Spinner sm /> : 'Create Account & Join'}
              </button>
            </form>

            <div className="auth-switch text-center mt-4">
              Already have an account?{' '}
              <Link href={`/login?next=${encodeURIComponent(`/groups/join/${inviteToken}`)}`}>Log in</Link>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
