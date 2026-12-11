"""End-to-end smoke test against a running TestPilot AI deployment.

    python scripts/smoke_test.py http://127.0.0.1:8099

It registers two throwaway accounts, adds the Demo Shop sample and runs its suite in the real sandboxed
browser. The Demo Shop has one deliberate bug, so the expected outcome is exact: 7 passed, TC-5 failed with a
screenshot. It then checks failure analysis, bug reports and exports, the dashboard figures, that a cloud
metadata address cannot be verified as a target and that one workspace cannot read another's results.
AI is never used, so it costs nothing. Both throwaway workspaces are deleted at the end.
"""

from __future__ import annotations

import secrets
import sys
import time
from typing import Any

import httpx

HEADERS = {"X-TP-Client": "web"}


def main(base: str) -> int:
    base = base.rstrip("/")

    def check(name: str, ok: bool, detail: Any = "") -> None:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}{f' - {detail}' if detail != '' else ''}")
        if not ok:
            raise SystemExit(1)

    def account(c: httpx.Client) -> str:
        email = f"smoke-{secrets.token_hex(5)}@example.com"
        password = "Smoke-" + secrets.token_urlsafe(16)
        r = c.post(
            "/api/auth/register", json={"email": email, "password": password, "full_name": "Smoke Test"}
        )
        check("register", r.status_code == 201, r.status_code)
        c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        me = c.get("/api/auth/me").json()
        return str(me["workspaces"][0]["id"])

    with (
        httpx.Client(base_url=base, headers=HEADERS, timeout=60) as c,
        httpx.Client(base_url=base, headers=HEADERS, timeout=60) as other,
    ):
        r = c.get("/api/health")
        check("health", r.status_code == 200 and r.json().get("status") == "ok", r.text[:100])
        check("readiness", c.get("/api/health/ready").status_code == 200)
        meta = c.get("/api/meta").json()
        check("browsers offered", "chromium" in meta["browsers"], meta["browsers"])

        ws = account(c)
        w = f"/api/workspaces/{ws}"
        r = c.post(f"{w}/projects/demo")
        check("demo project", r.status_code == 201, r.text[:200])
        pid = r.json()["id"]
        envs = c.get(f"{w}/projects/{pid}/environments").json()
        suites = c.get(f"{w}/projects/{pid}/suites").json()
        check("demo environment verified", envs and envs[0]["verified"], envs)
        cases = c.get(f"{w}/projects/{pid}/cases").json()
        check("no result before execution", all(x["last_result"] is None for x in cases["items"]))

        r = c.post(
            f"{w}/projects/{pid}/runs", json={"environment_id": envs[0]["id"], "suite_id": suites[0]["id"]}
        )
        check("run queued", r.status_code == 202, r.text[:200])
        run_id = r.json()["id"]
        deadline = time.monotonic() + 300
        run: dict[str, Any] = {}
        while time.monotonic() < deadline:
            run = c.get(f"{w}/runs/{run_id}").json()
            if run["status"] not in ("queued", "running"):
                break
            time.sleep(2)
        check(
            "run finished",
            run.get("status") == "failed",
            {k: run.get(k) for k in ("status", "stage", "error")},
        )
        outcome = {res["case_key"]: res["status"] for res in run["results"]}
        check("7 passed, TC-5 failed", run["passed"] == 7 and outcome.get("TC-5") == "failed", outcome)

        failed = next(res for res in run["results"] if res["case_key"] == "TC-5")
        detail = c.get(f"{w}/results/{failed['id']}").json()
        check("failure screenshot", len(detail["screenshots"]) >= 1)
        img = c.get(f"{w}/artifacts/{detail['screenshots'][0]['id']}")
        check(
            "screenshot is a private JPEG",
            img.status_code == 200
            and img.content[:3] == b"\xff\xd8\xff"
            and "no-store" in img.headers.get("cache-control", ""),
            img.headers.get("cache-control"),
        )
        check(
            "no screenshot without a token",
            httpx.get(f"{base}{w}/artifacts/{detail['screenshots'][0]['id']}").status_code == 401,
        )

        r = c.post(f"{w}/results/{failed['id']}/analyse", json={"mode": "rules"})
        check("rule analysis", r.status_code == 201 and r.json()["hypothesis"]["summary"], r.text[:200])
        r = c.post(
            f"{w}/projects/{pid}/bugs/from-result",
            json={"result_id": failed["id"], "analysis_id": r.json()["id"]},
        )
        check("bug from result", r.status_code == 201 and r.json()["screenshot_ids"], r.text[:200])
        bug = r.json()
        md = c.get(f"{w}/projects/{pid}/bugs/{bug['id']}/export?format=md")
        pdf = c.get(f"{w}/projects/{pid}/bugs/{bug['id']}/export?format=pdf")
        check(
            "markdown export",
            md.status_code == 200 and bug["key"] in md.text and "hypothesis" in md.text.lower(),
        )
        check("pdf export", pdf.status_code == 200 and pdf.content[:5] == b"%PDF-")

        dash = c.get(f"{w}/dashboard").json()
        check(
            "dashboard from real results",
            dash["results"]["passed"] == 7 and dash["results"]["pass_rate"] == 87.5,
            dash["results"],
        )

        r = c.post(
            f"{w}/projects/{pid}/environments",
            json={"name": "metadata", "kind": "url", "base_url": "http://169.254.169.254/latest"},
        )
        if r.status_code == 201:
            v = c.post(
                f"{w}/projects/{pid}/environments/{r.json()['id']}/verify", json={"method": "well_known"}
            )
            check("metadata address cannot be verified", v.status_code == 422, v.text[:200])
        else:
            check("metadata address refused", r.status_code == 422, r.text[:200])

        ws2 = account(other)
        check(
            "other workspace cannot read results",
            other.get(f"{w}/results/{failed['id']}").status_code in (403, 404),
        )
        check(
            "other workspace cannot read screenshots",
            other.get(f"{w}/artifacts/{detail['screenshots'][0]['id']}").status_code in (403, 404),
        )

        check(
            "cleanup",
            c.delete(w).status_code == 204 and other.delete(f"/api/workspaces/{ws2}").status_code == 204,
        )
    print("All smoke checks passed.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
