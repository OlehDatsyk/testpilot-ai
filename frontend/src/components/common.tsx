import {
  Ban,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CircleDashed,
  Clock,
  Hourglass,
  Loader2,
  OctagonAlert,
  SkipForward,
  XCircle,
} from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Alert, Badge } from "@/components/ui/primitives";
import { ApiError, errorMessage } from "@/lib/api";
import type { Priority, ResultStatus, RunStatus } from "@/lib/types";
import { cn, formatNumber } from "@/lib/utils";

type Tone = "neutral" | "indigo" | "green" | "amber" | "red" | "blue";

const STATUS: Record<string, { tone: Tone; icon: typeof Clock; label: string }> = {
  queued: { tone: "neutral", icon: Clock, label: "Queued" },
  running: { tone: "blue", icon: Loader2, label: "Running" },
  passed: { tone: "green", icon: CheckCircle2, label: "Passed" },
  failed: { tone: "red", icon: XCircle, label: "Failed" },
  error: { tone: "amber", icon: OctagonAlert, label: "Error" },
  timed_out: { tone: "amber", icon: Hourglass, label: "Timed out" },
  cancelled: { tone: "neutral", icon: Ban, label: "Cancelled" },
  skipped: { tone: "neutral", icon: SkipForward, label: "Skipped" },
  not_run: { tone: "neutral", icon: CircleDashed, label: "Not run" },
};

/** Run or result status. "Not run" is shown for tests without a recorded result: never "passed". */
export function StatusBadge({ status, className }: { status: RunStatus | ResultStatus | "not_run" | null; className?: string }) {
  const { tone, icon: Icon, label } = STATUS[status ?? "not_run"] ?? STATUS.not_run;
  return (
    <Badge tone={tone} className={className}>
      <Icon className={cn(status === "running" && "animate-spin")} aria-hidden /> {label}
    </Badge>
  );
}

const PRIORITY_TONE: Record<Priority, Tone> = { low: "neutral", medium: "blue", high: "amber", critical: "red" };

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <Badge tone={PRIORITY_TONE[priority]} className="capitalize">
      {priority}
    </Badge>
  );
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  const notFound = error instanceof ApiError && error.status === 404;
  return (
    <Alert tone="error" title={notFound ? "Not found" : "Could not load this"}>
      <p>{errorMessage(error)}</p>
      {retry && !notFound && (
        <button className="mt-2 text-sm font-medium underline" onClick={retry}>
          Try again
        </button>
      )}
    </Alert>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-12 text-sm text-muted-foreground" role="status" aria-label={label}>
      <Loader2 className="size-5 animate-spin" aria-hidden />
    </div>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: "success" | "danger" | "warning" }) {
  return (
    <div>
      <div className="text-sm text-muted-foreground">{label}</div>
      <div className={cn("mt-0.5 text-2xl font-semibold tabular-nums", tone === "success" && "text-success", tone === "danger" && "text-danger", tone === "warning" && "text-warning")}>
        {value}
      </div>
      {hint && <div className="mt-0.5 text-xs text-muted-foreground">{hint}</div>}
    </div>
  );
}

export function Pagination({ total, limit, offset, onChange }: { total: number; limit: number; offset: number; onChange: (offset: number) => void }) {
  if (total <= limit && offset === 0) return null;
  return (
    <div className="flex items-center justify-between gap-2 pt-3 text-sm text-muted-foreground">
      <span className="tabular-nums">
        {formatNumber(Math.min(offset + 1, total))}–{formatNumber(Math.min(offset + limit, total))} of {formatNumber(total)}
      </span>
      <div className="flex gap-1">
        <Button variant="outline" size="sm" disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - limit))} aria-label="Previous page">
          <ChevronLeft />
        </Button>
        <Button variant="outline" size="sm" disabled={offset + limit >= total} onClick={() => onChange(offset + limit)} aria-label="Next page">
          <ChevronRight />
        </Button>
      </div>
    </div>
  );
}

/** Run progress: completed of total, coloured by outcome. */
export function RunBar({ passed, failed, errored, skipped, total }: { passed: number; failed: number; errored: number; skipped: number; total: number }) {
  const pct = (n: number) => (total ? `${(n / total) * 100}%` : "0%");
  return (
    <div
      className="flex h-2 w-full overflow-hidden rounded-full bg-muted"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={total}
      aria-valuenow={passed + failed + errored + skipped}
      aria-label={`${passed} passed, ${failed} failed, ${errored} errors, ${skipped} skipped of ${total}`}
    >
      <div className="bg-success" style={{ width: pct(passed) }} />
      <div className="bg-danger" style={{ width: pct(failed) }} />
      <div className="bg-warning" style={{ width: pct(errored) }} />
      <div className="bg-muted-foreground/40" style={{ width: pct(skipped) }} />
    </div>
  );
}

/** Marks content written by AI or rules as a hypothesis, as opposed to recorded facts. */
export function HypothesisLabel({ source }: { source: "ai" | "rules" }) {
  return (
    <Badge tone="amber" title="Not confirmed by the test run. Check it against the evidence.">
      {source === "ai" ? "AI hypothesis" : "Rule-based hypothesis"}
    </Badge>
  );
}

export function ConfirmedLabel() {
  return (
    <Badge tone="green" title="Recorded by the test runner">
      Confirmed test output
    </Badge>
  );
}
