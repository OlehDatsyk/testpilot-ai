"""Exports: bug reports (Markdown, PDF) and test cases (CSV, JSON, Markdown, Playwright file)."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from app.models import BugReport, TestCase

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def safe_filename(text: str, ext: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-.")[:80] or "export"
    return f"{stem}.{ext}"


def _md_escape(text: str) -> str:
    # Neutralise HTML in exported Markdown so a report opened in a Markdown viewer cannot run script.
    return text.replace("<", "&lt;").replace(">", "&gt;")


# --------------------------------------------------------------------------- bug reports


def bug_markdown(bug: BugReport, screenshot_labels: list[str]) -> str:
    lines = [
        f"# {bug.key}: {_md_escape(bug.title)}",
        "",
        f"**Severity:** {bug.severity}  ",
        f"**Status:** {bug.status}  ",
        f"**Created:** {bug.created_at.astimezone(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "## Description",
        _md_escape(bug.description) or "_None_",
        "",
        "## Steps to reproduce",
    ]
    lines += [f"{i}. {_md_escape(s)}" for i, s in enumerate(bug.steps_to_reproduce, start=1)] or [
        "_None recorded_"
    ]
    lines += [
        "",
        "## Expected behaviour",
        _md_escape(bug.expected_behaviour) or "_None_",
        "",
        "## Actual behaviour",
        _md_escape(bug.actual_behaviour) or "_None_",
        "",
        "## Environment",
        _md_escape(bug.environment) or "_None_",
        "",
        "## Error logs",
        "```text",
        bug.error_logs.replace("```", "ˋˋˋ") or "(none)",
        "```",
        "",
        "## Screenshots",
    ]
    lines += [f"- {_md_escape(label)}" for label in screenshot_labels] or ["_None attached_"]
    lines += ["", "## Suggested fix"]
    if bug.suggested_fix:
        if bug.suggested_fix_is_hypothesis:
            lines.append("> Hypothesis (not confirmed by the test run):")
        lines.append(_md_escape(bug.suggested_fix))
    else:
        lines.append("_None_")
    lines += ["", "---", "_Exported from TestPilot AI._", ""]
    return "\n".join(lines)


@lru_cache
def _fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    try:
        pdfmetrics.registerFont(TTFont("DejaVu", str(FONT_DIR / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
        return "DejaVu", "DejaVu-Bold"
    except Exception:  # pragma: no cover - fonts are bundled
        return "Helvetica", "Helvetica-Bold"


def bug_pdf(bug: BugReport, screenshots: list[tuple[str, bytes]]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Image,
        Paragraph,
        Preformatted,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    regular, bold = _fonts()
    body = ParagraphStyle("body", fontName=regular, fontSize=10, leading=14)
    h1 = ParagraphStyle("h1", fontName=bold, fontSize=16, leading=20, spaceAfter=6)
    h2 = ParagraphStyle("h2", fontName=bold, fontSize=12, leading=16, spaceBefore=10, spaceAfter=4)
    mono = ParagraphStyle(
        "mono", fontName=regular, fontSize=8, leading=10, backColor=colors.HexColor("#f2f2ef")
    )
    note = ParagraphStyle("note", parent=body, textColor=colors.HexColor("#855400"))

    def p(text: str, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(text or "—").replace("\n", "<br/>"), style)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{bug.key} {bug.title}",
    )
    story: list[Any] = [p(f"{bug.key}: {bug.title}", h1)]
    meta = Table(
        [
            [p("Severity"), p(bug.severity)],
            [p("Status"), p(bug.status)],
            [p("Created"), p(bug.created_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC"))],
        ],
        colWidths=[35 * mm, 120 * mm],
    )
    meta.setStyle(
        TableStyle(
            [("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d9d8d2")), ("VALIGN", (0, 0), (-1, -1), "TOP")]
        )
    )
    story += [meta, p("Description", h2), p(bug.description), p("Steps to reproduce", h2)]
    story += [p(f"{i}. {s}") for i, s in enumerate(bug.steps_to_reproduce, start=1)] or [p("None recorded")]
    story += [
        p("Expected behaviour", h2),
        p(bug.expected_behaviour),
        p("Actual behaviour", h2),
        p(bug.actual_behaviour),
    ]
    story += [
        p("Environment", h2),
        p(bug.environment),
        p("Error logs", h2),
        Preformatted((bug.error_logs or "(none)")[:6000], mono, maxLineLength=110),
    ]
    story.append(p("Screenshots", h2))
    if not screenshots:
        story.append(p("None attached"))
    for label, data in screenshots[:3]:
        try:
            img = Image(io.BytesIO(data))
            ratio = img.imageHeight / float(img.imageWidth or 1)
            img.drawWidth, img.drawHeight = 160 * mm, 160 * mm * ratio
            story += [p(label), img, Spacer(1, 4 * mm)]
        except Exception:
            story.append(p(f"{label} (image could not be embedded)"))
    story.append(p("Suggested fix", h2))
    if bug.suggested_fix and bug.suggested_fix_is_hypothesis:
        story.append(p("Hypothesis - not confirmed by the test run.", note))
    story.append(p(bug.suggested_fix))
    story += [
        Spacer(1, 6 * mm),
        p(f"Exported from TestPilot AI on {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}.", note),
    ]
    doc.build(story)
    return buf.getvalue()


# --------------------------------------------------------------------------- test cases

CSV_FIELDS = [
    "key",
    "title",
    "description",
    "preconditions",
    "steps",
    "expected_result",
    "priority",
    "category",
    "tags",
    "status",
    "source",
    "requirement",
    "last_result",
]


def _cell(value: str) -> str:
    # Spreadsheet formula injection: a cell starting with = + - @ (or tab/CR) is executed by Excel/Sheets.
    if value and value[0] in "=+-@\t\r":
        return "'" + value
    return value


def case_row(tc: TestCase, requirement_key: str) -> dict[str, str]:
    steps = " | ".join(
        f"{i}. {s.get('action', '')} => {s.get('expected', '')}" for i, s in enumerate(tc.steps, start=1)
    )
    return {
        "key": tc.key,
        "title": tc.title,
        "description": tc.description,
        "preconditions": tc.preconditions,
        "steps": steps,
        "expected_result": tc.expected_result,
        "priority": tc.priority,
        "category": tc.category,
        "tags": ", ".join(tc.tags),
        "status": tc.status,
        "source": tc.source,
        "requirement": requirement_key,
        "last_result": tc.last_result or "not run",
    }


def cases_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _cell(str(v)) for k, v in row.items()})
    return buf.getvalue()


def cases_json(cases: list[TestCase], req_keys: dict[Any, str]) -> str:
    out = []
    for tc in cases:
        out.append(
            {
                **case_row(tc, req_keys.get(tc.requirement_id, "")),
                "steps": tc.steps,
                "tags": tc.tags,
                "automation": tc.automation,
                "automation_reviewed": tc.automation_reviewed,
            }
        )
    return json.dumps(
        {"exported_at": datetime.now(UTC).isoformat(), "test_cases": out}, indent=2, ensure_ascii=False
    )


def cases_markdown(cases: list[TestCase], req_keys: dict[Any, str], project_name: str) -> str:
    lines = [f"# Test cases - {_md_escape(project_name)}", ""]
    for tc in cases:
        lines += [
            f"## {tc.key}: {_md_escape(tc.title)}",
            "",
            f"- Priority: {tc.priority} · Category: {tc.category} · Status: {tc.status} · Last result: {tc.last_result or 'not run'}",
        ]
        if req_keys.get(tc.requirement_id):
            lines.append(f"- Requirement: {req_keys[tc.requirement_id]}")
        if tc.tags:
            lines.append(f"- Tags: {', '.join(tc.tags)}")
        if tc.description:
            lines += ["", _md_escape(tc.description)]
        if tc.preconditions:
            lines += ["", f"**Preconditions:** {_md_escape(tc.preconditions)}"]
        if tc.steps:
            lines += ["", "| # | Action | Expected |", "|---|---|---|"]
            lines += [
                f"| {i} | {_md_escape(s.get('action', '')).replace('|', '/')} | {_md_escape(s.get('expected', '')).replace('|', '/')} |"
                for i, s in enumerate(tc.steps, start=1)
            ]
        if tc.expected_result:
            lines += ["", f"**Expected result:** {_md_escape(tc.expected_result)}"]
        lines.append("")
    return "\n".join(lines)
