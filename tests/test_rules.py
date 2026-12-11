"""What /modernize-extract-rules relies on: shards, the citation check, saving and merging runs, the catalog."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_cli

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "topology_mailreader.json").read_text(encoding="utf-8"))
LOGON = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/LogonAction.java"

JAVA = """package demo;

// The password must match.
/* A block comment
   that spans lines */
public class LogonAction {
    public boolean check(String given, String stored) {
        if (given == null || !given.equals(stored)) {
            return false;
        }
        return true;
    }
}
"""


def rule(**changes):
    base = {"name": "パスワード一致", "category": "Validation", "priority": "P0", "source": "src/LogonAction.java:8-10",
            "plainLanguage": "パスワードが一致しなければログオンできない。", "given": "登録済みの利用者",
            "when": "ログオンする", "then": "不一致なら false", "confidence": "High", "shard": "src"}
    base.update(changes)
    return base


def put_code(workspace, path="src/LogonAction.java", text=JAVA, system="billing"):
    workspace.file(f"legacy/{system}/{path}", text)


def write(workspace, name, data):
    return workspace.file(name, json.dumps(data, ensure_ascii=False))


# ---------------------------------------------------------------- shards

def shards(workspace, *args):
    result = run_cli("rules", "shards", *args, cwd=workspace.root)
    saved = workspace.root / "analysis/billing/extract-rules.modules.json"
    return result, json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else None


def test_shards_follow_directories_and_leave_out_build_files_and_tests(workspace):
    workspace.file("legacy/billing/pom.xml", "<project/>\n")
    workspace.file("legacy/billing/src/main/java/A.java", "x\n" * 400)
    workspace.file("legacy/billing/src/main/java/B.java", "x\n" * 400)
    workspace.file("legacy/billing/src/main/webapp/WEB-INF/validation.xml", "<form-validation/>\n" * 350)
    workspace.file("legacy/billing/src/test/java/ATest.java", "x\n" * 100)
    workspace.file("legacy/billing/src/main/webapp/style.css", "a{}\n")

    result, saved = shards(workspace)

    files = sorted(f for s in saved for f in s["files"])
    assert result.code == 0, result.err
    assert files == ["src/main/java/A.java", "src/main/java/B.java", "src/main/webapp/WEB-INF/validation.xml"]
    assert "ディレクトリ構造から" in result.out


def test_long_files_are_cut_into_line_ranges(workspace):
    workspace.file("legacy/billing/src/Big.java", "x\n" * 3200)

    _result, saved = shards(workspace)

    assert [s["lines"] for s in saved] == [[1, 1500], [1501, 3000], [3001, 3200]]
    assert all(s["files"] == ["src/Big.java"] for s in saved)


def test_small_shards_of_one_domain_are_merged(workspace):
    for name in ("a", "b", "c"):
        workspace.file(f"legacy/billing/core/{name}/X.java", "x\n" * 50)

    _result, saved = shards(workspace)

    assert len(saved) == 1 and saved[0]["loc"] == 150


def test_shards_follow_the_map_and_note_unmapped_files(workspace):
    workspace.file("analysis/billing/topology.json", json.dumps(FIXTURE, ensure_ascii=False))
    workspace.file(f"legacy/billing/{LOGON}", "x\n" * 400)
    workspace.file("legacy/billing/apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/SubscriptionAction.java", "x\n" * 400)
    workspace.file("legacy/billing/extra/Orphan.java", "x\n" * 400)

    result, saved = shards(workspace)

    assert "構造のマップから" in result.out
    assert "マップにないファイルが 1 件" in result.out and "extra/Orphan.java" in result.out
    assert {s["name"] for s in saved} >= {"LogonAction", "SubscriptionAction"}
    assert next(s for s in saved if s["name"] == "LogonAction")["domain"] == "ログオンと登録"


def test_pattern_narrows_the_shards(workspace):
    workspace.file("legacy/billing/billing/Rate.java", "x\n" * 400)
    workspace.file("legacy/billing/admin/User.java", "x\n" * 400)

    _result, saved = shards(workspace, "--pattern", "billing/*")

    assert [f for s in saved for f in s["files"]] == ["billing/Rate.java"]


def test_no_shards_is_said(workspace):
    workspace.file("legacy/billing/README.md", "nothing\n")

    result, _saved = shards(workspace)

    assert result.code == 1 and "0 件" in result.out


# ---------------------------------------------------------------- citation check

@pytest.mark.parametrize("source, reason", [
    ("src/LogonAction.java:8-10", None),
    ("src/LogonAction.java:3", "comment-only"),
    ("src/LogonAction.java:4-5", "comment-only"),
    ("src/LogonAction.java:90-95", "bad-range"),
    ("src/Missing.java:1", "no-file"),
    ("../../outside.txt:1", "outside"),
    ("see LogonAction", "missing"),
])
def test_citations_are_checked_against_the_code(workspace, source, reason):
    put_code(workspace)
    write(workspace, "c.json", [rule(source=source)])

    result = run_cli("rules", "check", "billing", "--file", "c.json", "--out", "out.json", cwd=workspace.root)

    out = json.loads((workspace.root / "out.json").read_text(encoding="utf-8"))
    assert result.code == 0, result.err
    if reason is None:
        assert len(out["passed"]) == 1 and out["refused"] == []
    else:
        assert out["passed"] == [] and out["refused"][0]["refused"] == reason


@pytest.mark.parametrize("change, reason", [
    ({"category": "Magic"}, "field:category"),
    ({"priority": "P9"}, "field:priority"),
    ({"then": ""}, "field:then"),
    ({"confidence": "Sure"}, "field:confidence"),
])
def test_malformed_cards_are_refused(workspace, change, reason):
    put_code(workspace)
    write(workspace, "c.json", [rule(**change)])

    run_cli("rules", "check", "billing", "--file", "c.json", "--out", "out.json", cwd=workspace.root)

    assert json.loads((workspace.root / "out.json").read_text(encoding="utf-8"))["refused"][0]["refused"] == reason


def test_xml_and_cobol_comments_are_recognized(workspace):
    put_code(workspace, "WEB-INF/validation.xml", "<!-- required -->\n<field property=\"username\" depends=\"required\"/>\n")
    put_code(workspace, "src/PAY.cbl", "      * COMMENT LINE\n           IF AMOUNT > 100 MOVE 1 TO FLAG.\n")
    write(workspace, "c.json", [rule(source="WEB-INF/validation.xml:1"), rule(source="WEB-INF/validation.xml:2"),
                                rule(source="src/PAY.cbl:1"), rule(source="src/PAY.cbl:2")])

    run_cli("rules", "check", "billing", "--file", "c.json", "--out", "out.json", cwd=workspace.root)
    out = json.loads((workspace.root / "out.json").read_text(encoding="utf-8"))

    assert [r["source"] for r in out["passed"]] == ["WEB-INF/validation.xml:2", "src/PAY.cbl:2"]


# ---------------------------------------------------------------- save, merge, render

def result_of(*rules, **extra):
    return {"confirmedRules": list(rules), "rejectedRules": [], "dataObjects": [], "stats": {"depth": "standard"}, **extra}


def test_save_refuses_a_result_with_an_unchecked_citation(workspace):
    put_code(workspace)
    write(workspace, "r.json", result_of(rule(), rule(name="偽物", source="src/LogonAction.java:3")))

    result = run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root)

    assert result.code == 2 and "偽物" in result.err
    assert not (workspace.root / "analysis/billing/rules_result.json").exists()


def test_merge_keeps_confirmed_rules_the_new_run_did_not_replace(workspace):
    put_code(workspace)
    put_code(workspace, "other/Rate.java", "class Rate {\n  int rate() { return 5; }\n}\n")
    write(workspace, "first.json", result_of(rule(), rule(name="料率", source="other/Rate.java:2", shard="other")))
    run_cli("rules", "save", "billing", "--file", "first.json", cwd=workspace.root)

    second = result_of(rule(name="パスワード一致（改）", source="src/LogonAction.java:7-11"),
                       stats={"completeShards": ["src"]})
    write(workspace, "second.json", second)
    result = run_cli("rules", "save", "billing", "--file", "second.json", "--merge", cwd=workspace.root)

    saved = json.loads((workspace.root / "analysis/billing/rules_result.json").read_text(encoding="utf-8"))
    assert result.code == 0, result.err
    assert sorted(r["name"] for r in saved["confirmedRules"]) == ["パスワード一致（改）", "料率"]
    assert saved["stats"]["runs"] == 2


def test_merge_adds_only_rules_at_other_lines_for_a_partial_run(workspace):
    put_code(workspace)
    write(workspace, "first.json", result_of(rule()))
    run_cli("rules", "save", "billing", "--file", "first.json", cwd=workspace.root)
    write(workspace, "second.json", result_of(rule(name="重複", source="src/LogonAction.java:9"),
                                              rule(name="新規", source="src/LogonAction.java:11")))

    run_cli("rules", "save", "billing", "--file", "second.json", "--merge", cwd=workspace.root)

    saved = json.loads((workspace.root / "analysis/billing/rules_result.json").read_text(encoding="utf-8"))
    assert [r["name"] for r in saved["confirmedRules"]] == ["パスワード一致", "新規"]


def render(workspace, data):
    put_code(workspace)
    write(workspace, "r.json", data)
    assert run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root).code == 0
    result = run_cli("rules", "render", cwd=workspace.root)
    text = (workspace.root / "analysis/billing/BUSINESS_RULES.md").read_text(encoding="utf-8")
    return result, text


def test_render_writes_numbered_cards_with_fixed_labels(workspace):
    data = result_of(
        rule(name="料率の計算", category="Calculation", priority="P1", source="src/LogonAction.java:7",
             parameters="RATE = 5"),
        rule(confidence="Medium", smeQuestion="空のパスワードは許されますか？", suspectedDefect="null の扱いが不明"),
        dataObjects=[{"name": "User", "source": "src/User.java:1", "fields": [{"name": "username", "type": "String"}],
                      "usedBy": ["パスワード一致"]}],
        rejectedRules=[{"name": "x", "source": "y", "reason": "comment"}])

    result, text = render(workspace, data)

    assert result.code == 0, result.err
    assert "### RULE-001: 料率の計算" in text and "### RULE-002: パスワード一致" in text
    assert "**Category:** Validation" in text and "**Priority:** P0" in text
    assert "**Source:** `src/LogonAction.java:8-10`" in text
    assert "  Given 登録済みの利用者" in text
    assert "**Confidence:** Medium — 空のパスワードは許されますか？" in text
    assert "## Rules requiring SME confirmation" in text and "- **RULE-002** (Medium)" in text
    assert "候補 1 件は除外" in text
    assert "## User" in (workspace.root / "analysis/billing/DATA_OBJECTS.md").read_text(encoding="utf-8")
    assert "レビュー対象 1 件" in result.out


def test_render_masks_credentials_and_cannot_be_broken_by_headings(workspace):
    data = result_of(rule(parameters="db.password=Hunter2024", then="結果\n# 見出しを差し込む\n```"))

    result, text = render(workspace, data)

    assert "Hunter2024" not in text and "password=****" in text
    assert "\n# 見出しを差し込む" not in text and "\\# 見出しを差し込む" in text
    assert "マスクしました" in result.out


def test_next_step_is_review_when_p0_rules_need_a_person(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")
    workspace.file("analysis/billing/topology.json", json.dumps(FIXTURE, ensure_ascii=False))
    render(workspace, result_of(rule(confidence="Low", smeQuestion="?")))

    data = run_cli("status", "--json", cwd=workspace.root).json()

    assert data["next"]["command"] == "/code-modernization:modernize-review billing"
    assert "1 件" in data["next"]["reason"]


def test_next_step_is_the_brief_when_nothing_is_flagged(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")
    workspace.file("analysis/billing/topology.json", json.dumps(FIXTURE, ensure_ascii=False))
    render(workspace, result_of(rule(), rule(name="表示", priority="P2", confidence="Low", source="src/LogonAction.java:11")))

    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-brief billing"
