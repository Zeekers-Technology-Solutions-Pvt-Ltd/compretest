// In-depth, page-scoped tour for the AI Question Generator
// (AdminAiQuestions.jsx). Each `id` must exactly match a
// data-tutorial-id="..." attribute on the corresponding element in that
// file. See usePageTutorial in TutorialContext.jsx for how this
// auto-starts / gets replayed.
//
// `ai-batch-tabs`, `ai-batch-actions`, and `ai-batch-questions` only
// render once at least one generation batch exists -- flagged
// `skipIfMissing` so TutorialOverlay auto-advances past them for a
// brand-new admin instead of pointing at nothing.
export const aiQuestionsTutorialSteps = [
  {
    id: 'ai-gen-form',
    title: 'Generate Questions',
    body: 'Pick a course, difficulty, and assessment type, then optionally split the batch across specific units/topics/Course Outcomes with their own question counts and marks.',
    placement: 'bottom',
  },
  {
    id: 'ai-gen-types',
    title: 'Question Types',
    body: 'Choose one or more question types. The batch is distributed evenly across whichever types you select.',
    placement: 'top',
  },
  {
    id: 'ai-batch-tabs',
    title: 'Your Batches',
    body: 'Every generation run becomes its own batch here, so you can come back and review, edit, or approve any past run.',
    placement: 'bottom',
    fallbackId: 'ai-gen-form',
    missingHint: 'This appears after you generate your first batch of questions.',
  },
  {
    id: 'ai-batch-actions',
    title: 'Review a Batch',
    body: 'Add a question by hand, discard the whole batch, approve everything at once, or publish the approved questions straight into a draft quiz.',
    placement: 'bottom',
    fallbackId: 'ai-gen-form',
    missingHint: 'This appears after you generate your first batch of questions.',
  },
  {
    id: 'ai-batch-questions',
    title: 'Approve Individually',
    body: "Each generated question can be edited, deleted, or approved one at a time. Only approved questions ever show up in the Question Bank.",
    placement: 'top',
    fallbackId: 'ai-gen-form',
    missingHint: 'This appears after you generate your first batch of questions.',
  },
]
