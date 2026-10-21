// In-depth, page-scoped tour for Results (AdminResults.jsx). Each `id`
// must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in that file. See usePageTutorial in
// TutorialContext.jsx for how this auto-starts / gets replayed.
//
// `results-table` only has real rows once at least one attempt has been
// submitted -- flagged `skipIfMissing` so TutorialOverlay auto-advances
// past it instead of pointing at nothing for a brand-new admin with zero
// results yet (the table container itself always renders, but the step
// still degrades gracefully if it's ever missing).
export const resultsTutorialSteps = [
  {
    id: 'results-filters',
    title: 'Search, Filter & Sort',
    body: 'Search by student or test, filter by status/pass-fail/quiz, and sort the list -- or export everything to CSV/Excel, email selected students their results, or turn guest submissions into real accounts.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'results-table',
    title: 'Every Submitted Attempt',
    body: 'Click any row to open the full breakdown: every question and answer, the integrity/proctoring review, and the activity timeline.',
    placement: 'top',
    skipIfMissing: true,
  },
]
