"""The independent proof: byte comparison, rules traced to tests, and verdicts computed by fixed rules."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_cli

FIXTURES = Path(__file__).parent / "fixtures"
TOPOLOGY = json.loads((FIXTURES / "topology_mailreader.json").read_text(encoding="utf-8"))
BRIEF = (FIXTURES / "brief_mailreader.md").read_text(encoding="utf-8")
LOGON = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/LogonAction.java"
NOTES = "## Mapping\n\n## Deviations\n\n## Not migrated\n\n## Evidence\nequivalence cases executed: 3\nCanary: x → 2 tests failed\n\n## Follow-ups\n"


def junit(cases: list[tuple[str, str, str]]) -> str:
    body = []
    for cls, name, status in cases:
        inner = "<failure/>" if status == "failed" else "<skipped/>" if status == "skipped" else ""
        body.append(f'<testcase classname="{cls}" name="{name}">{inner}</testcase>')
    return f'<testsuite tests="{len(cases)}">' + "".join(body) + "</testsuite>"


# ---------------------------------------------------------------- compare

def cases_file(workspace, cases, **top):
    for case in cases:
        for side in ("legacy", "new"):
            if f"_{side}" in case:
                workspace.file(f"eq/{case[side]}", case.pop(f"_{side}"))
    return workspace.file("eq/cases.json", json.dumps({"cases": cases, **top}, ensure_ascii=False))


def compare(workspace, path):
    result = run_cli("verify", "compare", str(path), cwd=workspace.root)
    data = json.loads((path.parent / "EQUIVALENCE.json").read_text(encoding="utf-8")) if (path.parent / "EQUIVALENCE.json").exists() else None
    return result, data


def test_identical_outputs_are_the_same(workspace):
    path = cases_file(workspace, [{"id": "C1", "legacy": "l/1.txt", "new": "n/1.txt", "_legacy": "total=10\n", "_new": "total=10\n"}])

    result, data = compare(workspace, path)

    assert result.code == 0 and data["same"] == 1 and data["executed"] == 1


def test_masks_hide_only_what_varies(workspace):
    path = cases_file(workspace, [{"id": "C1", "legacy": "l/1.txt", "new": "n/1.txt",
                                   "_legacy": "at 2024-01-01T10:00:00 total=10", "_new": "at 2026-12-10T18:00:00 total=10",
                                   "mask": [{"regex": r"\d{4}-\d{2}-\d{2}T[\d:]+", "why": "timestamp"}]}])

    assert compare(workspace, path)[1]["same"] == 1


def test_a_difference_fails_unless_a_person_approved_it(workspace):
    path = cases_file(workspace, [
        {"id": "C1", "legacy": "l/1.txt", "new": "n/1.txt", "_legacy": "total=10", "_new": "total=11"},
        {"id": "C2", "input": "F2", "legacy": "l/2.txt", "new": "n/2.txt", "_legacy": "a", "_new": "b"},
        {"id": "C3", "legacy": "l/3.txt", "new": "n/3.txt", "_legacy": "x", "_new": "y", "approvedDifference": "仕様変更"},
    ], approvedInputs={"F2": "丸めを修正"})

    result, data = compare(workspace, path)

    assert result.code == 1
    assert data["differs"] == 1 and data["approved"] == 2
    assert data["cases"][0]["first_difference"] == 7


@pytest.mark.parametrize("tolerance, ok", [
    ({"rel": 1e-6, "why": "exp() の最終桁"}, True),
    ({"rel": 1e-12, "why": "厳しすぎる"}, False),
])
def test_tolerance_covers_only_decimal_numbers(workspace, tolerance, ok):
    path = cases_file(workspace, [{"id": "C1", "legacy": "l/1.txt", "new": "n/1.txt",
                                   "_legacy": "rate 0.1234567 count 3", "_new": "rate 0.1234568 count 3",
                                   "tolerance": tolerance}])

    assert compare(workspace, path)[1]["same"] == (1 if ok else 0)


def test_integers_never_get_a_tolerance(workspace):
    path = cases_file(workspace, [{"id": "C1", "legacy": "l/1.txt", "new": "n/1.txt", "_legacy": "count 3", "_new": "count 4",
                                   "tolerance": {"rel": 0.01, "why": "x"}}])

    assert compare(workspace, path)[1]["differs"] == 1


@pytest.mark.parametrize("tolerance", [{"rel": 0.5, "why": "x"}, {"rel": 1e-9}])
def test_a_wide_or_unexplained_tolerance_is_refused(workspace, tolerance):
    path = cases_file(workspace, [{"id": "C1", "legacy": "l/1.txt", "new": "n/1.txt", "_legacy": "1.0", "_new": "1.0",
                                   "tolerance": tolerance}])

    assert compare(workspace, path)[0].code == 2


def test_missing_and_outside_files_never_pass(workspace):
    workspace.file("outside.txt", "x")
    path = cases_file(workspace, [{"id": "C1", "legacy": "l/1.txt", "new": "n/none.txt", "_legacy": "x"},
                                  {"id": "C2", "legacy": "../outside.txt", "new": "../outside.txt"}])

    result, data = compare(workspace, path)

    assert result.code == 1 and data["missing"] == 2 and data["executed"] == 0


def test_empty_outputs_prove_nothing(workspace):
    path = cases_file(workspace, [{"id": "C1", "legacy": "l/1.txt", "new": "n/1.txt", "_legacy": "", "_new": ""}])

    result, data = compare(workspace, path)

    assert result.code == 1 and data["allEmpty"] is True


# ---------------------------------------------------------------- the pack

@pytest.fixture
def built(workspace):
    """A signed plan, the LogonAction module built with tests, a canary and equivalence cases."""
    workspace.file(f"legacy/billing/{LOGON}", "class LogonAction {\n  int a;\n  int b;\n}\n")
    workspace.system("billing", "INTENT.md", "ASSESSMENT.md")
    workspace.file("analysis/billing/topology.json", json.dumps(TOPOLOGY, ensure_ascii=False))
    rules = {"confirmedRules": [
        {"name": "一致", "category": "Validation", "priority": "P0", "source": f"{LOGON}:2", "given": "g", "when": "w",
         "then": "t", "confidence": "High", "shard": "s"},
        {"name": "ロック", "category": "Validation", "priority": "P0", "source": f"{LOGON}:3", "given": "g", "when": "w",
         "then": "t", "confidence": "High", "shard": "s"}], "stats": {}}
    workspace.file("r.json", json.dumps(rules, ensure_ascii=False))
    run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root)
    run_cli("rules", "render", cwd=workspace.root)
    workspace.file("analysis/billing/MODERNIZATION_BRIEF.md", BRIEF)
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "full", cwd=workspace.root)
    workspace.file("analysis/billing/PREFLIGHT.md", "# PREFLIGHT\n")
    module = "modernized/billing/LogonAction"
    workspace.file(f"{module}/TRANSFORMATION_NOTES.md", NOTES)
    workspace.file(f"{module}/src/main/java/LogonService.java", "class LogonService {} // RULE-001\n")
    workspace.file(f"{module}/src/test/java/LogonServiceTest.java", "class LogonServiceTest { void rule001() {} void rule002() {} }\n")
    workspace.file("analysis/billing/equivalence/runs/clean.xml",
                   junit([("demo.LogonServiceTest", "rule001_mismatch", "passed"), ("demo.LogonServiceTest", "rule002_lock", "passed")]))
    workspace.file("analysis/billing/equivalence/canary/LogonAction/run.xml",
                   junit([("demo.LogonServiceTest", "rule001_mismatch", "failed"), ("demo.LogonServiceTest", "rule002_lock", "passed")]))
    dev = [{"id": f"C{i}", "legacy": f"l/{i}.txt", "new": f"n/{i}.txt"} for i in range(3)]
    fresh = [{"id": f"F{i}-out", "input": f"F{i}", "legacy": f"fl/{i}.txt", "new": f"fn/{i}.txt"} for i in range(10)]
    for case in dev + fresh:
        for side in ("legacy", "new"):
            workspace.file(f"analysis/billing/equivalence/LogonAction/{case[side]}", f"out {case['id']}\n")
    workspace.file("analysis/billing/equivalence/LogonAction/cases.json", json.dumps({"cases": dev}))
    workspace.file("analysis/billing/equivalence/LogonAction/fresh-cases.json", json.dumps({"cases": fresh}))
    runs = {"date": "2026-12-10", "legacy": {"ran": True, "how": "Docker JDK 8"}, "leftOut": [],
            "suites": [{"module": "LogonAction", "name": "unit", "command": "mvn test", "junit": ["analysis/billing/equivalence/runs/clean.xml"]}],
            "canaries": [{"module": "LogonAction", "change": "比較を反転", "junit": ["analysis/billing/equivalence/canary/LogonAction"]}]}
    workspace.file("analysis/billing/equivalence/test-runs.json", json.dumps(runs, ensure_ascii=False))
    return workspace


def pack(workspace):
    result = run_cli("verify", "pack", "billing", cwd=workspace.root)
    data = json.loads((workspace.root / "analysis/billing/VERIFICATION.json").read_text(encoding="utf-8"))
    return result, data["modules"].get("LogonAction")


def runs(workspace):
    path = workspace.root / "analysis/billing/equivalence/test-runs.json"
    return path, json.loads(path.read_text(encoding="utf-8"))


def test_full_evidence_is_proven(built):
    result, entry = pack(built)

    text = (built.root / "analysis/billing/VERIFICATION.md").read_text(encoding="utf-8")
    assert result.code == 0, result.out
    assert entry["verdict"] == "PROVEN" and entry["reasons"] == []
    assert entry["tests"] == {"total": 2, "failed": 0, "skipped": 0}
    assert [r["evidence"] for r in entry["rules"]] == ["tested", "tested"]
    assert "**PROVEN**" in text and "Signed by: ________________" in text and "## What this does not prove" in text


@pytest.mark.parametrize("change, verdict, message", [
    (lambda w: w.file("analysis/billing/equivalence/runs/clean.xml", junit([("demo.LogonServiceTest", "rule001_x", "failed")])),
     "NOT PROVEN", "失敗しています"),
    (lambda w: w.file("analysis/billing/equivalence/canary/LogonAction/run.xml", junit([("demo.LogonServiceTest", "rule001_x", "passed")])),
     "NOT PROVEN", "1 件も落ちませんでした"),
    (lambda w: w.file("analysis/billing/equivalence/LogonAction/n/1.txt", "something else\n"), "NOT PROVEN", "承認されていない相違"),
    (lambda w: (w.root / "analysis/billing/equivalence/LogonAction/fl/1.txt").unlink(), "NOT PROVEN", "出力ファイルがない"),
    (lambda w: (w.root / "analysis/billing/equivalence/LogonAction/fresh-cases.json").unlink(), "PARTLY PROVEN", "新しい入力が 0 件"),
    (lambda w: (w.root / "analysis/billing/equivalence/LogonAction/cases.json").unlink(), "PARTLY PROVEN", "比較ケースがありません"),
])
def test_missing_or_bad_evidence_lowers_the_verdict(built, change, verdict, message):
    change(built)

    _result, entry = pack(built)

    assert entry["verdict"] == verdict
    assert any(message in r["text"] for r in entry["reasons"]), entry["reasons"]


def test_no_tests_executed_is_not_proven(built):
    path, data = runs(built)
    data["suites"] = []
    path.write_text(json.dumps(data), encoding="utf-8")

    _result, entry = pack(built)

    assert entry["verdict"] == "NOT PROVEN" and "0 件" in entry["reasons"][0]["text"]


def test_legacy_not_run_and_no_canary_are_partly_proven(built):
    path, data = runs(built)
    data["legacy"] = {"ran": False, "why": "CICS がない"}
    data["canaries"] = []
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    _result, entry = pack(built)

    texts = " ".join(r["text"] for r in entry["reasons"])
    assert entry["verdict"] == "PARTLY PROVEN"
    assert "CICS がない" in texts and "Canary の実行記録" in texts


def test_a_p0_rule_only_named_by_a_skipped_test_is_not_tested(built):
    built.file("analysis/billing/equivalence/runs/clean.xml", junit([("demo.Other", "something", "passed")]))
    built.file("analysis/billing/equivalence/canary/LogonAction/run.xml", junit([("demo.Other", "something", "failed")]))
    built.file("modernized/billing/LogonAction/src/test/java/LogonServiceTest.java",
               "class LogonServiceTest {\n  @Disabled\n  void rule001() {}\n}\n")

    _result, entry = pack(built)

    assert entry["verdict"] == "PARTLY PROVEN"
    assert {r["id"]: r["evidence"] for r in entry["rules"]} == {"RULE-001": "named-not-run", "RULE-002": "none"}


def test_a_log_summary_counts_when_there_is_no_xml(built):
    built.file("analysis/billing/equivalence/clean.log", "[INFO] Tests run: 7, Failures: 0, Errors: 0, Skipped: 1\n")
    path, data = runs(built)
    data["suites"][0] = {"module": "LogonAction", "name": "unit", "log": ["analysis/billing/equivalence/clean.log"]}
    path.write_text(json.dumps(data), encoding="utf-8")

    _result, entry = pack(built)

    assert entry["tests"] == {"total": 7, "failed": 0, "skipped": 1}


def test_the_legacy_tree_changed_after_preflight_is_reported(built):
    import os
    import time

    legacy = built.root / "legacy/billing" / LOGON
    later = time.time() + 60
    os.utime(legacy, (later, later))

    _result, entry = pack(built)

    assert any("legacy のファイルが変更" in r["text"] for r in entry["reasons"])


# ---------------------------------------------------------------- the walk after verification

def next_command(workspace):
    return run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"]


def test_built_modules_are_verified_then_fixed_or_followed(built):
    assert next_command(built) == "/modernize-verify billing LogonAction"

    pack(built)
    assert next_command(built) == "/modernize-transform billing Logon.jsp"

    built.file("modernized/billing/LogonAction/src/main/java/LogonService.java", "class LogonService { int changed; }\n")
    assert next_command(built) == "/modernize-verify billing LogonAction"

    built.file("analysis/billing/equivalence/runs/clean.xml", junit([("demo.LogonServiceTest", "rule001_x", "failed")]))
    pack(built)
    data = run_cli("status", "--json", cwd=built.root).json()
    assert data["next"]["command"] == "/modernize-transform billing LogonAction"
    assert "NOT PROVEN" in data["next"]["reason"]


def test_the_report_has_a_proof_tab(built):
    pack(built)
    run_cli("report", "build", cwd=built.root)

    html = (built.root / "analysis/billing/REPORT.html").read_text(encoding="utf-8")
    assert '"id":"proof","label":"証明"' in html
