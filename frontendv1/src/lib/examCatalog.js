// Server-side data access for the public exam catalog (/exams/*).
//
// Deliberately separate from src/api/index.js: that client is built for
// browser fetches (auth headers, relative/mixed-content handling for a
// page already loaded in the browser). These calls run on the server
// during rendering (RSC / generateMetadata / sitemap.ts), so they hit
// NEXT_PUBLIC_API_URL directly and lean on Next's fetch cache
// (`next: { revalidate }`) instead of anything client-side.
//
// Every quiz returned by GET /exams/{slug}/quizzes is already filtered
// server-side to audience === 'public_catalog' && status === 'ready' (see
// app/routers/exams.py) -- nothing here needs to re-filter that.

const API_BASE = process.env.NEXT_PUBLIC_API_URL || process.env.BACKEND_URL || 'http://localhost:8000'

// Catalog content changes as admins publish tests, so keep the cache short
// (it used to be 1 hour, which kept showing a stale empty "coming soon"
// state). 60s is fresh enough and makes repeat clicks instant -- an
// uncached fetch on every click is what made navigation feel stuck.
const CATALOG_REVALIDATE_SECONDS = 60

async function catalogFetch(path) {
  const res = await fetch(`${API_BASE}${path}`, {
    next: { revalidate: CATALOG_REVALIDATE_SECONDS },
  })
  if (res.status === 404) return null
  if (!res.ok) throw new Error(`Exam catalog request failed: ${path} (${res.status})`)
  return res.json()
}

export const EXAM_CATEGORIES = [
  { slug: 'education', label: 'Education Entrance Exams', blurb: 'College & university entrance tests · JEE, NEET, CUET, GATE and more.' },
  { slug: 'government', label: 'Government Recruitment Exams', blurb: 'Central & state government job exams · TNPSC, UPSC, SSC, IBPS and more.' },
  { slug: 'interview', label: 'Interview Preparation', blurb: 'Aptitude, reasoning, technical and HR practice for placements and interviews.' },
  { slug: 'school', label: 'School Exams', blurb: 'Board exams, olympiads and unit tests for school students.' },
  { slug: 'college', label: 'College & University Exams', blurb: 'Semester, internal and subject-wise practice for college students.' },
  { slug: 'professional', label: 'Professional & Certification', blurb: 'Certifications and corporate assessments.' },
  { slug: 'other', label: 'Other Exams', blurb: 'More practice tests.' },
]

// Categories that actually have exams, in the order above; a category the
// backend adds later that is not listed above still appears with a generic label.
// Empty categories are hidden so visitors never see "coming soon" rows.
export function visibleCategories(exams) {
  const present = new Set((exams || []).map(e => e.category).filter(Boolean))
  const known = EXAM_CATEGORIES.filter(c => present.has(c.slug))
  const extra = [...present]
    .filter(slug => !EXAM_CATEGORIES.some(c => c.slug === slug))
    .map(slug => ({ slug, label: `${slug.charAt(0).toUpperCase()}${slug.slice(1).replace(/[-_]+/g, ' ')} Exams`, blurb: '' }))
  return [...known, ...extra]
}

// GET /exams — every active exam, summary shape. Used by the /exams
// category page and by sitemap.ts.
export function listExams() {
  // A backend that is down/unreachable must not 500 the whole public catalog
  // page -- show the empty state instead (the error is still logged).
  return catalogFetch('/exams')
    .then(r => (Array.isArray(r) ? r : []))
    .catch((err) => {
      console.error('[examCatalog] listExams failed:', err?.message || err)
      return []
    })
}

// GET /exams plus a `test_count` per exam (number of published tests), so
// the UI can tell exams that have tests from ones that are still "coming
// soon" instead of sending people to an empty page. One cheap request per
// exam, run in parallel; a failure for one exam just counts as 0.
export async function listExamsWithCounts() {
  const exams = await listExams()
  return Promise.all(
    exams.map(async (exam) => {
      const quizzes = await getExamQuizzes(exam.slug).catch(() => [])
      return { ...exam, test_count: quizzes.length }
    }),
  )
}

// GET /exams/{slug} — full detail (description, syllabus, subjects) for
// the /exams/{examSlug} landing page.
export function getExam(slug) {
  return catalogFetch(`/exams/${encodeURIComponent(slug)}`)
}

// GET /exams/{slug}/quizzes — the crawlable mock-test list for an exam,
// optionally scoped to one subject. Used by both /exams/{examSlug} (no
// subject filter) and /exams/{examSlug}/{subjectSlug}.
export function getExamQuizzes(slug, { subject } = {}) {
  const qs = subject ? `?subject=${encodeURIComponent(subject)}` : ''
  return catalogFetch(`/exams/${encodeURIComponent(slug)}/quizzes${qs}`).then(r => r || [])
}

// Groups a flat quiz list into the sections an exam page shows. Anything
// without a recognised paper_type falls into "subject_wise" so nothing
// silently disappears from the page.
export function groupQuizzesByPaperType(quizzes) {
  const groups = { full_mock: [], subject_wise: [], previous_year: [], predicted: [], ai_generated: [] }
  for (const quiz of quizzes) {
    const key = groups[quiz.paper_type] ? quiz.paper_type : 'subject_wise'
    groups[key].push(quiz)
  }
  return groups
}

export const PAPER_TYPE_LABELS = {
  full_mock: 'Full-Length Mock Tests',
  subject_wise: 'Subject-Wise Practice Tests',
  previous_year: 'Previous Year Papers',
  predicted: 'Predicted Papers',
  ai_generated: 'AI-Generated Practice Sets',
}

export function appUrl(path = '') {
  const base = (process.env.NEXT_PUBLIC_APP_URL || 'http://localhost:3000').replace(/\/$/, '')
  return `${base}${path}`
}
