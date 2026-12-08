'use client'

import { useEffect, useState } from 'react'
import { useParams, useRouter } from 'next/navigation'
import { api } from '../../../../../api'
import { useAuth } from '../../../../../context/AuthContext'
import { Loading } from '../../../../../components/Shared'
import EmojiIcon from '@/components/EmojiIcon'

// Shown right after a student submits an exam, instead of dropping them
// straight into the Result page. Two reasons this exists as its own step
// rather than folding into Result.jsx:
//  1. Result.jsx currently always renders the score hero unconditionally
//     -- this page is the one place that actually branches on the quiz's
//     own show_results setting (see AttemptResult.show_results,
//     app/schemas/quiz.py) before offering to show anything at all.
//  2. It gives every submission -- autograded or pending manual grading,
//     results visible or hidden -- a single, calm "you're done" moment
//     instead of jumping straight to a score screen (or, worse, one that
//     has nothing to show yet).
export default function SubmissionAck() {
  const { id } = useParams()
  const { token } = useAuth()
  const router = useRouter()

  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false

    api.resultDetail(token, id)
      .then((res) => {
        if (!cancelled) setData(res)
      })
      .catch((e) => {
        if (!cancelled) setError(e.message)
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [id, token])

  if (loading) return <Loading />

  // Even if the lookup fails for some reason, the submission itself
  // already succeeded (that's how the student got here) -- so this still
  // confirms that, rather than showing a scary error for something that
  // isn't actually broken.
  const gradingPending = data?.status === 'grading_pending'
  const resultsVisible = data ? data.show_results : false

  return (
    <div className="page-wrap max-w-[560px]">
      <div className="glass-panel fade-up text-center p-8 sm:p-12">
        <div className="text-5xl mb-4"><EmojiIcon value="✅" /></div>

        <h1 className="font-head font-extrabold text-xl sm:text-2xl mb-2">
          Exam Submitted
        </h1>

        <p className="text-white/60 text-sm sm:text-base mb-1">
          {data?.quiz_title
            ? <>Your answers for <b className="text-white/90">{data.quiz_title}</b> have been recorded.</>
            : 'Your answers have been recorded.'}
        </p>

        {gradingPending ? (
          <p className="text-white/40 text-sm mt-4">
            Part of this exam needs to be reviewed by hand before your final result is ready. You'll be able to see it here once that's done.
          </p>
        ) : resultsVisible ? (
          <p className="text-white/40 text-sm mt-4">
            You can view your result now.
          </p>
        ) : (
          <p className="text-white/40 text-sm mt-4">
            Results for this test aren't shown immediately — check back with your instructor.
          </p>
        )}

        {error && (
          <p className="text-rose-400/80 text-xs mt-4">{error}</p>
        )}

        <div className="flex flex-col sm:flex-row gap-2 justify-center mt-8">
          {!gradingPending && resultsVisible && (
            <button className="btn btn-primary" onClick={() => router.push(`/results/${id}`)}>
              View Result
            </button>
          )}
          <button className="btn btn-ghost" onClick={() => router.push('/quizzes')}>
            Back to Quizzes
          </button>
        </div>
      </div>
    </div>
  )
}
