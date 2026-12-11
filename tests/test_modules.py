"""Built modules: picking the next one, reading test reports, running tests, the notes gate, and the next step."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_cli
from test_dashboard import get, server  # noqa: F401 - the server fixture

FIXTURES = Path(__file__).parent / "fixtures"
TOPOLOGY = json.loads((FIXTURES / "topology_mailreader.json").read_text(encoding="utf-8"))
BRIEF = (FIXTURES / "brief_mailreader.md").read_text(encoding="utf-8")

JUNIT = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="LogonTest" tests="3" failures="0" errors="0" skipped="0">
  <testcase name="rule001_mismatchFails" classname="LogonTest"/>
  <testcase name="rule001_matchPasses" classname="LogonTest"/>
  <testcase name="rule002_lockout" classname="LogonTest"><failure message="x"/></testcase>
</testsuite>
"""

NOTES = """# TRANSFORMATION_NOTES — LogonAction

## Mapping
| Legacy | Target |
|---|---|
| LogonAction.java:40-60 | LogonController.java:20-35 |

## Deviations
なし

## Not migrated
なし

## Evidence
テスト 12 件成功。equivalence cases executed: 12
Canary: 比較を反転 → 4 tests failed

## Follow-ups
- 購読の管理
"""


@pytest.fixture
def planned(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")
    workspace.file("analysis/billing/topology.json", json.dumps(TOPOLOGY, ensure_ascii=False))
    workspace.file("analysis/billing/BUSINESS_RULES.md", "# rules\n")
    workspace.file("analysis/billing/MODERNIZATION_BRIEF.md", BRIEF)
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "full", cwd=workspace.root)
    return workspace


def built(workspace, module="LogonAction", notes=NOTES):
    workspace.file(f"modernized/billing/{module}/TRANSFORMATION_NOTES.md", notes)


def next_command(workspace):
    return run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"]


def test_modules_come_from_the_brief_in_phase_order(planned):
    items = run_cli("modules", "list", "--json", cwd=planned.root).json()

    assert [(m["phase"], m["module"], m["state"]) for m in items] == [
        (1, "LogonAction", "not-started"), (1, "Logon.jsp", "not-started"),
        (2, "SubscriptionAction", "not-started"), (2, "MainMenuAction", "not-started")]
    assert items[1]["folder"] == "modernized/billing/Logon.jsp"


def test_pick_takes_the_pilot_first_then_the_next_unbuilt(planned):
    first = run_cli("modules", "pick", "billing", "--command", "modernize-transform", cwd=planned.root)
    assert json.loads(first.out)["module"] == "LogonAction"

    built(planned)
    planned.file("modernized/billing/Logon.jsp/pom.xml", "<project/>")

    picked = json.loads(run_cli("modules", "pick", "billing", "--command", "modernize-transform", cwd=planned.root).out)
    assert picked["module"] == "Logon.jsp"
    assert run_cli("modules", "pick", "billing", "--command", "modernize-uplift", cwd=planned.root).code == 1


def test_next_step_walks_the_modules_then_hardens(planned):
    assert next_command(planned) == "/code-modernization:modernize-transform billing LogonAction"

    for module in ("LogonAction", "Logon.jsp", "SubscriptionAction", "MainMenuAction"):
        built(planned, module)

    # Every built module is verified independently before anything else (see test_verify for the rest of the walk).
    assert next_command(planned) == "/code-modernization:modernize-verify billing LogonAction"


@pytest.mark.parametrize("name, content, expected", [
    ("target/surefire-reports/TEST-LogonTest.xml", JUNIT, (3, 1, 0, 0)),
    ("build/test-results/test/TEST-x.xml", '<testsuites><testsuite tests="5" failures="1" errors="1" skipped="2"/></testsuites>', (5, 1, 1, 2)),
    ("TestResults/run.trx", '<TestRun xmlns="http://microsoft.com/schemas/VisualStudio/TeamTest/2010"><ResultSummary><Counters total="4" failed="0" error="0" notExecuted="1"/></ResultSummary></TestRun>', (4, 0, 0, 1)),
    (".modernize/test-report.json", '{"total": 2, "failures": 0, "errors": 0, "skipped": 0}', (2, 0, 0, 0)),
])
def test_test_reports_are_read_from_the_runner(planned, name, content, expected):
    planned.file(f"modernized/billing/LogonAction/{name}", content)

    item = run_cli("modules", "list", "--json", cwd=planned.root).json()[0]

    assert (item["tests"]["total"], item["tests"]["failures"], item["tests"]["errors"], item["tests"]["skipped"]) == expected
    assert item["state"] == "in-progress"


def test_running_a_modules_tests_reads_what_ran(planned, tools):
    planned.file("modernized/billing/LogonAction/pom.xml", "<project><properties><maven.compiler.release>21</maven.compiler.release></properties></project>")
    planned.file("modernized/billing/LogonAction/target/surefire-reports/TEST-LogonTest.xml", JUNIT.replace('<failure message="x"/>', ""))
    tools.add("mvn", stdout="Tests run: 3, Failures: 0")
    tools.add("java", stderr='openjdk version "21.0.5"')

    result = run_cli("modules", "test", "billing", "--module", "LogonAction", cwd=planned.root, path=[tools.folder])

    assert result.code == 0, result.out + result.err
    assert "成功 3 / 3" in result.out
    assert any(call.startswith("mvn -B -ntp test") for call in tools.calls())


def test_red_or_empty_test_runs_are_not_passing(planned, tools):
    planned.file("modernized/billing/LogonAction/pom.xml", "<project/>")
    tools.add("mvn", code=1, stdout="BUILD FAILURE")
    tools.add("java", stderr='openjdk version "21.0.5"')

    empty = run_cli("modules", "test", "billing", "--module", "LogonAction", cwd=planned.root, path=[tools.folder])
    planned.file("modernized/billing/LogonAction/target/surefire-reports/TEST-LogonTest.xml", JUNIT)
    red = run_cli("modules", "test", "billing", "--module", "LogonAction", cwd=planned.root, path=[tools.folder])

    assert empty.code == 1 and "0 件実行は「証明なし」" in empty.out
    assert red.code == 1 and "通っていません" in red.out


def test_the_tests_run_in_docker_mounted_read_write(planned, tools):
    planned.file("modernized/billing/LogonAction/pom.xml", "<project><properties><maven.compiler.release>21</maven.compiler.release></properties></project>")
    tools.add("docker", stdout="29.0.0")

    run_cli("modules", "test", "billing", "--module", "LogonAction", cwd=planned.root, path=[tools.folder])

    run = next(call for call in tools.calls() if call.startswith("docker run"))
    assert "maven:3.9.9-eclipse-temurin-21" in run and ":/work " in run and ":ro" not in run


@pytest.mark.parametrize("old, new, message", [
    ("## Deviations", "## 変更点", "Deviations"),
    ("Canary: 比較を反転 → 4 tests failed", "", "Canary"),
    ("Canary: 比較を反転 → 4 tests failed", "Canary: 比較を反転 → 0 tests failed", "0 件"),
    ("equivalence cases executed: 12", "equivalence cases executed: 0", "0 件は「証明なし」"),
    ("なし\n\n## Not", "db.password=Hunter2024\n\n## Not", "認証情報"),
])
def test_the_notes_must_carry_the_evidence(planned, old, new, message):
    built(planned, notes=NOTES.replace(old, new, 1))

    result = run_cli("modules", "notes-check", "billing", "--module", "LogonAction", cwd=planned.root)

    assert result.code == 2 and message in result.err


def test_good_notes_pass(planned):
    built(planned)

    assert run_cli("modules", "notes-check", "billing", "--module", "LogonAction", cwd=planned.root).code == 0


def test_the_dashboard_lists_the_modules(planned, server):  # noqa: F811
    built(planned)
    planned.file("modernized/billing/LogonAction/target/surefire-reports/TEST-LogonTest.xml", JUNIT)

    modules = json.loads(get(server + "api/state")[2])["modules"]

    assert modules[0]["module"] == "LogonAction" and modules[0]["state"] == "built"
    assert modules[0]["tests"]["failures"] == 1 and modules[0]["tests"]["green"] is False
