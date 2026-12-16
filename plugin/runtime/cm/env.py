"""The values behind the environment variable names that the configuration uses.

The configuration, AGENTS.md and the evidence hold only the *names* of secrets (``{"env": "DB_PASSWORD"}``). The values
come from the process environment or from ``.env`` in the Home, which ``cm init`` keeps out of git. A variable that the
process already has wins over the file. Registered commands (reset, test, start ...) run with a filtered environment:
besides the system's own variables they receive only the names in ``.env`` and the names the configuration uses.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .core import CONFIG, Problem, inside, read

FILE = Path(".env")
EXAMPLE = Path(".env.example")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_from_file: set[str] = set()  # names whose value this process took from .env
passed: set[str] = set()  # names a registered command receives besides the system's own variables


def parse(text: str) -> tuple[dict[str, str], list[int]]:
    """``NAME=value`` lines (``export`` and quotes allowed, ``#`` starts a comment). Returns the values and the numbers
    of the lines that are not of that form."""
    values: dict[str, str] = {}
    bad: list[int] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not NAME.fullmatch(name):
            bad.append(number)
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[name] = value
    return values, bad


def names(cfg: object) -> list[str]:
    """Every environment variable name the configuration refers to, in order of appearance."""
    found: list[str] = []

    def walk(value: object) -> None:
        if isinstance(value, dict):
            if set(value) == {"env"} and isinstance(value["env"], str):
                if value["env"] not in found:
                    found.append(value["env"])
                return
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(cfg)
    return found


def load(home: Path) -> list[int]:
    """Read the Home's ``.env`` into this process. Safe to call again (a long-running page sees the file change).
    Returns the numbers of the lines that could not be read."""
    path = inside(home, FILE)
    try:
        text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    except OSError:
        text = ""
    values, bad = parse(text)
    for name in list(_from_file - set(values)):
        os.environ.pop(name, None)
        _from_file.discard(name)
    for name, value in values.items():
        if name in os.environ and name not in _from_file:
            continue  # the process's own value wins
        os.environ[name] = value
        _from_file.add(name)
    try:
        cfg = read(inside(home, CONFIG))
    except Problem:
        cfg = None
    passed.clear()
    passed.update(values)
    passed.update(names(cfg))
    return bad


def source(name: str) -> str | None:
    """Where a name's value comes from: ``.env``, the process environment, or nowhere (unset or empty)."""
    if not os.environ.get(name):
        return None
    return ".env" if name in _from_file else "環境変数"


def example(cfg: dict) -> str:
    """The lines of ``.env.example``: every name the configuration uses, without values."""
    rows = ["# 値は .env に書きます（.env は Git に登録されません）。このファイルには名前だけを置きます。"]
    return "\n".join(rows + [f"{name}=" for name in names(cfg)])
