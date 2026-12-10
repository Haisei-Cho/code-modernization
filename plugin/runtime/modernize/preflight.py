"""PREFLIGHT.md: the readiness report, rendered from the skill's findings so its structure never drifts.

Section headings and field names are fixed English (later commands read them); the prose follows the workspace
language. All five questions always appear: a missing answer becomes an open item for a person to fill in. The
build check comes from ``BUILD_CHECK.json`` (written by ``buildenv smoke``), never from the model's account of it.
"""

from __future__ import annotations

import datetime
import json
import os
import tempfile
from pathlib import Path

from modernize import buildenv
from modernize.i18n import t
from modernize import fsutil

PREFLIGHT_MD = "PREFLIGHT.md"
QUESTIONS = ("scope", "build", "bespoke", "prior", "offLimits")
CHECKS = ("stack", "tooling", "toolchain", "target", "completeness", "context", "scope", "protection")
STATUS = {"ok": "✅", "warn": "⚠️", "fail": "❌"}
COMMANDS = ("assess", "map", "extract-rules", "brief", "transform", "reimagine", "uplift", "harden")
VERDICTS = ("ready", "gaps", "not-ready")


class PreflightError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


def _str(value: object, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise PreflightError("preflight.error.field", field=field)
    return value.strip()


def _list(value: object, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise PreflightError("preflight.error.field", field=field)
    return [v.strip() for v in value if v.strip()]


def parse(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise PreflightError("preflight.error.not_object")
    answers_raw = raw.get("answers") or {}
    if not isinstance(answers_raw, dict):
        raise PreflightError("preflight.error.field", field="answers")
    answers = {q: _str(answers_raw.get(q), f"answers.{q}") for q in QUESTIONS}

    checks = []
    for item in raw.get("checks") or []:
        if not isinstance(item, dict) or item.get("id") not in CHECKS or item.get("status") not in STATUS:
            raise PreflightError("preflight.error.check", ids=", ".join(CHECKS), statuses=", ".join(STATUS))
        checks.append({"id": item["id"], "status": item["status"], "found": _str(item.get("found"), "found"),
                       "fix": _str(item.get("fix"), "fix")})

    verdicts_raw = raw.get("verdicts") or {}
    if not isinstance(verdicts_raw, dict) or any(k not in COMMANDS or v not in VERDICTS for k, v in verdicts_raw.items()):
        raise PreflightError("preflight.error.verdict", commands=", ".join(COMMANDS), verdicts=", ".join(VERDICTS))

    boundary = raw.get("scopeBoundary") or {}
    if not isinstance(boundary, dict):
        raise PreflightError("preflight.error.field", field="scopeBoundary")
    return {
        "answers": answers,
        "scopeBoundary": {
            "standalone": bool(boundary.get("standalone", False)),
            "outbound": _list(boundary.get("outbound"), "scopeBoundary.outbound"),
            "inbound": _list(boundary.get("inbound"), "scopeBoundary.inbound"),
            "note": _str(boundary.get("note"), "scopeBoundary.note"),
        },
        "checks": checks,
        "verdicts": dict(verdicts_raw),
        "mostImportantFix": _str(raw.get("mostImportantFix"), "mostImportantFix"),
    }


def _build_section(folder: Path, language: str) -> list[str]:
    try:
        data = json.loads((folder / buildenv.RESULT_NAME).read_text(encoding="utf-8"))
        detection, smoke = data["detection"], data["smoke"]
    except (OSError, ValueError, KeyError, TypeError):
        return [t(language, "preflight.md.no_build_check")]
    if smoke.get("ok"):
        result = t(language, "preflight.md.build_ok", seconds=smoke.get("seconds"))
    elif smoke.get("reason"):
        result = t(language, smoke["reason"])
    else:
        result = t(language, "preflight.md.build_failed", code=smoke.get("exit_code"))
    lines = [
        f"- **Mode:** `{detection.get('mode')}`",
        f"- **Build system:** `{detection.get('build_system')}`",
    ]
    if detection.get("jdk"):
        lines.append(f"- **JDK:** {detection['jdk']}")
    if detection.get("mode") == "docker":
        lines.append(f"- **Image:** `{detection.get('image')}`")
    if smoke.get("command"):
        lines.append(f"- **Command:** `{' '.join(smoke['command'])}`")
    lines.append(f"- **Result:** {result}")
    if not smoke.get("ok") and smoke.get("log_tail"):
        lines += ["", "```text", smoke["log_tail"], "```"]
    return lines


def render(system: str, data: dict, folder: Path, language: str, today: str) -> str:
    def open_item() -> str:
        return t(language, "preflight.md.open_item")

    lines = [f"# PREFLIGHT — {system}", "", f"- **Date:** {today}", "", "## Answers", ""]
    for number, q in enumerate(QUESTIONS, start=1):
        lines += [f"### {number}. {t(language, f'preflight.q.{q}')}", "", data["answers"][q] or open_item(), ""]

    boundary = data["scopeBoundary"]
    lines += ["## Scope boundary", ""]
    if boundary["standalone"] and not boundary["outbound"] and not boundary["inbound"]:
        lines.append(t(language, "preflight.md.standalone"))
    else:
        lines.append(f"- **Outbound:** " + ("; ".join(boundary["outbound"]) or t(language, "preflight.md.none")))
        lines.append(f"- **Inbound:** " + ("; ".join(boundary["inbound"]) or t(language, "preflight.md.none")))
        if boundary["inbound"]:
            lines.append(t(language, "preflight.md.inbound_warning"))
    if boundary["note"]:
        lines += ["", boundary["note"]]

    lines += ["", "## Build check", "", *_build_section(folder, language), "", "## Checks", "",
              "| Check | Status | Found | Fix |", "|---|---|---|---|"]
    by_id = {c["id"]: c for c in data["checks"]}
    for check in CHECKS:
        item = by_id.get(check)
        if item is None:
            lines.append(f"| {t(language, f'preflight.check.{check}')} | ⚠️ | {t(language, 'preflight.md.not_checked')} | |")
        else:
            cells = [t(language, f"preflight.check.{check}"), STATUS[item["status"]], item["found"], item["fix"]]
            lines.append("| " + " | ".join(c.replace("|", "\\|").replace("\n", " ") for c in cells) + " |")

    lines += ["", "## Readiness", "", "| Command | Verdict |", "|---|---|"]
    for command in COMMANDS:
        verdict = data["verdicts"].get(command)
        label = t(language, f"preflight.verdict.{verdict}") if verdict else t(language, "preflight.md.not_judged")
        lines.append(f"| `{command}` | {label} |")
    if data["mostImportantFix"]:
        lines += ["", "## Most important fix", "", data["mostImportantFix"]]
    return "\n".join(lines) + "\n"


def write(folder: Path, system: str, raw: object, language: str, today: str | None = None) -> Path:
    data = parse(raw)
    folder.mkdir(parents=True, exist_ok=True)
    text = render(system, data, folder, language, today or datetime.date.today().isoformat())
    path = folder / PREFLIGHT_MD
    fd, temp = tempfile.mkstemp(prefix=".preflight-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        fsutil.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    return path
