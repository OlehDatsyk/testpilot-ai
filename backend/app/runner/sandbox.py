"""Browser sandbox process: ``python -m app.runner.sandbox`` (started only by runner/executor.py).

It reads one JSON job spec from stdin, runs every test case in a fresh browser context, and writes one
``TP_RESULT {...}`` line per case to stdout as soon as the case finishes (so a kill loses only the case in
progress), then ``TP_DONE``. It never sees the database, the API keys or the JWT secret: the executor starts it
with an empty environment apart from PATH, a private temp/home directory and the browser location.

Network policy, enforced on every request the page makes:
  * navigations of the main frame only to the verified host(s);
  * sub-resources only to the verified host(s) and the environment's extra hosts;
  * http(s) and websockets only; service workers are blocked so nothing bypasses the filter;
  * at most ``max_requests`` per test (TestPilot must not be usable as a load generator);
  * on Chromium, DNS is pinned with --host-resolver-rules to the addresses the API validated, and every other
    host fails to resolve. On Firefox/WebKit the request filter re-checks resolved addresses instead.
"""

from __future__ import annotations

import contextlib
import functools
import http.server
import ipaddress
import json
import re
import socket
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

from app.runner.dsl import PLACEHOLDER_RE, Step

MAX_CONSOLE = 60
MAX_TEXT = 600
MAX_SCREENSHOTS_PER_CASE = 5


def emit(kind: str, payload: Any = None) -> None:
    line = kind if payload is None else f"{kind} {json.dumps(payload, ensure_ascii=False)}"
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


class Redactor:
    def __init__(self, secrets: list[str]) -> None:
        self.secrets = sorted({s for s in secrets if s and len(s) >= 3}, key=len, reverse=True)

    def __call__(self, text: str, limit: int = MAX_TEXT) -> str:
        text = str(text)
        for secret in self.secrets:
            text = text.replace(secret, "[secret]")
        return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------- demo target


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


def start_demo_server(directory: str) -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietHandler, directory=directory)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


# --------------------------------------------------------------------------- network policy


def _ip_ok(ip_text: str, allow_private: bool) -> bool:
    try:
        ip = ipaddress.ip_address(ip_text.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False
    if ip.is_global:
        return True
    return allow_private and (ip.is_loopback or ip.is_private)


class Policy:
    def __init__(self, spec: dict[str, Any], redact: Redactor) -> None:
        self.nav = {h.lower(): ips for h, ips in spec.get("nav_hosts", {}).items()}
        self.sub = {h.lower(): ips for h, ips in spec.get("sub_hosts", {}).items()}
        self.private = {h.lower() for h in spec.get("allow_private_hosts", [])}
        # Hosts whose ports are pinned (the Demo Shop and private/allowlisted hosts): other ports on the same
        # host, such as the API or a database on 127.0.0.1, are never reachable.
        self.ports = {h.lower(): {int(p) for p in ports} for h, ports in spec.get("ports", {}).items()}
        self.recheck_dns = spec.get("browser") != "chromium"
        self.max_requests = int(spec.get("max_requests", 400))
        self.redact = redact
        self.requests = 0
        self.blocked: list[str] = []

    def reset(self) -> None:
        self.requests = 0
        self.blocked = []

    def _note(self, url: str, reason: str) -> None:
        if len(self.blocked) < 30:
            self.blocked.append(self.redact(f"{reason}: {url}", 300))

    def port_ok(self, url: str) -> bool:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        if host not in self.ports:
            return True
        try:
            port = parts.port or (443 if parts.scheme.lower() in ("https", "wss") else 80)
        except ValueError:
            return False
        return port in self.ports[host]

    def allowed(self, url: str, navigation: bool) -> bool:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme in ("data", "blob", "about"):
            return True
        if scheme not in ("http", "https", "ws", "wss"):
            self._note(url, "scheme not allowed")
            return False
        host = (parts.hostname or "").lower().rstrip(".")
        if host not in self.nav and (navigation or host not in self.sub):
            self._note(url, "host not verified for this environment")
            return False
        if not self.port_ok(url):
            self._note(url, "port not allowed for this environment")
            return False
        self.requests += 1
        if self.requests > self.max_requests:
            self._note(url, "request limit reached")
            return False
        if self.recheck_dns:
            try:
                port = parts.port or (443 if scheme in ("https", "wss") else 80)
                answers = {str(i[4][0]) for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
            except (OSError, ValueError):
                self._note(url, "DNS lookup failed")
                return False
            # Firefox/WebKit resolve names themselves, so the pin cannot be forced; re-check every answer.
            if not answers or not all(_ip_ok(ip, host in self.private) for ip in answers):
                self._note(url, "resolves to a blocked address")
                return False
        return True


def chromium_args(spec: dict[str, Any]) -> list[str]:
    rules = []
    for host, ips in {**spec.get("sub_hosts", {}), **spec.get("nav_hosts", {})}.items():
        try:
            literal = ipaddress.ip_address(host.strip("[]"))
        except ValueError:
            literal = None
        if literal is not None:
            # An IP literal needs no DNS, but the catch-all rule below would still swallow it. These addresses
            # were checked by netguard (and, for user targets, are the verified host itself).
            rules.append(f"EXCLUDE [{literal}]" if literal.version == 6 else f"EXCLUDE {literal}")
            continue
        if ips:
            ip = ips[0]
            rules.append(f"MAP {host} {'[' + ip + ']' if ':' in ip else ip}")
    rules.append("MAP * ~NOTFOUND")
    return [
        "--host-resolver-rules=" + ", ".join(rules),
        "--disable-dev-shm-usage",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-sync",
        "--disable-default-apps",
        "--disable-extensions",
        "--no-first-run",
        "--no-pings",
        "--metrics-recording-only",
        "--disable-features=Translate,OptimizationHints,MediaRouter,InterestFeedContentSuggestions",
        "--js-flags=--max-old-space-size=384",
    ]


# --------------------------------------------------------------------------- step execution


class StepFailure(Exception):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


def substitute(text: str | None, variables: dict[str, str]) -> str:
    if not text:
        return text or ""

    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        if name not in variables:
            raise StepFailure("configuration", f"Variable '{name}' is not defined in this environment.")
        return variables[name]

    return PLACEHOLDER_RE.sub(repl, text)


def classify(exc: BaseException) -> tuple[str, str]:
    """(error_type, message) for an exception raised by Playwright during a step."""
    name = type(exc).__name__
    text = str(exc).split("\nCall log:", 1)[0].strip()
    if isinstance(exc, StepFailure):
        return exc.kind, exc.message
    if isinstance(exc, AssertionError) or "Locator expected" in text or "Page expected" in text:
        return "assertion", text or "Assertion failed"
    if "ERR_BLOCKED_BY_CLIENT" in text or "ERR_NAME_NOT_RESOLVED" in text:
        return "blocked_request", text
    if "Target crashed" in text or "has been closed" in text or "crash" in text.lower():
        return "browser_crash", text
    if name == "TimeoutError" or "Timeout" in text:
        return "timeout", text
    if text.startswith("net::") or "ERR_" in text:
        return "navigation", text
    return "step_error", text or name


class CaseRunner:
    def __init__(self, spec: dict[str, Any], base_url: str, policy: Policy, redact: Redactor) -> None:
        self.spec = spec
        self.base_url = base_url.rstrip("/")
        self.policy = policy
        self.redact = redact
        self.variables: dict[str, str] = spec.get("variables", {})
        self.shots_dir = Path(spec["screenshot_dir"])

    def resolve_goto(self, value: str) -> str:
        if value.startswith("/"):
            return self.base_url + value
        url = urljoin(self.base_url + "/", value)
        host = (urlsplit(url).hostname or "").lower()
        if host not in self.policy.nav or not self.policy.port_ok(url):
            self.policy._note(url, "goto leaves the verified site")
            raise StepFailure(
                "blocked_request", f"goto {value!r} leaves the verified site; it was not opened."
            )
        return url

    def screenshot(self, page: Any, case_id: str, label: str, shots: list[dict[str, str]]) -> None:
        if len(shots) >= MAX_SCREENSHOTS_PER_CASE:
            return
        path = self.shots_dir / f"{case_id}-{len(shots) + 1}.jpg"
        with contextlib.suppress(Exception):
            page.screenshot(path=str(path), type="jpeg", quality=70, full_page=False, timeout=5000)
            shots.append({"file": path.name, "label": label})

    def run_step(
        self, page: Any, expect: Any, step: Step, timeout: int, case_id: str, shots: list[dict[str, str]]
    ) -> str:
        sel = substitute(step.selector, self.variables) if step.selector else ""
        val = substitute(step.value, self.variables) if step.value is not None else ""
        loc: Any = page.locator(sel) if sel else None
        a = step.action
        if a == "goto":
            response = page.goto(self.resolve_goto(step.value or "/"), timeout=timeout, wait_until="load")
            status = response.status if response else None
            if status is not None and status >= 400:
                return f"HTTP {status}"
            return f"HTTP {status}" if status else ""
        if a == "click":
            loc.click(timeout=timeout)
        elif a == "hover":
            loc.hover(timeout=timeout)
        elif a == "fill":
            loc.fill(val, timeout=timeout)
        elif a == "press":
            if loc is not None:
                loc.press(val, timeout=timeout)
            else:
                page.keyboard.press(val)
        elif a == "select":
            loc.select_option(val, timeout=timeout)
        elif a == "check":
            loc.check(timeout=timeout)
        elif a == "uncheck":
            loc.uncheck(timeout=timeout)
        elif a == "wait_for":
            loc.wait_for(state=step.state, timeout=timeout)
        elif a == "wait":
            page.wait_for_timeout(min(int(val or 0), timeout))
        elif a == "expect_visible":
            expect(loc).to_be_visible(timeout=timeout)
        elif a == "expect_hidden":
            expect(loc).to_be_hidden(timeout=timeout)
        elif a == "expect_text":
            if step.match == "equals":
                expect(loc).to_have_text(val, timeout=timeout)
            else:
                expect(loc).to_contain_text(val, timeout=timeout)
        elif a == "expect_value":
            expect(loc).to_have_value(val, timeout=timeout)
        elif a == "expect_url":
            if step.match == "equals":
                expect(page).to_have_url(val, timeout=timeout)
            else:
                expect(page).to_have_url(re.compile(re.escape(val)), timeout=timeout)
        elif a == "expect_title":
            if step.match == "equals":
                expect(page).to_have_title(val, timeout=timeout)
            else:
                expect(page).to_have_title(re.compile(re.escape(val)), timeout=timeout)
        elif a == "expect_count":
            expect(loc).to_have_count(int(val or 0), timeout=timeout)
        elif a == "screenshot":
            self.screenshot(page, case_id, step.value or step.description or "Screenshot", shots)
        return ""

    def display(self, step: Step) -> str:
        parts: list[str] = [step.action]
        if step.selector:
            parts.append(step.selector)
        if step.value is not None:
            parts.append(repr(step.value))  # {{placeholders}} are shown as written, never their values
        return self.redact(" ".join(parts), 300)

    def run_case(self, browser: Any, expect: Any, case: dict[str, Any]) -> dict[str, Any]:
        case_id = str(case["id"])
        steps = [Step.model_validate(s) for s in case["steps"]]
        step_timeout = int(self.spec.get("step_timeout_ms", 10_000))
        deadline = time.monotonic() + int(self.spec.get("test_timeout_ms", 60_000)) / 1000
        self.policy.reset()
        console: list[dict[str, str]] = []
        log: list[dict[str, Any]] = []
        shots: list[dict[str, str]] = []
        result: dict[str, Any] = {
            "id": case_id,
            "status": "passed",
            "error_type": "",
            "error_message": "",
            "failed_step": None,
        }
        started = time.monotonic()
        context = None
        page = None
        try:
            context = browser.new_context(
                viewport={
                    "width": int(self.spec.get("viewport", [1280, 720])[0]),
                    "height": int(self.spec.get("viewport", [1280, 720])[1]),
                },
                accept_downloads=False,
                service_workers="block",
                ignore_https_errors=False,
                java_script_enabled=True,
                locale="en-US",
                timezone_id="UTC",
            )
            context.set_default_timeout(step_timeout)
            context.route("**/*", lambda route: self._route(route))
            if hasattr(context, "route_web_socket"):
                context.route_web_socket(re.compile(r".*"), self._route_ws)
            page = context.new_page()
            page.on("console", lambda msg: self._console(console, msg.type, msg.text))
            page.on("pageerror", lambda err: self._console(console, "pageerror", str(err)))
            page.on("crash", lambda _p: self._console(console, "crash", "The page crashed"))
            for index, step in enumerate(steps, start=1):
                remaining_ms = int((deadline - time.monotonic()) * 1000)
                entry: dict[str, Any] = {
                    "index": index,
                    "action": step.action,
                    "description": step.description,
                    "detail": self.display(step),
                    "status": "skipped",
                    "duration_ms": 0,
                }
                log.append(entry)
                if result["status"] != "passed":
                    continue
                if remaining_ms <= 0:
                    result.update(
                        status="timed_out",
                        error_type="test_timeout",
                        failed_step=index,
                        error_message="The test case exceeded its time limit before this step.",
                    )
                    continue
                timeout = max(100, min(step.timeout_ms or step_timeout, remaining_ms))
                t0 = time.monotonic()
                try:
                    note = self.run_step(page, expect, step, timeout, case_id, shots)
                    entry["status"] = "passed"
                    if note:
                        entry["note"] = note
                except Exception as exc:
                    kind, message = classify(exc)
                    entry["status"] = "failed"
                    if kind == "timeout" and time.monotonic() >= deadline - 0.05:
                        kind, status = "test_timeout", "timed_out"
                        message = "The test case exceeded its time limit. " + message
                    elif kind in ("browser_crash", "configuration") or (
                        kind == "blocked_request" and step.action == "goto"
                    ):
                        status = "error"
                    else:
                        status = "failed"
                    result.update(
                        status=status,
                        error_type=kind,
                        error_message=self.redact(message, 2000),
                        failed_step=index,
                    )
                    entry["error"] = self.redact(message, 600)
                finally:
                    entry["duration_ms"] = int((time.monotonic() - t0) * 1000)
            if result["status"] != "passed" and page is not None:
                self.screenshot(page, case_id, "At failure", shots)
            if page is not None:
                with contextlib.suppress(Exception):
                    result["final_url"] = self.redact(page.url, 1000)
        except Exception as exc:  # browser context could not be created, browser died, ...
            kind, message = classify(exc)
            result.update(
                status="error",
                error_type=kind if kind != "step_error" else "runner_error",
                error_message=self.redact(message, 2000),
            )
        finally:
            if context is not None:
                with contextlib.suppress(Exception):
                    context.close()
        result.update(
            duration_ms=int((time.monotonic() - started) * 1000),
            step_log=log,
            console=console,
            blocked=list(self.policy.blocked),
            screenshots=shots,
        )
        return result

    def _console(self, sink: list[dict[str, str]], kind: str, text: str) -> None:
        if len(sink) < MAX_CONSOLE:
            sink.append({"type": kind, "text": self.redact(text)})

    def _route(self, route: Any) -> None:
        request = route.request
        navigation = request.is_navigation_request() and request.frame.parent_frame is None
        if self.policy.allowed(request.url, navigation):
            route.continue_()
        else:
            route.abort("blockedbyclient")

    def _route_ws(self, ws: Any) -> None:
        if self.policy.allowed(ws.url, navigation=False):
            ws.connect_to_server()
        else:
            ws.close()


def run(spec: dict[str, Any]) -> int:
    from playwright.sync_api import expect, sync_playwright

    redact = Redactor(spec.get("secret_values", []))
    server = None
    base_url = spec.get("base_url") or ""
    if spec.get("demo"):
        server, base_url = start_demo_server(spec["demo_dir"])
        spec.setdefault("nav_hosts", {})["127.0.0.1"] = ["127.0.0.1"]
        spec.setdefault("allow_private_hosts", []).append("127.0.0.1")
        spec.setdefault("ports", {})["127.0.0.1"] = [server.server_address[1]]
    policy = Policy(spec, redact)
    emit("TP_STARTED", {"base_url": "demo" if spec.get("demo") else redact(base_url, 300)})
    try:
        with sync_playwright() as pw:
            kind = spec.get("browser", "chromium")
            launcher = getattr(pw, kind)
            options: dict[str, Any] = {"headless": True, "timeout": 60_000}
            if kind == "chromium":
                options["args"] = chromium_args(spec)
            try:
                browser = launcher.launch(**options)
            except Exception as exc:
                emit(
                    "TP_FATAL",
                    {"error_type": "browser_launch", "message": redact(str(exc).split("\n")[0], 600)},
                )
                return 3
            emit("TP_BROWSER", {"name": kind, "version": browser.version})
            runner = CaseRunner(spec, base_url, policy, redact)
            try:
                for case in spec.get("cases", []):
                    emit("TP_CASE_START", {"id": case["id"]})
                    emit("TP_RESULT", runner.run_case(browser, expect, case))
            finally:
                with contextlib.suppress(Exception):
                    browser.close()
    finally:
        if server is not None:
            server.shutdown()
    emit("TP_DONE")
    return 0


def main() -> int:
    raw = sys.stdin.read(5_000_000)
    try:
        spec = json.loads(raw)
    except json.JSONDecodeError:
        emit("TP_FATAL", {"error_type": "bad_spec", "message": "The runner received an invalid job."})
        return 2
    try:
        return run(spec)
    except Exception as exc:
        emit("TP_FATAL", {"error_type": "runner_error", "message": f"{type(exc).__name__}: {str(exc)[:400]}"})
        traceback.print_exc(file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
