'use client'

import React, { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useAuth } from '../context/AuthContext'
import { useTheme } from '../context/ThemeContext'
import { NavIcon, getAdminNav, navTutorialIdByPath, userNav, NAV_GROUPS } from './Sidebar'

// Icon/label per theme value -- kept in sync with the desktop Sidebar's
// theme-toggle button group (same THEMES order/meaning, see
// context/ThemeContext.jsx). Mobile only has room for one compact button,
// so tapping it just cycles to the next theme instead of showing all three.
const THEME_META = {
  midnight: { icon: '☾', label: 'Midnight theme' },
  light: { icon: '☀', label: 'Light theme' },
  system: { icon: '◐', label: 'Match system' },
}

// Compact top bar shown only on mobile (< md). The desktop Sidebar carries
// the logo, profile summary and logout there; on mobile those live here so
// they're reachable without a drawer.
//
// Admins are the exception: BottomNav (the other mobile nav surface)
// deliberately renders nothing for admins -- see BottomNav.jsx -- and the
// Sidebar itself is desktop-only (`hidden lg:flex`), so without this,
// admin mobile has NO way to reach anything past this header (Dashboard,
// Quizzes, Users, etc. all unreachable). The burger button + drawer below
// is admin mobile's only nav surface, mirroring the desktop Sidebar's
// adminNav via the same getAdminNav()/navTutorialIdByPath helpers.
export default function MobileHeader() {
  const { user } = useAuth()
  const { theme, setTheme, themes } = useTheme()
  const pathname = usePathname()
  const [drawerOpen, setDrawerOpen] = useState(false)

  // Header stays visible at all times (no auto-hide).

  // Drawer scroll cues, same behaviour as the desktop sidebar.
  const navRef = useRef(null)
  const [moreBelow, setMoreBelow] = useState(false)
  const [moreAbove, setMoreAbove] = useState(false)
  const scrollTimer = useRef(null)
  const updateMore = useCallback(() => {
    const el = navRef.current
    if (!el) return
    setMoreBelow(el.scrollHeight - el.scrollTop - el.clientHeight > 8)
    setMoreAbove(el.scrollTop > 8)
  }, [])
  const onNavScroll = useCallback(() => {
    const el = navRef.current
    if (el) {
      el.classList.add('is-scrolling')
      clearTimeout(scrollTimer.current)
      scrollTimer.current = setTimeout(() => el.classList.remove('is-scrolling'), 900)
    }
    updateMore()
  }, [updateMore])
  useEffect(() => {
    if (!drawerOpen) return
    const id = setTimeout(updateMore, 60)
    window.addEventListener('resize', updateMore)
    return () => { clearTimeout(id); window.removeEventListener('resize', updateMore) }
  }, [drawerOpen, updateMore])

  const adminNavItems = user?.is_admin ? getAdminNav(user) : userNav

  return (
    <>
    <header className={`md:hidden sticky top-0 z-40 mobile-topbar flex items-center justify-between gap-3 px-5 h-14 glass border-b border-white/10 transform-gpu`}>
      <Link href={user?.is_admin ? '/admin' : '/dashboard'} className="flex items-center gap-2 min-w-0">
        <img src="/logo-icon.png" alt="" width="30" height="30" style={{ display: 'block' }} />
        <span className="font-head font-extrabold text-base tracking-tight text-white whitespace-nowrap">
          Compre<span className="text-accent-400">Test</span>
        </span>
      </Link>
      {user && (
        <button
          type="button"
          onClick={() => setDrawerOpen(true)}
          aria-label="Open menu"
          aria-expanded={drawerOpen}
          className="mobile-menu-btn shrink-0"
        >
          <svg viewBox="300 220 1000 760" width="24" height="18" fill="currentColor" aria-hidden="true">
            <rect x="307" y="231" width="985" height="82" rx="41" />
            <rect x="636" y="559" width="656" height="82" rx="41" />
            <rect x="417" y="887" width="875" height="82" rx="41" />
          </svg>
        </button>
      )}
    </header>

    {user && createPortal(
        <>
          {/* Backdrop -- click to close */}
          <div
            role="presentation"
            onClick={() => setDrawerOpen(false)}
            className={`md:hidden fixed inset-0 z-50 bg-black/60 backdrop-blur-sm transition-opacity duration-200 ${
              drawerOpen ? 'opacity-100 pointer-events-auto' : 'opacity-0 pointer-events-none'
            }`}
          />

          {/* Slide-in drawer with the same adminNav the desktop Sidebar uses */}
          <aside
            className={`md:hidden fixed left-0 top-0 bottom-0 z-50 w-72 max-w-[80vw] mobile-drawer flex flex-col glass rounded-r-3xl shadow-glass-lg p-4 pt-5 border-r border-white/10 transition-transform duration-300 ease-out ${
              drawerOpen ? 'translate-x-0' : '-translate-x-full'
            }`}
            aria-hidden={!drawerOpen}
          >
            <div className="sidebar-header shrink-0 flex items-center gap-3 px-1 pb-4 mb-3">
              <img src="/logo-icon.png" alt="Compretest" width="40" height="40" className="sidebar-logo shrink-0" />
              <div className="min-w-0 flex-1">
                <div className="font-head font-extrabold text-lg tracking-tight leading-tight truncate" style={{ color: 'var(--text)' }}>
                  Compre<span className="text-accent-400">Test</span>
                </div>
                <div className="text-[0.7rem] mt-0.5 truncate" style={{ color: 'var(--text3)' }}>
                  {!user?.is_admin ? 'Student workspace'
                    : user.role === 'super_admin' ? 'Platform admin workspace'
                    : user.role === 'admin' ? 'Organization admin workspace' : 'Manager workspace'}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="Close menu"
                className="w-8 h-8 rounded-lg flex items-center justify-center hover:bg-white/5 shrink-0"
                style={{ color: 'var(--text3)' }}
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="w-4 h-4" aria-hidden="true">
                  <path d="M18 6 6 18M6 6l12 12" />
                </svg>
              </button>
            </div>

            <div className="relative flex-1 min-h-0 flex flex-col">
            {moreAbove && (
              <button type="button" className="sidebar-more-btn sidebar-less-btn" onClick={() => navRef.current?.scrollBy({ top: -160, behavior: 'smooth' })} aria-label="Show previous menu options">
                <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m18 15-6-6-6 6" /></svg>
                Scroll up
              </button>
            )}
            <nav ref={navRef} onScroll={onNavScroll} className="sidebar-nav-scroll flex-1 min-h-0 overflow-y-auto flex flex-col gap-1.5 pr-1">
              {(() => {
                // Same longest-prefix active check as Sidebar.jsx -- see the
                // comment there. Dashboard's to ('/admin') is a prefix of
                // every other admin route, so it needs the same fix here.
                const activeTo = [...adminNavItems]
                  .sort((a, b) => b.to.length - a.to.length)
                  .find(i => pathname === i.to || pathname.startsWith(i.to + '/'))?.to
                let lastGroup = null
                return adminNavItems.map(item => {
                const active = item.to === activeTo
                const group = NAV_GROUPS[item.to]
                const showGroup = group && group !== lastGroup
                if (group) lastGroup = group
                return (
                  <React.Fragment key={item.to}>
                  {showGroup && <div className="sidebar-group-label">{group}</div>}
                  <Link
                    href={item.to}
                    onClick={() => setDrawerOpen(false)}
                    data-tutorial-id={navTutorialIdByPath[item.to]}
                    className="flex items-center gap-3 px-3.5 py-2.5 rounded-2xl text-sm font-medium transition-all duration-200 shrink-0 min-w-0 border"
                    style={active
                      ? { background: 'var(--accent-dim)', color: 'var(--accent)', borderColor: 'var(--border)' }
                      : { color: 'var(--text2)', borderColor: 'transparent' }}
                    onMouseEnter={e => { if (!active) { e.currentTarget.style.background = 'var(--bg3)'; e.currentTarget.style.color = 'var(--text)' } }}
                    onMouseLeave={e => { if (!active) { e.currentTarget.style.background = 'transparent'; e.currentTarget.style.color = 'var(--text2)' } }}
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
                <button type="button" className="sidebar-more-btn" onClick={() => navRef.current?.scrollBy({ top: 160, behavior: 'smooth' })} aria-label="Show more menu options">
                  More options
                  <svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
                </button>
              </>
            )}
            </div>

            <div className="shrink-0 pt-3 mt-2 border-t border-white/10">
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
            </div>
            <Link href="/account" onClick={() => setDrawerOpen(false)} className="mobile-drawer-profile shrink-0 pt-3 mt-2 border-t border-white/10 flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-full shrink-0 overflow-hidden bg-white/5 border border-white/10 flex items-center justify-center">
                {user?.profile_url ? (
                  <img src={user.profile_url} alt="" className="w-full h-full object-cover" />
                ) : user?.organization_logo_url ? (
                  <img src={user.organization_logo_url} alt="" className="w-full h-full object-contain bg-white p-0.5" />
                ) : (
                  <span className="font-head font-bold text-sm text-white/50">
                    {(user?.username || '?').slice(0, 1).toUpperCase()}
                  </span>
                )}
              </div>
              <div className="text-xs min-w-0">
                <div className="font-semibold truncate" style={{ color: 'var(--text2)' }}>{user?.username}</div>
                <div className="truncate" style={{ color: 'var(--text3)' }}>{user?.email}</div>
              </div>
            </Link>
          </aside>
        </>,
        document.body
    )}
    </>
  )
}
