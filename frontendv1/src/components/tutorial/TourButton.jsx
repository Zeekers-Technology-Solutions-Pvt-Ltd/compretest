'use client'

import { usePageTutorial } from './TutorialContext'
import EmojiIcon from '@/components/EmojiIcon'

/**
 * Drop-in "Take a tour" button for a page's own in-depth tour (Course
 * Management, Manage Quizzes, ...). Wires both halves of a page tour with
 * one component:
 *  - calling usePageTutorial() auto-starts the tour the first time this
 *    page is visited (once, per storageKey -- see TutorialContext.jsx)
 *  - the rendered button replays it manually anytime after that
 *
 * steps must be a stable (module-level) step-list array; storageKey must
 * be unique to this tour so it doesn't collide with any other tour's
 * "already seen" flag.
 */
export default function TourButton({ steps, storageKey, label = 'Take a tour', className = '' }) {
  const start = usePageTutorial(steps, storageKey)
  return (
    <button
      type="button"
      className={`btn btn-ghost btn-sm gap-1.5 ${className}`}
      onClick={start}
      title="Walk through this page"
    >
      <span aria-hidden="true"><EmojiIcon value="🎓" /></span>
      <span>{label}</span>
    </button>
  )
}
