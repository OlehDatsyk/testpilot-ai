import { useQuery } from "@tanstack/react-query";
import { FolderKanban } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ErrorState, RunBar, Spinner, Stat, StatusBadge } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle, EmptyState, PageHeader, Select } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useProjects } from "@/lib/hooks";
import type { Dashboard as DashboardData } from "@/lib/types";
import { formatDuration, formatNumber, formatPercent, timeAgo } from "@/lib/utils";

function TrendChart({ data }: { data: DashboardData["trend"] }) {
  const rows = data.map((d) => ({ ...d, label: new Date(`${d.date}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" }) }));
  return (
    <div className="h-64" role="img" aria-label="Results per day for the last 14 days">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
          <CartesianGrid vertical={false} stroke="var(--chart-grid)" />
          <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={12} stroke="var(--muted-foreground)" interval="preserveStartEnd" />
          <YAxis allowDecimals={false} tickLine={false} axisLine={false} fontSize={12} stroke="var(--muted-foreground)" />
          <Tooltip
            cursor={{ fill: "var(--muted)" }}
            contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8, fontSize: 12, color: "var(--foreground)" }}
          />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Bar dataKey="passed" name="Passed" stackId="r" fill="var(--success)" />
          <Bar dataKey="failed" name="Failed" stackId="r" fill="var(--danger)" />
          <Bar dataKey="errored" name="Error / timed out" stackId="r" fill="var(--warning)" radius={[3, 3, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export default function Dashboard() {
  useDocumentTitle("Dashboard");
  const { id, path } = useWorkspace();
  const projects = useProjects();
  const [projectId, setProjectId] = useState("");
  const [days, setDays] = useState(30);
  const params = new URLSearchParams({ days: String(days), ...(projectId ? { project_id: projectId } : {}) });
  const dash = useQuery({
    queryKey: ["ws", id, "dashboard", projectId, days],
    queryFn: () => api<DashboardData>(path(`/dashboard?${params}`)),
    refetchInterval: 10_000,
  });

  if (projects.data && projects.data.length === 0) {
    return (
      <>
        <PageHeader title="Dashboard" />
        <EmptyState
          icon={<FolderKanban />}
          title="No projects yet"
          description="Create a project, or start with the Demo Shop sample to see a real run with a real failure."
          action={
            <Button asChild>
              <Link to="/app/projects">Go to projects</Link>
            </Button>
          }
        />
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Every figure comes from recorded test results."
        actions={
          <>
            <Select aria-label="Project" value={projectId} onChange={(e) => setProjectId(e.target.value)} className="w-48">
              <option value="">All projects</option>
              {projects.data?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </Select>
            <Select aria-label="Period" value={days} onChange={(e) => setDays(Number(e.target.value))} className="w-36">
              <option value={7}>Last 7 days</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
            </Select>
          </>
        }
      />
      {dash.isPending ? (
        <Spinner />
      ) : dash.isError ? (
        <ErrorState error={dash.error} retry={dash.refetch} />
      ) : (
        <div className="space-y-6">
          <Card>
            <CardContent className="grid grid-cols-2 gap-6 pt-6 sm:grid-cols-3 lg:grid-cols-6">
              <Stat label="Test cases" value={formatNumber(dash.data.cases.total)} hint={`${formatNumber(dash.data.cases.automated)} automated`} />
              <Stat label="Passed" value={formatNumber(dash.data.results.passed)} tone="success" hint={`in ${dash.data.window_days} days`} />
              <Stat label="Failed" value={formatNumber(dash.data.results.failed)} tone={dash.data.results.failed ? "danger" : undefined} />
              <Stat
                label="Errors / skipped"
                value={`${formatNumber(dash.data.results.errored)} / ${formatNumber(dash.data.results.skipped)}`}
                tone={dash.data.results.errored ? "warning" : undefined}
              />
              <Stat label="Pass rate" value={formatPercent(dash.data.results.pass_rate)} hint="passed ÷ executed (skipped excluded)" />
              <Stat label="Average test time" value={formatDuration(dash.data.results.avg_test_ms)} hint={`${formatNumber(dash.data.runs.count)} runs`} />
            </CardContent>
          </Card>
          <div className="grid gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader>
                <CardTitle>Results per day</CardTitle>
                <CardDescription>Last 14 days</CardDescription>
              </CardHeader>
              <CardContent>
                {dash.data.results.total === 0 ? <p className="py-16 text-center text-sm text-muted-foreground">No test has run yet.</p> : <TrendChart data={dash.data.trend} />}
              </CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle>Most frequent failures</CardTitle>
                <CardDescription>
                  {dash.data.open_bugs} open bug report{dash.data.open_bugs === 1 ? "" : "s"}
                </CardDescription>
              </CardHeader>
              <CardContent>
                {dash.data.top_failures.length === 0 ? (
                  <p className="py-8 text-center text-sm text-muted-foreground">No failures in this period.</p>
                ) : (
                  <ul className="divide-y divide-border text-sm">
                    {dash.data.top_failures.map((f) => (
                      <li key={f.key + f.title} className="flex items-center justify-between gap-3 py-2">
                        <span className="min-w-0">
                          <span className="font-mono text-xs text-muted-foreground">{f.key}</span> <span className="truncate">{f.title}</span>
                        </span>
                        <span className="shrink-0 tabular-nums text-danger">{f.failures}×</span>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </div>
          <Card>
            <CardHeader>
              <CardTitle>Recent runs</CardTitle>
            </CardHeader>
            <CardContent>
              {dash.data.recent_runs.length === 0 ? (
                <p className="py-8 text-center text-sm text-muted-foreground">No runs yet. Open a project and start a run.</p>
              ) : (
                <ul className="divide-y divide-border">
                  {dash.data.recent_runs.map((r) => (
                    <li key={r.id} className="grid items-center gap-3 py-3 text-sm sm:grid-cols-[1fr_10rem_8rem_7rem]">
                      <Link to={`/app/runs/${r.id}`} className="min-w-0 hover:underline">
                        <span className="block truncate font-medium">{r.name}</span>
                        <span className="block truncate text-xs text-muted-foreground">
                          {r.project_name} · {r.environment_name} · {timeAgo(r.created_at)}
                        </span>
                      </Link>
                      <RunBar {...r} />
                      <span className="tabular-nums text-muted-foreground">
                        {r.passed}/{r.total} passed
                      </span>
                      <StatusBadge status={r.status} />
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </>
  );
}
