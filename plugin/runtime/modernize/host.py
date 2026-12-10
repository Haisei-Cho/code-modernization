"""Which Copilot the runtime is answering for, and how a command is written there.

The same skill is typed differently in Copilot CLI (``/modernize-status``) and in VS Code, where plugin skills
carry the plugin's name. Skills pass ``--host`` so every command the runtime prints can be pasted as it is.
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
    head = f"/{PLUGIN_NAME}:{skill}" if host == "vscode" else f"/{skill}"
    return " ".join([head, *args])
