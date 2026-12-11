"""The brief gate, the approval bound to the brief's text, and the gates the build commands obey."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
from urllib.parse import urlparse

import pytest

from conftest import run_cli
from test_dashboard import get, server  # noqa: F401 - the server fixture

FIXTURES = Path(__file__).parent / "fixtures"
TOPOLOGY = json.loads((FIXTURES / "topology_mailreader.json").read_text(encoding="utf-8"))
BRIEF = (FIXTURES / "brief_mailreader.md").read_text(encoding="utf-8")
LOGON = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/LogonAction.java"
SUBS = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/SubscriptionAction.java"


def rule(name, source, priority="P0", confidence="High"):
    return {"name": name, "category": "Validation", "priority": priority, "source": source, "given": "g", "when": "w",
            "then": "t", "confidence": confidence, "shard": "s"}


@pytest.fixture
def planned(workspace):
    workspace.file(f"legacy/billing/{LOGON}", "class LogonAction {\n  int a;\n  int b;\n}\n")
    workspace.file(f"legacy/billing/{SUBS}", "class SubscriptionAction {\n  int a;\n}\n")
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")
    workspace.file("analysis/billing/topology.json", json.dumps(TOPOLOGY, ensure_ascii=False))
    result = {"confirmedRules": [rule("パスワード一致", f"{LOGON}:2"), rule("購読", f"{SUBS}:2"),
                                 rule("表示", f"{LOGON}:3", priority="P1")], "stats": {}}
    workspace.file("r.json", json.dumps(result, ensure_ascii=False))
    assert run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root).code == 0
    assert run_cli("rules", "render", cwd=workspace.root).code == 0
    workspace.file("analysis/billing/MODERNIZATION_BRIEF.md", BRIEF)
    return workspace


def check(workspace):
    return run_cli("brief", "check", cwd=workspace.root)


def next_command(workspace):
    return run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"]


# ---------------------------------------------------------------- check

def test_a_well_formed_brief_passes(planned):
    result = check(planned)

    assert result.code == 0, result.err
    assert "フェーズ 2 件" in result.out and "modernize-transform" in result.out


@pytest.mark.parametrize("old, new, message", [
    ("## 6. Validation Strategy", "## 6. Testing", "Validation Strategy"),
    ("Modules: SubscriptionAction, MainMenuAction", "Modules: SubscriptionAction, Ghost", "マップにない id があります: Ghost"),
    ("Command: /modernize-transform", "Command: /modernize-rewrite", "Command は"),
    ("Scale: M", "Scale: 3 weeks", "Scale は"),
    ("flowchart LR\n  P1 --> P2", "gantt\n  title x", "gantt"),
    ("特性テストと新旧の比較。", "約 6 人月。", "人月"),
    ("Approval covers: Phase 1 only | Full plan", "", "Approval Block"),
    ("#### Phase 2 — 購読の管理", "#### Phase 3 — 購読の管理", "番号が順番"),
])
def test_broken_briefs_are_refused_with_the_reason(planned, old, new, message):
    planned.file("analysis/billing/MODERNIZATION_BRIEF.md", BRIEF.replace(old, new))

    result = check(planned)

    assert result.code == 2
    assert message in result.err


def test_a_disputed_rule_cannot_be_settled_behaviour(planned):
    planned.file("a.json", json.dumps([{"rule": "RULE-001", "verdict": "discuss"}]))
    run_cli("review", "record", "billing", "--file", "a.json", cwd=planned.root)

    assert "RULE-001" in check(planned).err

    planned.file("analysis/billing/MODERNIZATION_BRIEF.md",
                 BRIEF.replace("- RULE-001 パスワード一致", "- RULE-001 パスワード一致（要相談のため未決。フェーズ 1 をブロック）"))
    assert check(planned).code == 0


# ---------------------------------------------------------------- approval

def test_signing_records_the_approval_against_the_text(planned):
    result = run_cli("brief", "sign", "billing", "--name", "山田 花子", "--covers", "phase1", cwd=planned.root)

    text = (planned.root / "analysis/billing/MODERNIZATION_BRIEF.md").read_text(encoding="utf-8")
    record = json.loads((planned.root / "analysis/billing/BRIEF_APPROVAL.json").read_text(encoding="utf-8"))
    assert result.code == 0 and "山田 花子" in result.out
    assert "Approved by: 山田 花子  Date: " in text and "Approval covers: Phase 1 only" in text
    assert record["covers"] == "phase1" and len(record["sha256"]) == 64
    assert run_cli("brief", "state", cwd=planned.root).code == 0


def test_editing_the_brief_after_approval_voids_it(planned):
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "full", cwd=planned.root)
    path = planned.root / "analysis/billing/MODERNIZATION_BRIEF.md"
    path.write_text(path.read_text(encoding="utf-8").replace("Scale: S", "Scale: M"), encoding="utf-8")

    state = run_cli("brief", "state", cwd=planned.root)

    assert state.code == 1 and "承認後に変更" in state.out
    assert next_command(planned) == "/code-modernization:modernize-brief billing --approve"


@pytest.mark.parametrize("args", [["--name", " ", "--covers", "full"], ["--name", "x" * 81, "--covers", "full"]])
def test_signing_needs_a_name(planned, args):
    assert run_cli("brief", "sign", "billing", *args, cwd=planned.root).code == 2


# ---------------------------------------------------------------- gates

def gate(workspace, *args):
    return run_cli("gate", "check", "billing", "--command", "modernize-transform", *args, cwd=workspace.root)


def test_an_unsigned_brief_stops_every_build(planned):
    result = gate(planned, "--module", "LogonAction")

    assert result.code == 2 and "承認されていません" in result.err


def test_a_signed_full_plan_allows_its_modules(planned):
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "full", cwd=planned.root)

    assert gate(planned, "--module", "LogonAction").code == 0
    assert gate(planned, "--module", "SubscriptionAction").code == 0
    outside = gate(planned, "--module", "MemoryUserDatabase")
    assert outside.code == 2 and "どのフェーズにもありません" in outside.err
    other = run_cli("gate", "check", "billing", "--command", "modernize-uplift", "--module", "LogonAction", cwd=planned.root)
    assert other.code == 2 and "modernize-transform の対象" in other.err


def test_phase_one_approval_covers_phase_one_only(planned):
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "phase1", cwd=planned.root)

    assert gate(planned, "--module", "LogonAction").code == 0
    later = gate(planned, "--module", "SubscriptionAction")
    assert later.code == 2 and "フェーズ 2 には承認が必要" in later.err


def test_a_p0_rule_under_discussion_stops_its_module_and_wrong_rules_are_named(planned):
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "full", cwd=planned.root)
    planned.file("a.json", json.dumps([{"rule": "RULE-002", "verdict": "discuss"}, {"rule": "RULE-003", "verdict": "wrong"},
                                       {"rule": "RULE-001", "verdict": "confirmed"}]))
    run_cli("review", "record", "billing", "--file", "a.json", cwd=planned.root)

    logon = gate(planned, "--module", "LogonAction")
    subs = gate(planned, "--module", "SubscriptionAction")

    rules = run_cli("review", "list", "--json", "--scope", "all", "--include-decided", cwd=planned.root).json()["cards"]
    names = {c["id"]: c["name"] for c in rules}
    assert names["RULE-002"] == "購読"
    assert logon.code == 0 and "RULE-003" in logon.out
    assert subs.code == 2 and "RULE-002" in subs.err


# ---------------------------------------------------------------- next step

def test_next_steps_follow_the_brief(planned):
    (planned.root / "analysis/billing/MODERNIZATION_BRIEF.md").unlink()
    assert next_command(planned) == "/code-modernization:modernize-brief billing"

    planned.file("analysis/billing/MODERNIZATION_BRIEF.md", BRIEF)
    assert next_command(planned) == "/code-modernization:modernize-brief billing --approve"

    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "phase1", cwd=planned.root)
    data = run_cli("status", "--json", cwd=planned.root).json()
    assert data["next"]["command"] == "/code-modernization:modernize-transform billing LogonAction"
    assert "ログオン（パイロット）" in data["next"]["reason"]
    assert {"id": "brief", "artifact": "MODERNIZATION_BRIEF.md", "done": True} in data["stages"]


def test_understand_stops_after_the_brief(planned):
    planned.file("analysis/billing/intent.json", json.dumps({"goal": "understand"}))
    run_cli("brief", "sign", "billing", "--name", "山田", "--covers", "full", cwd=planned.root)

    assert next_command(planned) == "/code-modernization:modernize-status billing"


# ---------------------------------------------------------------- dashboard

def test_the_dashboard_signs_with_the_token(planned, server):  # noqa: F811
    state = json.loads(get(server + "api/state")[2])
    assert state["brief"]["state"] == "unsigned"
    token = json.loads(get(server + "api/token")[2])["token"]

    parsed = urlparse(server)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    body = json.dumps({"system": "billing", "name": "佐藤", "covers": "full"}, ensure_ascii=False).encode()
    connection.request("POST", "/api/sign", body=body, headers={"Content-Type": "application/json", "X-Modernize-Token": token})
    response = connection.getresponse()
    answer = json.loads(response.read())

    assert response.status == 200 and answer["approval"]["name"] == "佐藤"
    assert json.loads(get(server + "api/state")[2])["brief"]["state"] == "signed"
