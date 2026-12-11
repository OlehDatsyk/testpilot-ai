# TestPilot AI – setup and usage

## 1. Run with Docker (recommended)

Requirements: Docker Desktop (Windows, macOS) or Docker Engine with Compose v2 (Linux).

- **Windows:** double-click `Start App.bat`.
- **macOS:** double-click `Start App (Mac).command` (the first time: right-click → Open).
- **Any system:**
  ```bash
  cp .env.example .env      # then set JWT_SECRET_KEY and POSTGRES_PASSWORD to long random values
  docker compose up -d --build
  ```

The launchers create `.env` with random secrets, build the image (the first build downloads Chromium and
takes a few minutes), wait until the app is ready and open http://localhost:8099.

- Stop: `docker compose down` (data is kept). Delete everything: `docker compose down -v`.
- Logs: `docker compose logs -f app`.
- Dedicated worker instead of the embedded one:
  `EMBEDDED_WORKER=false docker compose --profile worker up -d --build`.

## 2. First steps

1. Register. You get your own workspace (you are its owner).
2. **Projects → Add Demo Shop sample** creates a project with three requirements, eight automated test cases,
   a suite and a verified environment for the bundled Demo Shop.
3. **Runs → Start run** runs the suite. TC-5 fails on purpose (the Demo Shop rejects quantity 10).
4. Open the failed result → **Analyse with rules** → **Create bug report** → export as Markdown or PDF.
5. **Requirements → Generate tests** drafts new cases from a requirement. Review them, untick what you do not
   want and save. Drafts are manual tests unless the generator could write browser steps; those must be
   approved on the case page before they can run.

## 3. Testing your own site

1. **Environments → New environment** (admins only). Enter the base URL, for example
   `https://staging.example.com`. Add variables such as `email` and a secret `password`; use them in steps as
   `{{email}}` and `{{password}}`.
2. **Verify site.** Publish a plain-text file at
   `https://staging.example.com/.well-known/testpilot-verification.txt` that contains the line shown in the
   dialog (`testpilot-verification=<your workspace token>`), then click **Verify**. The file is fetched once,
   without following redirects.
3. Write automated cases: on a test case, tick **This test case is automated** and add steps. Selectors are
   Playwright selectors (CSS such as `[data-testid=submit]`, or `text=Sign in`). The first step must open a
   page (`goto` with a path such as `/login`).
4. Put cases into a suite and run it, or select cases in the library and choose **Run selected**.

Only verify and test sites you own or are explicitly allowed to test, and prefer staging environments for
anything that changes data.

**A site on your own computer.** With Docker, set `TARGET_ALLOWLIST=host.docker.internal` in `.env`, restart,
and use `http://host.docker.internal:<port>` as the base URL; then choose **Use the operator allowlist** in the
verify dialog. In development (not Docker) use `TARGET_ALLOWLIST=localhost,127.0.0.1` or
`ALLOW_PRIVATE_TARGETS=true`. Never do this on a shared server: allowlisted hosts are testable by every
workspace.

## 4. AI (optional)

Set one of `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY` (and optionally `AI_PROVIDER` and the
model variables) and restart. Requests are billed by the provider and limited per workspace by
`AI_REQUESTS_PER_DAY_PER_WORKSPACE`. Workspace owners can switch AI off in **Settings**. Without a key the
rule-based generator and analysis are used.

What is sent: requirement text and the optional page notes you type (generation); the recorded evidence of a
failed result – step log, error, console messages, blocked requests, final URL – with secrets redacted
(analysis). Screenshots and secret values are never sent.

## 5. Configuration

All settings are environment variables (or `.env`); see [.env.example](.env.example). The important ones:

| Variable | Default | Meaning |
| --- | --- | --- |
| `JWT_SECRET_KEY` | dev value | Required in production, 32+ random characters. |
| `DATABASE_URL` | local PostgreSQL | `postgresql+psycopg://user:pass@host:5432/db` (`postgres://` is accepted). |
| `APP_ENV` | `development` | `production` enforces secrets and refuses private targets. |
| `SECRETS_ENCRYPTION_KEY` | derived | Key for secret environment variables. |
| `TARGET_ALLOWLIST` | empty | Hosts testable by every workspace without verification. |
| `ALLOW_PRIVATE_TARGETS` | `false` | Development only. |
| `SUPPORTED_BROWSERS` | `chromium` | Only browsers installed with `playwright install`. |
| `RUN_TIMEOUT_SECONDS` / `TEST_TIMEOUT_SECONDS` / `STEP_TIMEOUT_MS` | 300 / 60 / 10000 | Execution limits. |
| `RUNNER_MEMORY_MB` | 1536 | Memory cap for the sandbox process tree (runner + browser). |
| `MAX_CASES_PER_RUN` / `MAX_STEPS_PER_CASE` | 100 / 50 | Size limits. |
| `RUNS_PER_HOUR_PER_WORKSPACE` / `MAX_ACTIVE_RUNS_PER_WORKSPACE` | 30 / 2 | Abuse limits. |
| `EMBEDDED_WORKER` / `WORKER_CONCURRENCY` | `true` / 1 | Worker in the web process; parallel runs. |
| `STORAGE_BACKEND` | `database` | Screenshots in PostgreSQL (`local` uses `STORAGE_DIR`). |
| `REGISTRATION_ENABLED` | `true` | Close sign-ups. |
| `AI_PROVIDER` | `auto` | `auto`, `anthropic`, `openai`, `gemini` or `none`. |

## 6. Development setup

Requirements: Python 3.12+, Node 22, PostgreSQL 17 (or Docker for it).

```bash
# Database for development and tests
docker run -d --name testpilot-testdb -e POSTGRES_USER=testpilot -e POSTGRES_PASSWORD=testpilot \
  -e POSTGRES_DB=testpilot -p 127.0.0.1:5465:5432 postgres:17-alpine

# Backend
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m playwright install chromium               # Linux: add --with-deps
alembic upgrade head
uvicorn app.main:create_app --factory --reload --port 8000

# Frontend (second terminal)
cd frontend
npm ci
npm run dev                                          # http://localhost:5173, proxies /api to :8000
```

The default `DATABASE_URL` points to the container above (`127.0.0.1:5465`, database `testpilot`).

## 7. Tests and checks

```bash
cd backend
pytest -q                   # 80 tests; creates and empties the testpilot_test database
pytest -q -m "not browser"  # skip the tests that launch Chromium
ruff check . && ruff format --check . && mypy app && bandit -r app -ll -q
alembic check               # models and migrations agree

cd ../frontend
npm run lint && npm run typecheck && npm test && npm run build

# Whole flow against a running server (Docker or dev)
python backend/scripts/smoke_test.py http://127.0.0.1:8099
```

Tests use `TEST_DATABASE_URL` (default `postgresql+psycopg://testpilot:testpilot@127.0.0.1:5465/testpilot_test`).
They never reach the internet: AI providers, DNS and verification fetches are mocked; browser tests run
against the Demo Shop or a local server started by the test.

## 8. Deploy to Render (free)

`render.yaml` is a Blueprint for Render's free plan: one Docker web service (API, UI and embedded worker) and
one free PostgreSQL database. In Render: **New → Blueprint**, connect the repository, **Apply**. Render
generates `JWT_SECRET_KEY` and `SECRETS_ENCRYPTION_KEY`; AI keys are optional and left empty.

Free-plan limits: the service sleeps after 15 minutes idle (the first request then takes about a minute),
512 MB RAM (the Blueprint lowers the run limits so one Chromium fits), and the free database expires after
30 days. The Blueprint has been validated but not deployed by the author.

## 9. Troubleshooting

| Problem | Fix |
| --- | --- |
| Run ends with "The test runner could not start" or a browser launch error | Install Chromium: `python -m playwright install chromium` (Linux: `--with-deps`). |
| "This environment's site is not verified" | Verify the site, or use the operator allowlist for local sites (section 3). |
| "resolves to a private … address" | The host points to an internal address. Allowlist it only if it is yours. |
| Step fails with "Variable 'x' is not defined" | Add the variable to the environment, or fix the `{{name}}`. |
| Run stopped by the memory limit | Raise `RUNNER_MEMORY_MB` or test lighter pages. |
| AI buttons disabled | No provider key, AI switched off for the workspace, or the daily AI limit was reached. |
