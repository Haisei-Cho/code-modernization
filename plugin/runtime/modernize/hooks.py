"""Copilot hook handlers: read the event JSON on stdin, print one JSON object on stdout, never fail the session.

Copilot sends camelCase payloads (``sessionId``, ``cwd``) for camelCase event names and snake_case ones
(``session_id``) for the PascalCase aliases; both are accepted.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from modernize import activity, dashboard
from modernize import state as state_mod
from modernize.i18n import t


def _field(payload: dict, *names: str) -> str:
    for name in names:
        value = payload.get(name)
        if isinstance(value, str) and value:
            return value
    return ""


def session_start(payload: dict) -> dict:
    """Start the dashboard (``panel: auto``) for a workspace that has analysis, and open it once per session."""
    root = Path(_field(payload, "cwd") or ".").resolve()
    if dashboard.panel_setting(root) != "auto" or not (root / state_mod.ANALYSIS_DIR).is_dir():
        return {}
    record, _started = dashboard.ensure_running(root)
    if record is None:
        return {}
    session = _field(payload, "sessionId", "session_id") or "unknown"
    dashboard.open_once(root, session, dashboard.page_url(record))
    language = state_mod.config_mod.load(root).language
    return {"additionalContext": t(language, "dashboard.context", url=record["url"])}


def post_tool_use(payload: dict) -> dict:
    """Log the files a tool read or wrote (for the dashboard map), and x-ray legacy files that were read."""
    root = Path(_field(payload, "cwd") or ".").resolve()
    if not (root / ".modernize").is_dir() and not (root / state_mod.ANALYSIS_DIR).is_dir():
        return {}
    tool = _field(payload, "toolName", "tool_name")
    arguments = payload.get("toolArgs", payload.get("tool_input"))
    notes: list[str] = []
    xrayed: set[str] = set()
    if activity.classify(tool) == "read":
        from modernize import xray  # noqa: PLC0415 - only reads need it

        for raw in activity.paths_from(arguments):
            path = activity.relative(root, raw)
            if path and (root / path).is_file():
                note = xray.context(root, path, arguments)
                if note:
                    notes.append(note)
                    xrayed.add(path)
            else:
                hint = xray.misplaced(root, raw)
                if hint:
                    notes.append(hint)
    activity.record(root, tool, arguments, xrayed=xrayed)
    return {"additionalContext": "\n\n".join(notes)} if notes else {}


HANDLERS = {"session-start": session_start, "post-tool-use": post_tool_use,
            "post-tool-use-failure": post_tool_use}


def run(event: str) -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        result = HANDLERS[event](payload)
    except Exception as error:  # noqa: BLE001 - a hook must never break the session
        sys.stderr.write(f"code-modernization hook {event}: {type(error).__name__}: {error}\n")
        result = {}
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    return 0
