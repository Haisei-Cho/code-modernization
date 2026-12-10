"""X-ray reads: when an agent reads a legacy file, what the analysis already knows about it rides along.

The postToolUse hook returns this as ``additionalContext``: the map's callers, callees and data stores, the business
flows through the file, the business rules citing it (narrowed to the lines read when the read was a window), rules a
person disputed, and whether it has been transformed. The model stops re-deriving what earlier stages worked out, and
stops calling code dead that the map knows is reached. Everything comes from files on disk; nothing is guessed.
"""

from __future__ import annotations

import json
from pathlib import Path

from modernize import config as config_mod
from modernize import rules as rules_mod
from modernize import state as state_mod
from modernize import topology as topology_mod

MAX_CHARS = 2000
MAX_ITEMS = 12


def _window(arguments: object) -> tuple[int, int] | None:
    """The line window a read tool was given (view_range / offset+limit / startLine+endLine), if any."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(arguments, dict):
        return None
    view = arguments.get("view_range") or arguments.get("viewRange")
    if isinstance(view, list) and len(view) == 2 and all(isinstance(v, int) for v in view):
        return view[0], (view[1] if view[1] > 0 else 10**9)
    start = arguments.get("startLine") or arguments.get("start_line") or arguments.get("offset")
    end = arguments.get("endLine") or arguments.get("end_line")
    if isinstance(start, int):
        if not isinstance(end, int):
            limit = arguments.get("limit")
            end = start + limit - 1 if isinstance(limit, int) else 10**9
        return start, end
    return None


def _leaf_for(topology: dict, inner: str) -> tuple[str, dict] | None:
    topo = topology_mod.check(topology)
    best = None
    for leaf_id, leaf in topo.leaves.items():
        location = leaf.get("file")
        if not isinstance(location, str):
            continue
        location = location.rstrip("/")
        if inner == location or inner.startswith(location + "/"):
            if best is None or len(location) > len(best[1].get("file", "")):
                best = (leaf_id, leaf)
    return best


def _names(topology: dict, ids: list[str]) -> list[str]:
    topo = topology_mod.check(topology)
    return [str(topo.leaves.get(i, {}).get("name", i)) for i in ids]


def context(root: Path, path: str, arguments: object = None) -> str | None:
    """The x-ray note for a workspace-relative ``path`` that was just read, or None when there is nothing to add."""
    cfg = config_mod.load(root)
    if not cfg.xray:
        return None
    parts = Path(path).parts
    legacy_parts = Path(cfg.legacy_dir).parts
    if len(parts) <= len(legacy_parts) + 1 or tuple(parts[: len(legacy_parts)]) != legacy_parts:
        return None
    system = parts[len(legacy_parts)]
    inner = Path(*parts[len(legacy_parts) + 1:]).as_posix()
    folder = root / state_mod.ANALYSIS_DIR / system
    lines: list[str] = []

    try:
        topology = topology_mod.load(folder)
    except topology_mod.TopologyError:
        topology = None
    if topology is not None and topology_mod.check(topology).ok:
        found = _leaf_for(topology, inner)
        if found:
            leaf_id, leaf = found
            edges = topology.get("edges", [])
            callers = sorted({e["source"] for e in edges if e.get("target") == leaf_id and e.get("kind") in ("call", "dispatch")})
            callees = sorted({e["target"] for e in edges if e.get("source") == leaf_id and e.get("kind") in ("call", "dispatch")})
            reads = sorted({e["target"] for e in edges if e.get("source") == leaf_id and e.get("kind") == "read"})
            writes = sorted({e["target"] for e in edges if e.get("source") == leaf_id and e.get("kind") == "write"})
            lines.append(f"Map node: {leaf.get('name', leaf_id)} ({leaf.get('kind')})")
            if leaf_id in (topology.get("entryPoints") or []):
                lines.append("Entry point: yes")
            if leaf_id in (topology.get("deadEnds") or []):
                lines.append("Dead-end candidate (no inbound edge found by the map)")
            for label, ids in (("Called by", callers), ("Calls", callees), ("Reads", reads), ("Writes", writes)):
                if ids:
                    names = _names(topology, ids)
                    lines.append(f"{label}: " + ", ".join(names[:MAX_ITEMS]) + (" …" if len(names) > MAX_ITEMS else ""))
            flows = [f.get("name") for f in topology.get("flows") or []
                     if any(leaf_id in (s.get("nodes") or []) for s in f.get("steps") or [])]
            if flows:
                lines.append("Business flows: " + ", ".join(str(f) for f in flows[:MAX_ITEMS]))
            if callers and leaf_id not in (topology.get("deadEnds") or []):
                lines.append("Reached from the callers above: do not call it dead.")

    result = rules_mod.load_result(folder)
    if result:
        window = _window(arguments)
        try:
            from modernize import reviews  # noqa: PLC0415 - reviews imports rules

            ledger = reviews.load(folder)
        except Exception:  # noqa: BLE001 - x-ray must never fail a read
            ledger = {}
        citing = []
        for rule_id, rule in rules_mod.numbered(result):
            citation = rules_mod.split_citation(rule.get("source"))
            if not citation or citation[0] != inner:
                continue
            if window and (citation[2] < window[0] or citation[1] > window[1]):
                continue
            verdict = ledger.get(rule_id, {}).get("verdict")
            mark = f" [person: {verdict}]" if verdict in ("wrong", "discuss") else ""
            citing.append(f"{rule_id} {rule.get('priority')} L{citation[1]}-{citation[2]}: {rule.get('name')}{mark}")
        if citing:
            lines.append(("Business rules citing these lines:" if window else "Business rules citing this file:"))
            lines += [f"- {c}" for c in citing[:MAX_ITEMS]] + (["- …"] if len(citing) > MAX_ITEMS else [])
            if any("[person: wrong]" in c for c in citing):
                lines.append("Rules marked wrong by a person are not to be used as a test oracle.")

    notes = _transformed(root, system, inner)
    if notes:
        lines.append(f"Already transformed: see {notes}")

    if not lines:
        return None
    text = f"code-modernization x-ray for {path}:\n" + "\n".join(lines)
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 1] + "…"


def _transformed(root: Path, system: str, inner: str) -> str | None:
    base = root / "modernized" / system
    if not base.is_dir():
        return None
    name = Path(inner).name
    for notes in sorted(base.rglob("TRANSFORMATION_NOTES.md"))[:200]:
        try:
            text = notes.read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            continue
        if inner in text or name in text:
            return notes.relative_to(root).as_posix()
    return None


def misplaced(root: Path, raw_path: str) -> str | None:
    """A read that missed because a path cited relative to the legacy root was taken from the workspace root."""
    cfg = config_mod.load(root)
    candidate = Path(raw_path)
    if candidate.is_absolute():
        try:
            candidate = candidate.resolve().relative_to(root.resolve())
        except (ValueError, OSError):
            return None
    if (root / candidate).exists() or not candidate.parts or candidate.parts[0] in (cfg.legacy_dir, state_mod.ANALYSIS_DIR):
        return None
    legacy = root / cfg.legacy_dir
    try:
        systems = sorted(p.name for p in legacy.iterdir() if p.is_dir())
    except OSError:
        return None
    hits = [f"{cfg.legacy_dir}/{s}/{candidate.as_posix()}" for s in systems if (legacy / s / candidate).is_file()]
    if not hits:
        return None
    return (f"code-modernization: {candidate.as_posix()} is not at the workspace root; citations are relative to the "
            f"legacy root. The file is at: " + ", ".join(hits[:3]))
