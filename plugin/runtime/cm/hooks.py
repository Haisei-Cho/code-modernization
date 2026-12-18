"""The host's hooks: ``cm hook <event>`` reads the event as JSON on stdin and prints its answer as JSON on stdout.

A hook never fails and never blocks the agent: whatever happens it exits 0, and it prints nothing when it has nothing
to add. The agent waits for it, so it works nothing out: it reads what the commands left behind (``state/next.json``,
the run records) and imports only what its event needs (``run.py`` comes here without loading the command line).

- ``subagent-stop``: an evidence report in a subagent's final answer is checked and kept (``hook.py``).
- ``tool-use`` (after a shell tool): after a ``cm`` command, the next step is added to what the agent reads, so that it
  does not run ``cm status`` to find out.
- ``notification`` (a shell the agent left running has finished): a long command started with ``--background`` that
  ended and whose result nobody has read yet (``cm wait`` reads it) is reported, with the next step. A command run in
  the foreground printed its result in the agent's own shell.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

EVENTS = ("subagent-stop", "tool-use", "notification")
SHELLS = {"bash", "powershell", "shell", "sh", "pwsh"}
FINISHED = {"shell_completed", "shell_detached_completed"}
# `sh ".../bin/cm" verify ...`, `pwsh -File ".../bin/cm.ps1" verify ...`, or `cm verify ...` where cm is on the PATH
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
        answer = {"subagent-stop": subagent_stop, "tool-use": tool_use, "notification": notification}[event](here, payload)
    except Exception:  # noqa: BLE001 - a hook that breaks must not stop the agent
        return 0
    if answer:
        print(json.dumps(answer, ensure_ascii=False))
    return 0


def subagent_stop(home: Path, payload: dict) -> dict | None:
    from . import hook

    line = hook.subagent_stop(home, payload)
    return {"decision": "allow", "reason": line} if line else None


def cm_command(payload: dict) -> str | None:
    """The ``cm`` subcommand a shell tool ran, if it ran one."""
    if str(payload.get("toolName") or payload.get("tool_name") or "").lower() not in SHELLS:
        return None
    args = payload.get("toolArgs") or payload.get("tool_input") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"command": args}
    command = args.get("command") if isinstance(args, dict) else None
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


def tool_use(home: Path, payload: dict) -> dict | None:
    sub = cm_command(payload)
    if sub is None or sub in SILENT or not (home / ".modernize" / "config.json").is_file():
        return None
    text = next_step(home)
    return {"additionalContext": text} if text else None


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
