import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/overlay";
import { Alert, Field, Input, Select } from "@/components/ui/primitives";
import { api, errorMessage } from "@/lib/api";
import { useWorkspace } from "@/lib/auth";
import { useEnvironments, useMeta, useSuites } from "@/lib/hooks";
import type { Run } from "@/lib/types";
import { pluralize } from "@/lib/utils";

/** Start a run of a suite or of selected test cases against a verified environment. */
export function StartRunDialog({
  projectId,
  caseIds,
  suiteId: initialSuite,
  open,
  onOpenChange,
}: {
  projectId: string;
  caseIds?: string[];
  suiteId?: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const { id, path } = useWorkspace();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const meta = useMeta();
  const envs = useEnvironments(projectId);
  const suites = useSuites(projectId);
  const verified = (envs.data ?? []).filter((e) => e.verified);
  const [envId, setEnvId] = useState("");
  const [suiteId, setSuiteId] = useState(initialSuite ?? "");
  const [browser, setBrowser] = useState("");
  const [name, setName] = useState("");
  const chosenEnv = envId || verified[0]?.id || "";
  const bySelection = Boolean(caseIds?.length);
  const start = useMutation({
    mutationFn: () =>
      api<Run>(path(`/projects/${projectId}/runs`), {
        body: {
          environment_id: chosenEnv,
          ...(bySelection ? { case_ids: caseIds } : { suite_id: suiteId || suites.data?.[0]?.id }),
          ...(browser ? { browser } : {}),
          name,
        },
      }),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ["ws", id] });
      onOpenChange(false);
      toast.success("Run queued");
      navigate(`/app/runs/${run.id}`);
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const noSuite = !bySelection && (suites.data?.length ?? 0) === 0;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Start a run"
        description={bySelection ? `${pluralize(caseIds!.length, "selected test case")} will run in a real headless browser.` : "Run a test suite in a real headless browser."}
      >
        <div className="space-y-4">
          {envs.data && verified.length === 0 ? (
            <Alert tone="warning" title="No verified environment">
              Tests only run against sites that proved they authorised this workspace.{" "}
              <Link className="underline" to={`/app/projects/${projectId}/environments`} onClick={() => onOpenChange(false)}>
                Set up an environment
              </Link>
              .
            </Alert>
          ) : (
            <Field label="Environment" htmlFor="run-env">
              <Select id="run-env" value={chosenEnv} onChange={(e) => setEnvId(e.target.value)}>
                {verified.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name} {e.kind === "demo" ? "(built-in Demo Shop)" : `(${e.verified_host})`}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          {!bySelection &&
            (noSuite ? (
              <Alert tone="info">
                This project has no test suites yet.{" "}
                <Link className="underline" to={`/app/projects/${projectId}/suites`} onClick={() => onOpenChange(false)}>
                  Build one
                </Link>{" "}
                or select test cases in the library.
              </Alert>
            ) : (
              <Field label="Test suite" htmlFor="run-suite">
                <Select id="run-suite" value={suiteId || suites.data?.[0]?.id || ""} onChange={(e) => setSuiteId(e.target.value)}>
                  {suites.data?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({pluralize(s.case_count, "case")})
                    </option>
                  ))}
                </Select>
              </Field>
            ))}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Browser" htmlFor="run-browser" hint="Browsers installed on this server.">
              <Select id="run-browser" value={browser} onChange={(e) => setBrowser(e.target.value)}>
                <option value="">Environment default</option>
                {meta.data?.browsers.map((b) => (
                  <option key={b} value={b}>
                    {b}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Run name (optional)" htmlFor="run-name">
              <Input id="run-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} />
            </Field>
          </div>
          <div className="flex justify-end">
            <Button onClick={() => start.mutate()} loading={start.isPending} disabled={!chosenEnv || noSuite}>
              <Play /> Start run
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
