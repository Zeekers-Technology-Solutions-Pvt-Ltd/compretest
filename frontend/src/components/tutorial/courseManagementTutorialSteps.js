// In-depth, page-scoped tour for Course Management (AdminCourses.jsx).
// Each `id` must exactly match a data-tutorial-id="..." attribute on the
// corresponding element in that file. Distinct from the sidebar
// orientation tour (adminTutorialSteps.js) -- this one only runs on
// /admin/courses, auto-starting on first visit and replayable via the
// TourButton in the page header -- see usePageTutorial in
// TutorialContext.jsx.
//
// Some steps (course detail, outcomes, syllabus) target elements that
// only render once a course is selected. If no course exists/is selected
// yet (e.g. a brand-new admin), those elements never mount -- they're
// flagged `skipIfMissing` below so TutorialOverlay auto-advances past
// them instead of showing a tooltip pointing at nothing.
export const courseManagementTutorialSteps = [
  {
    id: 'course-mgmt-create-panel',
    title: 'Create a Course',
    body: 'Start here: name your course, give it an optional code (e.g. CS201), and a short description, then click Create Course.',
    placement: 'right',
  },
  {
    id: 'course-mgmt-search',
    title: 'Search Courses',
    body: 'Once you have more than a couple of courses, filter the list here by name or code.',
    placement: 'right',
  },
  {
    id: 'course-mgmt-list',
    title: 'Manage Multiple Courses',
    body: 'Every course you create shows up here. Click any course to select it and edit its details on the right — you can manage as many courses as you like this way.',
    placement: 'right',
  },
  {
    id: 'course-mgmt-detail-actions',
    title: 'Course Detail',
    body: 'With a course selected, rename it, edit its code, or delete it entirely from here (deleting also removes its outcomes and syllabus).',
    placement: 'bottom',
    skipIfMissing: true,
  },
  {
    id: 'course-mgmt-outcomes',
    title: 'Course Outcomes',
    body: 'Define Course Outcomes (CO1, CO2, ...) with a proficiency scale. These are what the AI Question Generator and AI Question Chat map generated questions onto.',
    placement: 'top',
    skipIfMissing: true,
  },
  {
    id: 'course-mgmt-syllabus-import',
    title: 'Import / Parse Syllabus',
    body: 'Paste your full syllabus text and this will automatically detect units and topics for you — optionally using AI to refine the extraction. Nothing saves until you review the preview.',
    placement: 'left',
    skipIfMissing: true,
  },
  {
    id: 'course-mgmt-add-unit',
    title: 'Add Syllabus Units',
    body: 'Prefer to build it by hand? Add a unit number and title here, then add topics underneath each unit (topics can also map to specific Course Outcomes).',
    placement: 'top',
    skipIfMissing: true,
  },
]
