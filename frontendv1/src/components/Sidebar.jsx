'use client'

import React from 'react'

import Link from 'next/link'
import { useCallback, useEffect, useRef, useState } from 'react'
import { usePathname } from 'next/navigation'
import { useAuth } from '../context/AuthContext'
import { useTheme } from '../context/ThemeContext'

export const userNav = [
  { to: '/dashboard', icon: 'dashboard', label: 'Dashboard' },
  { to: '/quizzes', icon: 'clipboard', label: 'Quizzes' },
  { to: '/mock-exam', icon: 'info', label: 'Mock Exam' },
  { to: '/live', icon: 'bolt', label: 'Live Quiz' },
  { to: '/groups', icon: 'users', label: 'My Groups' },
  { to: '/results', icon: 'trophy', label: 'Results' },
  { to: '/progress', icon: 'analytics', label: 'My Progress' },
  { to: '/analysis', icon: 'chart', label: 'My Analysis' },
  { to: '/ai-practice', icon: 'sparkle', label: 'AI Practice' },
  { to: '/account', icon: 'user', label: 'Account' },
]

// Mobile bottom tab bar items. Deliberately NOT including every userNav
// entry (e.g. Account is commented out below too) -- the bar only has
// room for a handful of tabs before it gets cramped, so Mock Exam (a
// one-time-read guide, not something checked daily) is reachable from
// the desktop sidebar only; mobile students reach it via the Dashboard
// or Quizzes page instead.
export const userNavMobile = [
  { to: '/dashboard', icon: 'dashboard', label: 'Home' },
  { to: '/quizzes', icon: 'clipboard', label: 'Quizzes' },
  { to: '/live', icon: 'bolt', label: 'Live' },
  { to: '/groups', icon: 'users', label: 'Groups' },
  { to: '/results', icon: 'trophy', label: 'Results' },
  // { to: '/account', icon: '👤', label: 'Account' },
]

const adminNav = [
  { to: '/admin', icon: 'dashboard', label: 'Dashboard' },
  { to: '/admin/quizzes', icon: 'clipboard', label: 'Manage Quizzes' },
  { to: '/admin/question-bank', icon: 'file', label: 'Question Bank' },
  { to: '/admin/question-sets', icon: 'file', label: 'Question Sets' },
  // Authors the Course/Course-Outcome/Syllabus structure the two AI tools
  // below map generated questions onto -- see app/routers/courses.py.
  { to: '/admin/courses', icon: 'building', label: 'Course Management' },
  { to: '/admin/ai-questions', icon: 'bolt', label: 'AI Question Generator' },
  { to: '/admin/ai-chat', icon: 'bolt', label: 'AI Question Chat' },
  // Upload a model paper for an exam (CAT/NEET/TNPSC/...), let Gemini work
  // out its structure, then generate a brand-new paper in that pattern and
  // download it as a print-ready Word/PDF -- see app/routers/paper_templates.py.
  { to: '/admin/exams', icon: 'file', label: 'My Exams' },
  { to: '/admin/paper-builder', icon: 'file', label: 'Exam Paper Builder' },
  { to: '/admin/results', icon: 'chart', label: 'Results' },
  { to: '/admin/analytics', icon: 'analytics', label: 'Analytics' },
  { to: '/admin/groups', icon: 'users', label: 'Groups' },
  { to: '/admin/grading', icon: 'file', label: 'Grading Queue' },
  { to: '/admin/users', icon: 'user', label: 'Users' },
  { to: '/admin/live', icon: 'bolt', label: 'Live Quiz' },
  { to: '/account', icon: 'user', label: 'Account' },
]

// Org-wide Admin only (role === 'admin', not a scoped Manager -- see
// UserRole in app/models/user.py) -- org profile + manager management,
// spliced into adminNav right after the Dashboard link.
export const orgAdminItem = { to: '/admin/organization', icon: 'building', label: 'Organization' }

// Super Admin only (role === 'super_admin') -- platform-wide management
// that sits above any one organization: the org roster itself,
// self-registered (org-less) student accounts, and the shared public exam
// catalog. Every route behind these is gated on get_super_admin_user (see
// app/core/security.py) and again client-side by the /admin/platform
// layout. A Super Admin still has is_admin=true, so they keep the rest of
// adminNav below as well.
export const superAdminItems = [
  { to: '/admin/platform/organizations', icon: 'building', label: 'Organizations' },
  { to: '/admin/platform/students', icon: 'users', label: 'Public Students' },
  { to: '/admin/platform/exams', icon: 'file', label: 'Exam Catalog' },
  { to: '/admin/platform/papers', icon: 'file', label: 'Papers' },
    { to: '/admin/groups', icon: 'users', label: 'Groups' },

]

// adminNav entries that are scoped to a single organization's day-to-day
// running (its own student groups, its own live-monitor of in-progress
// attempts) rather than anything platform-wide -- a Super Admin has no
// organization of their own, so these don't apply to them the way they do
// to an org Admin/Manager. Kept as a path list (not a filter predicate) so
// it's easy to see/extend exactly what's excluded.
const SUPER_ADMIN_EXCLUDED_PATHS = new Set(['/admin/groups', '/admin/live', '/admin/courses', '/admin/grading','/admin/users','/admin/exams'
])

// Shared by the desktop Sidebar and MobileHeader's admin drawer so both
// always render the exact same admin nav in the exact same order.
export function getAdminNav(user) {
  if (user?.role === 'super_admin') {
    return [
      adminNav[0],
      ...superAdminItems,
      ...adminNav.slice(1).filter(item => !SUPER_ADMIN_EXCLUDED_PATHS.has(item.to)),
    ]
  }
  return user?.role === 'admin'
    ? [adminNav[0], orgAdminItem, ...adminNav.slice(1)]
    : adminNav
}

// data-tutorial-id lookup, shared for the same reason -- see
// components/tutorial/adminTutorialSteps.js for the student map's sibling.
export const navTutorialIdByPath = {
  '/dashboard': 'dashboard',
  '/quizzes': 'available-quizzes',
  '/mock-exam': 'mock-exam-guide',
  '/live': 'join-live-quiz',
  '/groups': 'groups',
  '/results': 'results',
  '/progress': 'my-progress',
  '/analysis': 'my-analysis',
  '/ai-practice': 'ai-practice',
  '/admin': 'admin-dashboard',
  '/admin/organization': 'organization',
  '/admin/platform/organizations': 'platform-organizations',
  '/admin/platform/students': 'platform-students',
  '/admin/platform/exams': 'platform-exams',
  '/admin/platform/papers': 'platform-papers',
  '/admin/quizzes': 'manage-quizzes',
  '/admin/question-bank': 'question-bank',
  '/admin/question-sets': 'question-sets',
  '/admin/courses': 'course-management',
  '/admin/ai-questions': 'ai-question-generator',
  '/admin/ai-chat': 'ai-question-chat',
  '/admin/exams': 'my-exams',
  '/admin/paper-builder': 'exam-paper-builder',
  '/admin/results': 'admin-results',
  '/admin/analytics': 'analytics',
  '/admin/groups': 'admin-groups',
  '/admin/grading': 'grading-queue',
  '/admin/users': 'users',
  '/admin/live': 'admin-live-quiz',
}

const iconPaths = {
  dashboard: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
  clipboard: <><rect x="5" y="4" width="14" height="17" rx="2" /><path d="M9 4.5V3h6v1.5M9 10h6M9 14h6M9 18h3" /></>,
  bolt: <path d="m13 2-9 12h7l-1 8 9-12h-7z" />,
  trophy: <><path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0z" /><path d="M7 6H4v1a4 4 0 0 0 4 4M17 6h3v1a4 4 0 0 1-4 4" /></>,
  user: <><circle cx="12" cy="8" r="3.5" /><path d="M4.5 21a7.5 7.5 0 0 1 15 0" /></>,
  chart: <><path d="M4 19V5M4 19h16" /><path d="m7 15 4-4 3 2 5-6" /></>,
  analytics: <><path d="M4 19V5M4 19h16" /><path d="M8 16v-4M12 16V8M16 16v-7" /></>,
  users: <><circle cx="9" cy="8" r="3" /><path d="M3.5 20a5.5 5.5 0 0 1 11 0" /><path d="M16 5.5a3 3 0 0 1 0 5.8M16.5 14.5a5 5 0 0 1 4 5.5" /></>,
  file: <><path d="M6 3h8l4 4v14H6z" /><path d="M14 3v5h5M9 13h6M9 17h4" /></>,
  building: <><rect x="4" y="3" width="16" height="18" rx="1.5" /><path d="M8 8h2M14 8h2M8 12h2M14 12h2M8 16h2M14 16h2M10 21v-4h4v4" /></>,
  sparkle: <><path d="M12 3v4M12 17v4M3 12h4M17 12h4" /><path d="m12 8 1.6 3.4L17 13l-3.4 1.6L12 18l-1.6-3.4L7 13l3.4-1.6z" /></>,
  info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v5.5M12 8v.01" /></>,
}

export function NavIcon({ name, className = '' }) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">{iconPaths[name] || iconPaths.dashboard}</svg>
}

export const NAV_GROUPS = {
  '/dashboard': 'Overview',
  '/admin': 'Overview',
  '/admin/organization': 'Workspace',
  '/admin/platform/organizations': 'Workspace',
  '/admin/quizzes': 'Assessments',
  '/admin/ai-questions': 'AI Tools',
  '/admin/results': 'Insights',
  '/admin/analytics': 'Insights',
}

export default function Sidebar() {
  const { user, logout } = useAuth()
  const { theme, setTheme } = useTheme()
  const pathname = usePathname()
  // Org-wide Admin (role === 'admin') gets the Organization link inserted
  // right after Dashboard; a Manager sees the same adminNav everyone else
  // on /admin does -- see UserRole in app/models/user.py.
  const nav = !user?.is_admin ? userNav : getAdminNav(user)

  // "More options below" hint: the nav list scrolls internally on short
  // laptop screens, and people never noticed the items past the fold.
  // We track whether there's still hidden content under the visible area.
  const navRef = useRef(null)
  const [moreBelow, setMoreBelow] = useState(false)
  const [moreAbove, setMoreAbove] = useState(false)
  const updateMore = useCallback(() => {
    const el = navRef.current
    if (!el) return
    setMoreBelow(el.scrollHeight - el.scrollTop - el.clientHeight > 8)
    setMoreAbove(el.scrollTop > 8)
  }, [])
  useEffect(() => {
    const el = navRef.current
    if (!el) return
    updateMore()
    el.addEventListener('scroll', updateMore, { passive: true })
    window.addEventListener('resize', updateMore)
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(updateMore) : null
    ro?.observe(el)
    return () => {
      el.removeEventListener('scroll', updateMore)
      window.removeEventListener('resize', updateMore)
      ro?.disconnect()
    }
  }, [updateMore, nav.length])
  // Keep the current page's menu item visible when navigating.
  useEffect(() => {
    navRef.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' })
  }, [pathname])

  return (
    <aside className="app-sidebar hidden md:flex fixed left-4 top-4 bottom-4 w-64 z-40 flex-col glass-panel p-4 animate-fade-up">
      <div className="sidebar-header shrink-0 px-1 pb-4 mb-3 flex items-center gap-3">
        <img src="/logo-icon.png" alt="Compretest" width="44" height="44" className="sidebar-logo shrink-0" />
        <div className="min-w-0">
          <h1 className="font-head font-extrabold text-xl tracking-tight text-white truncate leading-tight">
            Compre<span className="text-accent-400">Test</span>
          </h1>
          <div className="text-[0.7rem] text-white/40 mt-0.5 truncate">
            {!user?.is_admin
              ? 'Student workspace'
              : user.role === 'super_admin' ? 'Platform admin workspace'
              : user.role === 'admin' ? 'Organization admin workspace'
              : 'Manager workspace'}
          </div>
        </div>
      </div>
      {user?.organization_logo_url && (
        <div className="sidebar-org shrink-0 mb-3 flex items-center gap-2.5 px-2.5 py-2 rounded-xl">
          <div className="w-8 h-8 rounded-md overflow-hidden shrink-0 bg-white border border-slate-200 flex items-center justify-center p-0.5">
            <img src={user.organization_logo_url} alt="" className="max-w-full max-h-full object-contain" />
          </div>
          <span className="text-xs font-semibold text-white/70 truncate">{user.organization_name || 'Organization'}</span>
        </div>
      )}

      {/* Only this middle section scrolls -- header/footer above and below
          stay pinned (shrink-0), so on a short laptop viewport a long nav
          list (admin has ~11 items) scrolls internally instead of pushing
          the account block + theme toggle below the visible area with no
          way to reach them. min-h-0 is required here: without it a flex
          child won't shrink below its content height and overflow-y-auto
          has nothing to do. */}
      <div className="relative flex-1 min-h-0 flex flex-col">
      {moreAbove && (
        <button type="button" className="sidebar-more-btn sidebar-less-btn" onClick={() => navRef.current?.scrollBy({ top: -160, behavior: 'smooth' })} aria-label="Show previous menu options">
          <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m18 15-6-6-6 6" /></svg>
          Scroll up
        </button>
      )}
      <nav ref={navRef} className="sidebar-nav-scroll flex-1 min-h-0 overflow-y-auto flex flex-col gap-1 pr-1">
        {(() => {
          // Pick the longest matching `to` as the active item, not every
          // item whose `to` happens to be a prefix of pathname. Dashboard's
          // to ('/admin') is itself a prefix of every other admin route
          // ('/admin/quizzes', '/admin/organization', ...), so a plain
          // per-item startsWith check left Dashboard permanently "active"
          // no matter which admin page was actually open -- it never lost
          // the highlight because its own prefix test kept matching too.
          const activeTo = [...nav]
            .sort((a, b) => b.to.length - a.to.length)
            .find(i => pathname === i.to || pathname.startsWith(i.to + '/'))?.to
          let lastGroup = null
          return nav.map(item => {
          const active = item.to === activeTo
          const group = NAV_GROUPS[item.to]
          const showGroup = group && group !== lastGroup
          if (group) lastGroup = group
          return (
            <React.Fragment key={item.to}>
            {showGroup && <div className="sidebar-group-label">{group}</div>}
            <Link
              href={item.to}
              data-tutorial-id={navTutorialIdByPath[item.to]}
              data-active={active ? 'true' : undefined}
              title={item.label}
              className={`sidebar-nav-item flex items-center gap-3 px-3.5 py-2.5 rounded-2xl text-sm font-medium transition-all duration-200 shrink-0 min-w-0
                ${active
                  ? 'bg-white/[0.09] text-white shadow-inner-glass border border-white/10'
                  : 'text-white/50 hover:text-white/85 hover:bg-white/[0.05] border border-transparent'}`}
            >
              <span className="sidebar-nav-icon shrink-0"><NavIcon name={item.icon} /></span>
              <span className="truncate">{item.label}</span>
            </Link>
            </React.Fragment>
          )
          })
        })()}
      </nav>
      {moreBelow && (
        <>
          <div className="sidebar-more-fade" aria-hidden="true" />
          <button
            type="button"
            className="sidebar-more-btn"
            onClick={() => navRef.current?.scrollBy({ top: 160, behavior: 'smooth' })}
            aria-label="Show more menu options"
          >
            More options
            <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
          </button>
        </>
      )}
      </div>

      <div className="shrink-0 mt-3 pt-4 border-t border-white/10">
        <div className="theme-toggle mb-3" role="group" aria-label="Choose theme">
          {[
            { value: 'midnight', icon: '☾', label: 'Midnight theme' },
            { value: 'light', icon: '☀', label: 'Light theme' },
            { value: 'system', icon: '◐', label: 'Match system' },
          ].map(item => (
            <button
              key={item.value}
              type="button"
              title={item.label}
              aria-label={item.label}
              aria-pressed={theme === item.value}
              className={theme === item.value ? 'is-active' : ''}
              onClick={() => setTheme(item.value)}
            >
              <span aria-hidden="true">{item.icon}</span>
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2.5 mb-3">
          <Link
            href="/account"
            data-tutorial-id="profile"
            className="w-9 h-9 rounded-full shrink-0 overflow-hidden bg-white/5 border border-white/10 flex items-center justify-center"
          >
            {user?.profile_url ? (
              <img src={user.profile_url} alt="" className="w-full h-full object-cover" />
            ) : (
              <span className="font-head font-bold text-sm text-white/50">
                {(user?.username || '?').slice(0, 1).toUpperCase()}
              </span>
            )}
          </Link>
          <div className="text-xs text-white/40 min-w-0">
            <div className="font-semibold text-white/75 truncate">{user?.username}</div>
            <div className="truncate">{user?.email}</div>
          </div>
        </div>
        <button type="button" className="sidebar-logout" onClick={logout}>
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9" /></svg>
          Log out
        </button>
      </div>
    </aside>
  )
}
