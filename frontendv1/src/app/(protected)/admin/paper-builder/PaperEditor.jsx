'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { Loading, Modal, Spinner } from '../../../../components/Shared'
import QuestionEditor, { questionTypeLabel, fromExisting, toPayload } from '../../../../components/QuestionEditor'
import QuestionText, { renderMathText } from '../../../../components/QuestionText'
import { api } from '../../../../api'
import EmojiIcon from '@/components/EmojiIcon'
import { appConfirm, appPrompt } from '@/components/AppDialog'
import NativeSelect from '@/components/NativeSelect'

// ─────────────────────────────────────────────────────────────────────────
// Paper editor -- a Canva-style workspace for a generated paper.
//
//   ┌ outline ┐ ┌────── A4 page (live preview) ──────┐ ┌ properties ┐
//
// * Mobile first: on a phone the three panels are tabs (Page / Outline /
//   Edit) and the page is scaled to fit the screen. Everything can be done
//   by tapping -- select something on the page, then use the action strip
//   or the Edit tab. On a laptop all three panels sit side by side, text on
//   the page can be edited in place (double-click) and questions can be
//   dragged to rearrange.
// * Layout changes (order, sections, OR pairs, marks, title...) are kept in
//   memory with undo/redo and saved with "Save". Question text / option /
//   correct-answer edits are saved to the question straight away.
// ─────────────────────────────────────────────────────────────────────────

const KEYS = ['A', 'B', 'C', 'D', 'E', 'F']
const POOL = '__pool'
const PAGE_W = 794

const defaultPrefix = (i) => String.fromCharCode(65 + (i % 26))
const looksRich = (t) => /<[a-z][\s\S]*>/i.test(t || '')
const plain = (t) => (t || '').replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim()
const num = (n) => { const v = Number(n) || 0; return Number.isInteger(v) ? String(v) : String(v) }
const answerable = (s) => (s.choice === 'either_or' ? Math.ceil(s.questions.length / 2) : s.questions.length)
let seq = 0
const newKey = () => `sec-${Date.now()}-${seq++}`

const TYPE_HINT = {
  multiple_select: '(Select all that apply)',
  true_false: '(True / False)',
  short_answer: '(Short answer)',
  matching: '(Match the following)',
}

// ── pure helpers over the editable state { meta, sections, pool } ─────────
const findQ = (d, qid) => {
  for (const s of d.sections) {
    const i = s.questions.findIndex(q => q.id === qid)
    if (i >= 0) return { key: s.key, i, q: s.questions[i] }
  }
  const i = d.pool.findIndex(q => q.id === qid)
  return i >= 0 ? { key: POOL, i, q: d.pool[i] } : null
}

// Move a question to `toKey` (section key or POOL) at `toIndex` (an index
// into the ORIGINAL list; null = end).
const moveQ = (d, qid, toKey, toIndex) => {
  const from = findQ(d, qid)
  if (!from) return d
  let idx = toIndex
  if (idx != null && from.key === toKey && from.i < idx) idx -= 1
  if (from.key === toKey && idx === from.i) return d
  const strip = (list) => list.filter(q => q.id !== qid)
  const insert = (list) => {
    const copy = [...list]
    copy.splice(idx == null ? copy.length : idx, 0, from.q)
    return copy
  }
  const crossing = from.key !== toKey
  let pool = from.key === POOL ? strip(d.pool) : d.pool
  if (toKey === POOL) pool = insert(pool)
  return {
    ...d,
    sections: d.sections.map(s => {
      let questions = s.key === from.key ? strip(s.questions) : s.questions
      if (s.key === toKey) questions = insert(questions)
      // a question moved into a section takes that section's marks on save
      return { ...s, questions, applyMarks: s.applyMarks || (crossing && s.key === toKey) }
    }),
    pool,
  }
}

const mapQ = (d, updated) => ({
  ...d,
  sections: d.sections.map(s => ({ ...s, questions: s.questions.map(q => (q.id === updated.id ? updated : q)) })),
  pool: d.pool.map(q => (q.id === updated.id ? updated : q)),
})

const dropQ = (d, qid) => ({
  ...d,
  sections: d.sections.map(s => ({ ...s, questions: s.questions.filter(q => q.id !== qid) })),
  pool: d.pool.filter(q => q.id !== qid),
})

// ── small inputs ──────────────────────────────────────────────────────────

// Text that turns into an input on double-click (desktop). Touch users use
// the Edit tab instead.
function InlineText({ value, onCommit, multiline = false, placeholder = 'Double-click to edit', style, view, disabled, onRich }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(value)
  useEffect(() => { if (!editing) setDraft(value) }, [value, editing])

  const finish = (save) => {
    setEditing(false)
    if (save && draft !== value) onCommit(draft)
    else setDraft(value)
  }

  if (editing) {
    const props = {
      autoFocus: true,
      value: draft,
      onChange: e => setDraft(e.target.value),
      onBlur: () => finish(true),
      onClick: e => e.stopPropagation(),
      onKeyDown: e => {
        if (e.key === 'Escape') finish(false)
        else if (e.key === 'Enter' && (!multiline || e.ctrlKey || e.metaKey)) { e.preventDefault(); finish(true) }
      },
      style: {
        width: '100%', font: 'inherit', color: '#111', background: '#eef4ff', border: '1px solid #4c8dff',
        borderRadius: 3, padding: '2px 4px', textAlign: 'inherit', resize: 'vertical', boxSizing: 'border-box',
      },
    }
    return multiline ? <textarea rows={Math.max(2, String(draft).split('\n').length)} {...props} /> : <input {...props} />
  }
  return (
    <span
      style={{ cursor: disabled ? 'default' : 'text', ...style }}
      onDoubleClick={e => {
        if (disabled) return
        e.stopPropagation()
        if (onRich) onRich()
        else setEditing(true)
      }}
    >
      {view || value || <span style={{ opacity: 0.4 }}>{placeholder}</span>}
    </span>
  )
}

// Input that commits on blur (so typing doesn't hit the API per keystroke).
function CommitField({ value, onCommit, multiline = false, disabled, ...rest }) {
  const [draft, setDraft] = useState(value ?? '')
  useEffect(() => { setDraft(value ?? '') }, [value])
  const done = () => { if (draft !== (value ?? '')) onCommit(draft) }
  const Tag = multiline ? 'textarea' : 'input'
  return (
    <Tag
      className="input"
      value={draft}
      disabled={disabled}
      onChange={e => setDraft(e.target.value)}
      onBlur={done}
      onKeyDown={e => { if (!multiline && e.key === 'Enter') e.currentTarget.blur() }}
      {...(multiline ? { rows: 5 } : {})}
      {...rest}
    />
  )
}

const Field = ({ label, children }) => (
  <div className="input-group">
    <label className="input-label">{label}</label>
    {children}
  </div>
)

const PanelTitle = ({ children }) => (
  <div style={{ fontSize: '0.72rem', color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '0.05em', marginBottom: '0.6rem' }}>
    {children}
  </div>
)

// ─────────────────────────────────────────────────────────────────────────

export default function PaperEditor({ token, toast, batchId, onClose, exportButtons }) {
  const [loading, setLoading] = useState(true)
  const [state, setState] = useState({
    meta: { title: '', duration: '', totalMarks: '', instructions: '' }, sections: [], pool: [],
  })
  const [format, setFormat] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [sel, setSel] = useState({ type: 'meta' })
  const [tab, setTab] = useState('page')             // mobile: page | outline | edit
  const [modalQ, setModalQ] = useState(null)         // full editor for a question
  const [adding, setAdding] = useState(null)         // section key for a new question
  const [dragId, setDragId] = useState(null)
  const [hint, setHint] = useState(null)             // drop indicator { key, index }
  const [secDrag, setSecDrag] = useState(null)
  const [zoom, setZoom] = useState(1)
  const [fit, setFit] = useState(0.5)
  const [busy, setBusy] = useState(false)

  const stateRef = useRef(state)
  const past = useRef([])
  const future = useRef([])
  const canvasRef = useRef(null)

  // ── load ──
  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api.getBatchPaper(token, batchId)
      .then(data => {
        if (cancelled) return
        const next = {
          meta: {
            title: data.title || '',
            duration: data.duration_minutes ?? '',
            totalMarks: data.total_marks ?? '',
            instructions: (data.instructions || []).join('\n'),
          },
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
        }
        stateRef.current = next
        past.current = []
        future.current = []
        setState(next)
        setFormat(data.format || null)
        setDirty(false)
      })
      .catch(err => toast(err.message || 'Unable to load the paper', 'error'))
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, batchId])

  // ── fit the A4 page to the available width (phones!) ──
  useEffect(() => {
    const el = canvasRef.current
    if (!el || typeof ResizeObserver === 'undefined') return undefined
    const measure = () => {
      const w = el.clientWidth
      if (w > 0) setFit(Math.min(1.25, Math.max(0.3, (w - 12) / PAGE_W)))
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [loading])

  // ── state with undo / redo ──
  const commit = useCallback((fn, track = true) => {
    const prev = stateRef.current
    const next = fn(prev)
    if (!next || next === prev) return
    if (track) {
      past.current.push(prev)
      if (past.current.length > 60) past.current.shift()
      future.current = []
      setDirty(true)
    }
    stateRef.current = next
    setState(next)
  }, [])

  const undo = useCallback(() => {
    const p = past.current.pop()
    if (!p) return
    future.current.push(stateRef.current)
    stateRef.current = p
    setState(p)
    setDirty(true)
  }, [])

  const redo = useCallback(() => {
    const n = future.current.pop()
    if (!n) return
    past.current.push(stateRef.current)
    stateRef.current = n
    setState(n)
    setDirty(true)
  }, [])

  useEffect(() => {
    const onKey = (e) => {
      const t = e.target
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable)) return
      if (!(e.ctrlKey || e.metaKey)) return
      const k = e.key.toLowerCase()
      if (k === 'z') { e.preventDefault(); e.shiftKey ? redo() : undo() }
      else if (k === 'y') { e.preventDefault(); redo() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [undo, redo])

  const { meta, sections, pool } = state
  const setMeta = (patch) => commit(d => ({ ...d, meta: { ...d.meta, ...patch } }))
  const updateSection = (key, patch) =>
    commit(d => ({ ...d, sections: d.sections.map(s => (s.key === key ? { ...s, ...patch } : s)) }))
  const setMarks = (key, value) =>
    commit(d => ({
      ...d,
      sections: d.sections.map(s => (s.key === key
        ? { ...s, marks: value, applyMarks: true, questions: s.questions.map(q => ({ ...q, points: Number(value) || 0 })) }
        : s)),
    }))

  const moveSection = (key, delta) =>
    commit(d => {
      const i = d.sections.findIndex(s => s.key === key)
      const j = i + delta
      if (i < 0 || j < 0 || j >= d.sections.length) return d
      const list = [...d.sections]
      ;[list[i], list[j]] = [list[j], list[i]]
      return { ...d, sections: list }
    })

  const reorderSection = (fromKey, toKey) =>
    commit(d => {
      const from = d.sections.findIndex(s => s.key === fromKey)
      const to = d.sections.findIndex(s => s.key === toKey)
      if (from < 0 || to < 0 || from === to) return d
      const list = [...d.sections]
      const [m] = list.splice(from, 1)
      list.splice(to, 0, m)
      return { ...d, sections: list }
    })

  const addSection = () => {
    const key = newKey()
    commit(d => ({
      ...d,
      sections: [...d.sections, {
        key, name: `Section ${d.sections.length + 1}`, instructions: '',
        label_prefix: defaultPrefix(d.sections.length), choice: 'all', marks: 1, applyMarks: false, questions: [],
      }],
    }))
    setSel({ type: 'section', key })
  }

  const removeSection = async (key) => {
    const sec = stateRef.current.sections.find(s => s.key === key)
    if (!sec) return
    if (stateRef.current.sections.length === 1) return toast('A paper needs at least one section', 'error')
    if (sec.questions.length && !await appConfirm(`Remove "${sec.name}"? Its ${sec.questions.length} question(s) move to "Unassigned" and are not printed.`)) return
    commit(d => ({ ...d, sections: d.sections.filter(s => s.key !== key), pool: [...d.pool, ...sec.questions] }))
    setSel({ type: 'meta' })
  }

  const moveQuestion = (qid, toKey, toIndex) => commit(d => moveQ(d, qid, toKey, toIndex))
  const nudge = (qid, delta) => {
    const f = findQ(stateRef.current, qid)
    if (!f) return
    const list = f.key === POOL ? stateRef.current.pool : stateRef.current.sections.find(s => s.key === f.key)?.questions || []
    const target = f.i + delta
    if (target < 0 || target >= list.length) return
    moveQuestion(qid, f.key, delta > 0 ? f.i + 2 : f.i - 1)
  }

  // A question saved on the server is swapped in everywhere, including the
  // undo history, so undoing a layout change never resurrects old text.
  const replaceQuestion = (updated) => {
    past.current = past.current.map(s => mapQ(s, updated))
    future.current = future.current.map(s => mapQ(s, updated))
    commit(d => mapQ(d, updated), false)
  }

  const saveForm = async (q, patch) => {
    if (q.status !== 'draft') return toast('Approved questions are locked', 'error')
    setBusy(true)
    try {
      const updated = await api.updateAiDraft(token, q.id, toPayload({ ...fromExisting(q), ...patch }))
      replaceQuestion(updated)
    } catch (err) {
      toast(err.message || 'Unable to save the question', 'error')
    } finally {
      setBusy(false)
    }
  }

  const deleteQuestion = async (q) => {
    if (!await appConfirm('Delete this question permanently?')) return
    try {
      await api.deleteAiDraft(token, q.id)
      past.current = past.current.map(s => dropQ(s, q.id))
      future.current = future.current.map(s => dropQ(s, q.id))
      commit(d => dropQ(d, q.id), false)
      setSel({ type: 'meta' })
      toast('Question deleted', 'success')
    } catch (err) {
      toast(err.message || 'Unable to delete', 'error')
    }
  }

  const duplicateQuestion = async (q) => {
    setBusy(true)
    try {
      const created = await api.addAiDraft(token, { ...toPayload(fromExisting(q)), generation_batch_id: batchId })
      commit(d => {
        const f = findQ(d, q.id)
        if (!f) return d
        const add = (list) => { const c = [...list]; c.splice(f.i + 1, 0, created); return c }
        return {
          ...d,
          sections: d.sections.map(s => (s.key === f.key ? { ...s, questions: add(s.questions), applyMarks: true } : s)),
          pool: f.key === POOL ? add(d.pool) : d.pool,
        }
      })
      setSel({ type: 'question', id: created.id })
      toast('Question duplicated', 'success')
    } catch (err) {
      toast(err.message || 'Unable to duplicate', 'error')
    } finally {
      setBusy(false)
    }
  }

  // ── save ──
  const save = async () => {
    if (sections.some(s => !s.name.trim())) return toast('Every section needs a name', 'error')
    setSaving(true)
    try {
      await api.saveBatchPaper(token, batchId, {
        title: meta.title.trim() || null,
        duration_minutes: meta.duration === '' ? null : Number(meta.duration),
        total_marks: meta.totalMarks === '' ? null : Number(meta.totalMarks),
        instructions: meta.instructions.split('\n').map(s => s.trim()).filter(Boolean),
        sections: sections.map(s => ({
          name: s.name.trim(),
          instructions: s.instructions.trim() || null,
          label_prefix: s.label_prefix.trim() || null,
          choice: s.choice,
          marks_per_question: Number(s.marks) || 0,
          apply_marks: s.applyMarks,
          question_ids: s.questions.map(q => q.id),
        })),
      })
      commit(d => ({ ...d, sections: d.sections.map(s => ({ ...s, applyMarks: false })) }), false)
      setDirty(false)
      toast('Paper saved', 'success')
    } catch (err) {
      toast(err.message || 'Unable to save', 'error')
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <Loading />

  // ── derived ──
  const totalQuestions = sections.reduce((n, s) => n + s.questions.length, 0)
  const computedMarks = sections.reduce((sum, s) => sum + answerable(s) * (Number(s.marks) || 0), 0)
  const labelFor = (s, si, qi) => `${(s.label_prefix || defaultPrefix(si)).toUpperCase()}${qi + 1}`

  const selQ = sel.type === 'question' ? findQ(state, sel.id) : null
  const selSecIndex = sel.type === 'section' ? sections.findIndex(s => s.key === sel.key) : -1
  const selSec = selSecIndex >= 0 ? sections[selSecIndex] : null
  const kind = selQ ? 'question' : selSec ? 'section' : 'meta'

  const select = (next, goEdit = false) => { setSel(next); if (goEdit) setTab('edit') }

  const scrollToSection = (key) => {
    setSel({ type: 'section', key })
    setTab('page')
    setTimeout(() => document.getElementById(`sec-${key}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60)
  }

  const partTitle = (s) => {
    const n = answerable(s)
    if (s.name.includes('(') || !n || !Number(s.marks)) return s.name
    return `${s.name} (${n} x ${num(s.marks)} = ${num(n * Number(s.marks))} Marks)`
  }

  // ── the A4 page ────────────────────────────────────────────────────────
  const renderHeader = () => {
    const f = format
    const isSel = sel.type === 'meta'
    const rows = Array.isArray(f?.header_rows) ? f.header_rows : []
    const cellLabel = (c) => (typeof c === 'string' ? c : (c?.label ?? c?.name ?? ''))
    const cellValue = (label) => {
      const v = f?.header_values?.[label]
      if (v) return v
      if (/course\s*name|subject\s*name/i.test(label)) return f?.course_name || ''
      if (/course\s*code|subject\s*code/i.test(label)) return f?.course_code || ''
      if (/duration|time/i.test(label) && meta.duration) return `${meta.duration} minutes`
      if (/marks/i.test(label)) return String(meta.totalMarks || computedMarks)
      return ''
    }
    return (
      <div
        onClick={e => { e.stopPropagation(); select({ type: 'meta' }) }}
        style={{ outline: isSel ? '2px solid #4c8dff' : '1px solid transparent', outlineOffset: 4, borderRadius: 2, textAlign: 'center' }}
      >
        {f ? (
          <>
            {f.institution && <div style={{ fontSize: 17, fontWeight: 700 }}>{f.institution}</div>}
            {f.department && <div style={{ fontSize: 13, fontWeight: 600 }}>{f.department}</div>}
            {f.test_title && <div style={{ fontSize: 13, fontWeight: 700, marginTop: 2 }}>{f.test_title}</div>}
            {rows.length > 0 && (
              <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 8, fontSize: 12, textAlign: 'left' }}>
                <tbody>
                  {rows.map((row, ri) => (
                    <tr key={ri}>
                      {(Array.isArray(row) ? row : [row]).map((c, ci) => {
                        const label = cellLabel(c)
                        return (
                          <td key={ci} style={{ border: '1px solid #999', padding: '3px 6px' }}>
                            <b>{label}</b>{label ? ': ' : ''}{cellValue(label)}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {f.answer_instruction && <div style={{ fontWeight: 700, marginTop: 8, fontSize: 12 }}>{f.answer_instruction}</div>}
          </>
        ) : (
          <>
            <InlineText
              value={meta.title}
              onCommit={v => setMeta({ title: v })}
              placeholder="Paper title"
              style={{ fontSize: 20, fontWeight: 700, display: 'block' }}
            />
            <div style={{ fontSize: 12, marginTop: 4 }}>
              {meta.duration ? `Time allowed: ${meta.duration} minutes` : ''}
              {meta.duration ? '  |  ' : ''}
              Maximum marks: {meta.totalMarks || computedMarks}
            </div>
          </>
        )}
        {meta.instructions.trim() && (
          <div style={{ textAlign: 'left', marginTop: 10, fontSize: 12 }}>
            <b>General instructions</b>
            <ol style={{ margin: '2px 0 0 18px', padding: 0 }}>
              {meta.instructions.split('\n').filter(l => l.trim()).map((l, i) => <li key={i}>{l}</li>)}
            </ol>
          </div>
        )}
        <hr style={{ border: 0, borderTop: '1.5px solid #111', margin: '10px 0 0' }} />
      </div>
    )
  }

  const renderQuestion = (s, si, q, qi) => {
    const isSel = sel.type === 'question' && sel.id === q.id
    const editable = q.status === 'draft'
    const rich = looksRich(q.text)
    const isChoice = q.question_type === 'multiple_choice' || q.question_type === 'multiple_select'
    return (
      <div key={q.id}>
        {hint && hint.key === s.key && hint.index === qi && dragId != null && (
          <div style={{ height: 3, background: '#4c8dff', borderRadius: 2, margin: '2px 0' }} />
        )}
        {s.choice === 'either_or' && qi % 2 === 1 && (
          <div style={{ textAlign: 'center', fontWeight: 700, margin: '4px 0' }}>(OR)</div>
        )}
        <div
          draggable
          onDragStart={() => setDragId(q.id)}
          onDragEnd={() => { setDragId(null); setHint(null) }}
          onDragOver={e => {
            e.preventDefault(); e.stopPropagation()
            const r = e.currentTarget.getBoundingClientRect()
            setHint({ key: s.key, index: qi + (e.clientY > r.top + r.height / 2 ? 1 : 0) })
          }}
          onDrop={e => {
            e.preventDefault(); e.stopPropagation()
            if (dragId != null && hint) moveQuestion(dragId, hint.key, hint.index)
            setDragId(null); setHint(null)
          }}
          onClick={e => { e.stopPropagation(); select({ type: 'question', id: q.id }) }}
          style={{
            margin: '6px 0', padding: '4px 6px', borderRadius: 3, cursor: 'pointer',
            outline: isSel ? '2px solid #4c8dff' : '1px solid transparent', outlineOffset: 1,
            background: isSel ? 'rgba(76,141,255,0.06)' : 'transparent',
            opacity: dragId === q.id ? 0.4 : 1,
          }}
        >
          <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
            <b style={{ flexShrink: 0, minWidth: 26 }}>{labelFor(s, si, qi)}.</b>
            <div style={{ flex: 1, minWidth: 0 }}>
              <InlineText
                multiline
                value={q.text}
                disabled={!editable}
                onRich={rich ? () => setModalQ(q) : undefined}
                onCommit={v => { if (plain(v)) saveForm(q, { text: v.trim() }); else toast('Question text can\u2019t be empty', 'error') }}
                view={<QuestionText text={q.text} />}
              />
              {TYPE_HINT[q.question_type] && (
                <span style={{ fontSize: 11, fontStyle: 'italic', marginLeft: 6, color: '#555' }}>{TYPE_HINT[q.question_type]}</span>
              )}
              {isChoice && (
                <div style={{ marginTop: 4 }}>
                  {(q.options || []).map((opt, i) => (
                    <div key={i} style={{ display: 'flex', gap: 6, margin: '1px 0' }}>
                      <span style={{ flexShrink: 0 }}>({KEYS[i] || i + 1})</span>
                      <InlineText
                        value={opt}
                        disabled={!editable}
                        onCommit={v => saveForm(q, { options: (q.options || []).map((o, j) => (j === i ? v : o)) })}
                        view={renderMathText(opt, `pg-${q.id}-${i}`)}
                        style={{ flex: 1 }}
                      />
                    </div>
                  ))}
                </div>
              )}
              {q.question_type === 'true_false' && (
                <div style={{ marginTop: 4 }}>(A) True &nbsp;&nbsp; (B) False</div>
              )}
              {q.question_type === 'matching' && q.matching_data?.left?.length > 0 && (
                <table style={{ borderCollapse: 'collapse', marginTop: 4, fontSize: 12 }}>
                  <tbody>
                    {q.matching_data.left.map((l, i) => (
                      <tr key={i}>
                        <td style={{ border: '1px solid #999', padding: '3px 10px', lineHeight: 1.7 }}>{i + 1}. {renderMathText(l, `pg-${q.id}-ml-${i}`)}</td>
                        <td style={{ border: '1px solid #999', padding: '3px 10px', lineHeight: 1.7 }}>{KEYS[i]}. {renderMathText(q.matching_data.right?.[i] ?? '', `pg-${q.id}-mr-${i}`)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {q.question_type === 'short_answer' && <div style={{ marginTop: 6 }}>Ans: ____________________</div>}
            </div>
            <span style={{ flexShrink: 0, fontSize: 12 }}>[{num(q.points ?? 1)}]</span>
          </div>
        </div>
      </div>
    )
  }

  const renderSection = (s, si) => {
    const isSel = sel.type === 'section' && sel.key === s.key
    const n = answerable(s)
    return (
      <div
        id={`sec-${s.key}`}
        key={s.key}
        onClick={e => { e.stopPropagation(); select({ type: 'section', key: s.key }) }}
        onDragOver={e => e.preventDefault()}
        onDrop={e => {
          e.preventDefault()
          if (dragId != null) moveQuestion(dragId, s.key, hint && hint.key === s.key ? hint.index : null)
          setDragId(null); setHint(null)
        }}
        style={{ marginTop: 16, outline: isSel ? '2px solid #4c8dff' : '1px solid transparent', outlineOffset: 4, borderRadius: 3 }}
      >
        <div style={{ textAlign: format ? 'center' : 'left', fontWeight: 700, fontSize: 14, borderBottom: format ? 'none' : '1px solid #333', paddingBottom: 2 }}>
          <InlineText
            value={s.name}
            onCommit={v => updateSection(s.key, { name: v })}
            view={partTitle(s)}
            placeholder="Section name"
          />
        </div>
        {!format && (
          <div style={{ fontSize: 11, fontStyle: 'italic', color: '#444', marginTop: 2 }}>
            {s.choice === 'either_or' && s.questions.length > 1
              ? `${s.questions.length} questions in ${n} either/or pair${n === 1 ? '' : 's'} \u2014 answer one from each pair`
              : `${s.questions.length} question${s.questions.length === 1 ? '' : 's'}`}
            {' \u00b7 '}{num(s.marks)} mark{Number(s.marks) === 1 ? '' : 's'} each
          </div>
        )}
        {s.instructions && <div style={{ fontSize: 11, fontStyle: 'italic', marginTop: 2 }}>{s.instructions}</div>}

        {s.questions.length === 0 && (
          <div style={{ margin: '10px 0', padding: 14, border: '1px dashed #aaa', textAlign: 'center', fontSize: 12, color: '#777' }}>
            No questions yet \u2014 tap &ldquo;+ Question&rdquo; to add one{dragId != null ? ', or drop one here' : ''}.
          </div>
        )}
        {s.questions.map((q, qi) => renderQuestion(s, si, q, qi))}
        {hint && hint.key === s.key && hint.index === s.questions.length && dragId != null && s.questions.length > 0 && (
          <div style={{ height: 3, background: '#4c8dff', borderRadius: 2, margin: '2px 0' }} />
        )}
      </div>
    )
  }

  // ── properties panel ────────────────────────────────────────────────────
  const moveSelect = (qid, fromKey) => (
    <NativeSelect
      className="input"
      value=""
      onChange={e => { if (e.target.value) moveQuestion(qid, e.target.value, null) }}
    >
      <option value="">Move to another section…</option>
      {sections.filter(s => s.key !== fromKey).map(s => <option key={s.key} value={s.key}>{s.name || 'Untitled section'}</option>)}
      {fromKey !== POOL && <option value={POOL}>Unassigned (not printed)</option>}
    </NativeSelect>
  )

  const renderProps = () => {
    if (kind === 'question') {
      const { q, key: fromKey } = selQ
      const si = sections.findIndex(s => s.key === fromKey)
      const s = sections[si]
      const editable = q.status === 'draft'
      const rich = looksRich(q.text)
      const isChoice = q.question_type === 'multiple_choice' || q.question_type === 'multiple_select'
      const isCorrect = (i) => (q.question_type === 'multiple_choice' || q.question_type === 'true_false'
        ? q.correct_option === i
        : (q.correct_options || []).includes(i))
      const setCorrect = (i) => {
        if (q.question_type === 'multiple_select') {
          const has = (q.correct_options || []).includes(i)
          saveForm(q, { correct_options: has ? q.correct_options.filter(x => x !== i) : [...(q.correct_options || []), i].sort((a, b) => a - b) })
        } else saveForm(q, { correct_option: i })
      }
      return (
        <>
          <PanelTitle>Question {s ? labelFor(s, si, selQ.i) : '(unassigned)'} · {questionTypeLabel(q.question_type)}{!editable ? ' · approved (locked)' : ''}</PanelTitle>
          <div className="flex flex-col gap-3">
            <Field label="Question text">
              {rich ? (
                <div className="text-xs text-white/50">
                  This question has formatting (math, bold, images…). Use the full editor to change it.
                </div>
              ) : (
                <CommitField multiline value={q.text} disabled={!editable || busy} onCommit={v => { if (plain(v)) saveForm(q, { text: v.trim() }); else toast('Question text can\u2019t be empty', 'error') }} />
              )}
            </Field>

            {isChoice && (
              <Field label="Options">
                <div className="flex flex-col gap-2">
                  {(q.options || []).map((opt, i) => (
                    <div key={i} className="flex items-center gap-2">
                      <button
                        type="button"
                        className={`btn btn-sm ${isCorrect(i) ? 'btn-primary' : 'btn-ghost'}`}
                        title={isCorrect(i) ? 'Correct answer' : 'Mark as correct'}
                        disabled={!editable || busy}
                        onClick={() => setCorrect(i)}
                      >{q.question_type === 'multiple_select' && isCorrect(i) ? '✓' : KEYS[i]}</button>
                      <CommitField
                        value={opt}
                        disabled={!editable || busy}
                        onCommit={v => saveForm(q, { options: q.options.map((o, j) => (j === i ? v : o)) })}
                        style={{ flex: 1 }}
                      />
                    </div>
                  ))}
                </div>
                <div className="text-xs text-white/40 mt-1">Tap the letter to mark the correct answer.</div>
              </Field>
            )}

            {q.question_type === 'true_false' && (
              <Field label="Correct answer">
                <div className="flex gap-2">
                  {['True', 'False'].map((label, i) => (
                    <button key={label} type="button" className={`btn btn-sm ${isCorrect(i) ? 'btn-primary' : 'btn-ghost'}`} disabled={!editable || busy} onClick={() => setCorrect(i)}>{label}</button>
                  ))}
                </div>
              </Field>
            )}

            <Field label="Marks">
              <CommitField type="number" min={0} step={0.5} value={String(q.points ?? 1)} disabled={!editable || busy} onCommit={v => saveForm(q, { points: v })} />
            </Field>

            <div className="grid grid-cols-2 gap-2">
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => nudge(q.id, -1)}>↑ Move up</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => nudge(q.id, 1)}>↓ Move down</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setModalQ(q)} disabled={!editable}>✎ Full editor</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => duplicateQuestion(q)} disabled={busy}>⧉ Duplicate</button>
            </div>
            {moveSelect(q.id, fromKey)}
            <button type="button" className="btn btn-danger btn-sm" onClick={() => deleteQuestion(q)} disabled={!editable}>Delete question</button>
          </div>
        </>
      )
    }

    if (kind === 'section') {
      const s = selSec
      const si = selSecIndex
      return (
        <>
          <PanelTitle>Section</PanelTitle>
          <div className="flex flex-col gap-3">
            <Field label="Section name">
              <input className="input" value={s.name} onChange={e => updateSection(s.key, { name: e.target.value })} />
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="Letter (B → B1, B2…)">
                <input className="input" maxLength={3} value={s.label_prefix} onChange={e => updateSection(s.key, { label_prefix: e.target.value.toUpperCase() })} />
              </Field>
              <Field label="Marks each">
                <input className="input" type="number" min={0} step={0.5} value={s.marks} onChange={e => setMarks(s.key, e.target.value)} />
              </Field>
            </div>
            <Field label="Students answer">
              <div className="grid grid-cols-2 gap-2">
                <button type="button" className={`btn btn-sm ${s.choice === 'all' ? 'btn-primary' : 'btn-ghost'}`} onClick={() => updateSection(s.key, { choice: 'all' })}>All questions</button>
                <button type="button" className={`btn btn-sm ${s.choice === 'either_or' ? 'btn-primary' : 'btn-ghost'}`} onClick={() => updateSection(s.key, { choice: 'either_or' })}>Either / OR pairs</button>
              </div>
              {s.choice === 'either_or' && (
                <div className="text-xs text-white/45 mt-1">
                  {s.questions.length} generated → students answer {answerable(s)}: {labelFor(s, si, 0)} (OR) {labelFor(s, si, 1)}, …
                </div>
              )}
            </Field>
            <Field label="Instructions (optional)">
              <input className="input" value={s.instructions} onChange={e => updateSection(s.key, { instructions: e.target.value })} placeholder="e.g. Answer any one from each pair." />
            </Field>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(s.key)}>+ Add question to this section</button>
            <div className="grid grid-cols-2 gap-2">
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => moveSection(s.key, -1)} disabled={si === 0}>↑ Move up</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => moveSection(s.key, 1)} disabled={si === sections.length - 1}>↓ Move down</button>
            </div>
            <button type="button" className="btn btn-danger btn-sm" onClick={() => removeSection(s.key)}>Remove section</button>
          </div>
        </>
      )
    }

    return (
      <>
        <PanelTitle>Paper details</PanelTitle>
        <div className="flex flex-col gap-3">
          {!format && (
            <Field label="Paper title">
              <input className="input" value={meta.title} onChange={e => setMeta({ title: e.target.value })} />
            </Field>
          )}
          <div className="grid grid-cols-2 gap-2">
            <Field label="Duration (min)">
              <input className="input" type="number" min={1} value={meta.duration} onChange={e => setMeta({ duration: e.target.value })} />
            </Field>
            <Field label={`Total marks (auto ${computedMarks})`}>
              <input className="input" type="number" min={0} value={meta.totalMarks} onChange={e => setMeta({ totalMarks: e.target.value })} placeholder={String(computedMarks)} />
            </Field>
          </div>
          <Field label="General instructions (one per line)">
            <textarea className="input" rows={5} value={meta.instructions} onChange={e => setMeta({ instructions: e.target.value })} />
          </Field>
          {format && <div className="text-xs text-white/40">The college header comes from the exam pattern this paper was generated from.</div>}
          <div className="text-xs text-white/40">Tap a section or a question on the page to edit it.</div>
        </div>
      </>
    )
  }

  // ── outline panel ───────────────────────────────────────────────────────
  const renderOutline = () => (
    <>
      <PanelTitle>Sections · {totalQuestions} questions · {computedMarks} marks</PanelTitle>
      <div className="flex flex-col gap-2">
        {sections.map((s, si) => {
          const active = sel.type === 'section' && sel.key === s.key
          return (
            <div
              key={s.key}
              draggable
              onDragStart={() => setSecDrag(s.key)}
              onDragEnd={() => setSecDrag(null)}
              onDragOver={e => e.preventDefault()}
              onDrop={e => { e.preventDefault(); if (secDrag) reorderSection(secDrag, s.key); setSecDrag(null) }}
              className="card"
              style={{
                padding: '0.65rem 0.75rem', cursor: 'pointer',
                borderColor: active ? 'var(--accent)' : undefined,
              }}
              onClick={() => scrollToSection(s.key)}
            >
              <div className="flex items-center gap-2">
                <span className="badge badge-gray" style={{ fontWeight: 700 }}>{(s.label_prefix || defaultPrefix(si)).toUpperCase()}</span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div className="truncate" style={{ fontWeight: 600, fontSize: '0.85rem' }}>{s.name || 'Untitled section'}</div>
                  <div className="text-xs text-white/40">
                    {s.questions.length} question{s.questions.length === 1 ? '' : 's'}
                    {s.choice === 'either_or' ? ' · OR pairs' : ''} · {num(answerable(s) * (Number(s.marks) || 0))} marks
                  </div>
                </div>
                <div className="flex gap-1" onClick={e => e.stopPropagation()}>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => moveSection(s.key, -1)} disabled={si === 0} title="Move up">↑</button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => moveSection(s.key, 1)} disabled={si === sections.length - 1} title="Move down">↓</button>
                </div>
              </div>
            </div>
          )
        })}
      </div>
      <button type="button" className="btn btn-ghost btn-sm mt-3" onClick={addSection} style={{ width: '100%' }}>+ Add section</button>

      {pool.length > 0 && (
        <div className="mt-4">
          <PanelTitle>Unassigned · {pool.length} (not printed)</PanelTitle>
          <div className="flex flex-col gap-2">
            {pool.map(q => (
              <div
                key={q.id}
                className="card"
                draggable
                onDragStart={() => setDragId(q.id)}
                onDragEnd={() => { setDragId(null); setHint(null) }}
                style={{ padding: '0.6rem 0.7rem', borderStyle: 'dashed' }}
              >
                <div className="text-xs text-white/70" style={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{plain(q.text) || '(empty question)'}</div>
                <div className="flex gap-2 mt-2">
                  <div style={{ flex: 1 }}>{moveSelect(q.id, POOL)}</div>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => deleteQuestion(q)} disabled={q.status !== 'draft'} title="Delete"><EmojiIcon value="🗑" /></button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  )

  // ── context action strip (under the top bar) ────────────────────────────
  const renderActions = () => {
    if (kind === 'question') {
      const { q } = selQ
      const editable = q.status === 'draft'
      return (
        <>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => nudge(q.id, -1)}>↑</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => nudge(q.id, 1)}>↓</button>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setTab('edit')}>✎ Edit</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setModalQ(q)} disabled={!editable}>Full editor</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => duplicateQuestion(q)} disabled={busy}>⧉</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => deleteQuestion(q)} disabled={!editable}><EmojiIcon value="🗑" /></button>
        </>
      )
    }
    if (kind === 'section') {
      return (
        <>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => moveSection(selSec.key, -1)} disabled={selSecIndex === 0}>↑</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => moveSection(selSec.key, 1)} disabled={selSecIndex === sections.length - 1}>↓</button>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setTab('edit')}>✎ Edit</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAdding(selSec.key)}>+ Question</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeSection(selSec.key)}><EmojiIcon value="🗑" /></button>
        </>
      )
    }
    return (
      <>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setTab('edit')}>✎ Paper details</button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={addSection}>+ Section</button>
      </>
    )
  }

  const pageZoom = fit * zoom
  const tabBtn = (id, label) => (
    <button type="button" className={`btn btn-sm ${tab === id ? 'btn-primary' : 'btn-ghost'}`} onClick={() => setTab(id)}>{label}</button>
  )

  return (
    <div className="flex flex-col gap-3">
      {/* top bar */}
      <div className="card" style={{ padding: '0.65rem 0.75rem', position: 'sticky', top: 0, zIndex: 20 }}>
        <div className="flex items-center gap-2">
          <button type="button" className="btn btn-ghost btn-sm" onClick={async () => {
            if (dirty && !await appConfirm('You have unsaved layout changes. Leave without saving?')) return
            onClose()
          }}>←</button>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="truncate" style={{ fontWeight: 700, fontSize: '0.9rem' }}>{meta.title || 'Preview & edit paper'}</div>
            <div className="text-xs text-white/40">{dirty ? 'Unsaved changes' : 'All changes saved'}</div>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={undo} disabled={!past.current.length} title="Undo (Ctrl+Z)">↶</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={redo} disabled={!future.current.length} title="Redo (Ctrl+Y)">↷</button>
          <button type="button" className="btn btn-primary btn-sm" onClick={save} disabled={saving || !dirty}>
            {saving ? <Spinner sm /> : 'Save'}
          </button>
        </div>

        <div className="scroll-row mt-2" style={{ alignItems: 'center' }}>
          {renderActions()}
          <span style={{ width: 1, alignSelf: 'stretch', background: 'var(--border)' }} />
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setZoom(z => Math.max(0.5, +(z - 0.1).toFixed(2)))}>−</button>
          <span className="text-xs text-white/50" style={{ minWidth: 38, textAlign: 'center' }}>{Math.round(pageZoom * 100)}%</span>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setZoom(z => Math.min(2, +(z + 0.1).toFixed(2)))}>+</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setZoom(1)}>Fit</button>
          <span style={{ width: 1, alignSelf: 'stretch', background: 'var(--border)' }} />
          {exportButtons}
        </div>
        {dirty && <p className="text-xs text-white/40 mt-1">Save before downloading so the file matches this page.</p>}

        <div className="grid grid-cols-3 gap-2 mt-2 lg:hidden">
          {tabBtn('page', 'Page')}
          {tabBtn('outline', '☰ Outline')}
          {tabBtn('edit', '✎ Edit')}
        </div>
      </div>

      {/* workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-[240px_minmax(0,1fr)_300px] gap-3 items-start">
        <aside className={`${tab === 'outline' ? 'block' : 'hidden'} lg:block card`} style={{ padding: '0.75rem' }}>
          {renderOutline()}
        </aside>

        <main
          ref={canvasRef}
          className={`${tab === 'page' ? 'block' : 'hidden'} lg:block`}
          style={{ background: 'var(--bg3)', borderRadius: 16, padding: '0.5rem', overflow: 'auto', minWidth: 0 }}
          onClick={() => setSel({ type: 'meta' })}
        >
          <style>{`.pe-page, .pe-page * { color: #111; }
.pe-page table td { color: #111; }
.pe-page img { max-width: 100%; }`}</style>
          <div style={{ width: PAGE_W * pageZoom, minHeight: 1123 * pageZoom, margin: '0 auto' }}>
            <div
              className="pe-page"
              style={{
                width: PAGE_W, minHeight: 1123, background: '#fff', padding: '48px 56px',
                boxShadow: '0 6px 28px rgba(0,0,0,0.35)', fontFamily: '"Times New Roman", Georgia, serif',
                fontSize: 13, lineHeight: 1.45, boxSizing: 'border-box',
                transform: `scale(${pageZoom})`, transformOrigin: 'top left',
              }}
            >
              {renderHeader()}
              {sections.map((s, si) => renderSection(s, si))}
              <div style={{ marginTop: 24, textAlign: 'center', fontSize: 11, color: '#777' }}>
                — End of paper · (Preview is one continuous page; the PDF/Word file adds page breaks.)
              </div>
            </div>
          </div>
        </main>

        <aside className={`${tab === 'edit' ? 'block' : 'hidden'} lg:block card`} style={{ padding: '0.75rem' }}>
          {renderProps()}
        </aside>
      </div>

      {/* full question editor */}
      {modalQ && (
        <Modal title="Edit question" onClose={() => setModalQ(null)}>
          <QuestionEditor
            initial={modalQ}
            toast={toast}
            onCancel={() => setModalQ(null)}
            onSubmit={async (payload) => {
              const updated = await api.updateAiDraft(token, modalQ.id, payload)
              replaceQuestion(updated)
              setModalQ(null)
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
              commit(d => ({
                ...d,
                sections: d.sections.map(s => (s.key === key ? { ...s, questions: [...s.questions, created], applyMarks: true } : s)),
              }))
              setSel({ type: 'question', id: created.id })
              setAdding(null)
              toast('Question added', 'success')
            }}
          />
        </Modal>
      )}
    </div>
  )
}
