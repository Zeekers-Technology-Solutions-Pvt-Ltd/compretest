'use client'

import Script from 'next/script'
import { useEffect, useRef, useState } from 'react'

// Renders Google's own "Sign in with Google" button via the Identity
// Services JS library and hands the resulting ID token up to the caller.
// Used identically on /login and /register -- both flows POST the same
// credential to POST /auth/google (self-register-or-login, see
// AuthContext.loginWithGoogle), so this component only knows about the
// token, not what the caller does with it. Purely the button -- callers
// place their own divider/copy around it so it can sit at the top or
// bottom of a form as needed.
export default function GoogleSignInButton({ onCredential, disabled }) {
  const clientId = process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID
  const wrapRef = useRef(null)
  const buttonRef = useRef(null)
  const [scriptLoaded, setScriptLoaded] = useState(false)
  // Google's renderButton takes a fixed pixel width (no %), so measure the
  // actual card width once mounted and re-render on resize -- otherwise
  // the button sits at a hardcoded 320px regardless of the card's real
  // width, looking undersized/off-center on wider screens.
  const [width, setWidth] = useState(320)

  useEffect(() => {
    if (!wrapRef.current) return
    const el = wrapRef.current
    const update = () => setWidth(Math.round(el.getBoundingClientRect().width))
    update()
    const observer = new ResizeObserver(update)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  // On a hard page load, Script's onLoad fires once the GSI script finishes
  // loading. But client-side navigation between /login and /register (via
  // next/link) unmounts and remounts this component without reloading the
  // page -- the <script> tag is already in the DOM and window.google is
  // already defined, so Next's afterInteractive Script won't fire onLoad
  // again. Without this check, scriptLoaded stays false and the button
  // never renders until a full refresh restarts the load lifecycle.
  useEffect(() => {
    if (typeof window !== 'undefined' && window.google?.accounts?.id) {
      setScriptLoaded(true)
    }
  }, [])

  useEffect(() => {
    if (!scriptLoaded || !clientId || !buttonRef.current || !width || typeof window === 'undefined' || !window.google) return

    window.google.accounts.id.initialize({
      client_id: clientId,
      callback: (response) => onCredential(response.credential),
    })

    buttonRef.current.innerHTML = ''
    window.google.accounts.id.renderButton(buttonRef.current, {
      type: 'standard',
      theme: 'outline',
      size: 'large',
      width,
      shape: 'pill',
      text: 'continue_with',
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scriptLoaded, clientId, width])

  if (!clientId) return null

  return (
    <div ref={wrapRef} className="w-full">
      <Script
        src="https://accounts.google.com/gsi/client"
        strategy="afterInteractive"
        onLoad={() => setScriptLoaded(true)}
      />
      <div
        ref={buttonRef}
        className="flex justify-center"
        style={{ opacity: disabled ? 0.5 : 1, pointerEvents: disabled ? 'none' : 'auto' }}
      />
    </div>
  )
}
