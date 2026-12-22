"""The permissions a class checks before it does its work. Standard library only.

A call to a method named as a check (``hasPrivilege``, ``isUserInRole``, ``hasRole``, ``checkPermission`` ...) with a
name written in it (``hasPrivilege(info, "_billing", "r", null)``) says the class is part of what that permission
guards: the core takes such names as one sign of the 業務 a feature belongs to, a proposal and never a decision. The
first literal of two characters or more is the name (``"r"``, ``"w"`` are rights, not names), or several names with
commas between them.
"""

from __future__ import annotations

import re

CHECK = re.compile(r"\b(?:hasPrivilege|hasPermission|checkPermission|checkPrivilege|isUserInRole|hasRole|hasAnyRole|hasAuthority|"
                   r"hasAnyAuthority|isGranted|isAuthorized|isAllowed|checkAccess|canAccess|checkAuthority)\s*\(")
LITERAL = re.compile(r'"((?:[^"\\]|\\.){2,60})"')
COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
PER_FILE = 20  # names kept per file


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def read(java: dict[str, str]) -> list[dict]:
    """``guard`` labels: one per name a file checks, at its first line."""
    labels: list[dict] = []
    for rel, text in java.items():
        if not CHECK.search(text):
            continue
        code = COMMENT.sub(_blank, text)
        seen: dict[str, int] = {}
        for m in CHECK.finditer(code):
            depth, end = 1, m.end()
            while end < len(code) and depth and end - m.end() < 400:
                depth += {"(": 1, ")": -1}.get(code[end], 0)
                end += 1
            lit = LITERAL.search(code, m.end(), end)
            for name in re.split(r"\s*[,;|]\s*", lit.group(1).strip()) if lit else ():
                if name and not re.search(r"\s", name) and name not in seen and len(seen) < PER_FILE:
                    seen[name] = code.count("\n", 0, m.start()) + 1
        labels += [{"module": rel, "text": name, "kind": "guard", "path": rel, "line": line} for name, line in seen.items()]
    return labels
