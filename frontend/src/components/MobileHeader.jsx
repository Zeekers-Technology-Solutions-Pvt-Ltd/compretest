import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { useTheme } from '../context/ThemeContext'
import { NavIcon, getAdminNav, navTutorialIdByPath } from './Sidebar'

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
// Sidebar itself is desktop-only (`hidden md:flex`), so without this,
// admin mobile has NO way to reach anything past this header (Dashboard,
// Quizzes, Users, etc. all unreachable). The burger button + drawer below
// is admin mobile's only nav surface, mirroring the desktop Sidebar's
// adminNav via the same getAdminNav()/navTutorialIdByPath helpers.
export default function MobileHeader() {
  const { user } = useAuth()
  const { theme, setTheme, themes } = useTheme()
  const { pathname } = useLocation()
  const [drawerOpen, setDrawerOpen] = useState(false)

  // Auto-hide on scroll-down, reappear on scroll-up (or near the top of
  // the page) -- a fixed header otherwise permanently sits on top of
  // whatever content is scrolled up underneath it, which on a phone-sized
  // viewport can cover a real chunk of the screen for as long as you're
  // scrolling. An 8px threshold ignores tiny scroll jitter (e.g. iOS
  // rubber-band bounce) so it doesn't flicker hidden/shown on every pixel.
  const [hidden, setHidden] = useState(false)
  const lastY = useRef(0)

  useEffect(() => {
    lastY.current = window.scrollY
    const onScroll = () => {
      const y = window.scrollY
      const diff = y - lastY.current
      if (y < 40) setHidden(false)
      else if (diff > 8) setHidden(true)
      else if (diff < -8) setHidden(false)
      lastY.current = y
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  const cycleTheme = () => {
    const idx = themes.indexOf(theme)
    setTheme(themes[(idx + 1) % themes.length])
  }
  const themeMeta = THEME_META[theme] || THEME_META.system
  const adminNavItems = user?.is_admin ? getAdminNav(user) : []

  // TEMP DEBUG -- remove once the blank-drawer issue is confirmed fixed.
  // console.log('[MobileHeader] render', {
  //   user,
  //   is_admin: user?.is_admin,
  //   role: user?.role,
  //   adminNavItems,
  //   adminNavItemsLength: adminNavItems.length,
  //   drawerOpen,
  // })

  return (
    <>
    <header className={`md:hidden sticky top-0 z-40 flex items-center justify-between gap-3 px-4 h-14 glass border-b border-white/10 transform-gpu transition-transform duration-300 ease-out ${(hidden && !drawerOpen) ? '-translate-y-full' : 'translate-y-0'}`}>
      <div className="flex items-center gap-2 min-w-0">
        {user?.is_admin && (
          <button
            type="button"
            onClick={() => {
              setDrawerOpen(true)
            }}
            aria-label="Open admin menu"
            aria-expanded={drawerOpen}
            className="mobile-header-chip w-9 h-9 -ml-0.5 rounded-xl flex items-center justify-center shrink-0 bg-white/5 border border-white/10 text-white/80 transition-colors duration-150 hover:bg-white/10 hover:text-white active:scale-95"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="w-4 h-4" aria-hidden="true">
              <path d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
        )}
        <Link to={user?.is_admin ? '/admin' : '/dashboard'} className="flex items-center gap-2 min-w-0">
        {user?.organization_logo_url && (
          <div className="w-7 h-7 rounded-md overflow-hidden shrink-0 bg-white border border-slate-200 flex items-center justify-center p-0.5">
            <img src={user.organization_logo_url} alt="" className="max-w-full max-h-full object-contain" />
          </div>
        )}
        <span className="font-head font-extrabold text-base tracking-tight text-white whitespace-nowrap">
          Compre<span className="text-accent-400">Test</span>
        </span>
        </Link>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        <button
          type="button"
          onClick={cycleTheme}
          title={themeMeta.label}
          aria-label={`${themeMeta.label} — tap to change`}
          className="mobile-header-chip w-8 h-8 rounded-full bg-white/5 border border-white/10 flex items-center justify-center text-sm text-white/70"
        >
          <span aria-hidden="true">{themeMeta.icon}</span>
        </button>
        <Link
          to="/account"
          data-tutorial-id="profile"
          className="mobile-header-chip w-8 h-8 rounded-full overflow-hidden bg-white/5 border border-white/10 flex items-center justify-center"
        >
          {user?.profile_url ? (
            <img src={user.profile_url} alt="" className="w-full h-full object-cover" />
          ) : (
            <span className="font-head font-bold text-xs text-white/50">
              {(user?.username || '?').slice(0, 1).toUpperCase()}
            </span>
          )}
        </Link>
      
      </div>
    </header>

    {user?.is_admin && createPortal(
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
            className={`md:hidden fixed left-0 top-0 bottom-0 z-50 w-72 max-w-[80vw] flex flex-col glass rounded-r-3xl shadow-glass-lg p-4 pt-5 border-r border-white/10 transition-transform duration-300 ease-out ${
              drawerOpen ? 'translate-x-0' : '-translate-x-full'
            }`}
            aria-hidden={!drawerOpen}
          >
            <div className="shrink-0 flex items-center justify-between pb-4 mb-3 border-b border-white/10">
              <span className="font-head font-extrabold text-lg tracking-tight" style={{ color: 'var(--text)' }}>
                Compre<span className="text-accent-400">Test</span>
              </span>
              <button
                type="button"
                onClick={() => setDrawerOpen(false)}
                aria-label="Close menu"
                className="w-8 h-8 rounded-lg flex items-center justify-center hover:bg-white/5"
                style={{ color: 'var(--text3)' }}
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="w-4 h-4" aria-hidden="true">
                  <path d="M18 6 6 18M6 6l12 12" />
                </svg>
              </button>
            </div>

            <nav className="flex-1 min-h-0 overflow-y-auto  z-100 flex flex-col gap-1.5 pr-1">
              {adminNavItems.length === 0 && (
                <div style={{ color: 'red', padding: '1rem', fontWeight: 'bold' }}>
                  DEBUG: adminNavItems is empty (user.is_admin={String(user?.is_admin)})
                </div>
              )}
              {(() => {
                // Same longest-prefix active check as Sidebar.jsx -- see the
                // comment there. Dashboard's to ('/admin') is a prefix of
                // every other admin route, so it needs the same fix here.
                const activeTo = [...adminNavItems]
                  .sort((a, b) => b.to.length - a.to.length)
                  .find(i => pathname === i.to || pathname.startsWith(i.to + '/'))?.to
                return adminNavItems.map(item => {
                const active = item.to === activeTo
                return (
                  <Link
                    key={item.to}
                    to={item.to}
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
                )
                })
              })()}
            </nav>

            <div className="shrink-0 pt-3 mt-2 border-t border-white/10 flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-full shrink-0 overflow-hidden bg-white/5 border border-white/10 flex items-center justify-center">
                {user?.profile_url ? (
                  <img src={user.profile_url} alt="" className="w-full h-full object-cover" />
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
            </div>
          </aside>
        </>,
        document.body
    )}
    </>
  )
}
