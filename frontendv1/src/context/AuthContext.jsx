'use client'

import { createContext, useContext, useState, useEffect, useRef } from 'react'
import { useRouter } from 'next/navigation'
import { api } from '../api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const router = useRouter()
  const [user, setUser] = useState(null)
  const [token, setToken] = useState(() => typeof window === 'undefined' ? null : localStorage.getItem('token'))
  const [loading, setLoading] = useState(true)
  // Flips true for the duration of an explicit logout() call. (protected)/
  // layout.jsx also watches `user` and redirects to /login the instant it
  // goes null -- without this flag that effect and logout()'s own
  // router.push('/') both fire off the same state update, and the layout's
  // router.replace('/login?...') tends to win the race, overriding the
  // push. The layout checks this ref and skips its redirect once when it's
  // set, so a real session expiry (flag false) still goes to /login same
  // as before, but a deliberate logout goes where logout() sends it.
  const loggingOutRef = useRef(false)

  useEffect(() => {
    if (token) {
      api.me(token)
        .then(u => setUser(u))
        .catch(() => { setToken(null); localStorage.removeItem('token') })
        .finally(() => setLoading(false))
    } else {
      setLoading(false)
    }
  }, [token])

  const login = async (username, password) => {
    const data = await api.login(username, password)
    localStorage.setItem('token', data.access_token)
    setToken(data.access_token)
    setUser(data.user)
    return data.user
  }

  // Self-register-or-login via Google -- same shape/role as login()
  // above, just posting the Google ID token instead of a
  // username/password pair. See api.googleAuth / POST /auth/google.
  const loginWithGoogle = async (credential) => {
    const data = await api.googleAuth(credential)
    localStorage.setItem('token', data.access_token)
    setToken(data.access_token)
    setUser(data.user)
    return data.user
  }

  const logout = () => {
    loggingOutRef.current = true
    localStorage.removeItem('token')
    // Full navigation: tears the protected shell down in one step instead of
    // re-rendering it empty (which flashed the loader / shook the layout).
    window.location.replace('/login')
  }

  // Applies an already-fetched Token payload ({ access_token, user })
  // directly, without a second network round-trip -- used by flows that
  // get a Token back from somewhere other than /auth/login (e.g.
  // self-register-and-join via a group invite link, see GroupInvite.jsx
  // + POST /public/groups/invite/{token}/register).
  const setSession = (data) => {
    localStorage.setItem('token', data.access_token)
    setToken(data.access_token)
    setUser(data.user)
  }

  // Merge partial fields into the current user — used after actions like
  // uploading a new profile picture, where the server hands back the full
  // updated user object.
  const updateUser = (partial) => {
    setUser(prev => prev ? { ...prev, ...partial } : prev)
  }

  return (
    <AuthContext.Provider value={{ user, token, login, loginWithGoogle, logout, updateUser, setSession, loading, loggingOutRef }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
