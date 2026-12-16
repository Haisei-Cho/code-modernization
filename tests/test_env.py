""".env in the Home: the values behind the names that the configuration uses, and the commands that receive them."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from cm import env, observe


def test_parse_reads_name_value_lines_and_points_at_the_rest():
    values, bad = env.parse("# 説明\nA=1\nexport B='two words'\nC=\"x # y\"\nD=plain # note\nnot a line\n=nothing\n")
    assert values == {"A": "1", "B": "two words", "C": "x # y", "D": "plain"} and bad == [6, 7]


def test_the_process_wins_and_a_name_taken_out_of_the_file_goes(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CM_TEST_OWN", "from-process")
    (tmp_path / ".env").write_text("CM_TEST_OWN=from-file\nCM_TEST_FILE=1\n", encoding="utf-8")
    assert env.load(tmp_path) == []
    assert os.environ["CM_TEST_OWN"] == "from-process" and env.source("CM_TEST_OWN") == "環境変数"
    assert os.environ["CM_TEST_FILE"] == "1" and env.source("CM_TEST_FILE") == ".env"
    (tmp_path / ".env").write_text("CM_TEST_OWN=from-file\n", encoding="utf-8")
    env.load(tmp_path)  # the page keeps running while the file changes
    assert "CM_TEST_FILE" not in os.environ and env.source("CM_TEST_FILE") is None and os.environ["CM_TEST_OWN"] == "from-process"


def test_a_registered_command_receives_the_files_names_and_the_configurations_names_only(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CM_TEST_UNRELATED", "secret-of-someone-else")
    monkeypatch.setenv("CM_TEST_DECLARED", "from-process")
    (tmp_path / ".modernize").mkdir()
    (tmp_path / ".modernize/config.json").write_text(json.dumps({"database": {"password": {"env": "CM_TEST_DECLARED"}}}), encoding="utf-8")
    (tmp_path / ".env").write_text("CM_TEST_DB=jdbc:x\n", encoding="utf-8")
    env.load(tmp_path)
    show = "import json, os; print(json.dumps({k: os.environ.get(k) for k in ('CM_TEST_DB', 'CM_TEST_DECLARED', 'CM_TEST_UNRELATED')}))"
    comp = {"id": "old", "path": ".", "commands": {"reset": [sys.executable, "-c", show]}}
    proc = observe.run_process(tmp_path, comp, comp["commands"]["reset"], "reset")
    seen = json.loads(proc.stdout)
    assert seen == {"CM_TEST_DB": "jdbc:x", "CM_TEST_DECLARED": "from-process", "CM_TEST_UNRELATED": None}
