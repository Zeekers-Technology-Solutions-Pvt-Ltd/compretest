// Maps a route pathname to a short, human page title used in the browser
// tab (see DocumentTitle.jsx). Ordered so more-specific routes are matched
// before their shorter parent prefixes.
const ROUTE_TITLES = [
  { test: p => p === '/login', title: 'Sign In' },
  { test: p => p === '/register', title: 'Register' },
  { test: p => p.startsWith('/groups/join/'), title: 'Join Group' },
  { test: p => p.startsWith('/public/'), title: 'Take Quiz' },

  { test: p => p === '/dashboard', title: 'Dashboard' },
  { test: p => p === '/quizzes', title: 'Quizzes' },
  { test: p => p === '/mock-exam', title: 'Mock Exam Guide' },
  { test: p => /^\/quiz\/[^/]+\/take$/.test(p), title: 'Taking Quiz' },
  { test: p => /^\/quiz\/[^/]+$/.test(p), title: 'Quiz Instructions' },
  { test: p => p === '/groups', title: 'My Groups' },
  { test: p => /^\/results\/[^/]+\/submitted$/.test(p), title: 'Submitted' },
  { test: p => p === '/results', title: 'Results' },
  { test: p => /^\/results\/[^/]+$/.test(p), title: 'Result' },
  { test: p => p.startsWith('/live'), title: 'Live Quiz' },
  { test: p => p === '/account', title: 'Account' },

  { test: p => p === '/admin/organization', title: 'Organization' },
  { test: p => p === '/admin/platform/organizations', title: 'Organizations' },
  { test: p => p === '/admin/platform/students', title: 'Public Students' },
  { test: p => p === '/admin/platform/exams', title: 'Exam Catalog' },
  { test: p => p === '/admin/quizzes', title: 'Manage Quizzes' },
  { test: p => p === '/admin/question-bank', title: 'Question Bank' },
  { test: p => p === '/admin/question-sets', title: 'Question Sets' },
  { test: p => p === '/admin/courses', title: 'Course Management' },
  { test: p => p === '/admin/ai-questions', title: 'AI Question Generator' },
  { test: p => p === '/admin/ai-chat', title: 'AI Question Chat' },
  { test: p => p === '/admin/paper-builder', title: 'Exam Paper Builder' },
  { test: p => p === '/admin/results', title: 'Results' },
  { test: p => p === '/admin/analytics', title: 'Analytics' },
  { test: p => p === '/admin/groups', title: 'Groups' },
  { test: p => p === '/admin/grading', title: 'Grading Queue' },
  { test: p => p === '/admin/users', title: 'Users' },
  { test: p => p === '/admin/live', title: 'Live Quiz' },
  { test: p => p === '/admin', title: 'Admin Dashboard' },
]

export function getPageTitle(pathname) {
  const match = ROUTE_TITLES.find(r => r.test(pathname))
  return match?.title || null
}
