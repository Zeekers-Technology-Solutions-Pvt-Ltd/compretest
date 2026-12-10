'use client'

import { useEffect } from 'react'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { useAuth } from '../../../../context/AuthContext'
import { Loading } from '../../../../components/Shared'
import EmojiIcon from '@/components/EmojiIcon'

// Everything under /admin/platform is Super Admin only (role ===
// 'super_admin' -- see UserRole in app/models/user.py). The parent
// AdminLayout already gates on is_admin, which a Super Admin also has
// (see app/seed/superadmin_seed.py), so this layout only adds the
// narrower role check -- hoisted here rather than repeated in each of
// the three sibling pages the way /admin/organization does it for
// role === 'admin'.
const PLATFORM_TABS = [
  { href: '/admin/platform/organizations', label: 'Organizations', icon: '🏛' },
  { href: '/admin/platform/students', label: 'Public Students', icon: '🎓' },
  { href: '/admin/platform/exams', label: 'Exam Catalog', icon: '📚' },
  { href: '/admin/platform/papers', label: 'Papers', icon: '📄' },
]

export default function PlatformLayout({ children }) {
  const { user } = useAuth()
  const router = useRouter()
  const pathname = usePathname()

  useEffect(() => {
    if (user && user.role !== 'super_admin') router.replace('/admin')
  }, [router, user])

  if (!user || user.role !== 'super_admin') return <Loading />

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">Platform</h1>
        <p className="page-sub">Super Admin — organizations, public accounts, and the shared exam catalog</p>
      </div>

      <div
        role="tablist"
        aria-label="Platform administration"
        className="tabs-scroll flex gap-1 border-b border-white/10 overflow-x-auto"
      >
        {PLATFORM_TABS.map(tab => {
          const isActive = pathname === tab.href || pathname.startsWith(tab.href + '/')
          return (
            <Link
              key={tab.href}
              href={tab.href}
              role="tab"
              aria-selected={isActive}
              className="relative px-3.5 py-3 text-sm font-semibold whitespace-nowrap transition-colors"
              style={{ color: isActive ? 'var(--accent)' : 'var(--text-secondary)' }}
            >
              <span className="inline-flex items-center gap-1.5">
                <span aria-hidden="true"><EmojiIcon value={tab.icon} /></span>
                {tab.label}
              </span>
              {isActive && (
                <span
                  className="absolute left-0 right-0 -bottom-px h-[2px] rounded-full"
                  style={{ background: 'var(--accent, #fff)' }}
                />
              )}
            </Link>
          )
        })}
      </div>

      {children}
    </div>
  )
}
