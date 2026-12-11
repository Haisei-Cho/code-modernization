"""What /modernize relies on: host-aware commands, the config file, the recorded intent, the road and scan."""

from __future__ import annotations

import json
import os
import re

import pytest

from conftest import run_cli

DATA = re.compile(r'<script type="application/json" id="report-data">(.*?)</script>', re.S)

TRANSFORM = {
    "goal": "transform",
    "from": "Struts 1.3 / Java 8 (JSP)",
    "to": "Spring Boot (Thymeleaf)",
    "mustStayTrue": ["keep-running"],
    "answers": [{"question": "このコードをどうしたいですか？", "answer": "Spring Boot に書き換えたい"}],
    "source": "C:/work/mailreader",
}


def write_intent(workspace, answers, *extra, system="billing"):
    draft = workspace.file(".modernize/intent-draft.json", json.dumps(answers, ensure_ascii=False))
    return run_cli("intent", "write", system, "--file", str(draft), *extra, cwd=workspace.root)


def status(workspace, *args):
    return run_cli(*args, "status", "--json", cwd=workspace.root).json()


# ---------------------------------------------------------------- host

def test_copilot_cli_commands_carry_the_plugin_name(workspace):
    assert status(workspace)["next"]["command"] == "/code-modernization:modernize"


def test_commands_are_written_for_vscode_with_the_plugin_name(workspace):
    data = status(workspace, "--host", "vscode")

    assert data["host"] == "vscode"
    assert data["next"]["command"] == "/code-modernization:modernize"


def test_host_can_come_from_the_environment(workspace, monkeypatch):
    monkeypatch.setenv("MODERNIZE_HOST", "vscode")

    assert status(workspace)["next"]["command"] == "/code-modernization:modernize"


def test_reasons_never_hardcode_a_command(workspace):
    workspace.system("billing")

    reason = status(workspace, "--host", "vscode")["next"]["reason"]

    assert "/modernize" not in reason and ":modernize" not in reason


# ---------------------------------------------------------------- config

def test_config_init_writes_every_setting(workspace):
    result = run_cli("config", "init", "--system", "billing", cwd=workspace.root)

    assert result.code == 0 and "作成しました" in result.out
    assert json.loads((workspace.root / ".modernize/config.json").read_text(encoding="utf-8")) == {
        "system": "billing", "track": "auto", "panel": "auto", "xray": True, "legacyDir": "legacy", "language": "ja", "build": {}}


def test_config_init_never_overwrites_a_choice(workspace):
    workspace.config(system="payroll", panel="off", custom="kept")

    result = run_cli("config", "init", "--system", "billing", cwd=workspace.root)
    saved = json.loads((workspace.root / ".modernize/config.json").read_text(encoding="utf-8"))

    assert "すでにあります" in result.out
    assert saved["system"] == "payroll" and saved["panel"] == "off" and saved["custom"] == "kept"
    assert saved["track"] == "auto"


def test_config_set_validates_values_in_japanese(workspace):
    assert run_cli("config", "set", "panel", "command", cwd=workspace.root).code == 0
    assert run_cli("config", "set", "xray", "false", cwd=workspace.root).code == 0
    refused = run_cli("config", "set", "track", "sideways", cwd=workspace.root)

    effective = run_cli("config", "get", cwd=workspace.root).json()
    assert effective["panel"] == "command" and effective["xray"] is False
    assert refused.code == 2 and "使える値" in refused.err


def test_config_set_refuses_a_bad_system_name(workspace):
    assert run_cli("config", "set", "system", "../x", cwd=workspace.root).code == 2


# ---------------------------------------------------------------- intent

def test_intent_is_recorded_as_json_and_japanese_markdown(workspace):
    result = write_intent(workspace, TRANSFORM)

    folder = workspace.root / "analysis/billing"
    saved = json.loads((folder / "intent.json").read_text(encoding="utf-8"))
    markdown = (folder / "INTENT.md").read_text(encoding="utf-8")
    assert result.code == 0, result.err
    assert saved["goal"] == "transform" and saved["date"]
    assert "- **Goal:** `transform` — 別の技術へ、少しずつ書き換える（transform）" in markdown
    assert "## Must stay true" in markdown and "移行中も旧システムを動かし続ける" in markdown
    assert "Spring Boot に書き換えたい" in markdown


def test_intent_is_recorded_only_once(workspace):
    write_intent(workspace, TRANSFORM)

    again = write_intent(workspace, {**TRANSFORM, "goal": "uplift"})
    replaced = write_intent(workspace, {**TRANSFORM, "goal": "uplift"}, "--replace")

    assert again.code == 2 and "すでに記録されています" in again.err
    assert replaced.code == 0
    assert status(workspace)["goal"] == "uplift"


@pytest.mark.parametrize("answers, message", [
    ({"goal": "rewrite"}, "goal の値が正しくありません"),
    ({"goal": "transform", "mustStayTrue": ["be-fast"]}, "mustStayTrue に使えない値"),
    ({"goal": "transform", "answers": "yes"}, "answers の形式"),
    (["transform"], "JSON オブジェクト"),
])
def test_bad_answers_are_refused_in_japanese(workspace, answers, message):
    result = write_intent(workspace, answers)

    assert result.code == 2
    assert message in result.err
    assert not (workspace.root / "analysis/billing/intent.json").exists()


def test_a_draft_saved_with_a_bom_is_accepted(workspace):
    draft = workspace.root / "draft.json"
    draft.write_bytes(b"\xef\xbb\xbf" + json.dumps(TRANSFORM).encode())

    assert run_cli("intent", "write", "billing", "--file", str(draft), cwd=workspace.root).code == 0


def test_status_shows_the_goal_and_the_next_command_carries_the_answers(workspace):
    write_intent(workspace, TRANSFORM)

    data = status(workspace)
    text = run_cli("status", cwd=workspace.root).out

    assert data["goal"] == "transform"
    assert data["next"]["command"] == '/code-modernization:modernize-preflight billing "Spring Boot (Thymeleaf)" --source "C:/work/mailreader"'
    assert "目的: 別の技術へ、少しずつ書き換える（transform）" in text


def test_source_is_not_repeated_once_the_code_is_in_place(workspace):
    write_intent(workspace, TRANSFORM)
    workspace.file("legacy/billing/Main.java", "class Main {}")

    assert status(workspace)["next"]["command"] == '/code-modernization:modernize-preflight billing "Spring Boot (Thymeleaf)"'


def test_unsure_goes_back_to_the_front_door_after_the_assessment(workspace):
    write_intent(workspace, {"goal": "unsure"})
    workspace.system("billing", "PREFLIGHT.md", "ASSESSMENT.md")

    assert status(workspace, "--host", "vscode")["next"]["command"] == "/code-modernization:modernize billing"


def test_report_shows_the_goal(workspace):
    write_intent(workspace, TRANSFORM)

    assert run_cli("report", "build", cwd=workspace.root).code == 0
    html = (workspace.root / "analysis/billing/REPORT.html").read_text(encoding="utf-8")
    assert json.loads(DATA.search(html).group(1))["goal"] == "別の技術へ、少しずつ書き換える（transform）"


# ---------------------------------------------------------------- road

def road(workspace, *args):
    return run_cli(*args, "road", cwd=workspace.root)


def commands_in(output: str) -> list[str]:
    return re.findall(r"^\d+\. `([^`]+)`", output, re.M)


def test_transform_road_goes_through_build_verify_and_harden(workspace):
    write_intent(workspace, TRANSFORM)

    result = road(workspace)

    assert result.code == 0
    assert [c.split()[0] for c in commands_in(result.out)] == [
        "/code-modernization:modernize-preflight", "/code-modernization:modernize-assess", "/code-modernization:modernize-map", "/code-modernization:modernize-extract-rules", "/code-modernization:modernize-review",
        "/code-modernization:modernize-brief", "/code-modernization:modernize-transform", "/code-modernization:modernize-verify", "/code-modernization:modernize-harden"]
    assert "人が判断するところ" in result.out
    assert "**次のコマンド:** `/code-modernization:modernize-preflight billing" in result.out


def test_understand_road_stops_after_the_brief(workspace):
    write_intent(workspace, {"goal": "understand"})

    result = road(workspace)

    assert commands_in(result.out)[-1] == "/code-modernization:modernize-brief billing"
    assert "コードは書き換えません" in result.out


def test_unsure_road_is_preflight_and_assess_only(workspace):
    write_intent(workspace, {"goal": "unsure"})

    assert commands_in(road(workspace).out) == ["/code-modernization:modernize-preflight billing", "/code-modernization:modernize-assess billing"]


def test_security_first_puts_harden_right_after_assess(workspace):
    write_intent(workspace, {**TRANSFORM, "mustStayTrue": ["security-first"]})

    steps = [c.split()[0] for c in commands_in(road(workspace).out)]

    assert steps.index("/code-modernization:modernize-harden") == steps.index("/code-modernization:modernize-assess") + 1
    assert steps.count("/code-modernization:modernize-harden") == 1


def test_road_is_written_for_vscode(workspace):
    write_intent(workspace, {"goal": "uplift"})

    assert commands_in(road(workspace, "--host", "vscode").out)[0] == "/code-modernization:modernize-preflight billing"


def test_road_without_intent_points_to_the_front_door(workspace):
    result = road(workspace, "--host", "vscode")

    assert result.code == 1
    assert "`/code-modernization:modernize`" in result.err


# ---------------------------------------------------------------- scan

def test_scan_counts_languages_and_skips_build_output(workspace):
    workspace.file("legacy/billing/src/A.java", "class A {\n}\n")
    workspace.file("legacy/billing/src/B.java", "class B {\n}\n")
    workspace.file("legacy/billing/web/index.jsp", "<html>\n")
    workspace.file("legacy/billing/target/Gen.java", "class Gen {\n}\n")
    workspace.file("legacy/billing/README", "no extension\n")

    data = run_cli("scan", "legacy/billing", "--json", cwd=workspace.root).json()
    text = run_cli("scan", "legacy/billing", cwd=workspace.root).out

    assert data["files"] == 3 and data["lines"] == 5
    assert data["languages"][0] == {"language": "Java", "files": 2, "lines": 4}
    assert "3 ファイル、5 行" in text and "Java（2 ファイル、4 行）" in text


def test_scan_does_not_follow_links(workspace, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "X.java").write_text("class X {}\n", encoding="utf-8")
    workspace.file("legacy/billing/A.java", "class A {}\n")
    try:
        os.symlink(outside, workspace.root / "legacy/billing/linked", target_is_directory=True)
    except OSError:
        pytest.skip("this machine cannot create symlinks")

    assert run_cli("scan", "legacy/billing", "--json", cwd=workspace.root).json()["files"] == 1


def test_scan_of_a_missing_folder(workspace):
    assert run_cli("scan", "nowhere", cwd=workspace.root).code == 2
