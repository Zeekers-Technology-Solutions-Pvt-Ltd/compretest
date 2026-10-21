// Subject list management — client-side only, no backend involved.
//
// BASE_SUBJECTS is the original hardcoded list. Anything an admin adds on
// top of that via the "+ Add subject" control in the quiz form is stored
// in localStorage and merged in everywhere the subject list is used, so it
// persists across reloads/sessions on this browser without any API change.
//
// Note: since this is localStorage (not a backend table), custom subjects
// are per-browser — they won't show up for the same admin on a different
// device/browser until synced some other way. If that's ever needed, this
// is the single place to swap in a real API call.

const STORAGE_KEY = 'cm_custom_subjects'

export const BASE_SUBJECTS = ['Python', 'JAVA', 'C', 'C++', 'AI/ML', 'Genral', 'Programing']

function readCustom() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    const arr = raw ? JSON.parse(raw) : []
    return Array.isArray(arr) ? arr : []
  } catch {
    return []
  }
}

function writeCustom(list) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list))
  } catch {
    // localStorage unavailable (private mode, quota, etc) — fail silently,
    // the subject still works for this session via in-memory state.
  }
}

// Returns the full subject list: base + any custom ones, deduped, with the
// base list's original order preserved first and custom ones appended.
export function getSubjects() {
  const custom = readCustom()
  const merged = [...BASE_SUBJECTS]
  custom.forEach(s => {
    if (!merged.some(m => m.toLowerCase() === s.toLowerCase())) merged.push(s)
  })
  return merged
}

// Adds a new subject (trimmed) if it isn't already present (case-insensitive).
// Returns the updated full subject list.
export function addSubject(name) {
  const trimmed = (name || '').trim()
  if (!trimmed) return getSubjects()
  const current = getSubjects()
  if (current.some(s => s.toLowerCase() === trimmed.toLowerCase())) return current
  const custom = readCustom()
  custom.push(trimmed)
  writeCustom(custom)
  return getSubjects()
}
