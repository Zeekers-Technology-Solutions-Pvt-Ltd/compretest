'use client'

// Complete, cross-exam student performance analysis -- "My Analysis" in
// the sidebar. Pulls GET /user/analysis (app/routers/user.py, backed by
// app/services/student_insights.py::load_all_records + analyze()) for the
// fast numeric breakdown, and offers a separate opt-in "Generate AI
// Analysis" button that calls POST /user/analysis/ai-summary (Gemini
// narrative on top of the same numbers -- see
// app/services/study_resources.py) since that call is slower and costs
// tokens, so it never fires just from opening the page.
//
// Distinct from /progress/[examSlug] (weak areas for ONE exam): this is
// every submitted attempt across every quiz the student has ever taken,
// plus a question-type breakdown that the single-exam page doesn't show.
// Shares the same status-badge/accuracy-bar visual language as that page
// on purpose, so a student recognizes the same "weak/average/strong"
// vocabulary in both places.

import { useEffect, useState } from 'react'
import { useAuth } from '../../../context/AuthContext'
import { useToast } from '../../../context/ToastContext'
import { api } from '../../../api'
import { Loading, EmptyState, Spinner } from '../../../components/Shared'

const STATUS_META = {
  weak: { label: 'Weak', cls: 'badge-hard' },
  avoided: { label: 'Avoided', cls: 'badge-hard' },
  average: { label: 'Average', cls: 'badge-medium' },
  strong: { label: 'Strong', cls: 'badge-easy' },
  insufficient_data: { label: 'Not enough data', cls: 'badge-gray' },
  not_covered: { label: 'Not attempted', cls: 'badge-gray' },
}

const QUESTION_TYPE_LABELS = {
  multiple_choice: 'Multiple Choice',
  true_false: 'True / False',
  multiple_select: 'Multiple Select',
  short_answer: 'Short Answer',
  matching: 'Matching',
  essay: 'Essay',
  unknown: 'Unclassified',
}

function StatusBadge({ status }) {
  const meta = STATUS_META[status] || STATUS_META.insufficient_data
  return <span className={meta.cls}>{meta.label}</span>
}

// Same rationale as the identical component in /progress/[examSlug]: the
// bar's color has to change with accuracy (red/amber/green), which the
// fixed-gradient .progress-fill class can't do.
function AccuracyBar({ value }) {
  const pct = value == null ? 0 : Math.max(0, Math.min(100, value))
  const color = value == null ? 'bg-white/15' : pct < 50 ? 'bg-rose-400' : pct < 75 ? 'bg-amber-400' : 'bg-emerald-400'
  return (
    <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
      <div className={`h-full rounded-full transition-all duration-300 ease-out ${color}`} style={{ width: `${pct}%` }} />
    </div>
  )
}

// Minimal renderer for the narrow markdown subset the AI-summary prompt
// asks Gemini to use (see app/services/study_resources.py::_build_prompt:
// "## " section headings, "- "/"* " bullet lines, "**bold**" inline, plain
// paragraphs, no code fences, no tables). Deliberately not a full
// markdown library -- there's no markdown renderer anywhere else in this
// codebase (chat messages elsewhere just render as pre-wrap plain text),
// and pulling one in for this single AI paragraph isn't worth a new
// dependency. Falls back gracefully on anything outside that subset --
// an unrecognized line is just rendered as its own paragraph.
function renderInline(text, keyPrefix) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g)
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={`${keyPrefix}-${i}`}>{part.slice(2, -2)}</strong>
    }
    return <span key={`${keyPrefix}-${i}`}>{part}</span>
  })
}

function AiSummaryText({ text }) {
  const lines = text.split('\n')
  const blocks = []
  let currentList = null

  const flushList = () => {
    if (currentList) {
      blocks.push({ type: 'ul', items: currentList })
      currentList = null
    }
  }

  lines.forEach((rawLine, i) => {
    const line = rawLine.trim()
    if (!line) {
      flushList()
      return
    }
    if (line.startsWith('## ')) {
      flushList()
      blocks.push({ type: 'h3', text: line.slice(3).trim(), key: i })
    } else if (line.startsWith('- ') || line.startsWith('* ')) {
      if (!currentList) currentList = []
      currentList.push(line.slice(2).trim())
    } else {
      flushList()
      blocks.push({ type: 'p', text: line, key: i })
    }
  })
  flushList()

  return (
    <div className="flex flex-col gap-3">
      {blocks.map((block, i) => {
        if (block.type === 'h3') {
          return <h3 key={i} className="font-head font-bold text-base heading-text mt-2 first:mt-0">{renderInline(block.text, `h-${i}`)}</h3>
        }
        if (block.type === 'ul') {
          return (
            <ul key={i} className="flex flex-col gap-1.5 pl-1">
              {block.items.map((item, j) => (
                <li key={j} className="text-sm body-text flex gap-2">
                  <span className="shrink-0" style={{ color: 'var(--accent)' }}>›</span>
                  <span>{renderInline(item, `li-${i}-${j}`)}</span>
                </li>
              ))}
            </ul>
          )
        }
        return <p key={i} className="text-sm body-text leading-relaxed">{renderInline(block.text, `p-${i}`)}</p>
      })}
    </div>
  )
}

export default function StudentAnalysis() {
  const { token } = useAuth()
  const toast = useToast()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [aiSummary, setAiSummary] = useState(null)
  const [aiLoading, setAiLoading] = useState(false)

  useEffect(() => {
    api.studentAnalysis(token)
      .then(setData)
      .catch(e => setError(e.message || 'Could not load your analysis'))
  }, [token])

  const generateAiSummary = async () => {
    setAiLoading(true)
    try {
      const result = await api.studentAnalysisAiSummary(token)
      setAiSummary(result.ai_summary)
    } catch (e) {
      toast(e.message || 'Could not generate AI analysis', 'error')
    } finally {
      setAiLoading(false)
    }
  }

  if (error) {
    return <EmptyState icon="⚠️" title="Couldn't load your analysis" sub={error} />
  }
  if (!data) return <Loading />

  const {
    has_data, overall, subjects, weak_chapters, strong_chapters,
    difficulty, question_types, attempts, uncovered_subjects, insights,
  } = data

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">My Analysis</h1>
        <p className="page-sub">A complete look across every test you&apos;ve taken — subjects, topics, question types, and where to focus next.</p>
      </div>

      {!has_data ? (
        <EmptyState
          icon="📊"
          title="No attempts yet"
          sub="Take a test to see your complete performance analysis here."
        />
      ) : (
        <>
          {/* Overall stats */}
          <section className="stats-grid fade-up-1">
            <div className="stat-card">
              <div className="stat-label">Tests taken</div>
              <div className="stat-value">{overall.attempts}</div>
              <div className="stat-sub">{overall.questions_seen} questions seen</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Overall accuracy</div>
              <div className="stat-value">{overall.accuracy != null ? `${overall.accuracy}%` : '—'}</div>
              <div className="stat-sub">{overall.attempted} of {overall.total} questions attempted</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Average score</div>
              <div className="stat-value">{overall.average_percentage != null ? `${overall.average_percentage}%` : '—'}</div>
              <div className="stat-sub">Best: {overall.best_percentage != null ? `${overall.best_percentage}%` : '—'}</div>
            </div>
            <div className="stat-card">
              <div
                className="stat-value"
                style={overall.trend_delta > 0 ? { color: 'var(--accent2)' } : overall.trend_delta < 0 ? { color: '#f87171' } : undefined}
              >
                {overall.trend_delta == null ? '—' : `${overall.trend_delta > 0 ? '+' : ''}${overall.trend_delta}%`}
              </div>
              <div className="stat-label">Trend</div>
              <div className="stat-sub">{overall.trend_delta == null ? 'Take more tests to see a trend' : 'vs. your first tests'}</div>
            </div>
          </section>

          {/* AI Analysis */}
          <section className="surface p-5 fade-up-1">
            <div className="flex items-center justify-between gap-3 flex-wrap mb-1">
              <h2 className="font-head font-bold text-base heading-text">✨ AI Analysis</h2>
              {!aiSummary && (
                <button className="btn btn-primary btn-sm" onClick={generateAiSummary} disabled={aiLoading}>
                  {aiLoading ? <Spinner sm /> : 'Generate AI Analysis'}
                </button>
              )}
            </div>
            {!aiSummary && !aiLoading && (
              <p className="text-sm meta-text mt-2">Get a personalized, written breakdown of your strengths, weak topics, and what to study next.</p>
            )}
            {aiLoading && (
              <div className="flex items-center gap-2 mt-3 text-sm meta-text">
                <Spinner sm /> Analyzing your performance…
              </div>
            )}
            {aiSummary && (
              <div className="mt-3">
                <AiSummaryText text={aiSummary} />
              </div>
            )}
          </section>

          {/* Plain-English tips from rule_insights() */}
          {insights?.length > 0 && (
            <section className="surface p-5 fade-up-1">
              <h2 className="font-head font-bold text-base heading-text mb-3">What to work on</h2>
              <ul className="flex flex-col gap-2">
                {insights.map((tip, i) => (
                  <li key={i} className="text-sm body-text flex gap-2">
                    <span className="shrink-0" style={{ color: 'var(--accent)' }}>›</span>
                    <span>{tip}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* Subject breakdown */}
          {subjects?.length > 0 && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">By subject</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {subjects.map(s => (
                  <div key={s.name} className="surface p-5 flex flex-col gap-2.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-head font-bold heading-text">{s.name}</span>
                      <StatusBadge status={s.status} />
                    </div>
                    <AccuracyBar value={s.accuracy} />
                    <div className="flex justify-between text-xs meta-text">
                      <span>{s.accuracy != null ? `${s.accuracy}% accuracy` : 'No data yet'}</span>
                      <span>{s.attempted} of {s.total} attempted</span>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Weakest chapters */}
          {weak_chapters?.length > 0 && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">Topics that need the most improvement</h2>
              <div className="card fade-up-2 !p-0">
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr><th>Chapter</th><th>Subject</th><th>Accuracy</th><th>Status</th></tr>
                    </thead>
                    <tbody>
                      {weak_chapters.map((c, i) => (
                        <tr key={`${c.subject}-${c.chapter}-${i}`}>
                          <td className="font-medium">{c.chapter}</td>
                          <td>{c.subject}</td>
                          <td>{c.accuracy != null ? `${c.accuracy}%` : '—'}</td>
                          <td><StatusBadge status={c.status} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          )}

          {/* Strongest chapters */}
          {strong_chapters?.length > 0 && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">Strongest chapters</h2>
              <div className="flex flex-wrap gap-2">
                {strong_chapters.map((c, i) => (
                  <span key={`${c.subject}-${c.chapter}-${i}`} className="chip">
                    {c.chapter} · {c.accuracy}%
                  </span>
                ))}
              </div>
            </section>
          )}

          {/* Question type breakdown */}
          {question_types?.length > 0 && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">By question type</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
                {question_types.map(t => (
                  <div key={t.type} className="surface p-4 flex flex-col gap-2">
                    <div className="flex justify-between items-center">
                      <span className="text-sm font-semibold heading-text">{QUESTION_TYPE_LABELS[t.type] || t.type}</span>
                      <span className="text-xs meta-text">{t.accuracy != null ? `${t.accuracy}%` : '—'}</span>
                    </div>
                    <AccuracyBar value={t.accuracy} />
                    <div className="text-xs meta-text">{t.attempted} of {t.total} attempted</div>
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Difficulty breakdown */}
          {difficulty?.length > 0 && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">By difficulty</h2>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                {difficulty.map(d => (
                  <div key={d.level} className="surface p-4 flex flex-col gap-2">
                    <div className="flex justify-between items-center">
                      <span className="text-sm font-semibold heading-text capitalize">{d.level}</span>
                      <span className="text-xs meta-text">{d.accuracy != null ? `${d.accuracy}%` : '—'}</span>
                    </div>
                    <AccuracyBar value={d.accuracy} />
                  </div>
                ))}
              </div>
            </section>
          )}

          {/* Attempt history */}
          {attempts?.length > 0 && (
            <section className="fade-up-2">
              <h2 className="font-head font-bold text-lg heading-text mb-4">Attempt history</h2>
              <div className="card fade-up-2 !p-0">
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr><th>Test</th><th>Correct</th><th>Wrong</th><th>Skipped</th><th>Accuracy</th></tr>
                    </thead>
                    <tbody>
                      {attempts.map(a => (
                        <tr key={a.attempt_id}>
                          <td className="font-medium">{a.quiz_title}</td>
                          <td>{a.correct}</td>
                          <td>{a.wrong}</td>
                          <td>{a.skipped}</td>
                          <td>{a.accuracy != null ? `${a.accuracy}%` : '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </section>
          )}

          {/* Not-yet-attempted subjects */}
          {uncovered_subjects?.length > 0 && (
            <section className="fade-up-2">
              <div className="surface p-4 flex items-center gap-2 flex-wrap">
                <span className="text-xs font-semibold uppercase tracking-wider meta-text">Not attempted yet</span>
                {uncovered_subjects.map(s => <span key={s} className="tag">{s}</span>)}
              </div>
            </section>
          )}
        </>
      )}
    </div>
  )
}
