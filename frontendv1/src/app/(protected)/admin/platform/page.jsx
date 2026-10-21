'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { Loading } from '../../../../components/Shared'

// /admin/platform has no landing content of its own -- the sidebar links
// straight to the Organizations tab, and this only exists so a typed or
// bookmarked bare /admin/platform doesn't 404.
export default function PlatformIndex() {
  const router = useRouter()
  useEffect(() => { router.replace('/admin/platform/organizations') }, [router])
  return <Loading />
}
