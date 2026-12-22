"""The host's hooks: ``cm hook <event>`` reads the event as JSON on stdin and prints its answer as JSON on stdout.

A hook never fails and never blocks the agent: whatever happens it exits 0, and it prints nothing when it has nothing
to add. The agent waits for it, so it works nothing out: it reads what the commands left behind (``state/next.json``,
the run records) and imports only what its event needs (``run.py`` comes here without loading the command line).

- ``subagent-stop``: an evidence report in a subagent's final answer is checked and kept (``hook.py``).
- ``tool-use`` (after a shell or editing tool): after a ``cm`` command, the next step is added to what the agent reads,
  so that it does not run ``cm status`` to find out. An edit of the legacy code, or of the new code while a long command
  runs, is pointed out at once. Each such tool use goes to the activity log that the live page shows.
- ``notification`` (a shell the agent left running has finished): a long command started with ``--background`` that
  ended and whose result nobody has read yet (``cm wait`` reads it) is reported, with the next step. A command run in
  the foreground printed its result in the agent's own shell.
- ``session-start`` / ``session-end``: kept in the activity log; a new session is told the next step.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

EVENTS = ("subagent-stop", "tool-use", "notification", "session-start", "session-end")
SHELLS = {"bash", "powershell", "shell", "sh", "pwsh"}
EDITS = {"edit", "create", "apply_patch", "write"}
ACTIVITY = Path(".modernize/state/activity.jsonl")  # what the agent did, for the live page (not the command log)
MAX_ACTIVITY = 1_000_000
PATCHED = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", re.M)
FINISHED = {"shell_completed", "shell_detached_completed"}
# `sh ".../bin/cm" verify ...`, `powershell -File ".../bin/cm.ps1" verify ...`, or `cm verify ...` where cm is on the PATH
CM = re.compile(r"""(?:\bbin[/\\]cm(?:\.ps1)?["']?|(?:^|[;&|(]\s*)cm)\s+([a-z][a-z-]*)""", re.M)
SILENT = {"hook", "serve", "status", "guide", "packs", "wait"}  # their own output already says what comes next
RECENT = 600.0  # a run that ended longer ago than this is not news


def main(event: str, home: Path, stdin=None) -> int:
    try:
        payload = json.load(stdin or sys.stdin)
        if not isinstance(payload, dict) or event not in EVENTS:
            return 0
        cwd = Path(payload.get("cwd") or home)
        here = cwd if (cwd / ".modernize" / "config.json").is_file() else home
        answer = {"subagent-stop": subagent_stop, "tool-use": tool_use, "notification": notification,
                  "session-start": session_start, "session-end": session_end}[event](here, payload)
    except Exception:  # noqa: BLE001 - a hook that breaks must not stop the agent
        return 0
    if answer:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


def subagent_stop(home: Path, payload: dict) -> dict | None:
    from . import hook

    line = hook.subagent_stop(home, payload)
    return {"decision": "allow", "reason": line} if line else None


def is_home(home: Path) -> bool:
    return (home / ".modernize" / "config.json").is_file()


def note(home: Path, record: dict) -> None:
    """One line of the activity log (never fails: the log is for the page, the agent goes on without it)."""
    import os

    from .core import now

    try:
        path = home / ACTIVITY
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_ACTIVITY:
            os.replace(path, path.with_name("activity.1.jsonl"))
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"time": now(), **record}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def tool_of(payload: dict) -> tuple[str, dict]:
    """The tool's name and its arguments (Copilot CLI sends them as a JSON string)."""
    args = payload.get("toolArgs") or payload.get("tool_input") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    return str(payload.get("toolName") or payload.get("tool_name") or "").lower(), args if isinstance(args, dict) else {}


def cm_command(payload: dict) -> str | None:
    """The ``cm`` subcommand a shell tool ran, if it ran one."""
    tool, args = tool_of(payload)
    if tool not in SHELLS:
        return None
    command = args.get("command")
    found = CM.search(command) if isinstance(command, str) else None
    if found is None or "--background" in command:  # a background start says itself what to run next (cm wait)
        return None
    return found.group(1)


def next_step(home: Path) -> str | None:
    """What to do now, from what the commands left: a run still going, or the next step the last command worked out."""
    from . import progress
    from .core import NEXT, Problem, read

    going = progress.active(home)
    if going:
        rec = going[-1]
        wait = f"`cm wait {rec['feature']}`" if rec.get("feature") else "終わるまで"
        return f"実行中: {progress.describe(rec)}。{wait} で待ってください（その間、ほかの長いコマンドと新コードの編集はしない）。"
    try:
        saved = read(home / NEXT)
    except Problem:
        return None
    nxt = (saved or {}).get("next") or {}
    if not nxt.get("command"):
        return None
    return f"次: {nxt['command']}（{nxt.get('reason', '')}）"


def edited(home: Path, tool: str, args: dict) -> list[str]:
    """The files an editing tool changed, relative to the Home (as the configuration names its components)."""
    found = [args[k] for k in ("path", "file_path", "filePath") if isinstance(args.get(k), str)]
    if tool == "apply_patch":
        found += PATCHED.findall(str(args.get("patch") or args.get("input") or args.get("command") or ""))
    out = []
    for raw in found:
        path = Path(raw.strip())
        try:
            rel = (path if path.is_absolute() else home / path).resolve().relative_to(home.resolve()).as_posix()
        except (ValueError, OSError):
            continue
        out.append(rel)
    return out


def roots(home: Path, side: str) -> list[str]:
    try:
        cfg = json.loads((home / ".modernize" / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(c["path"]).replace("\\", "/").strip("/") for c in cfg.get("components", [])
            if isinstance(c, dict) and c.get("side") == side and isinstance(c.get("path"), str)]


def under(path: str, folders: list[str]) -> bool:
    return any(path == f or path.startswith(f + "/") for f in folders if f)


def tool_use(home: Path, payload: dict) -> dict | None:
    if not is_home(home):
        return None
    tool, args = tool_of(payload)
    if tool in EDITS:
        paths = edited(home, tool, args)
        note(home, {"kind": "edit", "tool": tool, "paths": paths[:5], "more": max(0, len(paths) - 5)})
        said = []
        legacy = [p for p in paths if under(p, roots(home, "legacy"))]
        if legacy:
            said.append(f"旧コードを変更しました（{legacy[0]}）。旧コードは変更しません。元に戻してください"
                        "（`cm doctor` が、記録した旧コードとの違いを検出します）。")
        if any(under(p, roots(home, "target")) for p in paths):
            from . import progress

            going = progress.active(home)
            if going:
                said.append(f"{progress.describe(going[-1])} の実行中に新コードを変更しました。比較とテストが変更前と変更後の"
                            "どちらを見たか分からなくなります。終わってから変更し、もう一度実行してください。")
        return {"additionalContext": " ".join(said)} if said else None
    if tool not in SHELLS:
        return None
    command = args.get("command")
    if isinstance(command, str):
        note(home, {"kind": "shell", "text": " ".join(command.split())[:160]})
    sub = cm_command(payload)
    if sub is None or sub in SILENT:
        return None
    text = next_step(home)
    return {"additionalContext": text} if text else None


def session_start(home: Path, payload: dict) -> dict | None:
    if not is_home(home):
        return None
    note(home, {"kind": "session", "what": "start", "source": payload.get("source")})
    text = next_step(home)
    return {"additionalContext": f"この作業フォルダはレガシー移行（code-modernization）の途中です。{text}"} if text else None


def session_end(home: Path, payload: dict) -> dict | None:
    if is_home(home):
        note(home, {"kind": "session", "what": "end", "reason": payload.get("reason")})
    return None


def notification(home: Path, payload: dict) -> dict | None:
    kind = payload.get("notification_type") or payload.get("notificationType")
    if kind not in FINISHED or not (home / ".modernize" / "config.json").is_file():
        return None
    from . import progress

    news = [r for r in progress.records(home) if r.get("background") and isinstance(r.get("end"), dict) and not r.get("read")
            and time.time() - float(r.get("beat") or r.get("t") or 0) < RECENT]
    if not news:
        return None
    for rec in news:
        progress.mark_read(home, rec["run"])
    rec, end = news[-1], news[-1]["end"]
    what = f"cm {rec.get('cmd')}" + (f" {rec['feature']}" if rec.get("feature") else "")
    how = end.get("summary") or end.get("error") or ""
    text = f"{what} が終了しました（終了コード {end.get('code')}{'、' + how if how else ''}）。"
    if rec.get("feature"):
        text += f"出力は `cm wait {rec['feature']}` で表示できます。"
    after = next_step(home)
    return {"additionalContext": text + (" " + after if after else "")}
