"""What the person wants, written down once: ``analysis/<system>/intent.json`` and the readable ``INTENT.md``.

``/modernize`` collects the answers and hands them over as a JSON file; this module checks them, stamps the date,
and writes both files. Every later command reads ``intent.json`` instead of asking again.
"""

from __future__ import annotations

import datetime
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from modernize import host as host_mod
from modernize.i18n import t
from modernize import fsutil

INTENT_JSON = "intent.json"
INTENT_MD = "INTENT.md"
GOALS = ("uplift", "transform", "reimagine", "understand", "unsure")
MUST_STAY_TRUE = ("keep-running", "exact-behavior", "fix-bugs", "security-first")


class IntentError(ValueError):
    """The answers are not usable; ``key`` names the i18n message, ``values`` fills it in."""

    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


@dataclass(frozen=True)
class Intent:
    goal: str
    source_from: str = ""
    target: str = ""
    must_stay_true: tuple[str, ...] = ()
    answers: tuple[tuple[str, str], ...] = ()
    target_versions: tuple[dict, ...] = ()
    open_items: tuple[str, ...] = ()
    source: str = ""
    date: str = ""
    extra: dict = field(default_factory=dict)


def _text(raw: dict, key: str) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        raise IntentError("intent.error.field", field=key)
    return value.strip()


def _texts(raw: dict, key: str) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise IntentError("intent.error.field", field=key)
    return tuple(v.strip() for v in value if v.strip())


def parse(raw: object) -> Intent:
    """Check answers handed over by the skill (the draft JSON) and turn them into an Intent."""
    if not isinstance(raw, dict):
        raise IntentError("intent.error.not_object")
    goal = raw.get("goal")
    if goal not in GOALS:
        raise IntentError("intent.error.goal", goal=goal, goals=", ".join(GOALS))
    must = _texts(raw, "mustStayTrue")
    unknown = [m for m in must if m not in MUST_STAY_TRUE]
    if unknown:
        raise IntentError("intent.error.must", values=", ".join(unknown), allowed=", ".join(MUST_STAY_TRUE))

    answers = raw.get("answers", [])
    if not isinstance(answers, list) or not all(
        isinstance(a, dict) and isinstance(a.get("question"), str) and isinstance(a.get("answer"), str) for a in answers
    ):
        raise IntentError("intent.error.field", field="answers")
    versions = raw.get("targetVersions", [])
    if not isinstance(versions, list) or not all(
        isinstance(v, dict) and all(isinstance(v.get(k, ""), str) for k in ("component", "version", "source")) for v in versions
    ):
        raise IntentError("intent.error.field", field="targetVersions")

    return Intent(
        goal=goal,
        source_from=_text(raw, "from"),
        target=_text(raw, "to"),
        must_stay_true=must,
        answers=tuple((a["question"].strip(), a["answer"].strip()) for a in answers),
        target_versions=tuple({k: v.get(k, "").strip() for k in ("component", "version", "source")} for v in versions),
        open_items=_texts(raw, "openItems"),
        source=_text(raw, "source"),
        date=_text(raw, "date"),
    )


def to_json(intent: Intent) -> dict:
    return {
        "goal": intent.goal,
        "from": intent.source_from,
        "to": intent.target,
        "mustStayTrue": list(intent.must_stay_true),
        "answers": [{"question": q, "answer": a} for q, a in intent.answers],
        "targetVersions": list(intent.target_versions),
        "openItems": list(intent.open_items),
        "source": intent.source,
        "date": intent.date,
    }


def read(folder: Path) -> Intent | None:
    """The recorded intent of a system, or None when there is none (or it cannot be read)."""
    try:
        return parse(json.loads((folder / INTENT_JSON).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def render_markdown(system: str, intent: Intent, language: str) -> str:
    """INTENT.md: headings and field names stay fixed (scripts may read them); the prose follows ``language``."""
    def none() -> str:
        return t(language, "intent.md.none")

    lines = [
        f"# INTENT — {system}",
        "",
        f"- **Goal:** `{intent.goal}` — {t(language, f'goal.{intent.goal}')}",
        f"- **From:** {intent.source_from or none()}",
        f"- **To:** {intent.target or none()}",
        f"- **Date:** {intent.date}",
    ]
    if intent.source:
        lines.append(f"- **Source:** `{intent.source}`")
    lines += ["", "## Must stay true", ""]
    lines += [f"- `{m}` — {t(language, f'must.{m}')}" for m in intent.must_stay_true] or [f"- {none()}"]
    if intent.target_versions:
        lines += ["", "## Target versions", "", "| Component | Version | Source |", "|---|---|---|"]
        lines += [f"| {v['component']} | {v['version']} | {v['source']} |" for v in intent.target_versions]
    lines += ["", "## Answers", "", t(language, "intent.md.answers_note"), ""]
    lines += [f"- **{q}** {a}" for q, a in intent.answers] or [f"- {none()}"]
    if intent.open_items:
        lines += ["", "## Open items", ""] + [f"- {item}" for item in intent.open_items]
    return "\n".join(lines) + "\n"


def _atomic_write(path: Path, text: str) -> None:
    fd, temp = tempfile.mkstemp(prefix=".intent-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        fsutil.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def write(folder: Path, system: str, raw: object, language: str, replace: bool = False, today: str | None = None) -> Intent:
    """Record the intent once. Raises IntentError when it is already recorded (unless ``replace``) or invalid."""
    if not replace and (folder / INTENT_JSON).exists():
        raise IntentError("intent.error.exists", system=system)
    intent = parse(raw)
    intent = Intent(**{**intent.__dict__, "date": today or datetime.date.today().isoformat()})
    folder.mkdir(parents=True, exist_ok=True)
    _atomic_write(folder / INTENT_JSON, json.dumps(to_json(intent), ensure_ascii=False, indent=2) + "\n")
    _atomic_write(folder / INTENT_MD, render_markdown(system, intent, language))
    return intent


# ---------------------------------------------------------------- the road ahead

# Commands every road starts with, then the build step per goal. "review" is listed because a person decides there.
COMMON = ("modernize-preflight", "modernize-assess", "modernize-map", "modernize-extract-rules", "modernize-review",
          "modernize-brief")
BUILD = {"uplift": "modernize-uplift", "transform": "modernize-transform", "reimagine": "modernize-reimagine"}


def road(intent: Intent) -> list[str]:
    """The skills to run in order for this intent."""
    if intent.goal == "unsure":
        steps = ["modernize-preflight", "modernize-assess"]
    elif intent.goal == "understand":
        steps = list(COMMON)
    else:
        steps = list(COMMON) + [BUILD[intent.goal], "modernize-verify", "modernize-harden"]
    if "security-first" in intent.must_stay_true and intent.goal != "unsure":
        if "modernize-harden" in steps:
            steps.remove("modernize-harden")
        steps.insert(steps.index("modernize-assess") + 1, "modernize-harden")
    return steps


def road_lines(system: str, intent: Intent, language: str, host: str) -> list[str]:
    """The road as numbered lines: command and what the person gets, plus where a person decides."""
    lines = [t(language, "road.title", system=system, goal=t(language, f"goal.{intent.goal}"))]
    for number, skill in enumerate(road(intent), start=1):
        lines.append(t(language, "road.step", n=number, command=host_mod.command(host, skill, system),
                       what=t(language, f"road.what.{skill}")))
    if intent.goal == "unsure":
        lines.append(t(language, "road.unsure"))
    elif intent.goal == "understand":
        lines.append(t(language, "road.understand"))
    lines.append(t(language, "road.decisions"))
    return lines
