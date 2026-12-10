'use client'

import { useEffect } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { useAuth } from '../../context/AuthContext'
import { Loading } from '../../components/Shared'
import Sidebar from '../../components/Sidebar'
import MobileHeader from '../../components/MobileHeader'
import BottomNav from '../../components/BottomNav'
import ErrorBoundary from '../../components/ErrorBoundary'
import { TutorialProvider } from '../../components/tutorial/TutorialContext'
import TutorialOverlay from '../../components/tutorial/TutorialOverlay'
import { studentTutorialSteps } from '../../components/tutorial/studentTutorialSteps'
import { buildAdminTutorialSteps } from '../../components/tutorial/adminTutorialSteps'

export default function ProtectedLayout({ children }) {
  const { user, loading, loggingOutRef } = useAuth()
  const pathname = usePathname()
  const router = useRouter()

  useEffect(() => {
    if (!loading && !user) {
      // A deliberate logout already has its own destination (see
      // AuthContext.jsx's logout()) -- skip this effect's own redirect once
      // so it doesn't win the race against that navigation and send the
      // user to /login instead. A real session expiry leaves the flag
      // false and still lands here as before.
      if (loggingOutRef?.current) {
        loggingOutRef.current = false
        return
      }
      router.replace(`/login?next=${encodeURIComponent(pathname)}`)
    }
  }, [loading, pathname, router, user, loggingOutRef])

  useEffect(() => {
    document.querySelectorAll('[role="tablist"] [aria-selected="true"]').forEach(el => {
      try { el.scrollIntoView({ inline: 'center', block: 'nearest' }) } catch {}
    })
  }, [pathname, user])

  if (loading || !user) return <Loading />

  const tutorialSteps = user.is_admin ? buildAdminTutorialSteps(user) : studentTutorialSteps
  const tutorialStorageKey = user.is_admin ? 'cm_admin_tutorial_seen_v1' : 'cm_student_tutorial_seen_v1'

  return (
    <TutorialProvider steps={tutorialSteps} autoStart storageKey={tutorialStorageKey}>
      <div className="min-h-screen">
        <Sidebar />
        <MobileHeader />
        <main className="app-main min-h-screen px-5 pt-5 pb-24 sm:px-6 md:pl-[17.75rem] md:pr-6 md:pt-8 md:pb-10 lg:pl-[18.5rem] lg:pr-8 lg:pt-10">
          <ErrorBoundary resetKey={pathname}>{children}</ErrorBoundary>
        </main>
        <BottomNav />
        <TutorialOverlay />
      </div>
    </TutorialProvider>
  )
}