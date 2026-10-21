import { Routes, Route, Navigate, Outlet, useLocation } from 'react-router-dom'

import { AuthProvider, useAuth } from './context/AuthContext'
import { ToastProvider } from './context/ToastContext'
import { DataProvider } from './context/DataContext'

import Sidebar from './components/Sidebar'
import MobileHeader from './components/MobileHeader'
import BottomNav from './components/BottomNav'
import ErrorBoundary from './components/ErrorBoundary'
import { Loading } from './components/Shared'
import { TutorialProvider } from './components/tutorial/TutorialContext'
import TutorialOverlay from './components/tutorial/TutorialOverlay'
import { studentTutorialSteps } from './components/tutorial/studentTutorialSteps'
import { buildAdminTutorialSteps } from './components/tutorial/adminTutorialSteps'
import DocumentTitle from './components/DocumentTitle'

import Login from './pages/Login'
import Account from './pages/Account'
import UserDashboard from './pages/UserDashboard'
import Quizzes from './pages/Quizzes'
import MockExamGuide from './pages/MockExamGuide'
import Groups from './pages/Groups'
import TestInstructions from './pages/TestInstructions'
import TakeQuiz from './pages/TakeQuiz'
import Result from './pages/Result'
import Results from './pages/Results'
import SubmissionAck from './pages/SubmissionAck'
import LiveQuiz from './pages/LiveQuiz'
import PublicTakeQuiz from './pages/PublicTakeQuiz'
import GroupInvite from './pages/GroupInvite'

import AdminDashboard from './pages/admin/AdminDashboard'
import AdminQuizzes from './pages/admin/AdminQuizzes'
import AdminQuestionBank from './pages/admin/AdminQuestionBank'
import AdminQuestionSets from './pages/admin/AdminQuestionSets'
import AdminAiQuestions from './pages/admin/AdminAiQuestions'
import AdminAiChat from './pages/admin/AdminAiChat'
import AdminUsers from './pages/admin/AdminUsers'
import AdminLive from './pages/admin/AdminLive'
import AdminGrading from './pages/admin/AdminGrading'
import AdminResults from './pages/admin/AdminResults'
import AdminAnalytics from './pages/admin/AdminAnalytics'
import AdminGroups from './pages/admin/AdminGroups'
import AdminCourses from './pages/admin/AdminCourses'
import AdminOrganization from './pages/admin/AdminOrganization'
import AdminExams from './pages/admin/AdminExams'
import AdminPapers from './pages/admin/AdminPapers'
import AdminPaperBuilder from './pages/admin/AdminPaperBuilder'
import Register from './pages/Register'

function AppShell({ children }) {
  const location = useLocation()
  const { user } = useAuth()

  // Students and admins/managers get their own tour, each with its own
  // "already seen" flag (storageKey) so finishing one never silently
  // marks the other as seen -- see TutorialContext.jsx.
  const tutorialSteps = user?.is_admin ? buildAdminTutorialSteps(user) : studentTutorialSteps
  const tutorialStorageKey = user?.is_admin ? 'cm_admin_tutorial_seen_v1' : 'cm_student_tutorial_seen_v1'

  return (
    <TutorialProvider steps={tutorialSteps} autoStart={!!user} storageKey={tutorialStorageKey}>
    <div className="min-h-screen">
      <Sidebar />
      <MobileHeader />

      <main className="min-h-screen px-4 pt-4 pb-24 md:pl-[17.5rem] md:pr-4 md:pt-4 md:pb-4">
        {/* resetKey={location.pathname}: an error on one page shouldn't
            leave every later page navigation stuck showing the same
            fallback -- moving to a new route re-arms the boundary. */}
        <ErrorBoundary
          resetKey={location.pathname}
          fallback={
            <div className="glass-panel p-8 text-center max-w-lg mx-auto mt-12">
              <div className="text-3xl mb-3">⚠️</div>
              <h2 className="font-head font-bold mb-2">Something went wrong</h2>
              <p className="text-white/40 text-sm mb-6">
                This page hit an unexpected error. Try going back or reloading.
              </p>
              <button className="btn btn-primary" onClick={() => window.location.reload()}>Reload</button>
            </div>
          }
        >
          {children}
        </ErrorBoundary>
      </main>

      <BottomNav />
      {/* Renders nothing until autoStart fires (first login) or
          startTutorial() is called manually via the "Show tutorial"
          button in Account.jsx. Steps/storageKey above already pick the
          right tour for this user's role. */}
      <TutorialOverlay />
    </div>
    </TutorialProvider>
  )
}


function RequireAuth({ children, adminOnly = false }) {
  const { user, loading } = useAuth()
  const location = useLocation()

  if (loading) {
    return <Loading />
  }

  if (!user) {
    // Remember where they were headed (e.g. a shared live-quiz link) so
    // Login can send them back here instead of to the default dashboard.
    return <Navigate to="/login" replace state={{ from: location }} />
  }

  if (adminOnly && !user.is_admin) {
    return <Navigate to="/dashboard" replace />
  }

  return children
}

// Layout routes -- each renders AppShell (and therefore TutorialProvider)
// ONCE around an <Outlet/>, instead of every leaf route wrapping its own
// fresh <AppShell>{page}</AppShell> like before. That old per-route
// wrapping meant AppShell -- and everything inside it, including
// TutorialProvider's tour state -- fully unmounted and remounted on
// *every* navigation, which was also re-triggering the main onboarding
// tour's auto-start effect on every page visit instead of once per
// session. Routing through a shared layout keeps AppShell mounted across
// sibling route changes; only children swap via <Outlet/>.
//
// Two separate layout components (not one) because RequireAuth's
// adminOnly check differs -- a user and an admin/manager can never be
// authenticated as the same session anyway, so there's no benefit to
// merging them, and keeping them separate means a redirect out of the
// admin area (adminOnly failing) doesn't also tear down a real user's
// shell.
function AuthenticatedLayout() {
  return (
    <RequireAuth>
      <AppShell>
        <Outlet />
      </AppShell>
    </RequireAuth>
  )
}

function AdminLayout() {
  return (
    <RequireAuth adminOnly>
      <AppShell>
        <Outlet />
      </AppShell>
    </RequireAuth>
  )
}


function RootRedirect() {
  const { user, loading } = useAuth()

  if (loading) {
    return <Loading />
  }

  if (!user) {
    return <Navigate to="/login" replace />
  }

  return (
    <Navigate
      to={user.is_admin ? '/admin' : '/dashboard'}
      replace
    />
  )
}


export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <DataProvider>
          {/* Renders nothing -- keeps document.title in sync with the
              current route + signed-in user's org on every navigation. */}
          <DocumentTitle />
          <Routes>

            {/* ================= PUBLIC ================= */}

            <Route
              path="/login"
              element={<Login />}
            />
            <Route
              path="/register"
              element={<Register/>}
              />
            <Route
              path="/public/:slug"
              element={<PublicTakeQuiz />}
            />
            {/* Standalone (no RequireAuth/AppShell) -- GroupInvite.jsx has to
                work for someone with no account yet, not just logged-in
                users. It reads useAuth() itself and branches its own UI. */}
            <Route
              path="/groups/join/:token"
              element={<GroupInvite />}
            />

            {/* ================= USER ================= */}

            <Route element={<AuthenticatedLayout />}>

              <Route
                path="/dashboard"
                element={<UserDashboard />}
              />

              <Route
                path="/quizzes"
                element={<Quizzes />}
              />

              <Route
                path="/mock-exam"
                element={<MockExamGuide />}
              />

              <Route
                path="/quiz/:id"
                element={<TestInstructions />}
              />

              <Route
                path="/groups"
                element={<Groups />}
              />

              <Route
                path="/quiz/:id/take"
                element={<TakeQuiz />}
              />

              <Route
                path="/results/:id/submitted"
                element={<SubmissionAck />}
              />

              <Route
                path="/results"
                element={<Results />}
              />

              <Route
                path="/results/:id"
                element={<Result />}
              />

              <Route
                path="/live"
                element={<LiveQuiz />}
              />
              <Route
                path="/live/:code/:link_token"
                element={<LiveQuiz />}
              />

              <Route
                path="/account"
                element={<Account />}
              />

              {/* <Route
                path="/code"
                element={<CodeEditor/>}
              /> */}

            </Route>


            {/* ================= ADMIN ================= */}

            <Route element={<AdminLayout />}>

              <Route
                path="/admin"
                element={<AdminDashboard />}
              />

              <Route
                path="/admin/quizzes"
                element={<AdminQuizzes />}
              />
              <Route
                path="/admin/question-bank"
                element={<AdminQuestionBank />}
              />
              <Route
                path="/admin/question-sets"
                element={<AdminQuestionSets />}
              />
              <Route
                path="/admin/ai-questions"
                element={<AdminAiQuestions />}
              />
              <Route
                path="/admin/ai-chat"
                element={<AdminAiChat />}
              />
              <Route
                path="/admin/users"
                element={<AdminUsers />}
              />

              <Route
                path="/admin/live"
                element={<AdminLive />}
              />
              <Route
                path="/admin/results"
                element={<AdminResults />}
              />
              <Route
                path="/admin/analytics"
                element={<AdminAnalytics />}
              />
              <Route
                path="/admin/groups"
                element={<AdminGroups />}
              />

              <Route
                path="/admin/grading"
                element={<AdminGrading />}
              />

              <Route
                path="/admin/courses"
                element={<AdminCourses />}
              />

              <Route
                path="/admin/organization"
                element={<AdminOrganization />}
              />

              <Route
                path="/admin/exams"
                element={<AdminExams />}
              />

              <Route
                path="/admin/papers"
                element={<AdminPapers />}
              />

              <Route
                path="/admin/paper-builder"
                element={<AdminPaperBuilder />}
              />

            </Route>


            {/* ================= FALLBACK ================= */}

            <Route
              path="*"
              element={<RootRedirect />}
            />

          </Routes>
        </DataProvider>
      </ToastProvider>
    </AuthProvider>
  )
}
