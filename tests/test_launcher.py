"""The launchers in plugin/bin: find a Python >= 3.14, or explain in Japanese what is missing."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from conftest import run_launcher, shell_launchers

LAUNCHERS = shell_launchers()
IDS = [launcher[0] for launcher in LAUNCHERS]


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_runs_status_in_japanese(launcher, workspace):
    result = run_launcher(launcher, "status", cwd=workspace.root)

    assert result.code == 0, result.err
    assert "**次のコマンド:** `/modernize`" in result.out


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_passes_arguments_through(launcher, workspace):
    workspace.system("billing", "INTENT.md")

    result = run_launcher(launcher, "status", "billing", "--json", cwd=workspace.root)

    assert result.code == 0, result.err
    assert result.json()["next"]["command"] == "/modernize-preflight billing"


def _path_without_python(fake_dir: Path, shell: str) -> dict[str, str]:
    """An environment whose PATH has the shell and a fake, too-old ``python`` but no real Python."""
    keep = [str(fake_dir), str(Path(shutil.which(shell)).parent)]
    if os.name == "nt":
        keep.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32"))
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("PATH", "PYTHONPATH", "VIRTUAL_ENV")}
    env["PATH"] = os.pathsep.join(keep)
    return env


@pytest.mark.parametrize("launcher", LAUNCHERS, ids=IDS)
def test_launcher_rejects_old_python_and_explains_in_japanese(launcher, workspace, tmp_path):
    fake = tmp_path / "fakebin"
    fake.mkdir()
    # A "python" that fails the version check, like Python 3.13 or the Windows Store stub.
    (fake / "python").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    (fake / "python").chmod(0o755)
    (fake / "python.cmd").write_text("@exit /b 1\r\n", encoding="utf-8")
    shell = shutil.which(launcher[0])
    if launcher[0] == "sh" and Path(shell).parent.joinpath("python3").exists():
        pytest.skip("this sh lives next to a real python3")

    result = run_launcher([shell, *launcher[1:]], "status", cwd=workspace.root, env=_path_without_python(fake, launcher[0]))

    assert result.code == 3
    assert "Python 3.14 以上が見つかりません" in result.err
