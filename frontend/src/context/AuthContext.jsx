import { createContext, useContext, useState, useEffect } from 'react'
import { api } from '../api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [token, setToken] = useState(() => localStorage.getItem('token'))
  const [loading, setLoading] = useState(true)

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

  const logout = () => {
    localStorage.removeItem('token')
    setToken(null)
    setUser(null)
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
    <AuthContext.Provider value={{ user, token, login, logout, updateUser, setSession, loading }}>
      {children}
    </AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
