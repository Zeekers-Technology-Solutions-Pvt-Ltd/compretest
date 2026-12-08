'use client'

import { useEffect, useRef, useState } from 'react'
import PasswordInput from '@/components/PasswordInput'
import { useRouter } from 'next/navigation'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useData } from '../../../../context/DataContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Spinner } from '../../../../components/Shared'
import RichTextEditor from '../../../../components/RichTextEditor'
import TourButton from '../../../../components/tutorial/TourButton'
import { organizationTutorialSteps } from '../../../../components/tutorial/organizationTutorialSteps'
import EmojiIcon from '@/components/EmojiIcon'

// ── Org profile card ────────────────────────────────────────────────────────
function OrgProfileCard({ org, token, toast, onSaved, onLogoChanged }) {
  const [form, setForm] = useState({ name: org.name || '', description: org.description || '' })
  const [saving, setSaving] = useState(false)
  const [uploadingLogo, setUploadingLogo] = useState(false)
  const dirty = form.name !== (org.name || '') || form.description !== (org.description || '')

  const set = (field) => (e) => setForm(prev => ({ ...prev, [field]: e.target.value }))

  const submit = async (e) => {
    e.preventDefault()
    if (!form.name.trim()) return toast('Organization name is required', 'error')
    setSaving(true)
    try {
      await api.updateOrganization(token, { name: form.name.trim(), description: form.description.trim() || null })
      toast('Organization updated', 'success')
      onSaved()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const pickLogo = (e) => {
    const file = e.target.files?.[0]
    e.target.value = '' // allow re-selecting the same file next time
    if (file) uploadLogo(file)
  }

  const uploadLogo = async (file) => {
    setUploadingLogo(true)
    try {
      const updated = await api.uploadOrganizationLogo(token, file)
      toast('Logo updated', 'success')
      onLogoChanged(updated.logo_url)
      onSaved()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setUploadingLogo(false)
    }
  }

  const removeLogo = async () => {
    setUploadingLogo(true)
    try {
      await api.removeOrganizationLogo(token)
      toast('Logo removed', 'success')
      onLogoChanged(null)
      onSaved()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setUploadingLogo(false)
    }
  }

  return (
    <form onSubmit={submit} className="card fade-up flex flex-col gap-5 w-full">
      <div>
        <h2 className="font-head font-bold text-lg">Organization Profile</h2>
        <p className="text-sm text-white/45 mt-1">Visible to every manager and student in your organization.</p>
      </div>

      <div>
        <label className="input-label">Logo</label>
        <div className="flex items-center gap-4">
          <div
            style={{
              width: 64, height: 64, borderRadius: '16px', overflow: 'hidden', flexShrink: 0,
              // Solid, theme-independent background — a logo (usually made
              // for a light backdrop) needs to stay legible on every theme,
              // not just fade into whatever near-transparent tint the
              // surrounding page happens to be using.
              background: '#ffffff', border: '1px solid rgba(15,23,42,0.12)',
              boxShadow: '0 6px 16px rgba(0,0,0,0.18)',
              display: 'flex', alignItems: 'center', justifyContent: 'center', padding: org.logo_url ? 7 : 0,
            }}
          >
            {org.logo_url ? (
              <img src={org.logo_url} alt="Organization logo" style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
            ) : (
              <span className="font-head font-bold" style={{ color: 'rgba(15,23,42,0.35)' }}>{(org.name || '?').charAt(0).toUpperCase()}</span>
            )}
          </div>
          <div className="flex gap-2">
            <label className="btn btn-ghost btn-sm" style={{ cursor: uploadingLogo ? 'not-allowed' : 'pointer' }}>
              {uploadingLogo ? <Spinner sm /> : (org.logo_url ? 'Replace' : 'Upload logo')}
              <input type="file" accept="image/jpeg,image/png,image/webp,image/gif" onChange={pickLogo} disabled={uploadingLogo} style={{ display: 'none' }} />
            </label>
            {org.logo_url && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={removeLogo} disabled={uploadingLogo}>
                Remove
              </button>
            )}
          </div>
        </div>
        <p className="text-xs text-white/35 mt-1.5">JPEG, PNG, WEBP or GIF, up to 5MB. Shown in the sidebar for everyone in your organization.</p>
      </div>

      <div>
        <label className="input-label">Name</label>
        <input className="input" value={form.name} onChange={set('name')} placeholder="Organization name" />
      </div>
      <div>
        <label className="input-label">Description</label>
        <textarea className="input" rows={3} value={form.description} onChange={set('description')} placeholder="Optional description" />
      </div>
      <div className="flex justify-end">
        <button type="submit" className="btn btn-primary" disabled={saving || !dirty}>
          {saving ? <Spinner sm /> : 'Save Changes'}
        </button>
      </div>
    </form>
  )
}

// ── Email settings card ───────────────────────────────────────────────────────
const emptyEmailForm = {
  smtp_host: '', smtp_port: '', smtp_username: '', smtp_password: '',
  smtp_from_email: '', smtp_from_name: '', smtp_use_tls: true, smtp_use_ssl: false,
}

function MailIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" className="w-4 h-4">
      <rect x="3" y="5" width="18" height="14" rx="2.5" stroke="currentColor" strokeWidth="1.8" />
      <path d="m4 7 8 6 8-6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function LockIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" className="w-4 h-4">
      <rect x="5" y="11" width="14" height="9" rx="2" stroke="currentColor" strokeWidth="1.8" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  )
}

function SendTestIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" className="w-4 h-4">
      <path d="M22 2 11 13" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M22 2 15 22l-4-9-9-4Z" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function OrgEmailSettingsCard({ token, toast }) {
  const [settings, setSettings] = useState(null)
  const [form, setForm] = useState(emptyEmailForm)
  const [initialForm, setInitialForm] = useState(emptyEmailForm)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [testEmail, setTestEmail] = useState('')
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState(null) // 'ok' | 'fail' | null

  const load = async () => {
    setLoading(true)
    try {
      const data = await api.getOrgEmailSettings(token)
      setSettings(data)
      const loaded = {
        smtp_host: data.smtp_host || '',
        smtp_port: data.smtp_port || '',
        smtp_username: data.smtp_username || '',
        smtp_password: '', // never returned by the server -- see OrganizationEmailSettingsOut
        smtp_from_email: data.smtp_from_email || '',
        smtp_from_name: data.smtp_from_name || '',
        smtp_use_tls: data.smtp_use_tls,
        smtp_use_ssl: data.smtp_use_ssl,
      }
      setForm(loaded)
      setInitialForm(loaded)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const set = (field) => (e) => {
    const value = e.target.type === 'checkbox' ? e.target.checked : e.target.value
    setForm(prev => ({ ...prev, [field]: value }))
  }

  const toggle = (field) => () => setForm(prev => ({ ...prev, [field]: !prev[field] }))

  // A blank password field is the untouched/masked state, not "nothing
  // changed" -- so it counts toward dirty the moment the admin types into
  // it, same as every other field.
  const dirty = Object.keys(initialForm).some(k => k !== 'smtp_password' && form[k] !== initialForm[k]) || !!form.smtp_password

  const isCustom = !!(settings && (settings.smtp_host || settings.password_set))

  const submit = async (e) => {
    e.preventDefault()
    setSaving(true)
    try {
      // Only smtp_password is sent as '' to explicitly clear it -- an
      // untouched password field (left blank because it's masked, not
      // because the admin wants to remove it) must NOT get sent, or every
      // save would silently wipe the stored password. So it's only
      // included when the admin actually typed something into it.
      const payload = {
        smtp_host: form.smtp_host.trim() || null,
        smtp_port: form.smtp_port ? parseInt(form.smtp_port, 10) : null,
        smtp_username: form.smtp_username.trim() || null,
        smtp_from_email: form.smtp_from_email.trim() || null,
        smtp_from_name: form.smtp_from_name.trim() || null,
        smtp_use_tls: form.smtp_use_tls,
        smtp_use_ssl: form.smtp_use_ssl,
      }
      if (form.smtp_password) payload.smtp_password = form.smtp_password
      const updated = await api.updateOrgEmailSettings(token, payload)
      toast('Email settings saved', 'success')
      setSettings(updated)
      const saved = { ...form, smtp_password: '' }
      setForm(saved)
      setInitialForm(saved)
      setTestResult(null)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const clearPassword = async () => {
    if (!window.confirm("Clear the stored app password? Email will fall back to the platform's default sender until you set a new one.")) return
    setSaving(true)
    try {
      const updated = await api.updateOrgEmailSettings(token, { smtp_password: '' })
      toast('Password cleared', 'success')
      setSettings(updated)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const sendTest = async (e) => {
    e.preventDefault()
    if (!testEmail.trim()) return toast('Enter an email address to send the test to', 'error')
    setTesting(true)
    setTestResult(null)
    try {
      await api.testOrgEmailSettings(token, testEmail.trim())
      toast('Test email sent — check the inbox', 'success')
      setTestResult('ok')
    } catch (err) {
      toast(err.message, 'error')
      setTestResult('fail')
    } finally {
      setTesting(false)
    }
  }

  if (loading) return <div className="card fade-up w-full max-w-[640px]"><Loading /></div>

  return (
    <div className="card fade-up flex flex-col gap-6 w-full max-w-[640px]">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="font-head font-bold text-lg">Email Settings</h2>
          <p className="text-sm text-white/45 mt-1">
            Send quiz-available notices, results, and account emails from your own mailbox
            instead of the platform default.
          </p>
        </div>
        <span className={isCustom ? 'badge-blue shrink-0' : 'badge-gray shrink-0'}>
          {isCustom ? 'Custom mailbox' : 'Platform default'}
        </span>
      </div>

      <form onSubmit={submit} className="flex flex-col gap-5">
        <div className="question-editor-section">
          <div className="question-editor-section-title">
            <span className="inline-flex items-center gap-1.5"><MailIcon /> Server</span>
            <small>Your provider's outgoing mail server</small>
          </div>
          <div className="question-editor-grid question-editor-grid-2">
            <div>
              <label className="input-label">SMTP Host</label>
              <input className="input" value={form.smtp_host} onChange={set('smtp_host')} placeholder="smtp.gmail.com" />
            </div>
            <div>
              <label className="input-label">SMTP Port</label>
              <input className="input" type="number" value={form.smtp_port} onChange={set('smtp_port')} placeholder="587" />
            </div>
          </div>
        </div>

        <div className="question-editor-section">
          <div className="question-editor-section-title">
            <span className="inline-flex items-center gap-1.5"><LockIcon /> Authentication</span>
            <small>Login credentials for that mailbox — the password is encrypted at rest and never shown again</small>
          </div>
          <div className="question-editor-grid question-editor-grid-2">
            <div>
              <label className="input-label">Username</label>
              <input className="input" value={form.smtp_username} onChange={set('smtp_username')} placeholder="you@yourcollege.edu" />
            </div>
            <div>
              <label className="input-label">App Password</label>
              <PasswordInput
                className="input"
                value={form.smtp_password}
                onChange={set('smtp_password')}
                placeholder={settings?.password_set ? '•••••••• set — leave blank to keep' : 'App password'}
              />
            </div>
          </div>
          {settings?.password_set && (
            <button type="button" className="btn btn-ghost btn-sm self-start" onClick={clearPassword} disabled={saving}>
              Clear stored password
            </button>
          )}
        </div>

        <div className="question-editor-section">
          <div className="question-editor-section-title">
            <span>Sender identity</span>
            <small>What students see in their inbox</small>
          </div>
          <div className="question-editor-grid question-editor-grid-2">
            <div>
              <label className="input-label">From Name</label>
              <input className="input" value={form.smtp_from_name} onChange={set('smtp_from_name')} placeholder="Your College" />
            </div>
            <div>
              <label className="input-label">From Email</label>
              <input className="input" type="email" value={form.smtp_from_email} onChange={set('smtp_from_email')} placeholder="noreply@yourcollege.edu" />
            </div>
          </div>
        </div>

        <div className="question-editor-section">
          <div className="question-editor-section-title">
            <span>Connection security</span>
            <small>Most providers (incl. Gmail on port 587) want TLS</small>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={toggle('smtp_use_tls')}
              className={form.smtp_use_tls ? 'question-type-chip' : 'tag'}
              style={{ cursor: 'pointer' }}
            >
              TLS (STARTTLS) {form.smtp_use_tls ? '✓' : ''}
            </button>
            <button
              type="button"
              onClick={toggle('smtp_use_ssl')}
              className={form.smtp_use_ssl ? 'question-type-chip' : 'tag'}
              style={{ cursor: 'pointer' }}
            >
              SSL {form.smtp_use_ssl ? '✓' : ''}
            </button>
          </div>
        </div>

        <div className="flex justify-end">
          <button type="submit" className="btn btn-primary" disabled={saving || !dirty}>
            {saving ? <Spinner sm /> : 'Save Email Settings'}
          </button>
        </div>
      </form>

      <div className="question-editor-section">
        <div className="question-editor-section-title">
          <span className="inline-flex items-center gap-1.5"><SendTestIcon /> Send a test email</span>
          <small>Confirm these credentials actually work before relying on them</small>
        </div>
        <div className="flex gap-2 flex-wrap items-center">
          <input
            className="input flex-1 min-w-[220px]"
            type="email"
            value={testEmail}
            onChange={(e) => { setTestEmail(e.target.value); setTestResult(null) }}
            placeholder="you@example.com"
          />
          <button type="button" className="btn btn-ghost" onClick={sendTest} disabled={testing}>
            {testing ? <Spinner sm /> : 'Send Test'}
          </button>
          {testResult === 'ok' && <span className="badge-easy">Delivered</span>}
          {testResult === 'fail' && <span className="badge-hard">Failed</span>}
        </div>
      </div>
    </div>
  )
}

// ── Email templates card ──────────────────────────────────────────────────
// One glyph per exam-lifecycle stage, so the three rows read at a glance
// instead of all sharing one generic document icon.
function InviteIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" className="w-4 h-4">
      <path d="M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1Z" stroke="currentColor" strokeWidth="1.8" />
      <path d="m4 6.5 8 6 8-6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function AckIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" className="w-4 h-4">
      <circle cx="12" cy="12" r="8.5" stroke="currentColor" strokeWidth="1.8" />
      <path d="m8.5 12.5 2.4 2.4 4.6-5.3" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function ResultIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" className="w-4 h-4">
      <path d="M8 4h8v4a4 4 0 0 1-8 0V4Z" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
      <path d="M8 5H5.5a1 1 0 0 0-1 1.2c.35 1.7 1.4 3.15 3.5 3.6M16 5h2.5a1 1 0 0 1 1 1.2c-.35 1.7-1.4 3.15-3.5 3.6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      <path d="M12 12.5v3.5M9.5 19.5h5M10.5 16v1.8M13.5 16v1.8" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  )
}

const TEMPLATE_ICONS = {
  quiz_invite: InviteIcon,
  submission_ack: AckIcon,
  result: ResultIcon,
}

function ChevronIcon({ open }) {
  return (
    <svg viewBox="0 0 20 20" aria-hidden="true" className={`h-4 w-4 shrink-0 transition-transform duration-200 ${open ? 'rotate-180' : ''}`} fill="none">
      <path d="m5 7.5 5 5 5-5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

// `{student_name}` -> "Student name" -- keeps the chip label readable for a
// non-technical admin while the raw `{var}` form (shown as the chip's
// tooltip, and what actually gets dropped/typed into the email) is what the
// backend's email_templates.py renderer looks for verbatim.
function placeholderLabel(v) {
  const words = v.replace(/_/g, ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

// Places the caret at the end of `el`'s content if the current selection
// isn't already inside it -- clicking a placeholder chip (as opposed to
// dragging it to a specific spot) has no natural drop point, so this makes
// "click to insert" land somewhere sane (the end of what's already there)
// instead of silently doing nothing.
function focusEditableAtEnd(el) {
  el.focus()
  const sel = window.getSelection()
  if (sel && sel.rangeCount > 0 && el.contains(sel.getRangeAt(0).commonAncestorContainer)) return
  const range = document.createRange()
  range.selectNodeContents(el)
  range.collapse(false)
  sel.removeAllRanges()
  sel.addRange(range)
}

// One editor per TEMPLATE_DEFS key (see app/services/email_templates.py) --
// kept collapsed by default since the list has three of these and most
// admins will only ever touch one or two.
function EmailTemplateEditor({ token, toast, tpl, onSaved }) {
  const [open, setOpen] = useState(false)
  const [enabled, setEnabled] = useState(tpl.enabled)
  const [subject, setSubject] = useState(tpl.subject || '')
  const [bodyHtml, setBodyHtml] = useState(tpl.body_html || '')
  const rteContainerRef = useRef(null)
  const [saving, setSaving] = useState(false)
  const [testEmail, setTestEmail] = useState('')
  const [testing, setTesting] = useState(false)
  const [testResult, setTestResult] = useState(null) // 'ok' | 'fail' | null

  const dirty = enabled !== tpl.enabled || subject !== (tpl.subject || '') || bodyHtml !== (tpl.body_html || '')

  const save = async () => {
    setSaving(true)
    try {
      // Only send subject/body_html when they actually changed from what's
      // stored -- an untouched field stays omitted (leaves the current
      // saved value alone), while a field the admin deliberately cleared
      // back to blank is sent as '' so the backend falls back to the
      // built-in default for just that field (see EmailTemplateUpdate in
      // app/schemas/email_template.py).
      const payload = { enabled }
      if (subject !== (tpl.subject || '')) payload.subject = subject
      if (bodyHtml !== (tpl.body_html || '')) payload.body_html = bodyHtml
      const updated = await api.updateEmailTemplate(token, tpl.template_key, payload)
      toast(`${tpl.label} saved`, 'success')
      onSaved(updated)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const resetToDefault = () => {
    setSubject('')
    setBodyHtml('')
  }

  // Drives both the drag-and-drop chips (native browser drop handling
  // already inserts plain text at the drop point in a contentEditable --
  // no extra code needed for that path) and the click-to-insert fallback
  // for anyone who'd rather not drag.
  const insertPlaceholder = (text) => {
    const editable = rteContainerRef.current?.querySelector('.rich-text-body')
    if (!editable) return
    focusEditableAtEnd(editable)
    document.execCommand('insertText', false, text)
    // RichTextEditor's own onInput={emit} handler fires from the input
    // event execCommand triggers, so bodyHtml stays in sync automatically
    // -- no manual setBodyHtml call needed here.
  }

  const sendTest = async () => {
    if (!testEmail.trim()) return toast('Enter an email address to send the test to', 'error')
    setTesting(true)
    setTestResult(null)
    try {
      // Sends whatever is currently SAVED (not these unsaved edits) --
      // save first if you want the test to reflect in-progress changes.
      await api.testEmailTemplate(token, tpl.template_key, testEmail.trim())
      toast('Test email sent — check the inbox', 'success')
      setTestResult('ok')
    } catch (err) {
      toast(err.message, 'error')
      setTestResult('fail')
    } finally {
      setTesting(false)
    }
  }

  const Icon = TEMPLATE_ICONS[tpl.template_key] || InviteIcon

  return (
    <div className="question-editor-section">
      <button
        type="button"
        onClick={() => setOpen(o => !o)}
        className="flex items-center justify-between w-full text-left gap-3"
        style={{ cursor: 'pointer' }}
      >
        <div className="flex items-center gap-3 min-w-0">
          <div
            className="w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
            style={{ background: 'var(--accent-dim)', color: 'var(--accent)' }}
          >
            <Icon />
          </div>
          <div className="question-editor-section-title" style={{ marginBottom: 0 }}>
            <span>{tpl.label}</span>
            <small>{tpl.description}</small>
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <span className={tpl.is_customized ? 'badge-blue' : 'badge-gray'}>
            {tpl.is_customized ? 'Customized' : 'Default'}
          </span>
          <ChevronIcon open={open} />
        </div>
      </button>

      {open && (
        <div className="flex flex-col gap-3 mt-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setEnabled(e => !e)}
              className={enabled ? 'question-type-chip' : 'tag'}
              style={{ cursor: 'pointer' }}
            >
              {enabled ? 'Enabled ✓' : 'Disabled (using default)'}
            </button>
            <span className="text-xs text-white/35">
              {enabled ? 'Your subject/body below apply' : 'Saved subject/body kept but not used'}
            </span>
          </div>

          <div>
            <label className="input-label">Subject</label>
            <input
              className="input"
              value={subject}
              onChange={e => setSubject(e.target.value)}
              placeholder={tpl.default_subject}
            />
          </div>

          <div>
            <label className="input-label">Email body</label>

            {tpl.variables.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mb-1.5">
                {tpl.variables.map(v => (
                  <button
                    key={v}
                    type="button"
                    draggable
                    onDragStart={e => { e.dataTransfer.setData('text/plain', `{${v}}`); e.dataTransfer.effectAllowed = 'copy' }}
                    // mousedown (not click/onClick) so the editor's current
                    // selection/focus survives -- a click fires blur first,
                    // same reasoning as RichTextEditor's own toolbar buttons.
                    onMouseDown={e => { e.preventDefault(); insertPlaceholder(`{${v}}`) }}
                    className="tag"
                    style={{ cursor: 'grab' }}
                    title={`Drag into the email below, or click to insert at your cursor — {${v}}`}
                  >
                    {placeholderLabel(v)}
                  </button>
                ))}
              </div>
            )}
            <p className="text-xs text-white/35 mb-2">
              Drag a placeholder into the email, or click one to drop it in at your cursor — it's swapped for the real value when the email is sent.
            </p>

            <div ref={rteContainerRef}>
              <RichTextEditor
                value={bodyHtml}
                onChange={setBodyHtml}
                placeholder="Write the email… e.g. “Hi {student_name}, your quiz {quiz_title} is now open.”"
              />
            </div>
          </div>

          <div className="flex justify-between items-center flex-wrap gap-2">
            <button type="button" className="btn btn-ghost btn-sm" onClick={resetToDefault} disabled={!subject && !bodyHtml}>
              Reset to default
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={save} disabled={saving || !dirty}>
              {saving ? <Spinner sm /> : 'Save Template'}
            </button>
          </div>

          <div className="divider" />

          <div className="flex gap-2 flex-wrap items-center">
            <input
              className="input flex-1 min-w-[200px]"
              type="email"
              value={testEmail}
              onChange={(e) => { setTestEmail(e.target.value); setTestResult(null) }}
              placeholder="you@example.com"
            />
            <button type="button" className="btn btn-ghost btn-sm" onClick={sendTest} disabled={testing}>
              {testing ? <Spinner sm /> : 'Send Preview'}
            </button>
            {testResult === 'ok' && <span className="badge-easy">Delivered</span>}
            {testResult === 'fail' && <span className="badge-hard">Failed</span>}
          </div>
        </div>
      )}
    </div>
  )
}

function EmailTemplatesCard({ token, toast }) {
  const [templates, setTemplates] = useState(null)
  const [loading, setLoading] = useState(true)

  const load = async () => {
    setLoading(true)
    try {
      const data = await api.listEmailTemplates(token)
      setTemplates(data)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [])

  const handleSaved = (updated) => {
    setTemplates(prev => prev.map(t => t.template_key === updated.template_key ? updated : t))
  }

  if (loading) return <div className="card fade-up w-full max-w-[640px]"><Loading /></div>
  if (!templates) return null

  return (
    <div className="card fade-up flex flex-col gap-4 w-full max-w-[640px]">
      <div>
        <h2 className="font-head font-bold text-lg">Email Templates</h2>
        <p className="text-sm text-white/45 mt-1">
          Customize the wording of exam invite, submission, and result emails sent to your
          students and guests. Leave a template untouched to use the built-in default.
        </p>
      </div>
      <div className="flex flex-col gap-3">
        {templates.map(tpl => (
          <EmailTemplateEditor key={tpl.template_key} token={token} toast={toast} tpl={tpl} onSaved={handleSaved} />
        ))}
      </div>
    </div>
  )
}

const ORG_TABS = [
  { key: 'profile', label: 'Profile', icon: '🏢' },
  { key: 'email_settings', label: 'Email Settings', icon: '✉️' },
  { key: 'email_templates', label: 'Email Template', icon: '📝' },
]

function OrgTabBar({ active, onChange }) {
  return (
    <div
      role="tablist"
      aria-label="Organization settings"
      data-tutorial-id="org-tabs"
      className="flex gap-1.5 border-b border-white/10 mb-6 overflow-x-auto"
    >
      {ORG_TABS.map((t) => {
        const isActive = active === t.key
        return (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={isActive}
            onClick={() => onChange(t.key)}
            className="relative px-4 py-3 text-sm font-semibold whitespace-nowrap transition-colors"
            style={{
        color: isActive
          ? 'var(--accent)'
          : 'var(--text-secondary)',
        cursor: 'pointer',
      }}
          >
            <span className="inline-flex items-center gap-1.5">
              <span><EmojiIcon value={t.icon} /></span>
              {t.label}
            </span>
            {isActive && (
              <span
                className="absolute left-0 right-0 -bottom-px h-[2px] rounded-full"
                style={{ background: 'var(--accent, #fff)' }}
              />
            )}
          </button>
        )
      })}
    </div>
  )
}

export default function AdminOrganization() {
  const { user, token, updateUser } = useAuth()
  const { orgProfile } = useData()
  const toast = useToast()
  const router = useRouter()
  const [activeTab, setActiveTab] = useState('profile')

  useEffect(() => {
    if (user && user.role !== 'admin') {
      router.replace('/admin')
      return
    }
    orgProfile.load()
  }, [orgProfile, router, user])

  // Managers pass the broad admin guard but cannot manage organization settings.
  if (user && user.role !== 'admin') return <Loading />

  const orgLoading = orgProfile.data === null && orgProfile.loading

  return (
    <div className="page-wrap">
      <div className="page-header fade-up flex justify-between items-start gap-3">
        <div>
          <h1 className="page-title">Organization</h1>
          <p className="page-sub">Manage your organization profile and email settings</p>
        </div>
        <TourButton steps={organizationTutorialSteps} storageKey="cm_organization_tour_seen_v1" />
      </div>

      <OrgTabBar active={activeTab} onChange={setActiveTab} />

      {activeTab === 'profile' && (
        orgLoading ? <Loading /> : orgProfile.data && (
          <div data-tutorial-id="org-profile-logo">
            <OrgProfileCard
              org={orgProfile.data}
              token={token}
              toast={toast}
              onSaved={() => orgProfile.refresh()}
              onLogoChanged={(logoUrl) => updateUser({ organization_logo_url: logoUrl })}
            />
          </div>
        )
      )}

      {activeTab === 'email_settings' && (
        <div data-tutorial-id="org-email-settings">
          <OrgEmailSettingsCard token={token} toast={toast} />
        </div>
      )}

      {activeTab === 'email_templates' && (
        <div data-tutorial-id="org-email-templates">
          <EmailTemplatesCard token={token} toast={toast} />
        </div>
      )}
    </div>
  )
}
