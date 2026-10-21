// In-depth, page-scoped tour for Organization (AdminOrganization.jsx). Each
// `id` must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in that file. See usePageTutorial in
// TutorialContext.jsx for how this auto-starts / gets replayed.
//
// This page is tabbed (Profile / Email Settings / Email Template) and only
// the active tab's content is actually mounted in the DOM -- the other two
// tabs' elements don't exist at all while a different tab is open, not just
// hidden by CSS. So the per-tab steps below are `skipIfMissing`: whichever
// tab the admin has open when the tour reaches that step is the one they
// see; the others are skipped rather than showing a tooltip pointing at
// nothing. Re-running the tour after switching tabs will pick up the rest.
export const organizationTutorialSteps = [
  {
    id: 'org-tabs',
    title: 'Organization Settings',
    body: 'Three tabs live here: your org Profile (name, description, logo), Email Settings (send from your own mailbox), and Email Template (customize the wording of exam emails).',
    placement: 'bottom',
  },
  {
    id: 'org-profile-logo',
    title: 'Profile & Logo',
    body: 'Set your organization name and description, and upload a logo — it shows up in the sidebar for every manager and student in your organization.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'org-email-settings',
    title: 'Email Settings',
    body: "Plug in your own SMTP mailbox so quiz invites, results, and account emails come from your organization's address instead of the platform default. Send a test email before relying on it.",
    placement: 'top',
    skipIfMissing: true,
  },
  {
    id: 'org-email-templates',
    title: 'Email Templates',
    body: 'Customize the subject and body of the quiz invite, submission acknowledgement, and result emails — drag placeholders like {student_name} straight into the text.',
    placement: 'top',
    skipIfMissing: true,
  },
]
