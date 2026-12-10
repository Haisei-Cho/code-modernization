"""What Copilot and its agents read and write, as a log the dashboard lights the map from.

The postToolUse hook appends one line per file a tool touched to ``.modernize/activity.jsonl``. Only the kind of access,
the path (relative to the workspace) and the time are kept: never file contents, never tool arguments.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

ACTIVITY = Path(".modernize") / "activity.jsonl"
MAX_BYTES = 512 * 1024
KEEP_LINES = 2000

# Tool names Copilot (CLI and VS Code) uses for reading and writing files. Matched case-insensitively.
READ_TOOLS = {"view", "read", "read_file", "readfile", "open_file", "cat"}
WRITE_TOOLS = {"edit", "create", "write", "write_file", "create_file", "str_replace", "str_replace_editor",
               "replace_string_in_file", "insert_edit_into_file", "apply_patch", "multi_edit", "editfiles"}
PATH_KEYS = ("path", "file_path", "filePath", "file", "filename", "target_file", "uri")


def classify(tool: str) -> str | None:
    name = tool.lower().rsplit("/", 1)[-1].rsplit(".", 1)[-1]
    if name in READ_TOOLS:
        return "read"
    if name in WRITE_TOOLS:
        return "write"
    return None


PATCH_HEADERS = ("*** Add File:", "*** Update File:", "*** Delete File:", "*** Move to:")


def _patch_paths(text: str) -> list[str]:
    """The files an apply_patch patch touches (the Copilot CLI's write tool names them only in the patch text)."""
    found = []
    for line in text.splitlines():
        for header in PATCH_HEADERS:
            if line.startswith(header):
                path = line[len(header):].strip()
                if path and path not in found:
                    found.append(path)
    return found


def paths_from(arguments: object) -> list[str]:
    """File paths named in a tool's arguments (a dict, a JSON string of one, or an apply_patch patch)."""
    if isinstance(arguments, str):
        if arguments.lstrip().startswith("*** Begin Patch"):
            return _patch_paths(arguments)
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return []
    if not isinstance(arguments, dict):
        return []
    patch = arguments.get("input")
    if isinstance(patch, str) and patch.lstrip().startswith("*** Begin Patch"):
        return _patch_paths(patch)
    found = []
    for key in PATH_KEYS:
        value = arguments.get(key)
        if isinstance(value, str) and value:
            found.append(value.removeprefix("file://"))
    for key in ("paths", "files"):
        value = arguments.get(key)
        if isinstance(value, list):
            found += [v for v in value if isinstance(v, str)]
    return found


def relative(root: Path, raw: str) -> str | None:
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        pass
    # A file under a linked legacy tree resolves outside the workspace: map it back through the link.
    legacy = root / "legacy"
    try:
        for link in legacy.iterdir():
            real = Path(os.path.realpath(link))
            try:
                rest = path.resolve().relative_to(real)
            except ValueError:
                continue
            return (Path("legacy") / link.name / rest).as_posix()
    except OSError:
        pass
    return None


def record(root: Path, tool: str, arguments: object, now: float | None = None,
           xrayed: set[str] | None = None) -> list[dict]:
    """Append the files ``tool`` touched; returns the events written (none for tools that touch no files)."""
    kind = classify(tool)
    if kind is None:
        return []
    events = []
    for raw in paths_from(arguments):
        relative_path = relative(root, raw)
        if relative_path is None or relative_path.startswith(".modernize/"):
            continue
        event = {"t": round(now or time.time(), 3), "kind": kind, "path": relative_path}
        if relative_path in (xrayed or ()):
            event["xray"] = True
        events.append(event)
    if not events:
        return []
    log = root / ACTIVITY
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8", newline="\n") as stream:
        for event in events:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
    _trim(log)
    return events


def _trim(log: Path) -> None:
    try:
        if log.stat().st_size <= MAX_BYTES:
            return
        lines = log.read_text(encoding="utf-8").splitlines()[-KEEP_LINES:]
        log.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    except OSError:
        pass


def since(root: Path, after: float, limit: int = 200) -> list[dict]:
    """Events newer than ``after`` (a timestamp), oldest first."""
    try:
        lines = (root / ACTIVITY).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    events = []
    for line in lines[-KEEP_LINES:]:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and isinstance(event.get("t"), (int, float)) and event["t"] > after:
            events.append(event)
    return events[-limit:]
