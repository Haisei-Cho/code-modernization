"""What /modernize-preflight relies on: linking the code, finding where builds run, the smoke build, PREFLIGHT.md."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from conftest import run_cli

POM_JAVA4 = "<project><build><plugins><plugin><configuration><source>1.4</source><target>1.4</target>" \
            "</configuration></plugin></plugins></build></project>"


def legacy(workspace, files: dict[str, str], system="billing"):
    for name, text in files.items():
        workspace.file(f"legacy/{system}/{name}", text)
    return workspace.root / "legacy" / system


def snapshot(tree: Path) -> list[str]:
    return sorted(p.relative_to(tree).as_posix() for p in tree.rglob("*"))


# ---------------------------------------------------------------- source link

def test_link_points_legacy_at_the_code_without_copying(workspace, tmp_path):
    code = tmp_path / "repo"
    (code / "src").mkdir(parents=True)
    (code / "src" / "A.java").write_text("class A {}", encoding="utf-8")

    result = run_cli("source", "link", "billing", "--source", str(code), cwd=workspace.root)

    link = workspace.root / "legacy" / "billing"
    assert result.code == 0, result.err
    assert "リンクを作成しました" in result.out
    assert Path(os.path.realpath(link)) == code.resolve()
    assert (link / "src" / "A.java").is_file()
    assert "を指しています" in run_cli("source", "show", "billing", cwd=workspace.root).out


def test_link_is_idempotent_and_never_replaces(workspace, tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    run_cli("source", "link", "billing", "--source", str(first), cwd=workspace.root)

    again = run_cli("source", "link", "billing", "--source", str(first), cwd=workspace.root)
    other = run_cli("source", "link", "billing", "--source", str(second), cwd=workspace.root)

    assert again.code == 0
    assert other.code == 2 and "何も変更していません" in other.err
    assert Path(os.path.realpath(workspace.root / "legacy/billing")) == first.resolve()


def test_link_refuses_a_plain_folder_already_there(workspace, tmp_path):
    legacy(workspace, {"A.java": "class A {}"})
    (tmp_path / "code").mkdir()

    result = run_cli("source", "link", "billing", "--source", str(tmp_path / "code"), cwd=workspace.root)

    assert result.code == 2
    assert snapshot(workspace.root / "legacy/billing") == ["A.java"]


@pytest.mark.parametrize("target", [str(Path.home()), os.path.abspath(os.sep), "does-not-exist"])
def test_link_refuses_home_root_and_missing_folders(workspace, target):
    result = run_cli("source", "link", "billing", "--source", target, cwd=workspace.root)

    assert result.code == 2
    assert not (workspace.root / "legacy/billing").exists()


# ---------------------------------------------------------------- buildenv detect

def test_docker_is_preferred_when_it_is_running(workspace, tools):
    legacy(workspace, {"pom.xml": POM_JAVA4, "src/A.java": "class A {}"})
    tools.add("docker", stdout="29.0.0")

    result = run_cli("buildenv", "detect", cwd=workspace.root, path=[tools.folder])

    config = json.loads((workspace.root / ".modernize/config.json").read_text(encoding="utf-8"))
    assert result.code == 0, result.err
    assert "Docker（maven:3.9.9-eclipse-temurin-8）でビルドします" in result.out
    assert config["build"]["mode"] == "docker" and config["build"]["jdk"] == 8


def test_local_toolchain_is_used_without_docker(workspace, tools):
    legacy(workspace, {"pom.xml": "<project><properties><maven.compiler.release>17</maven.compiler.release></properties></project>"})
    tools.add("mvn")
    tools.add("java", stderr='openjdk version "17.0.12" 2024-07-16')

    data = run_cli("buildenv", "detect", "--json", cwd=workspace.root, path=[tools.folder]).json()

    assert data["mode"] == "local"
    assert data["jdk"] == 17
    assert data["local"]["javaMajor"] == 17


def test_stopped_docker_and_no_toolchain_lists_what_to_install(workspace, tools):
    legacy(workspace, {"pom.xml": POM_JAVA4})
    tools.add("docker", code=1)

    result = run_cli("buildenv", "detect", cwd=workspace.root, path=[tools.folder])

    assert result.code == 1
    assert "起動していません" in result.out
    assert "Docker Desktop などを起動する" in result.out
    assert "JDK 8 をインストールする" in result.out and "https://adoptium.net/" in result.out
    assert "maven をインストールする" in result.out
    assert not any("install" in call for call in tools.calls()), "nothing may be installed"


def test_unknown_build_says_so(workspace, tools):
    legacy(workspace, {"PROG.cbl": "       IDENTIFICATION DIVISION."})

    result = run_cli("buildenv", "detect", cwd=workspace.root, path=[tools.folder])

    assert result.code == 1
    assert "ビルドファイル" in result.out


def test_maven_wrapper_in_the_tree_counts_as_the_local_tool(workspace, tools):
    legacy(workspace, {"pom.xml": "<project/>", "mvnw": "#!/bin/sh\n", "mvnw.cmd": "@echo off\r\n"})
    tools.add("java", stderr='java version "1.8.0_402"')

    data = run_cli("buildenv", "detect", "--json", cwd=workspace.root, path=[tools.folder]).json()

    assert data["mode"] == "local" and data["local"]["wrapper"] is True and data["local"]["javaMajor"] == 8


def test_detect_without_code(workspace):
    workspace.system("billing", "INTENT.md")

    result = run_cli("buildenv", "detect", cwd=workspace.root)

    assert result.code == 1 and "コードが見つかりません" in result.err


# ---------------------------------------------------------------- buildenv smoke

def test_smoke_builds_a_copy_and_leaves_legacy_untouched(workspace, tools):
    tree = legacy(workspace, {"pom.xml": "<project/>", "src/A.java": "class A {}"})
    tools.add("mvn", stdout="BUILD SUCCESS", touch="built.txt")
    tools.add("java", stderr='openjdk version "1.8.0_402"')
    before = snapshot(tree)

    result = run_cli("buildenv", "smoke", cwd=workspace.root, path=[tools.folder])

    check = json.loads((workspace.root / "analysis/billing/BUILD_CHECK.json").read_text(encoding="utf-8"))
    assert result.code == 0, result.out + result.err
    assert "ビルドとテストに成功しました" in result.out
    assert snapshot(tree) == before
    assert check["smoke"]["ok"] is True and check["smoke"]["mode"] == "local"
    assert "BUILD SUCCESS" in (workspace.root / "analysis/billing/BUILD_CHECK.log").read_text(encoding="utf-8")
    assert any(call.startswith("mvn -B -ntp package") for call in tools.calls())


def test_failed_smoke_shows_the_log_tail(workspace, tools):
    legacy(workspace, {"pom.xml": "<project/>"})
    tools.add("mvn", stdout="[ERROR] package javax.servlet does not exist", code=1)
    tools.add("java", stderr='openjdk version "1.8.0_402"')

    result = run_cli("buildenv", "smoke", cwd=workspace.root, path=[tools.folder])

    assert result.code == 1
    assert "ビルドに失敗しました（終了コード 1）" in result.out
    assert "javax.servlet does not exist" in result.out


def test_smoke_in_docker_mounts_the_code_read_only(workspace, tools):
    legacy(workspace, {"pom.xml": POM_JAVA4})
    tools.add("docker", stdout="29.0.0")

    result = run_cli("buildenv", "smoke", cwd=workspace.root, path=[tools.folder])

    run = next(call for call in tools.calls() if call.startswith("docker run"))
    assert result.code == 0, result.out + result.err
    assert ":/legacy:ro" in run
    assert "maven:3.9.9-eclipse-temurin-8" in run
    assert "code-modernization-cache-maven:/root/.m2" in run


def test_smoke_without_an_environment_is_recorded(workspace, tools):
    legacy(workspace, {"pom.xml": "<project/>"})

    result = run_cli("buildenv", "smoke", cwd=workspace.root, path=[tools.folder])

    check = json.loads((workspace.root / "analysis/billing/BUILD_CHECK.json").read_text(encoding="utf-8"))
    assert result.code == 1
    assert check["smoke"]["ok"] is False and check["smoke"]["reason"] == "buildenv.smoke.no_mode"


# ---------------------------------------------------------------- preflight write

FINDINGS = {
    "answers": {"scope": "システム全体です", "build": "Docker でビルドできる。CI は 10 分"},
    "scopeBoundary": {"standalone": True},
    "checks": [{"id": "stack", "status": "ok", "found": "Java 8 / Struts 1.3 / Maven", "fix": ""},
               {"id": "tooling", "status": "warn", "found": "scc なし", "fix": "winget install … | 任意"}],
    "verdicts": {"assess": "ready", "transform": "gaps"},
    "mostImportantFix": "移行先（JDK 21）のビルドを確認する",
}


def write_findings(workspace, findings, system="billing"):
    draft = workspace.file(".modernize/preflight-draft.json", json.dumps(findings, ensure_ascii=False))
    return run_cli("preflight", "write", system, "--file", str(draft), cwd=workspace.root)


def preflight_md(workspace):
    return (workspace.root / "analysis/billing/PREFLIGHT.md").read_text(encoding="utf-8")


def test_preflight_lists_all_five_questions_with_open_items(workspace):
    result = write_findings(workspace, FINDINGS)
    text = preflight_md(workspace)

    assert result.code == 0, result.err
    assert text.index("## Answers") < text.index("## Scope boundary") < text.index("## Checks")
    for number in range(1, 6):
        assert f"### {number}. " in text
    assert "システム全体です" in text
    assert text.count("**未決事項:**") == 3


def test_preflight_tables_escape_and_mark_missing_checks(workspace):
    write_findings(workspace, FINDINGS)
    text = preflight_md(workspace)

    assert "| 1. 技術スタック | ✅ | Java 8 / Struts 1.3 / Maven |  |" in text
    assert "winget install … \\| 任意" in text
    assert "| 7. ソースの保護 | ⚠️ | 未確認 | |" in text
    assert "| `assess` | ✅ 準備完了 |" in text and "| `transform` | ⚠️ 不足あり（進められる） |" in text
    assert "| `harden` | 未判定 |" in text
    assert "## Most important fix" in text


def test_preflight_takes_the_build_check_from_disk(workspace, tools):
    legacy(workspace, {"pom.xml": "<project/>"})
    tools.add("mvn", stdout="[ERROR] compile failed", code=1)
    tools.add("java", stderr='openjdk version "1.8.0_402"')
    run_cli("buildenv", "smoke", cwd=workspace.root, path=[tools.folder])

    write_findings(workspace, FINDINGS)
    text = preflight_md(workspace)

    assert "## Build check" in text
    assert "- **Mode:** `local`" in text
    assert "失敗（終了コード 1）" in text and "compile failed" in text


def test_preflight_without_build_check_says_so(workspace):
    write_findings(workspace, FINDINGS)

    assert "ビルドの確認はまだ行っていません" in preflight_md(workspace)


def test_inbound_consumers_are_called_out(workspace):
    write_findings(workspace, {**FINDINGS, "scopeBoundary": {"outbound": ["../shared-lib"], "inbound": ["billing-batch"]}})
    text = preflight_md(workspace)

    assert "- **Inbound:** billing-batch" in text
    assert "外から依存されている部分があります" in text


@pytest.mark.parametrize("findings, message", [
    ({"checks": [{"id": "magic", "status": "ok"}]}, "checks の各項目"),
    ({"verdicts": {"assess": "maybe"}}, "verdicts のキー"),
    ({"answers": {"scope": 3}}, "answers.scope の形式"),
])
def test_bad_findings_are_refused(workspace, findings, message):
    result = write_findings(workspace, findings)

    assert result.code == 2 and message in result.err
    assert not (workspace.root / "analysis/billing/PREFLIGHT.md").exists()


def test_status_moves_on_to_assess_after_preflight(workspace):
    workspace.system("billing", "INTENT.md")
    write_findings(workspace, FINDINGS)

    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-assess billing"
