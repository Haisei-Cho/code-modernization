"""Static checks of the plugin package: manifests, skills, agents and hooks are well formed."""

from __future__ import annotations

import json
import re

import pytest

from conftest import PLUGIN, REPO

NAME = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")
SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"


def frontmatter(text: str) -> dict[str, str]:
    """Parse the simple ``key: value`` frontmatter used by SKILL.md and *.agent.md files."""
    lines = text.splitlines()
    assert lines and lines[0] == "---", "file must start with a --- frontmatter block"
    end = lines.index("---", 1)
    fields = {}
    for line in lines[1:end]:
        if line.strip() and not line.startswith((" ", "-")):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
    return fields


def skill_dirs():
    return sorted(p for p in (PLUGIN / "skills").iterdir() if p.is_dir())


def agent_files():
    folder = PLUGIN / "com.github.copilot" / "agents"
    return sorted(folder.glob("*.agent.md")) if folder.is_dir() else []


def test_plugin_manifest():
    manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))

    assert manifest["$schema"] == SCHEMA
    assert manifest["name"] == "code-modernization"
    assert NAME.match(manifest["name"]) and "--" not in manifest["name"]
    assert not {"agents", "skills", "hooks", "mcpServers"} & manifest.keys(), "Agent Plugins 1.0 uses fixed locations"


def test_marketplace_points_at_the_plugin():
    market = json.loads((REPO / ".github" / "plugin" / "marketplace.json").read_text(encoding="utf-8"))
    manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))

    (entry,) = market["plugins"]
    assert entry["name"] == manifest["name"]
    assert entry["version"] == manifest["version"]
    assert (REPO / entry["source"] / "plugin.json").is_file()


def test_there_is_at_least_one_skill():
    assert skill_dirs()


@pytest.mark.parametrize("skill", skill_dirs(), ids=lambda p: p.name)
def test_skill_frontmatter(skill):
    fields = frontmatter((skill / "SKILL.md").read_text(encoding="utf-8"))

    assert fields.get("name") == skill.name
    assert NAME.match(skill.name)
    assert len(fields.get("description", "")) >= 20


@pytest.mark.parametrize("skill", skill_dirs(), ids=lambda p: p.name)
def test_skill_references_existing_plugin_files(skill):
    text = (skill / "SKILL.md").read_text(encoding="utf-8")

    for ref in re.findall(r"<plugin>/([\w./-]+)", text):
        assert (PLUGIN / ref).exists(), f"{skill.name} references missing <plugin>/{ref}"


@pytest.mark.parametrize("agent", agent_files(), ids=lambda p: p.name)
def test_agent_frontmatter(agent):
    fields = frontmatter(agent.read_text(encoding="utf-8"))

    assert fields.get("name") == agent.name.removesuffix(".agent.md")
    assert fields.get("description")
    assert fields.get("user-invocable") == "false", "specialist agents are called by skills, not by people"


def test_hooks_file_is_well_formed():
    path = PLUGIN / "com.github.copilot" / "hooks" / "hooks.json"
    if not path.exists():
        pytest.skip("no hooks yet")
    hooks = json.loads(path.read_text(encoding="utf-8"))

    assert hooks["version"] == 1
    for event, entries in hooks["hooks"].items():
        for entry in entries:
            assert entry["type"] == "command"
            assert "bash" in entry and "powershell" in entry, f"{event}: every hook needs bash and powershell forms"


def test_runtime_uses_the_standard_library_only():
    allowed_roots = {"modernize"}
    for source in (PLUGIN / "runtime").rglob("*.py"):
        text = source.read_text(encoding="utf-8")
        found = re.findall(r"^\s*(?:import\s+([\w.]+)|from\s+([\w.]+)\s+import)", text, re.M)
        for module in (a or b for a, b in found):
            root = module.split(".")[0]
            assert root in allowed_roots or root in __import__("sys").stdlib_module_names, f"{source.name}: {module}"


@pytest.mark.parametrize("name", ["LICENSE", "NOTICE", "LICENSES/Apache-2.0.txt"])
def test_the_plugin_ships_the_same_license_files_as_the_repository(name):
    """The plugin is distributed on its own (marketplace source ./plugin), so it carries its own copies."""
    assert (PLUGIN / name).read_bytes() == (REPO / name).read_bytes()
