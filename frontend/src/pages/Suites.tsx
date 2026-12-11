import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Layers, Play, Plus, Save, Search, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ErrorState, PriorityBadge, Spinner, StatusBadge } from "@/components/common";
import { StartRunDialog } from "@/components/StartRunDialog";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/overlay";
import { Badge, Card, CardContent, CardHeader, CardTitle, EmptyState, Field, Input, PageHeader, Textarea } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useProject, useProjectId, useSuites } from "@/lib/hooks";
import type { CaseList, Suite, TestCase } from "@/lib/types";
import { cn, pluralize } from "@/lib/utils";

function runnable(c: TestCase): string | null {
  if (c.status === "deprecated") return "deprecated";
  if (!c.automation) return "manual";
  if (!c.automation_reviewed) return "needs review";
  return null;
}

function SuiteBuilder({ suite, cases, onDone }: { suite: Suite | null; cases: TestCase[]; onDone: (s: Suite | null) => void }) {
  const projectId = useProjectId();
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const [name, setName] = useState(suite?.name ?? "");
  const [description, setDescription] = useState(suite?.description ?? "");
  const [ids, setIds] = useState<string[]>(suite?.case_ids ?? []);
  const [filter, setFilter] = useState("");
  const [running, setRunning] = useState(false);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => {
    setName(suite?.name ?? "");
    setDescription(suite?.description ?? "");
    setIds(suite?.case_ids ?? []);
  }, [suite]);
  const byId = new Map(cases.map((c) => [c.id, c]));
  const chosen = ids.map((i) => byId.get(i)).filter((c): c is TestCase => Boolean(c));
  const available = cases.filter((c) => !ids.includes(c.id) && `${c.key} ${c.title} ${c.tags.join(" ")}`.toLowerCase().includes(filter.toLowerCase()));
  const dirty = !suite || name !== suite.name || description !== suite.description || ids.join() !== suite.case_ids.join();
  const save = useMutation({
    mutationFn: () =>
      suite
        ? api<Suite>(path(`/projects/${projectId}/suites/${suite.id}`), { method: "PATCH", body: { name, description, case_ids: ids } })
        : api<Suite>(path(`/projects/${projectId}/suites`), { body: { name, description, case_ids: ids } }),
    onSuccess: (s) => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId, "suites"] });
      toast.success(suite ? "Suite saved" : "Suite created");
      onDone(s);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(path(`/projects/${projectId}/suites/${suite!.id}`), { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId, "suites"] });
      toast.success("Suite deleted");
      onDone(null);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const move = (i: number, by: number) => {
    const j = i + by;
    if (j < 0 || j >= ids.length) return;
    const next = [...ids];
    [next[i], next[j]] = [next[j], next[i]];
    setIds(next);
  };
  const member = can("member");
  const blocked = chosen.filter((c) => runnable(c));
  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="grid gap-4 pt-6 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <Field label="Suite name" htmlFor="suite-name">
            <Input id="suite-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} disabled={!member} />
          </Field>
          <Field label="Description" htmlFor="suite-desc">
            <Textarea id="suite-desc" rows={1} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} disabled={!member} />
          </Field>
          {member && (
            <div className="flex gap-2">
              {suite && (
                <>
                  <Button variant="outline" onClick={() => setRunning(true)} disabled={dirty || chosen.length === 0} title={dirty ? "Save first" : undefined}>
                    <Play /> Run
                  </Button>
                  <Button variant="ghost" size="icon" onClick={() => setDeleting(true)} aria-label="Delete suite">
                    <Trash2 />
                  </Button>
                </>
              )}
              <Button onClick={() => save.mutate()} loading={save.isPending} disabled={!name.trim() || !dirty}>
                <Save /> Save
              </Button>
            </div>
          )}
        </CardContent>
      </Card>
      {blocked.length > 0 && (
        <p className="text-sm text-warning">
          {pluralize(blocked.length, "case")} in this suite cannot run yet (manual, deprecated or awaiting review). A run of the suite is refused until they are fixed or removed.
        </p>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>In this suite ({chosen.length})</CardTitle>
          </CardHeader>
          <CardContent>
            {chosen.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted-foreground">Add test cases from the list.</p>
            ) : (
              <ol className="space-y-1">
                {chosen.map((c, i) => (
                  <li key={c.id} className="flex items-center gap-2 rounded-md border border-border px-2 py-1.5 text-sm">
                    <span className="w-5 text-right text-xs tabular-nums text-muted-foreground">{i + 1}</span>
                    <span className="font-mono text-xs text-muted-foreground">{c.key}</span>
                    <span className="min-w-0 flex-1 truncate">{c.title}</span>
                    {runnable(c) && <Badge tone="amber">{runnable(c)}</Badge>}
                    {member && (
                      <>
                        <Button size="icon" variant="ghost" className="size-7" onClick={() => move(i, -1)} disabled={i === 0} aria-label={`Move ${c.key} up`}>
                          <ArrowUp />
                        </Button>
                        <Button size="icon" variant="ghost" className="size-7" onClick={() => move(i, 1)} disabled={i === chosen.length - 1} aria-label={`Move ${c.key} down`}>
                          <ArrowDown />
                        </Button>
                        <Button size="icon" variant="ghost" className="size-7" onClick={() => setIds(ids.filter((x) => x !== c.id))} aria-label={`Remove ${c.key}`}>
                          <X />
                        </Button>
                      </>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between gap-2">
              <CardTitle>Available test cases</CardTitle>
              {member && available.length > 0 && (
                <Button size="sm" variant="outline" onClick={() => setIds([...ids, ...available.filter((c) => !runnable(c)).map((c) => c.id)])}>
                  Add all runnable
                </Button>
              )}
            </div>
            <div className="relative mt-2">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
              <Input className="pl-8" placeholder="Filter by key, title or tag" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter available cases" />
            </div>
          </CardHeader>
          <CardContent>
            <ul className="max-h-[28rem] space-y-1 overflow-y-auto">
              {available.map((c) => (
                <li key={c.id}>
                  <button
                    className={cn("flex w-full items-center gap-2 rounded-md border border-border px-2 py-1.5 text-left text-sm", member ? "hover:bg-muted" : "cursor-default")}
                    onClick={() => member && setIds([...ids, c.id])}
                    disabled={!member}
                    aria-label={`Add ${c.key} ${c.title}`}
                  >
                    <Plus className="size-4 text-muted-foreground" aria-hidden />
                    <span className="font-mono text-xs text-muted-foreground">{c.key}</span>
                    <span className="min-w-0 flex-1 truncate">{c.title}</span>
                    <PriorityBadge priority={c.priority} />
                    {runnable(c) ? <Badge tone="amber">{runnable(c)}</Badge> : <StatusBadge status={c.last_result} />}
                  </button>
                </li>
              ))}
              {available.length === 0 && <li className="py-6 text-center text-sm text-muted-foreground">Nothing to add.</li>}
            </ul>
          </CardContent>
        </Card>
      </div>
      {running && suite && <StartRunDialog projectId={projectId} suiteId={suite.id} open={running} onOpenChange={setRunning} />}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete suite “${suite?.name}”?`}
        description="Test cases are kept; only the suite is removed. Past runs stay in the history."
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
      />
    </div>
  );
}

export default function Suites() {
  const projectId = useProjectId();
  const project = useProject(projectId);
  useDocumentTitle(`Test suites · ${project.data?.name ?? ""}`);
  const { id, path, can } = useWorkspace();
  const suites = useSuites(projectId);
  const cases = useQuery({
    queryKey: ["ws", id, "project", projectId, "cases", "all"],
    queryFn: () => api<CaseList>(path(`/projects/${projectId}/cases?limit=500`)),
  });
  const [selected, setSelected] = useState<string | "new" | null>(null);
  const current = selected === "new" ? null : (suites.data?.find((s) => s.id === selected) ?? suites.data?.[0] ?? null);
  const creating = selected === "new" || (suites.data?.length === 0 && can("member"));
  return (
    <>
      <PageHeader
        title="Test suite builder"
        description="Group test cases into ordered suites, then run a whole suite against an environment."
        actions={
          can("member") && (
            <Button onClick={() => setSelected("new")}>
              <Plus /> New suite
            </Button>
          )
        }
      />
      {suites.isPending || cases.isPending ? (
        <Spinner />
      ) : suites.isError ? (
        <ErrorState error={suites.error} retry={suites.refetch} />
      ) : cases.isError ? (
        <ErrorState error={cases.error} retry={cases.refetch} />
      ) : suites.data.length === 0 && !can("member") ? (
        <EmptyState icon={<Layers />} title="No suites yet" />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[16rem_1fr]">
          <nav aria-label="Suites" className="space-y-1">
            {suites.data.map((s) => (
              <button
                key={s.id}
                onClick={() => setSelected(s.id)}
                className={cn(
                  "w-full rounded-lg px-3 py-2 text-left text-sm",
                  !creating && current?.id === s.id ? "bg-accent/10 text-accent" : "hover:bg-muted",
                )}
              >
                <span className="block truncate font-medium">{s.name}</span>
                <span className="text-xs text-muted-foreground">{pluralize(s.case_count, "case")}</span>
              </button>
            ))}
            {creating && <div className="rounded-lg bg-accent/10 px-3 py-2 text-sm font-medium text-accent">New suite</div>}
          </nav>
          <SuiteBuilder suite={creating ? null : current} cases={cases.data.items} onDone={(s) => setSelected(s?.id ?? null)} />
        </div>
      )}
    </>
  );
}
