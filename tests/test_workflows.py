"""The dynamic workflows: their orchestration (node --test with a fake SDK ctx), installing them, and saving results."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import PLUGIN, REPO, run_cli

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_workflow_orchestration_in_node():
    tests = sorted(str(p) for p in (REPO / "tests" / "workflows").glob("*.test.mjs"))
    proc = subprocess.run([NODE, "--test", *tests], capture_output=True, text=True, encoding="utf-8", cwd=REPO)

    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("module", sorted(p.name for p in (PLUGIN / "workflows").glob("*.mjs")))
def test_workflow_modules_parse(module):
    proc = subprocess.run([NODE, "--check", str(PLUGIN / "workflows" / module)], capture_output=True, text=True)

    assert proc.returncode == 0, proc.stderr


def test_install_copies_the_extension_and_reports_its_status(workspace):
    assert run_cli("workflows", "status", cwd=workspace.root).code == 1

    result = run_cli("workflows", "install", cwd=workspace.root)

    folder = workspace.root / ".github/extensions/code-modernization"
    assert result.code == 0 and "--experimental" in result.out
    assert (folder / "extension.mjs").is_file() and (folder / "extract-rules.mjs").is_file()
    assert run_cli("workflows", "status", cwd=workspace.root).code == 0

    (folder / "extract-rules.mjs").write_text("// stale\n", encoding="utf-8")
    status = run_cli("workflows", "status", cwd=workspace.root)
    assert status.code == 1 and "古くなっています" in status.out


@pytest.mark.parametrize("marker", ["dir", "file"], ids=["repository", "worktree"])
def test_inside_a_git_repository_the_extension_goes_to_the_repository_root(tmp_path, marker):
    """Copilot CLI loads project extensions from the repository root, not from a subfolder."""
    repo = tmp_path / "repo"
    workspace = repo / "teams" / "billing"
    workspace.mkdir(parents=True)
    if marker == "dir":
        (repo / ".git").mkdir()
    else:
        (repo / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")

    result = run_cli("workflows", "install", cwd=workspace)

    assert result.code == 0
    assert (repo / ".github/extensions/code-modernization/extension.mjs").is_file()
    assert not (workspace / ".github").exists()
    assert run_cli("workflows", "status", cwd=workspace).code == 0


def test_extension_imports_every_workflow_module():
    text = (PLUGIN / "workflows" / "extension.mjs").read_text(encoding="utf-8")
    modules = sorted(p.name for p in (PLUGIN / "workflows").glob("*.mjs") if p.name != "extension.mjs")

    for module in modules:
        assert f'"./{module}"' in text, f"extension.mjs does not register {module}"


def test_save_can_drop_rules_whose_citation_fails(workspace):
    workspace.file("legacy/billing/A.java", "// comment\nclass A { int x = 1; }\n")
    result = {"confirmedRules": [
        {"name": "ok", "category": "Policy", "priority": "P1", "source": "A.java:2", "given": "g", "when": "w",
         "then": "t", "confidence": "High", "shard": "s"},
        {"name": "comment", "category": "Policy", "priority": "P1", "source": "A.java:1", "given": "g", "when": "w",
         "then": "t", "confidence": "High", "shard": "s"}], "stats": {"workflow": "modernize-extract-rules"}}
    workspace.file("r.json", json.dumps(result))

    refused = run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root)
    dropped = run_cli("rules", "save", "billing", "--file", "r.json", "--drop-unchecked", cwd=workspace.root)

    saved = json.loads((workspace.root / "analysis/billing/rules_result.json").read_text(encoding="utf-8"))
    assert refused.code == 2
    assert dropped.code == 0 and "1 件を、除外したルールに移しました" in dropped.out
    assert [r["name"] for r in saved["confirmedRules"]] == ["ok"]
    assert saved["rejectedRules"] == [{"name": "comment", "source": "A.java:1", "reason": "citation: comment-only"}]
