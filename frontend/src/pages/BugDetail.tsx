import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FileDown, FileText, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { ErrorState, HypothesisLabel, Spinner } from "@/components/common";
import { Screenshot } from "@/components/Screenshot";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/overlay";
import { Card, CardContent, CardHeader, CardTitle, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api, downloadFile, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useProjectId } from "@/lib/hooks";
import type { Bug, BugStatus, Severity } from "@/lib/types";
import { formatDate, humanize, lines } from "@/lib/utils";
import { BUG_STATUSES, SEVERITIES } from "./Bugs";

type Form = Omit<Bug, "id" | "key" | "project_id" | "result_id" | "screenshot_ids" | "created_at" | "updated_at" | "steps_to_reproduce"> & { steps: string };

function toForm(b: Bug): Form {
  return {
    title: b.title,
    description: b.description,
    steps: b.steps_to_reproduce.join("\n"),
    expected_behaviour: b.expected_behaviour,
    actual_behaviour: b.actual_behaviour,
    environment: b.environment,
    error_logs: b.error_logs,
    severity: b.severity,
    suggested_fix: b.suggested_fix,
    suggested_fix_is_hypothesis: b.suggested_fix_is_hypothesis,
    status: b.status,
  };
}

export default function BugDetail() {
  const projectId = useProjectId();
  const { bugId } = useParams();
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const bug = useQuery({
    queryKey: ["ws", id, "project", projectId, "bug", bugId],
    queryFn: () => api<Bug>(path(`/projects/${projectId}/bugs/${bugId}`)),
  });
  useDocumentTitle(bug.data ? `${bug.data.key} · ${bug.data.title}` : "Bug report");
  const [form, setForm] = useState<Form | null>(null);
  const [dirty, setDirty] = useState(false);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => {
    if (bug.data) {
      setForm(toForm(bug.data));
      setDirty(false);
    }
  }, [bug.data]);
  const update = (patch: Partial<Form>) => {
    setForm((f) => (f ? { ...f, ...patch } : f));
    setDirty(true);
  };
  const save = useMutation({
    mutationFn: () => {
      const { steps, ...rest } = form!;
      return api<Bug>(path(`/projects/${projectId}/bugs/${bugId}`), { method: "PATCH", body: { ...rest, steps_to_reproduce: lines(steps).slice(0, 50) } });
    },
    onSuccess: (b) => {
      qc.setQueryData(["ws", id, "project", projectId, "bug", bugId], b);
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId, "bugs"] });
      toast.success("Saved");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(path(`/projects/${projectId}/bugs/${bugId}`), { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      toast.success("Bug report deleted");
      navigate(`/app/projects/${projectId}/bugs`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const exportAs = async (format: "md" | "pdf") => {
    try {
      await downloadFile(path(`/projects/${projectId}/bugs/${bugId}/export?format=${format}`), `${bug.data?.key ?? "bug"}.${format}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  if (bug.isPending || (bug.data && !form)) return <Spinner />;
  if (bug.isError) return <ErrorState error={bug.error} retry={bug.refetch} />;
  const b = bug.data;
  const f = form!;
  const member = can("member");
  return (
    <form
      onSubmit={(e: FormEvent) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <Link to={`/app/projects/${projectId}/bugs`} className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> Bug reports
      </Link>
      <PageHeader
        title={`${b.key} · ${b.title}`}
        description={
          <span>
            Created {formatDate(b.created_at)}
            {b.result_id && (
              <>
                {" · "}
                <Link to={`/app/results/${b.result_id}`} className="text-accent hover:underline">
                  Source test result
                </Link>
              </>
            )}
          </span>
        }
        actions={
          <>
            <Button type="button" variant="outline" onClick={() => exportAs("md")} disabled={dirty} title={dirty ? "Save first" : undefined}>
              <FileText /> Markdown
            </Button>
            <Button type="button" variant="outline" onClick={() => exportAs("pdf")} disabled={dirty} title={dirty ? "Save first" : undefined}>
              <FileDown /> PDF
            </Button>
            {member && (
              <>
                <Button type="button" variant="ghost" size="icon" onClick={() => setDeleting(true)} aria-label="Delete bug report">
                  <Trash2 />
                </Button>
                <Button type="submit" loading={save.isPending} disabled={!dirty || !f.title.trim()}>
                  Save
                </Button>
              </>
            )}
          </>
        }
      />
      <div className="grid gap-6 xl:grid-cols-[1fr_22rem]">
        <Card>
          <CardContent className="space-y-4 pt-6">
            <Field label="Title" htmlFor="b-title">
              <Input id="b-title" value={f.title} onChange={(e) => update({ title: e.target.value })} maxLength={200} disabled={!member} />
            </Field>
            <Field label="Description" htmlFor="b-desc">
              <Textarea id="b-desc" rows={3} value={f.description} onChange={(e) => update({ description: e.target.value })} maxLength={10000} disabled={!member} />
            </Field>
            <Field label="Steps to reproduce" htmlFor="b-steps" hint="One step per line.">
              <Textarea id="b-steps" rows={6} value={f.steps} onChange={(e) => update({ steps: e.target.value })} disabled={!member} />
            </Field>
            <div className="grid gap-4 md:grid-cols-2">
              <Field label="Expected behaviour" htmlFor="b-exp">
                <Textarea id="b-exp" rows={3} value={f.expected_behaviour} onChange={(e) => update({ expected_behaviour: e.target.value })} maxLength={5000} disabled={!member} />
              </Field>
              <Field label="Actual behaviour" htmlFor="b-act">
                <Textarea id="b-act" rows={3} value={f.actual_behaviour} onChange={(e) => update({ actual_behaviour: e.target.value })} maxLength={5000} disabled={!member} />
              </Field>
            </div>
            <Field label="Environment" htmlFor="b-env">
              <Textarea id="b-env" rows={3} value={f.environment} onChange={(e) => update({ environment: e.target.value })} maxLength={3000} disabled={!member} />
            </Field>
            <Field label="Error logs" htmlFor="b-logs">
              <Textarea id="b-logs" rows={6} className="font-mono text-xs" value={f.error_logs} onChange={(e) => update({ error_logs: e.target.value })} maxLength={20000} disabled={!member} />
            </Field>
            <div>
              <div className="mb-1.5 flex items-center gap-2">
                <label htmlFor="b-fix" className="text-sm font-medium">
                  Suggested fix
                </label>
                {f.suggested_fix_is_hypothesis && f.suggested_fix && <HypothesisLabel source="rules" />}
              </div>
              <Textarea id="b-fix" rows={3} value={f.suggested_fix} onChange={(e) => update({ suggested_fix: e.target.value })} maxLength={5000} disabled={!member} />
              <label className="mt-1.5 flex items-center gap-2 text-xs text-muted-foreground">
                <input
                  type="checkbox"
                  checked={!f.suggested_fix_is_hypothesis}
                  onChange={(e) => update({ suggested_fix_is_hypothesis: !e.target.checked })}
                  disabled={!member}
                />
                The fix is confirmed (exports stop calling it a hypothesis)
              </label>
            </div>
          </CardContent>
        </Card>
        <div className="space-y-6">
          <Card>
            <CardContent className="space-y-4 pt-6">
              <Field label="Status" htmlFor="b-status">
                <Select id="b-status" value={f.status} onChange={(e) => update({ status: e.target.value as BugStatus })} disabled={!member}>
                  {BUG_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {humanize(s)}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Severity" htmlFor="b-sev">
                <Select id="b-sev" value={f.severity} onChange={(e) => update({ severity: e.target.value as Severity })} disabled={!member}>
                  {SEVERITIES.map((s) => (
                    <option key={s} value={s}>
                      {humanize(s)}
                    </option>
                  ))}
                </Select>
              </Field>
              <p className="text-xs text-muted-foreground">Updated {formatDate(b.updated_at)}</p>
            </CardContent>
          </Card>
          {b.screenshot_ids.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle>Screenshots</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {b.screenshot_ids.map((sid, i) => (
                  <Screenshot key={sid} artifactId={sid} label={`Screenshot ${i + 1}`} />
                ))}
                <p className="text-xs text-muted-foreground">Included in the PDF export.</p>
              </CardContent>
            </Card>
          )}
        </div>
      </div>
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${b.key}?`}
        description="The report is removed. The test result it came from is kept."
        onConfirm={() => remove.mutate()}
        loading={remove.isPending}
      />
    </form>
  );
}
