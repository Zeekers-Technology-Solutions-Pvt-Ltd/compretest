// Step order for the STUDENT onboarding tour. Each `id` must exactly match
// a data-tutorial-id="..." attribute on the corresponding element in
// Sidebar.jsx (desktop) / BottomNav.jsx (mobile) / MobileHeader.jsx.
//
// No 'mock-exam-guide' step here on purpose: that link only exists in the
// desktop Sidebar's userNav, not in BottomNav.jsx's userNavMobile (the
// mobile bottom tab bar deliberately drops it -- see the comment on
// userNavMobile in Sidebar.jsx). A step with no mobile target would always
// come up missing there.
//
// Bug fix: every remaining step is flagged `skipIfMissing`, mirroring the
// same fix in adminTutorialSteps.js. This tour auto-starts on a brand-new
// student's very first page load regardless of which route that is -- and
// a shared quiz/live-quiz link can send a first-time login straight into
// /quiz/:id/take (see the "remember where they were headed" comment in
// App.jsx) or /live/:code/:link_token. TakeQuiz.jsx hides the Sidebar
// (<aside>) and BottomNav (#bottom-nav) entirely via body.quiz-active once
// the attempt is ready (see index.css), so every single one of this tour's
// targets can be missing at once on mobile. Without skipIfMissing,
// TutorialOverlay's full-screen dim -- which intercepts every click except
// its own Skip/Next -- would sit on top of the student's mock test with
// nothing highlighted and no way through except Skip. skipIfMissing lets
// it auto-advance straight past every missing step instead of getting
// stuck there.
export const studentTutorialSteps = [
  {
    id: 'dashboard',
    title: 'Your Dashboard',
    body: "This is your home base — a quick overview of your recent activity and results.",
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'available-quizzes',
    title: 'Available Quizzes',
    body: 'Browse every quiz that has been assigned or opened to you here.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'join-live-quiz',
    title: 'Join a Live Quiz',
    body: 'Joining a live quiz is easy — enter the code, tap a shared link, or scan a QR code.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'groups',
    title: 'Your Groups',
    body: "See every class or group you're part of, and who else is in them.",
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'results',
    title: 'Your Results',
    body: 'Check your scores and past quiz attempts here.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'my-analysis',
    title: 'Your Analysis',
    body: 'See every test you have taken, your weak subjects and topics, and an AI-written study plan.',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'profile',
    title: 'Account & Profile',
    body: 'Update your name or photo, change your password, and switch the app theme — all from here.',
    placement: 'right',
    skipIfMissing: true,
  },
]
