import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type ReactNode, useState } from "react";
import { describe, expect, it } from "vitest";
import { ConfirmedLabel, HypothesisLabel, RunBar, StatusBadge } from "@/components/common";
import { AutomationEditor, ManualStepsEditor } from "@/components/StepEditor";
import type { AutomationStep, ManualStep, Meta } from "@/lib/types";

const meta: Meta = {
  ai: { configured: false, provider: null, model: null, available_providers: [], message: "AI is off" },
  browsers: ["chromium"],
  actions: [
    { action: "goto", label: "Open a page", needs: ["value"], assertion: false },
    { action: "click", label: "Click an element", needs: ["selector"], assertion: false },
    { action: "expect_text", label: "Assert an element's text", needs: ["selector", "value"], assertion: true },
  ],
  verification: { path: "/.well-known/testpilot-verification.txt", allowlist_enabled: false },
  limits: { max_steps_per_case: 3 },
};

function withMeta(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["meta"], meta);
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

describe("status badges", () => {
  it("never show a test without a result as passed", () => {
    render(<StatusBadge status={null} />);
    expect(screen.getByText("Not run")).toBeInTheDocument();
    expect(screen.queryByText("Passed")).toBeNull();
  });
  it("name each outcome", () => {
    render(
      <>
        <StatusBadge status="timed_out" />
        <StatusBadge status="error" />
      </>,
    );
    expect(screen.getByText("Timed out")).toBeInTheDocument();
    expect(screen.getByText("Error")).toBeInTheDocument();
  });
  it("tell hypotheses apart from recorded output", () => {
    render(
      <>
        <HypothesisLabel source="ai" />
        <ConfirmedLabel />
      </>,
    );
    expect(screen.getByText("AI hypothesis")).toBeInTheDocument();
    expect(screen.getByText("Confirmed test output")).toBeInTheDocument();
  });
  it("describe run progress to screen readers", () => {
    render(<RunBar passed={2} failed={1} errored={0} skipped={0} total={5} />);
    const bar = screen.getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuenow", "3");
    expect(bar).toHaveAccessibleName("2 passed, 1 failed, 0 errors, 0 skipped of 5");
  });
});

describe("manual steps editor", () => {
  it("adds, edits and removes steps", async () => {
    const seen: ManualStep[][] = [];
    function Host() {
      const [steps, setSteps] = useState<ManualStep[]>([]);
      return (
        <ManualStepsEditor
          steps={steps}
          onChange={(s) => {
            seen.push(s);
            setSteps(s);
          }}
        />
      );
    }
    render(<Host />);
    await userEvent.click(screen.getByRole("button", { name: /Add step/ }));
    await userEvent.type(screen.getByLabelText("Step 1 action"), "Open cart");
    await userEvent.type(screen.getByLabelText("Step 1 expected result"), "Cart shows");
    expect(seen.at(-1)).toEqual([{ action: "Open cart", expected: "Cart shows" }]);
    await userEvent.click(screen.getByRole("button", { name: "Remove step 1" }));
    expect(seen.at(-1)).toEqual([]);
  });
  it("is read-only for viewers", () => {
    render(<ManualStepsEditor steps={[{ action: "a", expected: "b" }]} onChange={() => {}} readOnly />);
    expect(screen.getByLabelText("Step 1 action")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Add step/ })).toBeNull();
  });
});

describe("automation editor", () => {
  function Host({ initial }: { initial: AutomationStep[] }) {
    const [steps, setSteps] = useState(initial);
    return (
      <>
        <AutomationEditor steps={steps} onChange={setSteps} />
        <output data-testid="json">{JSON.stringify(steps)}</output>
      </>
    );
  }
  it("offers only the server's fixed actions and the fields each needs", async () => {
    withMeta(<Host initial={[{ action: "goto", value: "/" }]} />);
    const action = screen.getByLabelText("Step 1 action");
    expect([...action.querySelectorAll("option")].map((o) => o.value)).toEqual(["goto", "click", "expect_text"]);
    expect(screen.queryByLabelText("Step 1 selector")).toBeNull();
    await userEvent.selectOptions(action, "expect_text");
    expect(screen.getByLabelText("Step 1 selector")).toBeInTheDocument();
    expect(screen.getByLabelText("Step 1 match")).toBeInTheDocument();
  });
  it("reorders steps and respects the step limit", async () => {
    withMeta(<Host initial={[{ action: "goto", value: "/" }, { action: "click", selector: "#buy" }]} />);
    await userEvent.click(screen.getByRole("button", { name: "Move step 2 up" }));
    expect(JSON.parse(screen.getByTestId("json").textContent!)[0].action).toBe("click");
    await userEvent.click(screen.getByRole("button", { name: /Add step/ }));
    expect(screen.getByRole("button", { name: /Add step/ })).toBeDisabled();
  });
});
