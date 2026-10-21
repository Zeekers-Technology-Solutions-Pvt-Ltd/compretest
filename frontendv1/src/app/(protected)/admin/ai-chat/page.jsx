'use client'

import { useEffect, useMemo, useRef, useState, useCallback } from 'react'

import { useAuth } from '../../../../context/AuthContext'
import { useToast } from '../../../../context/ToastContext'

import { Loading, Spinner, EmptyState, DiffBadge, Select } from '../../../../components/Shared'
import { questionTypeLabel } from '../../../../components/QuestionEditor'
import QuestionText, { MathText } from '../../../../components/QuestionText'
import TourButton from '../../../../components/tutorial/TourButton'
import { aiChatTutorialSteps } from '../../../../components/tutorial/aiChatTutorialSteps'
import { api } from '../../../../api'

const KEYS = ['A', 'B', 'C', 'D']
const K_LEVELS = ['K1', 'K2', 'K3', 'K4', 'K5']

// ============================================================
// READ-ONLY ANSWER SUMMARY -- trimmed mirror of the one in
// AdminAiQuestions.jsx (not exported from that page module, so
// duplicated here rather than imported, same as its own comment notes
// for AdminQuestionBank's version).
// ============================================================

function AnswerSummary({ q }) {
  const type = q.question_type || 'multiple_choice'

  if (type === 'multiple_choice' || type === 'true_false') {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.375rem' }}>
        {(q.options || []).map((opt, index) => {
          const correct = q.correct_option === index
          return (
            <div key={index} style={{
              display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.3rem 0.5rem',
              background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
              border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
              borderRadius: 6, fontSize: '0.76rem',
            }}>
              <span style={{
                width: 18, height: 18, borderRadius: 4, flexShrink: 0,
                background: correct ? 'var(--accent2)' : 'var(--card2)',
                color: correct ? '#0a0a0f' : 'var(--text3)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontSize: '0.62rem', fontWeight: 700,
              }}>{KEYS[index] || index + 1}</span>
              <span style={{
                color: correct ? 'var(--accent2)' : 'var(--text2)', flex: 1, minWidth: 0,
                lineHeight: 1.7, overflowWrap: 'anywhere',
              }}><MathText text={opt} /></span>
            </div>
          )
        })}
      </div>
    )
  }

  if (type === 'multiple_select') {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: '0.375rem' }}>
        {(q.options || []).map((opt, index) => {
          const correct = (q.correct_options || []).includes(index)
          return (
            <div key={index} style={{
              display: 'flex', alignItems: 'center', gap: '0.5rem', padding: '0.3rem 0.5rem',
              background: correct ? 'rgba(52,211,153,0.1)' : 'var(--bg3)',
              border: `1px solid ${correct ? 'rgba(52,211,153,0.3)' : 'var(--border)'}`,
              borderRadius: 6, fontSize: '0.76rem',
            }}>
              <span style={{ color: correct ? 'var(--accent2)' : 'var(--text2)', flex: 1, minWidth: 0, lineHeight: 1.7, overflowWrap: 'anywhere' }}><MathText text={opt} /></span>
            </div>
          )
        })}
      </div>
    )
  }

  if (type === 'short_answer') {
    return (
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.3rem' }}>
        {(q.expected_answers || []).map((answer, index) => (
          <span key={index} style={{ padding: '0.2rem 0.6rem', background: 'var(--bg3)', border: '1px solid var(--border)', borderRadius: 999, fontSize: '0.74rem', lineHeight: 1.7 }}>
            <MathText text={answer} />
          </span>
        ))}
      </div>
    )
  }

  if (type === 'essay') {
    return <div style={{ fontSize: '0.76rem', color: 'var(--text3)', fontStyle: 'italic' }}>Free-text response — graded manually.</div>
  }

  if (type === 'matching') {
    const { left = [], right = [], correct_mapping = {} } = q.matching_data || {}
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem' }}>
        {left.map((item, index) => (
          <div key={index} style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', fontSize: '0.76rem', lineHeight: 1.7 }}>
            <span style={{ color: 'var(--text2)' }}><MathText text={item} /></span>
            <span style={{ color: 'var(--text3)' }}>→</span>
            <span style={{ color: 'var(--accent2)' }}>{right[correct_mapping[index]] != null ? <MathText text={right[correct_mapping[index]]} /> : '—'}</span>
          </div>
        ))}
      </div>
    )
  }

  return null
}

// ============================================================
// QUESTION CARD -- one numbered draft in the live review panel.
// Edit/Regenerate/Delete all just send a chat instruction referencing
// this question's number, keeping every mutation on the single
// generate_chat_turn() path (app/services/ai_chat.py) instead of a
// separate REST edit route.
// ============================================================

function QuestionCard({ q, number, busy, onQuickInstruction }) {
  const [editing, setEditing] = useState(false)
  const [editText, setEditText] = useState('')
  const isApproved = q.status === 'approved'

  const submitEdit = () => {
    if (!editText.trim()) { setEditing(false); return }
    onQuickInstruction(`For question ${number}: ${editText.trim()}`)
    setEditText('')
    setEditing(false)
  }

  return (
    <div className="card" style={{ padding: '0.875rem' }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.625rem', marginBottom: '0.625rem', flexWrap: 'wrap' }}>
        <span style={{
          width: 22, height: 22, borderRadius: 6, flexShrink: 0, background: 'var(--card2)',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: '0.72rem', fontWeight: 700, fontFamily: 'var(--font-head)', color: 'var(--text2)',
        }}>{number}</span>
        <div style={{ flex: 1, minWidth: 180 }}>
          <QuestionText text={q.text} className="question-list-body" />
        </div>
        <div style={{ display: 'flex', gap: '0.3rem', flexWrap: 'wrap', flexShrink: 0 }}>
          <span className="badge badge-gray">{questionTypeLabel(q.question_type)}</span>
          {q.difficulty && <DiffBadge level={q.difficulty} />}
          {q.points != null && <span className="badge badge-gray">{q.points} pt{q.points === 1 ? '' : 's'}</span>}
          {q.co_code && <span className="badge badge-gray">{q.co_code}</span>}
          {q.k_level && <span className="badge badge-gray">{q.k_level}</span>}
          {isApproved ? <span className="badge-blue">Approved</span> : <span className="badge badge-gray" style={{ color: 'var(--accent2)' }}>Draft</span>}
        </div>
      </div>

      <AnswerSummary q={q} />

      {!isApproved && (
        <div style={{ marginTop: '0.75rem' }}>
          {editing ? (
            <div style={{ display: 'flex', gap: '0.4rem' }}>
              <input
                className="input"
                style={{ flex: 1, fontSize: '0.8rem' }}
                placeholder="Describe the change, e.g. 'make it harder'"
                value={editText}
                autoFocus
                onChange={e => setEditText(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') submitEdit(); if (e.key === 'Escape') setEditing(false) }}
              />
              <button className="btn btn-primary btn-sm" onClick={submitEdit} disabled={busy}>Send</button>
              <button className="btn btn-ghost btn-sm" onClick={() => setEditing(false)}>Cancel</button>
            </div>
          ) : (
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '0.4rem', flexWrap: 'wrap' }}>
              <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => setEditing(true)}>✏️ Edit</button>
              <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onQuickInstruction(`Regenerate question ${number} with a different but equally valid version.`)}>🔄 Regenerate</button>
              <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => onQuickInstruction(`Delete question ${number}.`)}>🗑️ Delete</button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ============================================================
// CHAT MESSAGE BUBBLE
// ============================================================

function MessageBubble({ msg }) {
  const isUser = msg.role === 'user'
  return (
    <div style={{ display: 'flex', justifyContent: isUser ? 'flex-end' : 'flex-start', marginBottom: '0.75rem' }}>
      <div style={{
        maxWidth: '85%', padding: '0.625rem 0.875rem', borderRadius: 14,
        background: isUser ? 'var(--accent2)' : 'var(--bg3)',
        color: isUser ? '#0a0a0f' : 'var(--text)',
        border: isUser ? 'none' : '1px solid var(--border)',
        fontSize: '0.86rem', lineHeight: 1.45, whiteSpace: 'pre-wrap',
      }}>
        {msg.content}
        {msg.actions_summary?.length > 0 && (
          <div style={{ marginTop: '0.4rem', display: 'flex', flexWrap: 'wrap', gap: '0.3rem' }}>
            {msg.actions_summary.map((s, i) => (
              <span key={i} style={{
                fontSize: '0.68rem', padding: '0.15rem 0.5rem', borderRadius: 999,
                background: 'rgba(0,0,0,0.15)', opacity: 0.85,
              }}>{s}</span>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// ============================================================
// MAIN
// ============================================================

export default function AdminAiChat() {
  const { token } = useAuth()
  const toast = useToast()

  const [conversations, setConversations] = useState([])
  const [loadingList, setLoadingList] = useState(true)
  const [activeId, setActiveId] = useState(null)

  const [messages, setMessages] = useState([])
  const [questions, setQuestions] = useState([])
  const [loadingConv, setLoadingConv] = useState(false)

  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [approving, setApproving] = useState(false)

  const bottomRef = useRef(null)

  const loadConversations = useCallback(async () => {
    if (!token) return
    setLoadingList(true)
    try {
      const data = await api.aiChatConversations(token)
      setConversations(Array.isArray(data) ? data : [])
    } catch (error) {
      toast(error.message || 'Unable to load conversations', 'error')
    } finally {
      setLoadingList(false)
    }
  }, [token, toast])

  const loadConversation = useCallback(async (id) => {
    if (!token || !id) return
    setLoadingConv(true)
    try {
      const data = await api.aiChatConversation(token, id)
      setMessages(data.messages || [])
      setQuestions(data.questions || [])
    } catch (error) {
      toast(error.message || 'Unable to load conversation', 'error')
    } finally {
      setLoadingConv(false)
    }
  }, [token, toast])

  useEffect(() => { loadConversations() }, [loadConversations])
  useEffect(() => { if (activeId) loadConversation(activeId) }, [activeId, loadConversation])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages])

  const startNew = () => {
    setActiveId(null)
    setMessages([])
    setQuestions([])
    setInput('')
  }

  const sendMessage = async (textOverride) => {
    const text = (textOverride ?? input).trim()
    if (!text || sending) return
    setSending(true)
    setInput('')

    // Optimistic user bubble -- replaced by the server's own copy once
    // the turn finishes, same pattern as the streaming generator page.
    setMessages(current => [...current, { id: `pending-${Date.now()}`, role: 'user', content: text, actions_summary: [] }])

    try {
      if (!activeId) {
        const conv = await api.createAiChatConversation(token, text)
        setActiveId(conv.id)
        setMessages(conv.messages || [])
        setQuestions(conv.questions || [])
        await loadConversations()
      } else {
        const result = await api.aiChatSendMessage(token, activeId, text)
        setMessages(current => {
          const withoutPending = current.filter(m => !String(m.id).startsWith('pending-'))
          return [...withoutPending, result.user_message, result.assistant_message]
        })
        setQuestions(result.questions || [])
        await loadConversations()
      }
    } catch (error) {
      toast(error.message || 'Message failed', 'error')
      setMessages(current => current.filter(m => !String(m.id).startsWith('pending-')))
    } finally {
      setSending(false)
    }
  }

  // Re-fetches the full conversation after a quick-action instruction so
  // the correct real user+assistant messages (not just the assistant
  // reply payload) show up in the transcript.
  const sendQuickInstruction = async (text) => {
    await sendMessage(text)
    if (activeId) await loadConversation(activeId)
  }

  const approveAll = async () => {
    if (!activeId) return
    setApproving(true)
    try {
      const result = await api.approveAiChatBatch(token, activeId)
      toast(`Approved ${result.approved_count} question${result.approved_count === 1 ? '' : 's'}.`, 'success')
      await loadConversation(activeId)
    } catch (error) {
      toast(error.message || 'Unable to approve questions', 'error')
    } finally {
      setApproving(false)
    }
  }

  const deleteConversation = async (id) => {
    const confirmed = window.confirm('Delete this conversation? Its chat history will be permanently removed (any generated questions stay in the Question Bank workflow).')
    if (!confirmed) return
    try {
      await api.deleteAiChatConversation(token, id)
      if (id === activeId) startNew()
      await loadConversations()
    } catch (error) {
      toast(error.message || 'Unable to delete conversation', 'error')
    }
  }

  const draftCount = useMemo(() => questions.filter(q => q.status !== 'approved').length, [questions])

  return (
    <div className="page-wrap">
      <div style={{ marginBottom: '1.5rem', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '0.75rem', flexWrap: 'wrap' }}>
        <div>
          <h1 className="page-title" style={{ marginBottom: 0 }}>AI Question Generator — Chat</h1>
          <p className="page-sub" style={{ marginTop: '0.25rem' }}>
            Ask for questions in plain English, then keep refining them by chatting — "make question 3 harder",
            "delete question 7", "generate 5 more true/false" all just work.
          </p>
        </div>
        <TourButton steps={aiChatTutorialSteps} storageKey="cm_ai_chat_tour_seen_v1" />
      </div>

      <div className="ai-chat-grid">
        {/* ── CONVERSATION LIST ── */}
        <div className="card ai-chat-conversations" data-tutorial-id="ai-chat-conversations" style={{ padding: '0.75rem', display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
          <button className="btn btn-primary btn-sm" onClick={startNew}>+ New chat</button>
          {loadingList ? <Spinner sm /> : conversations.length === 0 ? (
            <div style={{ fontSize: '0.78rem', color: 'var(--text3)', padding: '0.5rem' }}>No conversations yet.</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.25rem', maxHeight: '65vh', overflowY: 'auto' }}>
              {conversations.map(c => (
                <div
                  key={c.id}
                  onClick={() => setActiveId(c.id)}
                  style={{
                    display: 'flex', alignItems: 'center', gap: '0.3rem', padding: '0.5rem 0.625rem', borderRadius: 8, cursor: 'pointer',
                    background: activeId === c.id ? 'var(--bg3)' : 'transparent',
                    border: activeId === c.id ? '1px solid var(--border)' : '1px solid transparent',
                  }}
                >
                  <span style={{ flex: 1, fontSize: '0.78rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--text2)' }}>
                    {c.title || 'New conversation'}
                  </span>
                  <button
                    className="btn btn-ghost btn-sm"
                    style={{ padding: '0.1rem 0.35rem' }}
                    onClick={(e) => { e.stopPropagation(); deleteConversation(c.id) }}
                  >✕</button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* ── CHAT PANEL ── */}
        <div className="card ai-chat-chat" data-tutorial-id="ai-chat-panel" style={{ padding: '1rem', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', paddingRight: '0.25rem' }}>
            {loadingConv ? <Loading /> : messages.length === 0 ? (
              <EmptyState icon="✨" title="Start a new batch" sub={'Try: "Generate 10 medium Python questions about decorators — 6 multiple choice and 4 true/false."'} />
            ) : (
              <>
                {messages.map(m => <MessageBubble key={m.id} msg={m} />)}
                {sending && (
                  <div style={{ display: 'flex', justifyContent: 'flex-start', marginBottom: '0.75rem' }}>
                    <div style={{ padding: '0.625rem 0.875rem', borderRadius: 14, background: 'var(--bg3)', border: '1px solid var(--border)' }}>
                      <Spinner sm />
                    </div>
                  </div>
                )}
              </>
            )}
            <div ref={bottomRef} />
          </div>

          <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem', borderTop: '1px solid var(--border)', paddingTop: '0.75rem' }}>
            <input
              className="input"
              style={{ flex: 1 }}
              placeholder="Ask for questions, or describe a change…"
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage() } }}
              disabled={sending}
            />
            <button className="btn btn-primary" onClick={() => sendMessage()} disabled={sending || !input.trim()}>
              {sending ? <Spinner sm /> : 'Send'}
            </button>
          </div>
        </div>

        {/* ── LIVE QUESTION REVIEW PANEL ── */}
        <div className="card ai-chat-questions" data-tutorial-id="ai-chat-questions" style={{ padding: '1rem', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '0.75rem' }}>
            <h3 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: '0.95rem' }}>Questions ({questions.length})</h3>
            <button className="btn btn-primary btn-sm" onClick={approveAll} disabled={approving || draftCount === 0}>
              {approving ? <Spinner sm /> : `Save All Questions (${draftCount})`}
            </button>
          </div>
          <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: '0.625rem' }}>
            {questions.length === 0 ? (
              <div style={{ fontSize: '0.8rem', color: 'var(--text3)', textAlign: 'center', marginTop: '2rem' }}>
                Questions will appear here as you generate them.
              </div>
            ) : (
              questions.map((q, i) => (
                <QuestionCard key={q.id} q={q} number={i + 1} busy={sending} onQuickInstruction={sendQuickInstruction} />
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
