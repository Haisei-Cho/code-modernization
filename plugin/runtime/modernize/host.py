"""Which Copilot the runtime is answering for, and how a command is written there.

Copilot CLI and VS Code both run a plugin skill as ``/<plugin>:<skill>`` (``/code-modernization:modernize-status``),
so every command the runtime prints carries the plugin's name and can be pasted as it is. Skills still pass ``--host``
so the runtime knows where it is answering.
"""

from __future__ import annotations

import os

PLUGIN_NAME = "code-modernization"
HOSTS = ("cli", "vscode")
DEFAULT = "cli"
ENV = "MODERNIZE_HOST"


def resolve(value: str | None) -> str:
    """The host from the ``--host`` option, else the ``MODERNIZE_HOST`` environment variable, else Copilot CLI."""
    for candidate in (value, os.environ.get(ENV)):
        if candidate in HOSTS:
            return candidate
    return DEFAULT


def command(host: str, skill: str, *args: str) -> str:
    """The exact command line a person types in ``host`` to run ``skill`` with ``args``."""
    return " ".join([f"/{PLUGIN_NAME}:{skill}", *args])
