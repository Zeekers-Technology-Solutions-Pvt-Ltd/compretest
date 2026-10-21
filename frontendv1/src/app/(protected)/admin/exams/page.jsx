'use client'

import PlatformExams from '../platform/exams/page'

// Org Admin / Manager view of the same exam editor used at
// /admin/platform/exams. The backend (app/routers/admin.py) scopes it:
// they see the shared catalog read-only plus their own organization's
// exams, and can create/edit/delete only the latter.
export default function AdminExams() {
  return (
    <div className="page-wrap">
      <div className="page-header fade-up">
        <h1 className="page-title">My Exams</h1>
        <p className="page-sub">Create and manage your organization's own exams and subjects</p>
      </div>
      <PlatformExams />
    </div>
  )
}
