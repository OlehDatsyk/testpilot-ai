"""Requirements, test case CRUD, search/filter, review flags, suites and exports."""

from __future__ import annotations

import csv
import io
import json

from tests.conftest import Account, automation


def test_requirement_and_case_crud(account: Account) -> None:
    pid = account.project()["id"]
    r = account.post(f"/projects/{pid}/requirements", json={"title": "Login", "body": "Users sign in."})
    assert r.status_code == 201
    req = r.json()
    assert req["key"] == "REQ-1"
    tc = account.case(
        pid,
        title="Valid login",
        description="d",
        preconditions="User exists",
        steps=[{"action": "Open login", "expected": "Form shown"}],
        expected_result="Dashboard opens",
        priority="high",
        category="positive",
        tags=["Smoke", "login"],
        requirement_id=req["id"],
    )
    assert tc["key"] == "TC-1" and tc["tags"] == ["smoke", "login"] and tc["last_result"] is None
    assert tc["requirement_key"] == "REQ-1"
    r = account.patch(
        f"/projects/{pid}/cases/{tc['id']}", json={"title": "Valid login works", "status": "ready"}
    )
    assert r.status_code == 200 and r.json()["title"] == "Valid login works"
    dup = account.post(f"/projects/{pid}/cases/{tc['id']}/duplicate").json()
    assert dup["key"] == "TC-2" and dup["title"].startswith("Valid login works") and dup["status"] == "draft"
    assert account.delete(f"/projects/{pid}/cases/{tc['id']}").status_code == 204
    assert account.get(f"/projects/{pid}/cases/{tc['id']}").status_code == 404
    listed = account.get(f"/projects/{pid}/requirements").json()
    assert listed[0]["case_count"] == 1


def test_search_and_filters(account: Account) -> None:
    pid = account.project()["id"]
    account.case(pid, title="Checkout with card", priority="high", category="positive", tags=["payments"])
    account.case(pid, title="Checkout with empty cart", priority="low", category="negative")
    account.case(pid, title="Profile page", status="ready", automation=automation())
    q = lambda **p: account.get(f"/projects/{pid}/cases", params=p).json()  # noqa: E731
    assert q(q="checkout")["total"] == 2
    assert q(priority="high")["total"] == 1
    assert q(category="negative")["items"][0]["title"] == "Checkout with empty cart"
    assert q(tag="payments")["total"] == 1
    assert q(status="ready")["total"] == 1
    assert q(automated="true")["total"] == 1
    assert q(last_result="not_run")["total"] == 3
    assert "payments" in q()["tags"]


def test_manual_automation_is_reviewed_generated_is_not(account: Account) -> None:
    pid = account.project()["id"]
    manual = account.case(pid, automation=automation({"action": "expect_title", "value": "Shop"}))
    assert manual["automation_reviewed"] is True
    bulk = account.post(
        f"/projects/{pid}/cases/bulk",
        json={"source": "ai", "cases": [{"title": "Generated", "automation": automation()}]},
    )
    assert bulk.status_code == 201, bulk.text
    gen = bulk.json()[0]
    assert gen["automation_reviewed"] is False and gen["status"] == "draft" and gen["source"] == "ai"
    r = account.post(f"/projects/{pid}/cases/{gen['id']}/review", json={"approved": True})
    assert r.json()["automation_reviewed"] is True
    # Changing generated automation through bulk/AI paths never marks it reviewed; editing by a person does.
    r = account.patch(
        f"/projects/{pid}/cases/{gen['id']}",
        json={"automation": automation({"action": "wait", "value": "10"})},
    )
    assert r.json()["automation_reviewed"] is True


def test_invalid_automation_rejected(account: Account) -> None:
    pid = account.project()["id"]
    for bad in (
        [{"action": "click", "selector": "#x"}],  # must start with goto
        [{"action": "goto", "value": "/"}, {"action": "eval", "value": "alert(1)"}],
        [{"action": "goto", "value": "javascript:alert(1)"}],
        [{"action": "goto", "value": "/", "script": "x"}],
        [{"action": "goto", "value": "/"}, {"action": "press", "value": "rm -rf /"}],
    ):
        account.case(pid, expect=422, automation=bad)


def test_generated_python_is_inspectable_not_executed(account: Account) -> None:
    pid = account.project()["id"]
    tc = account.case(
        pid,
        automation=automation(
            {"action": "fill", "selector": "#email", "value": "{{user_email}}"},
            {"action": "expect_text", "selector": "h1", "value": "Welcome"},
        ),
    )
    code = account.get(f"/projects/{pid}/cases/{tc['id']}/code").json()["code"]
    assert "def test_tc_1" in code and "page.goto" in code and "VARS[" in code
    compile(code, "generated.py", "exec")  # valid Python, only compiled here
    for forbidden in ("subprocess", "os.system", "eval(", "exec("):
        assert forbidden not in code


def test_suite_builder_keeps_order(account: Account) -> None:
    pid = account.project()["id"]
    a, b, c = (account.case(pid, title=t) for t in ("A", "B", "C"))
    r = account.post(f"/projects/{pid}/suites", json={"name": "Smoke", "case_ids": [c["id"], a["id"]]})
    assert r.status_code == 201
    suite = r.json()
    assert suite["case_ids"] == [c["id"], a["id"]]
    r = account.patch(f"/projects/{pid}/suites/{suite['id']}", json={"case_ids": [b["id"], c["id"], a["id"]]})
    assert r.json()["case_ids"] == [b["id"], c["id"], a["id"]]


def test_exports(account: Account) -> None:
    pid = account.project()["id"]
    account.case(
        pid, title='=HYPERLINK("http://evil")', tags=["x"], steps=[{"action": "Do", "expected": "Done"}]
    )
    account.case(pid, title="Plain", automation=automation())
    r = account.get(f"/projects/{pid}/cases/export", params={"format": "csv"})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    titles = {row["title"] for row in rows}
    assert '\'=HYPERLINK("http://evil")' in titles  # formula injection neutralised
    j = account.get(f"/projects/{pid}/cases/export", params={"format": "json"}).json()
    assert len(j["test_cases"]) == 2
    md = account.get(f"/projects/{pid}/cases/export", params={"format": "md"}).text
    assert "# " in md and "Plain" in md
    py = account.get(f"/projects/{pid}/cases/export", params={"format": "py"})
    assert py.status_code == 200
    compile(py.text, "suite.py", "exec")
    assert json.dumps(j)  # serialisable


def test_case_limits_and_validation(account: Account) -> None:
    pid = account.project()["id"]
    account.case(pid, expect=422, title="")
    account.case(pid, expect=422, priority="urgent")
    account.case(pid, expect=422, steps=[{"action": "x" * 2000}])
