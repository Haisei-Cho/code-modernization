"""Workspace configuration: ``.modernize/config.json``.

The file is created once by ``/modernize`` (``config init``) with every key written out, so a person can see and
edit the options. Unknown keys are kept; invalid values fall back to the defaults when read.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from modernize import fsutil

CONFIG_PATH = Path(".modernize") / "config.json"

# key in the file -> (allowed values or a type, default)
SCHEMA: dict[str, tuple[tuple[str, ...] | type, object]] = {
    "system": (str, ""),
    "track": (("auto", "transform", "uplift", "reimagine"), "auto"),
    "panel": (("auto", "command", "off"), "auto"),
    "xray": (bool, True),
    "legacyDir": (str, "legacy"),
    "language": (("ja", "en"), "ja"),
    "build": (dict, {}),  # written by `buildenv detect`: where builds run
}


class ConfigError(ValueError):
    def __init__(self, key: str, value: object) -> None:
        super().__init__(f"{key}={value!r}")
        self.key, self.value = key, value


@dataclass(frozen=True)
class Config:
    system: str = ""
    track: str = "auto"
    panel: str = "auto"
    xray: bool = True
    legacy_dir: str = "legacy"
    language: str = "ja"
    build: dict = field(default_factory=dict)


def _valid(key: str, value: object) -> bool:
    allowed, _default = SCHEMA[key]
    if isinstance(allowed, tuple):
        return value in allowed
    if allowed is bool:
        return isinstance(value, bool)
    return isinstance(value, allowed)


def read_raw(root: Path) -> dict:
    """The file's contents as a dict; empty when missing or unreadable."""
    try:
        raw = json.loads((root / CONFIG_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def load(root: Path) -> Config:
    """Read the workspace config; missing, unreadable or invalid values yield the defaults."""
    raw = read_raw(root)
    values = {key: raw[key] if key in raw and _valid(key, raw[key]) else default for key, (_, default) in SCHEMA.items()}
    return Config(
        system=values["system"], track=values["track"], panel=values["panel"], xray=values["xray"],
        legacy_dir=values["legacyDir"], language=values["language"], build=dict(values["build"]),
    )


def parse_value(key: str, text: str) -> object:
    """Turn a value typed on the command line into the stored type; raises ConfigError when it is not allowed."""
    if key not in SCHEMA:
        raise ConfigError(key, text)
    allowed, _default = SCHEMA[key]
    value: object = text
    if allowed is bool:
        lowered = text.lower()
        if lowered not in ("true", "false"):
            raise ConfigError(key, text)
        value = lowered == "true"
    if not _valid(key, value):
        raise ConfigError(key, text)
    return value


def _write(root: Path, data: dict) -> Path:
    path = root / CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        fsutil.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    return path


def init(root: Path, **values: object) -> tuple[Path, bool]:
    """Create the file with every key, or fill in keys an existing file lacks. ``values`` (stored names) are
    applied only where the file has no valid value yet, so a person's choices are never overwritten.
    Returns the path and whether the file was created."""
    created = not (root / CONFIG_PATH).exists()
    data = read_raw(root)
    for key, (_, default) in SCHEMA.items():
        if key in data and _valid(key, data[key]):
            continue
        candidate = values.get(key, default)
        data[key] = candidate if _valid(key, candidate) else default
    return _write(root, data), created


def set_build(root: Path, build: dict) -> Path:
    """Record where builds run (``buildenv detect``), keeping everything else in the file."""
    data = read_raw(root)
    for name, (_, default) in SCHEMA.items():
        data.setdefault(name, default)
    data["build"] = build
    return _write(root, data)


def set_value(root: Path, key: str, text: str) -> Path:
    data = read_raw(root)
    data[key] = parse_value(key, text)
    for name, (_, default) in SCHEMA.items():
        data.setdefault(name, default)
    return _write(root, data)
