"""URL restrictions (SSRF protection), the declarative step language and result parsing."""

from __future__ import annotations

import json
from collections.abc import Callable

import pytest

from app import netguard
from app.runner import parser
from app.runner.codegen import render_case
from app.runner.dsl import AutomationError, parse_steps, placeholders
from app.runner.sandbox import Policy, Redactor, chromium_args


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://user:pass@example.com/",
        "http://example.com:22/",
        "http://example.com:5432/",
        "http://example.com:6379/",
        "http://",
    ],
)
def test_bad_urls_rejected(url: str) -> None:
    with pytest.raises(netguard.TargetError):
        netguard.parse_url(url)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.5",
        "192.168.1.1",
        "172.16.0.1",
        "169.254.169.254",
        "::1",
        "fd00::1",
        "0.0.0.0",
        "100.64.0.1",
        "::ffff:127.0.0.1",
    ],
)
def test_private_and_metadata_addresses_blocked(ip: str, fake_dns: dict[str, list[str]]) -> None:
    fake_dns["target.example.com"] = [ip]
    with pytest.raises(netguard.TargetError):
        netguard.check_url("https://target.example.com/")


def test_mixed_dns_answers_blocked(fake_dns: dict[str, list[str]]) -> None:
    fake_dns["rebind.example.com"] = ["93.184.216.34", "10.0.0.1"]
    with pytest.raises(netguard.TargetError):
        netguard.check_url("https://rebind.example.com/")


def test_public_address_allowed(fake_dns: dict[str, list[str]]) -> None:
    fake_dns["shop.example.com"] = ["93.184.216.34"]
    target = netguard.check_url("https://Shop.Example.com/path")
    assert target.host == "shop.example.com" and target.ips == ["93.184.216.34"]


def test_private_only_when_allowlisted_outside_production(
    fake_dns: dict[str, list[str]], settings_env: Callable[..., None]
) -> None:
    fake_dns["localhost"] = ["127.0.0.1"]
    with pytest.raises(netguard.TargetError):
        netguard.check_url("http://localhost:8080/")
    settings_env(TARGET_ALLOWLIST="localhost")
    assert netguard.check_url("http://localhost:8080/").ips == ["127.0.0.1"]
    # Cloud metadata stays blocked even when allowlisted.
    fake_dns["metadata.internal"] = ["169.254.169.254"]
    settings_env(TARGET_ALLOWLIST="metadata.internal", ALLOW_PRIVATE_TARGETS="true")
    with pytest.raises(netguard.TargetError):
        netguard.check_url("http://metadata.internal/")


def test_sandbox_policy_only_allows_verified_hosts() -> None:
    spec = {
        "browser": "chromium",
        "nav_hosts": {"shop.example.com": ["93.184.216.34"]},
        "sub_hosts": {"cdn.example.net": ["1.1.1.1"]},
        "max_requests": 3,
    }
    policy = Policy(spec, Redactor([]))
    assert policy.allowed("https://shop.example.com/a", navigation=True)
    assert policy.allowed("https://cdn.example.net/x.js", navigation=False)
    assert not policy.allowed("https://cdn.example.net/", navigation=True)  # sub-resources only
    pinned = Policy(
        {"browser": "chromium", "nav_hosts": {"127.0.0.1": ["127.0.0.1"]}, "ports": {"127.0.0.1": [5000]}},
        Redactor([]),
    )
    assert pinned.allowed("http://127.0.0.1:5000/shop.html", navigation=True)
    assert not pinned.allowed("http://127.0.0.1:8000/api/health", navigation=True)
    assert not pinned.allowed("ws://127.0.0.1:5432/", navigation=False)
    assert not pinned.allowed("http://127.0.0.1/", navigation=False)
    assert pinned.blocked and all("port not allowed" in b for b in pinned.blocked)
    assert not policy.allowed("https://evil.example.org/", navigation=False)
    assert not policy.allowed("file:///etc/passwd", navigation=True)
    assert policy.allowed("https://shop.example.com/b", navigation=False)
    assert not policy.allowed("https://shop.example.com/c", navigation=False)  # request cap (3)
    assert any("request limit" in b for b in policy.blocked)
    args = " ".join(chromium_args(spec))
    assert "MAP shop.example.com 93.184.216.34" in args and "MAP * ~NOTFOUND" in args


def test_dsl_validation() -> None:
    steps = parse_steps(
        [
            {"action": "goto", "value": "/login"},
            {"action": "fill", "selector": "#email", "value": "{{ user }}"},
            {"action": "press", "value": "Enter"},
            {"action": "expect_count", "selector": "li", "value": "3"},
        ],
        50,
    )
    assert placeholders(steps) == {"user"}
    bad_cases = [
        [],
        [{"action": "click", "selector": "#a"}],
        [{"action": "goto", "value": "/"}, {"action": "click"}],
        [{"action": "goto", "value": "/"}, {"action": "evaluate", "value": "1"}],
        [{"action": "goto", "value": "/{{path}}"}],
        [{"action": "goto", "value": "data:text/html,hi"}],
        [{"action": "goto", "value": "/"}, {"action": "press", "value": "$(reboot)"}],
        [{"action": "goto", "value": "/"}] * 51,
    ]
    for bad in bad_cases:
        with pytest.raises(AutomationError):
            parse_steps(bad, 50)


def test_codegen_escapes_values() -> None:
    import ast

    evil = "\"); import os; os.system('x') #"
    steps = parse_steps(
        [{"action": "goto", "value": "/"}, {"action": "fill", "selector": "#q", "value": evil}], 50
    )
    tree = ast.parse(render_case("TC-9", "Escaping", steps))
    calls = {
        n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
    }
    assert "system" not in calls
    assert not any(isinstance(n, ast.Import | ast.ImportFrom) for n in ast.walk(tree))
    assert evil in {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)}


def test_parser_normalises_and_fills_missing() -> None:
    lines = [
        "TP_STARTED {}",
        "TP_RESULT "
        + json.dumps({"id": "a", "status": "passed", "duration_ms": 5, "steps": [], "error_message": "boom"}),
        "TP_RESULT " + json.dumps({"id": "b", "status": "weird"}),
        "garbage line",
        "TP_RESULT {not json",
    ]
    parsed = parser.parse_lines(lines, ["a", "b", "c", "d"])
    a = parsed.outcomes["a"]
    assert a.status == "failed"  # a "passed" result with an error is not trusted
    assert "b" not in parsed.outcomes or parsed.outcomes["b"].status in ("error", "failed")
    parser.fill_missing(parsed, ["a", "b", "c", "d"], "timeout")
    assert parsed.outcomes["c"].status == "timed_out"
    assert parsed.outcomes["d"].status == "skipped"
    cancelled = parser.parse_lines([], ["x", "y"])
    parser.fill_missing(cancelled, ["x", "y"], "cancelled")
    assert {r.status for r in cancelled.outcomes.values()} == {"skipped"}
    crashed = parser.parse_lines([], ["x"])
    parser.fill_missing(crashed, ["x"], "crash")
    assert crashed.outcomes["x"].status == "error"
