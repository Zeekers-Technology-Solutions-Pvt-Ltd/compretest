'use client'

import { useEffect, useState } from 'react'
import { api } from '../../../api'
import { useAuth } from '../../../context/AuthContext'
import { useToast } from '../../../context/ToastContext'
import { Loading, Spinner } from '../../../components/Shared'
import GroupChat from '../../../components/GroupChat'
import EmojiIcon from '@/components/EmojiIcon'
import { appConfirm, appPrompt } from '@/components/AppDialog'

// Student-facing "which group(s) am I in" view -- read-only counterpart
// of the admin Groups page (AdminGroups.jsx). Each group lists its full
// roster (see GET /user/groups in app/routers/user.py).
//
// Joining works two ways: an invite link (see GroupInvite.jsx), or -- for
// groups an admin marked "open" (e.g. NEET2026) -- the "Open groups"
// section below, where ANY signed-in user, including a self-registered
// account with no organization, can join with one click (see
// GET/POST /user/groups/open... in app/routers/user.py).
export default function Groups() {
  const { user, token } = useAuth()
  const toast = useToast()
  const [groups, setGroups] = useState([])
  const [openGroups, setOpenGroups] = useState([])
  const [loading, setLoading] = useState(true)
  const [expanded, setExpanded] = useState(() => new Set())
  const [busyId, setBusyId] = useState(null)
  const [chatOpen, setChatOpen] = useState(() => new Set())

  const load = async () => {
    try {
      const [mine, open] = await Promise.all([
        api.myGroups(token),
        // Open groups are a nice-to-have on this page -- if that call
        // fails, still show the student's own groups.
        api.openGroups(token).catch(() => []),
      ])
      setGroups(Array.isArray(mine) ? mine : [])
      setOpenGroups(Array.isArray(open) ? open : [])
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { if (token) load() }, [token])

  const toggle = (id) => {
    setExpanded(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  const toggleChat = (id) => {
    setChatOpen(prev => {
      const next = new Set(prev)
      next.has(id) ? next.delete(id) : next.add(id)
      return next
    })
  }

  const join = async (group) => {
    setBusyId(group.id)
    try {
      await api.joinOpenGroup(token, group.id)
      toast(`Joined "${group.name}"`, 'success')
      await load()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  const leave = async (group) => {
    if (!await appConfirm(`Leave "${group.name}"? You'll lose access to tests assigned to this group.`)) return
    setBusyId(group.id)
    try {
      await api.leaveOpenGroup(token, group.id)
      toast(`Left "${group.name}"`, 'success')
      await load()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBusyId(null)
    }
  }

  // Open groups this student can still join; ones they're already in show
  // up under "My groups" (with a Leave button, below).
  const joinable = openGroups.filter(g => !g.is_member)
  const openIds = new Set(openGroups.map(g => g.id))

  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">My Groups</h1>
        <p className="page-sub">Groups you're in, and open groups you can join yourself</p>
      </div>

      {loading ? (
        <Loading />
      ) : (
        <>
          {groups.length === 0 ? (
            <div className="glass-panel p-10 text-center fade-up mb-6">
              <div className="text-3xl mb-3"><EmojiIcon value="👥" /></div>
              <h2 className="font-head font-bold mb-2">You're not in any groups yet</h2>
              <p className="text-white/40 text-sm">
                {joinable.length > 0
                  ? 'Join one of the open groups below, or ask your teacher for a group invite link.'
                  : 'Ask your teacher or organization admin for a group invite link to join one.'}
              </p>
            </div>
          ) : (
            <div className="flex flex-col gap-4 mb-6">
              {groups.map(group => {
                const isExpanded = expanded.has(group.id)
                const canLeave = openIds.has(group.id)
                const isChatOpen = group.chat_enabled && chatOpen.has(group.id)
                return (
                  <div key={group.id} className="glass-panel fade-up p-0 overflow-hidden">
                    <div className="flex flex-wrap items-center justify-between gap-3 p-5 hover:bg-white/[0.03] transition-colors">
                      <button
                        type="button"
                        onClick={() => toggle(group.id)}
                        className="flex-1 min-w-0 text-left"
                      >
                        <div className="font-head font-bold text-lg">
                          {group.name}
                          {canLeave && <span className="badge-blue ml-2 align-middle">Open</span>}
                        </div>
                        {group.description && (
                          <div className="text-sm text-white/45 mt-1">{group.description}</div>
                        )}
                        <div className="text-xs text-white/35 mt-2">
                          {group.owner_name ? `Managed by ${group.owner_name} · ` : ''}
                          {group.member_count} member{group.member_count === 1 ? '' : 's'}
                        </div>
                      </button>
                      <div className="flex items-center gap-3 shrink-0">
                        {group.chat_enabled && (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => toggleChat(group.id)}
                          >
                            {isChatOpen ? 'Close chat' : 'Chat'}
                          </button>
                        )}
                        {canLeave && (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm"
                            onClick={() => leave(group)}
                            disabled={busyId === group.id}
                          >
                            {busyId === group.id ? <Spinner sm /> : 'Leave'}
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => toggle(group.id)}
                          className="text-xs text-white/30"
                        >
                          {isExpanded ? '▲ Hide members' : '▼ Show members'}
                        </button>
                      </div>
                    </div>

                    {isChatOpen && (
                      <div className="border-t border-white/10 px-5 py-4">
                        <GroupChat groupId={group.id} onDisabled={load} />
                      </div>
                    )}

                    {isExpanded && (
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
                                    {/* {m.email && (
                                      <div className="text-xs text-white/35 truncate">{m.email}</div>
                                    )} */}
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

          {/* OPEN GROUPS -- self-join, no invite link needed */}
          {joinable.length > 0 && (
            <div className="fade-up">
              <h2 className="font-head font-bold text-lg mb-1">Open groups</h2>
              <p className="text-sm text-white/40 mb-3">
                Anyone can join these. Once you're in, tests assigned to the group show up in your Quizzes.
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                {joinable.map(group => (
                  <div key={group.id} className="glass-panel p-5 flex flex-col gap-3">
                    <div className="min-w-0">
                      <div className="font-head font-bold text-base">{group.name}</div>
                      {group.description && (
                        <div className="text-sm text-white/45 mt-1">{group.description}</div>
                      )}
                      <div className="text-xs text-white/35 mt-2">
                        {group.owner_name ? `By ${group.owner_name}` : ''}
                        {group.owner_name && group.organization_name ? ' · ' : ''}
                        {group.organization_name || ''}
                        {(group.owner_name || group.organization_name) ? ' · ' : ''}
                        {group.member_count} member{group.member_count === 1 ? '' : 's'}
                      </div>
                    </div>
                    <div className="flex justify-end mt-auto">
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={() => join(group)}
                        disabled={busyId === group.id}
                      >
                        {busyId === group.id ? <Spinner sm /> : '+ Join group'}
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}
