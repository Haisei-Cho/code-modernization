"""Same-stack uplift: the delta catalog, the baseline (what the tests did on the old runtime), the working copy, and the
checks that make "the tests pass on the new version" mean something.

The code is kept and only what the new version breaks is changed, in a working copy ``modernized/<system>-uplifted/``
(the legacy tree is never built or touched). The baseline is the oracle: a test that passed on the old runtime and
fails on the new one is a regression; one that already failed there is not called worse. A baseline counts only when it
was recorded from the runner's own result files.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from modernize import topology as topology_mod
from modernize import verify as verify_mod

CATALOG_MD = "DELTA_CATALOG.md"
BASELINE_MD = "BASELINE.md"
BASELINE_JSON = "baseline.json"
PLAYBOOK_MD = "PLAYBOOK.md"
NOTES_MD = "UPLIFT_NOTES.md"
CATEGORIES = ("API removed", "Behavioral-silent", "Project system", "Dependency")
FIXES = ("Mechanical", "Judgment")
COPY_SKIP = {".git", ".svn", ".hg", "target", "build", "bin", "obj", "node_modules", "__pycache__", ".gradle", ".idea"}


class UpliftError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


def workcopy(root: Path, system: str) -> Path:
    return root / "modernized" / f"{system}-uplifted"


def make_workcopy(root: Path, system: str, legacy_dir: str) -> tuple[Path, bool]:
    """Copy the legacy tree to the working copy once (build output and version control left out)."""
    target = workcopy(root, system)
    if target.exists():
        return target, False
    source = root / legacy_dir / system
    if not source.is_dir():
        raise UpliftError("source.missing", path=str(source))
    shutil.copytree(source, target, ignore=lambda d, names: {n for n in names if n in COPY_SKIP})
    return target, True


# ---------------------------------------------------------------- the delta catalog

@dataclass
class Delta:
    id: str
    title: str
    category: str = ""
    fix: str = ""
    sites: list[str] = field(default_factory=list)


def parse_catalog(text: str) -> list[Delta]:
    deltas = []
    blocks = re.split(r"(?m)^###\s+", text)
    for block in blocks[1:]:
        head = re.match(r"(DELTA-\d{3,})\s*:\s*(.+)", block)
        if not head:
            continue
        delta = Delta(head.group(1), head.group(2).strip())
        category = re.search(r"^\*\*Category:\*\*\s*(.+)$", block, re.M)
        delta.category = category.group(1).strip() if category else ""
        fix = re.search(r"^\*\*Fix:\*\*\s*(\w+)", block, re.M)
        delta.fix = fix.group(1) if fix else ""
        sites = re.search(r"^\*\*Sites:\*\*\s*(.+)$", block, re.M)
        delta.sites = re.findall(r"[\w./-]+\.\w+:\d+(?:-\d+)?", sites.group(1)) if sites else []
        deltas.append(delta)
    return deltas


def check_catalog(folder: Path, tree: Path) -> tuple[list[Delta], list[tuple[str, dict]]]:
    try:
        text = (folder / CATALOG_MD).read_text(encoding="utf-8")
    except OSError:
        return [], [("uplift.catalog.missing", {})]
    deltas = parse_catalog(text)
    problems: list[tuple[str, dict]] = []
    if not deltas:
        problems.append(("uplift.catalog.empty", {}))
    for delta in deltas:
        if delta.category not in CATEGORIES:
            problems.append(("uplift.catalog.category", {"id": delta.id, "categories": ", ".join(CATEGORIES)}))
        if delta.fix not in FIXES:
            problems.append(("uplift.catalog.fix", {"id": delta.id}))
        if not delta.sites:
            problems.append(("uplift.catalog.sites", {"id": delta.id}))
        for site in delta.sites:
            relative, _, lines = site.rpartition(":")
            first = int(lines.split("-")[0])
            path = (tree / relative).resolve()
            if not path.is_relative_to(tree.resolve()) or not path.is_file():
                problems.append(("uplift.catalog.site_missing", {"id": delta.id, "site": site}))
                continue
            if first > len(path.read_text(encoding="utf-8", errors="replace").splitlines()):
                problems.append(("uplift.catalog.site_range", {"id": delta.id, "site": site}))
    return deltas, problems


# ---------------------------------------------------------------- the baseline

def _test_id(cls: str, name: str) -> str:
    return f"{cls}#{name}"


def record_baseline(root: Path, folder: Path, sources: list[Path], target_only: str = "") -> dict:
    """Copy the old runtime's result files into analysis/<system>/baseline/ and write baseline.json and BASELINE.md."""
    keep = folder / "baseline"
    keep.mkdir(parents=True, exist_ok=True)
    if target_only:
        data = {"targetOnly": target_only, "tests": {}, "recorded": []}
    else:
        copied = []
        for index, source in enumerate(sources):
            files = sorted(source.rglob("*.xml")) if source.is_dir() else [source]
            for file in files:
                if file.is_file():
                    destination = keep / f"{index}-{file.name}"
                    shutil.copyfile(file, destination)
                    copied.append(destination)
        cases = verify_mod.junit_cases(copied)
        if not cases:
            raise UpliftError("uplift.baseline.empty")
        data = {"targetOnly": "", "recorded": [p.relative_to(root).as_posix() for p in copied],
                "tests": {_test_id(c, n): s for c, n, s in cases}}
    topology_mod.write_text(folder / BASELINE_JSON, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    _write_baseline_md(folder, data)
    return data


def _write_baseline_md(folder: Path, data: dict) -> None:
    path = folder / BASELINE_MD
    approved = _approved_section(path)
    if data["targetOnly"]:
        lines = ["# Baseline", "", f"target-only: {data['targetOnly']}"]
    else:
        counts = {s: sum(1 for v in data["tests"].values() if v == s) for s in ("passed", "failed", "skipped")}
        lines = ["# Baseline", "", "Recorded: " + ", ".join(data["recorded"]), "",
                 f"Tests: {len(data['tests'])} (passed {counts['passed']}, failed {counts['failed']}, skipped {counts['skipped']})",
                 "", "| Test | Result |", "|---|---|"]
        lines += [f"| {test} | {status} |" for test, status in sorted(data["tests"].items())]
    lines += ["", approved or "## Approved differences\n\n| Test | Reason |\n|---|---|"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def _approved_section(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(r"(?ms)^## Approved differences.*", text)
    return match.group(0).rstrip() if match else ""


def approved_differences(folder: Path) -> dict[str, str]:
    section = _approved_section(folder / BASELINE_MD)
    rows = re.findall(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$", section, re.M)
    return {test: reason for test, reason in rows if test not in ("Test", "---") and not set(test) <= {"-"}}


def load_baseline(folder: Path) -> dict | None:
    try:
        data = json.loads((folder / BASELINE_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("tests"), dict) else None


def diff(folder: Path, cases: list[tuple[str, str, str]]) -> dict:
    """The new run against the baseline: regressions (passed before, failing or gone now), fixed, new."""
    baseline = load_baseline(folder)
    if baseline is None:
        raise UpliftError("uplift.baseline.missing")
    now = {_test_id(c, n): s for c, n, s in cases}
    approved = approved_differences(folder)
    regressions, removed, fixed = [], [], []
    for test, before in baseline["tests"].items():
        after = now.get(test)
        if before == "passed" and after is None:
            removed.append(test)
        elif before == "passed" and after == "failed":
            regressions.append(test)
        elif before == "failed" and after == "passed":
            fixed.append(test)
    new = sorted(t for t in now if t not in baseline["tests"])
    unapproved = [t for t in regressions + removed if t not in approved]
    return {"regressions": regressions, "removed": removed, "fixed": fixed, "new": new,
            "newFailing": sorted(t for t in new if now[t] == "failed"),
            "approved": sorted(t for t in regressions + removed if t in approved), "unapproved": unapproved,
            "targetOnly": baseline.get("targetOnly", ""), "measured": bool(baseline.get("recorded")),
            "verdict": "worse" if unapproved else "matches"}


# ---------------------------------------------------------------- tests kept, silent deltas covered

def _test_files(tree: Path) -> dict[str, list[str]]:
    out = {}
    for path in verify_mod._source_files(tree) if tree.is_dir() else []:  # noqa: SLF001 - shared walker
        if verify_mod._is_test(path.relative_to(tree)):  # noqa: SLF001
            try:
                out[path.relative_to(tree).as_posix()] = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
    return out


def tests_kept(legacy: Path, copy: Path) -> dict:
    before, after = _test_files(legacy), _test_files(copy)
    changed = []
    for name, lines in before.items():
        if name in after and lines != after[name]:
            common = len(set(lines) & set(after[name]))
            if common < 0.75 * max(1, len(lines)):
                changed.append(name)
    return {"removed": sorted(set(before) - set(after)), "added": sorted(set(after) - set(before)), "changed": changed}


def uncovered_silent_deltas(folder: Path, legacy: Path, copy: Path) -> list[str]:
    try:
        deltas = parse_catalog((folder / CATALOG_MD).read_text(encoding="utf-8"))
    except OSError:
        return []
    tests = _test_files(copy)
    text = "\n".join("\n".join(lines) for lines in tests.values())
    out = []
    for delta in deltas:
        if delta.category != "Behavioral-silent":
            continue
        files = {Path(site.rpartition(":")[0]).stem for site in delta.sites}
        if not any(stem and stem in text for stem in files):
            out.append(delta.id)
    return out
