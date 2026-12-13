"""The trigger eval set stays complete: every skill has examples that should and should not load it."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = {p.name for p in (ROOT / "plugin" / "skills").iterdir() if (p / "SKILL.md").is_file()}
EVALS = json.loads((ROOT / "evals" / "triggers.json").read_text(encoding="utf-8"))


def test_every_skill_has_trigger_examples_and_no_unknown_skill_is_listed():
    assert set(EVALS) == SKILLS


def test_every_skill_has_enough_positive_and_negative_examples():
    for skill, cases in EVALS.items():
        assert all(set(c) == {"query", "should_trigger"} and isinstance(c["should_trigger"], bool) for c in cases), skill
        assert sum(c["should_trigger"] for c in cases) >= 3, skill
        assert sum(not c["should_trigger"] for c in cases) >= 3, skill


def test_a_query_never_contradicts_itself_within_one_skill():
    for skill, cases in EVALS.items():
        queries = [c["query"] for c in cases]
        assert len(queries) == len(set(queries)), skill
