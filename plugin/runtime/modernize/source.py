"""Where a system's code lives: ``<legacyDir>/<system>``, a copy or a link to where it really is.

Nothing is ever copied: ``--source`` makes a link (a junction on Windows, which needs no special rights), so a huge
repository stays where it is. An existing ``<legacyDir>/<system>`` is never replaced.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class SourceError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


@dataclass(frozen=True)
class Location:
    path: Path  # <legacyDir>/<system>
    target: Path | None  # where a link points; None for a plain directory
    created: bool


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def describe(path: Path) -> Location | None:
    if _is_link(path):
        return Location(path, Path(os.path.realpath(path)), False)
    if path.is_dir():
        return Location(path, None, False)
    return None


def _forbidden(source: Path) -> bool:
    home = Path.home().resolve()
    return source == Path(source.anchor) or source == home


def _make_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        import _winapi  # noqa: PLC0415 - Windows only

        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def link(root: Path, legacy_dir: str, system: str, source: Path) -> Location:
    """Point ``<legacyDir>/<system>`` at ``source``. Raises SourceError when that is not safe or not possible."""
    source = (root / source).resolve() if not source.is_absolute() else source.resolve()
    if not source.is_dir():
        raise SourceError("source.error.not_dir", path=str(source))
    if _forbidden(source):
        raise SourceError("source.error.too_wide", path=str(source))
    path = root / legacy_dir / system
    existing = describe(path)
    if existing is not None:
        if existing.target is not None and existing.target == source:
            return existing
        where = str(existing.target) if existing.target else str(path)
        raise SourceError("source.error.exists", path=str(path), where=where)
    if path.exists():
        raise SourceError("source.error.exists", path=str(path), where=str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _make_link(path, source)
    except OSError as error:
        raise SourceError("source.error.link_failed", path=str(path), error=str(error)) from error
    return Location(path, source, True)
