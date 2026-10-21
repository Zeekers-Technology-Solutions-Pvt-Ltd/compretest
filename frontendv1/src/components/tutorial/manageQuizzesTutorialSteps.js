// In-depth, page-scoped tours for Manage Quizzes (AdminQuizzes.jsx). Split
// into two separate tours because they cover two separate views of the
// same page component:
//
//  - manageQuizzesListTutorialSteps: the quiz list/table (default view)
//  - manageQuizzesDetailTutorialSteps: the per-quiz question manager
//    (QuizDetail, shown after clicking a quiz's "Questions" button) --
//    this is where "add question", "edit question" etc. actually live
//
// Each `id` must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in AdminQuizzes.jsx. See usePageTutorial in
// TutorialContext.jsx for how these auto-start / get replayed.

export const manageQuizzesListTutorialSteps = [
  {
    id: 'quizzes-new-btn',
    title: 'Create a Quiz',
    body: 'Start a new quiz here. You will set its title, subject, schedule, question behaviour, proctoring and scoring rules in a tabbed form — you can add questions afterwards.',
    placement: 'bottom',
  },
  {
    id: 'quizzes-filters',
    title: 'Filter Quizzes',
    body: 'Narrow the list below by subject, difficulty, or type (Scheduled vs Live) as your quiz list grows.',
    placement: 'bottom',
  },
  {
    id: 'quizzes-row-actions',
    title: 'Manage Each Quiz',
    body: 'Every quiz gets its own row here. "Questions" opens the question manager, "Edit" reopens the quiz settings, and the ⋯ menu has Attempts, public/shareable links, sending links directly to students, and deleting the quiz.',
    placement: 'left',
    // No target until at least one quiz exists -- a brand-new admin's
    // list is empty, so skip this step rather than pointing at nothing.
    skipIfMissing: true,
  },
]

export const manageQuizzesDetailTutorialSteps = [
  {
    id: 'quiz-detail-add-question',
    title: 'Add a Question',
    body: 'Build a question from scratch here — multiple choice, multiple select, true/false, short answer, essay, or matching.',
    placement: 'left',
  },
  {
    id: 'quiz-detail-add-from-bank',
    title: 'Add from Question Bank',
    body: 'Already wrote this question for another quiz? Pull it straight from your reusable Question Bank instead of retyping it.',
    placement: 'left',
  },
  {
    id: 'quiz-detail-import-csv',
    title: 'Bulk Import',
    body: 'Importing a lot of questions at once? Upload a CSV or Excel file here — grab the template first with "Download Excel Template" to get the exact columns expected.',
    placement: 'bottom',
  },
  {
    id: 'quiz-detail-groups',
    title: 'Assign to Groups',
    body: 'Restrict this quiz to specific student groups here. Leave it unassigned and every signed-in student can access it.',
    placement: 'top',
  },
  {
    id: 'quiz-detail-question-actions',
    skipIfMissing: true, // no target until the quiz has at least one question
    title: 'Edit Questions',
    body: 'Each question can be reordered (drag the ⠿ handle, or the ↑/↓ buttons), edited, removed from just this quiz, or deleted from the bank entirely.',
    placement: 'left',
  },
]
