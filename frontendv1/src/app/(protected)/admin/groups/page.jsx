'use client'

import { useEffect, useMemo, useState } from 'react'
import { api } from '../../../../api'
import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'
import { Loading, Spinner, CopyButton, Select } from '../../../../components/Shared'
import TourButton from '../../../../components/tutorial/TourButton'
import { groupsTutorialSteps } from '../../../../components/tutorial/groupsTutorialSteps'
import GroupChat from '../../../../components/GroupChat'
import { appConfirm, appPrompt } from '@/components/AppDialog'

export default function AdminGroups() {
  const { token } = useAuth()
  const toast = useToast()
  const [groups, setGroups] = useState([])
  const [users, setUsers] = useState([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [form, setForm] = useState({ name: '', description: '', is_open: false })
  const [memberDraft, setMemberDraft] = useState({})
  const [inviteLinks, setInviteLinks] = useState({})
  const [maxUsesDraft, setMaxUsesDraft] = useState({})
  const [qrByGroup, setQrByGroup] = useState({})
  const [qrLoading, setQrLoading] = useState({})
  const [saving, setSaving] = useState(false)
  const [chatOpen, setChatOpen] = useState({})

  const load = async () => {
    setLoading(true)
    try {
      const [g, u] = await Promise.all([api.adminGroups(token), api.adminUsers(token)])
      setGroups(g)
      setUsers(u.filter(x => !x.is_admin))
      // Reflect any invite already created for a group (survives reload;
      // see GroupOut.invite_token) instead of only knowing about invites
      // created in this browser session.
      setInviteLinks(prev => {
        const next = { ...prev }
        for (const group of g) {
          if (group.invite_token && group.invitation_enabled) {
            next[group.id] = {
              url: `${window.location.origin}/groups/join/${group.invite_token}`,
              max_uses: group.invitation_max_uses,
              use_count: group.invitation_use_count,
            }
          }
        }
        return next
      })
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [token])

  const filteredGroups = useMemo(
    () => groups.filter(g => `${g.name} ${g.description || ''}`.toLowerCase().includes(search.toLowerCase())),
    [groups, search]
  )

  const createGroup = async () => {
    if (!form.name.trim()) return toast('Group name is required', 'error')
    setSaving(true)
    try {
      await api.createGroup(token, form)
      setForm({ name: '', description: '', is_open: false })
      toast('Group created', 'success')
      load()
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setSaving(false)
    }
  }

  const renameGroup = async (group) => {
    const name = await appPrompt('New group name', group.name)
    if (!name || !name.trim()) return
    try {
      await api.updateGroup(token, group.id, { name })
      toast('Group renamed', 'success')
      load()
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const toggleOpen = async (group) => {
    const makeOpen = !group.is_open
    if (makeOpen && !await appConfirm(
      `Make "${group.name}" an open group? Every signed-in user. Including self-registered accounts. Will see it on their Groups page and can join it themselves.`
    )) return
    try {
      await api.updateGroup(token, group.id, { is_open: makeOpen })
      toast(makeOpen ? 'Group is now open. Anyone can join' : 'Group is now private', 'success')
      load()
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const toggleChat = async (group) => {
    const enable = !group.chat_enabled
    try {
      await api.setGroupChatEnabled(token, group.id, enable)
      toast(enable ? 'Group chat enabled' : 'Group chat disabled (message history is kept)', 'success')
      load()
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const deleteGroup = async (group) => {
    if (!await appConfirm(`Delete group "${group.name}"?`)) return
    try {
      await api.deleteGroup(token, group.id)
      toast('Group deleted', 'success')
      load()
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const addMember = async (groupId) => {
    const studentId = Number(memberDraft[groupId] || 0)
    if (!studentId) return toast('Choose a student', 'error')
    try {
      await api.addGroupMember(token, groupId, { student_id: studentId })
      setMemberDraft(prev => ({ ...prev, [groupId]: '' }))
      toast('Student added', 'success')
      load()
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const getInvite = async (group) => {
    try {
      const maxUses = Number(maxUsesDraft[group.id]) || undefined
      const invite = await api.createGroupInvite(token, group.id, maxUses)
      const url = `${window.location.origin}/groups/join/${invite.invite_token}`
      setInviteLinks(prev => ({ ...prev, [group.id]: { url, max_uses: invite.invitation_max_uses, use_count: invite.invitation_use_count } }))
      toast('Invite link ready', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const regenerateInvite = async (group) => {
    if (!await appConfirm('The old invite link and QR code will stop working immediately. Continue?')) return
    try {
      const maxUses = Number(maxUsesDraft[group.id]) || undefined
      const invite = await api.regenerateGroupInvite(token, group.id, maxUses)
      const url = `${window.location.origin}/groups/join/${invite.invite_token}`
      setInviteLinks(prev => ({ ...prev, [group.id]: { url, max_uses: invite.invitation_max_uses, use_count: invite.invitation_use_count } }))
      setQrByGroup(prev => {
        const next = { ...prev }
        if (next[group.id]) URL.revokeObjectURL(next[group.id])
        delete next[group.id]
        return next
      })
      toast('Invite link regenerated. The old link no longer works', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const revokeInvite = async (group) => {
    try {
      await api.revokeGroupInvite(token, group.id)
      setInviteLinks(prev => {
        const next = { ...prev }
        delete next[group.id]
        return next
      })
      setQrByGroup(prev => {
        const next = { ...prev }
        if (next[group.id]) URL.revokeObjectURL(next[group.id])
        delete next[group.id]
        return next
      })
      toast('Invite revoked', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const showQr = async (group) => {
    const invite = inviteLinks[group.id]
    if (!invite) return
    setQrLoading(prev => ({ ...prev, [group.id]: true }))
    try {
      const blob = await api.fetchGroupInviteQr(token, group.id, invite.url)
      const objectUrl = URL.createObjectURL(blob)
      setQrByGroup(prev => {
        if (prev[group.id]) URL.revokeObjectURL(prev[group.id])
        return { ...prev, [group.id]: objectUrl }
      })
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setQrLoading(prev => ({ ...prev, [group.id]: false }))
    }
  }

  const downloadQr = (group) => {
    const objectUrl = qrByGroup[group.id]
    if (!objectUrl) return
    const a = document.createElement('a')
    a.href = objectUrl
    a.download = `${group.name.replace(/\s+/g, '-').toLowerCase()}-invite-qr.png`
    a.click()
  }

  const removeMember = async (groupId, studentId) => {
    try {
      await api.removeGroupMember(token, groupId, studentId)
      toast('Student removed', 'success')
      load()
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const studentsById = useMemo(() => Object.fromEntries(users.map(u => [u.id, u])), [users])

  return (
    <div className="page-wrap">
      <div className="page-header fade-up flex justify-between items-start gap-3">
        <div>
          <h1 className="page-title">Groups & Classes</h1>
          <p className="page-sub">Create class rosters, manage members, and prepare groups for future assignments</p>
        </div>
        <TourButton steps={groupsTutorialSteps} storageKey="cm_groups_tour_seen_v1" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-[340px_1fr] gap-5">
        <div className="card h-fit" data-tutorial-id="groups-create-panel">
          <h2 className="font-head font-bold text-lg mb-4">Create Group</h2>
          <div className="grid gap-3">
            <input className="input" placeholder="Group name" value={form.name} onChange={e => setForm(prev => ({ ...prev, name: e.target.value }))} />
            <textarea className="input" rows={3} placeholder="Description" value={form.description} onChange={e => setForm(prev => ({ ...prev, description: e.target.value }))} />
            <label className="flex items-start gap-2.5 text-sm text-white/60 cursor-pointer">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={form.is_open}
                onChange={e => setForm(prev => ({ ...prev, is_open: e.target.checked }))}
              />
              <span>
                <span className="text-white/85 font-medium">Open group</span>
                <span className="block text-xs text-white/40 mt-0.5">
                  Anyone signed in. Including self-registered users. Can find and join it themselves (e.g. NEET2026).
                </span>
              </span>
            </label>
            <button className="btn btn-primary" onClick={createGroup} disabled={saving}>
              {saving ? <Spinner sm /> : 'Create Group'}
            </button>
          </div>
          <div className="divider" />
          <input className="input" data-tutorial-id="groups-search" placeholder="Search groups" value={search} onChange={e => setSearch(e.target.value)} />
        </div>

        <div className="grid gap-4" data-tutorial-id="groups-list">
          {loading ? <Loading /> : filteredGroups.length === 0 ? (
            <div className="glass-panel p-10 text-center text-white/45">No groups yet.</div>
          ) : filteredGroups.map(group => (
            <div key={group.id} className="card">
              <div className="flex flex-wrap justify-between items-start gap-3 mb-4">
                <div>
                  <h3 className="font-head text-lg font-bold">
                    {group.name}
                    {group.is_open && <span className="badge-blue ml-2 align-middle">Open</span>}
                    {group.chat_enabled && <span className="badge-blue ml-2 align-middle">Chat on</span>}
                  </h3>
                  <div className="text-sm text-white/45">{group.description || 'No description'}</div>
                  <div className="text-xs text-white/30 mt-1">{group.member_count} students</div>
                </div>
                <div className="flex flex-wrap gap-2" data-tutorial-id="groups-row-actions">
                  {inviteLinks[group.id] ? (
                    <>
                      <CopyButton value={inviteLinks[group.id].url} label="Copy link" />
                      <button className="btn btn-ghost btn-sm" onClick={() => showQr(group)} disabled={qrLoading[group.id]}>
                        {qrLoading[group.id] ? <Spinner sm /> : 'QR code'}
                      </button>
                      <button className="btn btn-ghost btn-sm" onClick={() => regenerateInvite(group)}>Regenerate</button>
                      <button className="btn btn-danger btn-sm" onClick={() => revokeInvite(group)}>Revoke</button>
                    </>
                  ) : (
                    <button className="btn btn-ghost btn-sm" onClick={() => getInvite(group)}>Invite Link</button>
                  )}
                  <button className="btn btn-ghost btn-sm" onClick={() => toggleOpen(group)}>
                    {group.is_open ? 'Make private' : 'Make open'}
                  </button>
                  {group.chat_enabled && (
                    <button className="btn btn-ghost btn-sm" onClick={() => setChatOpen(prev => ({ ...prev, [group.id]: !prev[group.id] }))}>
                      {chatOpen[group.id] ? 'Hide chat' : 'Open chat'}
                    </button>
                  )}
                  <button className="btn btn-ghost btn-sm" onClick={() => toggleChat(group)}>
                    {group.chat_enabled ? 'Disable chat' : 'Enable chat'}
                  </button>
                  <button className="btn btn-ghost btn-sm" onClick={() => renameGroup(group)}>Rename</button>
                  <button className="btn btn-danger btn-sm" onClick={() => deleteGroup(group)}>Delete</button>
                </div>
              </div>

              {group.chat_enabled && chatOpen[group.id] && (
                <div className="mb-4">
                  <GroupChat groupId={group.id} onDisabled={load} />
                </div>
              )}

              {!inviteLinks[group.id] && (
                <div className="mb-4 flex items-center gap-2 text-sm text-white/45">
                  <span>Usage limit (optional):</span>
                  <input
                    type="number"
                    min="1"
                    className="input w-24 py-1"
                    placeholder="Unlimited"
                    value={maxUsesDraft[group.id] || ''}
                    onChange={e => setMaxUsesDraft(prev => ({ ...prev, [group.id]: e.target.value }))}
                  />
                </div>
              )}

              {inviteLinks[group.id] && (
                <div className="mt-4 mb-4 flex flex-wrap items-start gap-4">
                  <div className="text-sm text-white/45 break-all">
                    <div>Invite link: <span className="text-white/80">{inviteLinks[group.id].url}</span></div>
                    <div className="mt-1 text-white/35">
                      {inviteLinks[group.id].max_uses
                        ? `${inviteLinks[group.id].use_count || 0} / ${inviteLinks[group.id].max_uses} uses`
                        : 'Unlimited uses'}
                    </div>
                    <div className="mt-2 flex items-center gap-2">
                      <span>Change limit:</span>
                      <input
                        type="number"
                        min="1"
                        className="input w-24 py-1"
                        placeholder={inviteLinks[group.id].max_uses ? String(inviteLinks[group.id].max_uses) : 'Unlimited'}
                        value={maxUsesDraft[group.id] || ''}
                        onChange={e => setMaxUsesDraft(prev => ({ ...prev, [group.id]: e.target.value }))}
                      />
                      <span className="text-white/25">(applies on Regenerate)</span>
                    </div>
                  </div>
                  {qrByGroup[group.id] && (
                    <div className="flex flex-col items-center gap-2">
                      <img src={qrByGroup[group.id]} alt="Group invite QR code" className="h-32 w-32 rounded-lg border border-white/10 bg-white p-2" />
                      <button className="btn btn-ghost btn-sm" onClick={() => downloadQr(group)}>Download QR</button>
                    </div>
                  )}
                </div>
              )}

              <div className="grid grid-cols-1 md:grid-cols-[1fr_auto] gap-3 mb-4" data-tutorial-id="groups-members">
                <Select value={String(memberDraft[group.id] || '')} onChange={value => setMemberDraft(prev => ({ ...prev, [group.id]: value }))}
                  placeholder="Add student" options={[{ value: '', label: 'Add student' }, ...users.map(user => ({ value: String(user.id), label: `${user.username}${user.name ? ` · ${user.name}` : ''}` }))]} />
                <button className="btn btn-primary" onClick={() => addMember(group.id)}>Add</button>
              </div>

              <div className="flex flex-wrap gap-2">
                {group.members.length === 0 ? (
                  <span className="text-sm text-white/40">No students in this group yet.</span>
                ) : group.members.map(member => (
                  <span key={member.student_id} className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-sm">
                    <span>{member.username}</span>
                    <button className="text-white/35 hover:text-rose-300" onClick={() => removeMember(group.id, member.student_id)}>×</button>
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
