"""Shared test helpers: fixture workspaces and running the runtime the way users do."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugin"
RUNTIME = PLUGIN / "runtime"


class Workspace:
    """A throwaway modernization workspace built up file by file."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def file(self, relative: str, content: str = "") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        return path

    def config(self, **values: object) -> Path:
        return self.file(".modernize/config.json", json.dumps(values))

    def system(self, name: str, *artifacts: str) -> None:
        """Create analysis/<name>/ holding the given artifacts (empty files)."""
        (self.root / "analysis" / name).mkdir(parents=True, exist_ok=True)
        for artifact in artifacts:
            self.file(f"analysis/{name}/{artifact}", f"# {artifact}\n")


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    root = tmp_path / "ws"
    root.mkdir()
    return Workspace(root)


@dataclass
class Result:
    code: int
    out: str
    err: str

    def json(self):
        return json.loads(self.out)


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(RUNTIME)
    env["PYTHONUTF8"] = "1"
    return env


def run_cli(*args: str, cwd: Path) -> Result:
    """Run ``python -m modernize`` in ``cwd``."""
    proc = subprocess.run(
        [sys.executable, "-m", "modernize", *args],
        cwd=cwd, env=_env(), capture_output=True, text=True, encoding="utf-8",
    )
    return Result(proc.returncode, proc.stdout, proc.stderr)


def shell_launchers() -> list[list[str]]:
    """Commands that start the launchers available on this machine."""
    found = []
    for shell in ("pwsh", "powershell"):
        if shutil.which(shell):
            found.append([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(PLUGIN / "bin" / "modernize.ps1")])
            break
    if shutil.which("sh"):
        found.append(["sh", str(PLUGIN / "bin" / "modernize")])
    return found


def run_launcher(launcher: list[str], *args: str, cwd: Path, env: dict[str, str] | None = None) -> Result:
    proc = subprocess.run(
        [*launcher, *args], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
    )
    return Result(proc.returncode, proc.stdout, proc.stderr)
