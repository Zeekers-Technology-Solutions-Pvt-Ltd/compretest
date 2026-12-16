'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { useData } from '../../../context/DataContext'
import { Loading, DiffBadge, EmptyState } from '../../../components/Shared'
import AiQuizHistory from '../../../components/AiQuizHistory'

export default function Results() {
  const { myResults } = useData()
  const router = useRouter()
  // Timed quizzes taken from AI Practice are listed below the regular results.
  const [aiCount, setAiCount] = useState(0)
  useEffect(() => { myResults.load() }, [])

  const results   = myResults.data ?? []
  const firstLoad = myResults.data === null && myResults.loading

  if (firstLoad) return <Loading />

  // Guard against division by zero: a result whose quiz had 0 questions
  // (e.g. an empty/misconfigured question bank -- see the same guard now
  // added to TakeQuiz.jsx/PublicTakeQuiz.jsx) previously produced NaN%
  // here instead of a real percentage, both in the stat cards below and
  // every row of the list/table.
  const scored = results.filter(r => r.total > 0)

  const avgScore = scored.length
    ? Math.round(scored.reduce((a, r) => a + (r.score / r.total) * 100, 0) / scored.length)
    : 0
  const best = scored.length
    ? Math.round(Math.max(...scored.map(r => (r.score / r.total) * 100)))
    : 0

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">My Results</h1>
        <p className="page-sub">Review your quiz history and scores</p>
      </div>

      {results.length > 0 && (
        <section className="grid grid-cols-1 sm:grid-cols-3 gap-4 fade-up-1">
          <div className="surface p-5 flex items-center gap-4">
            <span className="icon-chip" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
                <rect x="5" y="4" width="14" height="17" rx="2" /><path d="M9 4.5V3h6v1.5M9 10h6M9 14h6M9 18h3" />
              </svg>
            </span>
            <div className="min-w-0">
              <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">Total Attempts</div>
              <div className="font-head font-extrabold text-2xl leading-tight heading-text">{results.length}</div>
              <div className="text-xs meta-text truncate">Quizzes submitted</div>
            </div>
          </div>
          <div className="surface p-5 flex items-center gap-4">
            <span className="icon-chip" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
                <path d="M4 19V5M4 19h16" /><path d="m7 15 4-4 3 2 5-6" />
              </svg>
            </span>
            <div className="min-w-0">
              <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">Avg. Score</div>
              <div className="font-head font-extrabold text-2xl leading-tight heading-text">
                {avgScore}<span className="text-base font-semibold meta-text ml-0.5">%</span>
              </div>
              <div className="text-xs meta-text truncate">Across all tests</div>
            </div>
          </div>
          <div className="surface p-5 flex items-center gap-4">
            <span className="icon-chip" aria-hidden="true">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
                <path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0V4Z" /><path d="M7 6H4v2a3 3 0 0 0 3 3M17 6h3v2a3 3 0 0 1-3 3" />
              </svg>
            </span>
            <div className="min-w-0">
              <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">Best Score</div>
              <div className="font-head font-extrabold text-2xl leading-tight heading-text" style={{ color: 'var(--accent)' }}>
                {best}<span className="text-base font-semibold meta-text ml-0.5">%</span>
              </div>
              <div className="text-xs meta-text truncate">Personal best</div>
            </div>
          </div>
        </section>
      )}

      {results.length === 0
        ? (aiCount > 0 ? null : <EmptyState icon="🏆" title="No results yet" sub="Take a quiz to see your results here."
            action={<button className="btn btn-primary" onClick={() => router.push('/quizzes')}>Browse Quizzes →</button>}
          />)
        : <>
            {/* Mobile: stacked cards (tables don't work well on small screens) */}
            <div className="flex flex-col gap-3 md:hidden fade-up-2">
              {results.map(r => {
                const pct = r.total > 0 ? Math.round((r.score / r.total) * 100) : null
                const colorCls = pct == null ? 'meta-text' : pct >= 80 ? 'text-emerald-500 dark:text-emerald-400' : pct >= 60 ? 'text-indigo-600 dark:text-indigo-400' : pct >= 40 ? 'text-amber-600 dark:text-amber-400' : 'text-rose-600 dark:text-rose-400'
                return (
                  <div key={r.id} className="surface p-4 flex flex-col gap-2 cursor-pointer" onClick={() => router.push(`/results/${r.id}`)}>
                    <div className="flex justify-between items-start gap-2">
                      <div className="font-semibold text-sm heading-text min-w-0 break-words">{r.quiz_title}</div>
                      <span className={`font-head font-extrabold text-lg shrink-0 ${colorCls}`}>{pct != null ? `${pct}%` : '—'}</span>
                    </div>
                    <div className="flex justify-between items-center">
                      <DiffBadge level={r.difficulty} />
                      <span className="text-xs font-medium meta-text">{r.score}/{r.total} · {new Date(r.submitted_at).toLocaleDateString()}</span>
                    </div>
                    {r.percentile != null && (
                      <div className="text-xs meta-text">Better than <b className="heading-text">{r.percentile}%</b> of test-takers</div>
                    )}
                  </div>
                )
              })}
            </div>

            {/* Desktop: full table */}
            <div className="surface p-0 overflow-hidden fade-up-2 hidden md:block">
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Quiz</th><th>Difficulty</th>
                      <th>Score</th>
                      <th>Pct.</th>
                      <th>Percentile</th>
                      <th>Submitted</th><th></th>
                    </tr>
                  </thead>
                  <tbody>
                    {results.map(r => {
                      const pct = r.total > 0 ? Math.round((r.score / r.total) * 100) : null
                      const colorCls = pct == null ? 'meta-text' : pct >= 80 ? 'text-emerald-500 dark:text-emerald-400' : pct >= 60 ? 'text-indigo-600 dark:text-indigo-400' : pct >= 40 ? 'text-amber-600 dark:text-amber-400' : 'text-rose-600 dark:text-rose-400'
                      return (
                        <tr key={r.id} className="cursor-pointer" onClick={() => router.push(`/results/${r.id}`)}>
                          <td className="font-semibold heading-text">{r.quiz_title}</td>
                          <td><DiffBadge level={r.difficulty} /></td>
                          <td className="font-head font-bold heading-text">{r.score}/{r.total}</td>
                          <td><span className={`font-head font-extrabold ${colorCls}`}>{pct != null ? `${pct}%` : '—'}</span></td>
                          <td>{r.percentile != null ? <span className="font-head font-bold heading-text">{r.percentile}<span className="meta-text text-xs">th</span></span> : <span className="meta-text">—</span>}</td>
                          <td className="meta-text">{new Date(r.submitted_at).toLocaleDateString()}</td>
                          <td>
                            <button className="btn btn-ghost btn-sm"
                              onClick={e => { e.stopPropagation(); router.push(`/results/${r.id}`) }}>
                              Review →
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </>
      }

      <AiQuizHistory
        limit={50}
        onLoaded={setAiCount}
        title="AI Practice timed quizzes"
        subtitle="Timed quizzes you took from AI Practice. Score, time and a full review of each."
      />
    </div>
  )
}
