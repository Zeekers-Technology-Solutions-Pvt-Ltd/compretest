import Link from 'next/link'
import { notFound } from 'next/navigation'
import { getExam, getExamQuizzes, groupQuizzesByPaperType, listExamsWithCounts, appUrl } from '../../../lib/examCatalog'
import TestTabs from '../../../components/catalog/TestTabs'
import YearFilteredQuizzes from '../../../components/catalog/YearFilteredQuizzes'
import PaginatedQuizGrid from '../../../components/catalog/PaginatedQuizGrid'

// Always read the catalog when the page is requested. A copy baked at build time (the
// API is not running during `docker build`) showed "Exams are coming soon" for every visitor.
export const dynamic = 'force-dynamic'

// Next 16: dynamic-route params are async -- see caching-without-cache-
// components.md / page.md in node_modules/next/dist/docs.
export async function generateMetadata({ params }) {
  const { examSlug } = await params
  const exam = await getExam(examSlug)
  if (!exam) return {}

  const title = `${exam.name} Mock Tests & Practice Papers ${new Date().getFullYear()} | Free Online Test Series`
  const description = exam.description
    ? exam.description.slice(0, 155)
    : `Free ${exam.name}${exam.full_name ? ` (${exam.full_name})` : ''} mock tests, subject-wise practice sets and previous year papers. Attempt online, get instant results.`

  return {
    title,
    description,
    alternates: { canonical: appUrl(`/exams/${exam.slug}`) },
    openGraph: { title, description, url: appUrl(`/exams/${exam.slug}`), type: 'website' },
  }
}

export default async function ExamLandingPage({ params }) {
  const { examSlug } = await params
  // Fetch the exam and its tests at the same time (they were sequential,
  // doubling the wait). A 404 on the exam makes both resolve to null/[].
  const [exam, quizzes] = await Promise.all([
    getExam(examSlug),
    getExamQuizzes(examSlug),
  ])
  if (!exam) notFound()

  const grouped = groupQuizzesByPaperType(quizzes)
  const practiceSets = [...grouped.predicted, ...grouped.ai_generated]

  // Tabs (Full Test / Subject Test / Previous Years / Practice Sets) --
  // only a tab with something to show gets included.
  const tabs = []
  const panels = {}

  if (grouped.full_mock.length > 0) {
    tabs.push({ key: 'full_mock', label: 'Full Tests', count: grouped.full_mock.length })
    panels.full_mock = <PaginatedQuizGrid quizzes={grouped.full_mock} />
  }

  if (exam.subjects?.length > 0 || grouped.subject_wise.length > 0) {
    tabs.push({ key: 'subject_wise', label: 'Subject Tests', count: grouped.subject_wise.length || undefined })
    panels.subject_wise = (
      <div>
        {exam.subjects?.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 mb-6">
            <span className="text-xs font-semibold uppercase tracking-wider meta-text mr-1">Jump to</span>
            {exam.subjects.map((s) => (
              <Link key={s.slug} href={`/exams/${exam.slug}/${s.slug}`} className="chip">
                {s.name}
              </Link>
            ))}
          </div>
        )}
        {grouped.subject_wise.length > 0 && (
          <PaginatedQuizGrid quizzes={grouped.subject_wise} />
        )}
      </div>
    )
  }

  if (grouped.previous_year.length > 0) {
    tabs.push({ key: 'previous_year', label: 'Previous Years', count: grouped.previous_year.length })
    panels.previous_year = <YearFilteredQuizzes quizzes={grouped.previous_year} />
  }

  if (practiceSets.length > 0) {
    tabs.push({ key: 'practice_sets', label: 'Practice Sets', count: practiceSets.length })
    panels.practice_sets = <PaginatedQuizGrid quizzes={practiceSets} />
  }

  // No published tests yet -> don't leave the visitor at a dead end; point
  // them at exams that already have tests.
  const available = tabs.length === 0
    ? (await listExamsWithCounts()).filter(e => e.slug !== exam.slug && e.test_count > 0)
    : []

  const jsonLd = {
    '@context': 'https://schema.org',
    '@type': 'BreadcrumbList',
    itemListElement: [
      { '@type': 'ListItem', position: 1, name: 'Exams', item: appUrl('/exams') },
      { '@type': 'ListItem', position: 2, name: exam.name, item: appUrl(`/exams/${exam.slug}`) },
    ],
  }

  return (
    <div className="max-w-6xl mx-auto px-4 pt-6 pb-20 flex flex-col gap-8">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd).replace(/</g, '\\u003c') }}
      />

      {/* Breadcrumb */}
      <nav aria-label="Breadcrumb" className="fade-up flex items-center gap-1.5 text-xs meta-text">
        <Link href="/exams" className="hover:underline">Exams</Link>
        <span aria-hidden="true">/</span>
        <span className="body-text font-medium">{exam.name}</span>
      </nav>

      {/* Hero */}
      <header className="hero-panel fade-up">
        <span className="eyebrow mb-2">Online mock tests</span>
        <h1 className="font-head font-extrabold text-3xl md:text-4xl tracking-tight heading-text">
          {exam.name}
        </h1>
        {exam.full_name && (
          <p className="mt-1 text-base md:text-lg font-medium body-text">{exam.full_name}</p>
        )}
        {exam.description && (
          <p className="mt-3 max-w-3xl text-sm md:text-base leading-relaxed meta-text">{exam.description}</p>
        )}

        <div className="mt-5 flex flex-wrap gap-2">
          <span className="tag">{quizzes.length} {quizzes.length === 1 ? 'test' : 'tests'}</span>
          {exam.subjects?.length > 0 && (
            <span className="tag">{exam.subjects.length} subjects</span>
          )}
          <span className="tag">Free</span>
          <span className="tag">Instant results</span>
        </div>
      </header>

      {/* Tests */}
      {tabs.length > 0 ? (
        <section className="fade-up-1">
          <TestTabs tabs={tabs} panels={panels} />
        </section>
      ) : (
        <div className="surface p-8 md:p-10 text-center">
          <span className="eyebrow mb-2">Coming soon</span>
          <p className="font-head font-bold text-xl heading-text">{exam.name} tests are being prepared</p>
          <p className="mt-1 text-sm meta-text">We haven&apos;t published any {exam.name} practice tests yet.</p>

          {available.length > 0 && (
            <div className="mt-6">
              <p className="text-xs font-semibold uppercase tracking-wider meta-text mb-3">Try these exams now</p>
              <div className="flex flex-wrap justify-center gap-2">
                {available.map((e) => (
                  <Link key={e.slug} href={`/exams/${e.slug}`} className="chip">
                    {e.name} · {e.test_count} {e.test_count === 1 ? 'test' : 'tests'}
                  </Link>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Syllabus / pattern */}
      {(exam.syllabus_text || exam.exam_pattern_text) && (
        <section className="fade-up-2 grid grid-cols-1 md:grid-cols-2 gap-5">
          {exam.syllabus_text && (
            <div className="surface p-6">
              <h2 className="font-head font-bold text-base mb-2 heading-text">Syllabus</h2>
              <p className="text-sm leading-relaxed body-text whitespace-pre-line">{exam.syllabus_text}</p>
            </div>
          )}
          {exam.exam_pattern_text && (
            <div className="surface p-6">
              <h2 className="font-head font-bold text-base mb-2 heading-text">Exam pattern</h2>
              <p className="text-sm leading-relaxed body-text whitespace-pre-line">{exam.exam_pattern_text}</p>
            </div>
          )}
        </section>
      )}
    </div>
  )
}
