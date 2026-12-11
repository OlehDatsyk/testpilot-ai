import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, FolderKanban, Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { ErrorState, Spinner } from "@/components/common";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/overlay";
import { Card, CardContent, EmptyState, Field, Input, PageHeader, Textarea } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useProjects } from "@/lib/hooks";
import type { Project } from "@/lib/types";
import { pluralize, timeAgo } from "@/lib/utils";

function ProjectDialog({ project, open, onOpenChange }: { project?: Project; open: boolean; onOpenChange: (o: boolean) => void }) {
  const { id, path } = useWorkspace();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState(project?.name ?? "");
  const [description, setDescription] = useState(project?.description ?? "");
  const save = useMutation({
    mutationFn: () =>
      project
        ? api<Project>(path(`/projects/${project.id}`), { method: "PATCH", body: { name, description } })
        : api<Project>(path("/projects"), { body: { name, description } }),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      onOpenChange(false);
      toast.success(project ? "Project saved" : "Project created");
      if (!project) navigate(`/app/projects/${p.id}/requirements`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={project ? "Edit project" : "New project"}>
        <form
          className="space-y-4"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Name" htmlFor="project-name">
            <Input id="project-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required autoFocus />
          </Field>
          <Field label="Description" htmlFor="project-description">
            <Textarea id="project-description" value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} rows={3} />
          </Field>
          <div className="flex justify-end">
            <Button type="submit" loading={save.isPending} disabled={!name.trim()}>
              {project ? "Save" : "Create project"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function Projects() {
  useDocumentTitle("Projects");
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const projects = useProjects();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Project | null>(null);
  const [deleting, setDeleting] = useState<Project | null>(null);
  const demo = useMutation({
    mutationFn: () => api<Project>(path("/projects/demo"), { method: "POST" }),
    onSuccess: (p) => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      toast.success("Demo project created. Start a run from the Runs page.");
      navigate(`/app/projects/${p.id}/cases`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: (p: Project) => api(path(`/projects/${p.id}`), { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      setDeleting(null);
      toast.success("Project deleted");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const member = can("member");
  return (
    <>
      <PageHeader
        title="Projects"
        description="A project holds requirements, test cases, suites, environments, runs and bug reports."
        actions={
          member && (
            <>
              <Button variant="outline" onClick={() => demo.mutate()} loading={demo.isPending}>
                <FlaskConical /> Add Demo Shop sample
              </Button>
              <Button onClick={() => setCreating(true)}>
                <Plus /> New project
              </Button>
            </>
          )
        }
      />
      {projects.isPending ? (
        <Spinner />
      ) : projects.isError ? (
        <ErrorState error={projects.error} retry={projects.refetch} />
      ) : projects.data.length === 0 ? (
        <EmptyState
          icon={<FolderKanban />}
          title="No projects yet"
          description="The Demo Shop sample comes with requirements, eight automated tests and a built-in site to run them against. One test fails on purpose."
          action={
            member && (
              <Button onClick={() => demo.mutate()} loading={demo.isPending}>
                <FlaskConical /> Add Demo Shop sample
              </Button>
            )
          }
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {projects.data.map((p) => (
            <Card key={p.id} className="flex flex-col">
              <CardContent className="flex flex-1 flex-col pt-5">
                <Link to={`/app/projects/${p.id}/cases`} className="text-base font-semibold text-foreground hover:underline">
                  {p.name}
                </Link>
                <p className="mt-1 line-clamp-2 flex-1 text-sm text-muted-foreground">{p.description || "No description"}</p>
                <p className="mt-3 text-xs text-muted-foreground">
                  {pluralize(p.counts.requirements ?? 0, "requirement")} · {pluralize(p.counts.cases ?? 0, "test case")} · {pluralize(p.counts.runs ?? 0, "run")}
                </p>
                <div className="mt-3 flex items-center justify-between">
                  <span className="text-xs text-muted-foreground">Updated {timeAgo(p.updated_at)}</span>
                  <div className="flex gap-1">
                    {member && (
                      <Button size="icon" variant="ghost" onClick={() => setEditing(p)} aria-label={`Edit ${p.name}`}>
                        <Pencil />
                      </Button>
                    )}
                    {can("admin") && (
                      <Button size="icon" variant="ghost" onClick={() => setDeleting(p)} aria-label={`Delete ${p.name}`}>
                        <Trash2 />
                      </Button>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
      {creating && <ProjectDialog open={creating} onOpenChange={setCreating} />}
      {editing && <ProjectDialog project={editing} open onOpenChange={(o) => !o && setEditing(null)} />}
      <ConfirmDialog
        open={Boolean(deleting)}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete “${deleting?.name}”?`}
        description="Deletes its requirements, test cases, suites, environments, runs, screenshots and bug reports. This cannot be undone."
        onConfirm={() => deleting && remove.mutate(deleting)}
        loading={remove.isPending}
      />
    </>
  );
}
