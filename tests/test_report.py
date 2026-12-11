"""``modernize report build``: a self-contained Japanese REPORT.html, rebuilt from disk, safe with hostile input."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re

import pytest

from conftest import run_cli

DATA = re.compile(r'<script type="application/json" id="report-data">(.*?)</script>', re.S)


def build(workspace, *args):
    return run_cli("report", "build", *args, cwd=workspace.root)


def page(workspace, system="billing"):
    return (workspace.root / "analysis" / system / "REPORT.html").read_text(encoding="utf-8")


def data_of(html: str) -> dict:
    return json.loads(DATA.search(html).group(1))


def tab_ids(data):
    return [tab["id"] for tab in data["tabs"]]


def test_report_is_written_into_the_system_folder(workspace):
    workspace.system("billing", "INTENT.md")

    result = build(workspace)

    assert result.code == 0, result.err
    assert "レポートを更新しました" in result.out
    assert (workspace.root / "analysis/billing/REPORT.html").is_file()


def test_report_shows_the_next_command_and_stages_in_japanese(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md")
    build(workspace)

    html = page(workspace)
    data = data_of(html)

    assert '<html lang="ja">' in html
    assert "<title>モダナイゼーション レポート — billing</title>" in html
    assert data["next"]["command"] == "/code-modernization:modernize-assess billing"
    assert "アセスメントがまだです" in data["next"]["reason"]
    assert [(s["label"], s["done"]) for s in data["stages"]][:4] == [
        ("目的の確認", True), ("事前確認（preflight）", True), ("アセスメント", False), ("構造のマップ", False)]
    assert data["labels"]["next"] == "次のコマンド"


def test_only_tabs_with_documents_appear(workspace):
    workspace.system("billing", "INTENT.md")
    assert tab_ids(data_of_built(workspace)) == ["overview"]

    workspace.file("analysis/billing/ASSESSMENT.md", "# 評価\n")
    workspace.file("analysis/billing/SECURITY_FINDINGS.md", "# 指摘\n")
    data = data_of_built(workspace)

    assert tab_ids(data) == ["overview", "assessment", "security"]
    assert data["tabs"][1]["label"] == "アセスメント"
    assert data["tabs"][1]["docs"][0]["text"] == "# 評価\n"


def data_of_built(workspace):
    assert build(workspace).code == 0
    return data_of(page(workspace))


def test_overview_shows_intent_and_preflight(workspace):
    workspace.system("billing")
    workspace.file("analysis/billing/INTENT.md", "目的: Spring Boot へ移行")
    workspace.file("analysis/billing/PREFLIGHT.md", "ビルド: Docker")

    overview = data_of_built(workspace)["tabs"][0]

    assert [d["name"] for d in overview["docs"]] == ["INTENT.md", "PREFLIGHT.md"]


def test_found_files_are_listed_with_size(workspace):
    workspace.system("billing")
    workspace.file("analysis/billing/ASSESSMENT.md", "x" * 10)

    found = data_of_built(workspace)["found"]

    assert [(f["name"], f["size"]) for f in found] == [("ASSESSMENT.md", 10)]


def test_hostile_text_cannot_break_out_of_the_data_block(workspace):
    hostile = '</script><script>alert(1)</script> & @@SCRIPT@@ @@DATA@@  '
    workspace.system("billing")
    workspace.file("analysis/billing/ASSESSMENT.md", hostile)

    html = page_after_build(workspace)

    assert "<script>alert(1)" not in html
    assert html.count("<script") == 2  # the data block and the page's own script
    assert data_of(html)["tabs"][1]["docs"][0]["text"] == hostile


def page_after_build(workspace):
    assert build(workspace).code == 0
    return page(workspace)


def test_csp_pins_the_inline_script_and_style_by_hash(workspace):
    workspace.system("billing", "INTENT.md")
    html = page_after_build(workspace)

    csp = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html).group(1)
    script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    style = re.search(r"<style>(.*?)</style>", html, re.S).group(1)

    def sha(text):
        return "sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()

    assert "default-src 'none'" in csp
    assert f"script-src '{sha(script)}'" in csp
    assert f"style-src '{sha(style)}'" in csp
    assert "http" not in csp


def test_secret_and_local_files_are_never_read(workspace):
    workspace.system("billing")
    workspace.file("analysis/billing/SECRETS.local.md", "password=hunter2")
    workspace.file("analysis/billing/ASSESSMENT.local.md", "password=hunter2")

    html = page_after_build(workspace)

    assert "hunter2" not in html


def test_files_reached_through_a_link_are_not_read(workspace, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("password=hunter2", encoding="utf-8")
    workspace.system("billing")
    try:
        os.symlink(outside, workspace.root / "analysis/billing/ASSESSMENT.md")
    except OSError:
        pytest.skip("this machine cannot create symlinks")

    data = data_of(page_after_build(workspace))

    assert "hunter2" not in json.dumps(data, ensure_ascii=False)
    assert any("ASSESSMENT.md" in note for note in data["notes"])


def test_large_files_are_cut_with_a_note(workspace):
    workspace.system("billing")
    workspace.file("analysis/billing/ASSESSMENT.md", "あ" * (2 << 20))  # 6 MB in UTF-8

    data = data_of(page_after_build(workspace))

    assert len(data["tabs"][1]["docs"][0]["text"].encode()) <= 3 << 20
    assert any("大きすぎる" in note for note in data["notes"])


def test_no_temporary_files_are_left_behind(workspace):
    workspace.system("billing", "INTENT.md")
    build(workspace)

    assert sorted(p.name for p in (workspace.root / "analysis/billing").iterdir()) == ["INTENT.md", "REPORT.html"]


def test_out_option_writes_elsewhere(workspace, tmp_path):
    workspace.system("billing", "INTENT.md")
    target = tmp_path / "share" / "report.html"

    assert build(workspace, "--out", str(target)).code == 0
    assert target.is_file()
    assert not (workspace.root / "analysis/billing/REPORT.html").exists()


def test_nothing_to_report_without_a_system(workspace):
    result = build(workspace)

    assert result.code == 1
    assert "システムが見つかりません" in result.err


def test_nothing_to_report_without_an_analysis_folder(workspace):
    workspace.file("legacy/billing/Main.java", "class Main {}")

    result = build(workspace)

    assert result.code == 1
    assert "analysis/billing/" in result.err


def test_invalid_system_name_is_refused(workspace):
    assert build(workspace, "../x").code == 2
