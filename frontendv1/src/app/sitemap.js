import { listExams, getExam, appUrl } from '../lib/examCatalog'

// Next 16 special file -- cached by default (see sitemap.md in
// node_modules/next/dist/docs), same hourly cadence as the catalog data
// itself (examCatalog.js's CATALOG_REVALIDATE_SECONDS) since it's built
// from the same /exams API calls.
export const revalidate = 3600

export default async function sitemap() {
  const now = new Date()

  const staticEntries = [
    { url: appUrl('/exams'), lastModified: now, changeFrequency: 'daily', priority: 1 },
    { url: appUrl('/login'), lastModified: now, changeFrequency: 'monthly', priority: 0.3 },
  ]

  const exams = await listExams()

  const examEntries = exams.map((exam) => ({
    url: appUrl(`/exams/${exam.slug}`),
    lastModified: now,
    changeFrequency: 'weekly',
    priority: 0.8,
  }))

  // Subject pages need each exam's detail (subjects aren't on the /exams
  // summary shape) -- fetch them in parallel rather than serially.
  const details = await Promise.all(exams.map((exam) => getExam(exam.slug)))

  const subjectEntries = details.flatMap((exam) =>
    (exam?.subjects || []).map((subject) => ({
      url: appUrl(`/exams/${exam.slug}/${subject.slug}`),
      lastModified: now,
      changeFrequency: 'weekly',
      priority: 0.6,
    }))
  )

  return [...staticEntries, ...examEntries, ...subjectEntries]
}
