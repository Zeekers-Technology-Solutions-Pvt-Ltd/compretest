'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { useAuth } from '../../../context/AuthContext'
import { Loading } from '../../../components/Shared'

export default function AdminLayout({ children }) {
  const { user, loading } = useAuth()
  const router = useRouter()

  useEffect(() => {
    if (!loading && user && !user.is_admin) router.replace('/dashboard')
  }, [loading, router, user])

  if (loading || !user?.is_admin) return <Loading />
  return children
}