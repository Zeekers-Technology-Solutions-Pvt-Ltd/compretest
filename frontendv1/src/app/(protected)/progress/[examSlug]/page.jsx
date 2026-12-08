'use client'

// Weak/strong subject & chapter breakdown for one exam -- pulls
// GET /user/exams/{slug}/insights (app/routers/user.py, backed by the
// pure analysis in app/services/student_insights.py) and renders it.
// Mirrors the direct api.xxx(token, id) fetch pattern used by
// /results/[id] rather than going through DataContext -- this is a
// single-exam detail view, not a list that benefits from cross-page
// caching.

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { Loading, EmptyState } from '../../../../components/Shared'
import EmojiIcon from '@/components/EmojiIcon'

const STATUS_META = {
  weak: { label: 'Weak', cls: 'badge-hard' },
  avoided: { label: 'Avoided', cls: 'badge-hard' },
  average: { label: 'Average', cls: 'badge-medium' },
  strong: { label: 'Strong', cls: 'badge-easy' },
  insufficient_data: { label: 'Not enough data', cls: 'badge-gray' },
  not_covered: { label: 'Not attempted', cls: 'badge-gray' },
}

function StatusBadge({ status }) {
  const meta = STATUS_META[status] || STATUS_META.insufficient_data
  return <span className={meta.cls}>{meta.label}</span>
}

// Deliberately not reusing the .progress-fill CSS class here -- it bakes
// in a fixed accent gradient (see globals.css), but this bar's whole
// point is to change color with accuracy (red/amber/green), which a
// plain Tailwind bg-* utility can't override on top of a gradient
// background-image.
function AccuracyBar({ value }) {
  const pct = value == null ? 0 : Math.max(0, Math.min(100, value))
  const color = value == null ? 'bg-white/15' : pct < 50 ? 'bg-rose-400' : pct < 75 ? 'bg-amber-400' : 'bg-emerald-400'
  return (
    <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
      <div className={`h-full rounded-full transition-all duration-300 ease-out ${color}`} style={{ width: `${pct}%` }} />
    </div>
  )
}

export default function ExamInsights() {
  const { examSlug } = useParams()
  const { token } = useAuth()
  const router = useRouter()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    setData(null)
    setError('')
    api.examInsights(token, examSlug)
      .then(setData)
      .catch(e => setError(e.message || 'Could not load progress'))
  }, [examSlug, token])

  if (error) {
    return (
      <div className="page-wrap">
        <div className="glass-panel text-center p-12">
          <div className="text-3xl mb-4"><EmojiIcon value="❌" /></div>
          <h2 className="font-head font-bold mb-2">Couldn&apos;t load progress</h2>
          <p className="text-white/40 mb-6">{error}</p>
          <button className="btn btn-ghost" onClick={() => router.push('/progress')}>← Back to My Progress</button>
        </div>
      </div>
    )
  }
  if (!data) return <Loading />

  const { exam, has_data, overall, subjects, weak_chapters, strong_chapters, difficulty, attempts, uncovered_subjects, insights } = data

  return (
    <div className="page-wrap">
      <nav aria-label="Breadcrumb" className="fade-up flex items-center gap-1.5 text-xs meta-text">
        <Link href="/progress" className="hover:underline">My Progress</Link>
        <span aria-hidden="true">/</span>
        <span className="body-text font-medium">{exam.name}</span>
      </nav>

      <div className="page-header fade-up">
        <h1 className="page-title">{exam.name} — Weak Areas</h1>
        <p className="page-sub">Based on every {exam.name} test you&apos;ve submitted</p>
      </div>

      {!has_data ? (
        <EmptyState
          icon="📊"
          title="No attempts yet"
          sub={`Take a ${exam.name} mock test to see your subject and chapter breakdown here.`}
          action={<button className="btn btn-primary" onClick={() => router.push(`/exams/${exam.slug}`)}>Browse {exam.name} tests →</button>}
        />
      ) : (
        <>
          {/* Overall stats */}
          <section className="stats-grid fade-up-1">
            <div className="stat-card">
              <div className="stat-label">Overall accuracy</div>
              <div className="stat-value">{overall.accuracy != null ? `${overall.accuracy}%` : '—'}</div>
              <div className="stat-sub">{overall.attempted} of {overall.total} questions attempted</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Average score</div>
              <div className="stat-value">{overall.average_percentage != null ? `${overall.average_percentage}%` : '—'}</div>
              <div className="stat-sub">Across {overall.attempts} {overall.attempts === 1 ? 'test' : 'tests'}</div>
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
              <h2 className="font-head font-bold text-lg heading-text mb-4">Weakest chapters</h2>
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
