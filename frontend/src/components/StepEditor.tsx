import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/primitives";
import { useMeta } from "@/lib/hooks";
import type { AutomationStep, ManualStep, StepAction } from "@/lib/types";

function move<T>(list: T[], i: number, by: number): T[] {
  const j = i + by;
  if (j < 0 || j >= list.length) return list;
  const next = [...list];
  [next[i], next[j]] = [next[j], next[i]];
  return next;
}

export function ManualStepsEditor({ steps, onChange, readOnly }: { steps: ManualStep[]; onChange: (s: ManualStep[]) => void; readOnly?: boolean }) {
  const set = (i: number, patch: Partial<ManualStep>) => onChange(steps.map((s, j) => (i === j ? { ...s, ...patch } : s)));
  return (
    <div className="space-y-2">
      {steps.map((s, i) => (
        <div key={i} className="flex items-start gap-2">
          <span className="mt-2 w-6 shrink-0 text-right text-xs tabular-nums text-muted-foreground">{i + 1}.</span>
          <Input value={s.action} onChange={(e) => set(i, { action: e.target.value })} placeholder="Action" maxLength={1000} disabled={readOnly} aria-label={`Step ${i + 1} action`} />
          <Input value={s.expected} onChange={(e) => set(i, { expected: e.target.value })} placeholder="Expected result" maxLength={1000} disabled={readOnly} aria-label={`Step ${i + 1} expected result`} />
          {!readOnly && (
            <div className="flex shrink-0">
              <Button type="button" size="icon" variant="ghost" onClick={() => onChange(move(steps, i, -1))} aria-label={`Move step ${i + 1} up`} disabled={i === 0}>
                <ArrowUp />
              </Button>
              <Button type="button" size="icon" variant="ghost" onClick={() => onChange(steps.filter((_, j) => j !== i))} aria-label={`Remove step ${i + 1}`}>
                <Trash2 />
              </Button>
            </div>
          )}
        </div>
      ))}
      {!readOnly && (
        <Button type="button" size="sm" variant="outline" onClick={() => onChange([...steps, { action: "", expected: "" }])} disabled={steps.length >= 50}>
          <Plus /> Add step
        </Button>
      )}
    </div>
  );
}

const NEEDS_MATCH: StepAction[] = ["expect_text", "expect_url", "expect_title"];

/** Declarative browser steps. There is no free-form code: each step is one of the server's fixed actions. */
export function AutomationEditor({ steps, onChange, readOnly }: { steps: AutomationStep[]; onChange: (s: AutomationStep[]) => void; readOnly?: boolean }) {
  const meta = useMeta();
  const actions = meta.data?.actions ?? [];
  const info = (a: StepAction) => actions.find((x) => x.action === a);
  const set = (i: number, patch: Partial<AutomationStep>) => onChange(steps.map((s, j) => (i === j ? { ...s, ...patch } : s)));
  return (
    <div className="space-y-2">
      {steps.map((s, i) => {
        const needs = info(s.action)?.needs ?? [];
        const selectorOptional = s.action === "press";
        return (
          <div key={i} className="rounded-lg border border-border p-2">
            <div className="flex flex-wrap items-start gap-2">
              <span className="mt-2 w-6 shrink-0 text-right text-xs tabular-nums text-muted-foreground">{i + 1}.</span>
              <Select className="w-52" value={s.action} onChange={(e) => set(i, { action: e.target.value as StepAction })} disabled={readOnly} aria-label={`Step ${i + 1} action`}>
                {actions.map((a) => (
                  <option key={a.action} value={a.action} title={a.label}>
                    {a.action}
                  </option>
                ))}
              </Select>
              {(needs.includes("selector") || selectorOptional) && (
                <Input
                  className="min-w-48 flex-1 font-mono text-xs"
                  value={s.selector ?? ""}
                  onChange={(e) => set(i, { selector: e.target.value || undefined })}
                  placeholder={selectorOptional ? "Selector (optional)" : "Selector, e.g. [data-testid=submit]"}
                  maxLength={300}
                  disabled={readOnly}
                  aria-label={`Step ${i + 1} selector`}
                />
              )}
              {(needs.includes("value") || s.action === "screenshot") && (
                <Input
                  className="min-w-40 flex-1 font-mono text-xs"
                  value={s.value ?? ""}
                  onChange={(e) => set(i, { value: e.target.value || undefined })}
                  placeholder={s.action === "goto" ? "/path" : s.action === "press" ? "Enter" : s.action === "screenshot" ? "Label (optional)" : "Value or {{variable}}"}
                  maxLength={2000}
                  disabled={readOnly}
                  aria-label={`Step ${i + 1} value`}
                />
              )}
              {NEEDS_MATCH.includes(s.action) && (
                <Select className="w-28" value={s.match ?? "contains"} onChange={(e) => set(i, { match: e.target.value as "contains" | "equals" })} disabled={readOnly} aria-label={`Step ${i + 1} match`}>
                  <option value="contains">contains</option>
                  <option value="equals">equals</option>
                </Select>
              )}
              {s.action === "wait_for" && (
                <Select className="w-28" value={s.state ?? "visible"} onChange={(e) => set(i, { state: e.target.value as AutomationStep["state"] })} disabled={readOnly} aria-label={`Step ${i + 1} state`}>
                  <option value="visible">visible</option>
                  <option value="hidden">hidden</option>
                  <option value="attached">attached</option>
                  <option value="detached">detached</option>
                </Select>
              )}
              {!readOnly && (
                <div className="flex shrink-0">
                  <Button type="button" size="icon" variant="ghost" onClick={() => onChange(move(steps, i, -1))} disabled={i === 0} aria-label={`Move step ${i + 1} up`}>
                    <ArrowUp />
                  </Button>
                  <Button type="button" size="icon" variant="ghost" onClick={() => onChange(move(steps, i, 1))} disabled={i === steps.length - 1} aria-label={`Move step ${i + 1} down`}>
                    <ArrowDown />
                  </Button>
                  <Button type="button" size="icon" variant="ghost" onClick={() => onChange(steps.filter((_, j) => j !== i))} aria-label={`Remove step ${i + 1}`}>
                    <Trash2 />
                  </Button>
                </div>
              )}
            </div>
            <Input
              className="ml-8 mt-1.5 h-8 w-[calc(100%-2rem)] text-xs"
              value={s.description ?? ""}
              onChange={(e) => set(i, { description: e.target.value || undefined })}
              placeholder={info(s.action)?.label ?? "Description (optional)"}
              maxLength={300}
              disabled={readOnly}
              aria-label={`Step ${i + 1} description`}
            />
          </div>
        );
      })}
      {!readOnly && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() => onChange([...steps, steps.length === 0 ? { action: "goto", value: "/" } : { action: "click", selector: "" }])}
          disabled={steps.length >= (meta.data?.limits.max_steps_per_case ?? 50)}
        >
          <Plus /> Add step
        </Button>
      )}
    </div>
  );
}

/** Drop empty optional fields so the server's strict validation sees only what the user set. */
export function cleanAutomation(steps: AutomationStep[]): AutomationStep[] {
  return steps.map((s) => {
    const out: AutomationStep = { action: s.action };
    if (s.selector) out.selector = s.selector;
    if (s.value !== undefined && s.value !== "") out.value = s.value;
    if (s.match && s.match !== "contains") out.match = s.match;
    if (s.state && s.state !== "visible") out.state = s.state;
    if (s.timeout_ms) out.timeout_ms = s.timeout_ms;
    if (s.description) out.description = s.description;
    return out;
  });
}
