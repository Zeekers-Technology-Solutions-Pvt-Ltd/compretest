import { useEffect, useState, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { useData } from '../context/DataContext'
import { Loading, QuizCard, EmptyState, Select } from '../components/Shared'

const DIFFS = ['All', 'easy', 'medium', 'hard']
const PROCTORING_MODES = [
  { value: 'All', label: 'All' },
  { value: 'easy', label: 'Easy' },
  { value: 'strict', label: 'Strict' },
  { value: 'manual', label: 'Custom' },
]

export default function Quizzes() {
  const { userQuizzes } = useData()
  const navigate = useNavigate()
  const [subject, setSubject] = useState('All')
  const [diff,    setDiff]    = useState('All')
  const [proctoring, setProctoring] = useState('All')
  const [refreshing, setRefreshing] = useState(false)

  // Load once — cache handles dedup
  useEffect(() => { userQuizzes.load() }, [])

  // Manual refresh — bypasses the 60s cache so a newly-assigned group quiz
  // (or a quiz that just went live) shows up immediately instead of
  // waiting for the cache to expire on its own.
  const handleRefresh = async () => {
    setRefreshing(true)
    try {
      await userQuizzes.refresh()
    } finally {
      setRefreshing(false)
    }
  }

  // Subject options — derived from the quizzes actually available, so the
  // dropdown never lists a subject that has no quizzes to show for it.
  const subjectOptions = useMemo(() => {
    const all = userQuizzes.data ?? []
    const subjects = Array.from(new Set(all.map(q => q.subject).filter(Boolean))).sort()
    return ['All', ...subjects]
  }, [userQuizzes.data])

  // If the currently-selected subject drops out of the available list
  // (e.g. after a refresh), fall back to 'All' instead of silently
  // showing an empty result set.
  useEffect(() => {
    if (subject !== 'All' && !subjectOptions.includes(subject)) setSubject('All')
  }, [subjectOptions])

  // Filter client-side — no extra API calls on filter change
  const filtered = useMemo(() => {
    const all = userQuizzes.data ?? []
    return all.filter(q =>
      (subject === 'All' || q.subject === subject) &&
      (diff    === 'All' || q.difficulty === diff) &&
      (proctoring === 'All' || q.proctoring?.mode === proctoring)
    )
  }, [userQuizzes.data, subject, diff, proctoring])

  const firstLoad = userQuizzes.data === null && userQuizzes.loading

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">Browse Quizzes</h1>
        <p className="page-sub">Filter by subject, difficulty, or proctoring mode</p>
      </div>

      <div className="grid grid-cols-2 sm:flex gap-3 sm:flex-wrap items-end fade-up-1">
        <Select label="Subject" value={subject} onChange={setSubject} className="sm:min-w-[170px]" options={subjectOptions.map(value => ({ value, label: value }))} />
        <Select label="Difficulty" value={diff} onChange={setDiff} className="sm:min-w-[170px]" options={DIFFS.map(value => ({ value, label: value === 'All' ? value : value[0].toUpperCase() + value.slice(1) }))} />
        <Select label="Proctoring" value={proctoring} onChange={setProctoring} className="sm:min-w-[170px]" options={PROCTORING_MODES} />
        <button
          type="button"
          className="btn btn-ghost btn-sm w-full sm:w-auto justify-center"
          onClick={handleRefresh}
          disabled={refreshing}
          title="Check for newly assigned or updated quizzes"
        >
          <span className={refreshing ? 'inline-block animate-spin' : 'inline-block'}>⟳</span> Refresh
        </button>
      </div>

      {firstLoad ? <Loading /> : filtered.length === 0
        ? <EmptyState icon="🔍" title="No quizzes found" sub="Try a different filter." />
        : <div className="quiz-grid fade-up-2">
            {filtered.map(q => (
              <QuizCard key={q.id} quiz={q}
                onClick={() => navigate(`/quiz/${q.id}`)}
                actions={
                  <button className="btn btn-primary btn-sm"
                    onClick={e => { e.stopPropagation(); navigate(`/quiz/${q.id}`) }}>
                    Take Test →
                  </button>
                }
              />
            ))}
          </div>
      }
    </div>
  )
}
