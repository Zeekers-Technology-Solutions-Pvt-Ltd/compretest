'use client'

import { useEffect, useState, useMemo } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { useData } from '../../../context/DataContext'
import { useAuth } from '../../../context/AuthContext'
import { api } from '../../../api'
import { Loading, QuizCard, EmptyState, Select } from '../../../components/Shared'
import SelfQuiz from '../../../components/SelfQuiz'

const DIFFS = ['All', 'easy', 'medium', 'hard']
const PROCTORING_MODES = [
  { value: 'All', label: 'All' },
  { value: 'easy', label: 'Easy' },
  { value: 'strict', label: 'Strict' },
  { value: 'manual', label: 'Custom' },
]

const PAGE_SIZE = 12

// Exam tabs shown above the filters. `slug` matches QuizOut.exam_slug
// (app/schemas/quiz.py); '' means every quiz.
const examLabel = slug => String(slug || '').replace(/[-_]+/g, ' ').toUpperCase()

// Page numbers to render: all of them when there are few, otherwise the
// first, last and a window around the current page with '…' gaps.
function pageList(current, total) {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1)
  const pages = new Set([1, total, current, current - 1, current + 1])
  const sorted = [...pages].filter(p => p >= 1 && p <= total).sort((a, b) => a - b)
  const out = []
  sorted.forEach((p, i) => {
    if (i > 0 && p - sorted[i - 1] > 1) out.push('…')
    out.push(p)
  })
  return out
}

export default function Quizzes() {
  const { userQuizzes } = useData()
  const { token } = useAuth()
  const router = useRouter()
  // Self-generated quiz session (built from the student's own AI Practice
  // questions). Only offered to accounts AI Practice is open to -- the
  // /student/ai/options call 403s for everyone else, so the button simply
  // never appears for them.
  const [canSelfQuiz, setCanSelfQuiz] = useState(false)
  const [selfQuizOpen, setSelfQuizOpen] = useState(false)
  useEffect(() => {
    if (!token) return
    let cancelled = false
    api.studentAiOptions(token).then(() => { if (!cancelled) setCanSelfQuiz(true) }).catch(() => {})
    return () => { cancelled = true }
  }, [token])
  const searchParams = useSearchParams()
  // NEET tab. Initialised from ?exam=neet so existing links (e.g. from the
  // dashboard) still land on the NEET tab -- see QuizOut.exam_slug in
  // app/schemas/quiz.py. '' = every quiz.
  const paramExam = searchParams.get('exam') || ''
  const [examFilter, setExamFilter] = useState(paramExam)
  const EXAM_TABS = useMemo(() => {
    const slugs = [...new Set((userQuizzes.data || []).map(q => q.exam_slug).filter(Boolean))]
    if (paramExam && !slugs.includes(paramExam)) slugs.push(paramExam)
    return [{ slug: '', label: 'All Quizzes' }, ...slugs.map(s => ({ slug: s, label: examLabel(s) }))]
  }, [userQuizzes.data, paramExam])
  useEffect(() => { setExamFilter(paramExam) }, [paramExam])
  const selectExamTab = (slug) => {
    setExamFilter(slug)
    router.replace(slug ? `/quizzes?exam=${slug}` : '/quizzes', { scroll: false })
  }
  const [subject, setSubject] = useState('All')
  const [diff,    setDiff]    = useState('All')
  const [proctoring, setProctoring] = useState('All')
  const [refreshing, setRefreshing] = useState(false)
  const [page, setPage] = useState(1)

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
      (proctoring === 'All' || q.proctoring?.mode === proctoring) &&
      (!examFilter || q.exam_slug === examFilter)
    )
  }, [userQuizzes.data, subject, diff, proctoring, examFilter])

  // Pagination -- back to page 1 whenever a filter/tab changes.
  useEffect(() => { setPage(1) }, [subject, diff, proctoring, examFilter])
  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const paged = useMemo(
    () => filtered.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE),
    [filtered, currentPage]
  )
  const goToPage = (p) => {
    setPage(p)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const firstLoad = userQuizzes.data === null && userQuizzes.loading

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">{examFilter ? `${examLabel(examFilter)} Exam` : 'Browse Quizzes'}</h1>
        <p className="page-sub">
          {examFilter
            ? `${examLabel(examFilter)} mock tests, in one place`
            : 'Filter by subject, difficulty, or proctoring mode'}
        </p>
      </div>

      <div className="flex gap-2 mb-4 fade-up-1" role="tablist" aria-label="Quiz category">
        {EXAM_TABS.map(tab => (
          <button
            key={tab.slug || 'all'}
            type="button"
            role="tab"
            aria-selected={examFilter === tab.slug}
            className={`btn btn-sm ${examFilter === tab.slug ? 'btn-primary' : 'btn-ghost'}`}
            onClick={() => selectExamTab(tab.slug)}
          >
            {tab.label}
          </button>
        ))}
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
        {canSelfQuiz && (
          <button
            type="button"
            className="btn btn-primary btn-sm w-full sm:w-auto justify-center col-span-2 sm:col-span-1"
            onClick={() => setSelfQuizOpen(true)}
            title="Build a timed quiz from your own AI Practice questions"
          >
            Self-generated quiz
          </button>
        )}
      </div>

      {firstLoad ? <Loading /> : filtered.length === 0
        ? <EmptyState
            icon="🔍"
            title="No quizzes found"
            sub={examFilter ? `No ${examLabel(examFilter)} tests are available right now.` : 'Try a different filter.'}
          />
        : <>
            <div className="quiz-grid fade-up-2">
              {paged.map(q => (
                <QuizCard key={q.id} quiz={q}
                  onClick={() => router.push(`/quiz/${q.id}`)}
                  actions={
                    <button className="btn btn-primary btn-sm"
                      onClick={e => { e.stopPropagation(); router.push(`/quiz/${q.id}`) }}>
                      Take Test →
                    </button>
                  }
                />
              ))}
            </div>

            {totalPages > 1 && (
              <div className="flex flex-wrap items-center justify-between gap-3 mt-6">
                <div className="text-xs text-white/40">
                  Showing {(currentPage - 1) * PAGE_SIZE + 1}–{Math.min(currentPage * PAGE_SIZE, filtered.length)} of {filtered.length} quizzes
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => goToPage(currentPage - 1)}
                    disabled={currentPage === 1}
                  >
                    ← Prev
                  </button>
                  {pageList(currentPage, totalPages).map((p, i) => p === '…' ? (
                    <span key={`gap-${i}`} className="px-1 text-white/30">…</span>
                  ) : (
                    <button
                      key={p}
                      type="button"
                      className={`btn btn-sm ${p === currentPage ? 'btn-primary' : 'btn-ghost'}`}
                      onClick={() => goToPage(p)}
                      aria-current={p === currentPage ? 'page' : undefined}
                    >
                      {p}
                    </button>
                  ))}
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => goToPage(currentPage + 1)}
                    disabled={currentPage === totalPages}
                  >
                    Next →
                  </button>
                </div>
              </div>
            )}
          </>
      }

      {selfQuizOpen && <SelfQuiz onClose={() => setSelfQuizOpen(false)} />}
    </div>
  )
}
