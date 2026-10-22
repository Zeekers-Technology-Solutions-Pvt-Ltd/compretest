
import Link from 'next/link'
import { listExamsWithCounts, EXAM_CATEGORIES, appUrl } from '../../lib/examCatalog'

export const metadata = {
  title: 'Free Online Mock Tests & Practice Exams',
  description:
    "Practice for India's top entrance and government recruitment exams — JEE, NEET, CUET, GATE, TNPSC, UPSC, SSC, IBPS and more — with free online mock tests and previous year papers.",
  alternates: {
    canonical: appUrl('/exams'),
  },
  openGraph: {
    title: 'Free Online Mock Tests & Practice Exams | CompreTest',
    description:
      "Practice for India's top entrance and government recruitment exams with free online mock tests and previous year papers.",
    url: appUrl('/exams'),
    type: 'website',
  },
}

export default async function ExamsIndexPage() {
  const exams = await listExamsWithCounts()

  const jsonLd = {
    '@context': 'https://schema.org',
    '@type': 'ItemList',
    name: 'Exam Categories',
    itemListElement: EXAM_CATEGORIES.map((cat, i) => ({
      '@type': 'ListItem',
      position: i + 1,
      url: appUrl(`/exams#${cat.slug}`),
      name: cat.label,
    })),
  }

  return (
    <main className="min-h-screen">
      <div className="mx-auto w-full max-w-7xl px-4 py-10 sm:px-6 lg:px-8 lg:py-16">

        {/* JSON-LD */}
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{
            __html: JSON.stringify(jsonLd).replace(/</g, '\\u003c'),
          }}
        />

        {/* Hero */}
        <header className="mx-auto mb-14 max-w-3xl text-center">
          <span className="inline-flex items-center rounded-full border border-[var(--accent)]/20 bg-[var(--accent)]/5 px-3 py-1 text-xs font-bold uppercase tracking-wider text-[var(--accent)]">
            Practice Tests
          </span>

          <h1 className="mt-4 font-head text-3xl font-extrabold leading-tight tracking-tight heading-text sm:text-4xl md:text-5xl">
            Free practice tests for
            <span className="text-[var(--accent)]"> India&apos;s top exams</span>
          </h1>

          <p className="mx-auto mt-5 max-w-2xl text-sm leading-7 body-text sm:text-base">
            Prepare smarter with free mock tests, practice questions and
            previous year papers. Choose your exam and start practicing.
          </p>

          <div className="mt-7 flex flex-wrap items-center justify-center gap-3 text-xs font-medium body-text">
            <span className="rounded-full border border-[var(--border)] bg-[var(--bg3)] px-3 py-2">
              ✓ Free to practice
            </span>
            <span className="rounded-full border border-[var(--border)] bg-[var(--bg3)] px-3 py-2">
              ✓ Instant results
            </span>
            <span className="rounded-full border border-[var(--border)] bg-[var(--bg3)] px-3 py-2">
              ✓ No sign-up required
            </span>
          </div>
        </header>

        <div className="space-y-12">
          {EXAM_CATEGORIES.map((cat, categoryIndex) => {
            const catExams = exams.filter((exam) => exam.category === cat.slug)
            if (catExams.length === 0) return null

            return (
              <section
                key={cat.slug}
                id={cat.slug}
                className={`fade-up-${Math.min(categoryIndex + 1, 3)} scroll-mt-24`}
              >
                <div className="mb-5">
                  <h2 className="font-head text-xl font-bold md:text-2xl heading-text">{cat.label}</h2>
                  <p className="mt-1 max-w-3xl text-sm body-text">{cat.blurb}</p>
                </div>

                <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 lg:gap-4">
                  {catExams.map((exam) => {
                    const ready = exam.test_count > 0
                    return (
                      <Link
                        key={exam.slug}
                        href={`/exams/${exam.slug}`}
                        className="surface glass-hover group flex min-h-[7.5rem] flex-col gap-1 p-5"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="font-head text-lg font-bold leading-snug heading-text">
                            {exam.name}
                          </span>
                          {!ready && <span className="badge-gray shrink-0">Soon</span>}
                        </div>

                        {exam.full_name && (
                          <span className="line-clamp-2 text-xs leading-5 body-text">{exam.full_name}</span>
                        )}

                        <span
                          className="mt-auto pt-2 text-xs font-semibold"
                          style={{ color: ready ? 'var(--accent)' : 'var(--text3)' }}
                        >
                          {ready
                            ? `${exam.test_count} ${exam.test_count === 1 ? 'test' : 'tests'} →`
                            : 'Tests coming soon'}
                        </span>
                      </Link>
                    )
                  })}
                </div>
              </section>
            )
          })}
        </div>

        {/* Empty state */}
        {exams.length === 0 && (
          <div className="mx-auto mt-12 max-w-md surface px-6 py-12 text-center">
            <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-[var(--accent-dim)] text-xl">
              📚
            </div>

            <h2 className="mt-5 font-head text-lg font-bold heading-text">
              Exams are coming soon
            </h2>

            <p className="mt-2 text-sm leading-6 body-text">
              We&apos;re adding new exams and practice tests. Please check back
              soon.
            </p>
          </div>
        )}
      </div>
    </main>
  )
}

