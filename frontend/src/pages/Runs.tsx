import { useQuery } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ErrorState, Pagination, RunBar, Spinner, StatusBadge } from "@/components/common";
import { StartRunDialog } from "@/components/StartRunDialog";
import { Button } from "@/components/ui/button";
import { Card, EmptyState, PageHeader, Select } from "@/components/ui/primitives";
import { api } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { isActive, useDocumentTitle, useProject, useProjectId } from "@/lib/hooks";
import type { Run } from "@/lib/types";
import { formatDate, formatDuration, formatPercent } from "@/lib/utils";

const LIMIT = 30;

export default function Runs() {
  const projectId = useProjectId();
  const project = useProject(projectId);
  useDocumentTitle(`Runs · ${project.data?.name ?? ""}`);
  const { id, path, can } = useWorkspace();
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [starting, setStarting] = useState(false);
  const runs = useQuery({
    queryKey: ["ws", id, "project", projectId, "runs", status, offset],
    queryFn: () => api<{ total: number; items: Run[] }>(path(`/projects/${projectId}/runs?limit=${LIMIT}&offset=${offset}${status ? `&status=${status}` : ""}`)),
    refetchInterval: (q) => (q.state.data?.items.some((r) => isActive(r.status)) ? 2000 : false),
  });
  return (
    <>
      <PageHeader
        title="Runs"
        description="Every run of this project, newest first. Open one to watch it live or inspect its results."
        actions={
          <>
            <Select
              aria-label="Filter by status"
              className="w-40"
              value={status}
              onChange={(e) => {
                setStatus(e.target.value);
                setOffset(0);
              }}
            >
              <option value="">All statuses</option>
              <option value="running">Running</option>
              <option value="queued">Queued</option>
              <option value="passed">Passed</option>
              <option value="failed">Failed</option>
              <option value="error">Error</option>
              <option value="timed_out">Timed out</option>
              <option value="cancelled">Cancelled</option>
            </Select>
            {can("member") && (
              <Button onClick={() => setStarting(true)}>
                <Play /> Start run
              </Button>
            )}
          </>
        }
      />
      {runs.isPending ? (
        <Spinner />
      ) : runs.isError ? (
        <ErrorState error={runs.error} retry={runs.refetch} />
      ) : runs.data.items.length === 0 ? (
        <EmptyState icon={<Play />} title="No runs yet" description="Start a run of a suite, or select test cases in the library and run them." />
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2 font-medium">Run</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="w-48 px-4 py-2 font-medium">Results</th>
                <th className="px-4 py-2 font-medium">Pass rate</th>
                <th className="px-4 py-2 font-medium">Duration</th>
                <th className="px-4 py-2 font-medium">Started</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {runs.data.items.map((r) => (
                <tr key={r.id} className="hover:bg-muted/50">
                  <td className="px-4 py-2">
                    <Link to={`/app/runs/${r.id}`} className="font-medium hover:underline">
                      {r.name}
                    </Link>
                    <p className="text-xs text-muted-foreground">
                      {r.environment_name} · {r.browser}
                    </p>
                  </td>
                  <td className="px-4 py-2">
                    <StatusBadge status={r.status} />
                  </td>
                  <td className="px-4 py-2">
                    <RunBar {...r} />
                    <p className="mt-1 text-xs tabular-nums text-muted-foreground">
                      {r.passed} passed · {r.failed} failed · {r.errored} errors · {r.skipped} skipped
                    </p>
                  </td>
                  <td className="px-4 py-2 tabular-nums">{formatPercent(r.pass_rate)}</td>
                  <td className="px-4 py-2 tabular-nums">{formatDuration(r.duration_ms)}</td>
                  <td className="px-4 py-2 text-muted-foreground">{formatDate(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="px-4 pb-3">
            <Pagination total={runs.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </div>
        </Card>
      )}
      {starting && <StartRunDialog projectId={projectId} open={starting} onOpenChange={setStarting} />}
    </>
  );
}
