"""Where discovered credentials may be written: never into shared files.

``SECRETS.local.md`` (masked previews, locations, rotation advice) lives next to the analysis only when version control
is known to ignore it; otherwise it goes to a folder in the person's home directory. The report never reads it.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

SECRETS_FILE = "SECRETS.local.md"
IGNORE_LINES = ("SECRETS.local.md", "*.local.patch")
OTHER_VCS = (".svn", ".hg", "CVS")


@dataclass(frozen=True)
class Guard:
    path: Path  # where SECRETS.local.md must be written
    in_workspace: bool
    reason: str  # i18n key explaining the choice


def _ensure_ignore_file(analysis: Path) -> Path:
    analysis.mkdir(parents=True, exist_ok=True)
    ignore = analysis / ".gitignore"
    lines = ignore.read_text(encoding="utf-8").splitlines() if ignore.exists() else []
    missing = [line for line in IGNORE_LINES if line not in lines]
    if missing:
        text = "\n".join([*lines, *missing]) + "\n"
        ignore.write_text(text, encoding="utf-8", newline="\n")
    return ignore


def _git_ignores(root: Path, relative: str) -> bool | None:
    """True/False when inside a git work tree; None when there is no git repository (or no git)."""
    git = shutil.which("git")
    if not git:
        return None
    inside = subprocess.run([git, "rev-parse", "--is-inside-work-tree"], cwd=root, capture_output=True, text=True)
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return None
    result = subprocess.run([git, "check-ignore", "-q", relative], cwd=root, capture_output=True)
    return result.returncode == 0


def guard(root: Path, system: str, home: Path | None = None) -> Guard:
    """Prepare ``analysis/.gitignore`` and decide where the credential inventory may be written."""
    outside = (home or Path.home()) / ".modernize" / system / SECRETS_FILE
    if any((root / name).exists() for name in OTHER_VCS):
        return Guard(outside, False, "secrets.other_vcs")
    _ensure_ignore_file(root / "analysis")
    ignored = _git_ignores(root, f"analysis/{system}/{SECRETS_FILE}")
    if ignored is True:
        return Guard(root / "analysis" / system / SECRETS_FILE, True, "secrets.git_ignored")
    if ignored is False:
        return Guard(outside, False, "secrets.git_not_ignored")
    return Guard(outside, False, "secrets.no_git")
