'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { api } from '../../api'
import { EXAM_CATEGORIES, visibleCategories } from '../../lib/examCatalog'
import { useTheme } from '../../context/ThemeContext'

const THEME_META = {
  midnight: { icon: '☾', label: 'Midnight theme' },
  light: { icon: '☀', label: 'Light theme' },
  system: { icon: '◐', label: 'Match system' },
}

// Marketing-site header (Sarthaks-style "Test Series" mega-dropdown) used
// on the guest-facing homepage (app/page.tsx) and every /exams/* page (see
// app/exams/layout.jsx). Deliberately its own client component rather than
// server-rendered: the exam list here is a UX nicety for human visitors,
// not the thing crawlers need -- the actual crawlable links live in the
// server-rendered body of each /exams page. Kept out of the authenticated
// app shell entirely (Sidebar/BottomNav/MobileHeader already own that).
export default function SiteHeader() {
  const [examsOpen, setExamsOpen] = useState(false)
  const [exams, setExams] = useState(null) // null = not yet fetched
  const wrapRef = useRef(null)
  const { theme, setTheme, themes } = useTheme()
  // The saved theme lives in localStorage, which the server can't read, so
  // the server always renders the "system" icon. Rendering the real one on
  // the client's first pass caused the hydration mismatch -- wait until
  // after mount before showing it.
  const [mounted, setMounted] = useState(false)
  useEffect(() => setMounted(true), [])
  const themeMeta = THEME_META[mounted ? theme : 'system'] || THEME_META.system
  const cycleTheme = () => setTheme(themes[(themes.indexOf(theme) + 1) % themes.length])

  useEffect(() => {
    if (examsOpen && exams === null) {
      api.listExams().then(setExams).catch(() => setExams([]))
    }
  }, [examsOpen, exams])

  useEffect(() => {
    const onClick = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setExamsOpen(false)
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [])

  return (
    <header
      className="sticky top-0 z-40 backdrop-blur-xl border-b"
      style={{ background: 'color-mix(in srgb, var(--bg) 85%, transparent)', borderColor: 'var(--border)' }}
    >
      <div className="site-header-inner max-w-6xl mx-auto px-4 h-16 flex items-center justify-between gap-3">
        <Link href="/" className="site-brand font-head font-extrabold text-lg shrink-0 heading-text" aria-label="CompreTest home">
          <img src="/logo-icon.png" alt="" width="32" height="32" />
          <span className="site-brand-text">Compre<span style={{ color: 'var(--accent)' }}>Test</span></span>
        </Link>

        <nav className="site-nav flex items-center gap-1 flex-1 min-w-0" ref={wrapRef}>
          <div className="relative">
            <button
              className="btn btn-ghost !bg-transparent !border-none"
              onClick={() => setExamsOpen(o => !o)}
              aria-expanded={examsOpen}
            >
              <span className="site-nav-long">Practice Tests</span><span className="site-nav-short">Exams</span> <span className="meta-text">{examsOpen ? '▴' : '▾'}</span>
            </button>

            {examsOpen && (
              <div className="site-menu fixed sm:absolute left-3 right-3 sm:right-auto sm:left-0 top-[4.25rem] sm:top-full sm:mt-2 sm:w-[min(90vw,640px)] rounded-3xl p-5 grid grid-cols-1 sm:grid-cols-2 gap-6 shadow-glass-lg backdrop-blur-2xl" style={{ background: 'var(--bg2)', border: '1px solid var(--border2)' }}>
                {exams !== null && visibleCategories(exams).length === 0 && (
                  <div className="text-sm meta-text sm:col-span-2">Exams are coming soon. Please check back shortly.</div>
                )}
                {(exams === null ? EXAM_CATEGORIES.slice(0, 2) : visibleCategories(exams)).map((cat) => {
                  const list = (exams || []).filter(e => e.category === cat.slug)
                  return (
                    <div key={cat.slug}>
                      <div className="text-xs font-semibold uppercase tracking-wide meta-text mb-2">{cat.label}</div>
                      {exams === null ? (
                        <div className="text-sm meta-text">Loading…</div>
                      ) : list.length === 0 ? (
                        <div className="text-sm meta-text">Coming soon</div>
                      ) : (
                        <div className="flex flex-col gap-0.5">
                          {list.map(exam => (
                            <Link
                              key={exam.slug}
                              href={`/exams/${exam.slug}`}
                              className="rounded-xl px-2.5 py-1.5 text-sm body-text hover:bg-[var(--bg3)] hover:text-[var(--text)]"
                              onClick={() => setExamsOpen(false)}
                            >
                              {exam.name}
                            </Link>
                          ))}
                        </div>
                      )}
                    </div>
                  )
                })}
                <Link
                  href="/exams"
                  className="sm:col-span-2 text-center text-sm font-semibold pt-3 border-t"
                  style={{ color: 'var(--accent)', borderColor: 'var(--border)' }}
                  onClick={() => setExamsOpen(false)}
                >
                  Browse all exams →
                </Link>
              </div>
            )}
          </div>
        </nav>

        <div className="site-actions flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={cycleTheme}
            title={themeMeta.label}
            aria-label={`${themeMeta.label}. Click to change`}
            className="site-theme-btn"
          >
            <span aria-hidden="true">{themeMeta.icon}</span>
          </button>
          <Link href="/login" className="btn btn-ghost site-btn">Sign In</Link>
          <Link href="/register" className="btn btn-primary site-btn">Sign Up</Link>
        </div>
      </div>
    </header>
  )
}
