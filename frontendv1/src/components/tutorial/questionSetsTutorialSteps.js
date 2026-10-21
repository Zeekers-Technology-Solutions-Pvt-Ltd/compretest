// In-depth, page-scoped tour for Question Sets (AdminQuestionSets.jsx).
// Each `id` must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in that file. See usePageTutorial in
// TutorialContext.jsx for how this auto-starts / gets replayed.
//
// `qs-batch-tabs` and `qs-set-actions` only render once at least one batch
// of sets has been generated -- flagged `skipIfMissing` so TutorialOverlay
// auto-advances past them for a brand-new admin instead of pointing at
// nothing.
export const questionSetsTutorialSteps = [
  {
    id: 'qs-generate-form',
    title: 'Generate Sets',
    body: 'Pick a Question Bank category, how many sets to generate, and one or more rules (unit tag + difficulty + how many questions per set). Each generated set draws non-overlapping questions.',
    placement: 'bottom',
  },
  {
    id: 'qs-batch-tabs',
    title: 'Batches',
    body: 'Each time you generate, the new sets are grouped into their own batch here — switch between batches to review older runs.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'qs-list',
    title: 'Your Sets',
    body: 'Every generated set shows up here, grouped by unit and difficulty, so you can review exactly which questions landed in each one.',
    placement: 'top',
  },
  {
    id: 'qs-set-actions',
    title: 'Publish as a Quiz',
    body: "Happy with a set? Publish it straight into a draft quiz — you'll set the schedule, duration, and audience afterwards from Manage Quizzes.",
    placement: 'left',
    skipIfMissing: true,
  },
]
