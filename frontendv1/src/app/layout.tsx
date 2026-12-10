import type { Metadata, Viewport } from 'next'
import { Inter, Plus_Jakarta_Sans } from 'next/font/google'
import Script from 'next/script'
import 'katex/dist/katex.min.css'
import './globals.css'
import Providers from './providers'

// Inter: crisp, highly readable UI/body face (font-sans).
// Plus Jakarta Sans: sharper display face for headings (font-head).
// next/font self-hosts both at build time -- no CDN round trip, no layout
// shift. Exposed as CSS variables consumed by tailwind.config.js and
// --font-head in globals.css.
const inter = Inter({
  subsets: ['latin'],
  variable: '--font-inter',
  display: 'swap',
})

const jakarta = Plus_Jakarta_Sans({
  subsets: ['latin'],
  weight: ['500', '600', '700', '800'],
  variable: '--font-jakarta',
  display: 'swap',
})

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
    <html lang="en" className={`h-full ${inter.variable} ${jakarta.variable}`} suppressHydrationWarning>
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
        <link rel="icon" id="app-favicon" type="image/png" href="/logo.png" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
      </head>
      <body className="min-h-full font-sans">
        <Providers>{children}</Providers>
      </body>
    </html>
  )
}