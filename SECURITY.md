# Security

TestPilot AI drives a real browser on behalf of its users. That makes it useful for testing and, if left
unchecked, useful for attacking: scanning internal networks, reading cloud metadata, hammering third-party
sites or running code on the server. This document describes the threat model and the controls in place.

## Reporting a vulnerability

Please open a private security advisory on the GitHub repository (Security → Report a vulnerability) rather
than a public issue. Include steps to reproduce. There is no bug bounty.

## Threat model

| Threat | Control |
| --- | --- |
| Testing a site you are not authorised to test | Targets need proof: the workspace's line at `/.well-known/testpilot-verification.txt` on the exact host, or an operator allowlist entry (`TARGET_ALLOWLIST`). Verification is bound to the host; changing the host removes it. Runs are refused for unverified environments. |
| SSRF to internal services or cloud metadata | `netguard` validates scheme (http/https), credentials-free URLs, ports and host syntax, rejects numeric tricks (`0x7f.1`, decimal IPs), and checks **every** DNS answer. Link-local, metadata, multicast and reserved addresses are always blocked; private and loopback addresses are blocked unless the host is allowlisted (or `ALLOW_PRIVATE_TARGETS` in development). IP-literal hosts are refused when an environment is saved. Verification fetches do not follow redirects. |
| DNS rebinding during a run | The executor resolves and checks the target before the run and pins the answers into Chromium with `--host-resolver-rules`; every other name resolves to nothing. Inside the browser, `context.route` blocks any request whose host is not the verified site or a declared resource host, and IP literals are re-checked. Ports are pinned too: the Demo Shop and private/allowlisted hosts only on their exact port, so other services on 127.0.0.1 or on an allowlisted machine stay unreachable. |
| Navigating away from the verified site | `goto` steps must stay on the verified host; top-level navigations to other hosts (including redirects) are blocked and recorded in the result. Extra hosts may serve page resources but can never be navigated to. |
| Running arbitrary code on the server | There is no script upload and no shell. Tests are declarative steps validated by a strict schema (`app/runner/dsl.py`): fixed actions, length limits, no control characters, key names from an allowlist. The generated Playwright Python file is for review and export only and is never executed by TestPilot. |
| Runaway or hostile pages | The browser runs in a separate sandbox subprocess with a scrubbed environment (no database URL, keys or secrets other than the run's own variables), its own temp directory, a wall-clock limit per run, a limit per test, a timeout per step, a memory cap for the whole process tree, a request budget per test, no downloads, blocked service workers and no granted permissions. On timeout, cancel or memory overrun the whole process tree is killed. Core dumps are disabled and file sizes capped on POSIX. |
| AI output that is wrong or malicious | AI generation returns drafts only. Output is parsed against a schema; unknown fields, invalid steps and any claim that a test passed are dropped and reported. Generated automation is stored unreviewed and cannot run until a person approves it. Analyses are labelled as hypotheses, categories are validated and confidence drops to "low" when the AI cites evidence that does not exist. Prompts treat requirement text and page content as data. |
| Prompt injection through requirements or page content | The system prompt states that the content is untrusted data; outputs are validated the same way regardless. AI cannot trigger actions: it only returns JSON that a person reviews. |
| Leaking secrets | Secret variables are encrypted with Fernet (`SECRETS_ENCRYPTION_KEY`, or a key derived from `JWT_SECRET_KEY`), never returned by the API, never sent to AI, and redacted from step logs, console output, error messages and analyses. Server logs pass through a redaction filter for tokens, passwords and keys. |
| Leaking screenshots | Screenshots are private: stored in PostgreSQL (or a private directory), served only through an authenticated, workspace-scoped endpoint with `Cache-Control: private, no-store`, never as public URLs. The UI loads them as blobs. Screenshots are not sent to AI providers. |
| Cross-workspace access | Every query is scoped by workspace; objects from another workspace return 404. Roles: viewer (read), member (write tests, start runs), admin (environments, verification, members), owner. |
| Account attacks | Argon2id password hashing, short-lived JWT access tokens kept in memory, rotating refresh tokens in an httpOnly SameSite=Strict cookie scoped to `/api/auth`, a custom CSRF header, rate limits on register, login (per IP and per email), refresh, password change, verification and demo creation. |
| Abuse and cost | Per-workspace limits on runs per hour, active runs, cases per run, steps per case, AI requests per day, projects, cases and members. Request bodies are capped at 512 KB. |
| Browser-level XSS in the app | React escapes output; a strict Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff` and a referrer policy are set. Markdown exports neutralise HTML and code fences; CSV exports neutralise spreadsheet formulas. |

## Operator guidance

- Keep `TARGET_ALLOWLIST` empty on any server that other people can sign up to. An allowlisted host is
  testable by **every** workspace without verification.
- Never set `ALLOW_PRIVATE_TARGETS=true` in production (it is ignored when `APP_ENV=production`).
- Set `JWT_SECRET_KEY` (32+ random characters) and preferably a separate `SECRETS_ENCRYPTION_KEY`. Rotating
  the encryption key makes existing secret variables unreadable; they are flagged "re-enter" in the UI.
- Run the container as provided (non-root user, `shm_size` and memory limit in `docker-compose.yml`).
- Run destructive tests only against staging or test environments that you own. Do not point TestPilot at
  production sites you do not control.

## Known limitations

- The sandbox is a separate process with resource limits, not a separate container or VM. A Chromium
  zero-day could escape the browser into the worker process. For a multi-tenant service, run the worker in
  its own container (`docker compose --profile worker`) with no database credentials beyond what it needs, or
  in a dedicated VM.
- Chromium's own sandbox is disabled (Playwright's default inside containers).
- The rate limiter is in-process; with several web instances each keeps its own counters.
- Verification proves control of a host at one moment; it is not re-checked on every run.
