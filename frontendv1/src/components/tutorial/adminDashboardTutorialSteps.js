// In-depth, page-scoped tour for the Admin Dashboard (AdminDashboard.jsx).
// Each `id` must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in that file. See usePageTutorial in
// TutorialContext.jsx for how this auto-starts / gets replayed.
//
// Nothing here is `skipIfMissing` -- every section always renders (stat
// cards show a placeholder dash instead of disappearing when a count is
// still loading), so there's no "no data yet" state to skip past.
export const adminDashboardTutorialSteps = [
  {
    id: 'dashboard-stats',
    title: 'Platform Stats',
    body: 'Live counts across your organization — users, quizzes, active test-takers, attempts, and essay answers waiting to be graded. Refreshes automatically every 20 seconds.',
    placement: 'bottom',
  },
  {
    id: 'dashboard-quick-actions',
    title: 'Quick Actions',
    body: 'Jump straight to the pages you use most — Manage Quizzes, the Grading Queue, Users, or the Live Monitor.',
    placement: 'right',
  },
  {
    id: 'dashboard-status',
    title: 'Platform Status',
    body: 'A quick health check for the API, database, WebSocket connection, and the proctoring camera detector, plus how many students are testing live right now.',
    placement: 'left',
  },
]
