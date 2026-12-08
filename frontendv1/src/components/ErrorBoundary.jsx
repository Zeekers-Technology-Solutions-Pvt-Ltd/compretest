'use client'

import { Component } from 'react'
import EmojiIcon from '@/components/EmojiIcon'

// Generic React error boundary. Class component because getDerivedStateFromError
// / componentDidCatch have no hook equivalent -- this is the one place in the
// app that's *required* to be a class.
//
// Two uses:
//   1. Wrapping a whole route's content (see App.jsx's AppShell) -- a
//      last-resort catch so an unexpected render error shows a recoverable
//      "Something went wrong" screen instead of a blank/black page with
//      nothing but a console stack trace.
//   2. Wrapping one item inside a list (see Result.jsx's question map) --
//      `resetKey` lets the boundary re-arm per item (pass something unique
//      to the item, e.g. the question id) so one bad question's error
//      doesn't take out every other question on the page, and so
//      navigating to a *different* result doesn't stay stuck on the old
//      error state.
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    // eslint-disable-next-line no-console
    console.error('[ErrorBoundary]', error, info?.componentStack)
  }

  componentDidUpdate(prevProps) {
    if (this.state.error && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ error: null })
    }
  }

  render() {
    if (this.state.error) {
      if (this.props.fallback) return this.props.fallback
      return (
        <div className="glass-panel p-6 text-center">
          <div className="text-2xl mb-2"><EmojiIcon value="⚠️" /></div>
          <div className="font-head font-bold mb-1">Something went wrong displaying this</div>
          <div className="text-white/40 text-sm">
            The rest of the page should still work — try refreshing if this keeps happening.
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
