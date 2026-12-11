"""A ready-made sample project that tests the bundled Demo Shop (an authorised target that runs inside the
sandbox). One of its cases is expected to FAIL: the Demo Shop has a deliberate off-by-one bug (it rejects the
allowed quantity 10), so the failure analysis and bug report features have something real to work on."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import Environment, Project, Requirement, SuiteCase, TestCase, TestSuite, utcnow


def _login() -> list[dict[str, Any]]:
    return [
        {"action": "goto", "value": "/index.html", "description": "Open the sign-in page"},
        {
            "action": "fill",
            "selector": "[data-testid=email]",
            "value": "{{demo_email}}",
            "description": "Enter the demo email",
        },
        {
            "action": "fill",
            "selector": "[data-testid=password]",
            "value": "{{demo_password}}",
            "description": "Enter the demo password",
        },
        {"action": "click", "selector": "[data-testid=login-submit]", "description": "Submit the form"},
        {"action": "expect_url", "value": "shop.html", "description": "The products page opens"},
    ]


REQUIREMENTS: list[dict[str, Any]] = [
    {
        "title": "Customers sign in with email and password",
        "kind": "user_story",
        "priority": "high",
        "body": "As a customer I want to sign in with my email and password so that I can buy products.",
        "acceptance_criteria": (
            "- Given valid credentials, when I sign in, then I see the products page\n"
            "- Given a wrong password, when I sign in, then I see 'Incorrect email or password.'\n"
            "- Email and password are required"
        ),
    },
    {
        "title": "Cart quantity is limited to 1-10 per item",
        "kind": "functional",
        "priority": "high",
        "body": "The quantity of each cart item must be between 1 and 10. Other values are rejected with a message.",
        "acceptance_criteria": "- Quantity must be between 1 and 10\n- Invalid quantities show 'Quantity must be between 1 and 10.'",
    },
    {
        "title": "Checkout validates the postcode",
        "kind": "acceptance",
        "priority": "medium",
        "body": "Checkout requires a full name, a 5-digit postcode and accepted terms.",
        "acceptance_criteria": "- Postcode must be exactly 5 digits\n- Full name is required\n- Terms must be accepted",
    },
]


def _cases() -> list[dict[str, Any]]:
    return [
        {
            "req": 0, "title": "Sign in with valid credentials", "category": "positive", "priority": "high",
            "steps": [{"action": "Enter the demo credentials and submit", "expected": "The products page opens"}],
            "expected_result": "The products page shows the signed-in email.",
            "automation": [*_login(), {"action": "expect_text", "selector": "[data-testid=user-email]", "value": "demo@testpilot.dev", "description": "The signed-in email is shown"}],
        },
        {
            "req": 0, "title": "Wrong password is rejected", "category": "negative", "priority": "high",
            "steps": [{"action": "Enter a wrong password and submit", "expected": "An error is shown"}],
            "expected_result": "'Incorrect email or password.' is shown and the user stays on the sign-in page.",
            "automation": [
                {"action": "goto", "value": "/index.html"},
                {"action": "fill", "selector": "[data-testid=email]", "value": "{{demo_email}}"},
                {"action": "fill", "selector": "[data-testid=password]", "value": "wrong-password"},
                {"action": "click", "selector": "[data-testid=login-submit]"},
                {"action": "expect_text", "selector": "[data-testid=login-error]", "value": "Incorrect email or password.", "match": "equals"},
            ],
        },
        {
            "req": 0, "title": "Empty email and password show a validation error", "category": "validation", "priority": "medium",
            "steps": [{"action": "Submit the empty form", "expected": "A validation message is shown"}],
            "expected_result": "'Email and password are required.' is shown.",
            "automation": [
                {"action": "goto", "value": "/index.html"},
                {"action": "click", "selector": "[data-testid=login-submit]"},
                {"action": "expect_visible", "selector": "[data-testid=login-error]"},
                {"action": "expect_text", "selector": "[data-testid=login-error]", "value": "required"},
            ],
        },
        {
            "req": 1, "title": "Boundary: quantity 1 is accepted", "category": "boundary", "priority": "high",
            "steps": [{"action": "Add a mug and set quantity 1", "expected": "Accepted"}],
            "expected_result": "No error; the line total is 12.00.",
            "automation": [
                *_login(),
                {"action": "click", "selector": "[data-testid=add-mug]"},
                {"action": "fill", "selector": "[data-testid=qty-mug]", "value": "1"},
                {"action": "press", "selector": "[data-testid=qty-mug]", "value": "Enter"},
                {"action": "expect_hidden", "selector": "[data-testid=qty-error]"},
                {"action": "expect_text", "selector": "[data-testid=line-mug]", "value": "12.00", "match": "equals"},
            ],
        },
        {
            "req": 1, "title": "Boundary: quantity 10 is accepted", "category": "boundary", "priority": "high",
            "steps": [{"action": "Add a mug and set quantity 10", "expected": "Accepted"}],
            "expected_result": "No error; the line total is 120.00. (Expected to fail on the Demo Shop: it has a deliberate off-by-one bug.)",
            "automation": [
                *_login(),
                {"action": "click", "selector": "[data-testid=add-mug]"},
                {"action": "fill", "selector": "[data-testid=qty-mug]", "value": "10"},
                {"action": "press", "selector": "[data-testid=qty-mug]", "value": "Enter"},
                {"action": "expect_hidden", "selector": "[data-testid=qty-error]", "timeout_ms": 2000, "description": "No quantity error"},
                {"action": "expect_text", "selector": "[data-testid=line-mug]", "value": "120.00", "match": "equals"},
            ],
        },
        {
            "req": 1, "title": "Boundary: quantity 11 is rejected", "category": "boundary", "priority": "high",
            "steps": [{"action": "Add a mug and set quantity 11", "expected": "Rejected with a message"}],
            "expected_result": "'Quantity must be between 1 and 10.' is shown.",
            "automation": [
                *_login(),
                {"action": "click", "selector": "[data-testid=add-mug]"},
                {"action": "fill", "selector": "[data-testid=qty-mug]", "value": "11"},
                {"action": "press", "selector": "[data-testid=qty-mug]", "value": "Enter"},
                {"action": "expect_text", "selector": "[data-testid=qty-error]", "value": "between 1 and 10"},
            ],
        },
        {
            "req": 2, "title": "Checkout rejects a 4-digit postcode", "category": "validation", "priority": "medium",
            "steps": [{"action": "Check out with postcode 1234", "expected": "Rejected"}],
            "expected_result": "'Postcode must be exactly 5 digits.' is shown.",
            "automation": [
                *_login(),
                {"action": "click", "selector": "[data-testid=add-sticker]"},
                {"action": "fill", "selector": "[data-testid=checkout-name]", "value": "Ada Lovelace"},
                {"action": "fill", "selector": "[data-testid=checkout-zip]", "value": "1234"},
                {"action": "check", "selector": "[data-testid=checkout-terms]"},
                {"action": "click", "selector": "[data-testid=place-order]"},
                {"action": "expect_text", "selector": "[data-testid=checkout-error]", "value": "exactly 5 digits"},
            ],
        },
        {
            "req": 2, "title": "Successful checkout with discount code", "category": "positive", "priority": "high",
            "steps": [{"action": "Add a T-shirt, apply SAVE10 and check out", "expected": "Order confirmed with total 22.50"}],
            "expected_result": "The confirmation shows a total of 22.50.",
            "automation": [
                *_login(),
                {"action": "click", "selector": "[data-testid=add-shirt]"},
                {"action": "fill", "selector": "[data-testid=discount-code]", "value": "save10"},
                {"action": "click", "selector": "[data-testid=apply-discount]"},
                {"action": "expect_text", "selector": "[data-testid=cart-total]", "value": "22.50", "match": "equals"},
                {"action": "fill", "selector": "[data-testid=checkout-name]", "value": "Ada Lovelace"},
                {"action": "fill", "selector": "[data-testid=checkout-zip]", "value": "12345"},
                {"action": "check", "selector": "[data-testid=checkout-terms]"},
                {"action": "click", "selector": "[data-testid=place-order]"},
                {"action": "expect_text", "selector": "[data-testid=order-confirmation]", "value": "22.50"},
                {"action": "screenshot", "value": "Order confirmation"},
            ],
        },
    ]  # fmt: skip


def create_demo_project(db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> Project:
    from app.services.environments import merge_variables

    project = Project(
        workspace_id=workspace_id,
        name="Demo Shop (sample)",
        description="Sample project testing the bundled Demo Shop. One boundary test fails on purpose: the Demo Shop rejects quantity 10.",
        created_by=user_id,
    )
    db.add(project)
    db.flush()
    reqs = []
    for i, r in enumerate(REQUIREMENTS, start=1):
        req = Requirement(
            workspace_id=workspace_id, project_id=project.id, key=f"REQ-{i}", created_by=user_id, **r
        )
        db.add(req)
        reqs.append(req)
    project.next_requirement = len(REQUIREMENTS) + 1
    db.flush()
    suite = TestSuite(
        workspace_id=workspace_id,
        project_id=project.id,
        name="Demo Shop regression",
        description="All automated Demo Shop checks.",
    )
    db.add(suite)
    db.flush()
    for i, c in enumerate(_cases(), start=1):
        tc = TestCase(
            workspace_id=workspace_id,
            project_id=project.id,
            requirement_id=reqs[c["req"]].id,
            key=f"TC-{i}",
            title=c["title"],
            steps=c["steps"],
            expected_result=c["expected_result"],
            priority=c["priority"],
            category=c["category"],
            tags=["demo", c["category"]],
            status="ready",
            source="manual",
            automation=c["automation"],
            automation_reviewed=True,
            automation_reviewed_by=user_id,
            created_by=user_id,
        )
        db.add(tc)
        db.flush()
        db.add(SuiteCase(workspace_id=workspace_id, suite_id=suite.id, test_case_id=tc.id, position=i))
    project.next_case = len(_cases()) + 1
    env = Environment(
        workspace_id=workspace_id,
        project_id=project.id,
        name="Demo Shop (built-in)",
        kind="demo",
        base_url="",
        browser="chromium",
    )
    env.variables = merge_variables(
        env,
        [
            {"name": "demo_email", "value": "demo@testpilot.dev", "secret": False},
            {"name": "demo_password", "value": "Demo-Pass-123", "secret": True},
        ],
    )
    env.verified_host, env.verified_at, env.verification_method = "demo", utcnow(), "demo"
    db.add(env)
    return project
