import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Copy, Globe, KeyRound, Pencil, Plus, ShieldAlert, ShieldCheck, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";
import { ErrorState, Spinner } from "@/components/common";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, Dialog, DialogContent } from "@/components/ui/overlay";
import { Alert, Badge, Card, CardContent, EmptyState, Field, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDocumentTitle, useEnvironments, useMeta, useProject, useProjectId } from "@/lib/hooks";
import type { Environment, Variable } from "@/lib/types";
import { formatDate, lines } from "@/lib/utils";

interface Form {
  name: string;
  base_url: string;
  extra_hosts: string;
  browser: string;
  viewport_width: number;
  viewport_height: number;
  step_timeout_ms: number;
  test_timeout_seconds: number;
  variables: Variable[];
}

function EnvironmentDialog({ env, onClose }: { env?: Environment; onClose: () => void }) {
  const projectId = useProjectId();
  const { id, path } = useWorkspace();
  const meta = useMeta();
  const qc = useQueryClient();
  const [form, setForm] = useState<Form>({
    name: env?.name ?? "",
    base_url: env?.base_url ?? "https://",
    extra_hosts: (env?.extra_hosts ?? []).join("\n"),
    browser: env?.browser ?? "chromium",
    viewport_width: env?.viewport_width ?? 1280,
    viewport_height: env?.viewport_height ?? 720,
    step_timeout_ms: env?.step_timeout_ms ?? 10000,
    test_timeout_seconds: env?.test_timeout_seconds ?? 60,
    variables: env?.variables ?? [],
  });
  const isDemo = env?.kind === "demo";
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm({ ...form, [k]: v });
  const setVar = (i: number, patch: Partial<Variable>) => set("variables", form.variables.map((v, j) => (i === j ? { ...v, ...patch } : v)));
  const save = useMutation({
    mutationFn: () => {
      const body = {
        ...form,
        extra_hosts: lines(form.extra_hosts),
        variables: form.variables.filter((v) => v.name.trim()).map((v) => ({ name: v.name.trim(), value: v.value, secret: v.secret })),
        ...(isDemo ? { base_url: undefined, extra_hosts: undefined } : {}),
      };
      return env
        ? api<Environment>(path(`/projects/${projectId}/environments/${env.id}`), { method: "PATCH", body })
        : api<Environment>(path(`/projects/${projectId}/environments`), { body: { ...body, kind: "url" } });
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId, "environments"] });
      toast.success(saved.verified ? "Environment saved" : "Environment saved. Verify the site before running tests.");
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={env ? `Edit ${env.name}` : "New environment"} className="max-w-2xl">
        <form
          className="space-y-4"
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <Field label="Name" htmlFor="env-name">
            <Input id="env-name" value={form.name} onChange={(e) => set("name", e.target.value)} maxLength={80} required autoFocus />
          </Field>
          {!isDemo && (
            <>
              <Field label="Base URL" htmlFor="env-url" hint="The site under test. Changing its host removes the verification.">
                <Input id="env-url" type="url" value={form.base_url} onChange={(e) => set("base_url", e.target.value)} maxLength={500} required />
              </Field>
              <Field label="Extra hosts for page resources (optional)" htmlFor="env-hosts" hint="One per line, e.g. a CDN. Pages may load files from them; tests can never navigate to them.">
                <textarea
                  id="env-hosts"
                  className="w-full rounded-md border border-input bg-card px-3 py-2 font-mono text-xs"
                  rows={2}
                  value={form.extra_hosts}
                  onChange={(e) => set("extra_hosts", e.target.value)}
                />
              </Field>
            </>
          )}
          <div className="grid gap-4 sm:grid-cols-4">
            <Field label="Browser" htmlFor="env-browser">
              <Select id="env-browser" value={form.browser} onChange={(e) => set("browser", e.target.value)}>
                {(meta.data?.browsers ?? ["chromium"]).map((b) => (
                  <option key={b} value={b}>
                    {b}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Viewport" htmlFor="env-vw">
              <div className="flex items-center gap-1">
                <Input id="env-vw" type="number" min={320} max={3840} value={form.viewport_width} onChange={(e) => set("viewport_width", Number(e.target.value))} aria-label="Viewport width" />
                <span className="text-muted-foreground">×</span>
                <Input type="number" min={320} max={2160} value={form.viewport_height} onChange={(e) => set("viewport_height", Number(e.target.value))} aria-label="Viewport height" />
              </div>
            </Field>
            <Field label="Step timeout (ms)" htmlFor="env-step">
              <Input id="env-step" type="number" min={500} max={60000} step={500} value={form.step_timeout_ms} onChange={(e) => set("step_timeout_ms", Number(e.target.value))} />
            </Field>
            <Field label="Test timeout (s)" htmlFor="env-test" hint={meta.data ? `Server max ${meta.data.limits.test_timeout_seconds}` : undefined}>
              <Input id="env-test" type="number" min={5} max={600} value={form.test_timeout_seconds} onChange={(e) => set("test_timeout_seconds", Number(e.target.value))} />
            </Field>
          </div>
          <div>
            <p className="text-sm font-medium">Variables</p>
            <p className="mb-2 text-xs text-muted-foreground">
              Used as <code>{"{{name}}"}</code> in steps. Secret values are encrypted, never shown again, masked in logs and never sent to AI. Leave a secret empty to
              keep its current value.
            </p>
            <div className="space-y-2">
              {form.variables.map((v, i) => (
                <div key={i} className="flex flex-wrap items-center gap-2">
                  <Input className="w-40 font-mono text-xs" value={v.name} onChange={(e) => setVar(i, { name: e.target.value })} placeholder="name" maxLength={41} aria-label={`Variable ${i + 1} name`} />
                  <Input
                    className="min-w-40 flex-1"
                    type={v.secret ? "password" : "text"}
                    autoComplete="off"
                    value={v.value}
                    onChange={(e) => setVar(i, { value: e.target.value })}
                    placeholder={v.secret && v.is_set ? "•••••• (unchanged)" : "value"}
                    maxLength={1000}
                    aria-label={`Variable ${i + 1} value`}
                  />
                  <label className="flex items-center gap-1 text-xs">
                    <input type="checkbox" checked={v.secret} onChange={(e) => setVar(i, { secret: e.target.checked, value: "" })} /> Secret
                  </label>
                  {v.needs_reentry && <Badge tone="red">Re-enter</Badge>}
                  <Button type="button" size="icon" variant="ghost" onClick={() => set("variables", form.variables.filter((_, j) => j !== i))} aria-label={`Remove variable ${v.name}`}>
                    <Trash2 />
                  </Button>
                </div>
              ))}
              <Button type="button" size="sm" variant="outline" onClick={() => set("variables", [...form.variables, { name: "", value: "", secret: false }])}>
                <Plus /> Add variable
              </Button>
            </div>
          </div>
          <div className="flex justify-end">
            <Button type="submit" loading={save.isPending} disabled={!form.name.trim()}>
              Save
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function VerifyDialog({ env, onClose }: { env: Environment; onClose: () => void }) {
  const projectId = useProjectId();
  const { id, path } = useWorkspace();
  const qc = useQueryClient();
  const info = useQuery({
    queryKey: ["ws", id, "verification", env.id],
    queryFn: () => api<{ url: string | null; content: string; allowlisted: boolean; verified: boolean }>(path(`/projects/${projectId}/environments/${env.id}/verification`)),
  });
  const verify = useMutation({
    mutationFn: (method: "well_known" | "allowlist") =>
      api<{ message: string }>(path(`/projects/${projectId}/environments/${env.id}/verify`), { body: { method } }),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId, "environments"] });
      toast.success(r.message);
      onClose();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent title={`Verify ${env.name}`} description="TestPilot only opens sites that prove they authorised this workspace." className="max-w-xl">
        {info.isPending ? (
          <Spinner />
        ) : info.isError ? (
          <ErrorState error={info.error} />
        ) : (
          <div className="space-y-4 text-sm">
            <ol className="list-decimal space-y-2 pl-5">
              <li>
                On the site, publish a plain-text file at
                <code className="mt-1 block break-all rounded bg-muted px-2 py-1 text-xs">{info.data.url ?? "(set a valid base URL first)"}</code>
              </li>
              <li>
                Put this line in it:
                <span className="mt-1 flex items-center gap-2">
                  <code className="rounded bg-muted px-2 py-1 text-xs">{info.data.content}</code>
                  <Button size="sm" variant="outline" onClick={() => navigator.clipboard?.writeText(info.data.content).then(() => toast.success("Copied"))}>
                    <Copy /> Copy
                  </Button>
                </span>
              </li>
              <li>Click Verify. The file is fetched once, without following redirects.</li>
            </ol>
            <Alert tone="info">
              Only verify sites you own or are explicitly allowed to test. Private and internal addresses (localhost, 10.x, 192.168.x, cloud metadata) are blocked
              unless the server operator allowlisted them.
            </Alert>
            <div className="flex flex-wrap justify-end gap-2">
              {info.data.allowlisted && (
                <Button variant="outline" onClick={() => verify.mutate("allowlist")} loading={verify.isPending && verify.variables === "allowlist"}>
                  Use the operator allowlist
                </Button>
              )}
              <Button onClick={() => verify.mutate("well_known")} loading={verify.isPending && verify.variables === "well_known"} disabled={!info.data.url}>
                <ShieldCheck /> Verify
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

export default function Environments() {
  const projectId = useProjectId();
  const project = useProject(projectId);
  useDocumentTitle(`Environments · ${project.data?.name ?? ""}`);
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const envs = useEnvironments(projectId);
  const [editing, setEditing] = useState<Environment | "new" | null>(null);
  const [verifying, setVerifying] = useState<Environment | null>(null);
  const [deleting, setDeleting] = useState<Environment | null>(null);
  const remove = useMutation({
    mutationFn: (e: Environment) => api(path(`/projects/${projectId}/environments/${e.id}`), { method: "DELETE" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId, "environments"] });
      setDeleting(null);
      toast.success("Environment deleted");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const admin = can("admin");
  return (
    <>
      <PageHeader
        title="Environment settings"
        description="Where tests run: base URL, browser, viewport, timeouts and variables. Admins manage environments and verify sites."
        actions={
          admin && (
            <Button onClick={() => setEditing("new")}>
              <Plus /> New environment
            </Button>
          )
        }
      />
      {envs.isPending ? (
        <Spinner />
      ) : envs.isError ? (
        <ErrorState error={envs.error} retry={envs.refetch} />
      ) : envs.data.length === 0 ? (
        <EmptyState icon={<Globe />} title="No environments yet" description="Add the URL of a site you own, then verify it." />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {envs.data.map((e) => (
            <Card key={e.id}>
              <CardContent className="space-y-3 pt-5">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h2 className="font-semibold">{e.name}</h2>
                    <p className="truncate font-mono text-xs text-muted-foreground">{e.kind === "demo" ? "Built-in Demo Shop (served inside the runner)" : e.base_url}</p>
                  </div>
                  {e.verified ? (
                    <Badge tone="green">
                      <CheckCircle2 aria-hidden /> Verified
                    </Badge>
                  ) : (
                    <Badge tone="amber">
                      <ShieldAlert aria-hidden /> Not verified
                    </Badge>
                  )}
                </div>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                  <dt className="text-muted-foreground">Browser</dt>
                  <dd>{e.browser}</dd>
                  <dt className="text-muted-foreground">Viewport</dt>
                  <dd>
                    {e.viewport_width} × {e.viewport_height}
                  </dd>
                  <dt className="text-muted-foreground">Timeouts</dt>
                  <dd>
                    {e.step_timeout_ms / 1000} s per step · {e.test_timeout_seconds} s per test
                  </dd>
                  {e.extra_hosts.length > 0 && (
                    <>
                      <dt className="text-muted-foreground">Extra hosts</dt>
                      <dd className="truncate">{e.extra_hosts.join(", ")}</dd>
                    </>
                  )}
                  {e.verified && (
                    <>
                      <dt className="text-muted-foreground">Verified</dt>
                      <dd>
                        {e.verification_method === "demo" ? "built-in" : `${e.verified_host} via ${e.verification_method?.replace("_", "-")}`} · {formatDate(e.verified_at)}
                      </dd>
                    </>
                  )}
                </dl>
                {e.variables.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {e.variables.map((v) => (
                      <Badge key={v.name} tone={v.needs_reentry ? "red" : "neutral"}>
                        {v.secret && <KeyRound aria-hidden />}
                        {`{{${v.name}}}`}
                      </Badge>
                    ))}
                  </div>
                )}
                {admin && (
                  <div className="flex flex-wrap gap-2">
                    {!e.verified && e.kind === "url" && (
                      <Button size="sm" onClick={() => setVerifying(e)}>
                        <ShieldCheck /> Verify site
                      </Button>
                    )}
                    <Button size="sm" variant="outline" onClick={() => setEditing(e)}>
                      <Pencil /> Edit
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setDeleting(e)} aria-label={`Delete ${e.name}`}>
                      <Trash2 />
                    </Button>
                  </div>
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}
      {editing && <EnvironmentDialog env={editing === "new" ? undefined : editing} onClose={() => setEditing(null)} />}
      {verifying && <VerifyDialog env={verifying} onClose={() => setVerifying(null)} />}
      <ConfirmDialog
        open={Boolean(deleting)}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Delete ${deleting?.name}?`}
        description="Its variables are deleted. Past runs keep a snapshot of the settings they used."
        onConfirm={() => deleting && remove.mutate(deleting)}
        loading={remove.isPending}
      />
    </>
  );
}
