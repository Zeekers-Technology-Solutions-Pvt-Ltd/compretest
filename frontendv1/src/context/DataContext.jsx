'use client'

/**
 * DataContext — central cache for all API data.
 *
 * Eliminates duplicate fetches when navigating between pages.
 * Each cache entry has a TTL (default 60s). Stale data is shown
 * immediately while a background refresh runs silently.
 *
 * Usage:
 *   const { userQuizzes, myResults, adminStats, ... } = useData()
 *   userQuizzes.data   → cached array (or null while loading first time)
 *   userQuizzes.loading → true only on the very first fetch
 *   userQuizzes.refresh() → force refetch
 */

import { createContext, useContext, useRef, useCallback, useState, useEffect } from 'react'
import { api } from '../api'
import { useAuth } from './AuthContext'

const DataContext = createContext(null)

const TTL = {
  userQuizzes:  60_000,   // 60s  — quiz list changes rarely
  myResults:    30_000,   // 30s  — results after submit
  adminStats:   20_000,   // 20s  — dashboard counters
  adminQuizzes: 45_000,   // 45s
  adminUsers:   60_000,   // 60s  — user list rarely changes
  orgProfile:   60_000,   // 60s  — org name/description, edited rarely
  managers:     30_000,   // 30s  — manager roster, org admin only
}

// After a failed background fetch, wait this long before retrying.
const FAILURE_COOLDOWN_MS = 10_000

function makeEntry() {
  return { data: null, fetchedAt: 0, promise: null }
}

export function DataProvider({ children }) {
  const { token } = useAuth()

  // Stable cache ref — survives re-renders, clears on token change
  const cache = useRef({
    userQuizzes:  makeEntry(),
    myResults:    makeEntry(),
    adminStats:   makeEntry(),
    adminQuizzes: makeEntry(),
    adminUsers:   makeEntry(),
    orgProfile:   makeEntry(),
    managers:     makeEntry(),
  })

  // Force-update subscribers when a key's data changes
  const [version, setVersion] = useState(0)
  const bump = useCallback(() => setVersion(v => v + 1), [])

  // Clear cache on logout / token change
  useEffect(() => {
    if (!token) {
      Object.keys(cache.current).forEach(k => { cache.current[k] = makeEntry() })
      bump()
    }
  }, [token])

  /**
   * Generic fetch-with-cache.
   * Returns cached data if fresh; otherwise fetches, updates cache, bumps state.
   * Deduplicates concurrent fetches (in-flight promise reuse).
   */
  const fetch = useCallback((key, fetcher, ttl) => {
    const entry = cache.current[key] || (cache.current[key] = makeEntry())
    const now = Date.now()

    // Fresh data — return immediately, no fetch
    if (entry.data !== null && now - entry.fetchedAt < ttl) {
      return entry.data
    }

    // A recent attempt failed -- don't hammer the API (and the console) on
    // every re-render; try again after a short cool-down.
    if (entry.failedAt && now - entry.failedAt < FAILURE_COOLDOWN_MS) {
      return entry.data
    }

    // Already fetching — don't fire a second request
    if (!entry.promise) {
      entry.promise = fetcher()
        .then(data => {
          cache.current[key] = { data, fetchedAt: Date.now(), promise: null }
          bump()
          return data
        })
        .catch(err => {
          // Fire-and-forget path: nobody awaits this promise, so re-throwing
          // here surfaced as an "unhandledRejection". Log and remember the
          // failure instead; refresh() (below) still rejects for callers
          // that do await it.
          entry.promise = null
          entry.failedAt = Date.now()
          console.error(`[cache] ${key} failed:`, err)
          return null
        })
    }

    return entry.data  // Return stale (or null) while fetching
  }, [token, bump])

  const isLoading = useCallback((key) => {
    const e = cache.current[key]
    return !!e && e.data === null && e.promise !== null
  }, [version])

  const getData = useCallback((key) => cache.current[key]?.data ?? null, [version])

  const refresh = useCallback((key, fetcher, ttl) => {
    if (!cache.current[key]) cache.current[key] = makeEntry()
    // Deliberately bypasses the fetch()/entry.promise cache-hit logic above
    // (rather than just zeroing fetchedAt and calling fetch()) so a refresh
    // always fires a real network request, even if another fetch for this
    // key happened to be in flight the instant this was called. Returns the
    // promise so callers (e.g. a Refresh button) can await completion
    // instead of the previous fire-and-forget.
    const promise = fetcher()
      .then(data => {
        cache.current[key] = { data, fetchedAt: Date.now(), promise: null }
        bump()
        return data
      })
      .catch(err => {
        cache.current[key].promise = null
        console.error(`[cache] ${key} failed:`, err)
        throw err
      })
    cache.current[key].promise = promise
    return promise
  }, [bump])

  // ── Public interface ────────────────────────────────────

  const userQuizzes = {
    get data() { return getData('userQuizzes') },
    get loading() { return isLoading('userQuizzes') },
    load: (params = '') => fetch('userQuizzes', () => api.userQuizzes(token, params), TTL.userQuizzes),
    refresh: (params = '') => refresh('userQuizzes', () => api.userQuizzes(token, params), TTL.userQuizzes),
  }

  const myResults = {
    get data() { return getData('myResults') },
    get loading() { return isLoading('myResults') },
    load: () => fetch('myResults', () => api.myResults(token), TTL.myResults),
    refresh: () => refresh('myResults', () => api.myResults(token), TTL.myResults),
  }

  const adminStats = {
    get data() { return getData('adminStats') },
    get loading() { return isLoading('adminStats') },
    load: () => fetch('adminStats', () => api.adminStats(token), TTL.adminStats),
    refresh: () => refresh('adminStats', () => api.adminStats(token), TTL.adminStats),
  }

  const adminQuizzes = {
    get data() { return getData('adminQuizzes') },
    get loading() { return isLoading('adminQuizzes') },
    load: () => fetch('adminQuizzes', () => api.adminQuizzes(token), TTL.adminQuizzes),
    refresh: () => refresh('adminQuizzes', () => api.adminQuizzes(token), TTL.adminQuizzes),
  }

  // A Super Admin's user roster is platform-wide and can be narrowed per
  // organization (?organization_id= / ?public=true -- see PlatformScope in
  // app/services/rbac.py), so each scope gets its own cache entry. Without
  // that, switching organizations would show the previous org's roster
  // from cache until the TTL expired.
  const adminUsersKey = (params) => (params ? `adminUsers${params}` : 'adminUsers')

  const adminUsers = {
    get data() { return getData('adminUsers') },
    get loading() { return isLoading('adminUsers') },
    load: (params = '') => fetch(adminUsersKey(params), () => api.adminUsers(token, params), TTL.adminUsers),
    refresh: (params = '') => refresh(adminUsersKey(params), () => api.adminUsers(token, params), TTL.adminUsers),
    // Scoped accessors -- `data`/`loading` above can't take an argument, so
    // a caller that passes params reads its own entry through these.
    dataFor: (params = '') => getData(adminUsersKey(params)),
    loadingFor: (params = '') => isLoading(adminUsersKey(params)),
  }

  const orgProfile = {
    get data() { return getData('orgProfile') },
    get loading() { return isLoading('orgProfile') },
    load: () => fetch('orgProfile', () => api.getOrganization(token), TTL.orgProfile),
    refresh: () => refresh('orgProfile', () => api.getOrganization(token), TTL.orgProfile),
  }

  const managers = {
    get data() { return getData('managers') },
    get loading() { return isLoading('managers') },
    load: () => fetch('managers', () => api.listManagers(token), TTL.managers),
    refresh: () => refresh('managers', () => api.listManagers(token), TTL.managers),
  }

  const [link,setLink]=useState('')

  const [fullscreen, setFullscreen] = useState(false)

  const [countTabSwitch,setCountTabSwitch] =useState(0)


  return (
    <DataContext.Provider value={{ userQuizzes, myResults, adminStats, adminQuizzes, adminUsers, orgProfile, managers, cacheVersion: version,link ,setLink,fullscreen,setFullscreen,countTabSwitch,setCountTabSwitch}}>
      {children}
    </DataContext.Provider>
  )
}

export const useData = () => useContext(DataContext)
