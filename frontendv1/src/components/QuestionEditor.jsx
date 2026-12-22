'use client'

import { useState } from 'react'
import { Spinner, Select } from './Shared'
import RichTextEditor from './RichTextEditor'
import EmojiIcon from '@/components/EmojiIcon'

// ─────────────────────────────────────────────────────────────────────────
// Reusable Question Editor.
//
// Supports every type in QuestionType (app/models/quiz.py): multiple_choice,
// multiple_select, true_false, short_answer, essay, matching.
//
// To add a new question type later:
//   1. Add it to QUESTION_TYPES below (label shown in the type dropdown)
//   2. Add its default shape to emptyForm() / fromExisting()
//   3. Add a branch in the "type-specific body" section that renders its
//      editing UI
//   4. Add a case to validate() for its required-fields check
// The backend's per-type validation/grading (app/services/question_types.py)
// already follows the same registry pattern, so a new type only needs to be
// wired up in these two places.
//
// ── Phase 2 additions (frontend-only, no backend schema changes) ──────────
// • Rich-text body: `text` is now HTML authored via RichTextEditor. It's
//   sanitized before every render (see utils/sanitizeHtml.js +
//   QuestionText.jsx) and stored in the same `text` string column the
//   backend already has — a legacy plain-text question just never matches
//   looksLikeHtml() and renders exactly as it always did.
// • Survey Question toggle: there's no backend "survey" question type, so
//   this reuses multiple_choice / multiple_select / true_false with points,
//   negative_marks, and the correct-answer requirement all neutralized
//   client-side (points/negative_marks forced to 0, a nominal correct
//   answer auto-filled so the backend's existing validators are still
//   satisfied). Because it nets to zero either way it can never move a
//   student's score, and the question is tagged with SURVEY_TAG (an
//   ordinary tags-column entry, hidden from the visible tags field) so it
//   can be identified later without a schema change.
// • Parent/child category: still a single free-text `category` string on
//   the backend — this just composes/decomposes it client-side as
//   "Parent / Child" using CATEGORY_SEP.
// ─────────────────────────────────────────────────────────────────────────

const KEYS = ['A', 'B', 'C', 'D', 'E', 'F']
const DIFFICULTIES = ['easy', 'medium', 'hard']

// Internal marker appended to `tags` for survey-mode questions. Deliberately
// unlikely to collide with a real admin-typed tag; filtered out of every
// tags UI so it's invisible day-to-day.
const SURVEY_TAG = '__survey__'
const SURVEY_ELIGIBLE_TYPES = ['multiple_choice', 'multiple_select', 'true_false']
const CATEGORY_SEP = ' / '

export const QUESTION_TYPES = [
  { value: 'multiple_choice', label: 'Multiple Choice', icon: '◉' },
  { value: 'multiple_select', label: 'Multiple Select', icon: '☑' },
  { value: 'true_false', label: 'True / False', icon: '⊤⊥' },
  { value: 'short_answer', label: 'Short Answer', icon: '✎' },
  { value: 'essay', label: 'Essay', icon: '📝' },
  { value: 'coding', label: 'Coding', icon: '🖥️' },
  { value: 'matching', label: 'Matching', icon: '⇄' },
]

export function questionTypeLabel(type) {
  return QUESTION_TYPES.find(t => t.value === type)?.label || type
}

export function isSurveyQuestion(q) {
  return (q?.tags || []).includes(SURVEY_TAG)
}

function splitCategory(category) {
  if (!category) return { parent: '', child: '' }
  const idx = category.indexOf(CATEGORY_SEP)
  if (idx === -1) return { parent: category, child: '' }
  return { parent: category.slice(0, idx), child: category.slice(idx + CATEGORY_SEP.length) }
}

function joinCategory(parent, child) {
  const p = (parent || '').trim()
  const c = (child || '').trim()
  if (!p) return ''
  return c ? `${p}${CATEGORY_SEP}${c}` : p
}

function emptyForm(type = 'multiple_choice') {
  return {
    text: '',
    question_type: type,
    options: type === 'true_false' ? ['True', 'False'] : ['', ''],
    correct_option: type === 'true_false' ? 0 : null,
    correct_options: [],
    partial_scoring: false,
    expected_answers: [''],
    rubric_text: '',
    case_sensitive: false,
    matching_data: { left: ['', ''], right: ['', ''], correct_mapping: {} },
    explanation: '',
    points: 1,
    tags: [],
    correct_feedback: '',
    incorrect_feedback: '',
    category: '',
    difficulty: '',
    is_active: true,
    negative_marks: 0,
    time_limit_seconds: '',
    is_survey: false,
  }
}

// Exported so callers that already hold a full question record (Question
// Bank picker, bulk-edit) can turn it back into a PUT-ready payload
// without duplicating the survey/category/tag composition logic above --
// PUT /admin/questions/{id} takes the *entire* QuestionCreate shape, not
// a partial patch, so every caller that updates one field still needs to
// resend the rest of the question untouched.
export function fromExisting(q) {
  const survey = isSurveyQuestion(q)
  return {
    text: q.text || '',
    question_type: q.question_type || 'multiple_choice',
    options: q.options?.length ? [...q.options] : (q.question_type === 'true_false' ? ['True', 'False'] : ['', '']),
    correct_option: q.correct_option ?? null,
    correct_options: q.correct_options?.length ? [...q.correct_options] : [],
    partial_scoring: !!q.partial_scoring,
    expected_answers: q.expected_answers?.length ? [...q.expected_answers] : [''],
    rubric_text: ['essay', 'coding'].includes(q.question_type) ? (q.expected_answers || []).join('\n') : '',
    case_sensitive: !!q.case_sensitive,
    matching_data: q.matching_data?.left?.length ? {
      left: [...q.matching_data.left],
      right: [...q.matching_data.right],
      correct_mapping: { ...q.matching_data.correct_mapping },
    } : { left: ['', ''], right: ['', ''], correct_mapping: {} },
    explanation: q.explanation || '',
    points: survey ? 0 : (q.points ?? 1),
    tags: (q.tags || []).filter(t => t !== SURVEY_TAG),
    correct_feedback: q.correct_feedback || '',
    incorrect_feedback: q.incorrect_feedback || '',
    category: q.category || '',
    difficulty: q.difficulty || '',
    is_active: q.is_active !== false,
    negative_marks: survey ? 0 : (q.negative_marks ?? 0),
    time_limit_seconds: q.time_limit_seconds ?? '',
    is_survey: survey,
  }
}

function validate(form) {
  const plainText = form.text.replace(/<[^>]*>/g, '').replace(/&nbsp;/g, ' ').trim()
  if (!plainText) return 'Question text is required'
  const surveyActive = form.is_survey && SURVEY_ELIGIBLE_TYPES.includes(form.question_type)
  if (!surveyActive) {
    if (Number(form.points) < 0 || Number(form.negative_marks) < 0) return 'Marks cannot be negative'
  }
  if (form.time_limit_seconds !== '' && Number(form.time_limit_seconds) <= 0) return 'Question time limit must be greater than zero'
  switch (form.question_type) {
    case 'multiple_choice':
      if (form.options.length < 2) return 'At least 2 options are required'
      if (form.options.some(o => !o.trim())) return 'All options must be filled in'
      if (!surveyActive && (form.correct_option === null || form.correct_option === undefined)) return 'Select the correct option'
      return null
    case 'true_false':
      if (!surveyActive && form.correct_option !== 0 && form.correct_option !== 1) return 'Select True or False'
      return null
    case 'multiple_select':
      if (form.options.length < 2) return 'At least 2 options are required'
      if (form.options.some(o => !o.trim())) return 'All options must be filled in'
      if (!surveyActive && form.correct_options.length === 0) return 'Select at least one correct option'
      return null
    case 'short_answer':
      if (!form.expected_answers.some(a => a.trim())) return 'Add at least one accepted answer'
      return null
    case 'essay':
    case 'coding':
      return null
    case 'matching': {
      const { left, right, correct_mapping } = form.matching_data
      if (left.length < 2 || right.length < 2) return 'Matching needs at least 2 items on each side'
      if (left.some(l => !l.trim()) || right.some(r => !r.trim())) return 'Fill in every matching item'
      if (Object.keys(correct_mapping).length !== left.length) return 'Map every left item to a right option'
      return null
    }
    default:
      return null
  }
}

export function toPayload(form) {
  const surveyActive = form.is_survey && SURVEY_ELIGIBLE_TYPES.includes(form.question_type)
  // Nominal, invisible-to-the-admin "correct answer" so the backend's
  // per-type validator (which still requires one) is satisfied — it can
  // never actually affect scoring because points/negative_marks are forced
  // to 0 below, so a survey question always contributes 0/0 either way.
  const correctOption = surveyActive
    ? 0
    : (['multiple_choice', 'true_false'].includes(form.question_type) ? form.correct_option : null)
  const correctOptions = surveyActive
    ? [0]
    : (form.question_type === 'multiple_select' ? form.correct_options : [])
  const tags = surveyActive ? [...form.tags, SURVEY_TAG] : form.tags

  return {
    text: form.text.trim(),
    question_type: form.question_type,
    options: ['multiple_choice', 'multiple_select', 'true_false'].includes(form.question_type) ? form.options : [],
    correct_option: correctOption,
    correct_options: correctOptions,
    partial_scoring: form.question_type === 'multiple_select' ? form.partial_scoring : false,
    // Essay / coding: expected_answers carries the grading rubric (one point per line).
    expected_answers: form.question_type === 'short_answer'
      ? form.expected_answers.filter(a => a.trim())
      : ['essay', 'coding'].includes(form.question_type)
        ? form.rubric_text.split('\n').map(s => s.trim()).filter(Boolean)
        : [],
    case_sensitive: form.question_type === 'short_answer' ? form.case_sensitive : false,
    matching_data: form.question_type === 'matching' ? form.matching_data : {},
    explanation: form.explanation.trim() || null,
    points: surveyActive ? 0 : (Number(form.points) || 0),
    tags,
    correct_feedback: form.correct_feedback.trim() || null,
    incorrect_feedback: form.incorrect_feedback.trim() || null,
    category: form.category.trim() || null,
    difficulty: form.difficulty || null,
    is_active: form.is_active,
    negative_marks: surveyActive ? 0 : (Number(form.negative_marks) || 0),
    time_limit_seconds: form.time_limit_seconds === '' ? null : Number(form.time_limit_seconds),
  }
}

/**
 * @param initial   existing question (from the API) to edit, or null to add
 * @param onSubmit  async (payload) => void — parent does the actual
 *                  api.addQuestion / api.updateQuestion call
 * @param onCancel  () => void
 * @param toast     (message, type) => void — used for validation errors
 * @param categories string[] — known categories, offered as autocomplete.
 *                  May contain "Parent / Child" strings (see CATEGORY_SEP).
 */
export default function QuestionEditor({ initial, onSubmit, onCancel, toast, categories = [] }) {
  const [form, setForm] = useState(initial ? fromExisting(initial) : emptyForm())
  const [saving, setSaving] = useState(false)
  const set = (k, v) => setForm(f => ({ ...f, [k]: v }))

  const changeType = (type) => {
    setForm(f => ({
      ...emptyForm(type),
      text: f.text,
      explanation: f.explanation,
      points: f.points,
      tags: f.tags,
      correct_feedback: f.correct_feedback,
      incorrect_feedback: f.incorrect_feedback,
      category: f.category,
      difficulty: f.difficulty,
      is_active: f.is_active,
      negative_marks: f.negative_marks,
      time_limit_seconds: f.time_limit_seconds,
      is_survey: SURVEY_ELIGIBLE_TYPES.includes(type) ? f.is_survey : false,
    }))
  }

  const toggleSurvey = (checked) => {
    setForm(f => ({
      ...f,
      is_survey: checked,
      points: checked ? 0 : (f.points || 1),
      negative_marks: checked ? 0 : f.negative_marks,
    }))
  }

  // ── options (MCQ / multiple_select) ──
  const setOpt = (i, val) => setForm(f => { const o = [...f.options]; o[i] = val; return { ...f, options: o } })
  const addOpt = () => setForm(f => ({ ...f, options: [...f.options, ''] }))
  const removeOpt = (i) => setForm(f => {
    const options = f.options.filter((_, idx) => idx !== i)
    const correct_option = f.correct_option === i ? null : (f.correct_option > i ? f.correct_option - 1 : f.correct_option)
    const correct_options = f.correct_options.filter(x => x !== i).map(x => x > i ? x - 1 : x)
    return { ...f, options, correct_option, correct_options }
  })
  const toggleMultiCorrect = (i) => setForm(f => {
    const has = f.correct_options.includes(i)
    return { ...f, correct_options: has ? f.correct_options.filter(x => x !== i) : [...f.correct_options, i].sort((a, b) => a - b) }
  })

  // ── expected answers (short answer) ──
  const setAns = (i, val) => setForm(f => { const a = [...f.expected_answers]; a[i] = val; return { ...f, expected_answers: a } })
  const addAns = () => setForm(f => ({ ...f, expected_answers: [...f.expected_answers, ''] }))
  const removeAns = (i) => setForm(f => ({ ...f, expected_answers: f.expected_answers.filter((_, idx) => idx !== i) }))

  // ── matching ──
  const setLeft = (i, val) => setForm(f => { const left = [...f.matching_data.left]; left[i] = val; return { ...f, matching_data: { ...f.matching_data, left } } })
  const setRight = (i, val) => setForm(f => { const right = [...f.matching_data.right]; right[i] = val; return { ...f, matching_data: { ...f.matching_data, right } } })
  const addLeft = () => setForm(f => ({ ...f, matching_data: { ...f.matching_data, left: [...f.matching_data.left, ''] } }))
  const addRight = () => setForm(f => ({ ...f, matching_data: { ...f.matching_data, right: [...f.matching_data.right, ''] } }))
  const removeLeft = (i) => setForm(f => {
    const left = f.matching_data.left.filter((_, idx) => idx !== i)
    const rekeyed = {}
    Object.entries(f.matching_data.correct_mapping).forEach(([k, v]) => {
      const ki = Number(k)
      if (ki === i) return
      rekeyed[ki > i ? ki - 1 : ki] = v
    })
    return { ...f, matching_data: { ...f.matching_data, left, correct_mapping: rekeyed } }
  })
  const removeRight = (i) => setForm(f => {
    const right = f.matching_data.right.filter((_, idx) => idx !== i)
    const mapping = {}
    Object.entries(f.matching_data.correct_mapping).forEach(([k, v]) => {
      if (v === i) return
      mapping[k] = v > i ? v - 1 : v
    })
    return { ...f, matching_data: { ...f.matching_data, right, correct_mapping: mapping } }
  })
  const setMapping = (leftIdx, rightIdx) => setForm(f => ({
    ...f, matching_data: { ...f.matching_data, correct_mapping: { ...f.matching_data.correct_mapping, [leftIdx]: rightIdx } },
  }))
  // Drag-reorder: `order` is the sequence of OLD indices in their NEW
  // positions, e.g. moving index 0 to index 2 in a 3-item list gives
  // [1, 2, 0]. correct_mapping is rekeyed/revalued to follow the move —
  // left reorder shifts mapping keys, right reorder shifts mapping values.
  const reorderLeft = (from, to) => setForm(f => {
    if (from === to) return f
    const order = [...f.matching_data.left.keys()]
    const [moved] = order.splice(from, 1)
    order.splice(to, 0, moved)
    const oldToNew = {}
    order.forEach((oldIdx, newIdx) => { oldToNew[oldIdx] = newIdx })
    const left = order.map(oldIdx => f.matching_data.left[oldIdx])
    const correct_mapping = {}
    Object.entries(f.matching_data.correct_mapping).forEach(([k, v]) => {
      correct_mapping[oldToNew[Number(k)]] = v
    })
    return { ...f, matching_data: { ...f.matching_data, left, correct_mapping } }
  })
  const reorderRight = (from, to) => setForm(f => {
    if (from === to) return f
    const order = [...f.matching_data.right.keys()]
    const [moved] = order.splice(from, 1)
    order.splice(to, 0, moved)
    const oldToNew = {}
    order.forEach((oldIdx, newIdx) => { oldToNew[oldIdx] = newIdx })
    const right = order.map(oldIdx => f.matching_data.right[oldIdx])
    const correct_mapping = {}
    Object.entries(f.matching_data.correct_mapping).forEach(([k, v]) => {
      correct_mapping[k] = v in oldToNew ? oldToNew[v] : v
    })
    return { ...f, matching_data: { ...f.matching_data, right, correct_mapping } }
  })

  const setTags = (val) => set('tags', val.split(',').map(t => t.trim()).filter(Boolean))

  // ── parent/child category ──
  const { parent: categoryParent, child: categoryChild } = splitCategory(form.category)
  const knownParents = [...new Set(categories.map(c => splitCategory(c).parent).filter(Boolean))]
  const knownChildren = [...new Set(
    categories.map(c => splitCategory(c)).filter(c => c.parent === categoryParent && c.child).map(c => c.child)
  )]
  const setCategoryParent = (val) => set('category', joinCategory(val, categoryChild))
  const setCategoryChild = (val) => set('category', joinCategory(categoryParent, val))

  const submit = async () => {
    const err = validate(form)
    if (err) { toast(err, 'error'); return }
    setSaving(true)
    try {
      await onSubmit(toPayload(form))
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const surveyActive = form.is_survey && SURVEY_ELIGIBLE_TYPES.includes(form.question_type)
  const hasFeedbackContent = !!(form.explanation || form.correct_feedback || form.incorrect_feedback)

  return (
    <div className="question-editor">
      <div className="question-editor-header">
        <div>
          <span className="question-editor-kicker">Question builder</span>
          <h3>{initial ? 'Edit question' : 'Create a new question'}</h3>
        </div>
        <span className="question-type-chip">{QUESTION_TYPES.find(t => t.value === form.question_type)?.icon && <EmojiIcon value={QUESTION_TYPES.find(t => t.value === form.question_type).icon} />} {questionTypeLabel(form.question_type)}</span>
      </div>

      <div className="question-editor-section">
        <Select label="Question Type" value={form.question_type} onChange={changeType}
          options={QUESTION_TYPES.map(t => ({ value: t.value, label: t.label }))} />

        <div className="input-group">
          <label className="input-label">Question Text</label>
          <RichTextEditor value={form.text} onChange={val => set('text', val)} />
        </div>
      </div>

      {/* ── type-specific body ── */}
      <div className="question-editor-section">
        <div className="question-editor-section-title flex flex-col items-center text-center gap-2 pb-3 mb-3 border-b border-[var(--border)]">
          <div className="flex flex-col items-center gap-0.5">
            <span className="font-head font-bold text-base heading-text">Answer setup</span>
            <small className="text-xs meta-text">Set the expected answer and scoring behaviour</small>
          </div>
          {SURVEY_ELIGIBLE_TYPES.includes(form.question_type) && (
            <label className="question-editor-check justify-center" style={{ margin: 0 }}>
              <input type="checkbox" className="switch-input" checked={form.is_survey} onChange={e => toggleSurvey(e.target.checked)} />
              Survey question (not scored)
            </label>
          )}
        </div>

        {surveyActive && (
          <div className="p-3 bg-white/[0.04] rounded-xl text-[0.85rem] text-white/60 border-l-[3px] border-accent-400 leading-relaxed mb-3">
            Survey mode: this question collects a response but never affects the student's score. Points, negative
            marks, and the correct-answer picker are hidden.
          </div>
        )}

        {form.question_type === 'multiple_choice' && (
          <OptionsEditor form={form} setOpt={setOpt} addOpt={addOpt} removeOpt={removeOpt}
            mode="single" onPick={i => set('correct_option', i)} surveyActive={surveyActive} />
        )}

        {form.question_type === 'multiple_select' && (
          <>
            <OptionsEditor form={form} setOpt={setOpt} addOpt={addOpt} removeOpt={removeOpt}
              mode="multi" onToggle={toggleMultiCorrect} surveyActive={surveyActive} />
            {!surveyActive && (
              <label className="question-editor-check">
                <input type="checkbox" className="switch-input" checked={form.partial_scoring} onChange={e => set('partial_scoring', e.target.checked)} />
                Award partial credit for a partially-correct selection
              </label>
            )}
          </>
        )}

      {form.question_type === 'true_false' && !surveyActive && (
        <div>
          <label className="input-label" style={{ display: 'block', marginBottom: '0.5rem' }}>Correct Answer</label>
          <div className="flex gap-2">
            {['True', 'False'].map((label, i) => (
              <button key={label} type="button"
                className={`btn ${form.correct_option === i ? 'btn-primary' : 'btn-ghost'}`}
                onClick={() => set('correct_option', i)}
              >{label}</button>
            ))}
          </div>
        </div>
      )}

      {form.question_type === 'short_answer' && (
        <div>
          <div className="flex justify-between items-center mb-2">
            <label className="input-label">Accepted Answers</label>
            <button type="button" className="btn btn-ghost btn-sm" onClick={addAns}>+ Add</button>
          </div>
          <div className="flex flex-col gap-2">
            {form.expected_answers.map((a, i) => (
              <div key={i} className="flex gap-2">
                <input className="input" value={a} onChange={e => setAns(i, e.target.value)} placeholder={`Accepted answer ${i + 1}`} style={{ flex: 1 }} />
                {form.expected_answers.length > 1 && (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeAns(i)}>✕</button>
                )}
              </div>
            ))}
          </div>
          <label className="question-editor-check mt-3">
            <input type="checkbox" className="switch-input" checked={form.case_sensitive} onChange={e => set('case_sensitive', e.target.checked)} />
            Case-sensitive matching
          </label>
        </div>
      )}

        {(form.question_type === 'essay' || form.question_type === 'coding') && (
          <div className="written-key">
            <div className="written-key-note">
              {form.question_type === 'coding'
                ? 'Students write code in any language. It is marked by the AI straight after submit, then reviewed by you before the student sees a score.'
                : 'Students write a free-text answer. It is marked by the AI straight after submit, then reviewed by you before the student sees a score.'}
            </div>
            <div className="input-group">
              <label className="input-label">{form.question_type === 'coding' ? 'Model solution and explanation' : 'Model answer'} (grading key)</label>
              <textarea
                className={`input ${form.question_type === 'coding' ? 'font-mono' : ''}`}
                rows={form.question_type === 'coding' ? 8 : 5}
                value={form.explanation}
                onChange={e => set('explanation', e.target.value)}
                placeholder={form.question_type === 'coding' ? 'Paste a correct reference solution and say what a correct approach must do.' : 'Write the answer you expect. The AI and graders compare student answers with it.'}
              />
            </div>
            <div className="input-group">
              <label className="input-label">Rubric points (optional, one per line)</label>
              <textarea
                className="input"
                rows={4}
                value={form.rubric_text}
                onChange={e => set('rubric_text', e.target.value)}
                placeholder={'Handles empty input\nUses an O(n log n) approach\nExplains the idea clearly'}
              />
            </div>
            <p className="written-key-hint">Without a model answer the AI has little to compare with, so add one for fair marks.</p>
          </div>
        )}

        {form.question_type === 'matching' && (
        <MatchingEditor
          form={form} setLeft={setLeft} setRight={setRight}
          addLeft={addLeft} addRight={addRight}
          removeLeft={removeLeft} removeRight={removeRight}
          reorderLeft={reorderLeft} reorderRight={reorderRight}
          setMapping={setMapping}
        />
        )}
      </div>

      {/* ── common fields ── */}
      <div className="question-editor-section">
        <div className="question-editor-section-title">
          <span>Details</span>
          <small>Organize the question and control how it's scored</small>
        </div>
      <div className="question-editor-grid question-editor-grid-3">
        <div className="input-group">
          <label className="input-label">Points</label>
          <input className="input" type="number" min="0" step="0.5" value={surveyActive ? 0 : form.points}
            onChange={e => set('points', e.target.value)} disabled={surveyActive} />
        </div>
        <div className="input-group">
          <label className="input-label">Category</label>
          <input className="input" list="question-editor-category-parents" value={categoryParent}
            onChange={e => setCategoryParent(e.target.value)} placeholder="e.g. Programming" />
          <datalist id="question-editor-category-parents">
            {knownParents.map(p => <option key={p} value={p} />)}
          </datalist>
        </div>
        <div className="input-group">
          <label className="input-label">Subcategory (optional)</label>
          <input className="input" list="question-editor-category-children" value={categoryChild}
            onChange={e => setCategoryChild(e.target.value)} placeholder="e.g. Loops" disabled={!categoryParent} />
          <datalist id="question-editor-category-children">
            {knownChildren.map(c => <option key={c} value={c} />)}
          </datalist>
        </div>
      </div>

      <div className="question-editor-grid question-editor-grid-3">
        <Select label="Difficulty" value={form.difficulty} onChange={value => set('difficulty', value)}
          options={[{ value: '', label: '— Same as quiz —' }, ...DIFFICULTIES.map(value => ({ value, label: value[0].toUpperCase() + value.slice(1) }))]} />
        <div className="input-group">
          <label className="input-label">Negative marks</label>
          <input className="input" type="number" min="0" step="0.5" value={surveyActive ? 0 : form.negative_marks}
            onChange={e => set('negative_marks', e.target.value)} disabled={surveyActive} />
        </div>
        <div className="input-group">
          <label className="input-label">Question limit (seconds)</label>
          <input className="input" type="number" min="1" step="1" value={form.time_limit_seconds}
            onChange={e => set('time_limit_seconds', e.target.value)} placeholder="Optional" />
        </div>
      </div>

      <div className="input-group">
        <label className="input-label">Tags (comma-separated)</label>
        <input className="input" value={form.tags.join(', ')} onChange={e => setTags(e.target.value)} placeholder="e.g. loops, functions" />
      </div>

      <label className="question-editor-check">
        <input type="checkbox" className="switch-input" checked={form.is_active} onChange={e => set('is_active', e.target.checked)} />
        Active (shown when the quiz is taken)
      </label>

      <details className="question-editor-collapsible" open={hasFeedbackContent} style={{ marginTop: '0.75rem' }}>
        <summary>Feedback & explanation (optional)</summary>
        <div className="flex flex-col gap-3" style={{ paddingTop: '0.6rem' }}>
          <div className="input-group">
            <label className="input-label">Explanation</label>
            <input className="input" value={form.explanation} onChange={e => set('explanation', e.target.value)} placeholder="Why is the correct answer right?" />
          </div>
          <div className="question-editor-grid question-editor-grid-2">
            <div className="input-group">
              <label className="input-label">Feedback if correct</label>
              <input className="input" value={form.correct_feedback} onChange={e => set('correct_feedback', e.target.value)} placeholder="Nice work!" />
            </div>
            <div className="input-group">
              <label className="input-label">Feedback if incorrect</label>
              <input className="input" value={form.incorrect_feedback} onChange={e => set('incorrect_feedback', e.target.value)} placeholder="Review this topic..." />
            </div>
          </div>
        </div>
      </details>

      </div>

      <div className="question-editor-actions">
        <button className="btn btn-ghost" type="button" onClick={onCancel}>Cancel</button>
        <button className="btn btn-primary" type="button" onClick={submit} disabled={saving}>
          {saving ? <Spinner sm /> : initial ? 'Save Changes' : 'Add Question'}
        </button>
      </div>
    </div>
  )
}

// ── options editor (shared by MCQ / multiple_select) ──────────────────────
function OptionsEditor({ form, setOpt, addOpt, removeOpt, mode, onPick, onToggle, surveyActive }) {
  return (
    <div className="question-options">
      <div className="flex justify-between items-center mb-2">
        <label className="input-label">
          {surveyActive
            ? 'Options. No correct answer needed for a survey question'
            : `Options · ${mode === 'single' ? 'click the letter to mark the correct answer' : 'check every correct answer'}`}
        </label>
        <button type="button" className="btn btn-ghost btn-sm" onClick={addOpt}>+ Add option</button>
      </div>
      <div className="flex flex-col gap-2">
        {form.options.map((opt, i) => {
          const isCorrect = mode === 'single' ? form.correct_option === i : form.correct_options.includes(i)
          return (
            <div key={i} className="question-option-row">
              {surveyActive ? (
                <span style={{
                  width: 32, height: 32, borderRadius: 6, flexShrink: 0,
                  background: 'var(--card2)', color: 'var(--text3)',
                  fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '0.75rem',
                  display: 'flex', alignItems: 'center', justifyContent: 'center',
                }}>{KEYS[i]}</span>
              ) : (
                <button type="button"
                  onClick={() => mode === 'single' ? onPick(i) : onToggle(i)}
                  style={{
                    width: 32, height: 32, borderRadius: 6, flexShrink: 0, border: 'none', cursor: 'pointer',
                    background: isCorrect ? 'var(--accent)' : 'var(--card2)',
                    color: isCorrect ? '#0a0a0f' : 'var(--text3)',
                    fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '0.75rem',
                  }}
                >{mode === 'single' ? KEYS[i] : (isCorrect ? '✓' : KEYS[i])}</button>
              )}
              <input className="input" value={opt} onChange={e => setOpt(i, e.target.value)} placeholder={`Option ${KEYS[i]}`} style={{ flex: 1 }} />
              {form.options.length > 2 && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeOpt(i)}>✕</button>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ── draggable row (matching editor left/right items) ──────────────────────
function DraggableRow({ index, onReorder, dragState, setDragState, children }) {
  const isDragging = dragState.from === index
  const isOver = dragState.over === index && dragState.from !== index
  return (
    <div
      className={`flex gap-2 drag-row ${isDragging ? 'dragging' : ''} ${isOver ? 'drag-over' : ''}`}
      draggable
      onDragStart={() => setDragState({ from: index, over: null })}
      onDragOver={e => { e.preventDefault(); setDragState(s => ({ ...s, over: index })) }}
      onDrop={e => {
        e.preventDefault()
        if (dragState.from !== null && dragState.from !== index) onReorder(dragState.from, index)
        setDragState({ from: null, over: null })
      }}
      onDragEnd={() => setDragState({ from: null, over: null })}
    >
      <span className="drag-handle" title="Drag to reorder">⠿</span>
      {children}
    </div>
  )
}

// ── matching editor ─────────────────────────────────────────────────────────
function MatchingEditor({ form, setLeft, setRight, addLeft, addRight, removeLeft, removeRight, reorderLeft, reorderRight, setMapping }) {
  const { left, right, correct_mapping } = form.matching_data
  const [leftDrag, setLeftDrag] = useState({ from: null, over: null })
  const [rightDrag, setRightDrag] = useState({ from: null, over: null })
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-1 sm:grid-cols-2" style={{ gap: '1rem' }}>
        <div>
          <div className="flex justify-between items-center mb-2">
            <label className="input-label">Left items</label>
            <button type="button" className="btn btn-ghost btn-sm" onClick={addLeft}>+ Add</button>
          </div>
          <div className="flex flex-col gap-2">
            {left.map((item, i) => (
              <DraggableRow key={i} index={i} onReorder={reorderLeft} dragState={leftDrag} setDragState={setLeftDrag}>
                <input className="input" value={item} onChange={e => setLeft(i, e.target.value)} placeholder={`Item ${i + 1}`} />
                {left.length > 2 && <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeLeft(i)}>✕</button>}
              </DraggableRow>
            ))}
          </div>
        </div>
        <div>
          <div className="flex justify-between items-center mb-2">
            <label className="input-label">Right options</label>
            <button type="button" className="btn btn-ghost btn-sm" onClick={addRight}>+ Add</button>
          </div>
          <div className="flex flex-col gap-2">
            {right.map((item, i) => (
              <DraggableRow key={i} index={i} onReorder={reorderRight} dragState={rightDrag} setDragState={setRightDrag}>
                <input className="input" value={item} onChange={e => setRight(i, e.target.value)} placeholder={`Option ${i + 1}`} />
                {right.length > 2 && <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeRight(i)}>✕</button>}
              </DraggableRow>
            ))}
          </div>
        </div>
      </div>

      <div>
        <label className="input-label" style={{ display: 'block', marginBottom: '0.5rem' }}>Correct mapping</label>
        <div className="flex flex-col gap-2">
          {left.map((item, i) => (
            <div key={i} className="flex flex-wrap gap-2 items-center text-sm">
              <span className="text-white/70 truncate" style={{ minWidth: 120, maxWidth: 160 }}>{item || `Item ${i + 1}`}</span>
              <span className="text-white/30">→</span>
              <Select className="flex-1 min-w-[170px]" value={String(correct_mapping[i] ?? '')}
                onChange={value => setMapping(i, Number(value))} placeholder="Select match…"
                options={right.map((r, j) => ({ value: String(j), label: r || `Option ${j + 1}` }))}
              />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
