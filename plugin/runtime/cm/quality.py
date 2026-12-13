"""The new system's own tests: run them, count them from the test reports, and check that they can fail (canary)."""

from __future__ import annotations

import time
from pathlib import Path
from xml.etree import ElementTree as ET

from . import observe
from .core import Problem, inside, require


def counts(home: Path, comp: dict, since: float) -> dict | None:
    """Sum the JUnit-style XML reports (``testReports``: globs relative to the component). ``None`` if none are declared."""
    patterns = comp.get("testReports")
    if not patterns:
        return None
    root = inside(home, comp["path"])
    total = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    files = sorted({f for pat in patterns for f in root.glob(pat) if f.is_file()})
    fresh = [f for f in files if f.stat().st_mtime >= since - 2]
    require(fresh, f"{comp['id']}: 試験の報告（{', '.join(patterns)}）が、今回の実行で作られていません。試験が実行されたか確認してください。")
    for f in fresh:
        try:
            tree = ET.parse(f).getroot()
        except ET.ParseError as exc:
            raise Problem(f"{comp['id']}: 試験の報告を読めません: {f.name}（{exc}）") from exc
        suites = [tree] if tree.tag == "testsuite" else tree.findall("testsuite") if tree.tag == "testsuites" else []
        for suite in suites:
            for key in total:
                total[key] += int(suite.get(key, 0) or 0)
    return total


def run(home: Path, comp: dict, registered: dict[str, str], current) -> tuple[dict, list[str]]:
    """Run ``commands.test`` for one new-side component. Returns (record, warnings); a failure raises."""
    started = time.time()
    observe.run_command(home, comp, "test")  # a non-zero exit stops here with the reason
    record: dict = {"status": "ok"}
    warnings: list[str] = []
    found = counts(home, comp, started)
    if found is None:
        warnings.append(f"{comp['id']}: 試験の件数を確認できません（testReports が未登録）。")
    else:
        require(found["tests"] > 0, f"{comp['id']}: 試験が 0 件です。試験が実行されていません。")
        require(found["failures"] + found["errors"] == 0, f"{comp['id']}: 試験の報告に失敗があります（失敗 {found['failures']}、エラー {found['errors']}）。")
        record.update(found)
    if "canary" in (comp.get("commands") or {}):
        # The canary script breaks the new code on purpose, runs the tests and restores the code. It exits 0 only when
        # the tests noticed. We check that it left the registered files as they were.
        observe.run_command(home, comp, "canary")
        require(current() == registered, f"{comp['id']}: canary が実装ファイルを元に戻していません。canary のスクリプトを直してください。")
        record["canary"] = "detected"
    else:
        record["canary"] = "not-registered"
        warnings.append(f"{comp['id']}: canary（わざと壊して試験が落ちるかの確認）が未登録です。試験が空振りしていないか確認できません。")
    return record, warnings
