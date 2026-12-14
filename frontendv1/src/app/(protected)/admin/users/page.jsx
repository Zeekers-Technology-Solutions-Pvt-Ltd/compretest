'use client'

import { useEffect, useState } from 'react'
import PasswordInput from '@/components/PasswordInput'
import * as XLSX from 'xlsx'
import { downloadCsvAsXlsx } from '../../../../utils/csvToXlsx'
import { api } from '../../../../api'
import { useData } from '../../../../context/DataContext'
import { usePlatformScope } from '../../../../components/PlatformScope'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Modal, Spinner } from '../../../../components/Shared'
import { appConfirm, appPrompt } from '@/components/AppDialog'
import NativeSelect from '@/components/NativeSelect'

const emptyForm = { name: '', username: '', email: '', password: '', role: 'student' }

// ── Add / Edit student modal ────────────────────────────────────────────────
function StudentModal({ student, canCreateManager, isSuperAdmin, orgs, defaultOrgId, token, toast, onClose, onSaved }) {
  const editing = !!student
  const [form, setForm] = useState(
    editing
      ? { name: student.name || '', username: student.username, email: student.email, password: '', role: student.role || 'student' }
      : { ...emptyForm, organization_id: defaultOrgId ? String(defaultOrgId) : '' }
  )
  const [saving, setSaving] = useState(false)

  const set = (field) => (e) => setForm(prev => ({ ...prev, [field]: e.target.value }))

  const submit = async (e) => {
    e.preventDefault()
    if (!form.name.trim() || !form.username.trim() || !form.email.trim()) {
      toast('Name, username, and email are required', 'error')
      return
    }
    if (!editing && !form.password.trim()) {
      toast('Password is required', 'error')
      return
    }
    if (!editing && isSuperAdmin && !form.organization_id) {
      toast('Choose which organization this account belongs to', 'error')
      return
    }
    setSaving(true)
    try {
      if (editing) {
        const payload = { name: form.name.trim(), username: form.username.trim(), email: form.email.trim() }
        if (form.password.trim()) payload.password = form.password.trim()
        await api.updateStudent(token, student.id, payload)
        toast('User updated', 'success')
      } else {
        await api.createStudent(token, {
          name: form.name.trim(),
          username: form.username.trim(),
          email: form.email.trim(),
          password: form.password.trim(),
          role: form.role,
          // Ignored by the backend for anyone but a Super Admin -- see
          // create_student in app/routers/admin.py.
          ...(isSuperAdmin ? { organization_id: Number(form.organization_id) } : {}),
        })
        toast(form.role === 'manager' ? 'Manager added' : 'Student added', 'success')
      }
      onSaved()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title={editing ? 'Edit User' : 'Add User'} onClose={onClose}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        {!editing && isSuperAdmin && (
          <div>
            <label className="input-label">Organization</label>
            <NativeSelect className="input" value={form.organization_id} onChange={set('organization_id')}>
              <option value="" disabled>Select an organization…</option>
              {orgs.map(org => <option key={org.id} value={org.id}>{org.name}</option>)}
            </NativeSelect>
            {orgs.length === 0 && (
              <p className="text-xs text-white/35 mt-1.5">No organizations yet. Onboard one from Platform → Organizations first.</p>
            )}
          </div>
        )}
        {!editing && canCreateManager && (
          <div>
            <label className="input-label">Role</label>
            <NativeSelect className="input" value={form.role} onChange={set('role')}>
              <option value="student">Student</option>
              <option value="manager">Manager</option>
            </NativeSelect>
          </div>
        )}
        <div>
          <label className="input-label">Name</label>
          <input className="input" value={form.name} onChange={set('name')} autoFocus />
        </div>
        <div>
          <label className="input-label">Username</label>
          <input className="input" value={form.username} onChange={set('username')} />
        </div>
        <div>
          <label className="input-label">Email</label>
          <input className="input" type="email" value={form.email} onChange={set('email')} />
        </div>
        <div>
          <label className="input-label">{editing ? 'New Password (leave blank to keep current)' : 'Password'}</label>
          <PasswordInput className="input" value={form.password} onChange={set('password')} placeholder={editing ? '••••••••' : ''} />
        </div>
        <div className="flex justify-end gap-2 mt-2">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? <Spinner sm /> : editing ? 'Save Changes' : (form.role === 'manager' ? 'Add Manager' : 'Add Student')}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ── CSV import result panel ─────────────────────────────────────────────────
// Mirrors the question-bank CSV import errors card in AdminQuizzes.jsx, plus
// a row per created student so the admin can hand over any password that
// couldn't be emailed (SMTP not configured, or the send failed).
function ImportResultPanel({ result, onDismiss }) {
  const { errors = [], created = [] } = result
  const needsManualPassword = created.filter(c => c.password)
  const managerCount = created.filter(c => c.role === 'manager').length
  const studentCount = created.length - managerCount

  const createdLabel = () => {
    if (!created.length) return null
    if (managerCount && studentCount) return `Imported ${studentCount} student${studentCount === 1 ? '' : 's'} and ${managerCount} manager${managerCount === 1 ? '' : 's'}`
    if (managerCount) return `Imported ${managerCount} manager${managerCount === 1 ? '' : 's'}`
    return `Imported ${studentCount} student${studentCount === 1 ? '' : 's'}`
  }

  return (
    <div className="card fade-up-1" style={{ marginBottom: '1.25rem', padding: '1rem' }}>
      <div className="flex justify-between items-center" style={{ marginBottom: '0.5rem' }}>
        <div style={{ fontWeight: 700 }}>
          {created.length > 0 ? createdLabel() : 'Import blocked'}
        </div>
        <button className="btn btn-ghost btn-sm" onClick={onDismiss}>Dismiss</button>
      </div>

      {errors.length > 0 && (
        <div style={{ marginBottom: created.length ? '0.75rem' : 0 }}>
          <div style={{ fontSize: '0.8rem', color: 'var(--text3)', marginBottom: '0.375rem' }}>
            {created.length > 0 ? 'Some rows were skipped:' : 'Fix these rows and re-upload. Nothing was created:'}
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
            {errors.map((err, i) => (
              <div key={i} style={{ fontSize: '0.85rem', color: 'var(--red)' }}>Row {err.row}: {err.error}</div>
            ))}
          </div>
        </div>
      )}

      {needsManualPassword.length > 0 && (
        <div>
          <div style={{ fontSize: '0.8rem', color: 'var(--text3)', marginBottom: '0.375rem' }}>
            Email couldn't be sent for these. Share the password manually:
          </div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Username</th><th>Email</th><th>Role</th><th>Password</th></tr></thead>
              <tbody>
                {needsManualPassword.map(c => (
                  <tr key={c.row}>
                    <td>{c.username}</td>
                    <td style={{ color: 'var(--text3)', fontSize: '0.85rem' }}>{c.email}</td>
                    <td style={{ color: 'var(--text3)', fontSize: '0.85rem', textTransform: 'capitalize' }}>{c.role || 'student'}</td>
                    <td style={{ fontFamily: 'monospace' }}>{c.password}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

export default function AdminUsers() {
  const { user: me, token } = useAuth()
  const { adminUsers } = useData()
  const toast = useToast()
  // Super Admin only -- their roster is every account on the platform;
  // this narrows it to one organization, or to the self-registered
  // (org-less) accounts. Empty string for any other role, so the cache
  // key and request are exactly what they were before.
  const { scopeControl, applyScope, scopeKey, isSuperAdmin, orgName, orgs } = usePlatformScope({ label: null })
  const scopeQuery = (() => {
    const params = applyScope(new URLSearchParams())
    return params.toString() ? `?${params}` : ''
  })()
  const [search, setSearch] = useState('')
  const [roleFilter, setRoleFilter] = useState('all')   // 'all' | 'student' | 'manager' | 'admin'
  const [modal, setModal] = useState(null)   // null | 'add' | studentObject (edit)
  const [deletingId, setDeletingId] = useState(null)
  const [importing, setImporting] = useState(false)
  const [importResult, setImportResult] = useState(null)
  const [downloadingTemplate, setDownloadingTemplate] = useState(false)

  useEffect(() => { adminUsers.load(scopeQuery) }, [scopeKey])

  const users     = adminUsers.dataFor(scopeQuery) ?? []
  const firstLoad = adminUsers.dataFor(scopeQuery) === null && adminUsers.loadingFor(scopeQuery)
  if (firstLoad) return <Loading />

  const admins   = users.filter(u => u.role === 'admin').length
  const managers  = users.filter(u => u.role === 'manager').length
  const students  = users.filter(u => u.role === 'student').length
  // An org Admin (role === 'admin') may create a Manager into their own
  // organization; a Super Admin may create one into whichever org is
  // picked in the modal -- backend enforces both (403 otherwise); see
  // POST /admin/users in app/routers/admin.py.
  const canCreateManager = me?.role === 'admin' || me?.role === 'super_admin'
  const filtered = users
    .filter(u => roleFilter === 'all' || u.role === roleFilter)
    .filter(u =>
      u.username.toLowerCase().includes(search.toLowerCase()) ||
      u.email.toLowerCase().includes(search.toLowerCase())
    )

  const closeModal = () => setModal(null)
  const onSaved = () => {
    closeModal()
    adminUsers.refresh(scopeQuery)
  }

  const deleteUser = async (u) => {
    const isManager = u.role === 'manager'
    const label = u.role === 'admin' ? 'admin' : isManager ? 'manager' : 'student'
    if (!await appConfirm(`Delete ${label} "${u.username}"? This can't be undone.`)) return
    setDeletingId(u.id)
    try {
      if (isManager) {
        await api.deleteManager(token, u.id)
      } else {
        await api.deleteStudent(token, u.id)
      }
      toast(`${isManager ? 'Manager' : 'Student'} deleted`, 'success')
      adminUsers.refresh(scopeQuery)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setDeletingId(null)
    }
  }

  // Backend only parses CSV, so a real .xlsx/.xls upload is converted to a
  // CSV blob client-side first (same SheetJS lib already used for the
  // attempts-export button) -- lets admins use either format from one input.
  const toCsvFile = async (file) => {
    const isExcel = /\.(xlsx|xls)$/i.test(file.name)
    if (!isExcel) return file
    const buf = await file.arrayBuffer()
    const wb = XLSX.read(buf, { type: 'array' })
    const sheet = wb.Sheets[wb.SheetNames[0]]
    const csv = XLSX.utils.sheet_to_csv(sheet)
    return new File([csv], file.name.replace(/\.(xlsx|xls)$/i, '.csv'), { type: 'text/csv' })
  }

  const importCsv = async (file) => {
    if (!file) return
    setImporting(true)
    setImportResult(null)
    try {
      const csvFile = await toCsvFile(file)
      const res = await api.importStudentsCsv(token, csvFile)
      setImportResult(res)
      if (res.errors?.length && res.inserted === 0) {
        toast(`Import blocked. Row ${res.errors[0].row}: ${res.errors[0].error}`, 'error')
      } else {
        toast(`Imported ${res.inserted} user${res.inserted === 1 ? '' : 's'}`, 'success')
        adminUsers.refresh(scopeQuery)
      }
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setImporting(false)
    }
  }

  const downloadTemplate = async () => {
    setDownloadingTemplate(true)
    try {
      const blob = await api.downloadStudentImportTemplate(token)
      const csvText = await blob.text()
      downloadCsvAsXlsx(csvText, 'student_import_template.xlsx', 'Students')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setDownloadingTemplate(false)
    }
  }

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <div>
          <h1 className="page-title">Users</h1>
          <p className="page-sub">All registered accounts on the platform</p>
        </div>
        <div className="flex gap-2 flex-wrap" style={{ marginTop: '0.75rem' }}>
          <button className="btn btn-ghost" onClick={downloadTemplate} disabled={downloadingTemplate}>
            {downloadingTemplate ? <Spinner sm /> : 'Download Excel Template'}
          </button>
          <label className="btn btn-ghost">
            {importing ? <Spinner sm /> : 'Import CSV / Excel'}
            <input
              type="file"
              accept=".csv,.xlsx,.xls,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel"
              style={{ display: 'none' }}
              onChange={e => { importCsv(e.target.files?.[0]); e.target.value = '' }}
            />
          </label>
          <button className="btn btn-primary" onClick={() => setModal('add')}>+ Add User</button>
        </div>
      </div>

      {importResult && <ImportResultPanel result={importResult} onDismiss={() => setImportResult(null)} />}

      <div className="stats-grid fade-up-1" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))' }}>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--blue)' }}>
          <div className="stat-label">Total Users</div>
          <div className="stat-value" style={{ color: 'var(--blue)' }}>{users.length}</div>
          <div className="stat-sub">Registered accounts</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--accent)' }}>
          <div className="stat-label">Students</div>
          <div className="stat-value" style={{ color: 'var(--accent)' }}>{students}</div>
          <div className="stat-sub">Regular users</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--purple, #a78bfa)' }}>
          <div className="stat-label">Managers</div>
          <div className="stat-value" style={{ color: 'var(--purple, #a78bfa)' }}>{managers}</div>
          <div className="stat-sub">Scoped to own students</div>
        </div>
        <div className="stat-card" style={{ borderLeft: '3px solid var(--yellow)' }}>
          <div className="stat-label">Admins</div>
          <div className="stat-value" style={{ color: 'var(--yellow)' }}>{admins}</div>
          <div className="stat-sub">Organization-wide</div>
        </div>
      </div>

      <div className="users-filters fade-up-2">
        <div className="users-filters-row">
          <input className="input users-search" placeholder="Search by username or email..."
            value={search} onChange={e => setSearch(e.target.value)} />
          {scopeControl}
        </div>
        <div className="flex gap-2 flex-wrap">
          {[
            ['all', 'All'],
            ['student', 'Students'],
            ['manager', 'Managers'],
            ['admin', 'Admins'],
          ].map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={`btn btn-sm ${roleFilter === value ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => setRoleFilter(value)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="card fade-up-3" style={{ padding: 0 }}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>#</th><th>User</th><th>Email</th><th>Role</th>{isSuperAdmin && <th>Organization</th>}<th>Joined</th><th></th></tr>
            </thead>
            <tbody>
              {filtered.length === 0
                ? <tr><td colSpan={isSuperAdmin ? 7 : 6} style={{ textAlign: 'center', padding: '2rem', color: 'var(--text3)' }}>No users found.</td></tr>
                : filtered.map((u, i) => (
                  <tr key={u.id} className="fade-up" style={{ animationDelay: `${i * 0.02}s` }}>
                    <td style={{ color: 'var(--text3)', fontFamily: 'var(--font-head)', fontWeight: 600, fontSize: '0.8rem' }}>{i + 1}</td>
                    <td>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.625rem' }}>
                        <div style={{
                          width: 32, height: 32, borderRadius: '50%',
                          background: u.is_admin ? 'rgba(251,191,36,0.15)' : 'var(--accent-dim)',
                          border: `1px solid ${u.is_admin ? 'rgba(251,191,36,0.3)' : 'rgba(110,231,183,0.2)'}`,
                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                          fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '0.75rem',
                          color: u.is_admin ? 'var(--yellow)' : 'var(--accent)', flexShrink: 0,
                        }}>{u.username.charAt(0).toUpperCase()}</div>
                        <span style={{ fontWeight: 600, color: 'var(--text)' }}>
                          {u.username}
                          {u.id === me?.id && <span style={{ marginLeft: '0.375rem', fontSize: '0.7rem', color: 'var(--accent)', opacity: 0.7 }}>(you)</span>}
                        </span>
                      </div>
                    </td>
                    <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>{u.email}</td>
                    <td>
                      {u.role === 'super_admin'
                        ? <span style={{ padding: '0.2rem 0.625rem', borderRadius: 999, fontSize: '0.72rem', fontWeight: 600, background: 'rgba(79,70,229,0.12)', color: 'var(--accent)' }}>Super Admin</span>
                        : u.role === 'admin'
                        ? <span style={{ padding: '0.2rem 0.625rem', borderRadius: 999, fontSize: '0.72rem', fontWeight: 600, background: 'rgba(251,191,36,0.1)', color: 'var(--yellow)' }}>Admin</span>
                        : u.role === 'manager'
                        ? <span style={{ padding: '0.2rem 0.625rem', borderRadius: 999, fontSize: '0.72rem', fontWeight: 600, background: 'rgba(167,139,250,0.12)', color: 'var(--purple, #a78bfa)' }}>Manager</span>
                        : <span style={{ padding: '0.2rem 0.625rem', borderRadius: 999, fontSize: '0.72rem', fontWeight: 600, background: 'var(--accent-dim)', color: 'var(--accent)' }}>Student</span>
                      }
                    </td>
                    {isSuperAdmin && (
                      <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>
                        {u.organization_id == null
                          ? <span className="badge-gray">Public</span>
                          : orgName(u.organization_id)}
                      </td>
                    )}
                    <td style={{ color: 'var(--text3)', fontSize: '0.875rem' }}>
                      {u.created_at ? new Date(u.created_at).toLocaleDateString() : '—'}
                    </td>
                    <td>
                      {(() => {
                        const isSelf = u.id === me?.id
                        const isSuper = u.role === 'super_admin'
                        const canEdit = !isSuper && (u.role !== 'admin' || me?.role === 'super_admin' || isSelf) && (u.role !== 'manager' || canCreateManager)
                        const canDelete = canEdit && !isSelf
                        if (!canEdit) return null
                        return (
                          <div className="flex gap-2 justify-end">
                            <button className="btn btn-ghost btn-sm" onClick={() => setModal(u)}>Edit</button>
                            {canDelete && (
                              <button
                                className="btn btn-danger btn-sm"
                                onClick={() => deleteUser(u)}
                                disabled={deletingId === u.id}
                              >
                                {deletingId === u.id ? <Spinner sm /> : 'Delete'}
                              </button>
                            )}
                          </div>
                        )
                      })()}
                    </td>
                  </tr>
                ))
              }
            </tbody>
          </table>
        </div>
      </div>

      {modal && (
        <StudentModal
          student={modal === 'add' ? null : modal}
          canCreateManager={canCreateManager}
          isSuperAdmin={isSuperAdmin}
          orgs={orgs}
          defaultOrgId={scopeKey !== 'all' && scopeKey !== 'public' && scopeKey !== 'n/a' ? scopeKey : ''}
          token={token}
          toast={toast}
          onClose={closeModal}
          onSaved={onSaved}
        />
      )}
    </div>
  )
}
