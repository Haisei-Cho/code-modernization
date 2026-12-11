"""The launchers in plugin/bin: find a Python >= 3.14, or explain in Japanese what is missing."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from conftest import run_launcher, shell_launchers

LAUNCHERS = shell_launchers()
IDS = [launcher[0] for launcher in LAUNCHERS]


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_runs_status_in_japanese(launcher, workspace):
    result = run_launcher(launcher, "status", cwd=workspace.root)

    assert result.code == 0, result.err
    assert "**次のコマンド:** `/code-modernization:modernize`" in result.out


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_passes_arguments_through(launcher, workspace):
    workspace.system("billing", "INTENT.md")

    result = run_launcher(launcher, "status", "billing", "--json", cwd=workspace.root)

    assert result.code == 0, result.err
    assert result.json()["next"]["command"] == "/code-modernization:modernize-preflight billing"


def _isolated_env(fake_dir: Path, shell: str) -> dict[str, str]:
    """An environment whose PATH has only the shell, the OS basics and ``fake_dir`` (no real Python)."""
    keep = [str(fake_dir), str(Path(shutil.which(shell)).parent)]
    if os.name == "nt":
        keep.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32"))
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PATH", "PYTHONPATH", "VIRTUAL_ENV")}
    env["PATH"] = os.pathsep.join(keep)
    return env


def _command(folder: Path, name: str, sh_body: str, cmd_body: str) -> None:
    """Put a fake command ``name`` in ``folder``: a .cmd file for PowerShell runs, an sh script for sh runs.

    Only one form is written per folder, because PowerShell 7 also resolves extensionless files on PATH.
    """
    if folder.name == "fakebin-pwsh":
        (folder / f"{name}.cmd").write_text("@echo off\r\n" + cmd_body + "\r\n", encoding="utf-8", newline="")
    else:
        (folder / name).write_text("#!/bin/sh\n" + sh_body + "\n", encoding="utf-8", newline="\n")
        (folder / name).chmod(0o755)


@pytest.fixture
def fakebin(tmp_path, launcher):
    """A bin directory whose ``python`` fails the version check, like Python 3.13 or the Windows Store stub."""
    folder = tmp_path / ("fakebin-pwsh" if launcher[0] != "sh" else "fakebin-sh")
    folder.mkdir()
    _command(folder, "python", "exit 1", "exit /b 1")
    return folder


def _run_isolated(launcher, fakebin, workspace, *args):
    shell = shutil.which(launcher[0])
    if launcher[0] == "sh" and Path(shell).parent.joinpath("python3").exists():
        pytest.skip("this sh lives next to a real python3")
    return run_launcher([shell, *launcher[1:]], *args, cwd=workspace.root, env=_isolated_env(fakebin, launcher[0]))


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_rejects_old_python_and_explains_in_japanese(launcher, workspace, fakebin):
    result = _run_isolated(launcher, fakebin, workspace, "status")

    assert result.code == 3
    assert "Python 3.14 以上が見つかりません" in result.err
    assert "uv python install 3.14" in result.err


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_finds_a_versioned_python_command(launcher, workspace, fakebin):
    real = sys.executable
    _command(fakebin, "python3.14", f'exec "{real}" "$@"', f'"{real}" %*')

    result = _run_isolated(launcher, fakebin, workspace, "status")

    assert result.code == 0, result.err
    assert "次のコマンド" in result.out


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_finds_a_uv_managed_python(launcher, workspace, fakebin):
    real = sys.executable
    # `uv python find` prints the interpreter path; the launcher must never let it download one.
    _command(fakebin, "uv", f'[ "$UV_PYTHON_DOWNLOADS" = never ] || exit 9\necho "{real}"',
             f'if not "%UV_PYTHON_DOWNLOADS%"=="never" exit /b 9\r\necho {real}')

    result = _run_isolated(launcher, fakebin, workspace, "status")

    assert result.code == 0, result.err
    assert "次のコマンド" in result.out
