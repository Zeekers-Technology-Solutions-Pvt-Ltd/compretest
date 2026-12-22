'use client'

import { Select } from './Shared'
import { MathText } from './QuestionText'

// ─────────────────────────────────────────────────────────────────────────
// Shared answer UI for every question type (multiple_choice, multiple_select,
// true_false, short_answer, essay, matching).
//
// TakeQuiz.jsx, PublicTakeQuiz.jsx, and Result.jsx all render through the
// three exports here instead of assuming multiple-choice, so a new question
// type only needs a branch added in each of AnswerInput / AnswerReview /
// gradeStatus — the same registry-style pattern as QuestionEditor.jsx on the
// admin side and app/services/question_types.py on the backend.
//
// Answer value shapes (must match SubmitAnswers on the backend):
//   multiple_choice / true_false → number (option index)
//   multiple_select              → number[] (option indices)
//   short_answer / essay         → string
//   matching                     → { [leftIndex]: rightIndex }
// ─────────────────────────────────────────────────────────────────────────

const KEYS = ['A', 'B', 'C', 'D', 'E', 'F']

export function QuestionImage({ src }) {
  return src ? <img src={src} alt="Question illustration" style={{ display: 'block', maxWidth: '100%', maxHeight: 320, objectFit: 'contain', borderRadius: 10, margin: '0.75rem 0' }} /> : null
}

export function isAnswered(q, value) {
  const type = q.question_type || 'multiple_choice'
  if (type === 'multiple_select') return Array.isArray(value) && value.length > 0
  if (type === 'matching') {
    const leftCount = q.matching_data?.left?.length || 0
    return !!value && typeof value === 'object' && Object.keys(value).length === leftCount && leftCount > 0
  }
  if (type === 'short_answer' || (type === 'essay' || type === 'coding')) return typeof value === 'string' && value.trim().length > 0
  return value !== undefined && value !== null
}

// ── interactive input (taking the quiz) ─────────────────────────────────
export function AnswerInput({ q, value, onChange }) {
  const type = q.question_type || 'multiple_choice'

  if (type === 'multiple_choice' || type === 'true_false') {
    return (
      <div className="flex flex-col gap-2.5">
        {q.options.map((opt, i) => {
          const originalIdx = q.optionOrder ? q.optionOrder[i] : i
          return (
            <button
              key={i}
              className={`option-btn ${value === originalIdx ? 'selected' : ''}`}
              onClick={() => onChange(originalIdx)}
            >
              <span className="option-key">{KEYS[i] || i + 1}</span>
              <span className="flex-1 text-left leading-[1.7]"><MathText text={opt} /></span>
              {q.option_images?.[originalIdx] && <img src={q.option_images[originalIdx]} alt={`Option ${KEYS[i] || i + 1}`} style={{ width: 56, height: 56, objectFit: 'cover', borderRadius: 6 }} />}
            </button>
          )
        })}
      </div>
    )
  }

  if (type === 'multiple_select') {
    const selected = Array.isArray(value) ? value : []
    const toggle = (originalIdx) => {
      const has = selected.includes(originalIdx)
      onChange(has ? selected.filter(x => x !== originalIdx) : [...selected, originalIdx].sort((a, b) => a - b))
    }
    return (
      <div className="flex flex-col gap-2.5">
        {q.options.map((opt, i) => {
          const originalIdx = q.optionOrder ? q.optionOrder[i] : i
          const isSelected = selected.includes(originalIdx)
          return (
            <button
              key={i}
              className={`option-btn ${isSelected ? 'selected' : ''}`}
              onClick={() => toggle(originalIdx)}
            >
              <span className="option-key">{isSelected ? '✓' : (KEYS[i] || i + 1)}</span>
              <span className="flex-1 text-left leading-[1.7]"><MathText text={opt} /></span>
              {q.option_images?.[originalIdx] && <img src={q.option_images[originalIdx]} alt={`Option ${KEYS[i] || i + 1}`} style={{ width: 56, height: 56, objectFit: 'cover', borderRadius: 6 }} />}
            </button>
          )
        })}
        <p className="text-xs text-white/35 mt-0.5">Select every answer that applies.</p>
      </div>
    )
  }

  if (type === 'short_answer') {
    return (
      <input
        className="input"
        value={value || ''}
        onChange={e => onChange(e.target.value)}
        placeholder="Type your answer..."
      />
    )
  }

  if ((type === 'essay' || type === 'coding')) {
    return (
      <textarea
        className="input"
        rows={8}
        value={value || ''}
        onChange={e => onChange(e.target.value)}
        placeholder="Write your response..."
        style={{ resize: 'vertical' }}
      />
    )
  }

  if (type === 'matching') {
    const { left = [], right = [] } = q.matching_data || {}
    const mapping = (value && typeof value === 'object') ? value : {}
    const setMap = (leftIdx, rightIdx) => onChange({ ...mapping, [leftIdx]: rightIdx })
    return (
      <div className="flex flex-col gap-2.5">
        {left.map((item, i) => (
          <div key={i} className="flex items-center gap-3 flex-wrap">
            <span className="flex-1 min-w-[140px] text-white/80 text-sm leading-[1.7]"><MathText text={item} /></span>
            <span className="text-white/30">→</span>
            <Select className="flex-1 min-w-[160px]" value={String(mapping[i] ?? '')}
              onChange={next => setMap(i, Number(next))} placeholder="Select match…"
              options={right.map((r, j) => ({ value: String(j), label: <MathText text={r} /> }))}
            />
          </div>
        ))}
      </div>
    )
  }

  return null
}

// ── correctness, for display only — actual scoring is always server-side ──
export function gradeStatus(q, given) {
  const type = q.question_type || 'multiple_choice'

  if ((type === 'essay' || type === 'coding')) {
    return isAnswered(q, given) ? 'pending' : 'skipped'
  }
  if (!isAnswered(q, given)) return 'skipped'

  if (type === 'multiple_choice' || type === 'true_false') {
    return given === q.correct_option ? 'correct' : 'wrong'
  }
  if (type === 'multiple_select') {
    const a = new Set(given || [])
    const b = new Set(q.correct_options || [])
    const same = a.size === b.size && [...a].every(x => b.has(x))
    return same ? 'correct' : 'wrong'
  }
  if (type === 'short_answer') {
    const norm = s => (q.case_sensitive ? s : String(s).trim().toLowerCase())
    const match = (q.expected_answers || []).some(exp => norm(exp) === norm(given))
    return match ? 'correct' : 'wrong'
  }
  if (type === 'matching') {
    const mapping = q.matching_data?.correct_mapping || {}
    const keys = Object.keys(mapping)
    const same = keys.length > 0 && keys.length === Object.keys(given || {}).length
      && keys.every(k => Number(given[k]) === Number(mapping[k]))
    return same ? 'correct' : 'wrong'
  }
  return 'wrong'
}

// ── post-submission review ──────────────────────────────────────────────
// Used when the quiz has "Show Correct Answers" off. The backend then blanks
// correct_option / correct_options / expected_answers / matching_data, so the
// normal AnswerReview would paint every chosen option red ("✗ Your answer")
// even when it was right. This renders the student's picks neutrally instead.
function HiddenAnswerReview({ q, given, type, skipped }) {
  const note = <div className="text-xs text-white/40 italic px-1">Correct answers are hidden for this test.</div>

  if (type === 'multiple_choice' || type === 'true_false' || type === 'multiple_select') {
    const chosen = type === 'multiple_select' ? (Array.isArray(given) ? given : []) : [given]
    return (
      <div className="flex flex-col gap-2">
        {q.options.map((opt, j) => {
          const isChosen = chosen.includes(j)
          return (
            <div key={j} className={`option-btn cursor-default ${isChosen ? 'selected' : ''}`}>
              <span className="option-key">{KEYS[j] || j + 1}</span>
              <span className="flex-1 min-w-0 leading-[1.7]"><MathText text={opt} /></span>
              {q.option_images?.[j] && <img src={q.option_images[j]} alt={`Option ${KEYS[j] || j + 1}`} style={{ width: 56, height: 56, objectFit: 'cover', borderRadius: 6 }} />}
              {isChosen && <span className="ml-auto text-[0.72rem] text-accent-400 font-bold whitespace-nowrap">Your answer</span>}
            </div>
          )
        })}
        {skipped && <div className="text-xs text-white/40 italic px-1">— Skipped, no answer given</div>}
        {note}
      </div>
    )
  }

  if (type === 'short_answer' || (type === 'essay' || type === 'coding')) {
    return (
      <div className="flex flex-col gap-2">
        <div className="option-btn cursor-default" style={{ alignItems: 'flex-start' }}>
          <span className="flex-1 min-w-0 leading-relaxed whitespace-pre-wrap">
            {given && String(given).trim() ? given : <span className="text-white/30 italic">No answer · Skipped</span>}
          </span>
        </div>
        {type === 'short_answer' && note}
      </div>
    )
  }

  // matching: left/right lists are wiped server-side along with the mapping,
  // so there is nothing readable to show beyond the note.
  return (
    <div className="flex flex-col gap-2">
      {skipped && <div className="text-xs text-white/40 italic px-1">— Skipped, no answer given</div>}
      {note}
    </div>
  )
}

export function AnswerReview({ q, given, showAnswers = true }) {
  const type = q.question_type || 'multiple_choice'
  // Drives the "— Skipped" note shown below the options for question types
  // where a blank answer wouldn't otherwise be obvious (multiple_choice,
  // multiple_select, matching). short_answer/essay already render an
  // inline "No answer" placeholder, so it's folded into that text instead.
  const skipped = !isAnswered(q, given)

  if (!showAnswers) return <HiddenAnswerReview q={q} given={given} type={type} skipped={skipped} />

  if (type === 'multiple_choice' || type === 'true_false') {
    return (
      <div className="flex flex-col gap-2">
        {q.options.map((opt, j) => {
          const isChosen = given !== null && given !== undefined && Number(given) === j
          const isCorrect = q.correct_option !== null && q.correct_option !== undefined && Number(q.correct_option) === j
          // .option-btn.correct / .option-btn.wrong (index.css) carry the
          // green/red background + border — previously only the text label
          // below was rendered, so every row stayed the plain default color
          // regardless of correctness.
          const stateClass = isCorrect ? 'correct' : (isChosen ? 'wrong' : '')
          return (
            <div key={j} className={`option-btn cursor-default ${stateClass}`}>
              <span className="option-key">{KEYS[j] || j + 1}</span>
              <span className="flex-1 leading-[1.7]"><MathText text={opt} /></span>
              {isCorrect && <span className="ml-auto text-[0.72rem] text-emerald-300 font-bold whitespace-nowrap">✓ Correct</span>}
              {isChosen && !isCorrect && <span className="ml-auto text-[0.72rem] text-rose-400 font-bold whitespace-nowrap">✗ Your answer</span>}
            </div>
          )
        })}
        {skipped && <div className="text-xs text-white/40 italic px-1">— Skipped, no answer given</div>}
      </div>
    )
  }

  if (type === 'multiple_select') {
    const chosen = Array.isArray(given) ? given : []
    const correctSet = q.correct_options || []
    return (
      <div className="flex flex-col gap-2">
        {q.options.map((opt, j) => {
          const isChosen = chosen.includes(j)
          const isCorrect = correctSet.includes(j)
          const stateClass = isCorrect ? 'correct' : (isChosen ? 'wrong' : '')
          return (
            <div key={j} className={`option-btn cursor-default ${stateClass}`}>
              <span className="option-key">{isCorrect ? '✓' : (KEYS[j] || j + 1)}</span>
              <span className="flex-1 leading-[1.7]"><MathText text={opt} /></span>
              {isCorrect && <span className="ml-auto text-[0.72rem] text-emerald-300 font-bold whitespace-nowrap">✓ Correct</span>}
              {isChosen && !isCorrect && <span className="ml-auto text-[0.72rem] text-rose-400 font-bold whitespace-nowrap">✗ Your answer</span>}
            </div>
          )
        })}
        {skipped && <div className="text-xs text-white/40 italic px-1">— Skipped, no answer given</div>}
      </div>
    )
  }

  if (type === 'short_answer') {
    const status = skipped ? 'skipped' : gradeStatus(q, given)
    const stateClass = status === 'correct' ? 'correct' : status === 'wrong' ? 'wrong' : ''
    return (
      <div className="flex flex-col gap-2 text-sm">
        <div className={`option-btn cursor-default ${stateClass}`}>
          <span className="flex-1 leading-normal">
            {given && String(given).trim() ? given : <span className="text-white/30 italic">No answer · Skipped</span>}
          </span>
          {status === 'correct' && <span className="ml-auto text-[0.72rem] text-emerald-300 font-bold whitespace-nowrap">✓ Correct</span>}
          {status === 'wrong' && <span className="ml-auto text-[0.72rem] text-rose-400 font-bold whitespace-nowrap">✗ Wrong</span>}
        </div>
        <div className="text-xs text-white/40">Accepted: {(q.expected_answers || []).join(', ')}</div>
      </div>
    )
  }

  if ((type === 'essay' || type === 'coding')) {
    return (
      <div className="option-btn cursor-default" style={{ alignItems: 'flex-start' }}>
        <span className="flex-1 leading-relaxed whitespace-pre-wrap">
          {given && String(given).trim() ? given : <span className="text-white/30 italic">No answer</span>}
        </span>
      </div>
    )
  }

  if (type === 'matching') {
    // Tolerate matching_data arriving as a JSON-encoded string instead of
    // an already-parsed object (e.g. from older/inconsistent data) --
    // previously this assumed q.matching_data was always a clean object
    // and blew up the whole page render if it wasn't.
    let raw = q.matching_data
    if (typeof raw === 'string') {
      try { raw = JSON.parse(raw) } catch { raw = {} }
    }
    const { left = [], right = [], correct_mapping = {} } = raw || {}
    const chosen = (given && typeof given === 'object') ? given : {}
    return (
      <div className="flex flex-col gap-2 text-sm">
        {left.map((item, i) => {
          const chosenIdx = chosen[i]
          const correctIdx = correct_mapping[i]
          const rowSkipped = chosenIdx === undefined
          const isCorrect = !rowSkipped && Number(chosenIdx) === Number(correctIdx)
          const stateClass = rowSkipped ? '' : (isCorrect ? 'correct' : 'wrong')
          return (
            <div key={i} className={`option-btn cursor-default ${stateClass}`}>
              <span className="flex-1 leading-normal">
                {item} → {!rowSkipped ? (right[chosenIdx] ?? '—') : <span className="text-white/30 italic">No answer · Skipped</span>}
              </span>
              {isCorrect
                ? <span className="ml-auto text-[0.72rem] text-emerald-300 font-bold whitespace-nowrap">✓ Correct</span>
                : !rowSkipped && <span className="ml-auto text-[0.72rem] text-rose-400 font-bold whitespace-nowrap">✗ Should be {right[correctIdx] ?? '—'}</span>}
            </div>
          )
        })}
      </div>
    )
  }

  return null
}
