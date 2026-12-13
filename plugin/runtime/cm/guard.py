"""The legacy code is never changed. A seal records every file's content hash when a legacy component is first taken in;
a check later names what differs. Build output folders are left out (a legacy build may write them where it normally does)."""

from __future__ import annotations

import os
from pathlib import Path

from . import core
from .core import STATE, digest, inside, linked, read, save

SEAL = STATE / "seal.json"
SKIP = core.SKIP_DIRS | {"target", ".gradle"}
MAX_FILES = 100_000


def tree(root: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for current, dirs, names in os.walk(root, followlinks=False):
        base = Path(current)
        dirs[:] = sorted(d for d in dirs if d not in SKIP and not linked(base / d))
        for name in sorted(names):
            path = base / name
            if path.is_file() and not linked(path) and len(files) < MAX_FILES:
                files[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    return files


def seal(home: Path, cfg: dict, renew: bool = False) -> list[str]:
    """Seal every legacy component that has no seal yet (or all of them, with ``renew``). Returns the ids sealed."""
    stored = read(inside(home, SEAL)) or {}
    done = []
    for comp in cfg["components"]:
        root = inside(home, comp["path"])
        if comp["side"] == "legacy" and root.is_dir() and (renew or comp["id"] not in stored):
            files = tree(root)
            stored[comp["id"]] = {"files": len(files), "digest": digest(files), "map": files, "time": core.now()}
            done.append(comp["id"])
    if done:
        save(inside(home, SEAL), stored)
    return done


def check(home: Path, cfg: dict) -> dict:
    """{"state": "unsealed"|"intact"|"changed", "changed": [paths]} over every sealed legacy component."""
    stored = read(inside(home, SEAL)) or {}
    changed: list[str] = []
    sealed = 0
    for comp in cfg["components"]:
        root = inside(home, comp["path"])
        if comp["side"] != "legacy" or comp["id"] not in stored or not root.is_dir():
            continue
        sealed += 1
        now = tree(root)
        old = stored[comp["id"]]["map"]
        changed += [f"{comp['path']}/{p}" for p in sorted(set(old) | set(now)) if old.get(p) != now.get(p)]
    return {"state": "unsealed" if not sealed else "changed" if changed else "intact", "changed": changed[:20], "count": len(changed)}
