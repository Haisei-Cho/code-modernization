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


def run_cli(*args: str, cwd: Path, path: list[Path] | None = None, stdin: str | None = None) -> Result:
    """Run ``python -m modernize`` in ``cwd``. ``path`` replaces PATH (plus the OS basics), to fake tools."""
    env = _env()
    if path is not None:
        basics = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")] if os.name == "nt" else ["/usr/bin", "/bin"]
        env = {k: v for k, v in env.items() if k.upper() != "PATH"}
        env["PATH"] = os.pathsep.join([*map(str, path), *basics])
    proc = subprocess.run(
        [sys.executable, "-m", "modernize", *args],
        cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", input=stdin,
    )
    return Result(proc.returncode, proc.stdout, proc.stderr)


class FakeTools:
    """A bin directory of fake commands: each one appends its arguments to calls.log and runs a tiny script."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.log = folder / "calls.log"

    def add(self, name: str, *, stdout: str = "", stderr: str = "", code: int = 0, touch: str | None = None) -> None:
        """``touch``: a file the command creates in its working directory (to see where it ran)."""
        if os.name == "nt":
            lines = ["@echo off", f'echo {name} %*>>"{self.log}"']
            lines += [f"echo {line}" for line in stdout.splitlines()]
            lines += [f"echo {line} 1>&2" for line in stderr.splitlines()]
            if touch:
                lines.append(f"type nul > {touch}")
            lines.append(f"exit /b {code}")
            (self.folder / f"{name}.cmd").write_text("\r\n".join(lines) + "\r\n", encoding="utf-8", newline="")
        else:
            lines = ["#!/bin/sh", f'echo "{name} $*" >> "{self.log}"']
            lines += [f"echo '{line}'" for line in stdout.splitlines()]
            lines += [f"echo '{line}' >&2" for line in stderr.splitlines()]
            if touch:
                lines.append(f"touch {touch}")
            lines.append(f"exit {code}")
            target = self.folder / name
            target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
            target.chmod(0o755)

    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


@pytest.fixture
def tools(tmp_path: Path) -> FakeTools:
    return FakeTools(tmp_path / "fakebin")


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
