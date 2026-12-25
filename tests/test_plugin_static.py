"""The plugin's own rules: the core names no technology, every skill is well formed, packs keep to the contract."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
SKILLS = sorted(p for p in (PLUGIN / "skills").iterdir() if p.is_dir())
CORE = [p for p in SKILLS if not p.name.startswith("pack-") and p.name != "create-pack"]
TECH = re.compile(r"struts|actionform|jsessionid|\.do\b|spring|django|cobol", re.I)
# The runtime may list many languages' file extensions and build files side by side; the prose of the core skills and
# agents may not lean on one build tool or language in its examples either.
TECH_IN_PROSE = re.compile(TECH.pattern + r"|\bmvn\b|maven|gradle|surefire|\.java\b", re.I)


def frontmatter(path: Path) -> dict[str, str]:
    m = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
    assert m, f"{path}: frontmatter がありません"
    return dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_every_skill_has_a_name_matching_its_folder_and_a_description_that_says_when(skill: Path):
    fm = frontmatter(skill / "SKILL.md")
    assert fm["name"] == skill.name
    assert len(fm["description"]) > 60  # the description is the trigger: it must say when to use the skill
    assert len((skill / "SKILL.md").read_text(encoding="utf-8").splitlines()) < 200


def test_the_core_runtime_skills_and_agents_name_no_technology():
    files = [*(PLUGIN / "runtime").rglob("*.py"), *(s / "SKILL.md" for s in CORE), *(f for s in CORE for f in (s / "references").glob("*.md")),
             *(PLUGIN / "com.github.copilot" / "agents").glob("*.md")]
    offenders = {f.relative_to(PLUGIN).as_posix(): (TECH_IN_PROSE if f.suffix == ".md" else TECH).findall(f.read_text(encoding="utf-8"))
                 for f in files}
    assert {k: v for k, v in offenders.items() if v} == {}


def test_every_skill_that_calls_the_runtime_points_at_the_same_invocation_guide():
    for skill in CORE:
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        if re.search(r"`cm ", text):
            assert "references/cm.md" in text, skill.name


def test_every_cm_command_a_skill_mentions_exists():
    from cm.cli import parser
    known = set(parser()._subparsers._group_actions[0].choices)  # noqa: SLF001
    mentioned = set()
    for skill in SKILLS:
        mentioned |= set(re.findall(r"`cm ([a-z0-9]+)", (skill / "SKILL.md").read_text(encoding="utf-8")))
        for ref in (skill / "references").glob("*.md") if (skill / "references").is_dir() else []:
            mentioned |= set(re.findall(r"`cm ([a-z0-9]+)", ref.read_text(encoding="utf-8")))
    assert mentioned <= known, mentioned - known


def test_the_agents_have_the_fields_copilot_needs():
    for agent in (PLUGIN / "com.github.copilot" / "agents").glob("*.agent.md"):
        fm = frontmatter(agent)
        assert {"name", "description", "tools"} <= set(fm), agent.name
        assert fm["name"] == agent.name.removesuffix(".agent.md")
        # the Home's AGENTS.md (rules, constraints) only where code is written: the readers run many at a time
        assert fm["include-custom-instructions"] == ("true" if "edit" in fm["tools"] else "false"), agent.name
