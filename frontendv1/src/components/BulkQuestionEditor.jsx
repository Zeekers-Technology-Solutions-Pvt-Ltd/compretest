'use client'

import { useState } from 'react'
import { api } from '../api'
import { Modal, Spinner, Select } from './Shared'
import { fromExisting, toPayload, isSurveyQuestion } from './QuestionEditor'

const DIFFICULTIES = ['easy', 'medium', 'hard']

// ─────────────────────────────────────────────────────────────────────────
// Bulk-edit a set of Question Bank rows in one pass. There is no bulk PUT
// on the backend — PUT /admin/questions/{id} takes a full QuestionCreate
// body per question (see app/routers/admin.py: update_question does
// `for field, value in data.model_dump().items(): setattr(q, field, value)`,
// i.e. a full replace, not a patch) — so this reads each selected
// question's existing values via fromExisting(), overlays only the fields
// the admin explicitly turned on below, and re-sends the full payload via
// toPayload(). Fields left off just carry the question's current value
// through unchanged.
//
// Points are skipped for survey-tagged questions (see QuestionEditor's
// SURVEY_TAG) — those are pinned to 0 so the question stays unscored, and
// bulk-setting a nonzero value here would silently turn them into scored
// questions the admin didn't ask to change.
// ─────────────────────────────────────────────────────────────────────────
export default function BulkQuestionEditor({ questions, token, toast, onClose, onSaved }) {
  const [applyCategory, setApplyCategory] = useState(false)
  const [category, setCategory] = useState('')
  const [applyDifficulty, setApplyDifficulty] = useState(false)
  const [difficulty, setDifficulty] = useState('medium')
  const [applyActive, setApplyActive] = useState(false)
  const [isActive, setIsActive] = useState(true)
  const [applyPoints, setApplyPoints] = useState(false)
  const [points, setPoints] = useState(1)
  const [applyTag, setApplyTag] = useState(false)
  const [tag, setTag] = useState('')

  const [running, setRunning] = useState(false)
  const [done, setDone] = useState(0)
  const [errors, setErrors] = useState([])

  const anyChangeSelected = applyCategory || applyDifficulty || applyActive || applyPoints || (applyTag && tag.trim())
  const surveyCount = questions.filter(isSurveyQuestion).length

  const run = async () => {
    if (!anyChangeSelected) return
    setRunning(true)
    setDone(0)
    const failures = []
    for (const q of questions) {
      try {
        const form = fromExisting(q)
        if (applyCategory) form.category = category.trim()
        if (applyDifficulty) form.difficulty = difficulty
        if (applyActive) form.is_active = isActive
        if (applyPoints && !form.is_survey) form.points = points
        if (applyTag && tag.trim() && !form.tags.includes(tag.trim())) form.tags = [...form.tags, tag.trim()]
        await api.updateQuestion(token, q.id, toPayload(form))
      } catch (e) {
        failures.push({ id: q.id, error: e.message })
      } finally {
        setDone(d => d + 1)
      }
    }
    setRunning(false)
    setErrors(failures)
    if (failures.length === 0) {
      toast(`Updated ${questions.length} question${questions.length === 1 ? '' : 's'}`, 'success')
      onSaved()
    } else {
      toast(`Updated ${questions.length - failures.length}/${questions.length} — ${failures.length} failed`, 'error')
    }
  }

  return (
    <Modal title={`Bulk edit ${questions.length} question${questions.length === 1 ? '' : 's'}`} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <div style={{ fontSize: '0.82rem', color: 'var(--text3)' }}>
          Turn on only the fields you want to change. Anything left off keeps each question's current value.
          {surveyCount > 0 && (
            <> {surveyCount} of these {surveyCount === 1 ? 'is' : 'are'} survey question{surveyCount === 1 ? '' : 's'} — points won't be changed for {surveyCount === 1 ? 'it' : 'them'}.</>
          )}
        </div>

        <div className="flex flex-col gap-3">
          <label className="question-editor-check" style={{ alignItems: 'flex-start' }}>
            <input type="checkbox" checked={applyCategory} onChange={e => setApplyCategory(e.target.checked)} />
            <div style={{ flex: 1 }}>
              <div style={{ marginBottom: '0.35rem' }}>Set category</div>
              <input className="input" value={category} onChange={e => setCategory(e.target.value)} placeholder="e.g. Programming / Loops" disabled={!applyCategory} />
            </div>
          </label>

          <label className="question-editor-check" style={{ alignItems: 'flex-start' }}>
            <input type="checkbox" checked={applyDifficulty} onChange={e => setApplyDifficulty(e.target.checked)} />
            <div style={{ flex: 1 }}>
              <div style={{ marginBottom: '0.35rem' }}>Set difficulty</div>
              <Select value={difficulty} onChange={setDifficulty} disabled={!applyDifficulty}
                options={DIFFICULTIES.map(d => ({ value: d, label: d[0].toUpperCase() + d.slice(1) }))} />
            </div>
          </label>

          <label className="question-editor-check" style={{ alignItems: 'flex-start' }}>
            <input type="checkbox" checked={applyActive} onChange={e => setApplyActive(e.target.checked)} />
            <div style={{ flex: 1 }}>
              <div style={{ marginBottom: '0.35rem' }}>Set active status</div>
              <Select value={String(isActive)} onChange={v => setIsActive(v === 'true')} disabled={!applyActive}
                options={[{ value: 'true', label: 'Active' }, { value: 'false', label: 'Inactive' }]} />
            </div>
          </label>

          <label className="question-editor-check" style={{ alignItems: 'flex-start' }}>
            <input type="checkbox" checked={applyPoints} onChange={e => setApplyPoints(e.target.checked)} />
            <div style={{ flex: 1 }}>
              <div style={{ marginBottom: '0.35rem' }}>Set points</div>
              <input className="input" type="number" min="0" step="0.5" value={points} onChange={e => setPoints(Number(e.target.value))} disabled={!applyPoints} />
            </div>
          </label>

          <label className="question-editor-check" style={{ alignItems: 'flex-start' }}>
            <input type="checkbox" checked={applyTag} onChange={e => setApplyTag(e.target.checked)} />
            <div style={{ flex: 1 }}>
              <div style={{ marginBottom: '0.35rem' }}>Add tag (kept alongside existing tags)</div>
              <input className="input" value={tag} onChange={e => setTag(e.target.value)} placeholder="e.g. reviewed-2026" disabled={!applyTag} />
            </div>
          </label>
        </div>

        {running && (
          <div style={{ fontSize: '0.82rem', color: 'var(--text3)' }}>Updating {done}/{questions.length}…</div>
        )}

        {errors.length > 0 && (
          <div className="card" style={{ borderColor: 'rgba(248,113,113,0.35)', padding: '0.75rem' }}>
            <div style={{ fontWeight: 700, marginBottom: '0.5rem', fontSize: '0.85rem' }}>{errors.length} question(s) failed</div>
            {errors.map(err => (
              <div key={err.id} style={{ fontSize: '0.78rem', color: 'var(--text3)' }}>#{err.id}: {err.error}</div>
            ))}
          </div>
        )}

        <div className="flex justify-end gap-3">
          <button className="btn btn-ghost" onClick={onClose} disabled={running}>{errors.length ? 'Close' : 'Cancel'}</button>
          <button className="btn btn-primary" onClick={run} disabled={!anyChangeSelected || running}>
            {running ? <Spinner sm /> : `Apply to ${questions.length}`}
          </button>
        </div>
      </div>
    </Modal>
  )
}
