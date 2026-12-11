import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Download, ListChecks, Play, Plus, Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { toast } from "sonner";
import { ErrorState, Pagination, PriorityBadge, Spinner, StatusBadge } from "@/components/common";
import { StartRunDialog } from "@/components/StartRunDialog";
import { Button } from "@/components/ui/button";
import { ConfirmDialog, DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/overlay";
import { Badge, Card, EmptyState, Input, PageHeader, Select } from "@/components/ui/primitives";
import { api, downloadFile, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useDebounced, useDocumentTitle, useProject, useProjectId, useRequirements } from "@/lib/hooks";
import type { CaseList } from "@/lib/types";
import { humanize, pluralize, timeAgo } from "@/lib/utils";
import { CATEGORIES, PRIORITIES } from "./Requirements";

const LIMIT = 50;
const FILTERS = ["status", "priority", "category", "tag", "requirement_id", "source", "last_result", "automated"] as const;

export default function Cases() {
  const projectId = useProjectId();
  const project = useProject(projectId);
  useDocumentTitle(`Test cases · ${project.data?.name ?? ""}`);
  const { id, path, can } = useWorkspace();
  const qc = useQueryClient();
  const requirements = useRequirements(projectId);
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const debouncedQ = useDebounced(q);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [running, setRunning] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const query = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
  if (debouncedQ.trim()) query.set("q", debouncedQ.trim());
  for (const f of FILTERS) {
    const v = params.get(f);
    if (v) query.set(f, v);
  }
  const cases = useQuery({
    queryKey: ["ws", id, "project", projectId, "cases", query.toString()],
    queryFn: () => api<CaseList>(path(`/projects/${projectId}/cases?${query}`)),
    placeholderData: (prev) => prev,
  });
  const setFilter = (key: (typeof FILTERS)[number], value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
    setOffset(0);
    setSelected([]);
  };
  const bulkDelete = useMutation({
    mutationFn: () => api(path(`/projects/${projectId}/cases/bulk-delete`), { body: { ids: selected } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["ws", id, "project", projectId] });
      toast.success(`${pluralize(selected.length, "test case")} deleted`);
      setSelected([]);
      setDeleting(false);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const exportAs = async (format: string, ext: string) => {
    try {
      const exportQuery = new URLSearchParams(query);
      exportQuery.delete("limit");
      exportQuery.delete("offset");
      exportQuery.set("format", format);
      await downloadFile(path(`/projects/${projectId}/cases/export?${exportQuery}`), `test-cases.${ext}`);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const items = cases.data?.items ?? [];
  const allChecked = items.length > 0 && items.every((c) => selected.includes(c.id));
  const member = can("member");
  const active = FILTERS.some((f) => params.get(f)) || Boolean(debouncedQ);

  return (
    <>
      <PageHeader
        title="Test case library"
        description="Search, filter, edit and export test cases. A result appears only after a test has actually run."
        actions={
          <>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline">
                  <Download /> Export
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onSelect={() => exportAs("csv", "csv")}>CSV (spreadsheet)</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => exportAs("json", "json")}>JSON</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => exportAs("md", "md")}>Markdown</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => exportAs("py", "py")}>Playwright Python (automated cases)</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            {member && (
              <Button asChild>
                <Link to={`/app/projects/${projectId}/cases/new`}>
                  <Plus /> New test case
                </Link>
              </Button>
            )}
          </>
        }
      />
      <Card className="mb-4 p-3">
        <div className="flex flex-wrap gap-2">
          <div className="relative min-w-56 flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-2.5 size-4 text-muted-foreground" aria-hidden />
            <Input
              className="pl-8"
              placeholder="Search title, key, description"
              value={q}
              onChange={(e) => {
                setQ(e.target.value);
                setOffset(0);
              }}
              aria-label="Search test cases"
            />
          </div>
          <Select className="w-32" aria-label="Status" value={params.get("status") ?? ""} onChange={(e) => setFilter("status", e.target.value)}>
            <option value="">Any status</option>
            <option value="draft">Draft</option>
            <option value="ready">Ready</option>
            <option value="deprecated">Deprecated</option>
          </Select>
          <Select className="w-32" aria-label="Priority" value={params.get("priority") ?? ""} onChange={(e) => setFilter("priority", e.target.value)}>
            <option value="">Any priority</option>
            {PRIORITIES.map((p) => (
              <option key={p} value={p}>
                {humanize(p)}
              </option>
            ))}
          </Select>
          <Select className="w-36" aria-label="Category" value={params.get("category") ?? ""} onChange={(e) => setFilter("category", e.target.value)}>
            <option value="">Any category</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {humanize(c)}
              </option>
            ))}
          </Select>
          <Select className="w-36" aria-label="Last result" value={params.get("last_result") ?? ""} onChange={(e) => setFilter("last_result", e.target.value)}>
            <option value="">Any result</option>
            <option value="not_run">Not run</option>
            <option value="passed">Passed</option>
            <option value="failed">Failed</option>
            <option value="error">Error</option>
            <option value="timed_out">Timed out</option>
            <option value="skipped">Skipped</option>
          </Select>
          <Select className="w-36" aria-label="Automation" value={params.get("automated") ?? ""} onChange={(e) => setFilter("automated", e.target.value)}>
            <option value="">Manual + automated</option>
            <option value="true">Automated</option>
            <option value="false">Manual only</option>
          </Select>
          <Select className="w-32" aria-label="Source" value={params.get("source") ?? ""} onChange={(e) => setFilter("source", e.target.value)}>
            <option value="">Any source</option>
            <option value="manual">Manual</option>
            <option value="ai">AI</option>
            <option value="rules">Rules</option>
          </Select>
          <Select className="w-40" aria-label="Requirement" value={params.get("requirement_id") ?? ""} onChange={(e) => setFilter("requirement_id", e.target.value)}>
            <option value="">Any requirement</option>
            {requirements.data?.map((r) => (
              <option key={r.id} value={r.id}>
                {r.key} {r.title.slice(0, 30)}
              </option>
            ))}
          </Select>
          {(cases.data?.tags.length ?? 0) > 0 && (
            <Select className="w-32" aria-label="Tag" value={params.get("tag") ?? ""} onChange={(e) => setFilter("tag", e.target.value)}>
              <option value="">Any tag</option>
              {cases.data?.tags.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
          )}
          {active && (
            <Button
              variant="ghost"
              onClick={() => {
                setQ("");
                setParams({}, { replace: true });
                setOffset(0);
              }}
            >
              Clear filters
            </Button>
          )}
        </div>
      </Card>
      {selected.length > 0 && member && (
        <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-accent/30 bg-accent/5 px-3 py-2 text-sm">
          <span className="font-medium">{pluralize(selected.length, "test case")} selected</span>
          <Button size="sm" onClick={() => setRunning(true)}>
            <Play /> Run selected
          </Button>
          <Button size="sm" variant="outline" onClick={() => setDeleting(true)}>
            <Trash2 /> Delete
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setSelected([])}>
            Clear selection
          </Button>
        </div>
      )}
      {cases.isPending ? (
        <Spinner />
      ) : cases.isError ? (
        <ErrorState error={cases.error} retry={cases.refetch} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<ListChecks />}
          title={active ? "No test cases match these filters" : "No test cases yet"}
          description={active ? undefined : "Write one by hand, or generate drafts from a requirement."}
        />
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="border-b border-border text-left text-xs text-muted-foreground">
              <tr>
                <th className="w-10 px-3 py-2">
                  <input
                    type="checkbox"
                    checked={allChecked}
                    onChange={(e) => setSelected(e.target.checked ? items.map((c) => c.id) : [])}
                    aria-label="Select all on this page"
                  />
                </th>
                <th className="px-3 py-2 font-medium">Test case</th>
                <th className="px-3 py-2 font-medium">Priority</th>
                <th className="px-3 py-2 font-medium">Category</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium">Automation</th>
                <th className="px-3 py-2 font-medium">Last result</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {items.map((c) => (
                <tr key={c.id} className="hover:bg-muted/50">
                  <td className="px-3 py-2">
                    <input
                      type="checkbox"
                      checked={selected.includes(c.id)}
                      onChange={(e) => setSelected(e.target.checked ? [...selected, c.id] : selected.filter((x) => x !== c.id))}
                      aria-label={`Select ${c.key}`}
                    />
                  </td>
                  <td className="max-w-md px-3 py-2">
                    <Link to={`/app/projects/${projectId}/cases/${c.id}`} className="font-medium text-foreground hover:underline">
                      <span className="mr-2 font-mono text-xs text-muted-foreground">{c.key}</span>
                      {c.title}
                    </Link>
                    <div className="mt-0.5 flex flex-wrap gap-1">
                      {c.requirement_key && <Badge>{c.requirement_key}</Badge>}
                      {c.source !== "manual" && (
                        <Badge tone="indigo">
                          <Bot aria-hidden /> {c.source === "ai" ? "AI draft" : "Rule draft"}
                        </Badge>
                      )}
                      {c.tags.map((t) => (
                        <Badge key={t}>#{t}</Badge>
                      ))}
                    </div>
                  </td>
                  <td className="px-3 py-2">
                    <PriorityBadge priority={c.priority} />
                  </td>
                  <td className="px-3 py-2 capitalize text-foreground/80">{humanize(c.category)}</td>
                  <td className="px-3 py-2 capitalize text-foreground/80">{c.status}</td>
                  <td className="px-3 py-2">
                    {!c.automation ? (
                      <span className="text-muted-foreground">Manual</span>
                    ) : c.automation_reviewed ? (
                      <Badge tone="green">{pluralize(c.automation.length, "step")}</Badge>
                    ) : (
                      <Badge tone="amber">Needs review</Badge>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <StatusBadge status={c.last_result} />
                    {c.last_run_at && <span className="ml-1 text-xs text-muted-foreground">{timeAgo(c.last_run_at)}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="px-3 pb-3">
            <Pagination total={cases.data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
          </div>
        </Card>
      )}
      {running && <StartRunDialog projectId={projectId} caseIds={selected} open={running} onOpenChange={setRunning} />}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={`Delete ${pluralize(selected.length, "test case")}?`}
        description="They are removed from suites too. Past run results keep their copy of the test."
        onConfirm={() => bulkDelete.mutate()}
        loading={bulkDelete.isPending}
      />
    </>
  );
}
