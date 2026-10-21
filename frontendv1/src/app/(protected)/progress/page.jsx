'use client'

// Picks which exam's "My Progress" breakdown to view -- the actual
// weak/strong subject & chapter analysis lives at /progress/[examSlug]
// (see GET /user/exams/{slug}/insights in app/routers/user.py). Reuses
// the same public exam catalog (GET /exams, no auth) that the marketing
// /exams pages use, so it lists every exam regardless of whether this
// student has attempted it yet -- clicking through to one with no
// attempts just shows an empty state there.

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { api } from '../../../api'
import { Loading, EmptyState } from '../../../components/Shared'

export default function ProgressExamPicker() {
  const [exams, setExams] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.listExams()
      .then(setExams)
      .catch(e => setError(e.message || 'Could not load exams'))
  }, [])

  if (error) {
    return <EmptyState icon="⚠️" title="Couldn't load exams" sub={error} />
  }
  if (exams === null) return <Loading />

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">My Progress</h1>
        <p className="page-sub">Pick an exam to see your weak subjects, weak chapters, and score trend.</p>
      </div>

      {exams.length === 0
        ? <EmptyState icon="📊" title="No exams yet" sub="Exams will appear here once they're added." />
        : <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4 fade-up-1">
            {exams.map(exam => (
              <Link
                key={exam.slug}
                href={`/progress/${exam.slug}`}
                className="surface glass-hover flex flex-col gap-1 p-5"
              >
                <span className="font-head text-lg font-bold heading-text">{exam.name}</span>
                {exam.full_name && (
                  <span className="text-xs meta-text line-clamp-2">{exam.full_name}</span>
                )}
                <span className="mt-auto pt-2 text-xs font-semibold" style={{ color: 'var(--accent)' }}>
                  View my progress →
                </span>
              </Link>
            ))}
          </div>
      }
    </div>
  )
}
