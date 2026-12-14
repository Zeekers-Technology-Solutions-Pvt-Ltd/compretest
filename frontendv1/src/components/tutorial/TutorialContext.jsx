'use client'

import React, { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react'

/**
 * Drives the LibreOffice/Office-style "spotlight" onboarding tour(s). See
 * TutorialOverlay.jsx for the visuals and studentTutorialSteps.js /
 * adminTutorialSteps.js for the main sidebar-orientation tour content.
 *
 * Beyond that one app-wide tour (steps/autoStart/storageKey props below,
 * unchanged), this also drives any number of independent, page-scoped
 * "in-depth" tours (e.g. Course Management, Manage Quizzes) via
 * startTour()/maybeAutoStartTour() -- see usePageTutorial() at the bottom
 * of this file, which is what pages actually call. Only one tour (app-wide
 * or page) is ever open at a time.
 */

const DEFAULT_STORAGE_KEY = 'cm_student_tutorial_seen_v1'

// Role-specific sidebar items (Organization, Grading Queue, Users...) don't all
// exist for every account. Drop those steps up front so the counter is honest
// and the tour never flashes past a step that has nothing to show.
function presentSteps(all) {
  if (typeof document === 'undefined') return all
  const kept = all.filter(
    s => !s.skipIfMissing || document.querySelector(`[data-tutorial-id="${s.id}"]`),
  )
  return kept.length ? kept : all
}

const TutorialContext = createContext(null)

function readSeen(storageKey) {
  try {
    return localStorage.getItem(storageKey) === 'true'
  } catch {
    return false
  }
}

function writeSeen(storageKey) {
  try {
    localStorage.setItem(storageKey, 'true')
  } catch {
    /* ignore (e.g. private browsing) */
  }
}

/**
 * steps: [{ id, title, body, placement }]
 *  - id: must match a data-tutorial-id="..." on the target element
 *  - title/body: tooltip text
 *  - placement: "bottom" | "top" | "left" | "right" (default "bottom")
 *
 * autoStart: whether this session is eligible to auto-open the *main*
 * app-wide tour on mount (caller decides this, e.g. `!!user`).
 *
 * storageKey: localStorage key used to remember "already seen" for the
 * main app-wide tour -- pass a distinct key per audience (student vs
 * admin) so one tour's completion doesn't silently mark the other as
 * seen. Defaults to the student key for backwards compatibility.
 *
 * Page-scoped tours (started via startTour/maybeAutoStartTour) carry
 * their own storageKey passed in at call time and don't touch this one.
 */
export function TutorialProvider({ steps, autoStart, storageKey = DEFAULT_STORAGE_KEY, children }) {
  const [isOpen, setIsOpen] = useState(false)
  const isOpenRef = useRef(false)
  useEffect(() => { isOpenRef.current = isOpen }, [isOpen])
  const [stepIndex, setStepIndex] = useState(0)
  // Non-null while a page-scoped tour (Course Management, Manage Quizzes,
  // ...) is running, temporarily overriding the main app-wide tour's
  // steps/storageKey below. Cleared on close so startTutorial() (the
  // zero-arg "Show tutorial" button in Account.jsx) always replays the
  // main tour, never whatever page tour ran most recently.
  const [activeTour, setActiveTour] = useState(null) // { steps, storageKey } | null

  const [mainSteps, setMainSteps] = useState(null)
  const effectiveSteps = activeTour ? activeTour.steps : (mainSteps || steps)
  const effectiveStorageKey = activeTour ? activeTour.storageKey : storageKey

  useEffect(() => {
    if (!autoStart) return
    if (!readSeen(storageKey)) {
      // small delay lets the dashboard render first so target elements exist
      const t = setTimeout(() => {
        setActiveTour(null)
        setMainSteps(presentSteps(steps))
        setStepIndex(0)
        setIsOpen(true)
      }, 500)
      return () => clearTimeout(t)
    }
    // Intentionally only re-checks when autoStart/storageKey flip (e.g. once
    // auth resolves who the user is) -- not on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoStart, storageKey])

  const startTutorial = useCallback(() => {
    setActiveTour(null)
    setMainSteps(presentSteps(steps))
    setStepIndex(0)
    setIsOpen(true)
  }, [steps])

  // Explicitly (re)launches an arbitrary page-scoped tour -- e.g. a page's
  // "Take a tour" button. Always starts it, even if already seen.
  const startTour = useCallback((tourSteps, tourStorageKey) => {
    if (!tourSteps || tourSteps.length === 0) return
    setActiveTour({ steps: tourSteps, storageKey: tourStorageKey })
    setStepIndex(0)
    setIsOpen(true)
  }, [])

  // Same as startTour, but only takes effect if nothing is currently open
  // and this tour hasn't been seen yet -- used for a page's own
  // auto-start-on-first-visit, so it never interrupts the main app tour
  // or another tour already in progress. Reads/writes isOpen via a
  // functional update so it's safe to call from a setTimeout without a
  // stale closure over isOpen.
  const maybeAutoStartTour = useCallback((tourSteps, tourStorageKey) => {
    if (!tourSteps || tourSteps.length === 0) return
    // Read the live "is a tour open" flag from a ref instead of calling
    // setActiveTour/setStepIndex inside a setIsOpen updater: updaters must be
    // pure (React may run them twice), and doing side effects there could
    // restart/advance a tour unexpectedly.
    if (isOpenRef.current) return
    if (readSeen(tourStorageKey)) return
    setActiveTour({ steps: tourSteps, storageKey: tourStorageKey })
    setStepIndex(0)
    setIsOpen(true)
  }, [])

  const closeTutorial = useCallback((markSeen = true) => {
    setIsOpen(false)
    if (markSeen) writeSeen(effectiveStorageKey)
    setActiveTour(null)
    setMainSteps(null)
  }, [effectiveStorageKey])

  const next = useCallback(() => {
    if (stepIndex + 1 >= effectiveSteps.length) {
      closeTutorial(true)
      return
    }
    setStepIndex(i => i + 1)
  }, [stepIndex, effectiveSteps.length, closeTutorial])

  const back = useCallback(() => {
    setStepIndex(i => Math.max(0, i - 1))
  }, [])

  const skip = useCallback(() => closeTutorial(true), [closeTutorial])

  const value = {
    steps: effectiveSteps,
    isOpen,
    stepIndex,
    currentStep: effectiveSteps[stepIndex],
    isPageTour: !!activeTour,
    isFirst: stepIndex === 0,
    isLast: stepIndex === effectiveSteps.length - 1,
    startTutorial,
    startTour,
    maybeAutoStartTour,
    closeTutorial,
    next,
    back,
    skip,
  }

  return <TutorialContext.Provider value={value}>{children}</TutorialContext.Provider>
}

export function useTutorial() {
  const ctx = useContext(TutorialContext)
  if (!ctx) throw new Error('useTutorial must be used within a TutorialProvider')
  return ctx
}

/**
 * Hook for a page-scoped "in-depth" tour (Course Management, Manage
 * Quizzes, ...). Call it once in that page's component with that page's
 * step list and a unique storage key:
 *
 *   const startTour = usePageTutorial(courseManagementSteps, 'cm_course_mgmt_tour_seen_v1')
 *   ...
 *   <TourButton onClick={startTour} />  // or just use <TourButton steps={...} storageKey={...} />
 *
 * As a side effect it auto-starts the tour the first time this page is
 * visited (once nothing else is open -- see maybeAutoStartTour above), and
 * returns a `start()` function for a manual "Take a tour" button so it can
 * be replayed anytime after that. `steps` should be a stable (module-level)
 * array reference -- passing a fresh literal every render still works, it
 * just isn't necessary.
 */
export function usePageTutorial(steps, storageKey, { enabled = true, autoStartDelay = 700 } = {}) {
  const { maybeAutoStartTour, startTour } = useTutorial()

  useEffect(() => {
    if (!enabled) return
    // Delay is a little longer than the main app tour's (500ms) so that if
    // both are eligible at once (e.g. a brand-new admin's very first page
    // load happens to already be Course Management), the main orientation
    // tour wins the race and this one silently no-ops on the isOpen check
    // instead of the two stacking.
    const t = setTimeout(() => maybeAutoStartTour(steps, storageKey), autoStartDelay)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, storageKey])

  return useCallback(() => startTour(steps, storageKey), [startTour, steps, storageKey])
}
