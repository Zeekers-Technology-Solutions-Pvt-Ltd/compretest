'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import EmojiIcon from '@/components/EmojiIcon'

export function CopyButton({ value, label = 'Copy', className = '', variant = 'ghost' }) {
  const [copied, setCopied] = useState(false)

  const doCopy = async (e) => {
    e.stopPropagation()
    try {
      await navigator.clipboard.writeText(value)
    } catch {
      // Fallback for non-secure contexts / older browsers
      const ta = document.createElement('textarea')
      ta.value = value
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      try { document.execCommand('copy') } catch {}
      document.body.removeChild(ta)
    }
    setCopied(true)
    setTimeout(() => setCopied(false), 1600)
  }

  const base = variant === 'ghost'
    ? 'btn btn-ghost btn-sm'
    : 'inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium bg-white/[0.05] border border-white/10 text-white/70 hover:bg-white/[0.09] hover:text-white transition-all duration-200'

  return (
    <button
      type="button"
      onClick={doCopy}
      className={`${base} relative overflow-hidden ${copied ? '!border-accent-400/50 !text-accent-300' : ''} ${className}`}
    >
      <span className="relative inline-flex items-center justify-center w-3.5 h-3.5">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          className={`absolute inset-0 w-3.5 h-3.5 transition-all duration-300 ease-out ${copied ? 'opacity-0 scale-50 rotate-12' : 'opacity-100 scale-100 rotate-0'}`}
        >
          <rect x="9" y="9" width="11" height="11" rx="2" stroke="currentColor" strokeWidth="1.8" />
          <path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
        <svg
          viewBox="0 0 24 24"
          fill="none"
          className={`absolute inset-0 w-3.5 h-3.5 text-accent-300 transition-all duration-300 ease-out ${copied ? 'opacity-100 scale-100 rotate-0' : 'opacity-0 scale-50 -rotate-12'}`}
        >
          <path d="M4 12.5l5 5L20 6.5" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </span>
      <span className="transition-all duration-200">{copied ? 'Copied!' : label}</span>
    </button>
  )
}

export function Select({
  label, value, options, onChange, className = '', placeholder = 'Select…',
  disabled = false, buttonClassName = '', menuClassName = '',
}) {
  const [open, setOpen] = useState(false)
  const [menuRect, setMenuRect] = useState(null)
  const ref = useRef(null)
  const menuRef = useRef(null)
  // "Scroll for more" hint: long lists (e.g. the chapter picker) scroll
  // inside a 16rem menu, and people assumed the few visible options were
  // all there was. Show a fade + hint while options remain below.
  const [moreBelow, setMoreBelow] = useState(false)
  const checkMore = () => {
    const el = menuRef.current
    if (!el) return
    setMoreBelow(el.scrollHeight - el.scrollTop - el.clientHeight > 6)
  }
  useEffect(() => {
    if (open && menuRect) checkMore()
    else setMoreBelow(false)
  }, [open, menuRect, options.length]) // eslint-disable-line react-hooks/exhaustive-deps
  const selected = useMemo(
    () => options.find(opt => String(opt.value) === String(value)),
    [options, value]
  )

  // The menu is portaled to document.body (see below) instead of being an
  // absolutely-positioned child of `ref`, so it can't get clipped by a
  // parent with overflow:hidden/auto — e.g. Modal's `overflow-y-auto` panel
  // (see Modal below) was cutting the dropdown off regardless of z-index
  // whenever a Select was used inside one. Position is computed from the
  // trigger's actual screen coordinates and kept in sync while open.
  //
  // It also flips upward when there isn't enough room below the trigger
  // (e.g. a Select near the bottom of a modal or a short viewport) --
  // without this the menu just ran off the bottom of the screen with no
  // way to reach the lower options.
  const MENU_MAX_HEIGHT = 256 // matches .custom-select-menu's max-height: 16rem
  const updateMenuRect = () => {
    if (!ref.current) return
    const rect = ref.current.getBoundingClientRect()
    const spaceBelow = window.innerHeight - rect.bottom
    const spaceAbove = rect.top
    const openUpward = spaceBelow < MENU_MAX_HEIGHT + 8 && spaceAbove > spaceBelow
    setMenuRect(
      openUpward
        ? { bottom: window.innerHeight - rect.top + 8, left: rect.left, width: rect.width }
        : { top: rect.bottom + 8, left: rect.left, width: rect.width }
    )
  }

  useEffect(() => {
    const onDocClick = (e) => {
      // The menu is portaled to document.body (see below), so it's NOT a
      // DOM descendant of `ref` even though it's logically part of this
      // dropdown — without also checking menuRef here, a mousedown on any
      // option registers as "outside" and closes the menu before the
      // option's own onClick ever fires, silently breaking selection.
      if (
        ref.current && !ref.current.contains(e.target) &&
        menuRef.current && !menuRef.current.contains(e.target)
      ) {
        setOpen(false)
      }
    }
    const onEsc = (e) => {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onDocClick)
    document.addEventListener('keydown', onEsc)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      document.removeEventListener('keydown', onEsc)
    }
  }, [])

  useEffect(() => {
    if (!open) return
    updateMenuRect()
    // Keep the portaled menu anchored if the trigger moves — e.g. the
    // modal/page scrolling underneath it, or a window resize.
    window.addEventListener('scroll', updateMenuRect, true)
    window.addEventListener('resize', updateMenuRect)
    return () => {
      window.removeEventListener('scroll', updateMenuRect, true)
      window.removeEventListener('resize', updateMenuRect)
    }
  }, [open])

  return (
    <div ref={ref} className={`custom-select relative ${className}`}>
      {label && <label className="input-label">{label}</label>}
      <button
        type="button"
        className={`input custom-select-trigger flex items-center justify-between gap-3 text-left ${buttonClassName}`}
        onClick={() => !disabled && setOpen(v => !v)}
        aria-expanded={open}
        aria-haspopup="listbox"
        disabled={disabled}
      >
        <span className={selected ? '' : 'text-slate-400'}>
          {selected?.label ?? placeholder}
        </span>
        <svg viewBox="0 0 20 20" aria-hidden="true" className={`h-4 w-4 shrink-0 transition-transform duration-200 ${open ? 'rotate-180' : ''}`} fill="none">
          <path d="m5 7.5 5 5 5-5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {open && menuRect && createPortal(
        <div
          ref={menuRef}
          role="listbox"
          className={`custom-select-menu fixed z-[300] overflow-y-auto rounded-2xl ${menuClassName}`}
          style={{ top: menuRect.top, bottom: menuRect.bottom, left: menuRect.left, width: menuRect.width }}
          onScroll={checkMore}
        >
          {options.map(opt => {
            const active = String(opt.value) === String(value)
            return (
              <button
                key={String(opt.value)}
                type="button"
                role="option"
                aria-selected={active}
                className={`custom-select-option block w-full ${active ? 'is-selected' : ''}`}
                onClick={() => {
                  onChange(opt.value)
                  setOpen(false)
                }}
              >
                {opt.label}
              </button>
            )
          })}
          {moreBelow && (
            <div className="custom-select-more" aria-hidden="true">
              <span><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg></span>
            </div>
          )}
        </div>,
        document.body
      )}
    </div>
  )
}

export function DiffBadge({ level }) {
  const cls = {
    easy: 'badge-easy', medium: 'badge-medium', hard: 'badge-hard',
    basic: 'badge-easy', intermediate: 'badge-medium', advanced: 'badge-hard',
  }[level] || 'badge-gray'
  return <span className={cls}>{level}</span>
}

// Small badge showing a quiz's effective proctoring mode (see
// app/services/proctoring_config.py -- quiz.proctoring.mode is always
// present and resolved server-side, so this never needs its own
// easy/strict logic). 'manual' means the admin hand-picked individual
// settings instead of using a preset -- shown as "Custom" since neither
// "Easy" nor "Strict" would accurately describe it.
export function ProctoringBadge({ mode }) {
  if (!mode) return null
  const config = {
    easy: { cls: 'badge-blue', label: 'Easy' },
    strict: { cls: 'badge-hard', label: 'Strict' },
    manual: { cls: 'badge-gray', label: 'Custom' },
  }[mode]
  if (!config) return null
  return <span className={config.cls}>{config.label}</span>
}

export function SubjectTag({ subject }) {
  if (!subject) return null
  return <span className="tag">{subject}</span>
}

export function Spinner({ sm }) {
  return <div className={`spinner ${sm ? 'spinner-sm' : ''}`} />
}

export function Loading() {
  return (
    <div className="flex items-center justify-center h-[40vh]">
      <div className="spinner" />
    </div>
  )
}

export function EmptyState({ icon = '📭', title, sub, action }) {
  return (
    <div className="glass-panel flex flex-col items-center justify-center text-center py-16 px-6 fade-up">
      <div className="text-4xl mb-4 opacity-80"><EmojiIcon value={icon} size="1.5em" /></div>
      <h3 className="font-head font-bold text-lg heading-text">{title}</h3>
      {sub && <p className="text-sm meta-text mt-2 mb-6 max-w-xs">{sub}</p>}
      {action}
    </div>
  )
}

export function Modal({ title, onClose, children, size = 'default' }) {
  const width = size === 'wide' ? 'sm:max-w-4xl' : size === 'large' ? 'sm:max-w-2xl' : 'sm:max-w-lg'

  // Escape-to-close (matches the Select dropdown's own Escape handler) and
  // a background scroll lock -- without this, touch/wheel scrolling on the
  // page behind the modal keeps working, which on mobile especially makes
  // it look like the modal itself is glitching as the backdrop shifts
  // under it.
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.body.style.overflow = previousOverflow
    }
  }, [onClose])

  // Renders as the shared bottom-sheet on phones (full-width, slides up
  // from the bottom, drag handle, safe-area-aware) and as a centred glass
  // dialog from sm: up -- see .sheet-* in globals.css. Previously this was
  // a bespoke centered-dialog-at-every-size layout that never used those
  // sheet classes at all, so every Modal in the app (including this
  // paper editor's question editor / add-question dialogs) ignored the
  // mobile treatment the rest of the CSS was built for.
  return (
    <div
      className="sheet-overlay"
      onClick={e => e.target === e.currentTarget && onClose()}
    >
      <div className={`sheet-panel glass-panel ${width} shadow-glass-lg`}>
        <div className="sheet-handle" />
        <div className="sheet-head">
          <h2 className="font-head font-bold text-xl text-white/90">{title}</h2>
          <button className="btn btn-ghost btn-icon" onClick={onClose}>✕</button>
        </div>
        <div className="sheet-body">
          {children}
        </div>
      </div>
    </div>
  )
}

export function ScheduleInfo({ start, end }) {
  const fmt = d => d ? new Date(d).toLocaleString() : '—'
  return (
    <div className="flex gap-4 flex-wrap text-xs text-white/40">
      <span>Start: <b className="text-white/60 font-medium">{fmt(start)}</b></span>
      <span>⏰ End: <b className="text-white/60 font-medium">{fmt(end)}</b></span>
    </div>
  )
}

export function QuizCard({ quiz, onClick, actions }) {
  const now = new Date()
  const start = quiz.scheduled_start ? new Date(quiz.scheduled_start) : null
  const end = quiz.scheduled_end ? new Date(quiz.scheduled_end) : null
  const isLive = (!start || now >= start) && (!end || now <= end)
  const isUpcoming = start && now < start
  const isEnded = end && now > end

  return (
    <div
      onClick={onClick}
      className="surface glass-hover fade-up cursor-pointer flex flex-col gap-3 p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-1.5 flex-wrap">
          <DiffBadge level={quiz.difficulty} />
          <ProctoringBadge mode={quiz.proctoring?.mode} />
        </div>
        {isLive && !isEnded && (
          <span className="flex items-center gap-1.5 text-[0.7rem] font-medium text-accent-300 shrink-0">
            <span className="live-dot" /> LIVE
          </span>
        )}
        {isUpcoming && <span className="badge-blue shrink-0">UPCOMING</span>}
        {isEnded && <span className="badge-gray shrink-0">ENDED</span>}
      </div>

      <div>
        <div className="font-head font-bold text-[1.05rem] heading-text mb-1">{quiz.title}</div>
        <div className="text-sm meta-text line-clamp-2">{quiz.description}</div>
      </div>

      <div className="flex gap-1.5 flex-wrap">
        <SubjectTag subject={quiz.subject} />
        <SubjectTag subject={quiz.topic} />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 mt-auto pt-3 border-t" style={{ borderColor: 'var(--border)' }}>
        <span className="text-xs meta-text shrink-0">{quiz.question_count} questions</span>
        {actions}
      </div>
    </div>
  )
}
