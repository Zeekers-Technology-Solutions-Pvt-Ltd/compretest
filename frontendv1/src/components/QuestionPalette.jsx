'use client'

import { useEffect, useMemo, useState } from 'react'
import { isAnswered } from './QuestionAnswer'

// Big papers (NEET = 180 questions) can't show every number at once without
// pushing the legend + Submit button off-screen. Above PAGINATE_ABOVE the
// palette is split into ranges of PAGE_SIZE questions (1-45, 46-90, ...),
// which lines up with NEET's four 45-question subject blocks. The range
// containing the current question is always the one shown.
const PAGE_SIZE = 45
const PAGINATE_ABOVE = 60

/**
 * Question navigator used by the desktop sidebar and the mobile drawer.
 *
 * The root is a flex column: the tabs and legend stay put while ONLY the
 * number grid scrolls, so the parent just needs to give this component a
 * bounded height (see TakeQuiz: sidebar max-h / drawer max-h).
 */
export default function QuestionPalette({
  questions,
  answers,
  bookmarks,
  current,
  allowNavigation = true,
  allowBookmarking = false,
  onSelect,
  className = '',
}) {
  const total = questions.length
  const paged = total > PAGINATE_ABOVE
  const pageCount = paged ? Math.ceil(total / PAGE_SIZE) : 1
  const currentPage = paged ? Math.floor(current / PAGE_SIZE) : 0

  const [page, setPage] = useState(currentPage)

  // Follow the student as they move between ranges (Next button, jump...).
  useEffect(() => {
    setPage(currentPage)
  }, [currentPage])

  const answeredFlags = useMemo(
    () => questions.map((qq) => isAnswered(qq, answers[qq.id])),
    [questions, answers]
  )
  const bookmarkSet = useMemo(() => new Set(bookmarks), [bookmarks])

  const answeredCount = answeredFlags.filter(Boolean).length
  const markedCount = questions.filter((qq) => bookmarkSet.has(qq.id)).length

  // First unanswered question after the current one (wrapping to the start
  // when free navigation is allowed).
  const nextUnanswered = useMemo(() => {
    for (let i = current + 1; i < total; i += 1) {
      if (!answeredFlags[i]) return i
    }
    if (allowNavigation) {
      for (let i = 0; i < current; i += 1) {
        if (!answeredFlags[i]) return i
      }
    }
    return -1
  }, [answeredFlags, current, total, allowNavigation])

  const start = paged ? page * PAGE_SIZE : 0
  const end = paged ? Math.min(total, start + PAGE_SIZE) : total

  const pageTabs = paged
    ? Array.from({ length: pageCount }, (_, p) => {
        const from = p * PAGE_SIZE
        const to = Math.min(total, from + PAGE_SIZE)
        let done = 0
        for (let i = from; i < to; i += 1) if (answeredFlags[i]) done += 1
        return { p, from, to, done }
      })
    : []

  return (
    <div className={`flex min-h-0 flex-col ${className}`}>
      {paged && (
        <div
          className="mb-3 grid shrink-0 gap-1.5"
          style={{ gridTemplateColumns: `repeat(${Math.min(pageCount, 4)}, minmax(0, 1fr))` }}
          role="tablist"
          aria-label="Question ranges"
        >
          {pageTabs.map((t) => (
            <button
              key={t.p}
              type="button"
              role="tab"
              aria-selected={t.p === page}
              onClick={() => setPage(t.p)}
              className={`rounded-xl border px-1 py-1.5 text-center leading-tight transition-colors ${
                t.p === page
                  ? 'border-accent-400/60 bg-accent-400/15 text-accent-300'
                  : 'border-white/10 bg-white/[0.04] text-white/50 hover:bg-white/[0.08]'
              }`}
            >
              <span className="block text-[0.72rem] font-semibold">
                {t.from + 1}–{t.to}
              </span>
              <span className="block text-[0.62rem] opacity-70">
                {t.done}/{t.to - t.from}
              </span>
            </button>
          ))}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto pr-1 sidebar-nav-scroll">
        <div className={`q-nav pb-1 ${paged ? 'q-nav-compact' : ''}`}>
          {questions.slice(start, end).map((qq, k) => {
            const i = start + k
            const locked = !allowNavigation && i < current
            const marked = bookmarkSet.has(qq.id)
            const cls = [
              'q-dot',
              i === current ? 'current' : answeredFlags[i] ? 'answered' : '',
              allowBookmarking && marked ? 'bookmarked' : '',
              locked ? 'opacity-40 cursor-not-allowed' : '',
            ]
              .filter(Boolean)
              .join(' ')
            return (
              <button
                key={qq.id ?? i}
                type="button"
                className={cls}
                disabled={locked}
                aria-label={`Question ${i + 1}${answeredFlags[i] ? ', answered' : ''}${marked ? ', bookmarked' : ''}`}
                aria-current={i === current ? 'true' : undefined}
                title={marked ? 'Bookmarked' : undefined}
                onClick={() => onSelect(i)}
              >
                {i + 1}
              </button>
            )
          })}
        </div>
      </div>

      <div className="mt-3 shrink-0 border-t border-white/10 pt-3">
        <div className="mb-2 flex justify-between text-[0.7rem] text-white/50">
          <span>
            <b className="text-emerald-300">{answeredCount}</b> answered
          </span>
          <span>
            <b className="text-white/70">{total - answeredCount}</b> left
          </span>
          {allowBookmarking && (
            <span>
              <b className="text-amber-300">{markedCount}</b> marked
            </span>
          )}
        </div>

        {nextUnanswered >= 0 && (
          <button
            type="button"
            className="btn btn-ghost btn-sm mb-2.5 w-full"
            onClick={() => onSelect(nextUnanswered)}
          >
            Next unanswered → Q{nextUnanswered + 1}
          </button>
        )}

        <div className="flex flex-wrap gap-x-3 gap-y-1 text-[0.68rem] text-white/40">
          <span className="flex items-center gap-1.5">
            <span className="q-dot answered h-3 w-3 !rounded-[4px] text-[0]" /> Answered
          </span>
          <span className="flex items-center gap-1.5">
            <span className="q-dot h-3 w-3 !rounded-[4px] text-[0]" /> Unanswered
          </span>
          <span className="flex items-center gap-1.5">
            <span className="q-dot current h-3 w-3 !rounded-[4px] text-[0]" /> Current
          </span>
          {allowBookmarking && (
            <span className="flex items-center gap-1.5">
              <span className="q-dot bookmarked h-3 w-3 !rounded-[4px] text-[0]" /> Bookmarked
            </span>
          )}
        </div>
      </div>
    </div>
  )
}
