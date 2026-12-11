"""Rule reviews: the /modernize-review CLI and the dashboard deck write one ledger without losing each other's work."""

from __future__ import annotations

import http.client
import json
import subprocess
import sys
from urllib.parse import urlparse

import pytest

from conftest import RUNTIME, run_cli
from test_dashboard import get, server  # noqa: F401 - the server fixture

JAVA = "class LogonAction {\n  boolean check(String a, String b) {\n    if (a == null || !a.equals(b)) {\n      return false;\n    }\n    return true;\n  }\n}\n"


def rule(name, priority="P0", confidence="High", source="src/LogonAction.java:3-5", **extra):
    return {"name": name, "category": "Validation", "priority": priority, "source": source, "given": "g", "when": "w",
            "then": "t", "confidence": confidence, "shard": "src", **extra}


@pytest.fixture
def rules(workspace):
    """Three rules: RULE-001 flagged (defect), RULE-002 flagged (Low, with an SME question), RULE-003 a settled P1 rule."""
    workspace.file("legacy/billing/src/LogonAction.java", JAVA)
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")
    workspace.file("analysis/billing/topology.json", json.dumps({"root": {"id": "sys", "name": "b", "kind": "system", "children": []}}))
    result = {"confirmedRules": [rule("ロック", confidence="Low", smeQuestion="何回で？", source="src/LogonAction.java:6"),
                                 rule("一致", suspectedDefect="null を許す", source="src/LogonAction.java:3-5"),
                                 rule("表示", priority="P1", source="src/LogonAction.java:2")], "stats": {}}
    workspace.file("r.json", json.dumps(result, ensure_ascii=False))
    assert run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root).code == 0
    assert run_cli("rules", "render", cwd=workspace.root).code == 0
    return workspace


def ledger(workspace):
    return json.loads((workspace.root / "analysis/billing/RULE_REVIEWS.json").read_text(encoding="utf-8"))["reviews"]


def listed(workspace, *args):
    return run_cli("review", "list", "--json", *args, cwd=workspace.root).json()


# ---------------------------------------------------------------- the CLI

def test_flagged_p0_rules_are_listed_until_decided(rules):
    first = listed(rules)
    assert [c["id"] for c in first["cards"]] == ["RULE-001", "RULE-002"]
    assert first["cards"][1]["smeQuestion"] == "何回で？"

    run_cli("review", "record", "billing", "--rule", "RULE-001", "--verdict", "confirmed", "--note", "3 回で正しい",
            cwd=rules.root)

    assert [c["id"] for c in listed(rules)["cards"]] == ["RULE-002"]
    assert [c["id"] for c in listed(rules, "--scope", "all")["cards"]] == ["RULE-002", "RULE-003"]
    assert len(listed(rules, "--scope", "all", "--include-decided")["cards"]) == 3


def test_record_writes_json_and_markdown_and_never_touches_the_catalog(rules):
    before = (rules.root / "analysis/billing/BUSINESS_RULES.md").read_text(encoding="utf-8")
    rules.file("answers.json", json.dumps([{"rule": "RULE-001", "verdict": "wrong", "note": "回数は設定値"},
                                           {"rule": "RULE-002", "verdict": "discuss"}], ensure_ascii=False))

    result = run_cli("review", "record", "billing", "--file", "answers.json", cwd=rules.root)

    entries = ledger(rules)
    table = (rules.root / "analysis/billing/RULE_REVIEWS.md").read_text(encoding="utf-8")
    assert result.code == 0, result.err
    assert entries["RULE-001"]["verdict"] == "wrong" and entries["RULE-001"]["note"] == "回数は設定値"
    assert entries["RULE-001"]["title"] == "一致" and entries["RULE-001"]["at"][:4].isdigit()
    assert "| RULE-001 | wrong |" in table and "誤り・不要 1 件、要相談 1 件" in table
    assert (rules.root / "analysis/billing/BUSINESS_RULES.md").read_text(encoding="utf-8") == before


def test_a_new_verdict_keeps_the_earlier_note_and_undo_removes_it(rules):
    run_cli("review", "record", "billing", "--rule", "RULE-001", "--verdict", "discuss", "--note", "要確認", cwd=rules.root)
    run_cli("review", "record", "billing", "--rule", "RULE-001", "--verdict", "confirmed", cwd=rules.root)
    assert ledger(rules)["RULE-001"] == {**ledger(rules)["RULE-001"], "verdict": "confirmed", "note": "要確認"}

    assert "取り消しました" in run_cli("review", "undo", "billing", "--rule", "RULE-001", cwd=rules.root).out
    assert "RULE-001" not in ledger(rules)


@pytest.mark.parametrize("args, message", [
    (["--rule", "RULE-999", "--verdict", "confirmed"], "そのルールはありません"),
    ([], "--rule と --verdict"),
])
def test_bad_records_are_refused(rules, args, message):
    result = run_cli("review", "record", "billing", *args, cwd=rules.root)

    assert result.code == 2 and message in result.err


def test_cited_lines_are_shown_with_context(rules):
    out = run_cli("review", "lines", "billing", "--rule", "RULE-001", cwd=rules.root).out

    assert out.startswith("src/LogonAction.java:3-5")
    assert ">     3 |     if (a == null" in out and "      1 | class LogonAction {" in out


def test_a_hostile_ledger_is_read_without_trusting_it(rules):
    rules.file("analysis/billing/RULE_REVIEWS.json", json.dumps({"reviews": {
        "RULE-001": {"verdict": "confirmed", "note": "x" * 2000, "evil": 1},
        "__proto__": {"verdict": "confirmed"}, "RULE-002": {"verdict": "approved!"}, "../x": {"verdict": "wrong"}}}))

    run_cli("review", "record", "billing", "--rule", "RULE-003", "--verdict", "confirmed", cwd=rules.root)

    entries = ledger(rules)
    assert sorted(entries) == ["RULE-001", "RULE-003"]
    assert len(entries["RULE-001"]["note"]) == 500 and "evil" not in entries["RULE-001"]


def test_status_moves_from_review_to_the_brief_once_everything_flagged_is_decided(rules):
    assert run_cli("status", "--json", cwd=rules.root).json()["next"]["command"] == "/code-modernization:modernize-review billing"

    rules.file("a.json", json.dumps([{"rule": "RULE-001", "verdict": "confirmed"}, {"rule": "RULE-002", "verdict": "discuss"}]))
    run_cli("review", "record", "billing", "--file", "a.json", cwd=rules.root)

    assert run_cli("status", "--json", cwd=rules.root).json()["next"]["command"] == "/code-modernization:modernize-brief billing"


def test_parallel_writers_do_not_lose_each_others_verdicts(rules):
    env = {"PYTHONPATH": str(RUNTIME), "PYTHONUTF8": "1", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    procs = [subprocess.Popen([sys.executable, "-m", "modernize", "review", "record", "billing", "--rule", rule_id,
                               "--verdict", "confirmed"], cwd=rules.root, env=env)
             for rule_id in ("RULE-001", "RULE-002", "RULE-003") * 3]
    assert all(p.wait(timeout=60) == 0 for p in procs)

    assert sorted(ledger(rules)) == ["RULE-001", "RULE-002", "RULE-003"]
    assert not (rules.root / "analysis/billing/RULE_REVIEWS.json.lock").exists()


# ---------------------------------------------------------------- the dashboard deck

def post(url, body, token):
    parsed = urlparse(url)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    connection.request("POST", "/api/review", body=json.dumps(body, ensure_ascii=False).encode(),
                       headers={"Content-Type": "application/json", "X-Modernize-Token": token})
    response = connection.getresponse()
    body = response.read()
    is_json = "json" in (response.getheader("Content-Type") or "")
    return response.status, json.loads(body) if is_json and body else {}


def test_deck_cards_and_verdicts_share_the_ledger_with_the_cli(rules, server):  # noqa: F811
    token = json.loads(get(server + "api/token")[2])["token"]
    cards = json.loads(get(server + "api/review?scope=flagged")[2])
    assert [c["id"] for c in cards["cards"]] == ["RULE-001", "RULE-002"]
    assert cards["labels"]["confirm"] == "正しい"

    run_cli("review", "record", "billing", "--rule", "RULE-002", "--verdict", "wrong", "--note", "CLI から", cwd=rules.root)
    status, answer = post(server, {"system": "billing", "rule": "RULE-001", "verdict": "discuss", "note": "画面から"}, token)

    entries = ledger(rules)
    assert status == 200 and answer["review"]["verdict"] == "discuss"
    assert entries["RULE-001"]["note"] == "画面から" and entries["RULE-002"]["note"] == "CLI から"
    decided = json.loads(get(server + "api/review?scope=flagged")[2])["cards"]
    assert [c["review"]["verdict"] for c in decided] == ["discuss", "wrong"]


def test_deck_posts_need_the_token_and_a_known_rule(rules, server):  # noqa: F811
    token = json.loads(get(server + "api/token")[2])["token"]

    assert post(server, {"system": "billing", "rule": "RULE-001", "verdict": "confirmed"}, "wrong-token")[0] == 403
    assert post(server, {"system": "billing", "rule": "RULE-404", "verdict": "confirmed"}, token)[0] == 400
    assert post(server, {"system": "billing", "rule": "RULE-001", "verdict": "maybe"}, token)[0] == 400
    assert not (rules.root / "analysis/billing/RULE_REVIEWS.json").exists()


def test_deck_shows_the_cited_lines(rules, server):  # noqa: F811
    part = json.loads(get(server + "api/excerpt?rule=RULE-001")[2])

    assert part["file"] == "src/LogonAction.java"
    assert [l["n"] for l in part["lines"] if l["cited"]] == [3, 4, 5]


def test_the_token_is_not_served_to_another_host_name(server):  # noqa: F811
    assert get(server + "api/token", host="evil.example:80")[0] == 403


def test_the_review_script_is_served(server):  # noqa: F811
    status, _headers, body = get(server + "review.js")
    assert status == 200 and b"ModernizeReview" in body
