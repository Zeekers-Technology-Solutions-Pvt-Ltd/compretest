// Shown instantly while /exams/{examSlug} renders on the server. Without a
// loading file Next keeps the OLD page on screen until the server finishes,
// so a slow response felt like "the click didn't navigate".
export default function Loading() {
  return (
    <div className="max-w-6xl mx-auto px-4 pt-6 pb-20 flex flex-col gap-8" aria-busy="true">
      <div className="h-4 w-40 rounded-full animate-pulse" style={{ background: 'var(--bg3)' }} />

      <div className="hero-panel">
        <div className="h-3 w-28 rounded-full animate-pulse mb-4" style={{ background: 'var(--bg3)' }} />
        <div className="h-9 w-64 max-w-full rounded-xl animate-pulse mb-3" style={{ background: 'var(--bg3)' }} />
        <div className="h-4 w-80 max-w-full rounded-full animate-pulse" style={{ background: 'var(--bg3)' }} />
      </div>

      <div>
        <div className="h-11 w-72 max-w-full rounded-full animate-pulse mb-6" style={{ background: 'var(--bg3)' }} />
        <div className="quiz-grid">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="surface h-44 animate-pulse" />
          ))}
        </div>
      </div>
    </div>
  )
}
