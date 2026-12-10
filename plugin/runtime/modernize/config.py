"""Workspace configuration: ``.modernize/config.json``."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

CONFIG_PATH = Path(".modernize") / "config.json"


@dataclass(frozen=True)
class Config:
    system: str = ""
    track: str = "auto"
    panel: str = "auto"
    xray: bool = True
    legacy_dir: str = "legacy"
    language: str = "ja"


def load(root: Path) -> Config:
    """Read the workspace config; a missing or unreadable file yields the defaults."""
    try:
        raw = json.loads((root / CONFIG_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Config()
    if not isinstance(raw, dict):
        return Config()
    default = Config()

    def pick(key: str, kind: type, fallback):
        value = raw.get(key, fallback)
        return value if isinstance(value, kind) else fallback

    return Config(
        system=pick("system", str, default.system),
        track=pick("track", str, default.track),
        panel=pick("panel", str, default.panel),
        xray=pick("xray", bool, default.xray),
        legacy_dir=pick("legacyDir", str, default.legacy_dir),
        language=pick("language", str, default.language),
    )
