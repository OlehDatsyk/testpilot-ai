import { Loader2 } from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router";
import AppShell from "@/components/AppShell";
import { useAuth } from "@/lib/auth";
import { LoginPage, RegisterPage } from "@/pages/Auth";
import Landing from "@/pages/Landing";
import NotFound from "@/pages/NotFound";

const Dashboard = lazy(() => import("@/pages/Dashboard"));
const Projects = lazy(() => import("@/pages/Projects"));
const Requirements = lazy(() => import("@/pages/Requirements"));
const Cases = lazy(() => import("@/pages/Cases"));
const CaseEditor = lazy(() => import("@/pages/CaseEditor"));
const Suites = lazy(() => import("@/pages/Suites"));
const Environments = lazy(() => import("@/pages/Environments"));
const Runs = lazy(() => import("@/pages/Runs"));
const RunMonitor = lazy(() => import("@/pages/RunMonitor"));
const ResultDetail = lazy(() => import("@/pages/ResultDetail"));
const Bugs = lazy(() => import("@/pages/Bugs"));
const BugDetail = lazy(() => import("@/pages/BugDetail"));
const Settings = lazy(() => import("@/pages/Settings"));

function FullPageSpinner() {
  return (
    <div className="flex min-h-[50vh] items-center justify-center" role="status" aria-label="Loading">
      <Loader2 className="size-6 animate-spin text-muted-foreground" />
    </div>
  );
}

function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "loading") return <FullPageSpinner />;
  if (status === "anonymous") return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />;
  return <>{children}</>;
}

function GuestOnly({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  if (status === "loading") return <FullPageSpinner />;
  if (status === "authenticated") return <Navigate to="/app" replace />;
  return <>{children}</>;
}

export default function App() {
  return (
    <Suspense fallback={<FullPageSpinner />}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<GuestOnly><LoginPage /></GuestOnly>} />
        <Route path="/register" element={<GuestOnly><RegisterPage /></GuestOnly>} />
        <Route
          path="/app"
          element={
            <RequireAuth>
              <AppShell />
            </RequireAuth>
          }
        >
          <Route index element={<Dashboard />} />
          <Route path="projects" element={<Projects />} />
          <Route path="projects/:projectId" element={<Navigate to="cases" replace />} />
          <Route path="projects/:projectId/requirements" element={<Requirements />} />
          <Route path="projects/:projectId/cases" element={<Cases />} />
          <Route path="projects/:projectId/cases/new" element={<CaseEditor />} />
          <Route path="projects/:projectId/cases/:caseId" element={<CaseEditor />} />
          <Route path="projects/:projectId/suites" element={<Suites />} />
          <Route path="projects/:projectId/environments" element={<Environments />} />
          <Route path="projects/:projectId/runs" element={<Runs />} />
          <Route path="projects/:projectId/bugs" element={<Bugs />} />
          <Route path="projects/:projectId/bugs/:bugId" element={<BugDetail />} />
          <Route path="runs/:runId" element={<RunMonitor />} />
          <Route path="results/:resultId" element={<ResultDetail />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<NotFound inApp />} />
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
    </Suspense>
  );
}
