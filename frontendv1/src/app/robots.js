import { appUrl } from '../lib/examCatalog'

// Everything under (protected) (admin/dashboard/account/quiz/results/etc.)
// requires login and redirects to /login when crawled anonymously (see
// (protected)/layout.jsx) -- keeping it out of the index avoids Google
// wasting crawl budget on redirect chains / thin "please sign in" pages.
// /exams/* (this whole catalog), /public/[slug] (guest quiz links),
// /login and /register stay open.
export default function robots() {
  return {
    rules: {
      userAgent: '*',
      allow: ['/exams', '/public', '/login', '/register'],
      disallow: ['/admin', '/dashboard', '/account', '/groups', '/live', '/mock-exam', '/quiz', '/quizzes', '/results'],
    },
    sitemap: appUrl('/sitemap.xml'),
  }
}
