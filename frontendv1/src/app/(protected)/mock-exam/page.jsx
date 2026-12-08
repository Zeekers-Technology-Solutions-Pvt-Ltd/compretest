'use client'

import { useRouter } from 'next/navigation'
import EmojiIcon from '@/components/EmojiIcon'

// Static walkthrough page -- no API calls. Explains the general
// take-a-test flow and what Easy vs Strict proctoring actually means,
// for a student who hasn't taken one yet. Content mirrors the real
// mechanics (see app/services/proctoring_config.py PRESETS and
// components/QuizProctoring.jsx) but described in plain language rather
// than exposing raw setting names/thresholds.

const STEPS = [
  {
    icon: '🔍',
    title: 'Browse & pick a test',
    body: 'Find a test from the Quizzes tab. You can filter by subject, difficulty, or proctoring mode.',
  },
  {
    icon: '📋',
    title: 'Read the instructions',
    body: 'Every test shows its question count, time limit, passing score, and any special rules before you start.',
  },
  {
    icon: '🎥',
    title: 'Grant permissions (if required)',
    body: "Strict-mode tests ask for camera and fullscreen access before the timer starts. Easy-mode tests usually don't need either.",
  },
  {
    icon: '✍️',
    title: 'Answer & navigate',
    body: 'Move between questions, bookmark ones to revisit later, and your answers save automatically as you go.',
  },
  {
    icon: '📤',
    title: 'Submit',
    body: 'Submit manually whenever you\u2019re ready, or let the timer submit automatically when time runs out.',
  },
  {
    icon: '🏆',
    title: 'View your result',
    body: 'Check your score and review your answers afterwards from the Results tab.',
  },
]

function StepCard({ step, index }) {
  return (
    <div className="glass-panel p-5 flex gap-4 items-start fade-up">
      <div className="w-10 h-10 rounded-full bg-white/[0.06] border border-white/10 flex items-center justify-center shrink-0 font-head font-bold text-white/70">
        {index + 1}
      </div>
      <div>
        <div className="font-head font-bold text-white/90 mb-1 flex items-center gap-2">
          <span><EmojiIcon value={step.icon} /></span> {step.title}
        </div>
        <p className="text-sm text-white/50 leading-relaxed">{step.body}</p>
      </div>
    </div>
  )
}

function ProctoringCard({ mode, badgeClass, title, tagline, points }) {
  return (
    <div className="glass-panel p-6 flex flex-col gap-4 fade-up">
      <div className="flex items-center justify-between">
        <h3 className="font-head font-bold text-lg text-white/90">{title}</h3>
        <span className={badgeClass}>{mode}</span>
      </div>
      <p className="text-sm text-white/45">{tagline}</p>
      <ul className="text-sm text-white/60 leading-relaxed list-disc pl-5 space-y-1.5">
        {points.map((point, i) => <li key={i}>{point}</li>)}
      </ul>
    </div>
  )
}

export default function MockExamGuide() {
  const router = useRouter()

  return (
    <div className="page-wrap max-w-[900px]">
      <div className="page-header fade-up">
        <h1 className="page-title">Mock Exam Guide</h1>
        <p className="page-sub">How a test works, and what Easy vs Strict proctoring means, before you take a real one</p>
      </div>

      <div className="grid gap-3 fade-up-1">
        {STEPS.map((step, i) => <StepCard key={step.title} step={step} index={i} />)}
      </div>

      <div className="mt-2">
        <h2 className="font-head font-bold text-lg text-white/90 mb-1 fade-up-2">Proctoring modes</h2>
        <p className="text-sm text-white/45 mb-4 fade-up-2">
          Each test uses one proctoring mode, set by the test creator. It controls what's checked while you're taking it.
        </p>
        <div className="grid sm:grid-cols-2 gap-4 fade-up-2">
          <ProctoringCard
            mode="Easy"
            badgeClass="badge-blue"
            title="Easy mode"
            tagline="Minimal friction — good for practice and low-stakes tests."
            points={[
              'No camera required',
              'No fullscreen requirement',
              "Switching tabs is logged, but won't auto-submit your test",
              'No multi-monitor, multi-face, or object detection',
            ]}
          />
          <ProctoringCard
            mode="Strict"
            badgeClass="badge-hard"
            title="Strict mode"
            tagline="Full integrity checks — used for formal or high-stakes tests."
            points={[
              'Camera and fullscreen are required to start',
              'Your face is checked against your enrolled photo',
              'Only a couple of tab switches are allowed before auto-submit',
              'A second monitor, extra faces in frame, or restricted objects can end your attempt',
            ]}
          />
        </div>
        <p className="text-xs text-white/30 mt-4 fade-up-2">
          A few tests use a custom mix of these settings instead of a preset — <span className="badge-gray">Custom</span> on the test card means it's a mix, not the standard Easy or Strict setup.
        </p>
      </div>

      <div className="flex flex-col sm:flex-row gap-2 mt-4 fade-up-3">
        <button className="btn btn-ghost" onClick={() => router.push('/dashboard')}>← Back to Dashboard</button>
        <button className="btn btn-primary flex-1" onClick={() => router.push('/quizzes')}>Browse Mock Tests →</button>
      </div>
    </div>
  )
}
