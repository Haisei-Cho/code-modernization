"""User-facing text. Every string shown to a person comes from a catalog in ``i18n/``."""

from __future__ import annotations

import json
from functools import cache
from importlib import resources

DEFAULT_LANGUAGE = "ja"


@cache
def _catalog(language: str) -> dict[str, str]:
    try:
        text = resources.files(__package__).joinpath("i18n", f"{language}.json").read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        if language == DEFAULT_LANGUAGE:
            raise
        return _catalog(DEFAULT_LANGUAGE)
    return json.loads(text)


def t(language: str, key: str, /, **values: object) -> str:
    """Look up ``key`` in the catalog for ``language`` (falling back to Japanese) and fill in ``values``."""
    template = _catalog(language).get(key)
    if template is None:
        template = _catalog(DEFAULT_LANGUAGE)[key]
    return template.format(**values)
