
'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '../context/AuthContext'
import { Loading } from '../components/Shared'
import SiteHeader from '../components/catalog/SiteHeader'
import MarketingHome from '../components/catalog/MarketingHome'

export default function HomePage() {
  const { user, loading } = useAuth() as unknown as {
    user: { is_admin?: boolean } | null
    loading: boolean
  }

  const router = useRouter()

  useEffect(() => {
    if (!loading && user) {
      router.replace(user.is_admin ? '/admin' : '/dashboard')
    }
  }, [loading, router, user])

  // Keep the loading state clean on every screen size
  if (loading || user) {
    return (
      <div className="min-h-screen w-full">
        <Loading />
      </div>
    )
  }

  return (
    <main className="min-h-screen w-full overflow-x-hidden">
      <SiteHeader />
      <MarketingHome />
    </main>
  )
}
