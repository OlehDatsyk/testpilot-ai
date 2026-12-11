"""The automation step language.

Browser tests are stored as a small declarative list of steps, not as code. The sandbox interprets the steps
with Playwright, so there is nothing to inject: a step can only do what its action allows (navigate within the
verified site, click, type, assert ...). There is no "evaluate JavaScript", no file upload and no download.

A Python Playwright script is *rendered* from the steps (codegen.py) so people can read exactly what will run
and copy it into their own repositories. That script is never executed by TestPilot.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

Action = Literal[
    "goto",
    "click",
    "hover",
    "fill",
    "press",
    "select",
    "check",
    "uncheck",
    "wait_for",
    "wait",
    "expect_visible",
    "expect_hidden",
    "expect_text",
    "expect_value",
    "expect_url",
    "expect_title",
    "expect_count",
    "screenshot",
]

ACTIONS: dict[str, dict[str, Any]] = {
    "goto": {"needs": ["value"], "label": "Open a page (path or URL on the verified site)"},
    "click": {"needs": ["selector"], "label": "Click an element"},
    "hover": {"needs": ["selector"], "label": "Hover over an element"},
    "fill": {"needs": ["selector", "value"], "label": "Type into a field (replaces its content)"},
    "press": {"needs": ["value"], "label": "Press a key (optionally in an element)"},
    "select": {"needs": ["selector", "value"], "label": "Choose an option in a <select>"},
    "check": {"needs": ["selector"], "label": "Tick a checkbox or radio button"},
    "uncheck": {"needs": ["selector"], "label": "Untick a checkbox"},
    "wait_for": {"needs": ["selector"], "label": "Wait until an element reaches a state"},
    "wait": {"needs": ["value"], "label": "Pause for a number of milliseconds (max 10000)"},
    "expect_visible": {"needs": ["selector"], "label": "Assert an element is visible", "assertion": True},
    "expect_hidden": {
        "needs": ["selector"],
        "label": "Assert an element is hidden or absent",
        "assertion": True,
    },
    "expect_text": {"needs": ["selector", "value"], "label": "Assert an element's text", "assertion": True},
    "expect_value": {"needs": ["selector", "value"], "label": "Assert a field's value", "assertion": True},
    "expect_url": {"needs": ["value"], "label": "Assert the current URL", "assertion": True},
    "expect_title": {"needs": ["value"], "label": "Assert the page title", "assertion": True},
    "expect_count": {
        "needs": ["selector", "value"],
        "label": "Assert how many elements match",
        "assertion": True,
    },
    "screenshot": {"needs": [], "label": "Take a screenshot"},
}

KEY_RE = re.compile(
    r"^(?:(?:Control|Shift|Alt|Meta)\+){0,3}(?:[A-Za-z0-9]|F[1-9]|F1[0-2]|Enter|Tab|Escape|Backspace|Delete|Space|Home|End|PageUp|PageDown|Arrow(?:Up|Down|Left|Right))$"
)
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]{0,40})\s*\}\}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    action: Action
    selector: str | None = Field(default=None, max_length=300)
    value: str | None = Field(default=None, max_length=2000)
    match: Literal["contains", "equals"] = "contains"
    state: Literal["visible", "hidden", "attached", "detached"] = "visible"
    timeout_ms: int | None = Field(default=None, ge=100, le=60_000)
    description: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _check(self) -> Step:
        spec = ACTIONS[self.action]
        for name in spec["needs"]:
            if getattr(self, name) in (None, ""):
                raise ValueError(f"'{self.action}' needs a {name}")
        for name in ("selector", "value", "description"):
            text = getattr(self, name)
            if text and _CONTROL.search(text):
                raise ValueError(f"{name} contains control characters")
        if self.selector is not None and not self.selector.strip():
            raise ValueError("selector is empty")
        if self.action == "goto":
            self._check_goto(self.value or "")
        elif self.action == "press" and not KEY_RE.match(self.value or ""):
            raise ValueError("press needs a key such as Enter, Tab, Escape, ArrowDown or Control+A")
        elif self.action == "wait":
            if not (self.value or "").isdigit() or not 0 < int(self.value or "0") <= 10_000:
                raise ValueError("wait needs a number of milliseconds between 1 and 10000")
        elif self.action == "expect_count":
            if not (self.value or "").isdigit() or int(self.value or "0") > 10_000:
                raise ValueError("expect_count needs a whole number")
        return self

    @staticmethod
    def _check_goto(value: str) -> None:
        if PLACEHOLDER_RE.search(value):
            raise ValueError("goto cannot use variables; write the path explicitly")
        lowered = value.strip().lower()
        if lowered.startswith("/"):
            if lowered.startswith("//"):
                raise ValueError("goto paths must not start with //")
            return
        if lowered.startswith(("http://", "https://")):
            return  # the runner checks that the host is the verified one
        raise ValueError("goto needs a path starting with / or a full http(s) URL on the verified site")


class AutomationError(ValueError):
    pass


def parse_steps(raw: Any, max_steps: int) -> list[Step]:
    if not isinstance(raw, list):
        raise AutomationError("Automation must be a list of steps.")
    if not raw:
        raise AutomationError("Automation needs at least one step.")
    if len(raw) > max_steps:
        raise AutomationError(f"Automation can have at most {max_steps} steps.")
    steps: list[Step] = []
    for i, item in enumerate(raw, start=1):
        try:
            steps.append(Step.model_validate(item))
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first.get("loc", ()) if p != "__root__")
            msg = str(first.get("msg", "invalid")).removeprefix("Value error, ")
            raise AutomationError(f"Step {i}: {where + ': ' if where else ''}{msg}") from exc
    if steps[0].action != "goto":
        raise AutomationError("The first step must be 'goto' so the test starts on a known page.")
    return steps


def dump_steps(steps: list[Step]) -> list[dict[str, Any]]:
    return [s.model_dump(exclude_none=True, exclude_defaults=True) | {"action": s.action} for s in steps]


def placeholders(steps: list[Step]) -> set[str]:
    names: set[str] = set()
    for s in steps:
        for text in (s.value, s.selector):
            if text:
                names.update(PLACEHOLDER_RE.findall(text))
    return names


def json_schema_for_ai() -> dict[str, Any]:
    """Strict JSON schema of one step, used for structured AI output."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "selector": {"type": "string"},
            "value": {"type": "string"},
            "match": {"type": "string", "enum": ["contains", "equals"]},
            "description": {"type": "string"},
        },
        "required": ["action", "selector", "value", "match", "description"],
    }
