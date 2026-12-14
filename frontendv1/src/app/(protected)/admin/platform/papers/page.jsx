'use client'

import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../../../api'
import { useAuth } from '../../../../../context/AuthContext'
import { useToast } from '../../../../../context/ToastContext'
import { EmptyState, Loading, Modal, Select, Spinner } from '../../../../../components/Shared'
import QuestionText, { renderMathText } from '../../../../../components/QuestionText'
import EmojiIcon from '@/components/EmojiIcon'
import { appConfirm, appPrompt } from '@/components/AppDialog'

const KEYS = ['A', 'B', 'C', 'D', 'E', 'F']
const DIFFICULTIES = ['easy', 'medium', 'hard']

// Below this, a question's OCR/extraction confidence is treated as "low"
// and the review card is styled to stand out (amber border/background)
// so a Super Admin scanning a long batch can't miss it -- matches
// Question.confidence_score's own docstring in app/models/quiz.py
// ("Low-confidence rows ... are what the review UI should surface first
// rather than auto-approving alongside clean ones").
const LOW_CONFIDENCE = 0.6

const STATUS_LABELS = {
  discovered: 'Discovered',
  fetching: 'Fetching…',
  fetched: 'Fetched',
  parsing: 'Parsing…',
  parsed: 'Parsed',
  review: 'In review',
  published: 'Published',
  failed: 'Failed',
}

function confidenceBadge(score) {
  if (score == null) return <span className="badge-gray">Confidence n/a</span>
  const pct = Math.round(score * 100)
  const cls = score < LOW_CONFIDENCE ? 'badge-hard' : score < 0.85 ? 'badge-medium' : 'badge-easy'
  return <span className={cls}>{pct}% confidence</span>
}

function sourcePageLabel(q) {
  if (!q.source_page_start) return null
  if (q.source_page_end && q.source_page_end !== q.source_page_start) {
    return `Pages ${q.source_page_start}\u2013${q.source_page_end}`
  }
  return `Page ${q.source_page_start}`
}

// ============================================================
// NEW PAPER MODAL
// ============================================================

function NewPaperModal({ token, toast, exams, onClose, onCreated }) {
  const [examId, setExamId] = useState('')
  const [examSubjectId, setExamSubjectId] = useState('')
  const [year, setYear] = useState(new Date().getFullYear())
  const [shift, setShift] = useState('')
  const [title, setTitle] = useState('')
  const [sourceUrl, setSourceUrl] = useState('')
  const [answerKeyUrl, setAnswerKeyUrl] = useState('')
  const [saving, setSaving] = useState(false)

  const examOptions = useMemo(
    () => exams.map(e => ({ value: String(e.id), label: e.name })),
    [exams]
  )
  const selectedExam = exams.find(e => String(e.id) === String(examId))
  const subjectOptions = useMemo(
    () => (selectedExam?.subjects || []).map(s => ({ value: String(s.id), label: s.name })),
    [selectedExam]
  )

  const submit = async (e) => {
    e.preventDefault()
    if (!examId) return toast('Select an exam', 'error')
    if (!sourceUrl.trim()) return toast('Source PDF URL is required', 'error')
    if (!year || year < 1990) return toast('Enter a valid year', 'error')
    setSaving(true)
    try {
      const paper = await api.registerPaper(token, {
        exam_id: Number(examId),
        exam_subject_id: examSubjectId ? Number(examSubjectId) : null,
        year: Number(year),
        shift: shift.trim() || null,
        title: title.trim() || null,
        source_url: sourceUrl.trim(),
        answer_key_url: answerKeyUrl.trim() || null,
      })
      toast('Paper registered', 'success')
      onCreated(paper)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal title="Register Previous-Year Paper" onClose={onClose}>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <Select label="Exam" value={examId} onChange={v => { setExamId(v); setExamSubjectId('') }} options={examOptions} placeholder="Select exam" />
        {examId && (
          <Select
            label="Subject (optional. Leave blank for a combined/mock booklet)"
            value={examSubjectId}
            onChange={setExamSubjectId}
            options={subjectOptions}
            placeholder="Any / combined"
          />
        )}
        <div className="question-editor-grid question-editor-grid-2">
          <div className="input-group">
            <label className="input-label">Year</label>
            <input className="input" type="number" min={1990} max={2100} value={year} onChange={e => setYear(e.target.value)} />
          </div>
          <div className="input-group">
            <label className="input-label">Shift (optional)</label>
            <input className="input" value={shift} onChange={e => setShift(e.target.value)} placeholder="Shift 1" />
          </div>
        </div>
        <div className="input-group">
          <label className="input-label">Title (optional)</label>
          <input className="input" value={title} onChange={e => setTitle(e.target.value)} placeholder="Auto-generated from exam + year if left blank" />
        </div>
        <div className="input-group">
          <label className="input-label">Source PDF URL</label>
          <input className="input" value={sourceUrl} onChange={e => setSourceUrl(e.target.value)} placeholder="https://…/paper.pdf" />
        </div>
        <div className="input-group">
          <label className="input-label">Answer key URL (optional)</label>
          <input className="input" value={answerKeyUrl} onChange={e => setAnswerKeyUrl(e.target.value)} placeholder="https://…/answer-key.pdf" />
        </div>
        <div className="flex justify-end gap-2 mt-2">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={saving}>
            {saving ? <Spinner sm /> : 'Register Paper'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

// ============================================================
// AUTOMATIC OFFICIAL IMPORT
// ============================================================
// Super Admin picks only Exam + Year; the resolver
// (app/services/exam_sources/) finds, validates, and registers the
// official paper(s) server-side, then the existing fetch -> parse
// pipeline runs in the background (see POST /admin/papers/auto-import
// in app/routers/paper_ingestion.py). This panel only ever shows exams
// that actually have a registered adapter (today: JEE Advanced) --
// every other exam still uses "+ Register Paper" below unchanged.

const IN_FLIGHT_STATUSES = new Set(['discovered', 'fetching', 'parsing'])

function AutoImportProgress({ status }) {
  const STEPS = {
    discovered: 'Found on official source. Waiting to download…',
    fetching: 'Downloading official PDF…',
    parsing: 'Extracting & parsing questions…',
    fetched: 'Fetched. Parsing next…',
    parsed: 'Done',
    failed: 'Failed',
  }
  return <span className="text-xs text-white/50">{STEPS[status] || status}</span>
}

function AutoImportPanel({ token, toast, sources, onImported }) {
  const [examId, setExamId] = useState('')
  const [year, setYear] = useState(new Date().getFullYear())
  const [busy, setBusy] = useState(false)

  const examOptions = useMemo(
    () => sources.map(s => ({ value: String(s.exam_id), label: s.exam_name })),
    [sources]
  )

  if (!sources.length) return null

  const submit = async (e) => {
    e.preventDefault()
    if (!examId) return toast('Select an exam', 'error')
    if (!year || year < 1990) return toast('Enter a valid year', 'error')
    setBusy(true)
    try {
      const result = await api.startAutoImport(token, Number(examId), Number(year))
      toast(`Found ${result.papers.length} paper(s). Fetching & parsing in the background`, 'success')
      onImported(result.papers)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="card fade-up" style={{ padding: '1rem', marginBottom: '1.25rem' }}>
      <h3 className="font-head font-bold text-sm" style={{ marginBottom: '0.75rem' }}>
        Automatic Official Import
      </h3>
      <form onSubmit={submit} className="flex items-end gap-2 flex-wrap">
        <div style={{ minWidth: 200 }}>
          <Select label="Exam" value={examId} onChange={setExamId} options={examOptions} placeholder="Select exam" />
        </div>
        <div className="input-group" style={{ width: 120 }}>
          <label className="input-label">Year</label>
          <input className="input" type="number" min={1990} max={2100} value={year} onChange={e => setYear(e.target.value)} />
        </div>
        <button type="submit" className="btn btn-primary" disabled={busy}>
          {busy ? <Spinner sm /> : 'Start Automatic Import'}
        </button>
      </form>
      <p className="text-xs text-white/40" style={{ marginTop: '0.5rem' }}>
        Finds the official paper(s) from the exam's own website, downloads and validates the PDF,
        then extracts & parses questions in the background. Nothing is auto-approved; review as usual below.
      </p>
    </div>
  )
}

// ============================================================
// ANSWER KEY MODAL
// ============================================================

// Each non-blank line of the pasted key, as "[subject] number option":
//   "Physics 3 B" / "Physics Q.3 - B" / "3 B" / "3. B"
// Subject is everything before the number, so a mixed-subject booklet's
// key can be pasted as-is. Parsing happens here, in front of the admin,
// rather than server-side on purpose: what gets sent is an explicit
// mapping the admin can see and correct first -- an answer stamped
// answer_source="official_key" should never rest on a transformation
// nobody looked at (see app/services/answer_key_matching.py).
const KEY_LINE_RE = /^\s*(?:([A-Za-z][A-Za-z\s&.-]*?)\s*)?(?:Q\.?\s*)?(\d{1,3})\s*[).:\-–—]?\s*(.+?)\s*$/

export function parseAnswerKeyText(text) {
  const entries = []
  const skipped = []
  for (const raw of (text || '').split(/\r?\n/)) {
    const line = raw.trim()
    if (!line) continue
    const m = KEY_LINE_RE.exec(line)
    if (!m) { skipped.push(line); continue }
    const [, subject, number, option] = m
    entries.push({
      question_number: Number(number),
      option: option.trim(),
      subject: subject ? subject.trim() : null,
    })
  }
  return { entries, skipped }
}

function AnswerKeyModal({ token, toast, paper, onClose, onApplied }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)

  const { entries, skipped } = useMemo(() => parseAnswerKeyText(text), [text])

  // Purely advisory: the server is the authority on what actually
  // matches (a letter out of range for its question, a duplicate entry,
  // a multi-correct/numeric answer all get refused there). This only
  // flags what clearly can't become a single correct_option so the admin
  // isn't surprised by the unmatched count.
  const unusable = entries.filter(e => !/^[A-Fa-f]$/.test(e.option))

  const submit = async () => {
    if (!entries.length) return toast('Nothing to apply. Paste an answer key first', 'error')
    setBusy(true)
    try {
      const result = await api.applyPaperAnswerKey(token, paper.id, entries)
      toast(
        `Answer key applied: ${result.matched} matched, ${result.unmatched} left for review`,
        result.matched > 0 ? 'success' : 'error'
      )
      onApplied()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="Apply Official Answer Key" onClose={onClose} size="large">
      <div className="flex flex-col gap-3">
        <p className="text-sm text-white/45">
          One entry per line, as <code>subject number option</code>. E.g. <code>Physics 3 B</code>.
          Include the subject for a combined booklet: every subject restarts numbering at 1, so a bare
          number is ambiguous and will be left unmatched rather than guessed.
        </p>
        {paper.answer_key_url && (
          <a href={paper.answer_key_url} target="_blank" rel="noopener noreferrer" className="text-xs text-accent-300 hover:underline break-all">
            Open this paper's answer key PDF
          </a>
        )}
        <textarea
          className="input"
          rows={12}
          value={text}
          onChange={e => setText(e.target.value)}
          placeholder={'Mathematics 1 C\nMathematics 2 A\nPhysics 1 B\nChemistry 1 D'}
          style={{ fontFamily: 'monospace', fontSize: '0.8rem' }}
        />

        <div className="flex gap-1.5 flex-wrap">
          <span className="tag">{entries.length} entr{entries.length === 1 ? 'y' : 'ies'} parsed</span>
          {skipped.length > 0 && <span className="badge-hard">{skipped.length} line(s) not understood</span>}
          {unusable.length > 0 && <span className="badge-medium">{unusable.length} not a single A–F option</span>}
        </div>

        {skipped.length > 0 && (
          <div className="p-3 bg-rose-400/10 border border-rose-400/25 rounded-xl text-xs text-rose-300">
            <div className="font-semibold mb-1">These lines were not read and will not be sent:</div>
            {skipped.slice(0, 5).map((l, i) => <div key={i} className="break-all">{l}</div>)}
            {skipped.length > 5 && <div>…and {skipped.length - 5} more</div>}
          </div>
        )}

        {unusable.length > 0 && (
          <div className="p-3 bg-amber-400/10 border border-amber-400/25 rounded-xl text-xs text-amber-200">
            Multiple-correct (<code>A, C</code>), integer (<code>105</code>) and range (<code>[1.15 to 1.25]</code>)
            answers can't be stored as a single correct option yet. They'll be sent but left unmatched and
            flagged for review. Never truncated to a first letter.
          </div>
        )}

        <div className="flex justify-end gap-2 mt-1">
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>Cancel</button>
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !entries.length}>
            {busy ? <Spinner sm /> : `Apply ${entries.length} Entr${entries.length === 1 ? 'y' : 'ies'}`}
          </button>
        </div>
      </div>
    </Modal>
  )
}

// ============================================================
// QUESTION REVIEW CARD
// ============================================================

function QuestionReviewCard({ q, index, paper, token, toast, onChanged }) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState(null)

  const startEdit = () => {
    setForm({
      text: q.text,
      options: [...(q.options || [])],
      correct_option: q.correct_option,
      category: q.category || '',
      topic: q.topic || '',
      difficulty: q.difficulty || 'medium',
    })
    setEditing(true)
  }

  const setOption = (i, value) => {
    setForm(f => ({ ...f, options: f.options.map((o, idx) => (idx === i ? value : o)) }))
  }
  const addOption = () => setForm(f => ({ ...f, options: [...f.options, ''] }))
  const removeOption = (i) => setForm(f => ({
    ...f,
    options: f.options.filter((_, idx) => idx !== i),
    correct_option: f.correct_option === i ? null : (f.correct_option > i ? f.correct_option - 1 : f.correct_option),
  }))

  const save = async () => {
    if (!form.text.trim()) return toast('Question text cannot be blank', 'error')
    const cleanOptions = form.options.map(o => o.trim())
    if (cleanOptions.length < 2 || cleanOptions.some(o => !o)) {
      return toast('At least 2 non-empty options are required', 'error')
    }
    setBusy(true)
    try {
      await api.updatePaperQuestion(token, paper.id, q.id, {
        text: form.text.trim(),
        options: cleanOptions,
        correct_option: form.correct_option,
        category: form.category.trim() || null,
        topic: form.topic.trim() || null,
        difficulty: form.difficulty || null,
      })
      toast('Question saved', 'success')
      setEditing(false)
      onChanged()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const approve = async () => {
    setBusy(true)
    try {
      await api.approvePaperQuestion(token, paper.id, q.id)
      toast('Question approved', 'success')
      onChanged()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const reject = async () => {
    if (!await appConfirm('Reject and permanently discard this question?')) return
    setBusy(true)
    try {
      await api.rejectPaperQuestion(token, paper.id, q.id)
      toast('Question rejected', 'success')
      onChanged()
    } catch (err) {
      toast(err.message, 'error')
      setBusy(false)
    }
  }

  const isDraft = q.status === 'draft'
  const isLowConfidence = q.confidence_score != null && q.confidence_score < LOW_CONFIDENCE
  const needsReview = (q.tags || []).includes('needs_review') || isLowConfidence
  const hasDiagram = (q.tags || []).includes('has_diagram')
  const imageVerified = (q.tags || []).includes('image_verified')
  const pageLabel = sourcePageLabel(q)

  return (
    <div
      className="card"
      style={{
        padding: '1rem',
        border: needsReview ? '1px solid rgba(251,191,36,0.35)' : undefined,
        background: needsReview ? 'rgba(251,191,36,0.05)' : undefined,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.75rem', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
        <div style={{ flexShrink: 0, fontFamily: 'var(--font-head)', fontWeight: 700, color: 'var(--text3)', minWidth: 32 }}>
          Q{q.order_index || index + 1}
        </div>
        <div style={{ display: 'flex', gap: '0.375rem', flexWrap: 'wrap', flex: 1 }}>
          {q.status === 'approved' ? <span className="badge-blue">Approved</span> : <span className="badge badge-gray" style={{ color: 'var(--accent2)' }}>Draft</span>}
          {confidenceBadge(q.confidence_score)}
          {needsReview && <span className="badge-hard">Needs review</span>}
          {hasDiagram && <span className="badge-medium">Diagram</span>}
          {imageVerified && <span className="tag" title="Extracted with the page-image fallback, not text-only">Image-verified</span>}
          {q.category && <span className="tag">{q.category}</span>}
          {q.topic && <span className="tag">{q.topic}</span>}
          {q.difficulty && <span className="tag">{q.difficulty}</span>}
          {pageLabel && (
            paper.source_url ? (
              <a
                href={`${paper.source_url}#page=${q.source_page_start}`}
                target="_blank"
                rel="noopener noreferrer"
                className="tag"
                style={{ color: 'var(--accent2)', textDecoration: 'none' }}
              >
                {pageLabel}
              </a>
            ) : (
              <span className="tag">{pageLabel}</span>
            )
          )}
        </div>
      </div>

      {!editing ? (
        <>
          <QuestionText text={q.text} className="question-list-body" />
          {q.image_url ? (
            // The crop app/services/paper_persistence.py::_attach_diagram_image
            // produced from this question's source PDF page -- shown
            // directly so a reviewer doesn't have to open the source PDF
            // just to see a figure/graph the question depends on. Capped
            // height (not full width) since these are tight crops around
            // one diagram, not full pages -- a full-bleed image here would
            // dwarf the question text above it.
            <img
              src={q.image_url}
              alt="Diagram for this question"
              style={{ maxWidth: '100%', maxHeight: 320, borderRadius: 8, border: '1px solid var(--border)', marginTop: '0.75rem', display: 'block' }}
            />
          ) : hasDiagram ? (
            // has_diagram is true but no crop was ever produced/uploaded
            // (Gemini didn't return a confident diagram_bbox, the page
            // wasn't rendered, or the ImageKit upload failed -- see
            // _attach_diagram_image's own docstring for the exact cases,
            // all deliberately non-fatal to the question itself). Fall
            // back to a direct link to the source page instead of just
            // the small 🖼 badge above, since that badge alone gives the
            // reviewer no way to actually go look at the figure.
            <p style={{ fontSize: '0.76rem', color: 'var(--text3)', marginTop: '0.5rem' }}>
              This question has a diagram, but no crop is available.{' '}
              {paper.source_url && q.source_page_start ? (
                <a
                  href={`${paper.source_url}#page=${q.source_page_start}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{ color: 'var(--accent2)' }}
                >
                  View source page {q.source_page_start}
                </a>
              ) : (
                'Check the source PDF page for this question.'
              )}
            </p>
          ) : null}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '0.375rem', marginTop: '0.75rem' }}>
            {(q.options || []).map((opt, i) => {
              const correct = q.correct_option === i
              return (
                <div key={i} style={{
                  display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.375rem 0.625rem',
                  background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
                  border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
                  borderRadius: 6, fontSize: '0.8rem',
                }}>
                  <span style={{
                    width: 20, height: 20, borderRadius: 4, flexShrink: 0,
                    background: correct ? 'var(--accent2)' : 'var(--card2)',
                    color: correct ? '#0a0a0f' : 'var(--text3)',
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    fontSize: '0.65rem', fontWeight: 700, fontFamily: 'var(--font-head)',
                  }}>{KEYS[i] || i + 1}</span>
                  <span style={{ color: correct ? 'var(--accent2)' : 'var(--text2)', flex: 1 }}>{renderMathText(opt, `qopt-${q.id}-${i}`)}</span>
                </div>
              )
            })}
          </div>
          {q.correct_option == null && (
            <p style={{ fontSize: '0.76rem', color: 'var(--red, #f87171)', marginTop: '0.5rem' }}>
              No correct answer set yet. Required before this question can be approved.
            </p>
          )}

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.5rem', marginTop: '0.875rem' }}>
            {isDraft && (
              <>
                <button className="btn btn-ghost btn-sm" onClick={startEdit} disabled={busy}>Edit</button>
                <button className="btn btn-danger btn-sm" onClick={reject} disabled={busy}>
                  {busy ? <Spinner sm /> : '✕ Reject'}
                </button>
                <button className="btn btn-primary btn-sm" onClick={approve} disabled={busy}>
                  {busy ? <Spinner sm /> : '✓ Approve'}
                </button>
              </>
            )}
          </div>
        </>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="input-group">
            <label className="input-label">Question text</label>
            <textarea className="input" rows={4} value={form.text} onChange={e => setForm(f => ({ ...f, text: e.target.value }))} />
          </div>

          <div className="question-options">
            <label className="input-label">Options. Select the correct one</label>
            {form.options.map((opt, i) => (
              <div key={i} className="question-option-row">
                <button
                  type="button"
                  onClick={() => setForm(f => ({ ...f, correct_option: i }))}
                  title="Mark as correct"
                  style={{
                    width: 26, height: 26, borderRadius: 6, flexShrink: 0, cursor: 'pointer',
                    background: form.correct_option === i ? 'var(--accent2)' : 'var(--card2)',
                    color: form.correct_option === i ? '#0a0a0f' : 'var(--text3)',
                    border: 'none', fontWeight: 700, fontSize: '0.7rem', fontFamily: 'var(--font-head)',
                  }}
                >
                  {KEYS[i] || i + 1}
                </button>
                <input className="input" value={opt} onChange={e => setOption(i, e.target.value)} placeholder={`Option ${KEYS[i] || i + 1}`} />
                {form.options.length > 2 && (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => removeOption(i)}><EmojiIcon value="🗑️" /></button>
                )}
              </div>
            ))}
            {form.options.length < 6 && (
              <button type="button" className="btn btn-ghost btn-sm self-start" onClick={addOption}>+ Add option</button>
            )}
          </div>

          <div className="question-editor-grid question-editor-grid-3">
            <div className="input-group">
              <label className="input-label">Subject</label>
              <input className="input" value={form.category} onChange={e => setForm(f => ({ ...f, category: e.target.value }))} />
            </div>
            <div className="input-group">
              <label className="input-label">Chapter</label>
              <input className="input" value={form.topic} onChange={e => setForm(f => ({ ...f, topic: e.target.value }))} />
            </div>
            <Select
              label="Difficulty"
              value={form.difficulty}
              onChange={v => setForm(f => ({ ...f, difficulty: v }))}
              options={DIFFICULTIES.map(v => ({ value: v, label: v[0].toUpperCase() + v.slice(1) }))}
            />
          </div>

          <div className="flex justify-end gap-2">
            <button className="btn btn-ghost btn-sm" onClick={() => setEditing(false)} disabled={busy}>Cancel</button>
            <button className="btn btn-primary btn-sm" onClick={save} disabled={busy}>
              {busy ? <Spinner sm /> : 'Save Changes'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

// ============================================================
// PAPER DETAIL
// ============================================================

function PaperDetail({ token, toast, paper, exams, onPaperChanged, onDeleted }) {
  const [questions, setQuestions] = useState(null)
  const [loadingQuestions, setLoadingQuestions] = useState(true)
  const [fetching, setFetching] = useState(false)
  const [parsing, setParsing] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [discardingDrafts, setDiscardingDrafts] = useState(false)
  const [allowedChapters, setAllowedChapters] = useState('')
  const [forcePageImages, setForcePageImages] = useState(false)
  const [statusFilter, setStatusFilter] = useState('all')
  const [showAnswerKey, setShowAnswerKey] = useState(false)

  const exam = exams.find(e => e.id === paper.exam_id)
  const subjectName = exam?.subjects?.find(s => s.id === paper.exam_subject_id)?.name

  const loadQuestions = async () => {
    setLoadingQuestions(true)
    try {
      const data = await api.paperQuestions(token, paper.id)
      setQuestions(Array.isArray(data) ? data : [])
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setLoadingQuestions(false)
    }
  }

  // Reloads whenever this paper's own status changes -- not just when a
  // different paper is selected. This matters specifically for a
  // background auto-import job (app/services/auto_import.py ::
  // run_auto_import_job): its fetch/parse steps run entirely server-side
  // and this paper's status is only updated here via the parent's
  // silent polling (see PlatformPapers' in-flight polling effect) --
  // without also depending on paper.status, an admin who has this exact
  // paper open while its background job finishes would keep seeing a
  // stale "No questions yet" screen even after the status badge flips to
  // "Parsed", since nothing would ever re-trigger loadQuestions().
  useEffect(() => { loadQuestions() }, [paper.id, paper.status])

  const doFetch = async () => {
    setFetching(true)
    try {
      const updated = await api.fetchPaper(token, paper.id)
      toast('PDF fetched and text extracted', 'success')
      onPaperChanged(updated)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setFetching(false)
    }
  }

  const doParse = async () => {
    setParsing(true)
    try {
      const chapters = allowedChapters.split(/[,\n]/).map(c => c.trim()).filter(Boolean)
      const body = {}
      if (chapters.length) body.allowed_chapters = chapters
      if (forcePageImages) body.force_page_images = true
      const result = await api.parsePaper(token, paper.id, Object.keys(body).length ? body : null)
      toast(
        `Parsed: ${result.created_questions} created, ${result.duplicate_questions} duplicate, ${result.needs_review} need review`,
        result.created_questions > 0 ? 'success' : 'error'
      )
      const updated = await api.adminGetPaper(token, paper.id)
      // Don't also call loadQuestions() here: onPaperChanged(updated) changes
      // paper.status, which the effect above (watching [paper.id, paper.status])
      // already reloads on -- calling both fired two concurrent GET requests
      // for the same question list on every Parse click.
      onPaperChanged(updated)
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setParsing(false)
    }
  }

  // Clears every still-"draft" question this paper has produced so a
  // re-parse (typically right after this, with force_page_images ticked
  // above) isn't blocked by an old bad draft matching as a duplicate on
  // (subject, question_number) -- see is_duplicate() in
  // app/services/paper_persistence.py. Never touches approved questions.
  // This is the correct fix for "my re-parse keeps producing the same
  // garbled question" -- "Delete" below can't help here, since it only
  // works on a paper that hasn't produced any questions yet.
  const doDiscardDrafts = async () => {
    const draftCount = (questions || []).filter(q => q.status === 'draft').length
    if (!draftCount) return toast('No draft questions to discard', 'error')
    if (!await appConfirm(
      `Discard all ${draftCount} draft question(s) for this paper? Already-approved questions are never touched. ` +
      `Do this right before re-parsing (e.g. with "Use page images" on) to fix a bad extraction.`
    )) return
    setDiscardingDrafts(true)
    try {
      const result = await api.discardPaperDrafts(token, paper.id)
      toast(`Discarded ${result.discarded_count} draft question(s). Now re-parse`, 'success')
      await loadQuestions()
    } catch (err) {
      toast(err.message, 'error')
    } finally {
      setDiscardingDrafts(false)
    }
  }

  const doDelete = async (force = false) => {
    const confirmMessage = force
      ? `Permanently delete this paper AND every batch/question it produced (${draftCount} draft, ${approvedCount} approved)? This cannot be undone.`
      : `Delete this paper ingestion record? Only possible if it hasn't produced any draft questions yet.`
    if (!await appConfirm(confirmMessage)) return
    setDeleting(true)
    try {
      await api.deletePaper(token, paper.id, force)
      toast(force ? 'Paper and its questions deleted' : 'Paper deleted', 'success')
      onDeleted(paper.id)
    } catch (err) {
      // A plain (non-force) delete is blocked server-side whenever an
      // AIQuestionBatch row still exists for this paper (see DELETE
      // /admin/papers/{id} in app/routers/paper_ingestion.py) -- that can
      // be true even when `questions` here is empty (e.g. every draft this
      // paper produced was already discarded via "Discard Drafts", which
      // clears Question rows but never the batch row itself). In that
      // case hasAnyQuestions below is false, so the Force Delete button
      // was never shown -- without this fallback the admin would be stuck
      // with no way to delete a paper stuck behind an orphaned batch. Only
      // kick in for exactly that 409 case, and only offer to retry with
      // force once, so a genuine/unexpected error still surfaces normally.
      if (!force && err.status === 409) {
        if (await appConfirm(
          `${err.message}

This paper has no visible draft/approved questions left, but still has ` +
          `an underlying batch record blocking a plain delete. Force-delete it now instead? This is ` +
          `irreversible.`
        )) {
          return doDelete(true)
        }
        return
      }
      toast(err.message, 'error')
    } finally {
      setDeleting(false)
    }
  }

  const visibleQuestions = useMemo(() => {
    const list = questions || []
    if (statusFilter === 'all') return list
    if (statusFilter === 'needs_review') {
      return list.filter(q => (q.tags || []).includes('needs_review') || (q.confidence_score != null && q.confidence_score < LOW_CONFIDENCE))
    }
    return list.filter(q => q.status === statusFilter)
  }, [questions, statusFilter])

  const draftCount = (questions || []).filter(q => q.status === 'draft').length
  const approvedCount = (questions || []).filter(q => q.status === 'approved').length
  const needsReviewCount = (questions || []).filter(q => (q.tags || []).includes('needs_review') || (q.confidence_score != null && q.confidence_score < LOW_CONFIDENCE)).length
  const hasAnyQuestions = (questions || []).length > 0

  return (
    <div className="flex flex-col gap-5">
      <div className="card fade-up flex flex-col gap-4">
        <div className="flex items-start justify-between gap-3 flex-wrap">
          <div>
            <h2 className="font-head font-bold text-lg">{paper.title || `${exam?.name || 'Exam'} ${paper.year}`}</h2>
            <p className="text-sm text-white/45 mt-1">
              {exam?.name}{subjectName ? ` · ${subjectName}` : ''} · {paper.year}{paper.shift ? ` · ${paper.shift}` : ''}
            </p>
            <a href={paper.source_url} target="_blank" rel="noopener noreferrer" className="text-xs text-accent-300 hover:underline mt-1 inline-block break-all">
              {paper.source_url}
            </a>
          </div>
          <span className={paper.status === 'failed' ? 'badge-hard' : paper.status === 'parsed' ? 'badge-easy' : 'badge-gray'}>
            {STATUS_LABELS[paper.status] || paper.status}
          </span>
        </div>

        {paper.error_message && (
          <div className="p-3 bg-rose-400/10 border border-rose-400/25 rounded-xl text-sm text-rose-300">
            {paper.error_message}
          </div>
        )}

        <div className="flex items-center gap-2 flex-wrap">
          <button className="btn btn-ghost btn-sm" onClick={doFetch} disabled={fetching || paper.status === 'fetching' || paper.status === 'parsing'}>
            {fetching ? <Spinner sm /> : (paper.fetched_at ? '↻ Re-fetch PDF' : '⬇ Fetch PDF')}
          </button>
          {(questions || []).length > 0 && (
            <button className="btn btn-ghost btn-sm" onClick={() => setShowAnswerKey(true)}>
              Apply Answer Key
            </button>
          )}
          {draftCount > 0 && (
            <button
              className="btn btn-ghost btn-sm"
              onClick={doDiscardDrafts}
              disabled={discardingDrafts}
              title="Clears bad draft questions so a re-parse doesn't skip them as duplicates"
            >
              {discardingDrafts ? <Spinner sm /> : `Discard ${draftCount} Draft${draftCount === 1 ? '' : 's'}`}
            </button>
          )}
          {hasAnyQuestions ? (
            <button
              className="btn btn-danger btn-sm"
              onClick={() => doDelete(true)}
              disabled={deleting}
              title="This paper already has questions -- this permanently deletes the paper AND every batch/question it produced (drafts and approved alike)"
            >
              {deleting ? <Spinner sm /> : 'Force Delete (with questions)'}
            </button>
          ) : (
            <button
              className="btn btn-danger btn-sm"
              onClick={() => doDelete(false)}
              disabled={deleting}
            >
              {deleting ? <Spinner sm /> : 'Delete'}
            </button>
          )}
        </div>
        {hasAnyQuestions && (
          <p className="text-xs text-white/40" style={{ marginTop: '-0.5rem' }}>
            This paper already has questions. Use <strong>Discard Drafts</strong> to clear bad drafts
            before re-parsing, or <strong>Force Delete</strong> to permanently remove the paper and
            everything it produced (drafts and approved questions alike) -- irreversible.
          </p>
        )}

        {(paper.status === 'fetched' || paper.status === 'parsed' || paper.status === 'parsing') && (
          <div className="flex flex-col gap-2 pt-2 border-t border-white/10">
            <label className="input-label">Allowed chapters (comma or newline separated. Parsed questions are only ever tagged with a chapter from this list; anything else comes back blank and flagged for review)</label>
            <textarea
              className="input"
              rows={2}
              value={allowedChapters}
              onChange={e => setAllowedChapters(e.target.value)}
              placeholder="e.g. Mechanics, Thermodynamics, Optics"
            />
            <label className="flex items-center gap-2 text-sm text-white/70" style={{ cursor: 'pointer' }}>
              <input type="checkbox" checked={forcePageImages} onChange={e => setForcePageImages(e.target.checked)} />
              Use page images for every page (recommended for equation-heavy papers: JEE/NEET math, physics,
              chemistry. Where symbols/exponents/fractions can come out scrambled from text-only extraction;
              costs one extra image per page but reads notation directly off the rendered page)
            </label>
            <button className="btn btn-primary btn-sm self-end" onClick={doParse} disabled={parsing}>
              {parsing ? <Spinner sm /> : (paper.parsed_at ? '↻ Re-parse' : 'Parse Questions')}
            </button>
          </div>
        )}
      </div>

      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex gap-1.5 flex-wrap">
          {[
            ['all', `All (${(questions || []).length})`],
            ['draft', `Draft (${draftCount})`],
            ['approved', `Approved (${approvedCount})`],
            ['needs_review', `Needs review (${needsReviewCount})`],
          ].map(([value, label]) => (
            <button
              key={value}
              type="button"
              className={`btn btn-sm ${statusFilter === value ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => setStatusFilter(value)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {loadingQuestions ? (
        <Loading />
      ) : (questions || []).length === 0 ? (
        <EmptyState
          icon="🗂️"
          title="No questions yet"
          sub={paper.status === 'discovered' || paper.status === 'failed'
            ? 'Fetch the PDF, then parse it to extract draft questions.'
            : paper.status === 'fetched'
              ? 'Parse this paper to extract draft questions.'
              : 'Nothing extracted from this paper yet.'}
        />
      ) : visibleQuestions.length === 0 ? (
        <EmptyState icon="✅" title="Nothing matches this filter" />
      ) : (
        <div className="flex flex-col gap-3">
          {visibleQuestions.map((q, i) => (
            <QuestionReviewCard
              key={q.id}
              q={q}
              index={i}
              paper={paper}
              token={token}
              toast={toast}
              onChanged={loadQuestions}
            />
          ))}
        </div>
      )}

      {showAnswerKey && (
        <AnswerKeyModal
          token={token}
          toast={toast}
          paper={paper}
          onClose={() => setShowAnswerKey(false)}
          onApplied={() => { setShowAnswerKey(false); loadQuestions() }}
        />
      )}
    </div>
  )
}

// ============================================================
// MAIN
// ============================================================

export default function PlatformPapers() {
  const { token } = useAuth()
  const toast = useToast()
  const [papers, setPapers] = useState(null)
  const [loading, setLoading] = useState(true)
  const [exams, setExams] = useState([])
  const [examFilter, setExamFilter] = useState('all')
  const [selectedId, setSelectedId] = useState(null)
  const [showNew, setShowNew] = useState(false)
  const [autoSources, setAutoSources] = useState([])

  const loadPapers = async (selectAfter, { silent = false } = {}) => {
    if (!silent) setLoading(true)
    try {
      const list = await api.adminListPapers(token)
      setPapers(list)
      if (selectAfter) setSelectedId(selectAfter)
      else if (list.length && selectedId == null) setSelectedId(list[0].id)
      return list
    } catch (err) {
      toast(err.message, 'error')
      return null
    } finally {
      if (!silent) setLoading(false)
    }
  }

  useEffect(() => { if (token) loadPapers() }, [token])

  useEffect(() => {
    if (!token) return
    api.listAutoImportSources(token).then(setAutoSources).catch(() => {})
  }, [token])

  // While any paper is still discovered/fetching/parsing (whether from a
  // manual fetch/parse or an auto-import background job), poll silently
  // so the sidebar status + detail view catch up without the admin
  // having to refresh -- see run_auto_import_job in
  // app/services/auto_import.py, which advances a paper's status
  // entirely server-side/in the background.
  useEffect(() => {
    const inFlight = (papers || []).some(p => IN_FLIGHT_STATUSES.has(p.status))
    if (!inFlight) return
    const id = setInterval(() => loadPapers(undefined, { silent: true }), 4000)
    return () => clearInterval(id)
  }, [papers])

  const handleAutoImported = (newPapers) => {
    setPapers(prev => {
      const byId = new Map((prev || []).map(p => [p.id, p]))
      for (const p of newPapers) byId.set(p.id, p)
      return Array.from(byId.values())
    })
    if (newPapers.length) setSelectedId(newPapers[0].id)
  }

  // Every exam (with its subjects nested) -- used for the New Paper
  // modal's dropdowns and for showing an exam/subject name next to each
  // paper instead of a bare id.
  useEffect(() => {
    if (!token) return
    api.adminListExams(token)
      .then(list => Promise.all((Array.isArray(list) ? list : []).map(e => api.adminGetExam(token, e.id))))
      .then(setExams)
      .catch(() => {})
  }, [token])

  const visible = useMemo(() => {
    const list = papers || []
    if (examFilter === 'all') return list
    return list.filter(p => String(p.exam_id) === examFilter)
  }, [papers, examFilter])

  useEffect(() => {
    if (!visible.length) return
    if (!visible.some(p => p.id === selectedId)) setSelectedId(visible[0].id)
  }, [visible, selectedId])

  const selected = (papers || []).find(p => p.id === selectedId) || null

  const handlePaperChanged = (updated) => {
    setPapers(prev => (prev || []).map(p => p.id === updated.id ? updated : p))
  }
  const handleDeleted = (id) => {
    const remaining = (papers || []).filter(p => p.id !== id)
    setPapers(remaining)
    setSelectedId(remaining.length ? remaining[0].id : null)
  }

  if (loading && !papers) return <Loading />

  return (
    <>
      <AutoImportPanel token={token} toast={toast} sources={autoSources} onImported={handleAutoImported} />

      <div className="fade-up flex flex-wrap items-center justify-between gap-3" style={{ marginBottom: '1.25rem' }}>
        <div className="flex gap-2 flex-wrap">
          <button
            type="button"
            className={`btn btn-sm ${examFilter === 'all' ? 'btn-primary' : 'btn-ghost'}`}
            onClick={() => setExamFilter('all')}
          >
            All exams
          </button>
          {exams.map(e => (
            <button
              key={e.id}
              type="button"
              className={`btn btn-sm ${examFilter === String(e.id) ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => setExamFilter(String(e.id))}
            >
              {e.name}
            </button>
          ))}
        </div>
        <button className="btn btn-primary" onClick={() => setShowNew(true)}>+ Register Paper</button>
      </div>

      {visible.length === 0 ? (
        <EmptyState
          icon="📄"
          title={(papers || []).length ? 'No papers in this exam' : 'No papers registered yet'}
          sub={(papers || []).length
            ? 'Switch the filter above, or register one here.'
            : 'Register a public previous-year paper PDF to fetch, parse, and review its questions.'}
          action={<button className="btn btn-primary" onClick={() => setShowNew(true)}>+ Register Paper</button>}
        />
      ) : (
        <div className="grid gap-5 md:grid-cols-[300px_minmax(0,1fr)]">
          <div className="card fade-up-1 flex flex-col gap-1.5" style={{ alignSelf: 'start', maxHeight: '75vh', overflowY: 'auto' }}>
            {visible.map(p => {
              const active = p.id === selectedId
              const exam = exams.find(e => e.id === p.exam_id)
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => setSelectedId(p.id)}
                  className="text-left"
                  style={{
                    padding: '0.65rem 0.75rem', borderRadius: 12, cursor: 'pointer',
                    background: active ? 'var(--accent-dim)' : 'transparent',
                    border: `1px solid ${active ? 'rgba(110,231,183,0.25)' : 'transparent'}`,
                  }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span style={{ fontWeight: 600, color: active ? 'var(--accent)' : 'var(--text)' }}>
                      {p.title || `${exam?.name || 'Exam'} ${p.year}`}
                    </span>
                    <span className={p.status === 'failed' ? 'badge-hard' : p.status === 'parsed' ? 'badge-easy' : 'badge-gray'} style={{ flexShrink: 0 }}>
                      {STATUS_LABELS[p.status] || p.status}
                    </span>
                  </div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--text3)', marginTop: 2 }}>
                    {exam?.name} · {p.year}{p.shift ? ` · ${p.shift}` : ''}
                  </div>
                  {IN_FLIGHT_STATUSES.has(p.status) && (
                    <div style={{ marginTop: 2 }}><AutoImportProgress status={p.status} /></div>
                  )}
                </button>
              )
            })}
          </div>

          <div>
            {selected
              ? (
                <PaperDetail
                  key={selected.id}
                  token={token}
                  toast={toast}
                  paper={selected}
                  exams={exams}
                  onPaperChanged={handlePaperChanged}
                  onDeleted={handleDeleted}
                />
              )
              : <p className="text-sm text-white/40">Pick a paper on the left to review it.</p>}
          </div>
        </div>
      )}

      {showNew && (
        <NewPaperModal
          token={token}
          toast={toast}
          exams={exams}
          onClose={() => setShowNew(false)}
          onCreated={(paper) => { setShowNew(false); loadPapers(paper.id) }}
        />
      )}
    </>
  )
}
