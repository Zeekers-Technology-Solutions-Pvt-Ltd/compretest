import Link from 'next/link'

const DIFFICULTY_BADGE = {
  easy: 'badge-easy',
  medium: 'badge-medium',
  hard: 'badge-hard',
}

// Subject-wise quizzes (see scripts/rebuild_neet_catalog.py) get
// topic set to exactly "Physics" / "Chemistry" / "Biology" and
// exam_subject_id set -- a full-length paper covers all three, so it
// has exam_subject_id=None and never shows this tag. Color-coded so the
// three subjects are visually distinct at a glance across a grid of cards.
const SUBJECT_BADGE = {
  Physics: 'badge-blue',
  Chemistry: 'badge-medium',
  Biology: 'badge-easy',
}

// Pulls unique, recognised subject names out of a quiz's `topic` string.
// Subject-wise quizzes get topic set to exactly one subject name
// ("Physics" -- see the SUBJECT_BADGE comment above). Full-length papers
// imported from NEETprep (see _section_names() in
// app/services/neetprep_import.py) get topic set to a comma-joined list
// of section names, which may be a bare subject ("Biology, Chemistry,
// Physics") or include a section suffix ("Physics - Section A, Physics -
// Section B, Chemistry - Section A"). Splitting each part on " - " and
// keeping only the first segment normalizes both shapes down to the
// subject name alone, and the Set dedupes repeated sections of the same
// subject into a single tag.
function subjectTags(topic) {
  if (!topic) return []
  const found = new Set()
  for (const part of topic.split(',')) {
    const name = part.split(' - ')[0].trim()
    if (SUBJECT_BADGE[name]) found.add(name)
  }
  return [...found]
}

// Server component -- no interactivity, just a link into the existing
// no-auth /public/[slug] quiz-taking flow (see app/public/[slug]/page.jsx).
// Every quiz that reaches this card came from the public_catalog audience
// (see app/routers/exams.py), and there's no paid-tier/pricing model on
// Quiz at all -- so every card is "FREE" here, unlike the benchmark site's
// FREE/PRIME split. A quiz tagged for the catalog but not yet given a
// public link (admin hasn't hit "Enable public link" yet) renders as a
// non-clickable card instead of a dead/broken link.
export default function CatalogQuizCard({ quiz }) {
  const takeable = quiz.is_public && quiz.public_slug
  const badgeClass = DIFFICULTY_BADGE[quiz.difficulty] || 'badge-gray'
  const subjects = subjectTags(quiz.topic)

  return (
    <div className={`surface p-5 flex flex-col gap-3 h-full ${takeable ? 'glass-hover' : 'opacity-70'}`}>
      <div className="flex items-start justify-between gap-3">
        <span className="badge-easy">Free</span>
        {quiz.year && <span className="text-xs font-semibold meta-text shrink-0">{quiz.year}</span>}
      </div>

      <h3 className="font-head font-bold text-[0.95rem] leading-snug heading-text">{quiz.title}</h3>
      {quiz.description && (
        <p className="text-xs leading-relaxed meta-text line-clamp-2">{quiz.description}</p>
      )}

      <div className="flex flex-wrap items-center gap-1.5">
        {subjects.map((s) => (
          <span key={s} className={SUBJECT_BADGE[s]}>{s}</span>
        ))}
        <span className={badgeClass}>{quiz.difficulty}</span>
      </div>

      <div className="flex items-center gap-3 text-xs meta-text">
        <span>{quiz.question_count} questions</span>
        {quiz.duration_minutes ? <span>· {quiz.duration_minutes} min</span> : null}
      </div>

      <div className="mt-auto pt-1">
        {takeable ? (
          <Link href={`/public/${quiz.public_slug}`} className="btn btn-primary w-full">
            Start Test →
          </Link>
        ) : (
          <span className="btn btn-ghost w-full opacity-50 pointer-events-none">Link coming soon</span>
        )}
      </div>
    </div>
  )
}
