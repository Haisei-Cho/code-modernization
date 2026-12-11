"""What /modernize-assess relies on: measured metrics, the secrets guard, and the ASSESSMENT.md gate."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from conftest import run_cli

JAVA = """package demo;

public class Orders {
    public int total(int[] items) {
        int sum = 0;
        for (int i : items) {
            if (i > 0 && i < 100) {
                sum += i;
            }
        }
        return sum;
    }
}
"""

GOOD = """# ASSESSMENT — billing

## Executive Summary
請求システムです。

## System Inventory
表。

## Architecture at a Glance
ドメイン表。

## Production Runtime Profile
テレメトリなし。

## Technical Debt
- `Orders.java:7` マジックナンバー

## Security Findings
| SEC-001 | CWE-798 | High | `Config.java:3` password=**** |

## Documentation Gaps
1. 締め処理

## Relative Scale
相対規模指数 0.1。期間や費用の見積もりではありません。

## Recommended Modernization Pattern
- **Pattern:** Refactor
- **Route:** transform

Spring Boot へ段階的に書き換えます。
"""


def legacy(workspace, files, system="billing"):
    for name, text in files.items():
        workspace.file(f"legacy/{system}/{name}", text)


# ---------------------------------------------------------------- metrics

def test_metrics_counts_sloc_and_decisions_and_records_them(workspace):
    legacy(workspace, {"src/Orders.java": JAVA, "web/index.jsp": "<c:if test='x'>\n\n</c:if>\n",
                       "target/Gen.java": "if if if"})

    result = run_cli("metrics", cwd=workspace.root)
    saved = json.loads((workspace.root / "analysis/billing/metrics.json").read_text(encoding="utf-8"))

    assert result.code == 0, result.err
    assert saved["files"] == 2
    assert saved["sloc"] == 14
    java = next(l for l in saved["languages"] if l["language"] == "Java")
    assert java["complexity"] == 3  # for, if, &&
    assert saved["top_files"][0]["path"] == "src/Orders.java"
    assert "期間や費用の見積もりではありません" in result.out
    assert "| Java | 1 | 12 | 3 |" in result.out


def test_metrics_index_follows_the_formula(workspace):
    legacy(workspace, {"A.java": "x;\n" * 2000})

    data = run_cli("metrics", "--json", cwd=workspace.root).json()

    assert data["ksloc"] == 2.0
    assert data["index"] == round(2.94 * 2.0 ** 1.10, 1)


def test_metrics_needs_the_code(workspace):
    workspace.system("billing", "INTENT.md")

    assert run_cli("metrics", cwd=workspace.root).code == 1


# ---------------------------------------------------------------- secrets guard

def test_guard_without_git_writes_outside_the_workspace(workspace):
    workspace.system("billing")

    result = run_cli("secrets", "guard", cwd=workspace.root)

    ignore = (workspace.root / "analysis/.gitignore").read_text(encoding="utf-8")
    assert "SECRETS.local.md" in ignore and "*.local.patch" in ignore
    assert ".modernize" in result.out and str(workspace.root) not in result.out.split("書き込み先: ")[1]


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_guard_in_a_git_repo_keeps_the_inventory_beside_the_analysis(workspace):
    workspace.system("billing")
    subprocess.run(["git", "init", "-q"], cwd=workspace.root, check=True)

    result = run_cli("secrets", "guard", cwd=workspace.root)

    assert "git で確認しました" in result.out
    assert str(workspace.root / "analysis" / "billing" / "SECRETS.local.md") in result.out


def test_guard_is_idempotent(workspace):
    workspace.system("billing")
    workspace.file("analysis/.gitignore", "keep-me\n")

    run_cli("secrets", "guard", cwd=workspace.root)
    run_cli("secrets", "guard", cwd=workspace.root)

    assert (workspace.root / "analysis/.gitignore").read_text(encoding="utf-8").splitlines() == [
        "keep-me", "SECRETS.local.md", "*.local.patch"]


def test_guard_refuses_the_workspace_under_another_vcs(workspace):
    workspace.system("billing")
    (workspace.root / ".svn").mkdir()

    result = run_cli("secrets", "guard", cwd=workspace.root)

    assert "git 以外のバージョン管理" in result.out


# ---------------------------------------------------------------- assess check

def check(workspace, text):
    workspace.file("analysis/billing/ASSESSMENT.md", text)
    return run_cli("assess", "check", cwd=workspace.root)


def test_a_well_formed_assessment_passes(workspace):
    result = check(workspace, GOOD)

    assert result.code == 0, result.err
    assert "Refactor" in result.out and "transform" in result.out


def test_missing_sections_are_named(workspace):
    result = check(workspace, GOOD.replace("## Documentation Gaps", "## Docs"))

    assert result.code == 2
    assert "Documentation Gaps" in result.err


@pytest.mark.parametrize("line", [
    "- **Pattern:** Modernize",
    "",
])
def test_pattern_line_is_required(workspace, line):
    result = check(workspace, GOOD.replace("- **Pattern:** Refactor", line))

    assert result.code == 2 and "Pattern" in result.err


def test_route_none_is_allowed_for_replace(workspace):
    text = GOOD.replace("- **Pattern:** Refactor", "- **Pattern:** Replace").replace("- **Route:** transform", "- **Route:** none")

    assert check(workspace, text).code == 0


@pytest.mark.parametrize("leak, kind", [
    ("db.password=Hunter2024", "password"),
    ("jdbc:postgresql://app:Sup3rSecret@db-prod/app", "url-credentials"),
    ("aws key AKIAABCDEFGHIJKLMNOP", "aws-key"),
    ("-----BEGIN RSA PRIVATE KEY-----", "private-key"),
])
def test_credential_values_are_caught(workspace, leak, kind):
    result = check(workspace, GOOD + "\n" + leak + "\n")

    assert result.code == 2
    assert f"（{kind}）" in result.err


@pytest.mark.parametrize("masked", ["password=****", "postgres://app_user:****@db-prod", "トークンの扱い"])
def test_masked_previews_are_fine(workspace, masked):
    assert check(workspace, GOOD + "\n" + masked + "\n").code == 0


def test_person_month_estimates_are_refused(workspace):
    result = check(workspace, GOOD.replace("期間や費用の見積もりではありません。", "約 12 人月。"))

    assert result.code == 2 and "人月" in result.err


def test_check_without_assessment(workspace):
    workspace.system("billing", "INTENT.md")

    assert run_cli("assess", "check", cwd=workspace.root).code == 1


def test_status_moves_on_to_map(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md")
    check(workspace, GOOD)

    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-map billing"
