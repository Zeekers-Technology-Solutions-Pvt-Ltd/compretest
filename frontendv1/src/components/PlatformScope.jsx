'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'
import { Select } from './Shared'

// Org scope picker for a Super Admin.
//
// Every /admin listing is scoped server-side by scope_owned()/scope_students()
// (see app/services/rbac.py): a Manager sees their own rows, an org Admin
// their organization's, and a Super Admin the whole platform. That
// platform-wide default is the point -- but with many organizations on the
// platform it's also a lot of rows, so these two query params narrow it:
//
//   ?organization_id=<id>  -> one organization
//   ?public=true           -> only org-less content, i.e. the public exam
//                             catalog (and, for user listings, the
//                             self-registered accounts)
//
// Both are ignored by the backend for any role other than super_admin, so
// rendering this control is purely additive -- nothing here can widen what
// an Admin or Manager is allowed to see.
//
// Usage in a page:
//   const { scopeControl, applyScope, scopeKey } = usePlatformScope()
//   ... applyScope(params) before building the query string ...
//   useEffect(() => { load() }, [otherFilters, scopeKey])
//   ... render {scopeControl} in the filter bar (null for non-super-admins)
export function usePlatformScope({ label = 'Organization' } = {}) {
  const { user, token } = useAuth()
  const isSuperAdmin = user?.role === 'super_admin'
  const [value, setValue] = useState('all') // 'all' | 'public' | <org id as string>
  const [orgs, setOrgs] = useState([])

  useEffect(() => {
    if (!isSuperAdmin || !token) return
    let cancelled = false
    api.superAdminOrganizations(token)
      .then(list => { if (!cancelled) setOrgs(list) })
      .catch(() => { /* picker just falls back to All / Public catalog */ })
    return () => { cancelled = true }
  }, [isSuperAdmin, token])

  const applyScope = useCallback((params) => {
    if (!isSuperAdmin || value === 'all') return params
    if (value === 'public') params.set('public', 'true')
    else params.set('organization_id', value)
    return params
  }, [isSuperAdmin, value])

  const scopeControl = useMemo(() => {
    if (!isSuperAdmin) return null
    return (
      <Select
        label={label || undefined}
        className="platform-scope-select min-w-[190px]"
        value={value}
        onChange={setValue}
        options={[
          { value: 'all', label: 'All organizations' },
          { value: 'public', label: 'Public catalog only' },
          ...orgs.map(org => ({ value: String(org.id), label: org.name })),
        ]}
      />
    )
  }, [isSuperAdmin, value, orgs, label])

  // Stable dependency for a page's reload effect -- changes only when the
  // selection actually changes. `orgs`/`orgName` are handed back too so a
  // platform-wide table can label which organization a row belongs to.
  const orgName = useCallback(
    (organizationId) => (organizationId == null
      ? 'Public'
      : orgs.find(o => o.id === organizationId)?.name || `Org #${organizationId}`),
    [orgs],
  )

  return { scopeControl, applyScope, scopeKey: isSuperAdmin ? value : 'n/a', isSuperAdmin, orgs, orgName }
}
