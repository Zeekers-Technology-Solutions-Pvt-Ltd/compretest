import { useEffect, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { Loading } from '../components/Shared'

// Student-facing "which group(s) am I in" view -- read-only counterpart
// of the admin Groups page (AdminGroups.jsx). Joining still happens via
// an invite link (see GroupInvite.jsx); this page only lists what the
// student is already a member of, each with its full roster (see
// GET /user/groups in app/routers/user.py).
export default function Groups() {
  const { user, token } = useAuth()
  const toast = useToast()
  const [groups, setGroups] = useState([])
  const [loading, setLoading] = useState(true)
  const [expanded, setExpanded] = useState(() => new Set())

  useEffect(() => {
    api.myGroups(token)
      .then(setGroups)
      .catch(e => toast(e.message, 'error'))
      .finally(() => setLoading(false))
  }, [token])

  const toggle = (id) => {
    setExpanded(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">My Groups</h1>
        <p className="page-sub">Groups you've been added to, and who else is in them</p>
      </div>

      {loading ? (
        <Loading />
      ) : groups.length === 0 ? (
        <div className="glass-panel p-10 text-center fade-up">
          <div className="text-3xl mb-3">👥</div>
          <h2 className="font-head font-bold mb-2">You're not in any groups yet</h2>
          <p className="text-white/40 text-sm">
            Ask your teacher or organization admin for a group invite link to join one.
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          {groups.map(group => {
            const isOpen = expanded.has(group.id)
            return (
              <div key={group.id} className="glass-panel fade-up p-0 overflow-hidden">
                <button
                  type="button"
                  onClick={() => toggle(group.id)}
                  className="w-full flex flex-wrap items-center justify-between gap-3 p-5 text-left transition-colors hover:bg-white/[0.03]"
                >
                  <div className="min-w-0">
                    <div className="font-head font-bold text-lg">{group.name}</div>
                    {group.description && (
                      <div className="text-sm text-white/45 mt-1">{group.description}</div>
                    )}
                    <div className="text-xs text-white/35 mt-2">
                      {group.owner_name ? `Managed by ${group.owner_name} · ` : ''}
                      {group.member_count} member{group.member_count === 1 ? '' : 's'}
                    </div>
                  </div>
                  <span className="text-xs text-white/30 shrink-0">
                    {isOpen ? '▲ Hide members' : '▼ Show members'}
                  </span>
                </button>

                {isOpen && (
                  <div className="border-t border-white/10 px-5 py-4 bg-black/10">
                    {group.members.length === 0 ? (
                      <div className="text-sm text-white/35">No other members yet.</div>
                    ) : (
                      <div className="grid gap-2 sm:grid-cols-2">
                        {group.members
                          .slice()
                          .sort((a, b) => (a.name || a.username).localeCompare(b.name || b.username))
                          .map(m => (
                            <div
                              key={m.student_id}
                              className={`flex items-center gap-3 rounded-xl border px-3 py-2.5 ${
                                m.student_id === user?.id
                                  ? 'border-accent-400/30 bg-accent-400/[0.06]'
                                  : 'border-white/10 bg-white/[0.03]'
                              }`}
                            >
                              <div className="w-8 h-8 rounded-full shrink-0 bg-white/[0.06] border border-white/10 flex items-center justify-center">
                                <span className="font-head font-bold text-xs text-white/50">
                                  {(m.name || m.username || '?').slice(0, 1).toUpperCase()}
                                </span>
                              </div>
                              <div className="min-w-0">
                                <div className="text-sm font-medium truncate">
                                  {m.name || m.username}
                                  {m.student_id === user?.id && (
                                    <span className="text-accent-400 ml-1.5 text-xs font-semibold">(you)</span>
                                  )}
                                </div>
                                {m.email && (
                                  <div className="text-xs text-white/35 truncate">{m.email}</div>
                                )}
                              </div>
                            </div>
                          ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
