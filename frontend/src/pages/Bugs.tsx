import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bug as BugIcon, Plus, Search } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { ErrorState, Spinner } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/overlay";
import { Badge, Card, EmptyState, Field, Input, PageHeader, Select, Textarea } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDebounced, useDocumentTitle, useProject, useProjectId } from "@/lib/hooks";
import type { Bug, BugStatus, Severity } from "@/lib/types";
import { formatDate, humanize } from "@/lib/utils";

export const SEVERITIES: Severity[] = ["low", "medium", "high", "critical"];
export const BUG_STATUSES: BugStatus[] = ["open", "in_progress", "resolved", "closed"];

export function SeverityBadge({ severity }: { severity: Severity }) {
  const tone = severity === "critical" ? "red" : severity === "high" ? "amber" : severity === "medium" ? "blue" : "neutral";
  return <Badge tone={tone}>{humanize(severity)}</Badge>;
}

export function BugStatusBadge({ status }: { status: BugStatus }) {
  const tone = status === "open" ? "red" : status === "in_progress" ? "amber" : status === "resolved" ? "green" : "neutral";
  return <Badge tone={tone}>{humanize(status)}</Badge>;
}

function NewBugDialog({ onClose }: { onClose: () => void }) {
  const projectId = useProjectId();
  const { id, path } = useWorkspace();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [severity, setSeverity] = useState<Severity>("medium");
  const create = useMutation({
    mutationFn: () => api<Bug>(path(`/projects/${projectId}/bugs`), { body: { title, description, severity } }),
    onSuccess: (bug) => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      toast.success(`${bug.key} created`);
      navigate(`/app/projects/${projectId}/bugs/${bug.id}`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title="New bug report" description="Fill in the rest on the next page. Reports created from a failed result are pre-filled with its evidence.">
        <form
          className="space-y-4"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <Field label="Title" htmlFor="bug-title">
            <Input id="bug-title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required autoFocus />
          </Field>
          <Field label="Description" htmlFor="bug-desc">
            <Textarea id="bug-desc" rows={4} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={10000} />
          </Field>
          <Field label="Severity" htmlFor="bug-sev">
            <Select id="bug-sev" value={severity} onChange={(e) => setSeverity(e.target.value as Severity)}>
              {SEVERITIES.map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </Select>
          </Field>
          <div className="flex justify-end">
            <Button type="submit" loading={create.isPending} disabled={!title.trim()}>
              Create
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function Bugs() {
  const projectId = useProjectId();
  const project = useProject(projectId);
  useDocumentTitle(`Bug reports · ${project.data?.name ?? ""}`);
  const { id, path, can } = useWorkspace();
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const debouncedQ = useDebounced(q);
  const [creating, setCreating] = useState(false);
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (debouncedQ.trim()) params.set("q", debouncedQ.trim());
  const bugs = useQuery({
    queryKey: ["ws", id, "project", projectId, "bugs", params.toString()],
    queryFn: () => api<Bug[]>(path(`/projects/${projectId}/bugs?${params}`)),
    placeholderData: (prev) => prev,
  });
  return (
    <>
      <PageHeader
        title="Bug reports"
        description="Create a report from any failed result to pre-fill it with the recorded evidence, then edit and export it."
        actions={
          can("member") && (
            <Button onClick={() => setCreating(true)}>
              <Plus /> New bug report
            </Button>
          )
        }
      />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative min-w-56 flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
          <Input className="pl-8" placeholder="Search titles" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search bug reports" />
        </div>
        <Select className="w-40" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All statuses</option>
          {BUG_STATUSES.map((s) => (
            <option key={s} value={s}>
              {humanize(s)}
            </option>
          ))}
        </Select>
      </div>
      {bugs.isPending ? (
        <Spinner />
      ) : bugs.isError ? (
        <ErrorState error={bugs.error} retry={bugs.refetch} />
      ) : bugs.data.length === 0 ? (
        <EmptyState icon={<BugIcon />} title={status || q ? "No bug reports match" : "No bug reports yet"} description="Open a failed result and choose Create bug report." />
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-2 font-medium">Bug</th>
                <th className="px-4 py-2 font-medium">Severity</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Created</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {bugs.data.map((b) => (
                <tr key={b.id} className="hover:bg-muted/50">
                  <td className="px-4 py-2">
                    <Link to={`/app/projects/${projectId}/bugs/${b.id}`} className="font-medium hover:underline">
                      <span className="mr-2 font-mono text-xs text-muted-foreground">{b.key}</span>
                      {b.title}
                    </Link>
                  </td>
                  <td className="px-4 py-2">
                    <SeverityBadge severity={b.severity} />
                  </td>
                  <td className="px-4 py-2">
                    <BugStatusBadge status={b.status} />
                  </td>
                  <td className="px-4 py-2 text-muted-foreground">{formatDate(b.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {creating && <NewBugDialog onClose={() => setCreating(false)} />}
    </>
  );
}
