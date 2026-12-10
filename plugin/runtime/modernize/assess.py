"""Checks an ASSESSMENT.md before it is shared: required sections, a usable recommendation, and no credential values.

The assessment is written by the model; this is the gate that keeps its structure readable by later commands and
keeps live secrets out of a file that gets committed and passed around.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

ASSESSMENT_MD = "ASSESSMENT.md"
SECTIONS = (
    "Executive Summary", "System Inventory", "Architecture at a Glance", "Production Runtime Profile",
    "Technical Debt", "Security Findings", "Documentation Gaps", "Relative Scale", "Recommended Modernization Pattern",
)
PATTERNS = ("Rehost", "Replatform", "Refactor", "Rearchitect", "Rebuild", "Replace")
ROUTES = ("uplift", "transform", "reimagine", "none")

PATTERN_LINE = re.compile(r"^\s*[-*]\s*\*\*Pattern:\*\*\s*`?(\w+)`?", re.M)
ROUTE_LINE = re.compile(r"^\s*[-*]\s*\*\*Route:\*\*\s*`?([\w-]+)`?", re.M)

# Credential values that must never appear in a shared file. A masked preview (``****``) is fine.
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("password", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|token)\b\s*[=:]\s*[\"']?(?!\*{3})[^\s\"'`|*<>]{4,}")),
    ("url-credentials", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:(?!\*{3})[^\s@/]{3,}@")),
)


@dataclass
class Check:
    missing_sections: list[str] = field(default_factory=list)
    pattern: str | None = None
    route: str | None = None
    problems: list[tuple[str, dict]] = field(default_factory=list)  # (i18n key, values)

    @property
    def ok(self) -> bool:
        return not self.problems


def check_text(text: str) -> Check:
    result = Check()
    headings = {m.group(1).strip() for m in re.finditer(r"^#{2,3}\s+(.+?)\s*#*\s*$", text, re.M)}
    for section in SECTIONS:
        if not any(h == section or h.startswith(section + " ") or h.startswith(section + "（") or
                   h.startswith(section + "(") for h in headings):
            result.missing_sections.append(section)
    if result.missing_sections:
        result.problems.append(("assess.check.sections", {"sections": ", ".join(result.missing_sections)}))

    pattern = PATTERN_LINE.search(text)
    route = ROUTE_LINE.search(text)
    result.pattern = pattern.group(1) if pattern else None
    result.route = route.group(1) if route else None
    if result.pattern not in PATTERNS:
        result.problems.append(("assess.check.pattern", {"patterns": ", ".join(PATTERNS)}))
    if result.route not in ROUTES:
        result.problems.append(("assess.check.route", {"routes": ", ".join(ROUTES)}))

    for number, line in enumerate(text.splitlines(), start=1):
        for kind, regex in SECRET_PATTERNS:
            if regex.search(line):
                result.problems.append(("assess.check.secret", {"line": number, "kind": kind}))
                break

    if re.search(r"(?i)person[- ]?(?:months?|days?|years?)|人月|人日|人年", text):
        result.problems.append(("assess.check.timeline", {}))
    return result


def check(folder: Path) -> Check | None:
    try:
        text = (folder / ASSESSMENT_MD).read_text(encoding="utf-8")
    except OSError:
        return None
    return check_text(text)
