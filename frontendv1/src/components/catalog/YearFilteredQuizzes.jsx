'use client'

import { useState } from 'react'
import CatalogQuizCard from './CatalogQuizCard'

// Sarthaks-style "All / 2026 / 2025 / ..." year chips above the Previous
// Years grid. `quizzes` is the already-server-fetched, already-filtered
// (paper_type === 'previous_year') list -- every quiz is rendered into the
// DOM once and just shown/hidden per the selected year, same crawlability
// reasoning as TestTabs above.
export default function YearFilteredQuizzes({ quizzes }) {
  const years = Array.from(new Set(quizzes.map(q => q.year).filter(Boolean))).sort((a, b) => b - a)
  const [year, setYear] = useState('all')

  if (quizzes.length === 0) return null

  return (
    <div>
      {years.length > 1 && (
        <div className="flex gap-2 overflow-x-auto pb-1 mb-5 -mx-1 px-1">
          <button
            type="button"
            onClick={() => setYear('all')}
            className={`chip ${year === 'all' ? 'is-active' : ''}`}
          >
            All years
          </button>
          {years.map((y) => (
            <button
              key={y}
              type="button"
              onClick={() => setYear(y)}
              className={`chip ${year === y ? 'is-active' : ''}`}
            >
              {y}
            </button>
          ))}
        </div>
      )}
      <div className="quiz-grid">
        {quizzes.map((quiz) => (
          <div key={quiz.id} className={year === 'all' || quiz.year === year ? '' : 'hidden'}>
            <CatalogQuizCard quiz={quiz} />
          </div>
        ))}
      </div>
    </div>
  )
}
