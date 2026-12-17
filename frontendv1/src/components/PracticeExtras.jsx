'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { Select, Spinner } from './Shared'

export const ymd = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

const KIND_OPTIONS = [
  { value: 'essay', label: 'Essay / descriptive' },
  { value: 'code', label: 'Coding problem' },
]
const DIFF_OPTIONS = [
  { value: 'easy', label: 'Easy' },
  { value: 'medium', label: 'Medium' },
  { value: 'hard', label: 'Hard' },
]
const VERDICT = {
  correct: { label: 'Correct', cls: 'result-pill is-pass' },
  partial: { label: 'Partially correct', cls: 'risk-pill risk-medium' },
  incorrect: { label: 'Incorrect', cls: 'result-pill is-fail' },
}

/* ── Calendar: days with practice are marked; pick a day to review it ───────── */
export function PracticeCalendar({ token, selected, onSelect }) {
  const [cursor, setCursor] = useState(() => { const d = new Date(); d.setDate(1); return d })
  const [days, setDays] = useState({})
  const month = `${cursor.getFullYear()}-${String(cursor.getMonth() + 1).padStart(2, '0')}`

  useEffect(() => {
    let cancelled = false
    api.studentAiCalendar(token, month).then(r => { if (!cancelled) setDays(r.days || {}) }).catch(() => {})
    return () => { cancelled = true }
  }, [token, month, selected])

  const cells = useMemo(() => {
    const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1)
    const lead = first.getDay()
    const total = new Date(cursor.getFullYear(), cursor.getMonth() + 1, 0).getDate()
    return [...Array(lead).fill(null), ...Array.from({ length: total }, (_, i) => new Date(cursor.getFullYear(), cursor.getMonth(), i + 1))]
  }, [cursor])
  const today = ymd(new Date())
  const shift = n => setCursor(c => new Date(c.getFullYear(), c.getMonth() + n, 1))

  return (
    <div className="surface practice-cal">
      <div className="practice-cal-head">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => shift(-1)} aria-label="Previous month">‹</button>
        <div className="font-head font-bold heading-text">{cursor.toLocaleString('en-US', { month: 'long', year: 'numeric' })}</div>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => shift(1)} aria-label="Next month">›</button>
      </div>
      <div className="practice-cal-grid">
        {['S', 'M', 'T', 'W', 'T', 'F', 'S'].map((d, i) => <span key={i} className="practice-cal-dow">{d}</span>)}
        {cells.map((d, i) => {
          if (!d) return <span key={`e${i}`} />
          const key = ymd(d)
          const info = days[key]
          const count = info ? (info.mcq || 0) + (info.written || 0) : 0
          return (
            <button
              type="button"
              key={key}
              className={`practice-cal-day ${key === selected ? 'is-selected' : ''} ${key === today ? 'is-today' : ''} ${count ? 'has-data' : ''}`}
              onClick={() => onSelect(key)}
              title={count ? `${count} question${count === 1 ? '' : 's'} practiced` : 'No practice'}
            >
              {d.getDate()}
              {count > 0 && <i aria-hidden="true" />}
            </button>
          )
        })}
      </div>
      <div className="practice-cal-foot">
        <span className="text-xs meta-text">{selected === today ? 'Showing today' : `Showing ${selected}`}</span>
        {selected !== today && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { onSelect(today); setCursor(new Date(new Date().getFullYear(), new Date().getMonth(), 1)) }}>Back to today</button>}
      </div>
    </div>
  )
}

/* ── Essay / coding practice, graded by Gemini ───────────────────────────────── */
export function WrittenItem({ item, token, toast, onChanged, onDeleted, defaultOpen, selected, onToggleSelect }) {
  const [open, setOpen] = useState(!!defaultOpen)
  const [answer, setAnswer] = useState(item.answer_text || '')
  const [busy, setBusy] = useState(false)
  const [retrying, setRetrying] = useState(false)
  const [reported, setReported] = useState(!!item.reported)
  const [startedAt, setStartedAt] = useState(() => Date.now())
  const verdict = item.verdict ? VERDICT[item.verdict] : null
  const showEditor = !item.answered || retrying

  const submit = async () => {
    if (!answer.trim()) { toast('Write your answer first', 'error'); return }
    setBusy(true)
    try {
      const res = await api.studentAiWrittenSubmit(token, item.id, { answer_text: answer, seconds: Math.round((Date.now() - startedAt) / 1000) })
      setRetrying(false)
      onChanged(res)
    } catch (e) {
      toast(e.message || 'Could not grade this answer', 'error')
    } finally {
      setBusy(false)
    }
  }

  const retry = () => {
    setRetrying(true)
    setStartedAt(Date.now())
  }

  const report = async () => {
    if (reported) return
    try {
      await api.studentAiWrittenReport(token, item.id)
      setReported(true)
      toast('Question reported. Thanks for the feedback.', 'success')
    } catch (e) {
      toast(e.message || 'Could not report this question', 'error')
    }
  }

  const remove = async () => {
    try {
      await api.studentAiWrittenDelete(token, item.id)
      onDeleted?.(item.id)
      toast('Question removed.', 'success')
    } catch (e) {
      toast(e.message || 'Could not remove this question', 'error')
    }
  }

  return (
    <div className="practice-item surface">
      <button type="button" className="practice-item-head" onClick={() => setOpen(o => !o)} aria-expanded={open}>
        {onToggleSelect && (
          <input
            type="checkbox"
            checked={!!selected}
            onClick={e => e.stopPropagation()}
            onChange={() => onToggleSelect(item)}
            aria-label="Select question for export"
            className="shrink-0 cursor-pointer"
          />
        )}
        <span className="practice-item-kind">{item.kind === 'code' ? 'Code' : 'Essay'}</span>
        <span className="practice-item-title">{item.prompt.split('\n')[0].slice(0, 110)}</span>
        <span className="practice-item-meta">
          <span className="text-xs meta-text capitalize">{item.difficulty} · {item.marks} marks</span>
          {verdict ? <span className={verdict.cls}>{verdict.label}</span> : <span className="result-pill is-na">Not attempted</span>}
        </span>
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={`practice-chevron ${open ? 'is-open' : ''}`} aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
      </button>
      {open && (
        <div className="practice-item-body">
          <p className="practice-prompt">{item.prompt}</p>
          {showEditor ? (
            <>
              <textarea
                className={`input ${item.kind === 'code' ? 'font-mono' : ''}`}
                rows={item.kind === 'code' ? 10 : 7}
                placeholder={item.kind === 'code' ? 'Write your solution in any language…' : 'Write your answer…'}
                value={answer}
                onChange={e => setAnswer(e.target.value)}
                spellCheck={item.kind !== 'code'}
              />
              <div className="flex justify-between items-center gap-2 flex-wrap">
                {retrying ? (
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRetrying(false)} disabled={busy}>Cancel</button>
                ) : <span />}
                <button className="btn btn-primary" onClick={submit} disabled={busy}>{busy ? <Spinner sm /> : 'Submit for checking'}</button>
              </div>
            </>
          ) : (
            <div className="practice-result">
              <div className="flex items-center gap-3 flex-wrap">
                <span className={verdict?.cls}>{verdict?.label}</span>
                <span className="font-head font-bold heading-text">{item.score} / {item.marks} marks</span>
              </div>
              <div><div className="practice-label">Your answer</div><pre className="practice-pre">{item.answer_text}</pre></div>
              <div><div className="practice-label">Feedback</div><p className="practice-prompt">{item.feedback}</p></div>
              {item.rubric?.length > 0 && <div><div className="practice-label">What a full answer covers</div><ul className="practice-list">{item.rubric.map((r, i) => <li key={i}>{r}</li>)}</ul></div>}
              <div><div className="practice-label">Model answer</div><pre className="practice-pre">{item.model_answer}</pre></div>
            </div>
          )}
          <div className="flex items-center justify-between gap-2 pt-3 border-t border-[var(--border)]">
            <div>
              {item.answered && !retrying && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={retry}>Try again</button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button type="button" className="btn btn-ghost btn-sm" onClick={report} disabled={reported}>
                {reported ? 'Reported' : 'Report'}
              </button>
              <button type="button" className="btn btn-ghost btn-sm text-rose-500 hover:text-rose-400" onClick={remove}>
                Remove
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export function WrittenPractice({ token, toast, exam, date, today, showForm = true, refreshKey = 0 }) {
  const [topic, setTopic] = useState('')
  const [kind, setKind] = useState('essay')
  const [difficulty, setDifficulty] = useState('medium')
  const [busy, setBusy] = useState(false)
  const [items, setItems] = useState([])
  const [freshId, setFreshId] = useState(null)

  const load = useCallback(() => {
    api.studentAiWrittenList(token, date).then(setItems).catch(() => setItems([]))
  }, [token, date])
  useEffect(() => { load() }, [load, refreshKey])

  const generate = async () => {
    if (topic.trim().length < 2) { toast('Enter a topic first', 'error'); return }
    setBusy(true)
    try {
      const q = await api.studentAiWrittenGenerate(token, { exam, topic: topic.trim(), kind, difficulty })
      setFreshId(q.id)
      setItems(prev => [q, ...prev])
      toast('Question ready. Write your answer below.', 'success')
    } catch (e) {
      toast(e.message || 'Could not generate a question', 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="fade-up-2 flex flex-col gap-4">
      {showForm && <div className="surface p-5 flex flex-col gap-4">
        <div>
          <h2 className="font-head font-bold text-lg heading-text">Essay and coding practice</h2>
          <p className="text-sm meta-text mt-1">Get one elaborate question, write your answer, and Gemini checks the logic and main content, then marks it correct, partly correct or incorrect.</p>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <Select label="Type" value={kind} options={KIND_OPTIONS} onChange={setKind} disabled={busy} />
          <Select label="Difficulty" value={difficulty} options={DIFF_OPTIONS} onChange={setDifficulty} disabled={busy} />
          <div className="input-group">
            <label className="input-label">Marks</label>
            <div className="input" style={{ display: 'flex', alignItems: 'center' }}>{({ easy: 5, medium: 8, hard: 10 })[difficulty]} marks</div>
          </div>
        </div>
        <div className="input-group">
          <label className="input-label">Topic</label>
          <input className="input" placeholder={kind === 'code' ? 'e.g. Binary search trees, SQL window functions' : 'e.g. Normalization in DBMS, Causes of the 1857 revolt'} value={topic} onChange={e => setTopic(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') generate() }} disabled={busy} />
        </div>
        <div><button className="btn btn-primary" onClick={generate} disabled={busy}>{busy ? <Spinner sm /> : 'Generate question'}</button></div>
      </div>}

      {items.length > 0 && (
        <div className="flex flex-col gap-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider meta-text">{date === today ? "Today's written questions" : `Written questions on ${date}`}</h3>
          {items.map(it => (
            <WrittenItem key={it.id} item={it} token={token} toast={toast} defaultOpen={it.id === freshId}
              onChanged={res => setItems(prev => prev.map(p => p.id === res.id ? res : p))}
              onDeleted={id => setItems(prev => prev.filter(p => p.id !== id))} />
          ))}
        </div>
      )}
    </section>
  )
}
