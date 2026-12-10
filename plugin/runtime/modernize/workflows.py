"""Installing the plugin's dynamic workflows (Copilot CLI extensions) into a workspace.

Copilot CLI loads extensions from ``.github/extensions/<name>/extension.mjs`` at the repository root (the folder
itself outside git; and from ``~/.copilot/extensions``). This copies the plugin's workflow modules there, under one extension named
``code-modernization``. The person still approves the extension's launch in Copilot; nothing runs from here.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

EXTENSION_NAME = "code-modernization"
SOURCE = Path(__file__).resolve().parents[2] / "workflows"


def files() -> list[Path]:
    return sorted(p for p in SOURCE.glob("*.mjs") if p.is_file())


def project_root(root: Path) -> Path:
    """Where Copilot CLI looks for project extensions: the git repository root, or the folder itself outside git."""
    start = root.resolve()
    for folder in (start, *start.parents):
        if (folder / ".git").exists():
            return folder
    return start


def target(root: Path) -> Path:
    return project_root(root) / ".github" / "extensions" / EXTENSION_NAME


def _digest(paths: list[Path]) -> str:
    sha = hashlib.sha256()
    for path in paths:
        sha.update(path.name.encode())
        sha.update(path.read_bytes())
    return sha.hexdigest()


def status(root: Path) -> str:
    """installed (and current), outdated, or missing."""
    folder = target(root)
    if not (folder / "extension.mjs").is_file():
        return "missing"
    installed = sorted(folder / p.name for p in files())
    if not all(p.is_file() for p in installed):
        return "outdated"
    return "installed" if _digest(installed) == _digest(files()) else "outdated"


def install(root: Path) -> Path:
    folder = target(root)
    folder.mkdir(parents=True, exist_ok=True)
    for path in files():
        shutil.copyfile(path, folder / path.name)
    return folder
