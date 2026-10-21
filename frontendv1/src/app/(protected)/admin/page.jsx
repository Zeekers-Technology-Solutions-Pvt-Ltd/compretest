'use client'

import { useEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { useData } from '../../../context/DataContext'
import { useAuth } from '../../../context/AuthContext'
import { api } from '../../../api'
import { Loading } from '../../../components/Shared'
import TourButton from '../../../components/tutorial/TourButton'
import { adminDashboardTutorialSteps } from '../../../components/tutorial/adminDashboardTutorialSteps'

function StatCard({ label, value, sub, color, icon, delay = 0 }) {
  return (
    <div className="stat-card fade-up" style={{ animationDelay: `${delay}s`, borderLeft: `3px solid ${color || 'var(--accent)'}` }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div className="stat-label">{label}</div>
          <div className="stat-value" style={{ color: color || 'var(--text)' }}>{value}</div>
          <div className="stat-sub">{sub}</div>
        </div>
        <div style={{ fontSize: '1.5rem', opacity: 0.5 }}>{icon}</div>
      </div>
    </div>
  )
}

export default function AdminDashboard() {
  const { token }   = useAuth()
  const router    = useRouter()
  const { adminStats, adminQuizzes } = useData()
  const [detectorStatus, setDetectorStatus] = useState(null)
  const intervalRef = useRef(null)

  useEffect(() => {
    adminStats.load()
    adminQuizzes.load()
    api.proctoringDetectorStatus(token).then(setDetectorStatus).catch(() => setDetectorStatus({ ready: false, missing: ['Unable to check'] }))
  }, [])

  // Only refresh lightweight stats counter periodically
  useEffect(() => {
    intervalRef.current = setInterval(() => adminStats.refresh(), 20_000)
    return () => clearInterval(intervalRef.current)
  }, [])

  const stats     = adminStats.data
  const firstLoad = adminStats.data === null && adminStats.loading
  if (firstLoad) return <Loading />

  const quickActions = [
    { icon: '📋', label: 'Manage Quizzes', sub: 'Create, edit & delete quizzes', to: '/admin/quizzes' },
    { icon: '📝', label: 'Grading Queue',  sub: `${stats?.grading_pending ?? 0} essay answer(s) awaiting review`, to: '/admin/grading' },
    { icon: '👥', label: 'View Users',     sub: 'Browse all registered users',   to: '/admin/users'   },
    { icon: '📡', label: 'Live Monitor',   sub: 'Watch quiz activity in real time', to: '/admin/monitor' },
  ]

  const statusItems = [
    { label: 'API Server',       status: 'Online',    ok: true },
    { label: 'Database',         status: 'Connected', ok: true },
    { label: 'WebSocket',        status: 'Active',    ok: true },
    { label: 'Camera Detector',  status: detectorStatus == null ? 'Checking…' : detectorStatus.ready ? 'Ready' : `Setup needed${detectorStatus.missing?.length ? `: ${detectorStatus.missing.join(', ')}` : ''}`, ok: !!detectorStatus?.ready },
    { label: 'Live Test Takers', status: `${stats?.live_takers ?? 0} active`, ok: true },
  ]

  return (
    <div className="page-wrap">
      <div className="page-header fade-up flex justify-between items-start gap-3">
        <div>
          <h1 className="page-title">Admin Dashboard</h1>
          <p className="page-sub">Platform overview — stats refresh every 20 s</p>
        </div>
        <TourButton steps={adminDashboardTutorialSteps} storageKey="cm_admin_dashboard_tour_seen_v1" />
      </div>

      <div className="stats-grid" data-tutorial-id="dashboard-stats" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', marginBottom: '2rem' }}>
        <StatCard label="Total Users"    value={stats?.total_users    ?? '—'} sub="Registered accounts" icon="👥" color="var(--blue)"    delay={0}    />
        <StatCard label="Total Quizzes"  value={stats?.total_quizzes  ?? '—'} sub="Created quizzes"     icon="📋" color="var(--accent)"  delay={0.05} />
        <StatCard label="Live Right Now" value={stats?.live_takers    ?? 0}   sub="Currently testing"   icon="📡" color="var(--yellow)"  delay={0.1}  />
        <StatCard label="Total Attempts" value={stats?.total_attempts ?? '—'} sub="All submissions"     icon="✅" color="var(--accent2)" delay={0.15} />
        <StatCard label="Grading Pending" value={stats?.grading_pending ?? 0} sub="Essay answers to review" icon="📝" color="var(--yellow)" delay={0.2} />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">
        <div className="card fade-up-1" data-tutorial-id="dashboard-quick-actions">
          <div style={{ fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '1rem', marginBottom: '1.25rem' }}>Quick Actions</div>

          {/* Mobile: icon-only, single scrollable row -- the full label+sub
              list below runs too tall stacked on a phone. */}
          <div className="flex md:hidden gap-2.5 overflow-x-auto pb-1 -mx-1 px-1">
            {quickActions.map(item => (
              <button
                key={item.to}
                onClick={() => router.push(item.to)}
                title={item.label}
                aria-label={item.label}
                className="shrink-0 w-14 h-14 rounded-2xl flex items-center justify-center text-xl transition-colors duration-150 active:scale-95"
                style={{ background: 'var(--bg3)', border: '1px solid var(--border)' }}
              >
                {item.icon}
              </button>
            ))}
          </div>

          {/* Desktop: full list with label + sub-copy + arrow */}
          <div className="hidden md:flex flex-col gap-2.5">
            {quickActions.map(item => (
              <button key={item.to} onClick={() => router.push(item.to)}
                style={{
                  display: 'flex', alignItems: 'center', gap: '0.875rem',
                  padding: '0.875rem 1rem', background: 'var(--bg3)',
                  border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)',
                  cursor: 'pointer', textAlign: 'left', width: '100%',
                  transition: 'all var(--transition)', color: 'var(--text)',
                }}
                onMouseEnter={e => { e.currentTarget.style.borderColor = 'var(--border2)'; e.currentTarget.style.background = 'var(--card2)' }}
                onMouseLeave={e => { e.currentTarget.style.borderColor = 'var(--border)';  e.currentTarget.style.background = 'var(--bg3)'  }}
              >
                <span style={{ fontSize: '1.25rem' }}>{item.icon}</span>
                <div>
                  <div style={{ fontWeight: 600, fontSize: '0.875rem' }}>{item.label}</div>
                  <div style={{ color: 'var(--text3)', fontSize: '0.75rem' }}>{item.sub}</div>
                </div>
                <span style={{ marginLeft: 'auto', color: 'var(--text3)' }}>→</span>
              </button>
            ))}
          </div>
        </div>

        <div className="card fade-up-2" data-tutorial-id="dashboard-status">
          <div style={{ fontFamily: 'var(--font-head)', fontWeight: 700, fontSize: '1rem', marginBottom: '1.25rem' }}>Platform Status</div>

          {/* Mobile: small rectangle chips, 2-up grid -- compact vs the
              full-width label/pill rows below which run long stacked. */}
          <div className="grid grid-cols-2 gap-2 md:hidden">
            {statusItems.map(s => (
              <div key={s.label} className="rounded-xl px-3 py-2 flex flex-col gap-1 min-w-0" style={{ background: 'var(--bg3)', border: '1px solid var(--border)' }}>
                <span className="text-[0.63rem] uppercase tracking-wide truncate" style={{ color: 'var(--text3)' }}>{s.label}</span>
                <span className="text-xs font-semibold truncate" style={{ color: s.ok ? 'var(--accent2)' : 'var(--red)' }}>● {s.status}</span>
              </div>
            ))}
          </div>

          {/* Desktop: full label + status-pill rows */}
          <div className="hidden md:flex flex-col gap-4">
            {statusItems.map(s => (
              <div key={s.label} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.875rem' }}>
                <span style={{ color: 'var(--text2)' }}>{s.label}</span>
                <span style={{
                  padding: '0.2rem 0.625rem', borderRadius: 999,
                  fontSize: '0.72rem', fontWeight: 600,
                  background: s.ok ? 'rgba(52,211,153,0.1)' : 'var(--red-dim)',
                  color: s.ok ? 'var(--accent2)' : 'var(--red)',
                }}>● {s.status}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
