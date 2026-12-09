"""Reads where a workspace stands, from files on disk only.

This is the single place that decides which stages are done and what the next command is.
The report, the dashboard, x-ray and ``status`` all read the workspace through it, so they never disagree.
Nothing here guesses: a fact that is not on disk is reported as missing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from modernize import config as config_mod

ANALYSIS_DIR = "analysis"
SYSTEM_NAME = re.compile(r"^[A-Za-z0-9_-]+$")

# Stages in the order the workflow runs them; each is done when its artifact exists under analysis/<system>/.
# Later tickets extend this list (map, extract-rules, review, brief, ...).
STAGES: tuple[tuple[str, str, str], ...] = (
    # (stage id, artifact, skill that produces it)
    ("intent", "INTENT.md", "modernize"),
    ("preflight", "PREFLIGHT.md", "modernize-preflight"),
    ("assess", "ASSESSMENT.md", "modernize-assess"),
)
AFTER_LAST_STAGE = "modernize-map"


def command(skill: str, *args: str) -> str:
    """The exact command line a person types in Copilot to run ``skill``."""
    return " ".join(["/" + skill, *args])


@dataclass(frozen=True)
class Stage:
    id: str
    artifact: str
    done: bool


@dataclass(frozen=True)
class NextStep:
    command: str
    reason: str  # i18n key
    reason_values: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkspaceState:
    root: Path
    config: config_mod.Config
    systems: tuple[str, ...]
    system: str | None
    stages: tuple[Stage, ...]
    next: NextStep


def discover_systems(root: Path, legacy_dir: str) -> tuple[str, ...]:
    """System names found as directories under analysis/ and the legacy directory."""
    names: set[str] = set()
    for parent in (root / ANALYSIS_DIR, root / legacy_dir):
        try:
            entries = list(parent.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir() and SYSTEM_NAME.match(entry.name):
                names.add(entry.name)
    return tuple(sorted(names))


def read(root: Path, system: str | None = None) -> WorkspaceState:
    """Read the workspace at ``root``. ``system`` picks one system; otherwise the config or the only one found."""
    root = root.resolve()
    cfg = config_mod.load(root)
    systems = discover_systems(root, cfg.legacy_dir)

    chosen = system or cfg.system or (systems[0] if len(systems) == 1 else None)
    if chosen is not None and not SYSTEM_NAME.match(chosen):
        raise ValueError(f"invalid system name: {chosen!r}")

    if chosen is None:
        stages = tuple(Stage(sid, artifact, False) for sid, artifact, _ in STAGES)
        if systems:
            nxt = NextStep(command("modernize-status", "<name>"), "next.choose_system", {"systems": ", ".join(systems)})
        else:
            nxt = NextStep(command("modernize"), "next.start")
        return WorkspaceState(root, cfg, systems, None, stages, nxt)

    folder = root / ANALYSIS_DIR / chosen
    stages = tuple(Stage(sid, artifact, (folder / artifact).is_file()) for sid, artifact, _ in STAGES)
    return WorkspaceState(root, cfg, systems, chosen, stages, _next_step(chosen, stages))


def _next_step(system: str, stages: tuple[Stage, ...]) -> NextStep:
    for (sid, _artifact, skill), stage in zip(STAGES, stages, strict=True):
        if not stage.done:
            return NextStep(command(skill, system), f"next.{sid}", {"system": system})
    return NextStep(command(AFTER_LAST_STAGE, system), "next.map", {"system": system})
