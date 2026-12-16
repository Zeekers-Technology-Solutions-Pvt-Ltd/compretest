'use client'

import { useEffect, useState } from 'react'
import { useParams, useRouter } from 'next/navigation'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { Loading, DiffBadge, SubjectTag } from '../../../../components/Shared'
import QuestionText from '../../../../components/QuestionText'
import EmojiIcon from '@/components/EmojiIcon'

function InfoTile({ icon, label, value }) {
  return (
    <div className="surface p-4 flex items-center gap-3.5">
      <span className="icon-chip shrink-0" aria-hidden="true"><EmojiIcon value={icon} /></span>
      <div className="min-w-0">
        <div className="text-[0.68rem] font-semibold uppercase tracking-wider meta-text truncate">{label}</div>
        <div className="font-head font-extrabold text-lg sm:text-xl leading-tight heading-text truncate">{value}</div>
      </div>
    </div>
  )
}

// NEET's official pattern penalizes a wrong answer; this lets a
// self-registered (org-less) student opt into a zero-penalty practice
// run instead for THIS attempt only -- see QuizAttempt.scoring_mode in
// app/models/quiz.py. Org-enrolled students never see this: their quiz
// is presumably already configured the way their institution wants it.
function ScoringModeChoice({ value, onChange }) {
  const options = [
    { value: 'negative', title: 'Negative marking', sub: 'Wrong answers lose marks, like the real exam.' },
    { value: 'no_negative', title: 'Practice mode', sub: 'No negative marking -- wrong answers just score zero.' },
  ]
  return (
    <div className="glass-panel p-6 fade-up-2">
      <h2 className="font-head font-bold text-sm text-white/70 mb-3 uppercase tracking-wide">Choose scoring mode</h2>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {options.map(opt => (
          <button
            key={opt.value}
            type="button"
            onClick={() => onChange(opt.value)}
            className={`text-left rounded-2xl border p-4 transition-all ${
              value === opt.value
                ? 'border-accent-400/60 bg-accent-400/10'
                : 'border-white/10 hover:border-white/25 bg-white/[0.02]'
            }`}
          >
            <div className="font-head font-bold text-sm text-white/90 mb-1">{opt.title}</div>
            <div className="text-xs text-white/50 leading-relaxed">{opt.sub}</div>
          </button>
        ))}
      </div>
    </div>
  )
}

export default function TestInstructions() {
  const { id } = useParams()
  const { token, user } = useAuth()
  const router = useRouter()

  const [data, setData]     = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]   = useState('')
  // Defaults to the official pattern -- a student has to actively pick
  // practice mode, never lands there by omission.
  const [scoringMode, setScoringMode] = useState('negative')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api.testInstructions(token, id)
      .then(d => { if (!cancelled) setData(d) })
      .catch(e => { if (!cancelled) setError(e.message) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [id, token])

  if (loading) return <Loading />

  if (error || !data) return (
    <div className="page-wrap">
      <div className="glass-panel text-center p-12">
        <div className="text-3xl mb-4"><EmojiIcon value="🔒" /></div>
        <h2 className="font-head font-bold mb-2">Test Unavailable</h2>
        <p className="text-white/40 mb-6">{error || 'This test could not be found.'}</p>
        <button className="btn btn-ghost" onClick={() => router.push('/quizzes')}>← Back to Tests</button>
      </div>
    </div>
  )

  const startLabel = data.has_in_progress_attempt ? '▶ Resume Test' : '▶ Start Test'

  // Only for a NEET-tagged quiz, only for a self-registered (org-less)
  // account -- see TestInstructionsOut.exam_slug and the comment on
  // QuizAttempt.scoring_mode for why it's scoped this way. Not shown at
  // all once an attempt already exists: the mode was locked in when that
  // attempt started (data.in_progress_scoring_mode reflects it), so
  // re-asking here would be misleading.
  const showScoringChoice = data.exam_slug === 'neet' && !user?.organization_id && !data.has_in_progress_attempt

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        {/* <div className="flex items-center gap-2 mb-1 flex-wrap">
          <DiffBadge level={data.difficulty} />
          <SubjectTag subject={data.subject} />
          <SubjectTag subject={data.topic} />
        </div> */}
        <h1 className="page-title">{data.title}</h1>
        {data.description && <p className="page-sub">{data.description}</p>}
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 fade-up-1">
        <InfoTile icon="📝" label="Questions" value={data.question_count} />
        <InfoTile icon="⏱" label="Duration" value={data.duration_minutes ? `${data.duration_minutes} min` : 'No limit'} />
        <InfoTile icon="🎯" label="Passing" value={`${data.passing_percentage}%`} />
        <InfoTile
          icon="🔁"
          label="Attempts left"
          value={data.has_in_progress_attempt ? 'In progress' : `${data.attempts_remaining}/${data.max_attempts}`}
        />
      </div>

      {data.instructions && (
        <div className="glass-panel p-6 fade-up-2">
          <h2 className="font-head font-bold text-sm text-white/70 mb-3 uppercase tracking-wide">Instructions</h2>
          <div className="text-sm text-white/70 leading-relaxed">
            <QuestionText text={data.instructions} />
          </div>
        </div>
      )}

      <div className="glass-panel p-6 fade-up-2">
        <h2 className="font-head font-bold text-sm text-white/70 mb-3 uppercase tracking-wide flex items-center gap-2"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" style={{ color: 'var(--accent)' }}><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 7.5h.01" /></svg>Before you begin</h2>
        <ul className="text-sm text-white/60 leading-relaxed list-disc pl-5 space-y-1.5">
          {/* <li>Your answers are saved automatically as you go — a refresh won't lose your progress.</li> */}
          {/* {data.duration_minutes && <li>The timer is enforced by the server. It keeps running even if you close the tab.</li>}
          {data.allow_bookmarking && <li>You can bookmark questions to revisit before submitting.</li>}
          {!data.allow_navigation && <li>You won't be able to go back to a previous question once you move on.</li>}
          {data.random_question_count ? <li>This test will randomly select {data.random_question_count} question(s) from the bank for your attempt.</li> : null}
          {data.randomize_questions ? <li>Question order will be randomized for this attempt.</li> : null}
          {data.randomize_answers ? <li>Answer option order may be randomized for eligible questions.</li> : null} */}
          {/* <li>{data.allow_retakes ? `You may attempt this test up to ${data.max_attempts} time(s).` : 'This test can only be attempted once.'}</li> */}
          {(data.before_you_begin_notes || []).map((note, i) => <li key={i}>{note}</li>)}
        </ul>
      </div>

      {data.block_reason && !data.has_in_progress_attempt && (
        <div className="rounded-2xl bg-rose-500/10 border border-rose-400/25 text-rose-300 text-sm px-4 py-3 fade-up-2">
          {data.block_reason}
        </div>
      )}

      {showScoringChoice && (
        <ScoringModeChoice value={scoringMode} onChange={setScoringMode} />
      )}

      <div className="flex flex-col sm:flex-row gap-2 fade-up-3">
        <button className="btn btn-ghost" onClick={() => router.push('/quizzes')}>← Back</button>
        <button
          className="btn btn-primary flex-1"
          disabled={!data.can_start && !data.has_in_progress_attempt}
          onClick={() => router.push(
            showScoringChoice ? `/quiz/${id}/take?scoring_mode=${scoringMode}` : `/quiz/${id}/take`
          )}
        >
          {startLabel}
        </button>
      </div>
    </div>
  )
}
