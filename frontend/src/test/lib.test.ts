import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanAutomation } from "@/components/StepEditor";
import { api, ApiError, filenameFromDisposition, setAccessToken } from "@/lib/api";
import { isActive } from "@/lib/hooks";
import { formatDuration, formatPercent, humanize, lines, parseTags, pluralize } from "@/lib/utils";
import { passwordProblems, safeNext } from "@/pages/Auth";

describe("formatting", () => {
  it("shows durations and percentages readably", () => {
    expect(formatDuration(850)).toBe("850 ms");
    expect(formatDuration(4200)).toBe("4.2 s");
    expect(formatDuration(125_000)).toBe("2 min 5 s");
    expect(formatDuration(null)).toBe("—");
    expect(formatPercent(87.5)).toBe("87.5%");
    expect(formatPercent(null)).toBe("—");
    expect(pluralize(1, "case")).toBe("1 case");
    expect(pluralize(3, "case")).toBe("3 cases");
    expect(humanize("timed_out")).toBe("Timed out");
  });
  it("normalises tags like the server", () => {
    expect(parseTags("Login, checkout\nlogin, ,  Smoke ")).toEqual(["login", "checkout", "smoke"]);
    expect(parseTags(Array.from({ length: 15 }, (_, i) => `t${i}`).join(","))).toHaveLength(10);
    expect(lines(" a \n\n b\n")).toEqual(["a", "b"]);
  });
  it("treats only queued and running as active", () => {
    expect(isActive("queued")).toBe(true);
    expect(isActive("running")).toBe(true);
    expect(isActive("passed")).toBe(false);
    expect(isActive(undefined)).toBe(false);
  });
});

describe("automation steps", () => {
  it("drop empty and default fields before they are sent", () => {
    expect(
      cleanAutomation([
        { action: "goto", value: "/", selector: "" },
        { action: "expect_text", selector: "h1", value: "Shop", match: "contains", description: "" },
        { action: "wait_for", selector: "#x", state: "hidden" },
      ]),
    ).toEqual([
      { action: "goto", value: "/" },
      { action: "expect_text", selector: "h1", value: "Shop" },
      { action: "wait_for", selector: "#x", state: "hidden" },
    ]);
  });
});

describe("auth helpers", () => {
  it("only redirect inside the app", () => {
    expect(safeNext("/app/projects")).toBe("/app/projects");
    expect(safeNext("//evil.example")).toBe("/app");
    expect(safeNext("https://evil.example/app")).toBe("/app");
    expect(safeNext(null)).toBe("/app");
  });
  it("explain weak passwords", () => {
    expect(passwordProblems("short")).toHaveLength(2);
    expect(passwordProblems("Long-enough-password1")).toEqual([]);
  });
});

describe("api client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    setAccessToken(null);
  });

  it("reads download names from Content-Disposition", () => {
    expect(filenameFromDisposition('attachment; filename="BUG-1.pdf"')).toBe("BUG-1.pdf");
    expect(filenameFromDisposition("attachment; filename*=UTF-8''r%C3%A9sum%C3%A9.md")).toBe("résumé.md");
    expect(filenameFromDisposition("inline")).toBeNull();
  });

  it("sends the CSRF header and the in-memory token", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    setAccessToken("tok");
    await api("/api/x", { body: { a: 1 } });
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const headers = init.headers as Record<string, string>;
    expect(headers["X-TP-Client"]).toBe("web");
    expect(headers.Authorization).toBe("Bearer tok");
    expect(init.method).toBe("POST");
  });

  it("refreshes once on 401 and retries", async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push(url);
        if (url === "/api/auth/refresh") return new Response(JSON.stringify({ access_token: "new" }), { status: 200 });
        const auth = (init.headers as Record<string, string>).Authorization;
        return auth === "Bearer new" ? new Response(JSON.stringify({ n: 1 }), { status: 200 }) : new Response("{}", { status: 401 });
      }),
    );
    setAccessToken("old");
    await expect(api<{ n: number }>("/api/y")).resolves.toEqual({ n: 1 });
    expect(calls).toEqual(["/api/y", "/api/auth/refresh", "/api/y"]);
  });

  it("surfaces the server's message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Verify the site first." }), { status: 409 })));
    const err = (await api("/api/z").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(409);
    expect(err.message).toBe("Verify the site first.");
  });
});
