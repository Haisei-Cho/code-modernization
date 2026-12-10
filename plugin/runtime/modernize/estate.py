"""The map the dashboard draws: topology.json when the map step has run, otherwise one read off the legacy tree.

Without a topology, the tiles are one per build module where the tree has build files (Maven, Gradle, npm, .NET,
Python, Go, Cargo, Composer…), one per source file for a small tree without them, and one per directory for a large
one. Every leaf carries a ``file`` location (relative to the legacy tree) so activity on a path can be matched to the
tile that contains it.
"""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path, PurePosixPath

from modernize import scan as scan_mod
from modernize import topology as topology_mod

MODULE_MANIFESTS = {"pom.xml", "build.gradle", "build.gradle.kts", "package.json", "pyproject.toml", "setup.py",
                    "go.mod", "Cargo.toml", "composer.json", "Gemfile"}
MODULE_SUFFIXES = (".csproj", ".vbproj", ".fsproj")
FILE_TILES_MAX = 400


def _is_manifest(name: str) -> bool:
    return name in MODULE_MANIFESTS or name.endswith(MODULE_SUFFIXES)


def _sources(tree: Path) -> list[tuple[str, int]]:
    out = []
    for path, _language in scan_mod.source_files(tree):
        data = scan_mod.read_head(path)
        if data is not None:
            out.append((path.relative_to(tree).as_posix(), data.count(b"\n")))
    return out


def _module_dirs(tree: Path) -> list[str]:
    dirs = []
    for current, subdirs, names in os.walk(tree, followlinks=False):
        subdirs[:] = sorted(d for d in subdirs if d not in scan_mod.SKIP_DIRS)
        if any(_is_manifest(n) for n in names):
            dirs.append(Path(current).relative_to(tree).as_posix())
    # Keep the innermost modules: a directory whose manifest only aggregates nested modules is not a tile itself.
    leaves = [d for d in dirs if not any(o != d and (d == "." or o.startswith(d + "/")) for o in dirs)]
    return sorted(leaves)


def _owner(path: str, modules: list[str]) -> str | None:
    best = None
    for module in modules:
        if module == "." or path == module or path.startswith(module + "/"):
            if best is None or len(module) > len(best):
                best = module
    return best


def _tree(system: str, groups: dict[str, list[dict]]) -> dict:
    children = []
    for group in sorted(groups):
        leaves = sorted(groups[group], key=lambda n: n["id"])
        name = system if group == "." else group
        children.append({"id": f"dom:{group}", "name": name, "kind": "domain", "children": leaves})
    return {"system": system, "root": {"id": "sys", "name": system, "kind": "system", "children": children},
            "edges": [], "entryPoints": [], "deadEnds": []}


def from_tree(tree: Path, system: str) -> dict:
    sources = _sources(tree)
    modules = _module_dirs(tree)
    if len(modules) > 1 or (modules and modules != ["."]):
        lines: dict[str, int] = defaultdict(int)
        for path, count in sources:
            owner = _owner(path, modules)
            if owner:
                lines[owner] += count
        groups: dict[str, list[dict]] = defaultdict(list)
        for module in modules:
            parts = PurePosixPath(module).parts
            group = parts[0] if len(parts) > 1 else "."
            groups[group].append({"id": module, "name": PurePosixPath(module).name or system, "kind": "module",
                                  "loc": lines.get(module, 0), "file": module})
        return {**_tree(system, groups), "mode": "modules"}
    if len(sources) <= FILE_TILES_MAX:
        groups = defaultdict(list)
        for path, count in sources:
            parent = str(PurePosixPath(path).parent)
            groups[parent].append({"id": path, "name": PurePosixPath(path).name, "kind": "module", "loc": count,
                                   "file": path})
        return {**_tree(system, groups), "mode": "files"}
    lines = defaultdict(int)
    for path, count in sources:
        parts = PurePosixPath(path).parts
        lines["/".join(parts[:2]) if len(parts) > 2 else (parts[0] if len(parts) > 1 else ".")] += count
    groups = defaultdict(list)
    for directory, count in lines.items():
        group = directory.split("/", 1)[0]
        groups[group].append({"id": directory, "name": directory.rsplit("/", 1)[-1], "kind": "module", "loc": count,
                              "file": directory})
    return {**_tree(system, groups), "mode": "directories"}


def load(analysis: Path, tree: Path, system: str) -> dict:
    """topology.json when it is there and passes the check; otherwise the map read off the tree."""
    try:
        data = topology_mod.load(analysis)
        if topology_mod.check(data).ok:
            return {**data, "mode": "topology"}
    except topology_mod.TopologyError:
        pass
    if not tree.is_dir():
        return {**_tree(system, {}), "mode": "empty"}
    return from_tree(tree, system)


def locate(estate: dict, legacy_prefix: str, path: str) -> str | None:
    """The leaf a workspace-relative ``path`` belongs to: its own file, or the deepest leaf location above it."""
    if not path.startswith(legacy_prefix + "/"):
        return None
    inner = path[len(legacy_prefix) + 1:]
    best, best_len = None, -1
    stack = [estate.get("root", {})]
    while stack:
        node = stack.pop()
        for child in node.get("children", []) or []:
            if child.get("children") is not None and child.get("kind") in ("system", "domain"):
                stack.append(child)
                continue
            location = child.get("file")
            if not isinstance(location, str):
                continue
            location = location.rstrip("/")
            if location in (".", "") or inner == location or inner.startswith(location + "/"):
                length = 0 if location in (".", "") else len(location)
                if length > best_len:
                    best, best_len = child.get("id"), length
    return best
