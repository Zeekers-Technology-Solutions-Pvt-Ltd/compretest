'use client'

import { useState } from 'react'
import CatalogQuizCard from './CatalogQuizCard'

// Paginated quiz grid for a catalog tab (Full Test / Practice Sets / a
// subject page) once the list of quizzes gets long. Same crawlability
// approach as TestTabs.jsx / YearFilteredQuizzes.jsx in this folder: every
// card is server-rendered into the DOM up front and only hidden/shown with
// CSS (the `hidden` toggle below), never removed -- so every test stays in
// the page source and indexable regardless of which page a visitor (or a
// bot) is looking at, while humans still get a normal paged UI instead of
// one huge scroll.
export default function PaginatedQuizGrid({ quizzes, pageSize = 12 }) {
  const [page, setPage] = useState(1)
  const pageCount = Math.max(1, Math.ceil(quizzes.length / pageSize))

  if (quizzes.length === 0) return null

  return (
    <div>
      <div className="quiz-grid">
        {quizzes.map((quiz, i) => {
          const cardPage = Math.floor(i / pageSize) + 1
          return (
            <div key={quiz.id} className={cardPage === page ? '' : 'hidden'}>
              <CatalogQuizCard quiz={quiz} />
            </div>
          )
        })}
      </div>

      {pageCount > 1 && (
        <div className="flex items-center justify-center gap-3 mt-8">
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => setPage(p => Math.max(1, p - 1))}
            disabled={page === 1}
          >
            ← Prev
          </button>
          <span className="text-xs meta-text">Page {page} of {pageCount}</span>
          <button
            className="btn btn-ghost btn-sm"
            onClick={() => setPage(p => Math.min(pageCount, p + 1))}
            disabled={page === pageCount}
          >
            Next →
          </button>
        </div>
      )}
    </div>
  )
}
