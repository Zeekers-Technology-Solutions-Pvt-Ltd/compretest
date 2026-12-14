'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { Spinner } from './Shared'
import { appConfirm, appPrompt } from '@/components/AppDialog'

// Group chat panel -- talks to app/routers/group_chat.py. Used on the
// student Groups page (and reusable on the admin page). Plain polling:
// the first load fetches the newest PAGE messages, then every POLL_MS we
// ask only for messages newer than the last one we have (?after_id=).
// Polling pauses while the tab is hidden and catches up when it's visible.
//
// Props:
//   groupId   -- the group to chat in
//   onDisabled -- optional; called when the server says chat is turned off
//                 (403), so the parent can refresh its own group list.

const POLL_MS = 4000
const PAGE = 50
const MAX_LEN = 1000

function formatTime(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const today = new Date()
  const sameDay = d.toDateString() === today.toDateString()
  const time = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  return sameDay ? time : `${d.toLocaleDateString([], { day: 'numeric', month: 'short' })}, ${time}`
}

export default function GroupChat({ groupId, onDisabled }) {
  const { token } = useAuth()
  const toast = useToast()
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(true)
  const [loadingEarlier, setLoadingEarlier] = useState(false)
  const [hasMore, setHasMore] = useState(false)
  const [canManage, setCanManage] = useState(false)
  const [off, setOff] = useState(false)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)

  const listRef = useRef(null)
  const lastIdRef = useRef(0)
  const stickToBottomRef = useRef(true)
  const busyRef = useRef(false)

  const merge = useCallback((incoming) => {
    if (!incoming.length) return
    setMessages(prev => {
      const seen = new Set(prev.map(m => m.id))
      const fresh = incoming.filter(m => !seen.has(m.id))
      if (!fresh.length) return prev
      const next = [...prev, ...fresh].sort((a, b) => a.id - b.id)
      lastIdRef.current = next[next.length - 1].id
      return next
    })
  }, [])

  const handleError = useCallback((e, quiet) => {
    if (e?.status === 403) {
      setOff(true)
      onDisabled?.()
      return
    }
    if (!quiet) toast(e.message, 'error')
  }, [onDisabled, toast])

  // First load (and reload when the group changes)
  useEffect(() => {
    if (!token || !groupId) return
    let cancelled = false
    setMessages([])
    setOff(false)
    setLoading(true)
    lastIdRef.current = 0
    stickToBottomRef.current = true
    api.groupChatMessages(token, groupId, { limit: PAGE })
      .then(res => {
        if (cancelled) return
        const list = res.messages || []
        setMessages(list)
        setHasMore(list.length >= PAGE)
        setCanManage(!!res.can_manage)
        lastIdRef.current = list.length ? list[list.length - 1].id : 0
      })
      .catch(e => { if (!cancelled) handleError(e, false) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [token, groupId]) // eslint-disable-line react-hooks/exhaustive-deps

  // Polling for newer messages
  useEffect(() => {
    if (!token || !groupId || loading || off) return
    let stopped = false
    const tick = async () => {
      if (stopped || busyRef.current || document.hidden) return
      busyRef.current = true
      try {
        const res = await api.groupChatMessages(token, groupId, { afterId: lastIdRef.current || undefined })
        if (!stopped) merge(res.messages || [])
      } catch (e) {
        if (!stopped) handleError(e, true)
      } finally {
        busyRef.current = false
      }
    }
    const timer = setInterval(tick, POLL_MS)
    const onVisible = () => { if (!document.hidden) tick() }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stopped = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [token, groupId, loading, off, merge, handleError])

  // Keep the newest message in view -- but only if the reader was already at the bottom
  useEffect(() => {
    const el = listRef.current
    if (el && stickToBottomRef.current) el.scrollTop = el.scrollHeight
  }, [messages])

  const onScroll = () => {
    const el = listRef.current
    if (!el) return
    stickToBottomRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60
  }

  const loadEarlier = async () => {
    if (!messages.length || loadingEarlier) return
    setLoadingEarlier(true)
    const el = listRef.current
    const prevHeight = el ? el.scrollHeight : 0
    try {
      const res = await api.groupChatMessages(token, groupId, { beforeId: messages[0].id, limit: PAGE })
      const older = res.messages || []
      setHasMore(older.length >= PAGE)
      stickToBottomRef.current = false
      setMessages(prev => {
        const seen = new Set(prev.map(m => m.id))
        return [...older.filter(m => !seen.has(m.id)), ...prev]
      })
      // Keep the reader's place after older messages are prepended
      requestAnimationFrame(() => {
        if (el) el.scrollTop = el.scrollHeight - prevHeight
      })
    } catch (e) {
      handleError(e, false)
    } finally {
      setLoadingEarlier(false)
    }
  }

  const send = async () => {
    const body = draft.trim()
    if (!body || sending) return
    setSending(true)
    try {
      const msg = await api.postGroupChatMessage(token, groupId, body)
      setDraft('')
      stickToBottomRef.current = true
      merge([msg])
    } catch (e) {
      handleError(e, false)
    } finally {
      setSending(false)
    }
  }

  const remove = async (message) => {
    if (!await appConfirm('Delete this message?')) return
    try {
      await api.deleteGroupChatMessage(token, groupId, message.id)
      setMessages(prev => prev.filter(m => m.id !== message.id))
    } catch (e) {
      handleError(e, false)
    }
  }

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      send()
    }
  }

  if (off) {
    return (
      <div className="text-sm text-white/40 py-6 text-center">
        Chat has been turned off for this group.
      </div>
    )
  }

  return (
    <div className="flex flex-col rounded-xl border border-white/10 bg-black/10 overflow-hidden">
      <div
        ref={listRef}
        onScroll={onScroll}
        className="flex flex-col gap-2 p-3 overflow-y-auto"
        style={{ height: 340 }}
      >
        {loading ? (
          <div className="m-auto"><Spinner /></div>
        ) : (
          <>
            {hasMore && (
              <button
                type="button"
                className="btn btn-ghost btn-sm self-center"
                onClick={loadEarlier}
                disabled={loadingEarlier}
              >
                {loadingEarlier ? <Spinner sm /> : 'Load earlier messages'}
              </button>
            )}
            {messages.length === 0 ? (
              <div className="m-auto text-sm text-white/35">No messages yet. Say hello</div>
            ) : messages.map(m => (
              <div key={m.id} className={`flex flex-col max-w-[85%] ${m.is_mine ? 'self-end items-end' : 'self-start items-start'}`}>
                <div className="text-[11px] text-white/35 mb-0.5 px-1">
                  {m.is_mine ? 'You' : m.author_name}
                  {m.author_is_staff && <span className="badge-blue ml-1.5">Teacher</span>}
                  <span className="ml-1.5 text-white/25">{formatTime(m.created_at)}</span>
                </div>
                <div
                  className={`rounded-2xl px-3 py-2 text-sm whitespace-pre-wrap break-words border ${
                    m.is_mine
                      ? 'bg-accent-400/[0.12] border-accent-400/30'
                      : 'bg-white/[0.04] border-white/10'
                  }`}
                >
                  {m.body}
                </div>
                {(m.is_mine || canManage) && (
                  <button
                    type="button"
                    className="text-[11px] text-white/25 hover:text-rose-300 mt-0.5 px-1"
                    onClick={() => remove(m)}
                  >
                    Delete
                  </button>
                )}
              </div>
            ))}
          </>
        )}
      </div>

      <div className="flex items-end gap-2 border-t border-white/10 p-3">
        <textarea
          className="input flex-1 resize-none"
          rows={1}
          maxLength={MAX_LEN}
          placeholder="Write a message…  (Enter to send, Shift+Enter for a new line)"
          value={draft}
          onChange={e => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          disabled={loading}
        />
        <button className="btn btn-primary" onClick={send} disabled={sending || loading || !draft.trim()}>
          {sending ? <Spinner sm /> : 'Send'}
        </button>
      </div>
    </div>
  )
}
