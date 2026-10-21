'use client'

import { useState } from 'react'

// Segmented pill tabs (Full Tests / Subject Tests / Previous Years / ...).
// `panels` holds every tab's already-server-rendered content keyed by
// tab.key -- ALL panels are present in the DOM at all times (see the
// `hidden` toggle below), only the active one is visually shown. That
// keeps every quiz card/link crawlable in the page source regardless of
// which tab a visitor (or a bot) lands on, while still giving a normal
// tabbed UX for humans. Defaults to the first tab so server and client
// render the same thing on first paint -- no hydration mismatch.
export default function TestTabs({ tabs, panels }) {
  const [active, setActive] = useState(tabs[0]?.key)

  return (
    <div>
      <div className="segmented mb-6" role="tablist">
        {tabs.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={active === t.key}
            onClick={() => setActive(t.key)}
            className={active === t.key ? 'is-active' : ''}
          >
            {t.label}
            {typeof t.count === 'number' && <span className="count">{t.count}</span>}
          </button>
        ))}
      </div>
      {tabs.map((t) => (
        <div key={t.key} role="tabpanel" className={active === t.key ? '' : 'hidden'}>
          {panels[t.key]}
        </div>
      ))}
    </div>
  )
}
