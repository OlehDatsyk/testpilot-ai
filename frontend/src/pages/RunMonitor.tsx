import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Ban, Loader2, RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { ErrorState, RunBar, Spinner, Stat, StatusBadge } from "@/components/common";
import { StartRunDialog } from "@/components/StartRunDialog";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/overlay";
import { Alert, Card, CardContent, CardHeader, CardTitle, PageHeader } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { isActive, useDocumentTitle, useRun } from "@/lib/hooks";
import { formatDate, formatDuration, formatPercent } from "@/lib/utils";

export default function RunMonitor() {
  const { runId } = useParams();
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const run = useRun(runId);
  useDocumentTitle(run.data ? `Run · ${run.data.name}` : "Run");
  const [rerun, setRerun] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const cancel = useMutation({
    mutationFn: () => api(path(`/runs/${runId}/cancel`), { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id, "run", runId] });
      toast.success("Cancelling the run");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(path(`/runs/${runId}`), { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      toast.success("Run deleted");
      navigate(run.data ? `/app/projects/${run.data.project_id}/runs` : "/app");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (run.isPending) return <Spinner />;
  if (run.isError) return <ErrorState error={run.error} retry={run.refetch} />;
  const r = run.data;
  const live = isActive(r.status);
  const done = new Set(r.results.map((x) => x.case_key));
  const pending = r.cases.filter((c) => !done.has(c.key));
  return (
    <>
      <Link to={`/app/projects/${r.project_id}/runs`} className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> All runs
      </Link>
      <PageHeader
        title={r.name}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={r.status} /> {r.environment_name} · {r.browser} · started {formatDate(r.created_at)}
          </span>
        }
        actions={
          can("member") && (
            <>
              {live ? (
                <Button variant="outline" onClick={() => cancel.mutate()} loading={cancel.isPending} disabled={r.cancel_requested}>
                  <Ban /> {r.cancel_requested ? "Cancelling…" : "Cancel run"}
                </Button>
              ) : (
                <>
                  {r.suite_id && (
                    <Button variant="outline" onClick={() => setRerun(true)}>
                      <RotateCcw /> Run again
                    </Button>
                  )}
                  <Button variant="ghost" size="icon" onClick={() => setDeleting(true)} aria-label="Delete run">
                    <Trash2 />
                  </Button>
                </>
              )}
            </>
          )
        }
      />
      <div className="space-y-6">
        <Card>
          <CardContent className="space-y-4 pt-6">
            {live && (
              <p className="flex items-center gap-2 text-sm">
                <Loader2 className="size-4 animate-spin text-accent" aria-hidden /> {r.stage}
              </p>
            )}
            <RunBar {...r} />
            <div className="grid grid-cols-2 gap-6 sm:grid-cols-3 lg:grid-cols-6">
              <Stat label="Completed" value={`${r.completed} / ${r.total}`} />
              <Stat label="Passed" value={r.passed} tone="success" />
              <Stat label="Failed" value={r.failed} tone={r.failed ? "danger" : undefined} />
              <Stat label="Errors" value={r.errored} tone={r.errored ? "warning" : undefined} hint="runner could not finish the test" />
              <Stat label="Skipped" value={r.skipped} />
              <Stat label="Pass rate" value={formatPercent(r.pass_rate)} hint={r.duration_ms ? `in ${formatDuration(r.duration_ms)}` : undefined} />
            </div>
            {r.error && (
              <Alert tone="error" title="Run problem">
                {r.error}
              </Alert>
            )}
            {r.runner_log.length > 0 && (
              <details className="text-xs text-muted-foreground">
                <summary className="cursor-pointer">Runner log</summary>
                <pre className="mt-2 whitespace-pre-wrap rounded bg-muted p-2">{r.runner_log.join("\n")}</pre>
              </details>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Test results</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="divide-y divide-border">
              {r.results.map((res) => (
                <li key={res.id}>
                  <Link to={`/app/results/${res.id}`} className="grid gap-2 py-2.5 text-sm hover:bg-muted/50 sm:grid-cols-[7rem_1fr_6rem]">
                    <StatusBadge status={res.status} />
                    <span className="min-w-0">
                      <span className="mr-2 font-mono text-xs text-muted-foreground">{res.case_key}</span>
                      <span className="font-medium">{res.case_title}</span>
                      {res.error_message && <span className="mt-0.5 block truncate text-xs text-danger">{res.error_message.split("\n")[0]}</span>}
                    </span>
                    <span className="text-right tabular-nums text-muted-foreground">{formatDuration(res.duration_ms)}</span>
                  </Link>
                </li>
              ))}
              {pending.map((c) => (
                <li key={c.key} className="grid gap-2 py-2.5 text-sm text-muted-foreground sm:grid-cols-[7rem_1fr_6rem]">
                  <StatusBadge status={live ? "queued" : "skipped"} />
                  <span>
                    <span className="mr-2 font-mono text-xs">{c.key}</span>
                    {c.title}
                  </span>
                  <span />
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>
      {rerun && r.suite_id && <StartRunDialog projectId={r.project_id} suiteId={r.suite_id} open={rerun} onOpenChange={setRerun} />}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title="Delete this run?"
        description="Its results and screenshots are deleted. Bug reports created from it are kept."
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
      />
    </>
  );
}
