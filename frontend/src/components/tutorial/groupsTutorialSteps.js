// In-depth, page-scoped tour for Groups & Classes (AdminGroups.jsx). Each
// `id` must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in that file. See usePageTutorial in
// TutorialContext.jsx for how this auto-starts / gets replayed.
//
// `groups-row-actions` and `groups-members` only render once at least one
// group exists -- flagged `skipIfMissing` so TutorialOverlay auto-advances
// past them for a brand-new admin instead of pointing at nothing.
export const groupsTutorialSteps = [
  {
    id: 'groups-create-panel',
    title: 'Create a Group',
    body: 'Start here: name the group (e.g. a class or cohort) and give it an optional description, then click Create Group.',
    placement: 'right',
  },
  {
    id: 'groups-search',
    title: 'Search Groups',
    body: 'Once you have more than a couple of groups, filter the list here by name or description.',
    placement: 'right',
  },
  {
    id: 'groups-list',
    title: 'Your Groups',
    body: 'Every group you create shows up here as its own card, with its member count, invite link, and roster controls.',
    placement: 'top',
  },
  {
    id: 'groups-row-actions',
    title: 'Manage a Group',
    body: 'Generate a shareable invite link (with an optional use limit) or QR code so students can join themselves, rename the group, or delete it.',
    placement: 'left',
    skipIfMissing: true,
  },
  {
    id: 'groups-members',
    title: 'Add Students Directly',
    body: 'Prefer not to use an invite link? Add students to the roster one at a time here, and remove anyone from the group with the \u00d7 next to their name.',
    placement: 'top',
    skipIfMissing: true,
  },
]
