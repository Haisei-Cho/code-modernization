"""X-ray reads: reading a legacy file returns what the analysis knows about it as additionalContext."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_cli

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "topology_mailreader.json").read_text(encoding="utf-8"))
LOGON = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/LogonAction.java"
LOGOFF = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/LogoffAction.java"


def rule(name, source, priority="P0"):
    return {"name": name, "category": "Validation", "priority": priority, "source": source, "given": "g", "when": "w",
            "then": "t", "confidence": "High", "shard": "auth"}


@pytest.fixture
def analysed(workspace):
    workspace.file(f"legacy/billing/{LOGON}", "class LogonAction {\n" + "  int x;\n" * 60 + "}\n")
    workspace.file(f"legacy/billing/{LOGOFF}", "class LogoffAction {}\n")
    workspace.file("analysis/billing/topology.json", json.dumps(FIXTURE, ensure_ascii=False))
    result = {"confirmedRules": [rule("パスワード一致", f"{LOGON}:10-12"), rule("ロック", f"{LOGON}:40-41", "P1")],
              "stats": {}}
    workspace.file("r.json", json.dumps(result, ensure_ascii=False))
    assert run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root).code == 0
    return workspace


def read(workspace, path, **extra):
    payload = {"toolName": "view", "toolArgs": {"path": path, **extra}, "cwd": str(workspace.root)}
    result = run_cli("hook", "post-tool-use", cwd=workspace.root, stdin=json.dumps(payload))
    assert result.code == 0
    return json.loads(result.out).get("additionalContext", "")


def test_a_legacy_read_carries_the_map_and_the_rules(analysed):
    note = read(analysed, f"legacy/billing/{LOGON}")

    assert note.startswith(f"code-modernization x-ray for legacy/billing/{LOGON}")
    assert "Map node: LogonAction (module)" in note
    assert "Called by: Logon.jsp" in note
    assert "Calls: MainMenuAction, MemoryUserDatabase" in note
    assert "Business flows: ログオンしてメニューを開く" in note
    assert "do not call it dead" in note
    assert "RULE-001 P0 L10-12: パスワード一致" in note and "RULE-002 P1 L40-41: ロック" in note


def test_a_window_narrows_the_rules_to_the_lines_read(analysed):
    note = read(analysed, f"legacy/billing/{LOGON}", view_range=[35, 50])

    assert "Business rules citing these lines:" in note
    assert "RULE-002" in note and "RULE-001" not in note


def test_disputed_rules_are_marked(analysed):
    analysed.file("a.json", json.dumps([{"rule": "RULE-001", "verdict": "wrong"}]))
    run_cli("review", "record", "billing", "--file", "a.json", cwd=analysed.root)

    note = read(analysed, f"legacy/billing/{LOGON}")

    assert "RULE-001 P0 L10-12: パスワード一致 [person: wrong]" in note
    assert "not to be used as a test oracle" in note


def test_dead_end_candidates_are_said_so(analysed):
    note = read(analysed, f"legacy/billing/{LOGOFF}")

    assert "Dead-end candidate" in note and "do not call it dead" not in note


def test_transformed_files_point_to_their_notes(analysed):
    analysed.file("modernized/billing/auth/TRANSFORMATION_NOTES.md", "| LogonAction.java | LogonController |\n")

    assert "Already transformed: see modernized/billing/auth/TRANSFORMATION_NOTES.md" in read(analysed, f"legacy/billing/{LOGON}")


def test_xray_can_be_turned_off(analysed):
    analysed.config(xray=False)

    assert read(analysed, f"legacy/billing/{LOGON}") == ""


def test_files_outside_the_legacy_tree_get_nothing(analysed):
    analysed.file("README.md", "hello\n")

    assert read(analysed, "README.md") == ""
    assert read(analysed, "analysis/billing/topology.json") == ""


def test_a_path_taken_from_the_workspace_root_is_redirected(analysed):
    note = read(analysed, LOGON)

    assert "not at the workspace root" in note
    assert f"legacy/billing/{LOGON}" in note


def test_reads_with_xray_are_marked_in_the_activity_log(analysed):
    read(analysed, f"legacy/billing/{LOGON}")
    analysed.file("legacy/billing/notes.txt", "x\n")
    read(analysed, "legacy/billing/notes.txt")

    events = [json.loads(line) for line in (analysed.root / ".modernize/activity.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e.get("xray", False) for e in events] == [True, False]


def test_the_note_is_bounded(analysed):
    many = {"confirmedRules": [rule(f"ルール{i}", f"{LOGON}:{i + 2}") for i in range(40)], "stats": {}}
    analysed.file("many.json", json.dumps(many, ensure_ascii=False))
    run_cli("rules", "save", "billing", "--file", "many.json", cwd=analysed.root)

    note = read(analysed, f"legacy/billing/{LOGON}")

    assert len(note) <= 2000
    assert "- …" in note


def test_without_analysis_a_legacy_read_gets_nothing(workspace):
    workspace.file("legacy/billing/A.java", "class A {}\n")
    workspace.system("billing")

    assert read(workspace, "legacy/billing/A.java") == ""
