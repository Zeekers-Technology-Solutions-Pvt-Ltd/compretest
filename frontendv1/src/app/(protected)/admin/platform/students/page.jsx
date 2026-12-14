'use client'

import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../../../api'
import { useAuth } from '../../../../../context/AuthContext'
import { useToast } from '../../../../../context/ToastContext'
import { Loading, Spinner } from '../../../../../components/Shared'
import { appConfirm, appPrompt } from '@/components/AppDialog'

// Self-registered students only -- role === 'student' AND no
// organization_id (see GET /superadmin/students in
// app/routers/superadmin.py). Students an org created through Student
// Management belong to that org's own admin/manager and are deliberately
// not listed or touchable here.
export default function PlatformPublicStudents() {
  const { token } = useAuth()
  const toast = useToast()
  const [students, setStudents] = useState(null)
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all') // all | active | deactivated
  const [busyId, setBusyId] = useState(null)

  const load = async () => {
    setLoading(true)
    try {
      setStudents(await api.superAdminPublicStudents(token))
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { if (token) load() }, [token])

  const filtered = useMemo(() => {
    let list = students || []
    if (statusFilter === 'active') list = list.filter(s => s.is_active)
    if (statusFilter === 'deactivated') list = list.filter(s => !s.is_active)
    const q = search.trim().toLowerCase()
    if (q) {
      list = list.filter(s =>
        (s.name || '').toLowerCase().includes(q) ||
        (s.username || '').toLowerCase().includes(q) ||
        (s.email || '').toLowerCase().includes(q)
      )
    }
    return list
  }, [students, search, statusFilter])

  const activeCount = (students || []).filter(s => s.is_active).length

  const toggleActive = async (student) => {
    const deactivating = student.is_active
    if (deactivating && !await appConfirm(
      `Deactivate ${student.username}? They're signed out on their next request and can't log back in until reactivated. ` +
      `Their attempts and results are kept.`
    )) return

    setBusyId(student.id)
    try {
      const updated = await api.setPublicStudentActive(token, student.id, !deactivating)
      setStudents(prev => prev.map(s => s.id === student.id ? updated : s))
      toast(deactivating ? `${student.username} deactivated` : `${student.username} reactivated`, 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  if (loading && !students) return <Loading />

  return (
    <>
      <div className="fade-up flex flex-wrap items-center gap-3" style={{ marginBottom: '1.25rem' }}>
        <input
          className="input"
          placeholder="Search by name, username, or email..."
          value={search}
          onChange={e => setSearch(e.target.value)}
          style={{ maxWidth: 400 }}
        />
        <div className="flex gap-2">
          {[
            ['all', 'All'],
            ['active', 'Active'],
            ['deactivated', 'Deactivated'],
          ].map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={`btn btn-sm ${statusFilter === value ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => setStatusFilter(value)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="stats-grid fade-up-1" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', marginBottom: '2rem' }}>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--blue)' }}>
          <div className="stat-label">Public Accounts</div>
          <div className="stat-value" style={{ color: 'var(--blue)' }}>{(students || []).length}</div>
          <div className="stat-sub">Self-registered, no organization</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--accent)' }}>
          <div className="stat-label">Active</div>
          <div className="stat-value" style={{ color: 'var(--accent)' }}>{activeCount}</div>
          <div className="stat-sub">Can log in</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--red)' }}>
          <div className="stat-label">Deactivated</div>
          <div className="stat-value" style={{ color: 'var(--red)' }}>{(students || []).length - activeCount}</div>
          <div className="stat-sub">Blocked, data kept</div>
        </div>
      </div>

      <div className="card fade-up-2" style={{ padding: 0 }}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>#</th><th>Student</th><th>Email</th><th>Status</th><th>Registered</th><th></th></tr>
            </thead>
            <tbody>
              {filtered.length === 0
                ? <tr><td colSpan={6} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text3)' }}>No self-registered students found.</td></tr>
                : filtered.map((s, i) => (
                  <tr key={s.id} className="fade-up" style={{ animationDelay: `${i * 0.02}s`, opacity: s.is_active ? 1 : 0.65 }}>
                    <td style={{ color: 'var(--text3)', fontFamily: 'var(--font-head)', fontWeight: 600, fontSize: '0.8rem' }}>{i + 1}</td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem' }}>
                        <div style={{
                          width: 32, height: 32, borderRadius: '50%', flexShrink: 0, overflow: 'hidden',
                          background: 'var(--accent-dim)', border: '1px solid rgba(110,231,183,0.2)',
                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                          fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '0.75rem', color: 'var(--accent)',
                        }}>
                          {s.profile_url
                            ? <img src={s.profile_url} alt="" style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                            : (s.username || '?').charAt(0).toUpperCase()}
                        </div>
                        <div style={{ minWidth: 0 }}>
                          <div style={{ fontWeight: 600, color: 'var(--text)' }}>{s.username}</div>
                          {s.name && <div style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>{s.name}</div>}
                        </div>
                      </div>
                    </td>
                    <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>{s.email}</td>
                    <td>
                      <span className={s.is_active ? 'badge-easy' : 'badge-hard'}>
                        {s.is_active ? 'Active' : 'Deactivated'}
                      </span>
                    </td>
                    <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>
                      {s.created_at ? new Date(s.created_at).toLocaleDateString() : '—'}
                    </td>
                    <td>
                      <div className="flex gap-2 justify-end">
                        <button
                          className={`btn btn-sm ${s.is_active ? 'btn-danger' : 'btn-ghost'}`}
                          onClick={() => toggleActive(s)}
                          disabled={busyId === s.id}
                        >
                          {busyId === s.id ? <Spinner sm /> : s.is_active ? 'Deactivate' : 'Reactivate'}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              }
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
