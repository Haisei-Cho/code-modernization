"""``modernize status``: the stages done and the next command, read from disk only."""

from conftest import run_cli


def test_empty_workspace_points_to_the_front_door(workspace):
    result = run_cli("status", cwd=workspace.root)

    assert result.code == 0
    assert "**次のコマンド:** `/code-modernization:modernize`" in result.out
    assert "まだ何も始まっていません" in result.out


def test_json_output_lists_stages_and_next_command(workspace):
    data = run_cli("status", "--json", cwd=workspace.root).json()

    assert data["system"] is None
    assert data["language"] == "ja"
    assert [s["id"] for s in data["stages"]][:5] == ["intent", "preflight", "assess", "map", "rules"]
    assert not any(s["done"] for s in data["stages"])
    assert data["next"]["command"] == "/code-modernization:modernize"


def test_next_command_follows_the_first_missing_stage(workspace):
    workspace.system("billing", "INTENT.md")

    data = run_cli("status", "--json", cwd=workspace.root).json()

    assert data["system"] == "billing"
    assert [s["done"] for s in data["stages"]][:2] == [True, False]
    assert not any(s["done"] for s in data["stages"][1:])
    assert data["next"]["command"] == "/code-modernization:modernize-preflight billing"


def test_assess_is_next_after_preflight(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md")

    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-assess billing"


def test_map_is_next_once_assessed(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")

    result = run_cli("status", cwd=workspace.root)

    assert "`/code-modernization:modernize-map billing`" in result.out
    assert result.out.count("完了") == 3


def test_system_found_only_under_legacy_dir(workspace):
    workspace.file("legacy/mailreader/build.xml", "<project/>")

    data = run_cli("status", "--json", cwd=workspace.root).json()

    assert data["systems"] == ["mailreader"]
    assert data["next"]["command"] == "/code-modernization:modernize mailreader"


def test_configured_legacy_dir_is_used(workspace):
    workspace.config(legacyDir="src-old")
    workspace.file("src-old/payroll/Main.java", "class Main {}")
    workspace.file("legacy/ignored/x.txt", "")

    assert run_cli("status", "--json", cwd=workspace.root).json()["systems"] == ["payroll"]


def test_several_systems_ask_which_one(workspace):
    workspace.system("billing")
    workspace.system("payroll")

    data = run_cli("status", "--json", cwd=workspace.root).json()

    assert data["system"] is None
    assert data["next"]["command"] == "/code-modernization:modernize-status <name>"
    assert "billing, payroll" in data["next"]["reason"]


def test_configured_system_wins_over_discovery(workspace):
    workspace.config(system="payroll")
    workspace.system("billing")
    workspace.system("payroll", "INTENT.md")

    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-preflight payroll"


def test_explicit_system_argument(workspace):
    workspace.system("billing")
    workspace.system("payroll")

    assert run_cli("status", "payroll", "--json", cwd=workspace.root).json()["system"] == "payroll"


def test_invalid_system_name_is_refused_in_japanese(workspace):
    result = run_cli("status", "../etc", cwd=workspace.root)

    assert result.code == 2
    assert "システム名" in result.err


def test_broken_config_falls_back_to_defaults(workspace):
    workspace.file(".modernize/config.json", "{not json")

    result = run_cli("status", "--json", cwd=workspace.root)

    assert result.code == 0
    assert result.json()["language"] == "ja"


def test_unknown_language_falls_back_to_japanese(workspace):
    workspace.config(language="xx")

    result = run_cli("status", cwd=workspace.root)

    assert "次のコマンド" in result.out


def test_status_never_writes_to_the_workspace(workspace):
    workspace.system("billing", "INTENT.md")
    before = sorted(p.relative_to(workspace.root) for p in workspace.root.rglob("*"))

    run_cli("status", cwd=workspace.root)

    assert sorted(p.relative_to(workspace.root) for p in workspace.root.rglob("*")) == before
