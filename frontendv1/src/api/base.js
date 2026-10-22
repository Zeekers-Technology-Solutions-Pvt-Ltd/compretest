// Single source of truth for "where does the FastAPI backend live?".
//
// 1. NEXT_PUBLIC_API_URL set (production / explicit dev setup) -> use it as-is
//    (upgraded to https when the page itself is https, see below).
// 2. NEXT_PUBLIC_API_URL empty -> use the same-origin "/api" prefix. next.config.ts
//    rewrites /api/* to the backend (BACKEND_URL, default http://localhost:8000).
//
//    Why a prefix and not plain "/admin/stats": the Next app has its own pages
//    at /admin/*, /exams, /login ... that collide with FastAPI routes of the
//    same path. Calling "/admin/stats" on the Next origin returns Next's HTML
//    404 page (the "Unexpected token '<', <!DOCTYPE" JSON error) instead of
//    reaching the backend.

const API_PREFIX = '/api'

export function resolveApiBase() {
  let base = (process.env.NEXT_PUBLIC_API_URL || '').replace(/\/+$/, '')
  if (!base) return API_PREFIX

  // Mixed-content guard: https page + http:// API URL baked in at build time
  // would be blocked by the browser with no visible request.
  if (
    typeof window !== 'undefined' &&
    window.location.protocol === 'https:' &&
    base.startsWith('http://')
  ) {
    console.warn(
      `NEXT_PUBLIC_API_URL was set to "${base}" (http) but this page is served over https -- ` +
      `upgrading to https to avoid a mixed-content block. Rebuild the frontend with the correct NEXT_PUBLIC_API_URL.`
    )
    base = 'https://' + base.slice('http://'.length)
  }
  return base
}

// WebSockets can't go through Next's rewrite proxy, so they must connect to
// the backend directly:
//   - NEXT_PUBLIC_WS_URL / NEXT_PUBLIC_API_URL when set,
//   - ws://<hostname>:8000 on localhost dev,
//   - same-origin otherwise (a reverse proxy like nginx handles /ws and /live/ws).
export function resolveWsBase() {
  const explicit = process.env.NEXT_PUBLIC_WS_URL || process.env.NEXT_PUBLIC_API_URL || ''
  if (explicit) return explicit.replace(/^http/, 'ws').replace(/\/+$/, '')
  const { protocol, hostname, host } = window.location
  if (hostname === 'localhost' || hostname === '127.0.0.1') return `ws://${hostname}:8000`
  return `${protocol === 'https:' ? 'wss' : 'ws'}://${host}`
}
