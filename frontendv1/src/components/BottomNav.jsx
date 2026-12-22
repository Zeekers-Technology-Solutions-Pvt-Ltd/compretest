'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { NavIcon, userNavMobile } from './Sidebar'
import { useAuth } from '../context/AuthContext'

// Fixed bottom tab bar for mobile (< md). Admins keep using the desktop
// Sidebar-only experience for now since this pass is scoped to student-facing
// pages, so this only renders for non-admin users.
export default function BottomNav() {
  const { user } = useAuth()
  const pathname = usePathname()

  if (user?.is_admin) return null

  return (
    <nav
      id="bottom-nav"
      className="lg:hidden fixed bottom-0 inset-x-0 z-40 glass border-t border-white/10 flex items-stretch transform-gpu"
      style={{ paddingBottom: 'env(safe-area-inset-bottom, 0px)' }}
    >
      {userNavMobile.map(item => {
        // Same fix as Sidebar.jsx -- match a real sub-route (trailing slash),
        // not any prefix. "/live" is only 5 chars, so the old
        // `item.to.length > 7` gate silently disabled matching for it,
        // and the Live tab never highlighted during an active live-quiz
        // session (/live/:code/:link_token).
        const active = pathname === item.to || pathname.startsWith(item.to + '/')
        // Student onboarding tour hooks -- see components/tutorial/. Keep
        // this map in sync with the one in Sidebar.jsx.
        const tutorialIdByPath = {
          '/dashboard': 'dashboard',
          '/quizzes': 'available-quizzes',
          '/live': 'join-live-quiz',
          '/groups': 'groups',
          '/results': 'results',
        }
        return (
          <Link
            key={item.to}
            href={item.to}
            data-tutorial-id={tutorialIdByPath[item.to]}
            className="flex-1 flex flex-col items-center justify-center gap-0.5 py-2.5 text-[0.6rem] font-medium whitespace-nowrap transition-colors duration-150"
            // text-accent-300 / text-white/45 (the old classes here) aren't
            // in index.css's light-theme override table, so both the active
            // and inactive icons rendered as near-invisible light cyan /
            // near-white against the light theme's near-white background.
            // var(--accent)/var(--text3) are the same theme-driven colors
            // every other page already uses, so this now follows whichever
            // theme is active instead of a fixed color.
            style={{ color: active ? 'var(--accent)' : 'var(--text3)' }}
          >
            <span className={`bottom-nav-icon transition-transform duration-150 ${active ? 'scale-110' : ''}`}>
              <NavIcon name={item.icon} />
            </span>
            {item.label}
          </Link>
        )
      })}
    </nav>
  )
}
