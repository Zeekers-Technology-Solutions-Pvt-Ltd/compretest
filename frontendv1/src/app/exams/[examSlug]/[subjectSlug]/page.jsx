import Link from 'next/link'
import { notFound } from 'next/navigation'
import { getExam, getExamQuizzes, appUrl } from '../../../../lib/examCatalog'
import PaginatedQuizGrid from '../../../../components/catalog/PaginatedQuizGrid'

// Always read the catalog when the page is requested. A copy baked at build time (the
// API is not running during `docker build`) showed "Exams are coming soon" for every visitor.
export const dynamic = 'force-dynamic'

export async function generateMetadata({ params }) {
  const { examSlug, subjectSlug } = await params
  const exam = await getExam(examSlug)
  const subject = exam?.subjects?.find(s => s.slug === subjectSlug)
  if (!exam || !subject) return {}

  const title = `${exam.name} ${subject.name} Practice Tests | Free Online Mock Questions`
  const description = `Free ${exam.name} ${subject.name} practice tests and mock questions. Attempt online, get instant results and detailed review.`

  return {
    title,
    description,
    alternates: { canonical: appUrl(`/exams/${exam.slug}/${subject.slug}`) },
    openGraph: { title, description, url: appUrl(`/exams/${exam.slug}/${subject.slug}`), type: 'website' },
  }
}

export default async function ExamSubjectPage({ params }) {
  const { examSlug, subjectSlug } = await params
  const exam = await getExam(examSlug)
  const subject = exam?.subjects?.find(s => s.slug === subjectSlug)
  if (!exam || !subject) notFound()

  const quizzes = await getExamQuizzes(examSlug, { subject: subjectSlug })

  const jsonLd = {
    '@context': 'https://schema.org',
    '@type': 'BreadcrumbList',
    itemListElement: [
      { '@type': 'ListItem', position: 1, name: 'Exams', item: appUrl('/exams') },
      { '@type': 'ListItem', position: 2, name: exam.name, item: appUrl(`/exams/${exam.slug}`) },
      { '@type': 'ListItem', position: 3, name: subject.name, item: appUrl(`/exams/${exam.slug}/${subject.slug}`) },
    ],
  }

  return (
    <div className="page-wrap max-w-6xl mx-auto px-4 pt-8 pb-20">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd).replace(/</g, '\\u003c') }}
      />

      <nav className="fade-up text-xs text-white/40 mb-4">
        <Link href="/exams" className="hover:text-white/70">Exams</Link>
        <span className="mx-1.5">/</span>
        <Link href={`/exams/${exam.slug}`} className="hover:text-white/70">{exam.name}</Link>
        <span className="mx-1.5">/</span>
        <span className="text-white/60">{subject.name}</span>
      </nav>

      <header className="fade-up mb-8">
        <h1 className="font-head font-extrabold text-2xl md:text-3xl mb-2">
          {exam.name} {subject.name} Practice Tests
        </h1>
        <p className="text-white/50">Free {subject.name} mock questions for {exam.name}. Attempt online, no sign-up needed.</p>
      </header>

      {quizzes.length > 0 ? (
        <div className="fade-up-1">
          <PaginatedQuizGrid quizzes={quizzes} />
        </div>
      ) : (
        <p className="text-white/40">{subject.name} practice tests for {exam.name} are on the way. Check back soon.</p>
      )}

      <div className="mt-10 fade-up-2">
        <Link href={`/exams/${exam.slug}`} className="btn btn-ghost">← All {exam.name} subjects &amp; tests</Link>
      </div>
    </div>
  )
}
