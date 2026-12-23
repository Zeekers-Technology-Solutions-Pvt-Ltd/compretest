'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { api } from '../../api'
import { EXAM_CATEGORIES, visibleCategories } from '../../lib/examCatalog'
import EmojiIcon from '@/components/EmojiIcon'

// Sarthaks-style guest homepage hero + exam grid. Rendered from
// app/page.tsx once auth state resolves to "no user" -- signed-in visitors
// never see this (they're redirected to /dashboard or /admin instead, see
// app/page.tsx). Client-rendered (not SSR'd) since "/" isn't part of the
// crawlable exam-catalog tree the sitemap targets -- /exams/* already
// covers that server-side; this is purely the human-facing landing page.
export default function MarketingHome() {
  const [exams, setExams] = useState(null)

  useEffect(() => {
    api.listExams().then(setExams).catch(() => setExams([]))
  }, [])

  return (
    <div className="max-w-6xl mx-auto px-4 pt-14 pb-24">
      <section className="fade-up grid grid-cols-1 lg:grid-cols-2 gap-10 items-center mb-20">
        <div>
          <span className="tag mb-4 inline-block">Free for every student</span>
          <h1 className="font-head font-extrabold text-3xl md:text-5xl leading-tight mb-4">
            Master Your Exams with <span className="text-accent-400">CompreTest</span>
          </h1>
          <p className="text-white/50 text-lg mb-8 max-w-lg">
            Free online mock tests, subject-wise practice and previous year papers for India&apos;s top entrance and government recruitment exams.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link href="/exams" className="btn btn-primary btn-lg">Get Started →</Link>
            <Link href="/login" className="btn btn-ghost btn-lg">Sign In</Link>
          </div>
        </div>

        <div className="glass-panel p-6 grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div className="flex flex-col items-center text-center gap-2 p-3">
            <span className="text-3xl"><EmojiIcon value="📝" /></span>
            <span className="font-head font-bold text-sm">Online Mock Tests</span>
            <span className="text-xs text-white/40">With instant results &amp; review</span>
          </div>
          <div className="flex flex-col items-center text-center gap-2 p-3">
            <span className="text-3xl"><EmojiIcon value="📚" /></span>
            <span className="font-head font-bold text-sm">Previous Year Papers</span>
            <span className="text-xs text-white/40">Real exam patterns</span>
          </div>
          <div className="flex flex-col items-center text-center gap-2 p-3">
            <span className="text-3xl"><EmojiIcon value="🎯" /></span>
            <span className="font-head font-bold text-sm">Subject-Wise Practice</span>
            <span className="text-xs text-white/40">Focus where it counts</span>
          </div>
        </div>
      </section>

      <section className="fade-up-1">
        <div className="mb-6 text-center">
          <h2 className="font-head font-bold text-2xl mb-2">Explore Exams</h2>
          <p className="text-white/40 text-sm">Choose your exam to get started. No sign-up needed to browse.</p>
        </div>

        {(exams === null ? EXAM_CATEGORIES.slice(0, 2) : visibleCategories(exams)).map((cat) => {
          const list = (exams || []).filter(e => e.category === cat.slug)
          if (exams !== null && list.length === 0) return null
          return (
            <div key={cat.slug} className="mb-10">
              <h3 className="font-head font-bold text-lg mb-3">{cat.label}</h3>
              {exams === null ? (
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-4">
                  {Array.from({ length: 4 }).map((_, i) => (
                    <div key={i} className="glass-panel p-5 h-20 animate-pulse" />
                  ))}
                </div>
              ) : (
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-4">
                  {list.map((exam) => (
                    <Link key={exam.slug} href={`/exams/${exam.slug}`} className="exam-card">
                      <span className="exam-card-name">{exam.full_name || exam.name}</span>
                      {exam.full_name && exam.full_name !== exam.name && <span className="exam-card-sub">{exam.name}</span>}
                      <span className="exam-card-cta">Start practicing <span aria-hidden="true">→</span></span>
                    </Link>
                  ))}
                </div>
              )}
            </div>
          )
        })}

        <div className="text-center mt-8">
          <Link href="/exams" className="btn btn-primary">View All Exams →</Link>
        </div>
      </section>
    </div>
  )
}
