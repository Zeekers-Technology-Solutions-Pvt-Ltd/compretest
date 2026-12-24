
import Link from 'next/link'
import { listExamsWithCounts, visibleCategories, appUrl } from '../../lib/examCatalog'
import EmojiIcon from '@/components/EmojiIcon'

// Always read the catalog when the page is requested. A copy baked at build time (the
// API is not running during `docker build`) showed "Exams are coming soon" for every visitor.
export const dynamic = 'force-dynamic'

export const metadata = {
  title: 'Free Online Mock Tests & Practice Exams',
  description:
    "Practice for India's top entrance and government recruitment exams: JEE, NEET, CUET, GATE, TNPSC, UPSC, SSC, IBPS and more. With free online mock tests and previous year papers.",
  alternates: {
    canonical: appUrl('/exams'),
  },
  openGraph: {
    title: 'Free Online Mock Tests & Practice Exams · CompreTest',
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
    itemListElement: visibleCategories(exams).map((cat, i) => ({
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

        {/* Hero. Deliberately a <section>, not <header>: globals.css has a
            light-theme rule (`:root[data-theme="light"] header`) that paints
            every <header> white for the site nav, which turned this hero
            into a white box. The card styling below is theme-aware:
            frosted slate in midnight, soft slate-100 in light. */}
        <section className="mx-auto mb-14 max-w-3xl rounded-3xl border border-slate-200 bg-slate-100/70 px-5 py-10 text-center dark:border-slate-800 dark:bg-slate-900/40 sm:px-10">
          <span className="inline-flex items-center rounded-full border border-indigo-600/25 bg-indigo-600/10 px-3 py-1 text-xs font-bold uppercase tracking-wider text-indigo-700 dark:border-indigo-400/30 dark:bg-indigo-400/10 dark:text-indigo-300">
            Practice Tests
          </span>

          <h1 className="mt-4 font-head text-3xl font-extrabold leading-tight tracking-tight text-slate-900 dark:text-slate-50 sm:text-4xl md:text-5xl">
            Free practice tests for
            <span className="text-indigo-600 dark:text-indigo-300"> India&apos;s top exams</span>
          </h1>

          <p className="mx-auto mt-5 max-w-2xl text-sm leading-7 text-slate-600 dark:text-slate-300 sm:text-base">
            Prepare smarter with free mock tests, practice questions and
            previous year papers. Choose your exam and start practicing.
          </p>

          <div className="mt-7 flex flex-wrap items-center justify-center gap-3 text-xs font-medium">
            {['Free to practice', 'Instant results', 'No sign-up required'].map((label) => (
              <span
                key={label}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-white/70 px-3 py-2 text-slate-700 dark:border-slate-700/70 dark:bg-slate-800/50 dark:text-slate-200"
              >
                <span aria-hidden="true" className="font-bold text-indigo-600 dark:text-indigo-300">✓</span>
                {label}
              </span>
            ))}
          </div>
        </section>

        <div className="space-y-12">
          {visibleCategories(exams).map((cat, categoryIndex) => {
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
            <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-[var(--accent-dim)] text-xl"><EmojiIcon value="📚" /></div>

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

