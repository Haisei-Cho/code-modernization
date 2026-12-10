"""Same-stack uplift: working copy, delta catalog, measured baseline, diff against it, kept tests, and the verdict."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_cli

FIXTURES = Path(__file__).parent / "fixtures"
TOPOLOGY = json.loads((FIXTURES / "topology_mailreader.json").read_text(encoding="utf-8"))
DAO = "mailreader-dao/src/main/java/org/apache/struts/apps/mailreader/dao/impl/memory/MemoryUserDatabase.java"

CATALOG = f"""# Delta catalog — Java 8 → 21

### DELTA-001: javax.xml.bind の削除
**Category:** API removed
**Sites:** {DAO}:2
**Fix:** Mechanical — jakarta.xml.bind を依存に追加
**Blast radius:** 1 ファイル

### DELTA-002: 既定の文字コード
**Category:** Behavioral-silent
**Sites:** {DAO}:3
**Fix:** Judgment — UTF-8 を明示する
**Blast radius:** 1 ファイル
**Test before touch:** 日本語のユーザー名の保存と読み込み
"""


def junit(cases):
    rows = "".join(f'<testcase classname="{c}" name="{n}">{"<failure/>" if s == "failed" else ""}</testcase>' for c, n, s in cases)
    return f"<testsuite>{rows}</testsuite>"


BASE = [("MemoryUserDatabaseTest", "testSave", "passed"), ("MemoryUserDatabaseTest", "testLoad", "passed"),
        ("MemoryUserDatabaseTest", "testBroken", "failed")]


@pytest.fixture
def legacy(workspace):
    workspace.file(f"legacy/billing/{DAO}", "class MemoryUserDatabase {\n  JAXB x;\n  String charset;\n}\n")
    workspace.file("legacy/billing/mailreader-dao/src/test/java/MemoryUserDatabaseTest.java",
                   "class MemoryUserDatabaseTest {\n  void testSave() {}\n  void testLoad() {}\n  void testBroken() {}\n}\n")
    workspace.file("legacy/billing/mailreader-dao/pom.xml", "<project/>")
    workspace.system("billing")
    return workspace


def test_the_working_copy_is_made_once_without_build_output(legacy):
    legacy.file("legacy/billing/mailreader-dao/target/classes/X.class", "binary")

    first = run_cli("uplift", "workcopy", "billing", cwd=legacy.root)
    legacy.file("modernized/billing-uplifted/marker.txt", "mine")
    second = run_cli("uplift", "workcopy", "billing", cwd=legacy.root)

    copy = legacy.root / "modernized/billing-uplifted"
    assert first.code == 0 and "作りました" in first.out and "すでにあります" in second.out
    assert (copy / DAO).is_file() and not (copy / "mailreader-dao/target").exists()
    assert (copy / "marker.txt").is_file()


def test_a_catalog_with_real_sites_passes(legacy):
    legacy.file("analysis/billing/DELTA_CATALOG.md", CATALOG)

    result = run_cli("uplift", "catalog-check", "billing", cwd=legacy.root)

    assert result.code == 0, result.err
    assert "2 件" in result.out and "Behavioral-silent 1" in result.out


@pytest.mark.parametrize("old, new, message", [
    ("**Category:** API removed", "**Category:** Breaking", "Category は"),
    ("**Fix:** Mechanical", "**Fix:** Easy", "Fix は"),
    (f"{DAO}:2", "nowhere/X.java:1", "ファイルが legacy にありません"),
    (f"{DAO}:3", f"{DAO}:300", "行数を超えています"),
])
def test_bad_catalogs_are_refused(legacy, old, new, message):
    legacy.file("analysis/billing/DELTA_CATALOG.md", CATALOG.replace(old, new, 1))

    result = run_cli("uplift", "catalog-check", "billing", cwd=legacy.root)

    assert result.code == 2 and message in result.err


def record(workspace, cases=BASE):
    workspace.file("runs/old/TEST-x.xml", junit(cases))
    return run_cli("uplift", "baseline", "billing", "--junit", "runs/old", cwd=workspace.root)


def test_the_baseline_is_recorded_from_result_files(legacy):
    result = record(legacy)

    data = json.loads((legacy.root / "analysis/billing/baseline.json").read_text(encoding="utf-8"))
    text = (legacy.root / "analysis/billing/BASELINE.md").read_text(encoding="utf-8")
    assert result.code == 0 and "3 件" in result.out and "失敗 1 件" in result.out
    assert data["tests"]["MemoryUserDatabaseTest#testBroken"] == "failed"
    assert data["recorded"] and (legacy.root / data["recorded"][0]).is_file()
    assert text.startswith("# Baseline") and "Recorded: analysis/billing/baseline/" in text
    assert "## Approved differences" in text


def test_a_baseline_cannot_be_typed(legacy):
    legacy.file("runs/old/notes.xml", "<nothing/>")

    result = run_cli("uplift", "baseline", "billing", "--junit", "runs/old", cwd=legacy.root)

    assert result.code == 2 and "手で書かず" in result.err


def diff(workspace, cases):
    workspace.file("runs/new/TEST-x.xml", junit(cases))
    return run_cli("uplift", "diff", "billing", "--junit", "runs/new", cwd=workspace.root)


def test_failures_the_baseline_already_had_are_not_worse(legacy):
    record(legacy)

    result = diff(legacy, BASE + [("NewTest", "pinsCharset", "passed")])

    assert result.code == 0 and "悪化 0 件" in result.out and "新しいテスト 1 件" in result.out


def test_a_regression_or_a_lost_test_is_worse_until_a_person_approves_it(legacy):
    record(legacy)

    worse = diff(legacy, [("MemoryUserDatabaseTest", "testSave", "failed"), ("MemoryUserDatabaseTest", "testBroken", "failed")])
    assert worse.code == 1 and "失敗するようになった 1 件、なくなった 1 件" in worse.out

    path = legacy.root / "analysis/billing/BASELINE.md"
    path.write_text(path.read_text(encoding="utf-8") + "| MemoryUserDatabaseTest#testSave | 文字コードの仕様変更 |\n"
                    "| MemoryUserDatabaseTest#testLoad | 統合した |\n", encoding="utf-8")
    approved = diff(legacy, [("MemoryUserDatabaseTest", "testSave", "failed"), ("MemoryUserDatabaseTest", "testBroken", "failed")])
    assert approved.code == 0 and "承認済みの相違 2 件" in approved.out


def test_rerecording_keeps_the_approved_differences(legacy):
    record(legacy)
    path = legacy.root / "analysis/billing/BASELINE.md"
    path.write_text(path.read_text(encoding="utf-8") + "| A#b | 理由 |\n", encoding="utf-8")

    record(legacy)

    assert "| A#b | 理由 |" in path.read_text(encoding="utf-8")


def test_checks_find_removed_tests_and_unpinned_silent_deltas(legacy):
    legacy.file("analysis/billing/DELTA_CATALOG.md", CATALOG)
    run_cli("uplift", "workcopy", "billing", cwd=legacy.root)
    (legacy.root / "modernized/billing-uplifted/mailreader-dao/src/test/java/MemoryUserDatabaseTest.java").unlink()

    result = run_cli("uplift", "checks", "billing", cwd=legacy.root)

    assert result.code == 1 and "削除 1 件" in result.out and "DELTA-002" in result.out

    legacy.file("modernized/billing-uplifted/mailreader-dao/src/test/java/MemoryUserDatabaseTest.java",
                "class MemoryUserDatabaseTest {\n  void testSave() {}\n  void testLoad() {}\n  void testBroken() {}\n}\n")
    legacy.file("modernized/billing-uplifted/mailreader-dao/src/test/java/CharsetTest.java",
                "// DELTA-002: MemoryUserDatabase は UTF-8 で保存する\nclass CharsetTest {}\n")
    assert run_cli("uplift", "checks", "billing", cwd=legacy.root).code == 0


# ---------------------------------------------------------------- the uplift verdict

UPLIFT_BRIEF = (FIXTURES / "brief_mailreader.md").read_text(encoding="utf-8") \
    .replace("Command: /modernize-transform\nModules: LogonAction, Logon.jsp", "Command: /modernize-uplift\nModules: MemoryUserDatabase") \
    .replace("Command: /code-modernization:modernize-transform\nModules: SubscriptionAction, MainMenuAction",
             "Command: /modernize-uplift\nModules: LocaleAction")


def test_an_uplift_unit_is_judged_against_its_baseline(legacy):
    legacy.file("analysis/billing/topology.json", json.dumps(TOPOLOGY, ensure_ascii=False))
    legacy.file("analysis/billing/MODERNIZATION_BRIEF.md", UPLIFT_BRIEF)
    legacy.file("analysis/billing/DELTA_CATALOG.md", CATALOG)
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "full", cwd=legacy.root)
    run_cli("uplift", "workcopy", "billing", cwd=legacy.root)
    legacy.file("modernized/billing-uplifted/mailreader-dao/src/test/java/CharsetTest.java", "// MemoryUserDatabase UTF-8\n")
    record(legacy)

    modules = run_cli("modules", "list", "--json", cwd=legacy.root).json()
    assert modules[0]["folder"].endswith("billing-uplifted/mailreader-dao/src/main/java/org/apache/struts/apps/mailreader/dao/impl/memory")
    assert modules[0]["state"] == "in-progress"

    legacy.file("modernized/billing-uplifted/UPLIFT_NOTES.md", "## MemoryUserDatabase\nDELTA-001 を修正。Canary: x → 1 tests failed\n")
    legacy.file("analysis/billing/equivalence/runs/new.xml", junit([("MemoryUserDatabaseTest", "testSave", "failed"),
                                                                   ("MemoryUserDatabaseTest", "testLoad", "passed")]))
    legacy.file("analysis/billing/equivalence/canary.xml", junit([("MemoryUserDatabaseTest", "testLoad", "failed"),
                                                                 ("MemoryUserDatabaseTest", "testSave", "failed")]))
    legacy.file("analysis/billing/equivalence/test-runs.json", json.dumps({
        "legacy": {"ran": True}, "suites": [{"module": "MemoryUserDatabase", "junit": ["analysis/billing/equivalence/runs/new.xml"]}],
        "canaries": [{"module": "MemoryUserDatabase", "junit": ["analysis/billing/equivalence/canary.xml"]}]}))

    run_cli("verify", "pack", "billing", cwd=legacy.root)

    entry = json.loads((legacy.root / "analysis/billing/VERIFICATION.json").read_text(encoding="utf-8"))["modules"]["MemoryUserDatabase"]
    texts = " ".join(r["text"] for r in entry["reasons"])
    assert entry["verdict"] == "NOT PROVEN"
    assert "ベースラインで通っていたテストのうち 1 件" in texts or "失敗しています" in texts
    assert "比較ケースがありません" not in texts, "an uplift is judged by its baseline, not by output cases"
