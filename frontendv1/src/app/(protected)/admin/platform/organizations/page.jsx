'use client'

import { useEffect, useMemo, useState } from 'react'
import PasswordInput from '@/components/PasswordInput'
import { api } from '../../../../../api'
import { useAuth } from '../../../../../context/AuthContext'
import { useToast } from '../../../../../context/ToastContext'
import { Loading, Modal, Spinner } from '../../../../../components/Shared'
import { appConfirm, appPrompt } from '@/components/AppDialog'

const emptyForm = {
  name: '', slug: '', description: '',
  admin_name: '', admin_username: '', admin_email: '', admin_password: '',
}

// Mirrors the backend's own derivation in POST /superadmin/organizations
// (see app/routers/superadmin.py) so the slug field can show what will
// actually be stored while the admin is still typing the name, instead of
// only revealing it after the org is created.
const deriveSlug = (name) => name.trim().toLowerCase().replace(/\s+/g, '-')

// ── Onboarding modal (org + its first Org Admin, one call) ──────────────────
function OnboardOrgModal({ token, toast, onClose, onCreated }) {
  const [form, setForm] = useState(emptyForm)
  const [saving, setSaving] = useState(false)

  const set = (field) => (e) => setForm(prev => ({ ...prev, [field]: e.target.value }))
  const effectiveSlug = form.slug.trim() ? deriveSlug(form.slug) : deriveSlug(form.name)

  const submit = async (e) => {
    e.preventDefault()
    if (!form.name.trim()) return toast('Organization name is required', 'error')
    if (!form.admin_name.trim() || !form.admin_username.trim() || !form.admin_email.trim()) {
      return toast("The first admin's name, username, and email are required", 'error')
    }
    if (!form.admin_password.trim()) return toast("Set a password for the organization's admin", 'error')

    setSaving(true)
    try {
      const org = await api.createOrganization(token, {
        name: form.name.trim(),
        slug: form.slug.trim() || null,
        description: form.description.trim() || null,
        admin_name: form.admin_name.trim(),
        admin_username: form.admin_username.trim(),
        admin_email: form.admin_email.trim(),
        admin_password: form.admin_password,
      })
      toast(`${org.name} onboarded`, 'success')
      onCreated()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title="Onboard Organization" onClose={onClose} size="large">
      <form onSubmit={submit} className="flex flex-col gap-5">
        <div className="question-editor-section">
          <div className="question-editor-section-title">
            <span>Organization</span>
            <small>The college or company itself</small>
          </div>
          <div className="flex flex-col gap-3">
            <div>
              <label className="input-label">Name</label>
              <input className="input" value={form.name} onChange={set('name')} placeholder="Coimbatore Institute of Technology" autoFocus />
            </div>
            <div>
              <label className="input-label">Slug (optional)</label>
              <input className="input" value={form.slug} onChange={set('slug')} placeholder={effectiveSlug || 'derived-from-name'} />
              {effectiveSlug && (
                <p className="text-xs text-white/35 mt-1.5">Will be stored as <b>{effectiveSlug}</b></p>
              )}
            </div>
            <div>
              <label className="input-label">Description (optional)</label>
              <textarea className="input" rows={2} value={form.description} onChange={set('description')} />
            </div>
          </div>
        </div>

        <div className="question-editor-section">
          <div className="question-editor-section-title">
            <span>First Organization Admin</span>
            <small>Created together with the org. They add their own managers and students afterwards</small>
          </div>
          <div className="question-editor-grid question-editor-grid-2">
            <div>
              <label className="input-label">Name</label>
              <input className="input" value={form.admin_name} onChange={set('admin_name')} />
            </div>
            <div>
              <label className="input-label">Username</label>
              <input className="input" value={form.admin_username} onChange={set('admin_username')} />
            </div>
            <div>
              <label className="input-label">Email</label>
              <input className="input" type="email" value={form.admin_email} onChange={set('admin_email')} />
            </div>
            <div>
              <label className="input-label">Password</label>
              <PasswordInput className="input" value={form.admin_password} onChange={set('admin_password')} />
            </div>
          </div>
          <p className="text-xs text-white/35 mt-2">
            Share these credentials with the organization. There is no invite email for this first account.
          </p>
        </div>

        <div className="flex justify-end gap-2">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? <Spinner sm /> : 'Create Organization'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

export default function PlatformOrganizations() {
  const { token } = useAuth()
  const toast = useToast()
  const [orgs, setOrgs] = useState(null)
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [showModal, setShowModal] = useState(false)
  const [busyId, setBusyId] = useState(null)

  const load = async () => {
    setLoading(true)
    try {
      setOrgs(await api.superAdminOrganizations(token))
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { if (token) load() }, [token])

  const filtered = useMemo(() => {
    if (!orgs) return []
    const q = search.trim().toLowerCase()
    if (!q) return orgs
    return orgs.filter(o =>
      (o.name || '').toLowerCase().includes(q) || (o.slug || '').toLowerCase().includes(q)
    )
  }, [orgs, search])

  const totals = useMemo(() => {
    const list = orgs || []
    return {
      orgs: list.length,
      suspended: list.filter(o => o.status === 'suspended').length,
      students: list.reduce((sum, o) => sum + (o.student_count || 0), 0),
      staff: list.reduce((sum, o) => sum + (o.admin_count || 0), 0),
    }
  }, [orgs])

  const toggleStatus = async (org) => {
    const suspending = org.status !== 'suspended'
    if (suspending && !await appConfirm(
      `Suspend ${org.name}? Every admin, manager, and student in it is blocked from logging in. ` +
      `and signed out on their next request. Until you reactivate it. No data is deleted.`
    )) return

    setBusyId(org.id)
    try {
      const updated = await api.setOrganizationStatus(token, org.id, suspending ? 'suspended' : 'active')
      // Keep the roster counts from the list response -- the status
      // endpoint returns a plain OrganizationOut without them.
      setOrgs(prev => prev.map(o => o.id === org.id ? { ...o, ...updated } : o))
      toast(suspending ? `${org.name} suspended` : `${org.name} reactivated`, 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  if (loading && !orgs) return <Loading />

  return (
    <>
      <div className="fade-up flex flex-wrap items-center justify-between gap-3" style={{ marginBottom: '1.25rem' }}>
        <input
          className="input"
          placeholder="Search by name or slug..."
          value={search}
          onChange={e => setSearch(e.target.value)}
          style={{ maxWidth: 400 }}
        />
        <button className="btn btn-primary" onClick={() => setShowModal(true)}>+ Onboard Organization</button>
      </div>

      <div className="stats-grid fade-up-1" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', marginBottom: '2rem' }}>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--blue)' }}>
          <div className="stat-label">Organizations</div>
          <div className="stat-value" style={{ color: 'var(--blue)' }}>{totals.orgs}</div>
          <div className="stat-sub">On the platform</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--accent)' }}>
          <div className="stat-label">Students</div>
          <div className="stat-value" style={{ color: 'var(--accent)' }}>{totals.students}</div>
          <div className="stat-sub">Across every org</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--yellow)' }}>
          <div className="stat-label">Admins & Managers</div>
          <div className="stat-value" style={{ color: 'var(--yellow)' }}>{totals.staff}</div>
          <div className="stat-sub">Staff accounts</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--red)' }}>
          <div className="stat-label">Suspended</div>
          <div className="stat-value" style={{ color: 'var(--red)' }}>{totals.suspended}</div>
          <div className="stat-sub">Blocked from logging in</div>
        </div>
      </div>

      <div className="card fade-up-2" style={{ padding: 0 }}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>#</th><th>Organization</th><th>Slug</th><th>Students</th><th>Staff</th><th>Status</th><th>Created</th><th></th></tr>
            </thead>
            <tbody>
              {filtered.length === 0
                ? <tr><td colSpan={8} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text3)' }}>No organizations yet.</td></tr>
                : filtered.map((org, i) => {
                  const suspended = org.status === 'suspended'
                  return (
                    <tr key={org.id} className="fade-up" style={{ animationDelay: `${i * 0.02}s` }}>
                      <td style={{ color: 'var(--text3)', fontFamily: 'var(--font-head)', fontWeight: 600, fontSize: '0.8rem' }}>{i + 1}</td>
                      <td>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem' }}>
                          <div style={{
                            width: 32, height: 32, borderRadius: 10, flexShrink: 0,
                            background: '#ffffff', border: '1px solid rgba(15,23,42,0.12)',
                            display: 'flex', alignItems: 'center', justifyContent: 'center',
                            overflow: 'hidden', padding: org.logo_url ? 4 : 0,
                          }}>
                            {org.logo_url
                              ? <img src={org.logo_url} alt="" style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
                              : <span style={{ fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '0.75rem', color: 'rgba(15,23,42,0.45)' }}>
                                  {(org.name || '?').charAt(0).toUpperCase()}
                                </span>}
                          </div>
                          <div style={{ minWidth: 0 }}>
                            <div style={{ fontWeight: 600, color: 'var(--text)' }}>{org.name}</div>
                            {org.description && (
                              <div style={{ fontSize: '0.78rem', color: 'var(--text3)', maxWidth: 320, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                                {org.description}
                              </div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td><span className="tag">{org.slug || '—'}</span></td>
                      <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>{org.student_count ?? 0}</td>
                      <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>{org.admin_count ?? 0}</td>
                      <td>
                        <span className={suspended ? 'badge-hard' : 'badge-easy'}>
                          {suspended ? 'Suspended' : 'Active'}
                        </span>
                      </td>
                      <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>
                        {org.created_at ? new Date(org.created_at).toLocaleDateString() : '—'}
                      </td>
                      <td>
                        <div className="flex gap-2 justify-end">
                          <button
                            className={`btn btn-sm ${suspended ? 'btn-ghost' : 'btn-danger'}`}
                            onClick={() => toggleStatus(org)}
                            disabled={busyId === org.id}
                          >
                            {busyId === org.id ? <Spinner sm /> : suspended ? 'Reactivate' : 'Suspend'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })
              }
            </tbody>
          </table>
        </div>
      </div>

      {showModal && (
        <OnboardOrgModal
          token={token}
          toast={toast}
          onClose={() => setShowModal(false)}
          onCreated={() => { setShowModal(false); load() }}
        />
      )}
    </>
  )
}
