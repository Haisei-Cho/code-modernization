"""The proof pack: one verdict per built module, computed by fixed rules from evidence on disk.

Inputs are what the verify skill ran, recorded in ``analysis/<system>/equivalence/test-runs.json`` as paths only
(``suites`` and ``canaries`` with their JUnit XML or raw logs, whether the legacy ran, what was left out), the per-module
``cases.json`` / ``fresh-cases.json`` (judged here byte by byte), and the rules the tests name. Counts are parsed from
those files, never typed in. Verdicts:

- NOT PROVEN: no test executed; a test fails; the canary broke nothing; an equivalence case differs (unapproved) or is
  missing.
- PARTLY PROVEN: the legacy did not run here (trace-based proof); fewer than 10 fresh inputs; a P0 rule of the module
  no passing test names; no canary evidence; no development cases; the legacy tree changed after preflight.
- PROVEN otherwise. PROVEN is evidence, not approval: a person signs VERIFICATION.md.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from modernize import equivalence as equivalence_mod
from modernize import modules as modules_mod
from modernize import rules as rules_mod
from modernize import topology as topology_mod

VERIFICATION_JSON = "VERIFICATION.json"
VERIFICATION_MD = "VERIFICATION.md"
VERDICTS = ("PROVEN", "PARTLY PROVEN", "NOT PROVEN")
FRESH_MINIMUM = 10
BUILD_DIRS = {"target", "build", "bin", "obj", "node_modules", "__pycache__", ".pytest_cache", ".gradle", ".modernize",
              "TestResults", "test-results"}
RULE_MENTION = re.compile(r"rule[-_]?0*(\d{1,4})(?!\d)", re.I)
SKIP_MARKER = re.compile(r"(?i)@disabled|@ignore|\[ignore\]|#\[ignore\]|\bxit\(|\bxdescribe|\.skip\b|@skip|pytest\.mark\.skip|\bpending\b|\btodo\b")
LOG_SUMMARIES = (
    (re.compile(r"Tests run:\s*(\d+),\s*Failures:\s*(\d+),\s*Errors:\s*(\d+),\s*Skipped:\s*(\d+)(?!.*Time elapsed)"), "maven"),
    (re.compile(r"(\d+) tests completed,\s*(\d+) failed(?:,\s*(\d+) skipped)?"), "gradle"),
    (re.compile(r"=+ (?:(\d+) failed, )?(\d+) passed(?:, (\d+) skipped)?"), "pytest"),
)


def rule_number(text: str) -> int | None:
    match = re.search(r"(\d+)$", text)
    return int(match.group(1)) if match else None


# ---------------------------------------------------------------- evidence parsing

def junit_cases(paths: list[Path]) -> list[tuple[str, str, str]]:
    """(classname, name, status) of every test case in the JUnit XML files or folders given."""
    cases = []
    for path in paths:
        files = sorted(path.rglob("*.xml")) if path.is_dir() else [path] if path.is_file() else []
        for file in files:
            try:
                root = ET.parse(file).getroot()  # noqa: S314 - local reports
            except (ET.ParseError, OSError):
                continue
            for case in root.iter("testcase"):
                status = ("failed" if case.find("failure") is not None or case.find("error") is not None
                          else "skipped" if case.find("skipped") is not None else "passed")
                cases.append((case.get("classname", ""), case.get("name", ""), status))
    return cases


def log_counts(paths: list[Path]) -> dict | None:
    """Totals from the summary line of a raw runner log (the last one wins)."""
    found = None
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")[-2_000_000:]
        except OSError:
            continue
        for pattern, kind in LOG_SUMMARIES:
            matches = list(pattern.finditer(text))
            if not matches:
                continue
            g = matches[-1].groups()
            if kind == "maven":
                found = {"total": int(g[0]), "failed": int(g[1]) + int(g[2]), "skipped": int(g[3])}
            elif kind == "gradle":
                found = {"total": int(g[0]), "failed": int(g[1]), "skipped": int(g[2] or 0)}
            else:
                failed, passed_, skipped = int(g[0] or 0), int(g[1]), int(g[2] or 0)
                found = {"total": failed + passed_ + skipped, "failed": failed, "skipped": skipped}
    return found


def _resolve(root: Path, items: object) -> list[Path]:
    out = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, str) and item:
            path = (root / item).resolve()
            if path.is_relative_to(root.resolve()):
                out.append(path)
    return out


def run_counts(root: Path, entry: dict) -> dict:
    """What a suite or canary run executed: from JUnit XML when given (per test), else the raw log's summary."""
    cases = junit_cases(_resolve(root, entry.get("junit")))
    if cases:
        return {"total": len(cases), "failed": sum(1 for c in cases if c[2] == "failed"),
                "skipped": sum(1 for c in cases if c[2] == "skipped"), "cases": cases, "source": "junit"}
    counts = log_counts(_resolve(root, entry.get("log")))
    if counts:
        return {**counts, "cases": [], "source": "log"}
    return {"total": 0, "failed": 0, "skipped": 0, "cases": [], "source": "none"}


# ---------------------------------------------------------------- rules and tests

def _source_files(directory: Path) -> list[Path]:
    out = []
    for current, dirs, names in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d not in BUILD_DIRS and not d.startswith("."))
        out += [Path(current) / n for n in sorted(names)]
    return out


def _is_test(path: Path) -> bool:
    parts = {p.lower() for p in path.parts}
    return bool(parts & {"test", "tests", "__tests__", "spec"}) or bool(re.search(r"(?i)(test|spec|_test)\.\w+$", path.name))


def trace(directory: Path, rule_ids: list[str], passed_cases: list[tuple[str, str, str]]) -> dict[str, str]:
    """Evidence per rule id, strongest first: tested, named-not-run, code-only, claimed-only, none."""
    numbers = {rule_number(r): r for r in rule_ids}
    evidence = {r: "none" for r in rule_ids}
    rank = {"none": 0, "claimed-only": 1, "code-only": 2, "named-not-run": 3, "tested": 4}

    def raise_to(rule_id: str, level: str) -> None:
        if rank[level] > rank[evidence[rule_id]]:
            evidence[rule_id] = level

    passing = [(cls, name) for cls, name, status in passed_cases if status == "passed"]
    for cls, name in passing:
        for match in RULE_MENTION.finditer(f"{cls} {name}"):
            number = int(match.group(1))
            if number in numbers:
                raise_to(numbers[number], "tested")
    passing_classes = {cls.rsplit(".", 1)[-1] for cls, _name in passing} | {cls for cls, _n in passing}
    for path in _source_files(directory):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        test_file = _is_test(path)
        notes = path.name == modules_mod.NOTES_MD
        for index, line in enumerate(lines):
            for match in RULE_MENTION.finditer(line):
                number = int(match.group(1))
                if number not in numbers:
                    continue
                rule_id = numbers[number]
                if notes:
                    raise_to(rule_id, "claimed-only")
                elif not test_file:
                    raise_to(rule_id, "code-only")
                else:
                    skipped = any(SKIP_MARKER.search(lines[j]) for j in range(max(0, index - 3), index + 1))
                    if not skipped and path.stem in passing_classes:
                        raise_to(rule_id, "tested")
                    else:
                        raise_to(rule_id, "named-not-run")
    return evidence


def module_rules(analysis: Path, module: str) -> list[tuple[str, dict]]:
    result = rules_mod.load_result(analysis)
    if not result:
        return []
    try:
        topo = topology_mod.check(topology_mod.load(analysis))
        location = topo.leaves.get(module, {}).get("file")
    except topology_mod.TopologyError:
        location = None
    if not isinstance(location, str):
        return []
    out = []
    for rule_id, rule in rules_mod.numbered(result):
        citation = rules_mod.split_citation(rule.get("source"))
        if citation and (citation[0] == location or citation[0].startswith(location.rstrip("/") + "/")):
            out.append((rule_id, rule))
    return out


# ---------------------------------------------------------------- stamps: has the module changed since it was verified?

def stamp(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in _source_files(directory):
        try:
            digest.update(path.relative_to(directory).as_posix().encode())
            digest.update(path.read_bytes()[:8_000_000])
        except OSError:
            continue
    return digest.hexdigest()


def load(analysis: Path) -> dict | None:
    try:
        data = json.loads((analysis / VERIFICATION_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("modules"), dict) else None


def module_verdict(root: Path, system: str, module: str) -> tuple[str | None, bool, str]:
    """(verdict or None, changed since verified, first reason)."""
    data = load(root / "analysis" / system)
    entry = (data or {}).get("modules", {}).get(modules_mod.folder_name(module))
    if not isinstance(entry, dict) or entry.get("verdict") not in VERDICTS:
        return None, False, ""
    changed = entry.get("stamp") != stamp(modules_mod.directory_for(root, system, module))
    reasons = entry.get("reasons") or []
    return entry["verdict"], changed, reasons[0]["text"] if reasons and isinstance(reasons[0], dict) else ""


# ---------------------------------------------------------------- the pack

def _legacy_touched(root: Path, system: str, legacy_dir: str) -> list[str]:
    preflight = root / "analysis" / system / "PREFLIGHT.md"
    try:
        since = preflight.stat().st_mtime
    except OSError:
        return []
    tree = root / legacy_dir / system
    touched = []
    for path in _source_files(tree) if tree.is_dir() else []:
        try:
            if path.stat().st_mtime > since + 2:
                touched.append(path.relative_to(tree).as_posix())
        except OSError:
            continue
    return touched[:20]


def pack(root: Path, system: str, legacy_dir: str, t, language: str, only: str | None = None) -> dict:
    analysis = root / "analysis" / system
    equivalence_dir = analysis / "equivalence"
    try:
        runs = json.loads((equivalence_dir / "test-runs.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        runs = {}
    runs = runs if isinstance(runs, dict) else {}
    legacy = runs.get("legacy") if isinstance(runs.get("legacy"), dict) else {}
    touched = _legacy_touched(root, system, legacy_dir)
    previous = load(analysis) or {"modules": {}}
    built = [m for m in modules_mod.statuses(root, system) if m.state == "built"]
    results: dict[str, dict] = dict(previous.get("modules", {}))

    for status in built:
        if only and status.module != only:
            continue
        folder = modules_mod.folder_name(status.module)
        directory = root / status.folder
        reasons: list[tuple[str, str, dict]] = []  # (severity, key, values)

        suites = [s for s in runs.get("suites") or [] if isinstance(s, dict) and s.get("module") in (folder, status.module)]
        clean = {"total": 0, "failed": 0, "skipped": 0, "cases": []}
        for suite in suites:
            counts = run_counts(root, suite)
            for key in ("total", "failed", "skipped"):
                clean[key] += counts[key]
            clean["cases"] += counts["cases"]
        executed = clean["total"] - clean["skipped"]
        if executed <= 0:
            reasons.append(("not", "verify.reason.no_tests", {}))
        elif clean["failed"]:
            reasons.append(("not", "verify.reason.failing", {"failed": clean["failed"], "total": clean["total"]}))

        canaries = [c for c in runs.get("canaries") or [] if isinstance(c, dict) and c.get("module") in (folder, status.module)]
        canary = {"recorded": bool(canaries), "failed": 0, "change": ""}
        for item in canaries:
            counts = run_counts(root, item)
            canary["failed"] += counts["failed"]
            canary["change"] = str(item.get("change") or "")[:200]
        if not canaries or all(run_counts(root, c)["source"] == "none" for c in canaries):
            reasons.append(("partly", "verify.reason.no_canary", {}))
        elif canary["failed"] <= clean["failed"]:
            reasons.append(("not", "verify.reason.canary_silent", {}))

        equivalence: dict[str, dict | None] = {}
        for kind, name in (("development", "cases.json"), ("fresh", "fresh-cases.json")):
            path = equivalence_dir / folder / name
            if not path.is_file() and kind == "development":
                path = equivalence_dir / name if len(built) == 1 else path
            try:
                equivalence[kind] = equivalence_mod.compare(path) if path.is_file() else None
            except equivalence_mod.CasesError:
                equivalence[kind] = {"executed": 0, "differs": 0, "missing": 1, "same": 0, "approved": 0,
                                     "inputs": [], "allEmpty": False, "cases": []}
        for kind, result in equivalence.items():
            if result is None:
                continue
            if result["differs"]:
                reasons.append(("not", "verify.reason.differs", {"kind": t(language, f"verify.kind.{kind}"),
                                                                "count": result["differs"]}))
            if result["missing"]:
                reasons.append(("not", "verify.reason.missing_case", {"kind": t(language, f"verify.kind.{kind}"),
                                                                     "count": result["missing"]}))
        uplift = status.command == "modernize-uplift"
        if equivalence.get("development") is None and not uplift:
            reasons.append(("partly", "verify.reason.no_cases", {}))
        if uplift:
            reasons += _uplift_reasons(root, system, legacy_dir, analysis, clean["cases"])
        fresh_inputs = len((equivalence.get("fresh") or {}).get("inputs") or [])
        if fresh_inputs < FRESH_MINIMUM:
            reasons.append(("partly", "verify.reason.fresh", {"count": fresh_inputs, "minimum": FRESH_MINIMUM}))
        if not legacy.get("ran"):
            reasons.append(("partly", "verify.reason.legacy_not_run", {"why": str(legacy.get("why") or "-")[:200]}))
        if touched:
            reasons.append(("partly", "verify.reason.legacy_touched", {"files": ", ".join(touched[:5])}))

        scoped = module_rules(analysis, status.module)
        evidence = trace(directory, [r for r, _ in scoped], clean["cases"])
        p0 = [{"id": rid, "name": rule.get("name"), "evidence": evidence.get(rid, "none")}
              for rid, rule in scoped if rule.get("priority") == "P0"]
        untested = [r["id"] for r in p0 if r["evidence"] != "tested"]
        if untested and not uplift:
            reasons.append(("partly", "verify.reason.p0_untested", {"rules": ", ".join(untested)}))

        verdict = ("NOT PROVEN" if any(s == "not" for s, _k, _v in reasons)
                   else "PARTLY PROVEN" if reasons else "PROVEN")
        order = {"not": 0, "partly": 1}
        reasons.sort(key=lambda r: order[r[0]])
        results[folder] = {
            "module": status.module,
            "phase": status.phase,
            "verdict": verdict,
            "reasons": [{"key": k, "text": t(language, k, **v)} for _s, k, v in reasons],
            "tests": {k: clean[k] for k in ("total", "failed", "skipped")},
            "canary": canary,
            "equivalence": {k: (None if v is None else {x: v[x] for x in ("executed", "same", "differs", "approved", "missing")})
                            for k, v in equivalence.items()},
            "freshInputs": fresh_inputs,
            "rules": p0,
            "stamp": stamp(directory),
            "date": datetime.date.today().isoformat(),
        }

    data = {"system": system, "date": datetime.date.today().isoformat(), "legacy": legacy,
            "leftOut": [str(x)[:300] for x in runs.get("leftOut") or []][:50], "modules": results,
            "signoff": previous.get("signoff")}
    topology_mod.write_text(analysis / VERIFICATION_JSON, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    topology_mod.write_text(analysis / VERIFICATION_MD, render(system, data, t, language))
    return data


def _uplift_reasons(root: Path, system: str, legacy_dir: str, analysis: Path,
                    cases: list[tuple[str, str, str]]) -> list[tuple[str, str, dict]]:
    """An uplift is judged against its baseline, and on whether the tests were kept and the silent deltas pinned."""
    from modernize import uplift  # noqa: PLC0415 - uplift imports verify

    reasons: list[tuple[str, str, dict]] = []
    try:
        result = uplift.diff(analysis, cases)
    except uplift.UpliftError:
        return [("not", "verify.reason.no_baseline", {})]
    if result["unapproved"]:
        reasons.append(("not", "verify.reason.worse", {"count": len(result["unapproved"]),
                                                       "tests": ", ".join(result["unapproved"][:5])}))
    if result["targetOnly"]:
        reasons.append(("partly", "verify.reason.target_only", {"why": result["targetOnly"][:200]}))
    elif not result["measured"]:
        reasons.append(("partly", "verify.reason.baseline_typed", {}))
    if result["newFailing"]:
        reasons.append(("not", "verify.reason.new_failing", {"tests": ", ".join(result["newFailing"][:5])}))
    kept = uplift.tests_kept(root / legacy_dir / system, uplift.workcopy(root, system))
    if kept["removed"] or kept["changed"]:
        reasons.append(("partly", "verify.reason.tests_changed",
                        {"removed": len(kept["removed"]), "changed": len(kept["changed"]),
                         "files": ", ".join((kept["removed"] + kept["changed"])[:5])}))
    silent = uplift.uncovered_silent_deltas(analysis, root / legacy_dir / system, uplift.workcopy(root, system))
    if silent:
        reasons.append(("partly", "verify.reason.silent_deltas", {"deltas": ", ".join(silent)}))
    return reasons


def render(system: str, data: dict, t, language: str) -> str:
    lines = [f"# Verification — {system}", "", t(language, "verify.md.intro", date=data["date"]), ""]
    lines += ["| Module | Verdict | Tests | Canary | Equivalence | Fresh inputs |", "|---|---|---|---|---|---|"]
    for entry in data["modules"].values():
        tests = entry["tests"]
        dev = entry["equivalence"].get("development") or {}
        lines.append(f"| {entry['module']} | **{entry['verdict']}** | {tests['total'] - tests['failed'] - tests['skipped']}"
                     f" / {tests['total']} | {entry['canary']['failed']} | "
                     f"{dev.get('same', '-')} / {dev.get('executed', '-')} | {entry['freshInputs']} |")
    for entry in data["modules"].values():
        lines += ["", f"## {entry['module']} — {entry['verdict']}", ""]
        lines += [f"- {r['text']}" for r in entry["reasons"]] or [f"- {t(language, 'verify.md.no_reasons')}"]
        if entry["rules"]:
            lines += ["", "| Rule | Name | Evidence |", "|---|---|---|"]
            lines += [f"| {r['id']} | {str(r['name']).replace('|', '/')} | {r['evidence']} |" for r in entry["rules"]]
    lines += ["", "## What this does not prove", "", t(language, "verify.md.limits"), ""]
    if data.get("leftOut"):
        lines += [t(language, "verify.md.left_out"), ""] + [f"- {x}" for x in data["leftOut"]] + [""]
    lines += ["## Sign-off", "", "```", "Signed by: ________________  Date: __________", "```", ""]
    return "\n".join(lines)
