import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileText, Pencil, Plus, Sparkles, Trash2, Wand2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { ErrorState, PriorityBadge, Spinner } from "@/components/common";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/overlay";
import { Alert, Badge, Card, CardContent, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useMeta, useProject, useProjectId, useRequirements } from "@/lib/hooks";
import type { Category, DraftCase, Generation, Priority, Requirement } from "@/lib/types";
import { humanize, pluralize } from "@/lib/utils";

const KINDS = ["user_story", "functional", "acceptance", "description"] as const;
export const PRIORITIES: Priority[] = ["low", "medium", "high", "critical"];
export const CATEGORIES: Category[] = ["functional", "positive", "negative", "boundary", "validation", "regression", "edge", "security", "ui"];

function RequirementDialog({ requirement, open, onOpenChange }: { requirement?: Requirement; open: boolean; onOpenChange: (o: boolean) => void }) {
  const projectId = useProjectId();
  const { id, path } = useWorkspace();
  const qc = useQueryClient();
  const [form, setForm] = useState({
    title: requirement?.title ?? "",
    kind: requirement?.kind ?? "user_story",
    body: requirement?.body ?? "",
    acceptance_criteria: requirement?.acceptance_criteria ?? "",
    priority: requirement?.priority ?? "medium",
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const save = useMutation({
    mutationFn: () =>
      requirement
        ? api(path(`/projects/${projectId}/requirements/${requirement.id}`), { method: "PATCH", body: form })
        : api(path(`/projects/${projectId}/requirements`), { body: form }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId] });
      onOpenChange(false);
      toast.success(requirement ? "Requirement saved" : "Requirement added");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={requirement ? `Edit ${requirement.key}` : "New requirement"} className="max-w-2xl">
        <form
          className="space-y-4"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Title" htmlFor="req-title">
            <Input id="req-title" value={form.title} onChange={set("title")} maxLength={200} required autoFocus />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Type" htmlFor="req-kind">
              <Select id="req-kind" value={form.kind} onChange={set("kind")}>
                {KINDS.map((k) => (
                  <option key={k} value={k}>
                    {humanize(k)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Priority" htmlFor="req-priority">
              <Select id="req-priority" value={form.priority} onChange={set("priority")}>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {humanize(p)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label="Description" htmlFor="req-body" hint="A user story (“As a … I want … so that …”), a functional requirement or a feature description.">
            <Textarea id="req-body" value={form.body} onChange={set("body")} rows={5} maxLength={20000} />
          </Field>
          <Field
            label="Acceptance criteria"
            htmlFor="req-ac"
            hint="One per line. “Given … when … then …”, ranges (“between 1 and 10”) and “… is required” give the best generated cases."
          >
            <Textarea id="req-ac" value={form.acceptance_criteria} onChange={set("acceptance_criteria")} rows={5} maxLength={20000} />
          </Field>
          <div className="flex justify-end">
            <Button type="submit" loading={save.isPending} disabled={!form.title.trim()}>
              Save
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

type DraftRow = DraftCase & { include: boolean };

function GenerateDialog({ requirement, onClose }: { requirement: Requirement; onClose: () => void }) {
  const projectId = useProjectId();
  const { id, path, workspace } = useWorkspace();
  const meta = useMeta();
  const qc = useQueryClient();
  const [mode, setMode] = useState<"rules" | "ai">("rules");
  const [pageContext, setPageContext] = useState("");
  const [result, setResult] = useState<Generation | null>(null);
  const [drafts, setDrafts] = useState<DraftRow[]>([]);
  const aiReady = Boolean(meta.data?.ai.configured && workspace.ai_enabled);
  const generate = useMutation({
    mutationFn: () => api<Generation>(path(`/projects/${projectId}/requirements/${requirement.id}/generate`), { body: { mode, page_context: pageContext } }),
    onSuccess: (g) => {
      setResult(g);
      setDrafts(g.cases.map((c) => ({ ...c, include: true })));
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const save = useMutation({
    mutationFn: () =>
      api<unknown[]>(path(`/projects/${projectId}/cases/bulk`), {
        body: {
          source: result?.source ?? "rules",
          requirement_id: requirement.id,
          cases: drafts.filter((d) => d.include).map(({ include: _include, ...c }) => c),
        },
      }),
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId] });
      toast.success(`${pluralize(saved.length, "draft test case")} saved. Review them in the test case library.`);
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const update = (i: number, patch: Partial<DraftRow>) => setDrafts(drafts.map((d, j) => (i === j ? { ...d, ...patch } : d)));
  const chosen = drafts.filter((d) => d.include).length;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={`Generate test cases for ${requirement.key}`} description={requirement.title} className="max-w-4xl">
        {!result ? (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label className={`cursor-pointer rounded-lg border p-3 text-sm ${mode === "rules" ? "border-accent bg-accent/5" : "border-border"}`}>
                <input type="radio" className="mr-2" checked={mode === "rules"} onChange={() => setMode("rules")} />
                <span className="font-medium">Rule-based</span>
                <span className="mt-1 block text-xs text-muted-foreground">
                  Works offline. Reads Given/When/Then, ranges and required fields. Never invents selectors, so drafts are manual tests.
                </span>
              </label>
              <label className={`rounded-lg border p-3 text-sm ${aiReady ? "cursor-pointer" : "opacity-60"} ${mode === "ai" ? "border-accent bg-accent/5" : "border-border"}`}>
                <input type="radio" className="mr-2" checked={mode === "ai"} disabled={!aiReady} onChange={() => setMode("ai")} />
                <span className="font-medium">AI</span>
                <span className="mt-1 block text-xs text-muted-foreground">
                  {aiReady ? meta.data?.ai.message : !workspace.ai_enabled ? "AI is switched off for this workspace." : meta.data?.ai.message}
                </span>
              </label>
            </div>
            {mode === "ai" && (
              <Field
                label="Page details (optional)"
                htmlFor="page-context"
                hint="Paths and selectors of the page under test, e.g. “/login: #email, #password, button[type=submit], .error”. With them the AI can draft automation; without them it writes manual tests only."
              >
                <Textarea id="page-context" rows={4} maxLength={6000} value={pageContext} onChange={(e) => setPageContext(e.target.value)} />
              </Field>
            )}
            <div className="flex justify-end">
              <Button onClick={() => generate.mutate()} loading={generate.isPending}>
                {mode === "ai" ? <Sparkles /> : <Wand2 />} Generate drafts
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            <Alert tone="info">{result.notice}</Alert>
            {result.warnings.length > 0 && (
              <Alert tone="warning" title="Warnings">
                <ul className="list-disc pl-4">
                  {result.warnings.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              </Alert>
            )}
            <p className="text-sm text-muted-foreground">
              {result.source === "ai" ? `Drafted by ${result.provider} (${result.model}).` : "Drafted by the built-in rules."} Untick drafts you do not want
              and adjust titles or categories before saving.
            </p>
            <ul className="max-h-[50vh] space-y-2 overflow-y-auto pr-1">
              {drafts.map((d, i) => (
                <li key={i} className={`rounded-lg border border-border p-3 ${d.include ? "" : "opacity-50"}`}>
                  <div className="flex items-start gap-3">
                    <input type="checkbox" className="mt-2.5" checked={d.include} onChange={(e) => update(i, { include: e.target.checked })} aria-label={`Include ${d.title}`} />
                    <div className="min-w-0 flex-1 space-y-2">
                      <Input value={d.title} onChange={(e) => update(i, { title: e.target.value })} maxLength={200} aria-label="Title" />
                      <div className="flex flex-wrap gap-2">
                        <Select className="h-8 w-36 text-xs" value={d.category} onChange={(e) => update(i, { category: e.target.value as Category })} aria-label="Category">
                          {CATEGORIES.map((c) => (
                            <option key={c} value={c}>
                              {humanize(c)}
                            </option>
                          ))}
                        </Select>
                        <Select className="h-8 w-32 text-xs" value={d.priority} onChange={(e) => update(i, { priority: e.target.value as Priority })} aria-label="Priority">
                          {PRIORITIES.map((p) => (
                            <option key={p} value={p}>
                              {humanize(p)}
                            </option>
                          ))}
                        </Select>
                        {d.automation && <Badge tone="amber">Automation drafted · needs review before it can run</Badge>}
                      </div>
                      {d.steps.length > 0 && (
                        <ol className="list-decimal pl-5 text-xs text-muted-foreground">
                          {d.steps.map((s, k) => (
                            <li key={k}>
                              {s.action}
                              {s.expected && <span className="text-foreground/70"> → {s.expected}</span>}
                            </li>
                          ))}
                        </ol>
                      )}
                      {d.expected_result && <p className="text-xs">Expected: {d.expected_result}</p>}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
            <div className="flex justify-between gap-2">
              <Button variant="ghost" onClick={() => setResult(null)}>
                Back
              </Button>
              <Button onClick={() => save.mutate()} loading={save.isPending} disabled={chosen === 0}>
                Save {pluralize(chosen, "draft")}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

export default function Requirements() {
  const projectId = useProjectId();
  const project = useProject(projectId);
  useDocumentTitle(`Requirements · ${project.data?.name ?? ""}`);
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const requirements = useRequirements(projectId);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Requirement | null>(null);
  const [generating, setGenerating] = useState<Requirement | null>(null);
  const [deleting, setDeleting] = useState<Requirement | null>(null);
  const remove = useMutation({
    mutationFn: (r: Requirement) => api(path(`/projects/${projectId}/requirements/${r.id}`), { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId] });
      setDeleting(null);
      toast.success("Requirement deleted. Its test cases were kept.");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const member = can("member");
  return (
    <>
      <PageHeader
        title="Requirements"
        description="User stories, functional requirements and acceptance criteria. Generate test cases from any of them."
        actions={
          member && (
            <Button onClick={() => setCreating(true)}>
              <Plus /> New requirement
            </Button>
          )
        }
      />
      {requirements.isPending ? (
        <Spinner />
      ) : requirements.isError ? (
        <ErrorState error={requirements.error} retry={requirements.refetch} />
      ) : requirements.data.length === 0 ? (
        <EmptyState icon={<FileText />} title="No requirements yet" description="Add a user story or acceptance criteria to generate test cases from it." />
      ) : (
        <div className="space-y-3">
          {requirements.data.map((r) => (
            <Card key={r.id}>
              <CardContent className="pt-5">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-muted-foreground">{r.key}</span>
                      <h2 className="font-semibold text-foreground">{r.title}</h2>
                      <PriorityBadge priority={r.priority} />
                      <Badge>{humanize(r.kind)}</Badge>
                    </div>
                    {r.body && <p className="mt-2 whitespace-pre-line text-sm text-foreground/80">{r.body}</p>}
                    {r.acceptance_criteria && (
                      <div className="mt-2">
                        <p className="text-xs font-medium text-muted-foreground">Acceptance criteria</p>
                        <p className="whitespace-pre-line text-sm text-foreground/80">{r.acceptance_criteria}</p>
                      </div>
                    )}
                    <Link to={`/app/projects/${projectId}/cases?requirement_id=${r.id}`} className="mt-2 inline-block text-xs text-accent hover:underline">
                      {pluralize(r.case_count, "linked test case")}
                    </Link>
                  </div>
                  {member && (
                    <div className="flex shrink-0 gap-1">
                      <Button size="sm" onClick={() => setGenerating(r)}>
                        <Sparkles /> Generate tests
                      </Button>
                      <Button size="icon" variant="ghost" onClick={() => setEditing(r)} aria-label={`Edit ${r.key}`}>
                        <Pencil />
                      </Button>
                      <Button size="icon" variant="ghost" onClick={() => setDeleting(r)} aria-label={`Delete ${r.key}`}>
                        <Trash2 />
                      </Button>
                    </div>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
      {creating && <RequirementDialog open onOpenChange={setCreating} />}
      {editing && <RequirementDialog requirement={editing} open onOpenChange={(o) => !o && setEditing(null)} />}
      {generating && <GenerateDialog requirement={generating} onClose={() => setGenerating(null)} />}
      <ConfirmDialog
        open={Boolean(deleting)}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete ${deleting?.key}?`}
        description="Linked test cases are kept and simply lose the link."
        onConfirm={() => deleting && remove.mutate(deleting)}
        loading={remove.isPending}
      />
    </>
  );
}
