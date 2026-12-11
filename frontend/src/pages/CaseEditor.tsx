import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Code2, Copy, Play, ShieldCheck, ShieldX, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { ErrorState, Spinner, StatusBadge } from "@/components/common";
import { StartRunDialog } from "@/components/StartRunDialog";
import { AutomationEditor, cleanAutomation, ManualStepsEditor } from "@/components/StepEditor";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/overlay";
import { Alert, Badge, Card, CardContent, CardDescription, CardHeader, CardTitle, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useProjectId, useRequirements } from "@/lib/hooks";
import type { AutomationStep, Category, CaseStatus, ManualStep, Priority, TestCase } from "@/lib/types";
import { formatDate, humanize, parseTags } from "@/lib/utils";
import { CATEGORIES, PRIORITIES } from "./Requirements";

interface Form {
  title: string;
  description: string;
  preconditions: string;
  steps: ManualStep[];
  expected_result: string;
  priority: Priority;
  category: Category;
  tags: string;
  status: CaseStatus;
  requirement_id: string;
  automated: boolean;
  automation: AutomationStep[];
}

const EMPTY: Form = {
  title: "",
  description: "",
  preconditions: "",
  steps: [],
  expected_result: "",
  priority: "medium",
  category: "functional",
  tags: "",
  status: "draft",
  requirement_id: "",
  automated: false,
  automation: [],
};

function toForm(tc: TestCase): Form {
  return {
    title: tc.title,
    description: tc.description,
    preconditions: tc.preconditions,
    steps: tc.steps,
    expected_result: tc.expected_result,
    priority: tc.priority,
    category: tc.category,
    tags: tc.tags.join(", "),
    status: tc.status,
    requirement_id: tc.requirement_id ?? "",
    automated: Boolean(tc.automation),
    automation: tc.automation ?? [],
  };
}

function CodeDialog({ projectId, caseId, onClose }: { projectId: string; caseId: string; onClose: () => void }) {
  const { path } = useWorkspace();
  const code = useQuery({
    queryKey: ["code", caseId],
    queryFn: () => api<{ code: string; valid: boolean; error: string | null }>(path(`/projects/${projectId}/cases/${caseId}/code`)),
    gcTime: 0,
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent
        title="Generated Playwright test"
        description="For review and export. TestPilot runs the declarative steps in its sandbox; this file is never executed by the server."
        className="max-w-3xl"
      >
        {code.isPending ? (
          <Spinner />
        ) : code.data?.valid ? (
          <>
            <pre className="max-h-[60vh] overflow-auto rounded-lg bg-muted p-3 text-xs leading-relaxed">
              <code>{code.data.code}</code>
            </pre>
            <div className="mt-3 flex justify-end">
              <Button variant="outline" onClick={() => navigator.clipboard?.writeText(code.data.code).then(() => toast.success("Copied"))}>
                <Copy /> Copy
              </Button>
            </div>
          </>
        ) : (
          <Alert tone="warning">{code.data?.error ?? errorMessage(code.error)}</Alert>
        )}
      </DialogContent>
    </Dialog>
  );
}

export default function CaseEditor() {
  const projectId = useProjectId();
  const { caseId } = useParams();
  const isNew = !caseId;
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const requirements = useRequirements(projectId);
  const tc = useQuery({
    queryKey: ["ws", id, "project", projectId, "case", caseId],
    queryFn: () => api<TestCase>(path(`/projects/${projectId}/cases/${caseId}`)),
    enabled: !isNew,
  });
  useDocumentTitle(isNew ? "New test case" : (tc.data?.key ?? "Test case"));
  const [form, setForm] = useState<Form>(EMPTY);
  const [dirty, setDirty] = useState(false);
  // Automation is only sent when the user changed it: sending it marks it as reviewed by this user.
  const [automationDirty, setAutomationDirty] = useState(false);
  const [showCode, setShowCode] = useState(false);
  const [running, setRunning] = useState(false);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => {
    if (tc.data) {
      setForm(toForm(tc.data));
      setDirty(false);
      setAutomationDirty(false);
    }
  }, [tc.data]);
  const update = (patch: Partial<Form>) => {
    setForm((f) => ({ ...f, ...patch }));
    setDirty(true);
    if ("automation" in patch || "automated" in patch) setAutomationDirty(true);
  };
  const invalidate = () => qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId] });
  const body = () => ({
    title: form.title,
    description: form.description,
    preconditions: form.preconditions,
    steps: form.steps.filter((s) => s.action.trim()),
    expected_result: form.expected_result,
    priority: form.priority,
    category: form.category,
    tags: parseTags(form.tags),
    status: form.status,
    ...(form.requirement_id ? { requirement_id: form.requirement_id } : isNew ? {} : { clear_requirement: true }),
    ...(isNew
      ? form.automated
        ? { automation: cleanAutomation(form.automation) }
        : {}
      : !automationDirty
        ? {}
        : form.automated
          ? { automation: cleanAutomation(form.automation) }
          : { clear_automation: true }),
  });
  const save = useMutation({
    mutationFn: () =>
      isNew
        ? api<TestCase>(path(`/projects/${projectId}/cases`), { body: body() })
        : api<TestCase>(path(`/projects/${projectId}/cases/${caseId}`), { method: "PATCH", body: body() }),
    onSuccess: (saved) => {
      invalidate();
      setDirty(false);
      setAutomationDirty(false);
      toast.success(isNew ? `${saved.key} created` : "Saved");
      if (isNew) navigate(`/app/projects/${projectId}/cases/${saved.id}`, { replace: true });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const review = useMutation({
    mutationFn: (approved: boolean) => api<TestCase>(path(`/projects/${projectId}/cases/${caseId}/review`), { body: { approved } }),
    onSuccess: (saved) => {
      invalidate();
      toast.success(saved.automation_reviewed ? "Automation approved. It can run now." : "Approval withdrawn");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const duplicate = useMutation({
    mutationFn: () => api<TestCase>(path(`/projects/${projectId}/cases/${caseId}/duplicate`), { method: "POST" }),
    onSuccess: (copy) => {
      invalidate();
      toast.success(`Duplicated as ${copy.key}`);
      navigate(`/app/projects/${projectId}/cases/${copy.id}`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(path(`/projects/${projectId}/cases/${caseId}`), { method: "DELETE" }),
    onSuccess: () => {
      invalidate();
      toast.success("Test case deleted");
      navigate(`/app/projects/${projectId}/cases`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  if (!isNew && tc.isPending) return <Spinner />;
  if (!isNew && tc.isError) return <ErrorState error={tc.error} retry={tc.refetch} />;
  const member = can("member");
  const saved = tc.data;
  const needsReview = Boolean(saved?.automation && !saved.automation_reviewed);

  return (
    <form
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <Link to={`/app/projects/${projectId}/cases`} className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> Test case library
      </Link>
      <PageHeader
        title={isNew ? "New test case" : `${saved?.key} · ${saved?.title}`}
        description={
          saved && (
            <span className="flex flex-wrap items-center gap-2">
              Last result: <StatusBadge status={saved.last_result} /> {saved.last_run_at && <span>({formatDate(saved.last_run_at)})</span>}
              {saved.source !== "manual" && <Badge tone="indigo">{saved.source === "ai" ? "Created by AI" : "Created by rules"}</Badge>}
            </span>
          )
        }
        actions={
          member && (
            <>
              {!isNew && (
                <>
                  <Button type="button" variant="outline" onClick={() => setRunning(true)} disabled={!saved?.automation || needsReview || dirty} title={dirty ? "Save first" : undefined}>
                    <Play /> Run
                  </Button>
                  <Button type="button" variant="outline" onClick={() => duplicate.mutate()} loading={duplicate.isPending}>
                    <Copy /> Duplicate
                  </Button>
                  <Button type="button" variant="ghost" size="icon" onClick={() => setDeleting(true)} aria-label="Delete test case">
                    <Trash2 />
                  </Button>
                </>
              )}
              <Button type="submit" loading={save.isPending} disabled={!form.title.trim() || (!isNew && !dirty)}>
                {isNew ? "Create" : "Save"}
              </Button>
            </>
          )
        }
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <div className="space-y-6">
          <Card>
            <CardContent className="space-y-4 pt-6">
              <Field label="Title" htmlFor="tc-title">
                <Input id="tc-title" value={form.title} onChange={(e) => update({ title: e.target.value })} maxLength={200} required disabled={!member} />
              </Field>
              <Field label="Description" htmlFor="tc-desc">
                <Textarea id="tc-desc" rows={3} value={form.description} onChange={(e) => update({ description: e.target.value })} maxLength={8000} disabled={!member} />
              </Field>
              <Field label="Preconditions" htmlFor="tc-pre">
                <Textarea id="tc-pre" rows={2} value={form.preconditions} onChange={(e) => update({ preconditions: e.target.value })} maxLength={4000} disabled={!member} />
              </Field>
              <div>
                <p className="mb-1.5 text-sm font-medium">Steps</p>
                <ManualStepsEditor steps={form.steps} onChange={(steps) => update({ steps })} readOnly={!member} />
              </div>
              <Field label="Expected result" htmlFor="tc-expected">
                <Textarea id="tc-expected" rows={2} value={form.expected_result} onChange={(e) => update({ expected_result: e.target.value })} maxLength={4000} disabled={!member} />
              </Field>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle>Browser automation</CardTitle>
                <div className="flex gap-2">
                  {!isNew && saved?.automation && (
                    <Button type="button" size="sm" variant="outline" onClick={() => setShowCode(true)} disabled={dirty} title={dirty ? "Save first" : undefined}>
                      <Code2 /> View generated code
                    </Button>
                  )}
                </div>
              </div>
              <CardDescription>
                Declarative steps run by TestPilot's sandboxed browser. Use <code>{"{{name}}"}</code> for environment variables such as passwords. The first step must
                open a page.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={form.automated} onChange={(e) => update({ automated: e.target.checked, automation: form.automation.length ? form.automation : [{ action: "goto", value: "/" }] })} disabled={!member} />
                This test case is automated
              </label>
              {needsReview && !dirty && (
                <Alert tone="warning" title="Generated automation needs review">
                  It was written by {saved?.source === "ai" ? "AI" : "rules"} and cannot run until a person checks each step and approves it.
                  {member && (
                    <div className="mt-2">
                      <Button type="button" size="sm" onClick={() => review.mutate(true)} loading={review.isPending}>
                        <ShieldCheck /> I reviewed the steps: approve
                      </Button>
                    </div>
                  )}
                </Alert>
              )}
              {saved?.automation && saved.automation_reviewed && !dirty && member && (
                <p className="flex items-center gap-2 text-xs text-muted-foreground">
                  <ShieldCheck className="size-4 text-success" /> Approved for running.
                  <button type="button" className="underline" onClick={() => review.mutate(false)}>
                    <ShieldX className="mr-0.5 inline size-3" />
                    Withdraw approval
                  </button>
                </p>
              )}
              {form.automated && <AutomationEditor steps={form.automation} onChange={(automation) => update({ automation })} readOnly={!member} />}
              {form.automated && automationDirty && member && <p className="text-xs text-muted-foreground">Saving your edits counts as reviewing the automation.</p>}
            </CardContent>
          </Card>
        </div>
        <Card className="h-fit">
          <CardContent className="space-y-4 pt-6">
            <Field label="Status" htmlFor="tc-status">
              <Select id="tc-status" value={form.status} onChange={(e) => update({ status: e.target.value as CaseStatus })} disabled={!member}>
                <option value="draft">Draft</option>
                <option value="ready">Ready</option>
                <option value="deprecated">Deprecated (excluded from runs)</option>
              </Select>
            </Field>
            <Field label="Priority" htmlFor="tc-priority">
              <Select id="tc-priority" value={form.priority} onChange={(e) => update({ priority: e.target.value as Priority })} disabled={!member}>
                {PRIORITIES.map((p) => (
                  <option key={p} value={p}>
                    {humanize(p)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Category" htmlFor="tc-category">
              <Select id="tc-category" value={form.category} onChange={(e) => update({ category: e.target.value as Category })} disabled={!member}>
                {CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {humanize(c)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Linked requirement" htmlFor="tc-req">
              <Select id="tc-req" value={form.requirement_id} onChange={(e) => update({ requirement_id: e.target.value })} disabled={!member}>
                <option value="">None</option>
                {requirements.data?.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.key} · {r.title.slice(0, 40)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Tags" htmlFor="tc-tags" hint="Comma separated, up to 10.">
              <Input id="tc-tags" value={form.tags} onChange={(e) => update({ tags: e.target.value })} disabled={!member} />
            </Field>
            {saved && <p className="text-xs text-muted-foreground">Created {formatDate(saved.created_at)} · updated {formatDate(saved.updated_at)}</p>}
          </CardContent>
        </Card>
      </div>
      {showCode && caseId && <CodeDialog projectId={projectId} caseId={caseId} onClose={() => setShowCode(false)} />}
      {running && caseId && <StartRunDialog projectId={projectId} caseIds={[caseId]} open={running} onOpenChange={setRunning} />}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${saved?.key}?`}
        description="It is removed from suites too. Past run results keep their copy."
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
      />
    </form>
  );
}
