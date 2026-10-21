'use client'

import { useEffect } from 'react'
import { usePathname } from 'next/navigation'
import { useAuth } from '../context/AuthContext'
import { getPageTitle } from '../utils/routeTitles'

const BRAND = 'CompreTest' // matches the wordmark in Sidebar.jsx/MobileHeader.jsx
// Must match the href baked into index.html's <link id="app-favicon"> (the
// public/logo.png file) so we know what to restore when a user has no
// organization_logo_url.
const DEFAULT_FAVICON = '/logo.png'

// Swaps the <link id="app-favicon"> href -- reuses the same tag index.html
// ships with instead of creating a second favicon link (which some
// browsers will render alongside the first instead of replacing it).
function setFavicon(href) {
  const link = document.getElementById('app-favicon')
  if (link && link.href !== href) link.href = href
}

// Org logos are often a dark/transparent-background PNG made for a light
// card -- dropped straight in as a favicon they either vanish against a
// dark browser tab bar or just look like a stray dark blob. This draws
// the logo onto a white rounded-square canvas (same shape as the default
// favicon) and uses that composited image instead, so any logo stays
// legible regardless of the browser's own theme.
function compositeFaviconOnWhite(logoUrl) {
  return new Promise((resolve, reject) => {
    const size = 64
    const img = new Image()
    img.crossOrigin = 'anonymous' // required to read the canvas back out; fails closed (falls back to the plain logo URL) if the host doesn't send CORS headers
    img.onload = () => {
      try {
        const canvas = document.createElement('canvas')
        canvas.width = size
        canvas.height = size
        const ctx = canvas.getContext('2d')

        // rounded white background
        const r = 14
        ctx.fillStyle = '#ffffff'
        ctx.beginPath()
        ctx.moveTo(r, 0)
        ctx.arcTo(size, 0, size, size, r)
        ctx.arcTo(size, size, 0, size, r)
        ctx.arcTo(0, size, 0, 0, r)
        ctx.arcTo(0, 0, size, 0, r)
        ctx.closePath()
        ctx.fill()

        // logo, inset and contained within the square
        const pad = 8
        const maxDim = size - pad * 2
        const scale = Math.min(maxDim / img.width, maxDim / img.height)
        const w = img.width * scale
        const h = img.height * scale
        ctx.drawImage(img, (size - w) / 2, (size - h) / 2, w, h)

        resolve(canvas.toDataURL('image/png'))
      } catch (e) {
        reject(e)
      }
    }
    img.onerror = reject
    img.src = logoUrl
  })
}

// Keeps the browser tab title AND favicon in sync with the current page
// and the signed-in user's organization, instead of the static
// "QuizMaster" title / no favicon that used to sit in index.html. Renders
// nothing -- it only has a side effect. Mounted once near the top of
// <App /> so it sees every route change and auth change.
export default function DocumentTitle() {
  const pathname = usePathname()
  const { user } = useAuth()

  useEffect(() => {
    const pageTitle = getPageTitle(pathname)
    const org = user?.organization_name
    // "Dashboard · Acme Academy" when we know the org, else
    // "Dashboard · CompreTest", else just "CompreTest" on unmatched routes.
    document.title = pageTitle
      ? `${pageTitle} · ${org || BRAND}`
      : (org ? `${org} · ${BRAND}` : BRAND)
  }, [pathname, user?.organization_name])

  useEffect(() => {
    const logoUrl = user?.organization_logo_url
    if (!logoUrl) {
      setFavicon(DEFAULT_FAVICON)
      return
    }
    let cancelled = false
    compositeFaviconOnWhite(logoUrl)
      .then(dataUrl => { if (!cancelled) setFavicon(dataUrl) })
      .catch(() => {
        // CORS-blocked or failed to load/composite -- fall back to the
        // raw logo URL rather than showing nothing.
        if (!cancelled) setFavicon(logoUrl)
      })
    return () => { cancelled = true }
  }, [user?.organization_logo_url])

  return null
}
