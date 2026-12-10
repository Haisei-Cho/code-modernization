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
from modernize import host as host_mod
from modernize import intent as intent_mod

ANALYSIS_DIR = "analysis"
SYSTEM_NAME = re.compile(r"^[A-Za-z0-9_-]+$")

# Stages in the order the workflow runs them; each is done when its artifact exists under analysis/<system>/.
# Later tickets extend this list (map, extract-rules, review, brief, ...).
STAGES: tuple[tuple[str, str, str], ...] = (
    # (stage id, artifact, skill that produces it)
    ("intent", "INTENT.md", "modernize"),
    ("preflight", "PREFLIGHT.md", "modernize-preflight"),
    ("assess", "ASSESSMENT.md", "modernize-assess"),
    ("map", "topology.json", "modernize-map"),
    ("rules", "BUSINESS_RULES.md", "modernize-extract-rules"),
    ("brief", "MODERNIZATION_BRIEF.md", "modernize-brief"),
)
UNSURE_STAGES = ("intent", "preflight", "assess")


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
    host: str
    systems: tuple[str, ...]
    system: str | None
    intent: intent_mod.Intent | None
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


def check_system(name: str) -> str:
    if not SYSTEM_NAME.match(name):
        raise ValueError(f"invalid system name: {name!r}")
    return name


def read(root: Path, system: str | None = None, host: str = host_mod.DEFAULT) -> WorkspaceState:
    """Read the workspace at ``root``. ``system`` picks one system; otherwise the config or the only one found."""
    root = root.resolve()
    cfg = config_mod.load(root)
    systems = discover_systems(root, cfg.legacy_dir)

    chosen = system or cfg.system or (systems[0] if len(systems) == 1 else None)
    if chosen is not None:
        check_system(chosen)

    if chosen is None:
        stages = tuple(Stage(sid, artifact, False) for sid, artifact, _ in STAGES)
        if systems:
            nxt = NextStep(host_mod.command(host, "modernize-status", "<name>"), "next.choose_system",
                           {"systems": ", ".join(systems)})
        else:
            nxt = NextStep(host_mod.command(host, "modernize"), "next.start")
        return WorkspaceState(root, cfg, host, systems, None, None, stages, nxt)

    folder = root / ANALYSIS_DIR / chosen
    intent = intent_mod.read(folder)
    stages = tuple(Stage(sid, artifact, _done(folder, sid, artifact)) for sid, artifact, _ in STAGES)
    nxt = _next_step(root, cfg, host, chosen, intent, stages)
    return WorkspaceState(root, cfg, host, systems, chosen, intent, stages, nxt)


def _done(folder: Path, stage: str, artifact: str) -> bool:
    if stage == "brief":
        from modernize import brief  # noqa: PLC0415

        return brief.approval_state(folder) == "signed"
    return (folder / artifact).is_file()


def _quote(text: str) -> str:
    return '"' + text.replace('"', "'") + '"'


def _args(root: Path, cfg: config_mod.Config, skill: str, system: str, intent: intent_mod.Intent | None) -> list[str]:
    """Arguments for ``skill`` beyond the system name, filled in from what is recorded."""
    args = [system]
    if skill == "modernize-preflight" and intent is not None:
        if intent.target:
            args.append(_quote(intent.target))
        if intent.source and not (root / cfg.legacy_dir / system).exists():
            args += ["--source", _quote(intent.source)]
    return args


def _next_step(root: Path, cfg: config_mod.Config, host: str, system: str, intent: intent_mod.Intent | None,
               stages: tuple[Stage, ...]) -> NextStep:
    # With an unsure goal, only preflight and assess run first; the assessment's recommendation settles the goal
    # (back at the front door) before anything else.
    unsure = intent is not None and intent.goal == "unsure"
    folder = root / ANALYSIS_DIR / system
    for (sid, _artifact, skill), stage in zip(STAGES, stages, strict=True):
        if stage.done:
            continue
        if unsure and sid not in UNSURE_STAGES:
            break
        if (sid not in UNSURE_STAGES and intent is not None and "security-first" in intent.must_stay_true
                and not (folder / "SECURITY_FINDINGS.md").is_file()):
            return NextStep(host_mod.command(host, "modernize-harden", system), "next.harden_first", {"system": system})
        if sid == "brief":
            flagged = _flagged_rules(folder)
            if flagged:
                return NextStep(host_mod.command(host, "modernize-review", system), "next.review",
                                {"system": system, "count": str(flagged)})
            from modernize import brief  # noqa: PLC0415

            state = brief.approval_state(folder)
            if state in ("unsigned", "changed"):
                return NextStep(host_mod.command(host, "modernize-brief", system, "--approve"),
                                "next.approve" if state == "unsigned" else "next.reapprove", {"system": system})
        return NextStep(host_mod.command(host, skill, *_args(root, cfg, skill, system, intent)), f"next.{sid}",
                        {"system": system})
    if unsure:
        return NextStep(host_mod.command(host, "modernize", system), "next.decide_goal", {"system": system})
    if intent is not None and intent.goal == "understand":
        return NextStep(host_mod.command(host, "modernize-status", system), "next.understood", {"system": system})
    from modernize import brief  # noqa: PLC0415

    plan = brief.load(folder)
    if plan and plan.phases:
        from modernize import modules  # noqa: PLC0415

        from modernize import verify  # noqa: PLC0415

        for built in (m for m in modules.statuses(root, system) if m.state == "built"):
            verdict, changed, reason = verify.module_verdict(root, system, built.module)
            if verdict is None or changed:
                return NextStep(host_mod.command(host, "modernize-verify", system, built.module),
                                "next.verify_changed" if changed else "next.verify",
                                {"system": system, "module": built.module})
            if verdict != "PROVEN":
                return NextStep(host_mod.command(host, built.command, system, built.module), "next.fix",
                                {"system": system, "module": built.module, "verdict": verdict, "reason": reason})
        pending = next((m for m in modules.statuses(root, system) if m.state != "built"), None)
        if pending is not None:
            phase = next(p for p in plan.phases if p.number == pending.phase)
            return NextStep(host_mod.command(host, pending.command, system, pending.module), "next.module",
                            {"system": system, "module": pending.module, "phase": f"{phase.number}「{phase.name}」"})
        if not (folder / "SECURITY_FINDINGS.md").is_file():
            return NextStep(host_mod.command(host, "modernize-harden", system), "next.harden", {"system": system})
        return NextStep(host_mod.command(host, "modernize-status", system), "next.complete", {"system": system})
    return NextStep(host_mod.command(host, "modernize-brief", system), "next.brief", {"system": system})


def _flagged_rules(folder: Path) -> int:
    """P0 rules a person must look at and has not decided yet (RULE_REVIEWS.json)."""
    from modernize import reviews  # noqa: PLC0415 - reviews imports rules and topology, which are heavier

    return reviews.pending_flagged(folder)
