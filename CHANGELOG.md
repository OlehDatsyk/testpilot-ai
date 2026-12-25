# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses semantic versioning.

## [1.0.1] - 2026-12-25

### Security
- Require `pypdf>=7.2,<8`: pypdf before 7.2.0 could use excessive memory while parsing a crafted PDF's
  CMaps (CVE-2026-150312).

### Changed
- CI: `pip-audit` ignores only GHSA-rr9w-vmjp-9cg9 (Pillow 13.0.0, `ImageMath` division crash; no fixed
  release yet, and the project does not use `ImageMath`). Remove the flag once Pillow ships a fix.

## [1.0.0] – 2026-12-11

### Added
- Workspaces with viewer, member, admin and owner roles, an audit log and usage limits.
- Projects, requirements and test cases with search, filters, bulk delete, duplication and export (CSV, JSON,
  Markdown, Playwright Python).
- Rule-based and AI test generation (Anthropic, OpenAI, Gemini) that returns reviewable drafts only.
- Declarative browser steps with an editor, review/approval of generated automation and a generated
  Playwright file for inspection.
- Suites, environments with encrypted secret variables, site verification through a well-known file and an
  operator allowlist.
- Sandboxed Playwright execution with run, test and step timeouts, a memory cap, a request budget, a network
  policy, cancel and crash recovery; screenshots on failure, step and console logs.
- Live run monitor, result pages with confirmed evidence, rule-based and AI failure analysis labelled as
  hypotheses, bug reports with Markdown and PDF export, and a dashboard built from recorded results.
- Bundled Demo Shop sample with a deliberate bug.
- Docker image with Chromium, Docker Compose stack, start scripts for Windows and macOS, a free Render
  Blueprint, GitHub Actions CI and an end-to-end smoke test.
