"""Shared conventions: safe paths, atomic JSON files, fingerprints."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

CONFIG = Path(".modernize/config.json")
EVIDENCE = Path("analysis/evidence")
FEATURES = Path("analysis/features.json")
MIGRATION = Path("migration")
STATE = Path(".modernize/state")
NEXT = STATE / "next.json"  # the next step as the last command worked it out: what the hooks tell the agent
EVENTS = STATE / "events.jsonl"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
# Directories that never hold a system's own code. Build output names (build, target, vendor ...) are deliberately
# not here: they are real source directories in many systems, and skipping them hides code silently.
SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".idea", ".vscode", ".modernize"}
RESOURCE_PREFIXES = ("db:", "file:", "queue:", "service:")
EDGE_KINDS = {"call", "dispatch", "render", "include", "forward", "inherit", "read", "write"}
DATA_KINDS = ("read", "write")  # edges to a data resource; every other kind goes from module to module
OPS = ("select", "insert", "update", "delete", "merge", "truncate", "call")  # the verbs a read or write is done with
LABEL_KINDS = ("title", "link", "button", "field", "comment", "guard", "menu")  # text a person reads, as a pack finds it in
# the code; ``guard`` is the name of a permission the code checks before it runs, ``menu`` the heading a menu's link is
# under: both say which 業務 the code is part of, as a proposal
NOTE_KINDS = ("name", "summary", "question")  # what an agent says the code does: shown as the agent's, never a judgement
LABEL_TEXT = 200  # characters kept of a label: a name or a sentence, not a page


class Problem(ValueError):
    """Something a person can fix; shown as one line and exit code 2."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise Problem(message)


def identifier(value: object) -> str:
    require(isinstance(value, str) and ID.fullmatch(value) and not value.endswith("."), f"ID が不正です: {value!r}")
    return value  # type: ignore[return-value]


def linked(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def inside(root: Path, relative: str | Path) -> Path:
    """``root/relative``, refusing absolute paths, ``..`` and links (a link could point outside the Home)."""
    p = Path(relative)
    require(not p.anchor and ".." not in p.parts and not any(":" in part for part in p.parts),
            f"Home 内の相対パスを指定してください: {relative}")
    cur = root
    for part in p.parts:
        cur = cur / part
        require(not linked(cur), f"リンク（シンボリックリンク・ジャンクション）は使えません: {relative}")
    return cur


def read(path: Path, default=None):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Problem(f"JSON を読み込めません: {path.name}（{exc}）") from exc


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".writing-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(text.encode("utf-8"))
        for attempt in range(20):  # Windows: a reader may hold the target for a moment
            try:
                os.replace(name, path)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                import time
                time.sleep(0.05)
    finally:
        Path(name).unlink(missing_ok=True)


def save(path: Path, data) -> None:
    write_text(path, json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n")


def digest(value) -> str:
    raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def walk(root: Path):
    """Every regular file under ``root`` (sorted), skipping VCS/dependency folders and links."""
    for current, dirs, files in os.walk(root, followlinks=False):
        base = Path(current)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not linked(base / d))
        for name in sorted(files):
            path = base / name
            if path.is_file() and not linked(path):
                yield path


def is_resource(name: str) -> bool:
    return name.startswith(RESOURCE_PREFIXES)


_NOTE: list[str] = []


def note(text: str) -> None:
    """One line about what the running command just found, shown in the event log (the command's own words)."""
    _NOTE.append(text)


def take_notes() -> str:
    text = " / ".join(_NOTE)
    _NOTE.clear()
    return text


def event(home: Path, **data) -> None:
    """Append one line to the event log (what ran, how it ended). The log feeds the live page; it can never fail a command."""
    try:
        path = home / EVENTS
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 1_000_000:  # keep the newest half
            lines = path.read_text(encoding="utf-8").splitlines()
            path.write_text(chr(10).join(lines[len(lines) // 2:]) + chr(10), encoding="utf-8", newline=chr(10))
        with open(path, "a", encoding="utf-8", newline=chr(10)) as f:
            f.write(json.dumps({"time": now(), **data}, ensure_ascii=False) + chr(10))
    except OSError:
        pass


def events(home: Path, limit: int = 50) -> list[dict]:
    path = home / EVENTS
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows
