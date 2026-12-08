'use client'

import { useEffect } from 'react'
import { useMemo, useState } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '../../../context/AuthContext'
import { useData } from '../../../context/DataContext'
import { Loading, QuizCard, EmptyState, Select } from '../../../components/Shared'
import EmojiIcon from '@/components/EmojiIcon'

const Icon = ({ children }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5" aria-hidden="true">
    {children}
  </svg>
)

function StatCard({ icon, label, value, suffix, sub }) {
  return (
    <div className="surface p-5 flex items-center gap-4">
      <span className="icon-chip"><EmojiIcon value={icon} /></span>
      <div className="min-w-0">
        <div className="text-[0.7rem] font-semibold uppercase tracking-wider meta-text">{label}</div>
        <div className="font-head font-extrabold text-2xl leading-tight heading-text">
          {value}
          {suffix && <span className="text-base font-semibold meta-text ml-0.5">{suffix}</span>}
        </div>
        <div className="text-xs meta-text truncate">{sub}</div>
      </div>
    </div>
  )
}

export default function UserDashboard() {
  const { user } = useAuth()
  const { userQuizzes, myResults } = useData()
  const router = useRouter()
  const [subject, setSubject] = useState('All')

  // Trigger loads — returns cached data instantly if fresh, fetches in background if stale
  useEffect(() => {
    userQuizzes.load()
    myResults.load()
  }, [])

  const quizzes = userQuizzes.data ?? []
  const results = myResults.data ?? []
  const loading = (userQuizzes.data === null && userQuizzes.loading) ||
                  (myResults.data === null && myResults.loading)

  // Subject options derived from the quizzes actually available, same
  // pattern as the full Browse Quizzes page (Quizzes.jsx) -- never lists a
  // subject with nothing to show for it.
  const subjectOptions = useMemo(() => {
    const subjects = Array.from(new Set(quizzes.map(q => q.subject).filter(Boolean))).sort()
    return ['All', ...subjects]
  }, [quizzes])

  useEffect(() => {
    if (subject !== 'All' && !subjectOptions.includes(subject)) setSubject('All')
  }, [subjectOptions])

  const filteredQuizzes = useMemo(
    () => subject === 'All' ? quizzes : quizzes.filter(q => q.subject === subject),
    [quizzes, subject]
  )

  if (loading) return <Loading />

  const completed = results.length
  const avgScore = results.length
    ? Math.round(results.reduce((a, r) => a + (r.total ? (r.score / r.total) * 100 : 0), 0) / results.length)
    : 0

  return (
    <div className="page-wrap">
      {/* Hero */}
      <section className="hero-panel fade-up">
        <div className="flex flex-col gap-5 md:flex-row md:items-center md:justify-between">
          <div className="min-w-0">
            <span className="eyebrow mb-2">Student workspace</span>
            <h1 className="font-head font-extrabold text-2xl md:text-3xl tracking-tight heading-text truncate">
              Welcome back, {user?.username}
            </h1>
            <p className="mt-1.5 text-sm md:text-base body-text">
              Pick a test and keep your practice streak going.
            </p>
          </div>
          <div className="flex flex-wrap gap-3 shrink-0">
            <button className="btn btn-primary" onClick={() => router.push('/quizzes')}>
              Browse tests
            </button>
            <button className="btn btn-ghost" onClick={() => router.push('/results')}>
              My results
            </button>
            {/* /analysis isn't in the mobile BottomNav (only 5 tabs fit), so this
                is mobile students' way in -- it also shows on desktop. */}
            <button className="btn btn-ghost" onClick={() => router.push('/analysis')}>
              My analysis
            </button>
          </div>
        </div>
      </section>

      {/* Stats */}
      <section className="grid grid-cols-1 sm:grid-cols-3 gap-4 fade-up-1">
        <StatCard
          label="Available"
          value={quizzes.length}
          sub="Tests ready to take"
          icon={<Icon><rect x="5" y="4" width="14" height="17" rx="2" /><path d="M9 4.5V3h6v1.5M9 10h6M9 14h6M9 18h3" /></Icon>}
        />
        <StatCard
          label="Completed"
          value={completed}
          sub="Tests submitted"
          icon={<Icon><circle cx="12" cy="12" r="9" /><path d="m8.5 12.5 2.5 2.5 4.5-5" /></Icon>}
        />
        <StatCard
          label="Avg. score"
          value={avgScore}
          suffix="%"
          sub={completed ? 'Across all tests' : 'Take a test to see this'}
          icon={<Icon><path d="M4 19V5M4 19h16" /><path d="m7 15 4-4 3 2 5-6" /></Icon>}
        />
      </section>

      {/* Available tests */}
      <section className="fade-up-2">
        <div className="flex flex-wrap justify-between items-center gap-3 mb-4">
          <h2 className="font-head font-bold text-lg heading-text">Available tests</h2>
          <div className="flex items-center gap-3">
            {subjectOptions.length > 1 && (
              <Select
                value={subject}
                onChange={setSubject}
                className="min-w-[160px]"
                options={subjectOptions.map(value => ({ value, label: value }))}
              />
            )}
            <button className="btn btn-ghost btn-sm" onClick={() => router.push('/quizzes')}>View all →</button>
          </div>
        </div>
        {filteredQuizzes.length === 0
          ? <EmptyState icon="📭" title={subject === 'All' ? 'No quizzes yet' : `No ${subject} quizzes yet`} sub="Check back later when tests are added." />
          : <div className="quiz-grid">
              {filteredQuizzes.slice(0, 6).map(q => (
                <QuizCard key={q.id} quiz={q}
                  onClick={() => router.push(`/quiz/${q.id}`)}
                  actions={
                    <button className="btn btn-primary btn-sm"
                      onClick={e => { e.stopPropagation(); router.push(`/quiz/${q.id}`) }}>
                      Take test →
                    </button>
                  }
                />
              ))}
            </div>
        }
      </section>
    </div>
  )
}
