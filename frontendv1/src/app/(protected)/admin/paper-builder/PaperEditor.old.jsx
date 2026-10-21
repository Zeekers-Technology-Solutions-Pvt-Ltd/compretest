'use client'

import { useEffect, useState } from 'react'

import { Loading, Modal, Select, Spinner } from '../../../../components/Shared'
import QuestionEditor, { questionTypeLabel } from '../../../../components/QuestionEditor'
import QuestionText, { renderMathText } from '../../../../components/QuestionText'
import { api } from '../../../../api'

// ─────────────────────────────────────────────────────────────────────────
// Paper editor -- preview a generated paper the way it will print, then
// change anything: edit / delete / add questions, drag them between or
// within sections, reorder / rename / add / remove sections, switch a
// section to "either / OR" pairs, change the letter (B -> B1, B2...) and
// marks. "Save layout" stores the arrangement (PUT /admin/ai/batches/{id}/
// paper); question text edits are saved straight away through the draft
// endpoints.
// ─────────────────────────────────────────────────────────────────────────

const KEYS = ['A', 'B', 'C', 'D', 'E', 'F']
const POOL = '__pool'
const defaultPrefix = (i) => String.fromCharCode(65 + (i % 26))
let seq = 0
const newKey = () => `sec-${Date.now()}-${seq++}`

const answerable = (s) => (s.choice === 'either_or' ? Math.ceil(s.questions.length / 2) : s.questions.length)

function QuestionCard({
  q, label, sectionKey, index, sections, dragId, setDragId,
  onEdit, onDelete, onUp, onDown, onMoveTo, onDropHere,
}) {
  const editable = q.status === 'draft'
  return (
    <div
      className="card"
      draggable
      onDragStart={() => setDragId(q.id)}
      onDragEnd={() => setDragId(null)}
      onDragOver={e => e.preventDefault()}
      onDrop={e => { e.preventDefault(); e.stopPropagation(); onDropHere(index) }}
      style={{
        padding: '0.75rem', display: 'flex', gap: '0.75rem', alignItems: 'flex-start',
        opacity: dragId === q.id ? 0.4 : 1, cursor: 'grab',
      }}
    >
      <div style={{ flexShrink: 0, minWidth: 36, textAlign: 'center' }}>
        <div className="badge badge-gray" style={{ fontWeight: 700 }}>{label}</div>
        <div style={{ fontSize: '0.65rem', color: 'var(--text3)', marginTop: 4 }}>{q.points ?? 1} pt</div>
      </div>

      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', gap: '0.375rem', flexWrap: 'wrap', marginBottom: '0.375rem' }}>
          <span className="badge badge-gray">{questionTypeLabel(q.question_type)}</span>
          {q.co_code && <span className="badge badge-gray">{q.co_code}</span>}
          {q.k_level && <span className="badge badge-gray">{q.k_level}</span>}
          {!editable && <span className="badge badge-gray">approved · locked</span>}
        </div>
        <QuestionText text={q.text} className="question-list-body" />
        {(q.question_type === 'multiple_choice' || q.question_type === 'multiple_select') && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '0.25rem', marginTop: '0.5rem' }}>
            {(q.options || []).map((opt, i) => {
              const correct = q.question_type === 'multiple_choice'
                ? q.correct_option === i
                : (q.correct_options || []).includes(i)
              return (
                <div key={i} style={{
                  fontSize: '0.78rem', padding: '0.25rem 0.5rem', borderRadius: 6,
                  background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
                  border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
                }}>
                  ({KEYS[i] || i + 1}) {renderMathText(opt, `pe-${q.id}-${i}`)}
                </div>
              )
            })}
          </div>
        )}
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', flexShrink: 0, alignItems: 'stretch' }}>
        <div style={{ display: 'flex', gap: '0.25rem' }}>
          <button type="button" className="btn btn-ghost btn-sm" title="Move up" onClick={onUp}>↑</button>
          <button type="button" className="btn btn-ghost btn-sm" title="Move down" onClick={onDown}>↓</button>
        </div>
        <div style={{ display: 'flex', gap: '0.25rem' }}>
          <button type="button" className="btn btn-ghost btn-sm" title={editable ? 'Edit question' : 'Approved questions are locked'} onClick={onEdit} disabled={!editable}>✎</button>
          <button type="button" className="btn btn-ghost btn-sm" title={editable ? 'Delete question' : 'Approved questions are locked'} onClick={onDelete} disabled={!editable}>🗑</button>
        </div>
        <select
          className="input"
          style={{ fontSize: '0.72rem', padding: '0.2rem 0.3rem' }}
          value=""
          onChange={e => { if (e.target.value) onMoveTo(e.target.value) }}
          title="Move to another section"
        >
          <option value="">Move to…</option>
          {sections.filter(s => s.key !== sectionKey).map(s => (
            <option key={s.key} value={s.key}>{s.name || 'Untitled section'}</option>
          ))}
          {sectionKey !== POOL && <option value={POOL}>Unassigned (not printed)</option>}
        </select>
      </div>
    </div>
  )
}

export default function PaperEditor({ token, toast, batchId, onClose, exportButtons }) {
  const [loading, setLoading] = useState(true)
  const [meta, setMeta] = useState({ title: '', duration: '', totalMarks: '', instructions: '' })
  const [doc, setDoc] = useState({ sections: [], pool: [] })
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [editing, setEditing] = useState(null)   // question being edited
  const [adding, setAdding] = useState(null)     // section key a new question goes into
  const [dragId, setDragId] = useState(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api.getBatchPaper(token, batchId)
      .then(data => {
        if (cancelled) return
        setMeta({
          title: data.title || '',
          duration: data.duration_minutes ?? '',
          totalMarks: data.total_marks ?? '',
          instructions: (data.instructions || []).join('\n'),
        })
        setDoc({
          sections: (data.sections || []).map((s, i) => ({
            key: newKey(),
            name: s.name || '',
            instructions: s.instructions || '',
            label_prefix: s.label_prefix || defaultPrefix(i),
            choice: s.choice || 'all',
            marks: s.marks_per_question ?? 1,
            applyMarks: false,
            questions: s.questions || [],
          })),
          pool: data.unassigned || [],
        })
        setDirty(false)
      })
      .catch(err => toast(err.message || 'Unable to load the paper', 'error'))
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, batchId])

  const edit = (fn) => { setDoc(fn); setDirty(true) }
  const editMeta = (patch) => { setMeta(m => ({ ...m, ...patch })); setDirty(true) }

  // ── sections ──
  const updateSection = (key, patch) =>
    edit(d => ({ ...d, sections: d.sections.map(s => (s.key === key ? { ...s, ...patch } : s)) }))

  const setMarks = (key, value) =>
    edit(d => ({
      ...d,
      sections: d.sections.map(s => (s.key === key
        ? { ...s, marks: value, applyMarks: true, questions: s.questions.map(q => ({ ...q, points: Number(value) || 0 })) }
        : s)),
    }))

  const moveSection = (key, delta) =>
    edit(d => {
      const i = d.sections.findIndex(s => s.key === key)
      const j = i + delta
      if (i < 0 || j < 0 || j >= d.sections.length) return d
      const sections = [...d.sections]
      ;[sections[i], sections[j]] = [sections[j], sections[i]]
      return { ...d, sections }
    })

  const addSection = () =>
    edit(d => ({
      ...d,
      sections: [...d.sections, {
        key: newKey(), name: `Section ${d.sections.length + 1}`, instructions: '',
        label_prefix: defaultPrefix(d.sections.length), choice: 'all', marks: 1, applyMarks: false, questions: [],
      }],
    }))

  const removeSection = (key) => {
    const sec = doc.sections.find(s => s.key === key)
    if (!sec) return
    if (doc.sections.length === 1) return toast('A paper needs at least one section', 'error')
    if (sec.questions.length && !window.confirm(`Remove "${sec.name}"? Its ${sec.questions.length} question(s) move to "Unassigned" and are not printed.`)) return
    edit(d => ({
      sections: d.sections.filter(s => s.key !== key),
      pool: [...d.pool, ...sec.questions],
    }))
  }

  // ── questions ──
  // Moves a question to `toKey` (a section key or POOL) at `toIndex`
  // (null = end). toIndex is an index into the ORIGINAL list.
  const moveQuestion = (qid, toKey, toIndex) =>
    edit(d => {
      let from = null
      for (const s of d.sections) {
        const i = s.questions.findIndex(q => q.id === qid)
        if (i >= 0) { from = { key: s.key, i, q: s.questions[i] }; break }
      }
      if (!from) {
        const i = d.pool.findIndex(q => q.id === qid)
        if (i >= 0) from = { key: POOL, i, q: d.pool[i] }
      }
      if (!from) return d
      let idx = toIndex
      if (idx != null && from.key === toKey && from.i < idx) idx -= 1
      const insert = (list) => {
        const copy = [...list]
        copy.splice(idx == null ? copy.length : idx, 0, from.q)
        return copy
      }
      const strip = (list) => list.filter(q => q.id !== qid)
      const crossing = from.key !== toKey
      let pool = from.key === POOL ? strip(d.pool) : d.pool
      if (toKey === POOL) pool = insert(pool)
      return {
        sections: d.sections.map(s => {
          let questions = s.key === from.key ? strip(s.questions) : s.questions
          if (s.key === toKey) questions = insert(questions)
          // a question moved into a section takes that section's marks on save
          return { ...s, questions, applyMarks: s.applyMarks || (crossing && s.key === toKey) }
        }),
        pool,
      }
    })

  const nudge = (sectionKey, list, index, delta) => {
    const target = index + delta
    if (target < 0 || target >= list.length) return
    moveQuestion(list[index].id, sectionKey, delta > 0 ? index + 2 : index - 1)
  }

  const replaceQuestion = (updated) =>
    setDoc(d => ({
      sections: d.sections.map(s => ({ ...s, questions: s.questions.map(q => (q.id === updated.id ? updated : q)) })),
      pool: d.pool.map(q => (q.id === updated.id ? updated : q)),
    }))

  const deleteQuestion = async (q) => {
    if (!window.confirm('Delete this question permanently?')) return
    try {
      await api.deleteAiDraft(token, q.id)
      setDoc(d => ({
        sections: d.sections.map(s => ({ ...s, questions: s.questions.filter(x => x.id !== q.id) })),
        pool: d.pool.filter(x => x.id !== q.id),
      }))
      toast('Question deleted', 'success')
    } catch (err) {
      toast(err.message || 'Unable to delete', 'error')
    }
  }

  // ── save ──
  const save = async () => {
    if (doc.sections.some(s => !s.name.trim())) return toast('Every section needs a name', 'error')
    setSaving(true)
    try {
      await api.saveBatchPaper(token, batchId, {
        title: meta.title.trim() || null,
        duration_minutes: meta.duration === '' ? null : Number(meta.duration),
        total_marks: meta.totalMarks === '' ? null : Number(meta.totalMarks),
        instructions: meta.instructions.split('\n').map(s => s.trim()).filter(Boolean),
        sections: doc.sections.map(s => ({
          name: s.name.trim(),
          instructions: s.instructions.trim() || null,
          label_prefix: s.label_prefix.trim() || null,
          choice: s.choice,
          marks_per_question: Number(s.marks) || 0,
          apply_marks: s.applyMarks,
          question_ids: s.questions.map(q => q.id),
        })),
      })
      setDoc(d => ({ ...d, sections: d.sections.map(s => ({ ...s, applyMarks: false })) }))
      setDirty(false)
      toast('Paper saved', 'success')
    } catch (err) {
      toast(err.message || 'Unable to save', 'error')
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <Loading />

  const totalQuestions = doc.sections.reduce((n, s) => n + s.questions.length, 0)
  const computedMarks = doc.sections.reduce((sum, s) => sum + answerable(s) * (Number(s.marks) || 0), 0)
  const labelFor = (s, si, qi) => `${(s.label_prefix || defaultPrefix(si)).toUpperCase()}${qi + 1}`

  return (
    <div className="flex flex-col gap-4">
      {/* top bar */}
      <div className="card" style={{ padding: '0.875rem', position: 'sticky', top: 0, zIndex: 5 }}>
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2">
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => {
              if (dirty && !window.confirm('You have unsaved layout changes. Leave without saving?')) return
              onClose()
            }}>← Back</button>
            <h2 className="font-head font-bold text-lg">Preview &amp; edit paper</h2>
            {dirty && <span className="badge badge-medium">unsaved changes</span>}
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <button type="button" className="btn btn-primary btn-sm" onClick={save} disabled={saving || !dirty}>
              {saving ? <Spinner sm /> : 'Save layout'}
            </button>
            {exportButtons}
          </div>
        </div>
        {dirty && <p className="text-xs text-white/40 mt-2">Save the layout before downloading, so the file matches what you see here.</p>}
      </div>

      {/* paper details */}
      <div className="card" style={{ padding: '0.875rem' }}>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <div className="input-group">
            <label className="input-label">Paper title</label>
            <input className="input" value={meta.title} onChange={e => editMeta({ title: e.target.value })} />
          </div>
          <div className="input-group">
            <label className="input-label">Duration (minutes)</label>
            <input className="input" type="number" min={1} value={meta.duration} onChange={e => editMeta({ duration: e.target.value })} />
          </div>
          <div className="input-group">
            <label className="input-label">Total marks (blank = {computedMarks})</label>
            <input className="input" type="number" min={0} value={meta.totalMarks} onChange={e => editMeta({ totalMarks: e.target.value })} placeholder={String(computedMarks)} />
          </div>
        </div>
        <div className="input-group mt-3">
          <label className="input-label">General instructions (one per line)</label>
          <textarea className="input" rows={3} value={meta.instructions} onChange={e => editMeta({ instructions: e.target.value })} />
        </div>
      </div>

      <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
        {doc.sections.length} section{doc.sections.length === 1 ? '' : 's'} · {totalQuestions} question{totalQuestions === 1 ? '' : 's'} · {computedMarks} marks to answer · drag questions to rearrange
      </div>

      {/* sections */}
      {doc.sections.map((s, si) => (
        <div
          key={s.key}
          className="card"
          style={{ padding: '0.875rem' }}
          onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); if (dragId != null) { moveQuestion(dragId, s.key, null); setDragId(null) } }}
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-[2fr_80px_1.3fr_100px_auto] gap-2.5 items-end">
            <div className="input-group">
              <label className="input-label">Section name</label>
              <input className="input" value={s.name} onChange={e => updateSection(s.key, { name: e.target.value })} />
            </div>
            <div className="input-group">
              <label className="input-label" title="Questions are numbered B1, B2 ...">Letter</label>
              <input className="input" maxLength={3} value={s.label_prefix} onChange={e => updateSection(s.key, { label_prefix: e.target.value.toUpperCase() })} />
            </div>
            <Select
              label="Answering"
              value={s.choice}
              onChange={v => updateSection(s.key, { choice: v })}
              options={[
                { value: 'all', label: 'Answer all' },
                { value: 'either_or', label: 'Either / OR pairs' },
              ]}
            />
            <div className="input-group">
              <label className="input-label">Marks each</label>
              <input className="input" type="number" min={0} step={0.5} value={s.marks} onChange={e => setMarks(s.key, e.target.value)} />
            </div>
            <div className="flex gap-1">
              <button type="button" className="btn btn-ghost btn-sm" title="Move section up" onClick={() => moveSection(s.key, -1)} disabled={si === 0}>↑</button>
              <button type="button" className="btn btn-ghost btn-sm" title="Move section down" onClick={() => moveSection(s.key, 1)} disabled={si === doc.sections.length - 1}>↓</button>
              <button type="button" className="btn btn-ghost btn-sm" title="Remove section" onClick={() => removeSection(s.key)}>🗑</button>
            </div>
          </div>

          <div className="input-group mt-2.5">
            <label className="input-label">Section instructions (optional)</label>
            <input className="input" value={s.instructions} onChange={e => updateSection(s.key, { instructions: e.target.value })} placeholder="e.g. Answer any one from each pair." />
          </div>

          <div className="text-xs text-white/45 mt-2.5 mb-2">
            {s.questions.length} question{s.questions.length === 1 ? '' : 's'} generated
            {s.choice === 'either_or' && s.questions.length > 1
              ? ` — students answer ${answerable(s)} (one from each OR pair, e.g. ${labelFor(s, si, 0)} OR ${labelFor(s, si, 1)})`
              : ''}
            {' '}· {answerable(s) * (Number(s.marks) || 0)} marks
          </div>

          <div className="flex flex-col gap-2">
            {s.questions.length === 0 && (
              <div className="text-sm text-white/40" style={{ padding: '1rem', border: '1px dashed var(--border)', borderRadius: 10, textAlign: 'center' }}>
                No questions here yet — drag one in, or add a new question.
              </div>
            )}
            {s.questions.map((q, qi) => (
              <div key={q.id}>
                {s.choice === 'either_or' && qi % 2 === 1 && (
                  <div style={{ textAlign: 'center', fontWeight: 700, fontSize: '0.8rem', color: 'var(--accent)', margin: '0.15rem 0 0.4rem' }}>— OR —</div>
                )}
                <QuestionCard
                  q={q}
                  label={labelFor(s, si, qi)}
                  sectionKey={s.key}
                  index={qi}
                  sections={doc.sections}
                  dragId={dragId}
                  setDragId={setDragId}
                  onEdit={() => setEditing(q)}
                  onDelete={() => deleteQuestion(q)}
                  onUp={() => nudge(s.key, s.questions, qi, -1)}
                  onDown={() => nudge(s.key, s.questions, qi, 1)}
                  onMoveTo={(toKey) => moveQuestion(q.id, toKey, null)}
                  onDropHere={(idx) => { if (dragId != null) { moveQuestion(dragId, s.key, idx); setDragId(null) } }}
                />
              </div>
            ))}
          </div>

          <button type="button" className="btn btn-ghost btn-sm mt-3" onClick={() => setAdding(s.key)}>+ Add question</button>
        </div>
      ))}

      <div>
        <button type="button" className="btn btn-ghost btn-sm" onClick={addSection}>+ Add section</button>
      </div>

      {/* unassigned pool */}
      {doc.pool.length > 0 && (
        <div
          className="card"
          style={{ padding: '0.875rem', borderStyle: 'dashed' }}
          onDragOver={e => e.preventDefault()}
          onDrop={e => { e.preventDefault(); if (dragId != null) { moveQuestion(dragId, POOL, null); setDragId(null) } }}
        >
          <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.5rem' }}>
            Unassigned — {doc.pool.length} question{doc.pool.length === 1 ? '' : 's'} (not printed). Move them into a section or delete them.
          </div>
          <div className="flex flex-col gap-2">
            {doc.pool.map((q, qi) => (
              <QuestionCard
                key={q.id}
                q={q}
                label="—"
                sectionKey={POOL}
                index={qi}
                sections={doc.sections}
                dragId={dragId}
                setDragId={setDragId}
                onEdit={() => setEditing(q)}
                onDelete={() => deleteQuestion(q)}
                onUp={() => nudge(POOL, doc.pool, qi, -1)}
                onDown={() => nudge(POOL, doc.pool, qi, 1)}
                onMoveTo={(toKey) => moveQuestion(q.id, toKey, null)}
                onDropHere={(idx) => { if (dragId != null) { moveQuestion(dragId, POOL, idx); setDragId(null) } }}
              />
            ))}
          </div>
        </div>
      )}

      {editing && (
        <Modal title="Edit question" onClose={() => setEditing(null)}>
          <QuestionEditor
            initial={editing}
            toast={toast}
            onCancel={() => setEditing(null)}
            onSubmit={async (payload) => {
              const updated = await api.updateAiDraft(token, editing.id, payload)
              replaceQuestion(updated)
              setEditing(null)
              toast('Question updated', 'success')
            }}
          />
        </Modal>
      )}

      {adding && (
        <Modal title="Add a question" onClose={() => setAdding(null)}>
          <QuestionEditor
            initial={null}
            toast={toast}
            onCancel={() => setAdding(null)}
            onSubmit={async (payload) => {
              const created = await api.addAiDraft(token, { ...payload, generation_batch_id: batchId })
              const key = adding
              edit(d => ({
                ...d,
                sections: d.sections.map(s => (s.key === key
                  ? { ...s, questions: [...s.questions, created], applyMarks: true }
                  : s)),
              }))
              setAdding(null)
              toast('Question added', 'success')
            }}
          />
        </Modal>
      )}
    </div>
  )
}
