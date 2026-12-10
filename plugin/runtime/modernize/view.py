"""The workspace state as plain data for people: status --json, the dashboard API and the report share it."""

from __future__ import annotations

from pathlib import Path

from modernize import host as host_mod
from modernize import state as state_mod
from modernize.i18n import t


def signature(root: Path) -> str:
    """Changes whenever a file the state is read from changes (cheap: names, sizes and times only)."""
    parts: list[str] = []
    for folder in (root / state_mod.ANALYSIS_DIR, root / ".modernize"):
        try:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    info = path.stat()
                    parts.append(f"{path.relative_to(root).as_posix()}:{info.st_size}:{info.st_mtime_ns}")
        except OSError:
            continue
    return str(hash("|".join(parts)))


def payload(ws: state_mod.WorkspaceState) -> dict:
    lang = ws.config.language
    other = {h: state_mod.read(ws.root, ws.system, h).next.command for h in host_mod.HOSTS if h != ws.host}
    return {
        "workspace": str(ws.root),
        "host": ws.host,
        "language": lang,
        "systems": list(ws.systems),
        "system": ws.system,
        "goal": ws.intent.goal if ws.intent else None,
        "goalLabel": t(lang, f"goal.{ws.intent.goal}") if ws.intent else None,
        "stages": [{"id": s.id, "label": t(lang, f"stage.{s.id}"), "artifact": s.artifact, "done": s.done}
                   for s in ws.stages],
        "next": {
            "command": ws.next.command,
            "commands": {ws.host: ws.next.command, **other},
            "reason": t(lang, ws.next.reason, **ws.next.reason_values),
        },
        "brief": _brief(ws),
        "modules": _modules(ws),
        "report": (str(ws.root / state_mod.ANALYSIS_DIR / ws.system / "REPORT.html")
                   if ws.system and (ws.root / state_mod.ANALYSIS_DIR / ws.system / "REPORT.html").is_file() else None),
    }


def _brief(ws: state_mod.WorkspaceState) -> dict | None:
    if ws.system is None:
        return None
    from modernize import brief  # noqa: PLC0415

    folder = ws.root / state_mod.ANALYSIS_DIR / ws.system
    record = brief.approval(folder) or {}
    return {"state": brief.approval_state(folder), "name": record.get("name"), "date": record.get("date"),
            "covers": record.get("covers")}


def _modules(ws: state_mod.WorkspaceState) -> list[dict]:
    if ws.system is None:
        return []
    from modernize import modules  # noqa: PLC0415

    from modernize import verify  # noqa: PLC0415

    out = []
    for m in modules.statuses(ws.root, ws.system):
        verdict, changed, reason = verify.module_verdict(ws.root, ws.system, m.module) if m.state == "built" else (None, False, "")
        out.append({"module": m.module, "phase": m.phase, "state": m.state, "tests": m.tests, "verdict": verdict,
                    "changed": changed, "reason": reason})
    return out
