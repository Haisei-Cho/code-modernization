"""The new system's own tests: run them, count them from the test reports, and check that they catch a wrong change to
this feature's code (canary).

cm runs the canary itself; nobody registers a script for it, and no script's word is taken for the result. It changes one
line of the feature's registered new code (by a rule of the new side's pack, or a few language-neutral ones), runs the
tests, and puts the line back. The tests must fail. With test reports, a run that leaves no fresh report (the change did
not even build) says nothing about the tests and another place is tried. A change that the tests do not notice is named.
"""

from __future__ import annotations

import re
import time
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

from . import observe, progress
from .core import STATE, Problem, digest, inside, note, read, require, save

MUTANTS = 3  # changes per feature that the tests must notice
TRIES = 6  # test runs at most (a change that does not build costs a run and proves nothing)
PENDING = STATE / "canary-pending.json"
CACHE = STATE / "canary"
TEST_FOLDERS = {"test", "tests", "__tests__", "spec", "specs"}
COMMENT = r"^\s*(//|#|\*|/\*|--|<!--)"
# Used when no pack of the new side brings its own. Comparisons with spaces around them only: `List<String>` is a type.
DEFAULT_RULES = [
    {"find": r"==", "replace": "!="},
    {"find": r"!=", "replace": "=="},
    {"find": r"<=", "replace": ">"},
    {"find": r">=", "replace": "<"},
    {"find": r"(?<=\s)<(?=\s)", "replace": ">="},
    {"find": r"(?<=\s)>(?=\s)", "replace": "<="},
    {"find": r"&&", "replace": "||"},
    {"find": r"\|\|", "replace": "&&"},
    {"find": r"\btrue\b", "replace": "false"},
    {"find": r"\bfalse\b", "replace": "true"},
]


def _reports(root: Path, patterns: list[str]) -> dict[Path, int]:
    return {f: f.stat().st_mtime_ns for pat in patterns for f in root.glob(pat) if f.is_file()}


def counts(home: Path, comp: dict, since: float | None = None, before: dict[Path, int] | None = None) -> dict | None:
    """Sum the JUnit-style XML reports (``testReports``: globs relative to the component) written by this run: newer than
    ``since``, or changed since the ``before`` snapshot. ``None`` if no reports are declared."""
    patterns = comp.get("testReports")
    if not patterns:
        return None
    root = inside(home, comp["path"])
    files = _reports(root, patterns)
    if before is not None:
        fresh = sorted(f for f, stamp in files.items() if before.get(f) != stamp)
    else:
        fresh = sorted(f for f in files if f.stat().st_mtime >= (since or 0) - 2)
    require(fresh, f"{comp['id']}: テストレポート（{', '.join(patterns)}）が今回の実行で作られていません。テストが実行されたか確認してください。")
    total = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for f in fresh:
        try:
            tree = ET.parse(f).getroot()
        except ET.ParseError as exc:
            raise Problem(f"{comp['id']}: テストレポートを読み込めません: {f.name}（{exc}）") from exc
        suites = [tree] if tree.tag == "testsuite" else tree.findall("testsuite") if tree.tag == "testsuites" else []
        for suite in suites:
            for key in total:
                total[key] += int(suite.get(key, 0) or 0)
    return total


def recover(home: Path, own: str | None = None) -> None:
    """Put back a file that a canary run left changed (it was interrupted between the change and the restore). Not
    while another run is going on: its canary may be changing the file right now (``own`` is this process's run)."""
    pending = inside(home, PENDING)
    if not pending.is_file() or progress.active(home, own):
        return
    record = read(pending) or {}
    backup = inside(home, record.get("backup") or CACHE / "backup")
    if backup.is_file() and record.get("path"):
        inside(home, record["path"]).write_bytes(backup.read_bytes())
        note(f"中断された canary が変更したままのファイルを元に戻しました: {record['path']}")
    backup.unlink(missing_ok=True)
    pending.unlink(missing_ok=True)


def settings(active: list[dict], comp: dict) -> dict:
    """The new side's packs' canary rules for this component, or the language-neutral ones."""
    found = [p.get("canary") or {} for p in active if p["side"] == "target" and comp["id"] in p.get("components", [])]
    rules = [r for c in found for r in c.get("rules", [])]
    return {"rules": rules or DEFAULT_RULES, "files": [g for c in found for g in c.get("files", [])],
            "exclude": [g for c in found for g in c.get("exclude", [])], "skip": [c["skip"] for c in found if c.get("skip")] + [COMMENT]}


def places(home: Path, comp: dict, registered: dict[str, str], rules: dict) -> list[dict]:
    """Every line of the feature's new code (tests excluded) that a rule can change, in a fixed order that spreads over
    the files: the same code gives the same choice, and the choice does not favour the first lines."""
    root = inside(home, comp["path"])
    found = []
    for rel in sorted(registered):
        path = inside(home, rel)
        try:
            local = PurePosixPath(path.relative_to(root).as_posix())
        except ValueError:
            continue  # another component's file
        if any(part.casefold() in TEST_FOLDERS for part in local.parts[:-1]) or any(local.full_match(g) for g in rules["exclude"]):
            continue
        if rules["files"] and not any(local.full_match(g) for g in rules["files"]):
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if any(re.search(s, line) for s in rules["skip"]):
                continue
            for i, rule in enumerate(rules["rules"]):
                if re.search(rule["find"], line):
                    found.append({"path": rel, "line": number, "rule": i, "key": digest(f"{rel}:{number}:{i}")})
    found.sort(key=lambda p: p["key"])
    files, lines = set(), set()
    first, second, rest = [], [], []
    for p in found:  # one place per file first, then one per line, then the rest
        if p["path"] not in files:
            first.append(p)
        elif (p["path"], p["line"]) not in lines:
            second.append(p)
        else:
            rest.append(p)
        files.add(p["path"])
        lines.add((p["path"], p["line"]))
    return first + second + rest


def attempt(home: Path, comp: dict, place: dict, rule: dict) -> dict | None:
    """Change one line, run the tests, put the line back. ``None`` when the run says nothing about the tests."""
    path = inside(home, place["path"])
    original = path.read_bytes()
    lines = original.decode("utf-8").splitlines(keepends=True)
    before = lines[place["line"] - 1]
    after = re.sub(rule["find"], rule["replace"], before, count=1)
    if after == before:
        return None
    backup, pending = inside(home, CACHE / "backup"), inside(home, PENDING)
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(original)
    save(pending, {"path": place["path"], "backup": (CACHE / "backup").as_posix()})
    root = inside(home, comp["path"])
    snapshot = _reports(root, comp.get("testReports") or [])
    try:
        path.write_bytes("".join(lines[: place["line"] - 1] + [after] + lines[place["line"]:]).encode("utf-8"))
        proc = observe.run_process(home, comp, comp["commands"]["test"], "test（canary）")
        if comp.get("testReports"):
            try:
                found = counts(home, comp, before=snapshot)
            except Problem:
                return None  # no report: the changed code did not build, so the tests never ran
            outcome = "detected" if found["failures"] + found["errors"] > 0 else "survived"
        else:
            outcome = "detected" if proc.returncode != 0 else "survived"
    finally:
        path.write_bytes(original)
        pending.unlink(missing_ok=True)
        backup.unlink(missing_ok=True)
    return {"path": place["path"], "line": place["line"], "from": before.strip()[:200], "to": after.strip()[:200], "result": outcome}


def canary(home: Path, comp: dict, registered: dict[str, str], fid: str | None, active: list[dict]) -> dict:
    root = inside(home, comp["path"])
    if not any(inside(home, rel).is_relative_to(root) for rel in registered):
        return {"canary": "skipped", "mutants": []}  # this feature changed nothing in this component
    rules = settings(active, comp)
    key = digest({"files": registered, "test": comp["commands"]["test"], "reports": comp.get("testReports", []), "rules": rules})
    cache = inside(home, CACHE / f"{fid}.json") if fid else None
    kept = read(cache) if cache is not None and cache.is_file() else None
    if kept and kept.get("key") == key:
        return kept["record"]  # the same code, tests and rules: the same answer, without running the tests again
    mutants, tries = [], 0
    for place in places(home, comp, registered, rules):
        if len(mutants) == MUTANTS or tries == TRIES:
            break
        tries += 1
        progress.step("canary", f"canary（{place['path']}:{place['line']}）", tries, TRIES)
        result = attempt(home, comp, place, rules["rules"][place["rule"]])
        if result:
            mutants.append(result)
    # none: nothing to change; unbuilt: every change broke the build, so the tests never said anything
    state = ("unbuilt" if tries else "none") if not mutants else "detected" if all(m["result"] == "detected" for m in mutants) else "survived"
    record = {"canary": state, "mutants": mutants, "tries": tries}
    if cache is not None:
        save(cache, {"key": key, "record": record})
    return record


def run(home: Path, comp: dict, registered: dict[str, str], current, fid: str | None = None,
        active: list[dict] | None = None, with_canary: bool = True) -> tuple[dict, list[str]]:
    """Run ``commands.test`` for one new-side component, then the canary (unless it is off). Returns (record,
    warnings); a failure raises."""
    progress.step("test", f"テスト（{comp['id']}）")
    started = time.time()
    observe.run_command(home, comp, "test")  # a non-zero exit stops here with the reason
    record: dict = {"status": "ok"}
    warnings: list[str] = []
    found = counts(home, comp, since=started)
    if found is None:
        warnings.append(f"{comp['id']}: testReports が登録されていないため、テストの件数を確認できません。")
    else:
        require(found["tests"] > 0, f"{comp['id']}: テストが 0 件です。テストが実行されていない可能性があります。")
        require(found["failures"] + found["errors"] == 0, f"{comp['id']}: テストレポートに失敗があります（失敗 {found['failures']} 件、エラー {found['errors']} 件）。")
        record.update(found)
    if not with_canary:
        record.update({"canary": "off", "mutants": []})
        warnings.append(f"{comp['id']}: canary は実行していません（config の canary: off、または --no-canary）。証明のチェック「canary」は不足のままです。")
        return record, warnings
    record.update(canary(home, comp, registered, fid, active or []))
    require(current() == registered, f"{comp['id']}: canary のあと、実装ファイルが元に戻っていません。登録したファイルを確認してください。")
    if record["canary"] == "survived":
        missed = [m for m in record["mutants"] if m["result"] == "survived"]
        warnings.append(f"{comp['id']}: 実装を次のように変えても、テストが失敗しませんでした: "
                        + "、".join(f"{m['path']}:{m['line']}（{m['from']} → {m['to']}）" for m in missed))
    elif record["canary"] == "none":
        warnings.append(f"{comp['id']}: この機能の実装に、変えて確かめられる箇所が見つからなかったため、canary を実行できませんでした。")
    elif record["canary"] == "unbuilt":
        warnings.append(f"{comp['id']}: 実装を変えた {record['tries']} 回とも、テストレポートが作られませんでした（ビルドできない変更でした）。canary の結果は出ていません。")
    return record, warnings
