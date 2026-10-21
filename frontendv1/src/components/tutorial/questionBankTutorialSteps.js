// In-depth, page-scoped tour for Question Bank (AdminQuestionBank.jsx).
// Each `id` must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in that file. See usePageTutorial in
// TutorialContext.jsx for how this auto-starts / gets replayed.
//
// `qb-row-actions` and `qb-bulk-select` only render once at least one
// question exists (and, for the bulk bar, once the filtered list is
// non-empty) -- flagged `skipIfMissing` so TutorialOverlay auto-advances
// past them for a brand-new admin instead of pointing at nothing.
export const questionBankTutorialSteps = [
  {
    id: 'qb-actions',
    title: 'Add & Import Questions',
    body: 'Add a question by hand, import a batch from CSV/Excel (grab the Template first for the exact columns expected), or export what you already have.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'qb-filters',
    title: 'Search & Filter',
    body: 'Narrow the bank by keyword, subject, difficulty, or question type as it grows.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'qb-bulk-select',
    title: 'Bulk Select',
    body: 'Select multiple questions (or everything matching your current filters) to delete them all at once.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'qb-list',
    title: 'Your Question Bank',
    body: 'Every question you create or import lives here, reusable across any quiz — see the full answer key, tags, and explanation at a glance.',
    placement: 'top',
    skipIfMissing: true,
  },
  {
    id: 'qb-row-actions',
    title: 'Edit or Delete',
    body: 'Edit a question in place, or delete it — deleting removes it from every quiz that currently uses it.',
    placement: 'left',
    skipIfMissing: true,
  },
]
