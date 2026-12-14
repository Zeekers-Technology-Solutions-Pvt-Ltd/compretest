'use client'

import { useState, useRef, useLayoutEffect, useEffect, useCallback } from 'react'
import { useTutorial } from './TutorialContext'
import './tutorial.css'

const PADDING = 8 // space between highlighted element and the ring
// Rough upper bound for how long a `scrollIntoView({ behavior: 'smooth' })`
// animation takes to settle. Only used to know when it's safe to take the
// *real* measurement -- see recompute() below.
const SCROLL_SETTLE_MS = 350
// How long to wait before giving up on a step whose target isn't in the
// DOM yet. Some steps (course detail, quiz row actions, ...) only render
// once real data exists (a course/quiz). A brand-new admin has none yet,
// so instead of falling back to a meaningless centered tooltip pointing
// at nothing, steps flagged `skipIfMissing` get auto-skipped -- but only
// after this grace period, in case the element simply hasn't mounted yet
// (e.g. data still loading) rather than truly not existing.
const NOT_FOUND_RETRY_MS = 250
// ...and how many times to retry (250ms x 12 = 3s) before concluding the
// target really isn't coming. Data-backed targets (rows, cards) need the API
// to answer first, which routinely takes longer than one 250ms tick.
const NOT_FOUND_MAX_RETRIES = 12

// Sidebar (desktop) and BottomNav/MobileHeader (mobile) both carry the
// same data-tutorial-id for a given step, but only one is visible at a
// time (Tailwind's md: breakpoint classes). Pick whichever one actually
// has layout size right now.
function findVisibleTarget(id) {
  const els = document.querySelectorAll(`[data-tutorial-id="${id}"]`)
  const viewportW = window.innerWidth || document.documentElement.clientWidth
  for (const candidate of els) {
    const r = candidate.getBoundingClientRect()
    // width/height > 0 alone isn't enough: an element can be pushed off-canvas
    // with a CSS transform (e.g. MobileHeader's closed admin drawer, which sits
    // at -translate-x-full) and still report a non-zero bounding box, since
    // transforms move an element's position but not its layout size. Without
    // also checking that the box actually intersects the viewport, a closed,
    // off-screen drawer copy of a nav link could be picked over the real,
    // currently-visible one -- pointing the tour's spotlight (and the
    // full-viewport click-blocking overlay) at nothing reachable.
    // Only the HORIZONTAL range is checked on purpose. A target further down
    // the page (a row below the fold, a table at the bottom...) is perfectly
    // valid -- recompute() scrolls it into view. Requiring it to already be
    // inside the viewport vertically made every below-the-fold target look
    // "missing", so skipIfMissing steps were auto-skipped one after another
    // and the tour ended on its own.
    if (r.width > 0 && r.height > 0 && r.right > 0 && r.left < viewportW) {
      return candidate
    }
  }
  return null
}

function rectFromElement(el) {
  const r = el.getBoundingClientRect()
  return {
    top: r.top - PADDING,
    left: r.left - PADDING,
    width: r.width + PADDING * 2,
    height: r.height + PADDING * 2,
  }
}

// Window-bounds alone aren't enough: an element can sit inside its own
// window bounds while still being scrolled out of a *nested* scroll
// container (e.g. Sidebar's internal `.sidebar-nav-scroll` list, which is
// shorter than the window). getBoundingClientRect() ignores that kind of
// clipping -- it reports the element's real screen position even when an
// ancestor's overflow is hiding it -- so a naive window-only check can
// call a clipped-out nav item "already visible" and skip the scroll
// entirely, leaving the ring drawn wherever that clipped position happens
// to land (e.g. right on top of the footer/theme-toggle below the list).
// Walking up and checking every clipping ancestor (auto/scroll/hidden
// overflow) fixes that.
function isFullyVisible(el) {
  const elRect = el.getBoundingClientRect()
  const viewportW = window.innerWidth || document.documentElement.clientWidth
  const viewportH = window.innerHeight || document.documentElement.clientHeight

  if (elRect.top < 0 || elRect.left < 0 || elRect.bottom > viewportH || elRect.right > viewportW) {
    return false
  }

  let node = el.parentElement
  while (node && node !== document.body && node !== document.documentElement) {
    const style = getComputedStyle(node)
    const clips = /(auto|scroll|hidden)/.test(style.overflowY) || /(auto|scroll|hidden)/.test(style.overflowX)
    if (clips) {
      const ancestorRect = node.getBoundingClientRect()
      if (
        elRect.top < ancestorRect.top ||
        elRect.left < ancestorRect.left ||
        elRect.bottom > ancestorRect.bottom ||
        elRect.right > ancestorRect.right
      ) {
        return false
      }
    }
    node = node.parentElement
  }

  return true
}

export default function TutorialOverlay() {
  const { isOpen, currentStep, stepIndex, steps, isFirst, isLast, isPageTour, next, back, skip } =
    useTutorial()
  const [rect, setRect] = useState(null)
  const tooltipRef = useRef(null)

  // Which step's measurement is currently "in flight", plus the pending
  // settle-timeout for it. Needed because a scrolled-to target isn't
  // measurable right away -- calling getBoundingClientRect() immediately
  // after scrollIntoView({ behavior: 'smooth' }) only captures the
  // PRE-scroll position, since the animation hasn't moved anything yet.
  // Re-measuring after a short delay fixes that -- but if the user then
  // clicks Next/Back again before that delay elapses, the old timeout
  // must not be allowed to overwrite the ring with a stale, wrong-step
  // rect once it finally fires. pendingIdRef + clearing the previous
  // timeout are what guarantee that.
  const pendingIdRef = useRef(null)
  const timeoutRef = useRef(null)
  // Latest next()/isLast for timers scheduled by recompute() -- they can fire
  // after a re-render and must not act on a stale step index.
  const nextRef = useRef(next)
  const isLastRef = useRef(isLast)
  const isPageTourRef = useRef(isPageTour)
  useEffect(() => {
    nextRef.current = next
    isLastRef.current = isLast
    isPageTourRef.current = isPageTour
  })

  const [missing, setMissing] = useState(false)

  const recompute = useCallback(() => {
    if (!currentStep) return
    const stepId = currentStep.id
    pendingIdRef.current = stepId
    if (timeoutRef.current) clearTimeout(timeoutRef.current)
    setMissing(false)

    const locate = () =>
      findVisibleTarget(stepId) ||
      (currentStep.fallbackId ? findVisibleTarget(currentStep.fallbackId) : null)

    // Measure now, then once more after entrance animations (fade-up etc.)
    // have settled, so the ring never sits on a stale, mid-animation box.
    const place = el => {
      if (pendingIdRef.current !== stepId) return
      if (!isFullyVisible(el)) el.scrollIntoView({ block: 'center', behavior: 'auto' })
      setRect(rectFromElement(el))
      timeoutRef.current = setTimeout(() => {
        if (pendingIdRef.current !== stepId) return
        const again = locate()
        if (again) setRect(rectFromElement(again))
      }, 380)
    }

    requestAnimationFrame(() => {
      if (pendingIdRef.current !== stepId) return
      const el = locate()
      if (el) {
        place(el)
        return
      }

      // Not on screen. Give a freshly-mounting target a very short grace
      // period, then NEVER leave the user waiting: either skip a role-specific
      // item that does not exist at all (main sidebar tour only), or show the
      // step as a centered card so every step is always readable.
      setRect(null)
      let attempts = 0
      const poll = () => {
        if (pendingIdRef.current !== stepId) return
        const retryEl = locate()
        if (retryEl) {
          place(retryEl)
          return
        }
        attempts += 1
        if (attempts < 3) {
          timeoutRef.current = setTimeout(poll, 150)
          return
        }
        const existsInDom = !!document.querySelector(`[data-tutorial-id="${stepId}"]`)
        const desktop = (window.innerWidth || 0) >= 768
        if (!isPageTourRef.current && currentStep.skipIfMissing && !existsInDom && desktop && !isLastRef.current) {
          nextRef.current()
          return
        }
        setMissing(true)
      }
      timeoutRef.current = setTimeout(poll, 120)
    })
  }, [currentStep])

  useLayoutEffect(() => {
    if (!isOpen) return
    recompute()
    window.addEventListener('resize', recompute)
    return () => {
      window.removeEventListener('resize', recompute)
      if (timeoutRef.current) clearTimeout(timeoutRef.current)
    }
  }, [isOpen, recompute])

  useEffect(() => {
    if (!isOpen) return
    const onKey = e => {
      if (e.key === 'Escape') skip()
      if (e.key === 'ArrowRight') next()
      if (e.key === 'ArrowLeft') back()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isOpen, next, back, skip])

  // Final safety net: whatever the placement math says, measure the real card
  // and nudge it back inside the viewport (tall targets, short screens).
  useLayoutEffect(() => {
    const el = tooltipRef.current
    if (!el) return
    el.style.marginTop = '0px'
    el.style.marginLeft = '0px'
    const b = el.getBoundingClientRect()
    const vw = window.innerWidth
    const vh = window.innerHeight
    const M = 12
    let dy = 0
    let dx = 0
    if (b.top < M) dy = M - b.top
    else if (b.bottom > vh - M) dy = vh - M - b.bottom
    if (b.left < M) dx = M - b.left
    else if (b.right > vw - M) dx = vw - M - b.right
    if (dy) el.style.marginTop = `${dy}px`
    if (dx) el.style.marginLeft = `${dx}px`
  }, [rect, stepIndex, isOpen])

  if (!isOpen || !currentStep) return null

  const hasTarget = !!rect

  const tooltipStyle = hasTarget
    ? computeTooltipPosition(rect, currentStep.placement)
    : { top: '50%', left: '50%', transform: 'translate(-50%, -50%)' }

  return (
    <div className="tutorial-root" role="dialog" aria-modal="true">
      <svg className="tutorial-dim" width="100%" height="100%">
        <defs>
          <mask id="tutorial-spotlight-mask">
            <rect x="0" y="0" width="100%" height="100%" fill="white" />
            {hasTarget && (
              <rect x={rect.left} y={rect.top} width={rect.width} height={rect.height} rx="12" fill="black" />
            )}
          </mask>
        </defs>
        <rect x="0" y="0" width="100%" height="100%" fill="rgba(2, 4, 10, 0.72)" mask="url(#tutorial-spotlight-mask)" />
        {hasTarget && (
          <rect
            x={rect.left}
            y={rect.top}
            width={rect.width}
            height={rect.height}
            rx="12"
            fill="none"
            stroke="var(--accent)"
            strokeWidth="2.5"
            className="tutorial-ring"
          />
        )}
      </svg>

      <div ref={tooltipRef} className="tutorial-tooltip glass-panel" style={tooltipStyle}>
        <div className="tutorial-tooltip-header">
          <span className="tutorial-step-count">{stepIndex + 1} / {steps.length}</span>
          <button className="tutorial-close" onClick={skip} aria-label="Close tutorial">×</button>
        </div>
        <h3 className="tutorial-title">{currentStep.title}</h3>
        <p className="tutorial-body">{currentStep.body}</p>
        {missing && currentStep.missingHint && (
          <p className="tutorial-hint">{currentStep.missingHint}</p>
        )}

        <div className="tutorial-progress">
          {steps.map((_, i) => (
            <span key={i} className={`tutorial-dot ${i === stepIndex ? 'active' : ''}`} />
          ))}
        </div>

        <div className="tutorial-actions">
          <button className="tutorial-btn tutorial-btn-ghost" onClick={skip}>Skip</button>
          <div className="tutorial-actions-right">
            {!isFirst && (
              <button className="tutorial-btn tutorial-btn-secondary" onClick={back}>Back</button>
            )}
            <button className="tutorial-btn tutorial-btn-primary" onClick={next}>
              {isLast ? 'Finish' : 'Next'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}

// Rough card size used only for viewport-clamping math -- the real card
// can be shorter/narrower, clamping just needs to keep it from running
// off-screen, not be pixel-exact.
const TOOLTIP_WIDTH = 320
const TOOLTIP_HEIGHT = 260
const EDGE_MARGIN = 12

function computeTooltipPosition(rect, placement = 'bottom') {
  const gap = 16
  const vw = window.innerWidth
  const vh = window.innerHeight

  // Clamp a horizontally-centered tooltip's x so it never runs off either
  // side (used by top/bottom placements).
  const clampCenteredX = x =>
    Math.min(Math.max(x, TOOLTIP_WIDTH / 2 + EDGE_MARGIN), vw - TOOLTIP_WIDTH / 2 - EDGE_MARGIN)
  // Clamp a vertically-centered tooltip's y so it never runs off the top
  // or bottom (used by left/right placements) -- this is the fix for the
  // profile step's tooltip getting cut off under the screen, since that
  // target sits near the bottom of the sidebar.
  const clampCenteredY = y =>
    Math.min(Math.max(y, TOOLTIP_HEIGHT / 2 + EDGE_MARGIN), vh - TOOLTIP_HEIGHT / 2 - EDGE_MARGIN)

  switch (placement) {
    case 'top': {
      let top = rect.top - gap
      let transform = 'translate(-50%, -100%)'
      // flip below if there's no room above
      if (top - TOOLTIP_HEIGHT < EDGE_MARGIN) {
        top = rect.top + rect.height + gap
        transform = 'translate(-50%, 0)'
        // The flip alone doesn't guarantee room below either -- a tall
        // target (e.g. a full results table) can leave rect.top already
        // near the bottom of the viewport, so the flipped position still
        // pushed the card (and its Skip/Back/Next row) past the bottom
        // edge with nothing to scroll it back into view. Clamp it back
        // on-screen the same way the left/right placements already do via
        // clampCenteredY below.
        if (top + TOOLTIP_HEIGHT > vh - EDGE_MARGIN) {
          top = Math.max(EDGE_MARGIN, vh - EDGE_MARGIN - TOOLTIP_HEIGHT)
        }
      }
      return { top, left: clampCenteredX(rect.left + rect.width / 2), transform }
    }
    case 'left': {
      let left = rect.left - gap
      let transform = 'translate(-100%, -50%)'
      // flip to the right if there's no room on the left
      if (left - TOOLTIP_WIDTH < 0) {
        left = rect.left + rect.width + gap
        transform = 'translate(0, -50%)'
      }
      return { top: clampCenteredY(rect.top + rect.height / 2), left, transform }
    }
    case 'right': {
      let left = rect.left + rect.width + gap
      let transform = 'translate(0, -50%)'
      // flip to the left if there's no room on the right
      if (left + TOOLTIP_WIDTH > vw) {
        left = rect.left - gap
        transform = 'translate(-100%, -50%)'
      }
      return { top: clampCenteredY(rect.top + rect.height / 2), left, transform }
    }
    case 'bottom':
    default: {
      let top = rect.top + rect.height + gap
      let transform = 'translate(-50%, 0)'
      // if the tooltip would run off the bottom of the screen (e.g. mobile
      // bottom nav), flip it above the target instead
      if (top + TOOLTIP_HEIGHT > vh - EDGE_MARGIN) {
        top = rect.top - gap
        transform = 'translate(-50%, -100%)'
        // Same as the 'top' case above: the flip-to-above position can
        // itself run off the top edge when the target sits near the very
        // top of the viewport, silently pushing the action row out of
        // view instead of just the tooltip's origin point. Clamp back on
        // screen rather than trusting the flip alone.
        if (top - TOOLTIP_HEIGHT < EDGE_MARGIN) {
          top = EDGE_MARGIN + TOOLTIP_HEIGHT
        }
      }
      return { top, left: clampCenteredX(rect.left + rect.width / 2), transform }
    }
  }
}
