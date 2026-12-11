# Project review – TestPilot AI v1.0.0

Date: 2026-12-11. Scope: functionality, Playwright execution, AI reliability, security, performance and
deployment configuration. This is a self-review by the author, not an independent audit.

## Summary

TestPilot AI does what it claims: test cases can be written, generated, organised, run in a real headless
Chromium and analysed, and every figure on the dashboard comes from recorded results. The audit found and
fixed one significant security issue (other ports on the Demo Shop's loopback address were reachable from a
demo run) and several smaller ones. All checks pass. The main remaining risk is that the browser sandbox is a
separate **process**, not a separate container or VM.

**Readiness:** ready as a portfolio project and for self-hosting by a team that trusts its own members.
Before running it as an open, public multi-tenant service, run each browser in its own container or VM
(see "Remaining risks").

## What was checked

| Area | How |
| --- | --- |
| Auth, roles, workspace isolation | API tests for register/login/refresh/logout, weak passwords, missing tokens, cross-workspace 404s, viewer read-only, member vs admin rights, admins unable to grant owner. |
| Test cases, requirements, suites | CRUD, duplicate, bulk delete, filters, exports (CSV/JSON/MD/PY), limits, suite ordering. |
| AI generation and analysis | Mocked Anthropic and OpenAI providers: schema validation, invalid steps dropped, generated automation stored unreviewed, pass claims rejected, prompt injection in requirements and page output kept as data, oversized input refused, provider errors, daily quota, AI switch per workspace. |
| Playwright execution | Real Chromium in the sandbox: Demo Shop suite (7 pass, 1 deliberate failure), unreviewed automation refused, step timeout with screenshot, per-test limit, whole-run wall clock, cancel while running and while queued, blocked navigation to cloud metadata, other local ports blocked, secret redaction, missing variables, active-run limit, stale job requeue after a worker crash, allowlisted local site with cross-host and cross-port resources blocked. |
| Result parsing | Malformed and missing sandbox output (parser unit test); runs that are killed by timeouts or cancel (execution tests). |
| Reports | Bug report from a failed result (refused for passed results), Markdown escaping, PDF output, dashboard scoping. |
| URL restrictions / SSRF | Unit tests for schemes, credentials in URLs, ports, numeric host tricks, private/loopback/link-local/metadata/IPv6-mapped addresses, DNS answers, Chromium resolver pins and the in-browser policy. |
| UI | Every page clicked through in a browser against the real backend: register, Demo Shop, start run, live monitor, result with screenshot, rule analysis, bug report edit and save, dashboard, test case editor and code view, rule generation and saving drafts, URL filters, bulk delete, environment creation, verification refusal, suites, settings. |
| Deployment | Docker image built; Compose stack started; smoke test passed inside the container (Linux, non-root, real Chromium). `render.yaml` and `docker-compose.yml` validated. |

## Findings and fixes

| # | Severity | Finding | Fix |
| --- | --- | --- | --- |
| 1 | High | The sandbox's network policy checked hosts but not ports. In a Demo Shop run 127.0.0.1 is allowed, so a test could open other services on 127.0.0.1 (for example the TestPilot API in the same container); the same applied to other ports of an allowlisted private host. | Ports are pinned per host: exactly the Demo Shop's port; for private/allowlisted hosts exactly the configured port; for public hosts the site's port plus 80/443. `goto` checks ports before navigating. Tests: `test_demo_run_cannot_reach_other_local_ports`, port checks in the policy and local-site tests. |
| 2 | Medium | Concurrent run starts could both pass the active-run limit (count without a lock). | Run starts lock the workspace row before counting. |
| 3 | Medium | Saving a test case in the UI re-sent its automation, which the server treats as a human review, so generated steps could become runnable without an explicit approval. | The editor only sends automation when the user changed it; approval stays an explicit action. |
| 4 | High (deploy) | The Docker image could not install Chromium: Playwright's Node driver needs `libatomic1`, missing from the slim base image. | Installed `libatomic1`; image builds and the smoke test passes in the container. |
| 5 | Low | Environments with IP-literal hosts that can never be tested (cloud metadata, private addresses without an allowlist entry) could be saved; they failed only at verification. | Refused on save, for base URLs and extra hosts. |
| 6 | Low | The test case export ignored some library filters (requirement, source, last result, automation). | Export uses the same filters as the list. |
| 7 | Medium (found during build) | Chromium's `MAP * ~NOTFOUND` resolver rule also swallowed IP-literal targets, so Demo Shop runs errored. | IP-literal targets are excluded from the catch-all rule. |
| 8 | Medium (found during build) | Demo environments did not load their variables; a blocked `goto` was not listed in the result's blocked requests; rule analysis ignored HTTP 5xx console errors; the "automated" filter matched JSON `null`. | Fixed, each with a test. |

## Test results (2026-12-11, Windows 11 + Docker Desktop)

| Check | Result |
| --- | --- |
| Backend pytest (PostgreSQL 17, real Chromium for 14 execution tests, AI mocked) | 80 passed |
| Ruff lint and format, mypy (app, tests, scripts), Bandit (medium+) | clean |
| Alembic upgrade → downgrade → upgrade, `alembic check` | no drift |
| pip-audit | no known vulnerabilities |
| Frontend ESLint, TypeScript, Vitest (18 tests), production build | clean / 18 passed / built |
| npm audit (runtime dependencies) | 0 vulnerabilities |
| Docker image build + Compose + `smoke_test.py` in the container | 24 checks passed |

CI runs the same checks on every push and pull request, without secrets.

## AI reliability

- AI never decides that a test passed: results come only from the runner, and AI output claiming a pass is
  rejected.
- Generation returns drafts; steps are validated against the fixed action list; generated automation must be
  approved before it can run. The generated Python file is for review only and is never executed.
- Analyses are labelled as hypotheses and kept apart from the recorded evidence; confidence drops to "low"
  when the AI refers to steps or messages that are not in the evidence.
- Input size and output tokens are bounded; there is a per-workspace daily quota.
- Limitation: providers were tested only with simulated responses (no paid calls). Real model output may be
  rejected more often than in tests; the rule-based paths are the fallback.

## Performance

- Demo Shop suite (8 tests): about 12 s including browser start, locally and in Docker.
- App container at idle: about 100 MB RAM. Docker image: 1.55 GB (mostly Chromium and its libraries).
- Frontend: routes are lazy-loaded; the largest chunk is Recharts (446 KB, 128 KB gzipped), loaded only by the
  dashboard.
- One worker thread by default; runs queue in PostgreSQL. No load testing was done.

## Remaining risks and limitations

1. **Process-level sandbox.** The browser runs in a separate process with a scrubbed environment and resource
   limits, but in the same container as the API, and Chromium's own sandbox is disabled. A browser exploit
   could reach the worker. For a public multi-tenant service, run workers in separate containers or VMs.
2. **Only Chromium is installed and tested.** Firefox and WebKit are accepted by configuration but untested.
3. **Verification is a point-in-time check** of control over a host. It is not repeated before each run, and
   a host that changes owner keeps its verification until someone edits the environment.
4. **Verification fetch TOCTOU:** the peer address is checked after connecting, so a DNS-rebinding host could
   cause one GET of `/.well-known/testpilot-verification.txt` to an internal address. The response is never
   shown, only "address changed".
5. **Screenshots may contain sensitive data from the tested site.** They are private, workspace-scoped and
   deleted with their run, but they are stored in the database.
6. **In-process rate limiter**: counters are per web instance.
7. **No live deployment.** The Render Blueprint is validated but was not deployed (free plan: 512 MB RAM,
   sleeping service, database expiring after 30 days).
8. The concurrency fix (#2) is not covered by an automated concurrency test.
