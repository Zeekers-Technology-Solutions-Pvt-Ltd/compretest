import SiteHeader from '../../components/catalog/SiteHeader'

// Wraps every /exams/* route (page.jsx, [examSlug]/page.jsx,
// [examSlug]/[subjectSlug]/page.jsx) with the same marketing header used
// on the guest homepage (app/page.tsx) -- a plain nested layout, not a
// route group, so it applies automatically to this whole subtree with no
// change to any existing URL. Server component; SiteHeader itself is a
// client component rendered as its child, which is the standard RSC
// composition pattern.
export default function ExamsLayout({ children }) {
  return (
    <div className="min-h-screen">
      <SiteHeader />
      {children}
    </div>
  )
}
