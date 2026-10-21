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
        <div className="stats-grid fade-up-1">
          <div className="stat-card">
            <div className="stat-label">Total Attempts</div>
            <div className="stat-value">{results.length}</div>
            <div className="stat-sub">Quizzes submitted</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Avg. Score</div>
            <div className="stat-value">
              {avgScore}<span className="text-base text-white/40">%</span>
            </div>
            <div className="stat-sub">Across all tests</div>
          </div>
          <div className="stat-card">
            <div className="stat-label">Best Score</div>
            <div className="stat-value text-accent-400">
              {best}<span className="text-base text-white/40">%</span>
            </div>
            <div className="stat-sub">Personal best</div>
          </div>
        </div>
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
                const colorCls = pct == null ? 'text-white/40' : pct >= 80 ? 'text-accent-400' : pct >= 60 ? 'text-[#5fdcff]' : pct >= 40 ? 'text-amber-400' : 'text-rose-400'
                return (
                  <div key={r.id} className="glass-panel p-4 flex flex-col gap-2 cursor-pointer" onClick={() => router.push(`/results/${r.id}`)}>
                    <div className="flex justify-between items-start gap-2">
                      <div className="font-medium text-sm text-white/90 min-w-0 break-words">{r.quiz_title}</div>
                      <span className={`font-head font-bold text-lg shrink-0 ${colorCls}`}>{pct != null ? `${pct}%` : '—'}</span>
                    </div>
                    <div className="flex justify-between items-center">
                      <DiffBadge level={r.difficulty} />
                      <span className="text-xs text-white/40">{r.score}/{r.total} · {new Date(r.submitted_at).toLocaleDateString()}</span>
                    </div>
                    {r.percentile != null && (
                      <div className="text-xs text-white/50">Better than <b className="text-white/80">{r.percentile}%</b> of test-takers</div>
                    )}
                  </div>
                )
              })}
            </div>

            {/* Desktop: full table */}
            <div className="card fade-up-2 hidden md:block">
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
                      const colorCls = pct == null ? 'text-white/40' : pct >= 80 ? 'text-accent-400' : pct >= 60 ? 'text-[#5fdcff]' : pct >= 40 ? 'text-amber-400' : 'text-rose-400'
                      return (
                        <tr key={r.id} className="cursor-pointer" onClick={() => router.push(`/results/${r.id}`)}>
                          <td className="font-medium">{r.quiz_title}</td>
                          <td><DiffBadge level={r.difficulty} /></td>
                          <td className="font-head font-bold">{r.score}/{r.total}</td>
                          <td><span className={`font-head font-bold ${colorCls}`}>{pct != null ? `${pct}%` : '—'}</span></td>
                          <td>{r.percentile != null ? <span className="font-head font-bold text-white/80">{r.percentile}<span className="text-white/40 text-xs">th</span></span> : <span className="text-white/30">—</span>}</td>
                          <td>{new Date(r.submitted_at).toLocaleDateString()}</td>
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
        subtitle="Timed quizzes you took from AI Practice — score, time and a full review of each."
      />
    </div>
  )
}
