"""Portfolio mode: many systems measured one way, the surveyors' judgment merged in, a static heat-map page."""

from __future__ import annotations

import json
import re

from conftest import run_cli


def systems(workspace):
    workspace.file("estate/billing/src/Rate.java", "/** Computes the monthly rate for an account. */\nclass Rate {\n  int r(int x) { if (x > 1 && x < 9) { return 1; } return 2; }\n}\n")
    workspace.file("estate/billing/README.md", "# billing\n")
    workspace.file("estate/payroll/PAY.cbl", "      * Copyright 1998 ACME. All rights reserved.\n           IF A > 1 MOVE 1 TO B.\n" * 40)
    workspace.file("estate/empty/notes.txt", "nothing here\n")
    workspace.file("estate/.git/config", "x")


def test_every_system_is_measured_the_same_way(workspace):
    systems(workspace)

    result = run_cli("portfolio", "scan", "estate", "--json", cwd=workspace.root)

    rows = {r["system"]: r for r in result.json()}
    assert sorted(rows) == ["billing", "payroll"]
    assert rows["billing"]["docCoverage"] == 100 and rows["billing"]["architectureDocs"] is True
    assert rows["payroll"]["docCoverage"] == 0, "a license header is not documentation"
    assert rows["payroll"]["language"] == "COBOL" and rows["payroll"]["complexityPerKsloc"] > 0
    assert (workspace.root / "analysis/portfolio.html").is_file()


def test_notes_and_the_recommendation_are_merged_into_a_static_page(workspace):
    systems(workspace)
    run_cli("portfolio", "scan", "estate", cwd=workspace.root)
    workspace.file("notes.json", json.dumps([
        {"system": "billing", "dependencyFreshness": "Struts 1.3.10（2013 年に EOL）", "risk": "high", "riskReason": "認証が自前"},
        {"system": "payroll", "dependencyFreshness": "-", "risk": "catastrophic", "riskReason": "<script>alert(1)</script>"},
        {"system": "ghost", "risk": "low"}], ensure_ascii=False))

    result = run_cli("portfolio", "render", "--notes", "notes.json", "--recommendation",
                     "billing から始めます。規模が小さく、業務上の重要度が高いためです。", cwd=workspace.root)

    page = (workspace.root / "analysis/portfolio.html").read_text(encoding="utf-8")
    data = json.loads((workspace.root / "analysis/portfolio.json").read_text(encoding="utf-8"))
    rows = {r["system"]: r for r in data["systems"]}
    assert result.code == 0
    assert rows["billing"]["risk"] == "high" and rows["payroll"]["risk"] == "-"
    assert "ghost" not in rows
    assert "billing から始めます" in page and "Struts 1.3.10" in page
    assert "<script" not in page and "&lt;script&gt;" in page
    assert re.search(r"default-src 'none'; style-src 'sha256-", page)
    assert "期間や費用の見積もりではありません" in page


def test_render_needs_a_scan_first(workspace):
    assert run_cli("portfolio", "render", cwd=workspace.root).code == 1


def test_a_folder_without_code_is_said(workspace):
    workspace.file("estate/docs/readme.txt", "x")

    assert run_cli("portfolio", "scan", "estate", cwd=workspace.root).code == 1
