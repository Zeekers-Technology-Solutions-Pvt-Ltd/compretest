// Step order for the ADMIN / MANAGER onboarding tour. Each `id` must
// exactly match a data-tutorial-id="..." attribute on the corresponding
// element -- see the tutorialIdByPath map in Sidebar.jsx.
//
// `orgAdminOnly: true` marks the one step (Organization) that only exists
// for a true org-wide Admin (user.role === 'admin'), not a scoped Manager
// -- see the orgAdminItem splice in Sidebar.jsx. buildAdminTutorialSteps()
// below filters it out for Managers so the tour never points at a step
// with nothing to highlight.
//
// Bug fix: every step below is also flagged `skipIfMissing`. This tour
// auto-starts on a brand-new admin/manager's very first page load, and
// TutorialOverlay's full-screen overlay intercepts clicks everywhere
// except its own Skip/Next buttons (see .tutorial-root's pointer-events
// in tutorial.css) -- so if any single sidebar item isn't in the DOM yet
// (still mounting, a role-gated item, a collapsed/narrow sidebar, etc.)
// an un-flagged step would leave the *entire app* unusable, with only
// "Skip" clickable, until the person noticed and dismissed it -- e.g. a
// brand-new admin unable to even reach the Create Group button on the
// Groups page. skipIfMissing lets TutorialOverlay auto-advance past a
// step whose target genuinely isn't there instead of getting stuck.
const allAdminSteps = [
  {
    id: 'admin-dashboard',
    title: 'Admin Dashboard',
    body: 'Your overview. Recent activity, quiz stats, and results at a glance.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'platform-organizations',
    title: 'Organizations',
    body: 'Onboard and manage every organization on the platform, with its admins, managers and students.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'platform-students',
    title: 'Public Students',
    body: 'Self-registered students who are not part of any organization. Activate, deactivate or review them here.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'platform-exams',
    title: 'Exam Catalog',
    body: 'Build the shared catalog of exams and subjects that appears on the public practice-test pages.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'platform-papers',
    title: 'Papers',
    body: 'Previous year papers and model papers that you attach to catalog exams.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'organization',
    title: 'Organization',
    body: 'Manage your organization profile, branding, and the managers on your team.',
    placement: 'bottom',
    orgAdminOnly: true,
    skipIfMissing: true,
  },
  {
    id: 'manage-quizzes',
    title: 'Manage Quizzes',
    body: 'Create, edit, publish, and configure every quiz here.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'question-bank',
    title: 'Question Bank',
    body: 'Your reusable pool of questions. Build quizzes faster by pulling from here.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'question-sets',
    title: 'Question Sets',
    body: 'Group related questions into sets you can drop into multiple quizzes at once.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'course-management',
    title: 'Course Management',
    body: 'Define courses and course outcomes. The AI tools below map generated questions onto these.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'ai-question-generator',
    title: 'AI Question Generator',
    body: 'Generate quiz questions automatically from a topic, course outcome, or your own material.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'ai-question-chat',
    title: 'AI Question Chat',
    body: 'Chat with AI to refine, expand, or brainstorm questions conversationally.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'admin-results',
    title: 'Results',
    body: "Review every student's quiz results in one place.",
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'analytics',
    title: 'Analytics',
    body: 'Dig into performance trends across quizzes, groups, and students.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'admin-groups',
    title: 'Groups',
    body: 'Organize students into classes or groups, and control who can access what.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'grading-queue',
    title: 'Grading Queue',
    body: 'Manually grade submissions that need a human review, like short-answer questions.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'users',
    title: 'Users',
    body: 'Manage every user account in your organization.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'admin-live-quiz',
    title: 'Live Quiz',
    body: 'Host and monitor live quiz sessions in real time as students join.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'profile',
    title: 'Account & Profile',
    body: 'Update your name or photo, change your password, and switch the app theme. All from here.',
    placement: 'right',
    skipIfMissing: true,
  },
]

/**
 * Returns the step list for the current admin user, dropping the
 * Organization step unless they're a true org-wide Admin.
 */
export function buildAdminTutorialSteps(user) {
  const isOrgAdmin = user?.role === 'admin'
  return allAdminSteps.filter(step => !step.orgAdminOnly || isOrgAdmin)
}
