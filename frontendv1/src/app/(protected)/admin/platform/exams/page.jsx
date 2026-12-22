'use client'

import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../../../api'
import { useAuth } from '../../../../../context/AuthContext'
import { useToast } from '../../../../../context/ToastContext'
import Link from 'next/link'
import { EmptyState, Loading, Modal, Spinner } from '../../../../../components/Shared'
import { appConfirm, appPrompt } from '@/components/AppDialog'
import NativeSelect from '@/components/NativeSelect'

const CATEGORIES = [
  { value: 'education', label: 'Education (JEE, NEET, CUET, GATE…)' },
  { value: 'government', label: 'Government (TNPSC, UPSC, SSC, IBPS…)' },
  { value: 'interview', label: 'Interview preparation (aptitude, placements, HR)' },
  { value: 'school', label: 'School (boards, olympiads, unit tests)' },
  { value: 'college', label: 'College / University (semester and internal exams)' },
  { value: 'professional', label: 'Professional (certifications, corporate tests)' },
  { value: 'other', label: 'Other' },
]

// Exam.category is a SQLAlchemy Enum (see ExamCategoryEnum in
// app/models/exam.py). It serializes to its plain value ("education"),
// but normalize defensively so a stringified "ExamCategoryEnum.education"
// from any serializer quirk still matches the <NativeSelect> options below
// instead of silently rendering an empty category.
const normCategory = (c) => String(c || '').split('.').pop()

const slugify = (s) => s.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

// ── New exam modal ─────────────────────────────────────────────────────────
function NewExamModal({ token, toast, onClose, onCreated }) {
  const { user } = useAuth()
  const [form, setForm] = useState({ name: '', slug: '', full_name: '', category: 'education' })
  const [saving, setSaving] = useState(false)
  const set = (field) => (e) => setForm(prev => ({ ...prev, [field]: e.target.value }))
  const effectiveSlug = form.slug.trim() ? slugify(form.slug) : slugify(form.name)

  const submit = async (e) => {
    e.preventDefault()
    if (!form.name.trim()) return toast('Name is required', 'error')
    if (!effectiveSlug) return toast('Slug is required', 'error')
    setSaving(true)
    try {
      const exam = await api.createExam(token, {
        slug: effectiveSlug,
        name: form.name.trim(),
        full_name: form.full_name.trim() || null,
        category: form.category,
      })
      toast(`${exam.name} created`, 'success')
      onCreated(exam)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title="New Exam" onClose={onClose}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <div>
          <label className="input-label">Name</label>
          <input className="input" value={form.name} onChange={set('name')} placeholder="NEET" autoFocus />
        </div>
        <div>
          <label className="input-label">Slug (optional)</label>
          <input className="input" value={form.slug} onChange={set('slug')} placeholder={effectiveSlug || 'derived-from-name'} />
          {effectiveSlug && (
            user?.role === 'super_admin'
              ? <p className="text-xs text-white/35 mt-1.5">Public URL: <b>/exams/{effectiveSlug}</b></p>
              : <p className="text-xs text-white/35 mt-1.5">Private to your organization. Not shown on the public catalog</p>
          )}
        </div>
        <div>
          <label className="input-label">Full name (optional)</label>
          <input className="input" value={form.full_name} onChange={set('full_name')} placeholder="National Eligibility cum Entrance Test" />
        </div>
        <div>
          <label className="input-label">Category</label>
          <NativeSelect className="input" value={form.category} onChange={set('category')}>
            {CATEGORIES.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
          </NativeSelect>
        </div>
        <div className="flex justify-end gap-2 mt-2">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? <Spinner sm /> : 'Create Exam'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ── Subjects editor (one exam's ExamSubject rows) ──────────────────────────
// Every write here returns the whole ExamDetailOut (see
// app/routers/admin.py), so each handler just hands the fresh detail back
// up rather than patching a local subjects array.
function SubjectsSection({ token, toast, exam, onExamUpdated }) {
  const [adding, setAdding] = useState({ name: '', slug: '' })
  const [saving, setSaving] = useState(false)
  const [editingId, setEditingId] = useState(null)
  const [editForm, setEditForm] = useState({ name: '', slug: '', order_index: 0 })
  const [busyId, setBusyId] = useState(null)

  const addSubject = async (e) => {
    e.preventDefault()
    const slug = adding.slug.trim() ? slugify(adding.slug) : slugify(adding.name)
    if (!adding.name.trim() || !slug) return toast('Subject name is required', 'error')
    setSaving(true)
    try {
      const updated = await api.addExamSubject(token, exam.id, {
        slug,
        name: adding.name.trim(),
        order_index: exam.subjects?.length || 0,
      })
      onExamUpdated(updated)
      setAdding({ name: '', slug: '' })
      toast('Subject added', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const startEdit = (s) => {
    setEditingId(s.id)
    setEditForm({ name: s.name, slug: s.slug, order_index: s.order_index ?? 0 })
  }

  const saveEdit = async (subjectId) => {
    const slug = slugify(editForm.slug)
    if (!editForm.name.trim() || !slug) return toast('Name and slug are required', 'error')
    setBusyId(subjectId)
    try {
      const updated = await api.updateExamSubject(token, exam.id, subjectId, {
        name: editForm.name.trim(),
        slug,
        order_index: Number(editForm.order_index) || 0,
      })
      onExamUpdated(updated)
      setEditingId(null)
      toast('Subject updated', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  const removeSubject = async (s) => {
    if (!await appConfirm(`Delete the "${s.name}" subject? Quizzes tagged to it keep existing, they just lose the tag.`)) return
    setBusyId(s.id)
    try {
      await api.deleteExamSubject(token, exam.id, s.id)
      // 204 -- no body to merge, so refetch the detail.
      onExamUpdated(await api.adminGetExam(token, exam.id))
      toast('Subject deleted', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  const subjects = exam.subjects || []

  return (
    <div className="question-editor-section">
      <div className="question-editor-section-title">
        <span>Subjects</span>
        <small>Sections shown on /exams/{exam.slug} and used to tag quizzes</small>
      </div>

      <div className="flex flex-col gap-2 mb-3">
        {subjects.length === 0 && (
          <p className="text-sm text-white/35">No subjects yet. Add the exam's sections below.</p>
        )}
        {subjects.map(s => (
          editingId === s.id ? (
            <div key={s.id} className="flex flex-wrap items-end gap-2">
              <div className="flex-1 min-w-[140px]">
                <label className="input-label">Name</label>
                <input className="input" value={editForm.name} onChange={e => setEditForm(f => ({ ...f, name: e.target.value }))} />
              </div>
              <div className="flex-1 min-w-[140px]">
                <label className="input-label">Slug</label>
                <input className="input" value={editForm.slug} onChange={e => setEditForm(f => ({ ...f, slug: e.target.value }))} />
              </div>
              <div style={{ width: 90 }}>
                <label className="input-label">Order</label>
                <input className="input" type="number" value={editForm.order_index} onChange={e => setEditForm(f => ({ ...f, order_index: e.target.value }))} />
              </div>
              <div className="flex gap-2">
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditingId(null)}>Cancel</button>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => saveEdit(s.id)} disabled={busyId === s.id}>
                  {busyId === s.id ? <Spinner sm /> : 'Save'}
                </button>
              </div>
            </div>
          ) : (
            <div key={s.id} className="flex items-center justify-between gap-3 flex-wrap" style={{
              padding: '0.6rem 0.75rem', borderRadius: 12,
              background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
            }}>
              <div className="flex items-center gap-2 min-w-0">
                <span style={{ color: 'var(--text3)', fontSize: '0.75rem', width: 20 }}>{s.order_index ?? 0}</span>
                <span style={{ fontWeight: 600, color: 'var(--text)' }}>{s.name}</span>
                <span className="tag">{s.slug}</span>
              </div>
              <div className="flex gap-2">
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => startEdit(s)}>Edit</button>
                <button type="button" className="btn btn-danger btn-sm" onClick={() => removeSubject(s)} disabled={busyId === s.id}>
                  {busyId === s.id ? <Spinner sm /> : 'Delete'}
                </button>
              </div>
            </div>
          )
        ))}
      </div>

      <form onSubmit={addSubject} className="flex flex-wrap items-end gap-2">
        <div className="flex-1 min-w-[140px]">
          <label className="input-label">Add subject</label>
          <input className="input" value={adding.name} onChange={e => setAdding(a => ({ ...a, name: e.target.value }))} placeholder="Physics" />
        </div>
        <div className="flex-1 min-w-[140px]">
          <label className="input-label">Slug (optional)</label>
          <input className="input" value={adding.slug} onChange={e => setAdding(a => ({ ...a, slug: e.target.value }))} placeholder={slugify(adding.name) || 'physics'} />
        </div>
        <button type="submit" className="btn btn-ghost" disabled={saving}>
          {saving ? <Spinner sm /> : 'Add'}
        </button>
      </form>
    </div>
  )
}

// ── Practice tests attached to one exam ────────────────────────────────────
// A catalog practice test is just a Quiz with audience == 'public_catalog'
// and an exam tag (see app/models/quiz.py, app/routers/exams.py), so this
// reads the ordinary /admin/quizzes listing with ?exam_id= rather than a
// catalog-only endpoint. Authoring happens in Manage Quizzes, where the
// full question editor, scheduling and proctoring controls already live --
// this panel is the catalog-side view of what's published and what's
// missing, per subject.
const PAPER_TYPE_LABELS = {
  full_mock: 'Full mock',
  subject_wise: 'Subject-wise',
  previous_year: 'Previous year',
  predicted: 'Predicted',
  ai_generated: 'AI generated',
}

function ExamQuizzesSection({ token, toast, exam }) {
  const [quizzes, setQuizzes] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api.adminQuizzes(token, `?exam_id=${exam.id}`)
      .then(list => { if (!cancelled) setQuizzes(list) })
      .catch(err => { if (!cancelled) toast(err.message, 'error') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [token, exam.id])

  const subjectName = (id) => (exam.subjects || []).find(s => s.id === id)?.name

  return (
    <div className="question-editor-section">
      <div className="question-editor-section-title">
        <span>Practice tests</span>
        <small>Quizzes published to this exam. Live on /exams/{exam.slug} once they're Ready</small>
      </div>

      {loading ? (
        <p className="text-sm text-white/35">Loading…</p>
      ) : !quizzes?.length ? (
        <p className="text-sm text-white/35">
          Nothing published to this exam yet. Create a quiz in Manage Quizzes and set its audience to
          “Public exam catalog”.
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {quizzes.map(quiz => (
            <div key={quiz.id} className="flex items-center justify-between gap-3 flex-wrap" style={{
              padding: '0.6rem 0.75rem', borderRadius: 12,
              background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
            }}>
              <div className="min-w-0">
                <div style={{ fontWeight: 600, color: 'var(--text)' }}>{quiz.title}</div>
                <div className="flex gap-1.5 flex-wrap mt-1">
                  {quiz.exam_subject_id && <span className="tag">{subjectName(quiz.exam_subject_id) || 'Subject'}</span>}
                  {quiz.paper_type && <span className="tag">{PAPER_TYPE_LABELS[quiz.paper_type] || quiz.paper_type}</span>}
                  {quiz.year && <span className="tag">{quiz.year}</span>}
                  <span className="tag">{quiz.question_count ?? 0} questions</span>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {quiz.audience !== 'public_catalog'
                  ? <span className="badge-hard" title="Tagged to this exam but not published to the catalog">Not public</span>
                  : quiz.status === 'ready'
                    ? <span className="badge-easy">Live</span>
                    : <span className="badge-gray">{quiz.status}</span>}
              </div>
            </div>
          ))}
        </div>
      )}

      <Link href="/admin/quizzes" className="btn btn-ghost btn-sm self-start mt-3">
        Open Manage Quizzes
      </Link>
    </div>
  )
}

// ── Exam detail editor ─────────────────────────────────────────────────────
function ExamEditor({ token, toast, exam, onExamUpdated, onDeleted }) {
  const blank = {
    slug: '', name: '', full_name: '', category: 'education',
    description: '', syllabus_text: '', exam_pattern_text: '',
    is_active: true, order_index: 0,
  }
  const fromExam = (e) => ({
    slug: e.slug || '',
    name: e.name || '',
    full_name: e.full_name || '',
    category: normCategory(e.category) || 'education',
    description: e.description || '',
    syllabus_text: e.syllabus_text || '',
    exam_pattern_text: e.exam_pattern_text || '',
    is_active: !!e.is_active,
    order_index: e.order_index ?? 0,
  })

  const [form, setForm] = useState(() => (exam ? fromExam(exam) : blank))
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const { user } = useAuth()
  // Shared catalog rows (organization_id null) are Super Admin only; an org
  // admin can view them but only edit their own organization's exams.
  const canEdit = user?.role === 'super_admin' || exam.organization_id != null

  // Re-seed whenever a different exam is selected, or the current one is
  // replaced by a fresh detail payload after a subject write.
  useEffect(() => { if (exam) setForm(fromExam(exam)) }, [exam?.id, exam?.subjects?.length])

  const set = (field) => (e) => setForm(prev => ({ ...prev, [field]: e.target.value }))
  const dirty = useMemo(() => {
    if (!exam) return false
    const original = fromExam(exam)
    return Object.keys(original).some(k => String(original[k]) !== String(form[k]))
  }, [exam, form])

  const save = async (e) => {
    e?.preventDefault?.()
    if (!form.name.trim()) return toast('Name is required', 'error')
    const slug = slugify(form.slug)
    if (!slug) return toast('Slug is required', 'error')
    setSaving(true)
    try {
      // ExamUpdate drops None fields server-side (exclude_none=True), so
      // an optional field the admin deliberately cleared is sent as ''
      // -- sending null would leave the old value in place instead.
      const updated = await api.updateExam(token, exam.id, {
        slug,
        name: form.name.trim(),
        full_name: form.full_name.trim(),
        category: form.category,
        description: form.description,
        syllabus_text: form.syllabus_text,
        exam_pattern_text: form.exam_pattern_text,
        is_active: form.is_active,
        order_index: Number(form.order_index) || 0,
      })
      onExamUpdated(updated)
      toast('Exam saved', 'success')
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const remove = async () => {
    if (!await appConfirm(
      `Delete ${exam.name} and its subjects? It disappears from the public catalog. ` +
      `Quizzes tagged to it are kept. They just lose the tag.`
    )) return
    setDeleting(true)
    try {
      await api.deleteExam(token, exam.id)
      toast(`${exam.name} deleted`, 'success')
      onDeleted(exam.id)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="card qs-form fade-up">
      {!canEdit && (
        <div className="p-3 rounded-xl text-sm text-white/60 border-l-[3px] border-amber-400" style={{ background: 'rgba(251,191,36,0.06)' }}>
          Shared platform exam. Read only. Create your own exam to customise it for your organization.
        </div>
      )}
      <fieldset disabled={!canEdit} className="flex flex-col gap-5" style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
      <div className="qs-form-head qs-form-head-row">
        <div>
          <h2 className="qs-form-title">{exam.name}</h2>
          <p className="qs-form-sub">
            {exam.organization_id == null ? `Public page: /exams/${exam.slug}` : 'Private to your organization'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="switch">
            <input type="checkbox" checked={!!form.is_active} onChange={() => setForm(f => ({ ...f, is_active: !f.is_active }))} />
            <span className="switch-track" aria-hidden="true" />
            <span className="switch-label">{form.is_active ? 'Published' : 'Hidden'}</span>
          </label>
        </div>
      </div>

      <div className="question-editor-grid question-editor-grid-2">
        <div>
          <label className="input-label">Name</label>
          <input className="input" value={form.name} onChange={set('name')} />
        </div>
        <div>
          <label className="input-label">Slug</label>
          <input className="input" value={form.slug} onChange={set('slug')} />
        </div>
        <div>
          <label className="input-label">Full name</label>
          <input className="input" value={form.full_name} onChange={set('full_name')} />
        </div>
        <div>
          <label className="input-label">Category</label>
          <NativeSelect className="input" value={form.category} onChange={set('category')}>
            {CATEGORIES.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
          </NativeSelect>
        </div>
        <div>
          <label className="input-label">Order index</label>
          <input className="input" type="number" value={form.order_index} onChange={set('order_index')} />
        </div>
      </div>

      <div>
        <label className="input-label">Description</label>
        <textarea className="input" rows={3} value={form.description} onChange={set('description')} placeholder="Shown at the top of the exam's landing page" />
      </div>
      <div>
        <label className="input-label">Syllabus</label>
        <textarea className="input" rows={5} value={form.syllabus_text} onChange={set('syllabus_text')} />
      </div>
      <div>
        <label className="input-label">Exam pattern</label>
        <textarea className="input" rows={4} value={form.exam_pattern_text} onChange={set('exam_pattern_text')} />
      </div>

      <SubjectsSection token={token} toast={toast} exam={exam} onExamUpdated={onExamUpdated} />

      <ExamQuizzesSection token={token} toast={toast} exam={exam} />

      {canEdit && (
        <div className="flex justify-between items-center flex-wrap gap-2">
          <button type="button" className="btn btn-danger" onClick={remove} disabled={deleting}>
            {deleting ? <Spinner sm /> : 'Delete Exam'}
          </button>
          <button type="button" className="btn btn-primary" onClick={save} disabled={saving || !dirty}>
            {saving ? <Spinner sm /> : 'Save Changes'}
          </button>
        </div>
      )}
      </fieldset>
    </div>
  )
}

export default function PlatformExams() {
  const { token } = useAuth()
  const toast = useToast()
  const { user } = useAuth()
  const isSuper = user?.role === 'super_admin'
  const [exams, setExams] = useState(null)
  const [loading, setLoading] = useState(true)
  const [categoryFilter, setCategoryFilter] = useState('all')
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [showNew, setShowNew] = useState(false)

  const loadExams = async (selectAfter) => {
    setLoading(true)
    try {
      const list = await api.adminListExams(token)
      setExams(list)
      if (selectAfter) setSelectedId(selectAfter)
      else if (list.length && selectedId == null) setSelectedId(list[0].id)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { if (token) loadExams() }, [token])

  useEffect(() => {
    if (!token || selectedId == null) { setDetail(null); return }
    let cancelled = false
    setDetailLoading(true)
    api.adminGetExam(token, selectedId)
      .then(d => { if (!cancelled) setDetail(d) })
      .catch(err => { if (!cancelled) toast(err.message, 'error') })
      .finally(() => { if (!cancelled) setDetailLoading(false) })
    return () => { cancelled = true }
  }, [token, selectedId])

  const visible = useMemo(() => {
    const list = exams || []
    if (categoryFilter === 'all') return list
    return list.filter(e => normCategory(e.category) === categoryFilter)
  }, [exams, categoryFilter])

  // Keep the selection inside whatever the category filter is showing --
  // otherwise switching to "Government" leaves the previously-selected
  // education exam open in the editor with no matching row in the list.
  useEffect(() => {
    if (!visible.length) return
    if (!visible.some(e => e.id === selectedId)) setSelectedId(visible[0].id)
  }, [visible, selectedId])

  // Every write returns the full ExamDetailOut -- keep the list row in
  // sync from it instead of refetching the whole catalog.
  const handleExamUpdated = (updated) => {
    setDetail(updated)
    setExams(prev => (prev || []).map(e => e.id === updated.id ? { ...e, ...updated } : e))
  }

  const handleDeleted = (id) => {
    const remaining = (exams || []).filter(e => e.id !== id)
    setExams(remaining)
    setDetail(null)
    setSelectedId(remaining.length ? remaining[0].id : null)
  }

  if (loading && !exams) return <Loading />

  return (
    <>
      <div className="fade-up flex flex-wrap items-center gap-3">
        <div className="flex gap-2">
          {(isSuper ? [['all', 'All'], ['education', 'Education'], ['government', 'Government']] : []).map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={`btn btn-sm ${categoryFilter === value ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => setCategoryFilter(value)}
            >
              {label}
            </button>
          ))}
        </div>
        <button className="btn btn-primary" onClick={() => setShowNew(true)}>+ New Exam</button>
      </div>

      {visible.length === 0 ? (
        <EmptyState
          icon="📚"
          title={(exams || []).length ? 'No exams in this category' : 'No exams in the catalog'}
          sub={(exams || []).length
            ? 'Switch the filter above, or add one here.'
            : 'Create one to have it show up on the public /exams pages.'}
          action={<button className="btn btn-primary" onClick={() => setShowNew(true)}>+ New Exam</button>}
        />
      ) : (
        <div className="grid gap-5 xl:grid-cols-[320px_minmax(0,1fr)]">
          <div className="surface p-3 fade-up-1 flex flex-col gap-2" style={{ alignSelf: 'start', maxHeight: '72vh', overflowY: 'auto' }}>
            <div className="px-2 pt-1 pb-1.5 text-[11px] font-semibold uppercase tracking-wider meta-text border-b border-[var(--border)]">
              Exams ({visible.length})
            </div>
            {visible.map(e => {
              const active = e.id === selectedId
              return (
                <button
                  key={e.id}
                  type="button"
                  onClick={() => setSelectedId(e.id)}
                  className={`w-full text-left px-3.5 py-3 rounded-2xl border transition-all duration-200 ${
                    active
                      ? 'border-[var(--accent)] bg-[var(--accent-dim)] shadow-sm ring-1 ring-[var(--accent)]/35'
                      : 'border-[var(--border2)] bg-[var(--bg3)]/40 hover:border-[var(--accent)]/50 hover:bg-[var(--card2)]'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className={`font-head font-bold text-sm truncate ${active ? 'text-[var(--accent)]' : 'heading-text'}`}>
                      {e.name}
                    </span>
                    <span className="flex items-center gap-1 shrink-0">
                      {e.organization_id == null && !isSuper && <span className="badge-gray">Shared</span>}
                      {e.organization_id != null && isSuper && <span className="badge-gray">Org</span>}
                      {!e.is_active ? <span className="badge-gray">Hidden</span> : <span className="badge-blue capitalize">{normCategory(e.category)}</span>}
                    </span>
                  </div>
                  {e.full_name && (
                    <div className="text-xs body-text truncate mt-1">{e.full_name}</div>
                  )}
                  <div className="text-[11px] font-mono meta-text mt-1">
                    /{e.slug}
                  </div>
                </button>
              )
            })}
          </div>

          <div>
            {detailLoading && !detail
              ? <Loading />
              : detail
                ? (
                  <ExamEditor
                    key={detail.id}
                    token={token}
                    toast={toast}
                    exam={detail}
                    onExamUpdated={handleExamUpdated}
                    onDeleted={handleDeleted}
                  />
                )
                : <p className="text-sm text-white/40">Pick an exam on the left to edit it.</p>}
          </div>
        </div>
      )}

      {showNew && (
        <NewExamModal
          token={token}
          toast={toast}
          onClose={() => setShowNew(false)}
          onCreated={(exam) => { setShowNew(false); loadExams(exam.id) }}
        />
      )}
    </>
  )
}
