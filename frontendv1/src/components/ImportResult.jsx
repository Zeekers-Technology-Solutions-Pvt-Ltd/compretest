'use client'

/**
 * Result of a bulk import (users, questions...). One consistent, themed panel:
 *   success  all rows imported          -> green
 *   partial  some rows imported/skipped -> amber
 *   blocked  nothing imported           -> red
 */
export default function ImportResult({ title, subtitle, errors = [], successCount = 0, onDismiss, children }) {
  const state = errors.length === 0 ? 'success' : successCount > 0 ? 'partial' : 'blocked'
  const icons = {
    success: <path d="M20 6 9 17l-5-5" />,
    partial: <><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" /><path d="M12 9v4M12 17h.01" /></>,
    blocked: <><circle cx="12" cy="12" r="9" /><path d="m15 9-6 6M9 9l6 6" /></>,
  }

  return (
    <div className={`import-result import-${state} fade-up-1`} role="status">
      <div className="import-result-head">
        <span className="import-result-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">{icons[state]}</svg>
        </span>
        <div className="import-result-text">
          <div className="import-result-title">{title}</div>
          {subtitle && <div className="import-result-sub">{subtitle}</div>}
        </div>
        <button type="button" className="import-result-close" onClick={onDismiss} aria-label="Dismiss">
          <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12" /></svg>
        </button>
      </div>

      {errors.length > 0 && (
        <ul className="import-result-errors">
          {errors.slice(0, 50).map((err, i) => (
            <li key={i}><span className="import-row">Row {err.row}</span><span>{err.error}</span></li>
          ))}
          {errors.length > 50 && <li className="import-more">And {errors.length - 50} more rows with errors</li>}
        </ul>
      )}
      {children}
    </div>
  )
}
