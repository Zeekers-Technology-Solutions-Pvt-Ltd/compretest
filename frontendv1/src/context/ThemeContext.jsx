'use client'

import { createContext, useContext, useEffect, useMemo, useState } from 'react'

const ThemeContext = createContext(null)

// 'system' is a stored preference, not a real applied theme -- it resolves
// to 'light' or 'midnight' based on the OS/browser's prefers-color-scheme,
// and re-resolves live if that OS setting changes while the app is open.
const THEMES = ['midnight', 'light', 'system']

function systemPrefersLight() {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-color-scheme: light)').matches
}

function resolveTheme(theme) {
  return theme === 'system' ? (systemPrefersLight() ? 'light' : 'midnight') : theme
}

function applyTheme(theme) {
  const root = document.documentElement
  root.setAttribute('data-theme', resolveTheme(theme))
}

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(() => typeof window === 'undefined' ? 'system' : localStorage.getItem('theme') || 'system')

  useEffect(() => {
    const safeTheme = THEMES.includes(theme) ? theme : 'system'
    applyTheme(safeTheme)
    localStorage.setItem('theme', safeTheme)

    // While 'system' is selected, keep watching the OS preference and
    // re-apply live -- otherwise picking 'system' only takes a snapshot
    // at select-time and never updates again (the original bug).
    if (safeTheme !== 'system' || typeof window === 'undefined' || !window.matchMedia) return
    const mq = window.matchMedia('(prefers-color-scheme: light)')
    const onChange = () => applyTheme('system')
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [theme])

  const value = useMemo(() => ({
    theme,
    setTheme,
    themes: THEMES,
  }), [theme])

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export const useTheme = () => useContext(ThemeContext)
