'use client'

import { useEffect, useRef, useState } from 'react'

// Promise-based replacements for window.confirm / window.prompt that render
// inside the page with the app's own look. Call appConfirm(...) / appPrompt(...)
// from any async handler; <DialogHost /> (mounted once in providers) shows them.
let enqueue = null

function describe(message) {
  const text = String(message || '')
  const danger = /delete|discard|remove|reject|clear|permanently|replace|lose|leave/i.test(text)
  let confirmText = 'Confirm'
  if (/delete/i.test(text)) confirmText = 'Delete'
  else if (/discard/i.test(text)) confirmText = 'Discard'
  else if (/reject/i.test(text)) confirmText = 'Reject'
  else if (/clear/i.test(text)) confirmText = 'Clear'
  else if (/leave/i.test(text)) confirmText = 'Leave'
  else if (/submit/i.test(text)) confirmText = 'Submit'
  else if (/deactivat|suspend/i.test(text)) confirmText = 'Continue'
  else if (/continue/i.test(text)) confirmText = 'Continue'
  const title = danger ? 'Are you sure?' : 'Please confirm'
  return { title, confirmText, danger }
}

export function appConfirm(message, options = {}) {
  return new Promise(resolve => {
    if (!enqueue) { resolve(typeof window !== 'undefined' ? window.confirm(message) : false); return }
    enqueue({ kind: 'confirm', message, ...describe(message), ...options, resolve })
  })
}

export function appPrompt(message, defaultValue = '') {
  return new Promise(resolve => {
    if (!enqueue) { resolve(typeof window !== 'undefined' ? window.prompt(message, defaultValue) : null); return }
    enqueue({ kind: 'prompt', message, defaultValue, title: message, confirmText: 'Save', danger: false, resolve })
  })
}

export function DialogHost() {
  const [queue, setQueue] = useState([])
  const [text, setText] = useState('')
  const inputRef = useRef(null)
  const current = queue[0]

  useEffect(() => {
    enqueue = item => setQueue(q => [...q, item])
    return () => { enqueue = null }
  }, [])

  useEffect(() => {
    if (!current) return
    setText(current.defaultValue || '')
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const id = setTimeout(() => inputRef.current?.focus(), 30)
    return () => { document.body.style.overflow = prev; clearTimeout(id) }
  }, [current])

  const close = value => {
    current?.resolve(value)
    setQueue(q => q.slice(1))
  }

  useEffect(() => {
    if (!current) return
    const onKey = e => {
      if (e.key === 'Escape') close(current.kind === 'prompt' ? null : false)
      if (e.key === 'Enter' && current.kind === 'confirm') close(true)
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [current])

  if (!current) return null
  const isPrompt = current.kind === 'prompt'

  return (
    <div className="dialog-overlay" onClick={e => e.target === e.currentTarget && close(isPrompt ? null : false)}>
      <div className="dialog-card" role="alertdialog" aria-modal="true" aria-label={current.title}>
        <div className={`dialog-icon ${current.danger ? 'is-danger' : ''}`} aria-hidden="true">
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
            {isPrompt ? <path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />
              : current.danger ? <><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" /><path d="M12 9v4M12 17h.01" /></>
              : <><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 7.5h.01" /></>}
          </svg>
        </div>
        <h3 className="dialog-title">{isPrompt ? current.message : current.title}</h3>
        {!isPrompt && <p className="dialog-message">{current.message}</p>}
        {isPrompt && (
          <input
            ref={inputRef}
            className="input"
            value={text}
            onChange={e => setText(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') close(text) }}
          />
        )}
        <div className="dialog-actions">
          <button type="button" className="btn btn-ghost" onClick={() => close(isPrompt ? null : false)}>Cancel</button>
          <button
            type="button"
            className={`btn ${current.danger ? 'btn-danger-solid' : 'btn-primary'}`}
            onClick={() => close(isPrompt ? text : true)}
          >
            {current.confirmText}
          </button>
        </div>
      </div>
    </div>
  )
}
