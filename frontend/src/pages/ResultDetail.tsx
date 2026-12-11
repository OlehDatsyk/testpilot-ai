import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, Bug, CheckCircle2, Circle, Sparkles, Wand2, XCircle } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { ConfirmedLabel, ErrorState, HypothesisLabel, Spinner, StatusBadge } from "@/components/common";
import { Screenshot } from "@/components/Screenshot";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/overlay";
import { Alert, Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, PageHeader } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useMeta } from "@/lib/hooks";
import type { Analysis, Bug as BugType, ResultDetail as ResultData } from "@/lib/types";
import { cn, formatDate, formatDuration, humanize } from "@/lib/utils";

function AnalysisCard({ a }: { a: Analysis }) {
  const h = a.hypothesis;
  return (
    <Card className="border-warning/30">
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <HypothesisLabel source={a.source} />
          <Badge tone={h.confidence === "high" ? "green" : h.confidence === "medium" ? "blue" : "neutral"}>Confidence: {h.confidence}</Badge>
          <Badge>{humanize(h.category)}</Badge>
          <span className="text-xs text-muted-foreground">
            {a.source === "ai" ? `${a.provider} · ${a.model} · ` : ""}
            {formatDate(a.created_at)}
          </span>
        </div>
        <CardTitle className="mt-2">{h.summary}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {a.warnings.length > 0 && (
          <Alert tone="warning">
            <ul className="list-disc pl-4">
              {a.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </Alert>
        )}
        <div>
          <p className="text-xs font-medium text-muted-foreground">Possible root cause</p>
          <p className="whitespace-pre-line">{h.root_cause || "—"}</p>
        </div>
        {h.reproduction_steps.length > 0 && (
          <div>
            <p className="text-xs font-medium text-muted-foreground">Reproduction steps</p>
            <ol className="list-decimal pl-5">
              {h.reproduction_steps.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ol>
          </div>
        )}
        <div>
          <p className="text-xs font-medium text-muted-foreground">Suggested fix</p>
          <p className="whitespace-pre-line">{h.suggested_fix || "—"}</p>
        </div>
      </CardContent>
    </Card>
  );
}

const STEP_ICON = { passed: CheckCircle2, failed: XCircle, skipped: Circle } as const;

export default function ResultDetail() {
  const { resultId } = useParams();
  const { id, path, can, workspace } = useWorkspace();
  const meta = useMeta();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [zoom, setZoom] = useState<{ id: string; label: string } | null>(null);
  const res = useQuery({ queryKey: ["ws", id, "result", resultId], queryFn: () => api<ResultData>(path(`/results/${resultId}`)) });
  useDocumentTitle(res.data ? `${res.data.case_key} result` : "Result");
  const analyse = useMutation({
    mutationFn: (mode: "rules" | "ai") => api<Analysis>(path(`/results/${resultId}/analyse`), { body: { mode } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ws", id, "result", resultId] }),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const fileBug = useMutation({
    mutationFn: () =>
      api<BugType>(path(`/projects/${res.data!.project_id}/bugs/from-result`), { body: { result_id: resultId, analysis_id: res.data!.analyses[0]?.id ?? null } }),
    onSuccess: (bug) => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      toast.success(`${bug.key} created. Review and edit it before sharing.`);
      navigate(`/app/projects/${bug.project_id}/bugs/${bug.id}`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  if (res.isPending) return <Spinner />;
  if (res.isError) return <ErrorState error={res.error} retry={res.refetch} />;
  const r = res.data;
  const failed = r.status !== "passed" && r.status !== "skipped";
  const aiReady = Boolean(meta.data?.ai.configured && workspace.ai_enabled);
  return (
    <>
      {r.run && (
        <Link to={`/app/runs/${r.run_id}`} className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="size-4" /> {r.run.name}
        </Link>
      )}
      <PageHeader
        title={`${r.case_key} · ${r.case_title}`}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={r.status} /> {formatDuration(r.duration_ms)} · {formatDate(r.created_at)}
            {r.test_case_id && r.project_id && (
              <Link className="text-accent hover:underline" to={`/app/projects/${r.project_id}/cases/${r.test_case_id}`}>
                Open test case
              </Link>
            )}
          </span>
        }
        actions={
          failed &&
          can("member") && (
            <Button onClick={() => fileBug.mutate()} loading={fileBug.isPending}>
              <Bug /> Create bug report
            </Button>
          )
        }
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_24rem]">
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <div className="flex items-center gap-2">
                <CardTitle>What happened</CardTitle>
                <ConfirmedLabel />
              </div>
              <CardDescription>Recorded by the test runner. Nothing on this card is inferred.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-sm">
              {r.error_message && (
                <div>
                  <p className="text-xs font-medium text-muted-foreground">
                    {humanize(r.error_type || "error")}
                    {r.failed_step ? ` at step ${r.failed_step}` : ""}
                  </p>
                  <pre className="mt-1 whitespace-pre-wrap break-words rounded bg-danger/5 p-2 text-xs text-danger">{r.error_message}</pre>
                </div>
              )}
              <ol className="space-y-1">
                {r.step_log.map((s) => {
                  const Icon = STEP_ICON[s.status] ?? Circle;
                  return (
                    <li key={s.index} className={cn("flex gap-2 rounded px-2 py-1", s.status === "failed" && "bg-danger/5")}>
                      <Icon className={cn("mt-0.5 size-4 shrink-0", s.status === "passed" ? "text-success" : s.status === "failed" ? "text-danger" : "text-muted-foreground")} aria-label={s.status} />
                      <span className="min-w-0 flex-1">
                        <span className="text-xs text-muted-foreground">{s.index}.</span> {s.description || s.action}
                        <code className="ml-2 break-all text-xs text-muted-foreground">{s.detail}</code>
                        {s.note && <span className="ml-2 text-xs text-muted-foreground">({s.note})</span>}
                      </span>
                      {s.duration_ms !== undefined && <span className="text-xs tabular-nums text-muted-foreground">{formatDuration(s.duration_ms)}</span>}
                    </li>
                  );
                })}
              </ol>
              {r.final_url && (
                <p className="text-xs">
                  <span className="text-muted-foreground">Final URL:</span> <code className="break-all">{r.final_url}</code>
                </p>
              )}
              {r.blocked_requests.length > 0 && (
                <div>
                  <p className="flex items-center gap-1 text-xs font-medium text-warning">
                    <AlertTriangle className="size-3.5" /> Requests blocked by the network policy
                  </p>
                  <ul className="mt-1 space-y-0.5 text-xs">
                    {r.blocked_requests.map((b) => (
                      <li key={b} className="break-all font-mono">
                        {b}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {r.console_log.length > 0 && (
                <details>
                  <summary className="cursor-pointer text-xs font-medium text-muted-foreground">Browser console ({r.console_log.length})</summary>
                  <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs">
                    {r.console_log.map((c) => `[${c.type}] ${c.text}`).join("\n")}
                  </pre>
                </details>
              )}
            </CardContent>
          </Card>
          {failed && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-lg font-semibold">Failure analysis</h2>
                {can("member") && (
                  <div className="flex gap-2">
                    <Button variant="outline" onClick={() => analyse.mutate("rules")} loading={analyse.isPending && analyse.variables === "rules"}>
                      <Wand2 /> Analyse with rules
                    </Button>
                    <Button
                      onClick={() => analyse.mutate("ai")}
                      loading={analyse.isPending && analyse.variables === "ai"}
                      disabled={!aiReady}
                      title={aiReady ? "Sends this result's recorded evidence (no secrets, no screenshots) to the AI provider" : meta.data?.ai.message}
                    >
                      <Sparkles /> Analyse with AI
                    </Button>
                  </div>
                )}
              </div>
              <p className="text-sm text-muted-foreground">Analyses are hypotheses built from the evidence above. They can be wrong; check them against the screenshot and log.</p>
              {r.analyses.length === 0 ? (
                <p className="rounded-lg border border-dashed border-input p-6 text-center text-sm text-muted-foreground">No analysis yet.</p>
              ) : (
                r.analyses.map((a) => <AnalysisCard key={a.id} a={a} />)
              )}
            </div>
          )}
        </div>
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Screenshots</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {r.screenshots.length === 0 ? (
                <p className="text-sm text-muted-foreground">{failed ? "No screenshot could be taken." : "Screenshots are taken on failure or by a screenshot step."}</p>
              ) : (
                r.screenshots.map((s) => (
                  <figure key={s.id}>
                    <Screenshot artifactId={s.id} label={s.label} onOpen={() => setZoom(s)} />
                    <figcaption className="mt-1 text-xs text-muted-foreground">{s.label}</figcaption>
                  </figure>
                ))
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>History of this test</CardTitle>
            </CardHeader>
            <CardContent>
              <ul className="space-y-1 text-sm">
                {r.history.map((h) => (
                  <li key={h.id}>
                    <Link to={`/app/results/${h.id}`} className={cn("flex items-center justify-between gap-2 rounded px-1 py-0.5 hover:bg-muted", h.id === r.id && "bg-muted")}>
                      <StatusBadge status={h.status} />
                      <span className="text-xs text-muted-foreground">{formatDate(h.created_at)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
      </div>
      {zoom && (
        <Dialog open onOpenChange={(o) => !o && setZoom(null)}>
          <DialogContent title={zoom.label} className="max-w-5xl">
            <Screenshot artifactId={zoom.id} label={zoom.label} />
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
