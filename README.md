# TestPilot AI

Write requirements, turn them into test cases (by hand, with built-in rules or with AI), organise them into
suites, and run them in a real headless browser against sites you are authorised to test. Results show what
actually happened: the step log, the browser console, blocked requests and a screenshot of the failure. From
a failure you can get an analysis and a bug report you can export as Markdown or PDF.

![CI](https://github.com/OlehDatsyk/testpilot-ai/actions/workflows/ci.yml/badge.svg)

> **Status: v1.0.0, a tested portfolio/MVP project.** The AI providers were only tested with simulated
> responses, and no public deployment exists yet (a free Render Blueprint is included).
> [PROJECT_REVIEW.md](PROJECT_REVIEW.md) lists what was tested, what the audit found and the known limitations.

## Try it in two minutes

1. Start it (Docker Desktop required): double-click **Start App.bat** (Windows) or **Start App (Mac).command**,
   or run `docker compose up --build` after copying `.env.example` to `.env`. Open http://localhost:8099.
2. Create an account, go to **Projects** and click **Add Demo Shop sample**.
3. Open **Runs → Start run**. Eight tests run against the bundled Demo Shop in about 15 seconds.
   Seven pass; *TC-5 Boundary: quantity 10 is accepted* fails, because the Demo Shop has a deliberate
   off-by-one bug.
4. Open the failed result: the failing step, the screenshot, **Analyse with rules**, then **Create bug report**
   and export it.

## What it does

**Projects, requirements and test cases**
- Requirements as user stories, functional requirements, acceptance criteria or free descriptions.
- Test cases with title, description, preconditions, steps, expected result, priority, category, tags, status,
  linked requirement and last execution result. A case that has never run shows **Not run**, never "passed".
- Create, edit, duplicate, delete and bulk delete. Search and filter by text, status, priority, category, tag,
  requirement, source, automation and last result. Export as CSV, JSON, Markdown or a Playwright Python file.

**Generating test cases**
- From any requirement: positive, negative, boundary, validation, regression and edge cases.
- **Rule-based** generation works offline: it reads Given/When/Then, numeric ranges, lengths and required
  fields. **AI** generation (Anthropic, OpenAI or Google Gemini, all optional) gives freer drafts.
- Everything generated is a **draft** shown for review first: untick, rename or recategorise before saving.
  AI output is validated against a schema; anything that claims a result or does not fit is dropped and
  reported. Browser automation written by AI or rules is stored as *needs review* and cannot run until a
  person approves it.

**Running tests**
- Automation is a list of declarative steps (open a page, click, fill, select, press, wait, assert text,
  value, URL, title, count, visibility, take a screenshot), edited in a form. There is no free-form code, so
  users never run scripts on the server.
- Each case can show the equivalent **Playwright Python** file for review or export. That file is never run by
  TestPilot.
- Suites with an ordered list of cases. Runs of a suite or of selected cases, with live progress and cancel.
- Environments: base URL, extra hosts for page resources (such as a CDN), browser, viewport, step and test
  timeouts, and variables. Secret variables (passwords) are encrypted, masked in the UI and redacted from logs.
- Screenshots on failure, step logs, console errors, the final URL and every request the network policy
  blocked.

**Results, analysis and bug reports**
- Run history per project and per test case. A dashboard with totals, passed/failed/errors/skipped, pass rate,
  average test time, recent runs, a 14-day trend and the most frequent failures, all from recorded results.
- Failure analysis (rules or AI): summary, possible root cause, reproduction steps, suggested fix and
  confidence. The page separates **Confirmed test output** (what the runner recorded) from the analysis,
  which is always labelled as a **hypothesis**.
- Bug reports pre-filled from a failure (title, description, steps, expected and actual behaviour,
  environment, error logs, screenshots, severity, suggested fix), editable, exported as Markdown or PDF.

**Teams**
- Workspaces with viewer, member, admin and owner roles, an audit log and usage limits. Another workspace's
  data always returns 404.

## Supported browsers

**Chromium** (Playwright's headless Chromium) is the only browser installed and tested, locally, in CI and in
the Docker image. The code accepts `firefox` and `webkit` in `SUPPORTED_BROWSERS`, but they are not installed
in the image and have not been tested; list them only after `playwright install firefox webkit`.

## How testing stays safe

TestPilot drives a real browser, so it must not become a tool for attacking other people's systems or the
server it runs on. In short (details in [SECURITY.md](SECURITY.md)):

- **Only authorised targets.** A site can be tested only after it publishes the workspace's verification line
  at `/.well-known/testpilot-verification.txt`, or if the server operator allowlists it. The verification is
  bound to the host; changing the host removes it. The built-in Demo Shop needs neither.
- **No access to internal networks.** Private, loopback and link-local addresses and cloud metadata endpoints
  are refused, for every DNS answer, at verification time and again in the browser. Requests to any host
  other than the verified site (and its declared resource hosts) are blocked and listed in the result.
- **No arbitrary code.** Tests are declarative steps validated on the server. The browser runs in a separate
  sandbox process with a scrubbed environment, wall-clock, per-test and per-step timeouts, a memory cap and a
  request budget, and it is killed (with its whole process tree) on timeout or cancel.
- **AI is advisory.** AI never decides that a test passed, cannot run anything without review, never sees
  secret values or screenshots, and its analysis is labelled as a hypothesis.

## Architecture

```
React + TypeScript + Vite + Tailwind (Radix primitives, Recharts)
        │  JSON over HTTPS, access token in memory, refresh token in an httpOnly cookie
FastAPI (Pydantic v2, SQLAlchemy 2, Alembic) ── PostgreSQL (data, job queue, screenshots)
        │  job queue in PostgreSQL (SKIP LOCKED); worker embedded in the web process or separate
Executor ──► sandbox subprocess: python -m app.runner.sandbox ──► headless Chromium (Playwright)
             spec on stdin, results on stdout; timeouts, memory watch, cancel, kill-tree
```

- `backend/app/runner/` – step language (`dsl.py`), sandbox, supervisor (`executor.py`), result parser and
  Playwright code generator.
- `backend/app/netguard.py` – URL validation and SSRF checks. `backend/app/ai/` – providers, generation and
  analysis. `backend/app/demo_site/` – the Demo Shop, served inside the sandbox.
- No Redis: the job queue, rate-limited usage counters and screenshots live in PostgreSQL, which keeps the
  free hosting plan to one service and one database.

## Running it

| Way | Command | Notes |
| --- | --- | --- |
| Docker (recommended) | `Start App.bat` / `Start App (Mac).command` / `docker compose up --build` | http://localhost:8099 |
| Development | see [INSTRUCTION.md](INSTRUCTION.md) | Python 3.12+, Node 22, PostgreSQL 17 |
| Render (free) | New → Blueprint → this repository | `render.yaml`; not deployed by the author |

Configuration is by environment variables; [.env.example](.env.example) lists them with defaults.
AI is optional: without a key, rule-based generation and analysis are used and the AI buttons explain why
they are disabled.

## Tests

- Backend: 80 pytest tests against PostgreSQL, including real-browser tests that run the sandbox and Chromium
  (Demo Shop results, unreviewed automation refused, step/test/run timeouts with screenshots, cancel, blocked
  metadata navigation, secret redaction, worker crash recovery, cross-host request blocking). AI providers are
  mocked; no test makes a paid request.
- Frontend: 18 Vitest tests (API client, helpers, status labels, step editors).
- `backend/scripts/smoke_test.py` runs the whole flow against a running server; CI runs it against the
  Docker image.

## Documentation

- [INSTRUCTION.md](INSTRUCTION.md) – setup, configuration, testing your own site, deployment.
- [SECURITY.md](SECURITY.md) – threat model and controls.
- [PROJECT_REVIEW.md](PROJECT_REVIEW.md) – audit findings, test results, limitations and readiness.
- [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE). DejaVu fonts (used in PDF exports) have their own license in
`backend/app/assets/fonts/`.
