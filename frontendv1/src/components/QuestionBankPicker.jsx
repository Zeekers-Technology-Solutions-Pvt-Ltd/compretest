'use client'

import { useEffect, useState } from 'react'
import { api } from '../api'
import { Modal, Spinner, Select, Loading } from './Shared'
import { questionTypeLabel, QUESTION_TYPES } from './QuestionEditor'
import { MathText } from './QuestionText'

// Plain-text preview of a question body (rich-text HTML stripped), cut at a
// word boundary so a math token like x^(n+1) or sqrt(x) is never sliced in half.
const previewText = (html, max = 220) => {
  const text = (html || '').replace(/<[^>]*>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim()
  if (text.length <= max) return text
  const cut = text.slice(0, max)
  const lastSpace = cut.lastIndexOf(' ')
  return `${cut.slice(0, lastSpace > max * 0.6 ? lastSpace : max)}\u2026`
}

const DIFFICULTIES = ['easy', 'medium', 'hard']
const PAGE_SIZE = 20

// ─────────────────────────────────────────────────────────────────────────
// "Add from Question Bank" — lets a Test Editor pull in existing questions
// (from any quiz, or created directly in the bank) instead of retyping
// them. Backed by GET /admin/question-bank + POST .../link (see
// app/routers/admin.py's Question Bank section / app/services/question_bank.py).
// Linking is idempotent server-side, but this also hides questions already
// on the quiz (via `existingIds`) so the list only ever shows things that
// are actually addable.
// ─────────────────────────────────────────────────────────────────────────
export default function QuestionBankPicker({ quizId, existingIds, token, toast, onClose, onAdded }) {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [questionType, setQuestionType] = useState('')
  const [difficulty, setDifficulty] = useState('')
  const [offset, setOffset] = useState(0)
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState(() => new Set())
  const [adding, setAdding] = useState(false)

  const load = async () => {
    setLoading(true)
    try {
      const params = new URLSearchParams()
      if (search.trim()) params.set('search', search.trim())
      if (category) params.set('category', category)
      if (questionType) params.set('question_type', questionType)
      if (difficulty) params.set('difficulty', difficulty)
      params.set('limit', String(PAGE_SIZE))
      params.set('offset', String(offset))
      const data = await api.questionBank(token, `?${params}`)
      setItems(data)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  // Debounced reload on any filter change; offset resets to page 1 first.
  useEffect(() => { setOffset(0) }, [search, category, questionType, difficulty])
  useEffect(() => {
    const t = setTimeout(load, search ? 300 : 0)
    return () => clearTimeout(t)
  }, [search, category, questionType, difficulty, offset])

  const existing = existingIds instanceof Set ? existingIds : new Set(existingIds || [])
  const addable = items.filter(q => !existing.has(q.id))

  const toggle = (id) => setSelected(s => {
    const next = new Set(s)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  const addSelected = async () => {
    if (selected.size === 0) return
    setAdding(true)
    let failed = 0
    for (const id of selected) {
      try { await api.linkQuestionToQuiz(token, quizId, id) }
      catch { failed += 1 }
    }
    setAdding(false)
    if (failed) toast(`Added ${selected.size - failed} question(s), ${failed} failed`, failed === selected.size ? 'error' : 'success')
    else toast(`Added ${selected.size} question${selected.size === 1 ? '' : 's'} to this quiz`, 'success')
    onAdded()
  }

  return (
    <Modal title="Add from Question Bank" onClose={onClose} size="wide">
      <div className="flex flex-col gap-3">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:[grid-template-columns:2fr_1fr_1fr_1fr]" style={{ gap: '0.6rem' }}>
          <div className="input-group">
            <label className="input-label">Search</label>
            <input className="input" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search question text…" />
          </div>
          <div className="input-group">
            <label className="input-label">Category</label>
            <input className="input" value={category} onChange={e => setCategory(e.target.value)} placeholder="Any" />
          </div>
          <Select label="Type" value={questionType} onChange={setQuestionType}
            options={[{ value: '', label: 'Any type' }, ...QUESTION_TYPES.map(t => ({ value: t.value, label: t.label }))]} />
          <Select label="Difficulty" value={difficulty} onChange={setDifficulty}
            options={[{ value: '', label: 'Any' }, ...DIFFICULTIES.map(d => ({ value: d, label: d[0].toUpperCase() + d.slice(1) }))]} />
        </div>

        {loading ? <Loading /> : addable.length === 0
          ? <div style={{ textAlign: 'center', padding: '2.5rem', color: 'var(--text3)' }}>
              {items.length > 0 ? 'Every matching question is already on this quiz.' : 'No questions match these filters.'}
            </div>
          : <div className="table-wrap" style={{ maxHeight: '48vh', overflowY: 'auto' }}>
              <table>
                <thead><tr><th style={{ width: 32 }} /><th>Question</th><th>Type</th><th>Category</th><th>Difficulty</th><th>Points</th></tr></thead>
                <tbody>
                  {addable.map(q => (
                    <tr key={q.id} style={{ cursor: 'pointer' }} onClick={() => toggle(q.id)}>
                      <td><input type="checkbox" checked={selected.has(q.id)} onChange={() => toggle(q.id)} onClick={e => e.stopPropagation()} /></td>
                      <td style={{ maxWidth: 420, minWidth: 220, lineHeight: 1.8, whiteSpace: 'normal', overflowWrap: 'anywhere' }}>
                        {previewText(q.text) ? <MathText text={previewText(q.text)} /> : <em>(empty)</em>}
                      </td>
                      <td><span className="badge badge-gray" style={{ fontSize: '0.68rem' }}>{questionTypeLabel(q.question_type)}</span></td>
                      <td style={{ fontSize: '0.8rem', color: 'var(--text3)' }}>{q.category || '—'}</td>
                      <td style={{ fontSize: '0.8rem', color: 'var(--text3)' }}>{q.difficulty || '—'}</td>
                      <td style={{ fontSize: '0.8rem' }}>{q.points}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
        }

        <div className="flex flex-wrap justify-between items-center gap-3" style={{ paddingTop: '0.25rem' }}>
          <div className="flex gap-2">
            <button className="btn btn-ghost btn-sm" disabled={offset === 0} onClick={() => setOffset(o => Math.max(0, o - PAGE_SIZE))}>← Prev</button>
            <button className="btn btn-ghost btn-sm" disabled={items.length < PAGE_SIZE} onClick={() => setOffset(o => o + PAGE_SIZE)}>Next →</button>
          </div>
          <div className="flex flex-wrap gap-2 items-center">
            <span style={{ fontSize: '0.8rem', color: 'var(--text3)' }}>{selected.size} selected</span>
            <button className="btn btn-ghost" onClick={onClose}>Close</button>
            <button className="btn btn-primary" disabled={selected.size === 0 || adding} onClick={addSelected}>
              {adding ? <Spinner sm /> : `Add ${selected.size || ''} to quiz`}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  )
}
