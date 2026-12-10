"""Hardening: the gate for SECURITY_FINDINGS.md and the remediation patches.

The scan and the fixes are the model's; this checks what is shared: the findings document has its scorecard, coverage
gaps, findings, remediation log and patch review, and no credential value; the shareable patch holds no credential
value either and applies to the legacy tree as it is (a dry run of every hunk, without touching any file).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from modernize import assess as assess_mod

FINDINGS_MD = "SECURITY_FINDINGS.md"
PATCH = "security_remediation.patch"
LOCAL_PATCH = "security_remediation.local.patch"
SECTIONS = ("Scorecard", "Coverage gaps", "Findings", "Remediation Log", "Patch Review")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass
class Hunk:
    file: str
    start: int
    old: list[str] = field(default_factory=list)


def parse_patch(text: str) -> list[Hunk]:
    hunks: list[Hunk] = []
    current_file = None
    hunk: Hunk | None = None
    for line in text.splitlines():
        if line.startswith("--- "):
            hunk = None
        elif line.startswith("+++ "):
            path = line[4:].split("\t")[0].strip()
            current_file = path[2:] if path.startswith("b/") else path
        elif (match := HUNK.match(line)) and current_file:
            hunk = Hunk(current_file, int(match.group(1)))
            hunks.append(hunk)
        elif hunk is not None and line[:1] in (" ", "-"):
            hunk.old.append(line[1:])
        elif hunk is not None and line == "":
            hunk.old.append("")
    return hunks


def dry_run(tree: Path, text: str, fuzz: int = 50) -> list[tuple[str, dict]]:
    """Problems applying the patch to ``tree`` (nothing is written). A hunk may sit up to ``fuzz`` lines away."""
    problems: list[tuple[str, dict]] = []
    hunks = parse_patch(text)
    if not hunks:
        return [("security.patch.empty", {})]
    for hunk in hunks:
        path = (tree / hunk.file).resolve()
        if not path.is_relative_to(tree.resolve()) or not path.is_file():
            problems.append(("security.patch.no_file", {"file": hunk.file}))
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        old = [l.rstrip("\r") for l in hunk.old]
        if not old:
            continue
        start = hunk.start - 1
        candidates = sorted(range(max(0, start - fuzz), min(len(lines), start + fuzz) + 1), key=lambda i: abs(i - start))
        if not any(lines[i:i + len(old)] == old for i in candidates):
            problems.append(("security.patch.mismatch", {"file": hunk.file, "line": hunk.start}))
    return problems


def _secret_lines(text: str) -> list[int]:
    return [n for n, line in enumerate(text.splitlines(), start=1)
            if any(regex.search(line) for _kind, regex in assess_mod.SECRET_PATTERNS)]


def check(folder: Path, tree: Path) -> list[tuple[str, dict]]:
    problems: list[tuple[str, dict]] = []
    try:
        findings = (folder / FINDINGS_MD).read_text(encoding="utf-8")
    except OSError:
        return [("security.missing", {"path": str(folder / FINDINGS_MD)})]
    headings = {m.group(1).strip() for m in re.finditer(r"^##\s+(.+?)\s*$", findings, re.M)}
    missing = [s for s in SECTIONS if not any(h == s or h.startswith(s + " ") or h.startswith(s + "（") for h in headings)]
    if missing:
        problems.append(("security.sections", {"sections": ", ".join(missing)}))
    for line in _secret_lines(findings):
        problems.append(("security.secret", {"file": FINDINGS_MD, "line": line}))
    patch = folder / PATCH
    if patch.is_file():
        text = patch.read_text(encoding="utf-8", errors="replace")
        for line in _secret_lines(text):
            problems.append(("security.secret", {"file": PATCH, "line": line}))
        problems += dry_run(tree, text)
    return problems
