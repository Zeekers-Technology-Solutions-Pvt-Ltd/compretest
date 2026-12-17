import type { Metadata, Viewport } from 'next'
import Script from 'next/script'
import 'katex/dist/katex.min.css'
import './globals.css'
import Providers from './providers'

// Fonts: Inter (body) and Plus Jakarta Sans (headings) are loaded at runtime
// from Google Fonts through <link> tags in <head>. This replaces next/font/google,
// whose build-time download of the font CSS failed inside the Docker build and
// broke every deploy. The CSS variables are defined in globals.css.

// Lets every page below use relative URLs in openGraph.url /
// alternates.canonical (as the /exams pages do) without repeating the
// full origin -- falls back to the same default used elsewhere
// (src/lib/examCatalog.js's appUrl) if the env var is ever missing at
// build time.
const SITE_URL = process.env.NEXT_PUBLIC_APP_URL || 'http://localhost:3000'

// Mobile-first viewport: fills notched screens edge-to-edge (the layouts pad
// with env(safe-area-inset-*)) and tints the browser chrome to match the theme.
// Pinch-zoom is intentionally left enabled for accessibility.
export const viewport: Viewport = {
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#f8fafc' },
    { media: '(prefers-color-scheme: dark)', color: '#020617' },
  ],
}

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: 'CompreTest · Online Assessment Platform',
    template: '%s · CompreTest',
  },
  description: 'Online assessment platform for exams, quizzes and free practice tests.',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`h-full `} suppressHydrationWarning>
      <head>
        {/* Applies the saved theme before first paint. Without this the page
            renders with the default (dark) variables and then flips once
            ThemeProvider's effect runs -- that mismatch is what made some
            sections show the wrong background/text colours. */}
        <Script
          id="theme-init"
          strategy="beforeInteractive"
          dangerouslySetInnerHTML={{
            __html: `(function(){try{var t=localStorage.getItem('theme')||'system';if(t==='system'){t=window.matchMedia('(prefers-color-scheme: light)').matches?'light':'midnight'}document.documentElement.setAttribute('data-theme',t)}catch(e){}})()`,
          }}
        />
        {/* Swapped dynamically by components/DocumentTitle.jsx when the
            signed-in user's organization has a custom logo -- mirrors the
            same #app-favicon <link> the old index.html shipped with. */}
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          rel="stylesheet"
          href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Plus+Jakarta+Sans:wght@500;600;700;800&display=swap"
        />
        <link rel="icon" id="app-favicon" type="image/png" href="/logo.png" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
      </head>
      <body className="min-h-full font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  )
}