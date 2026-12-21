"""A first look at the system, from what is on disk: size, the entries and modules, what many features share."""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from . import features, packs
from .core import SKIP_DIRS, inside, linked, now, save

TEXT = {".java", ".xml", ".jsp", ".properties", ".js", ".ts", ".tsx", ".css", ".html", ".htm", ".sql", ".py", ".cs", ".cbl", ".cob",
        ".cpy", ".c", ".h", ".cpp", ".go", ".rs", ".rb", ".php", ".pl", ".kt", ".scala", ".gradle", ".yml", ".yaml", ".json", ".md",
        ".txt", ".sh", ".bat", ".tag", ".tld", ".xhtml", ".vm", ".ftl", ".jsf", ".dtd", ".xsd", ".csv", ".jcl", ".sqlj"}
MAX_BYTES = 2_000_000


def size(root: Path) -> dict:
    files, lines = Counter(), Counter()
    for current, dirs, names in os.walk(root, followlinks=False):
        base = Path(current)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and d != "target" and not linked(base / d))
        for name in names:
            path = base / name
            ext = path.suffix.lower() or "(なし)"
            if ext not in TEXT or linked(path):
                continue
            try:
                if path.stat().st_size > MAX_BYTES:
                    continue
                data = path.read_bytes()
            except OSError:
                continue
            if b"\0" in data:
                continue
            files[ext] += 1
            lines[ext] += data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
    top = [{"ext": e, "files": files[e], "lines": lines[e]} for e, _ in lines.most_common(8)]
    return {"files": sum(files.values()), "lines": sum(lines.values()), "languages": top}


def assess(home: Path, cfg: dict) -> dict:
    g = features.graph(home)
    comps = []
    for c in cfg["components"]:
        root = inside(home, c["path"])
        comps.append({"id": c["id"], "side": c["side"], "path": c["path"], **(size(root) if root.is_dir() else {"files": 0, "lines": 0, "languages": []})})
    alias = {e["from"]: e["to"] for e in g["edges"] if e["kind"] == features.INHERIT}  # a class's ID for code it inherits

    def code(node: str) -> str:  # where the code is written
        seen = set()
        while node in alias and node not in seen:
            seen.add(node)
            node = alias[node]
        return node

    fan_in = Counter(code(e["to"]) for e in g["edges"] if e["kind"] in features.FOLLOW and e["kind"] != features.INHERIT)
    hotspots = [{"module": m, "dependents": n} for m, n in fan_in.most_common(10) if n > 1]
    shared: dict = {}
    try:
        doc = features.load(home)
        shared = {m: ids for m, ids in features.shared(g, doc).items()}
        total = len(features.active(doc))
    except Exception:  # no inventory yet: the numbers below are about the code only
        total = 0
    data = {"time": now(), "components": comps, "entries": len(g["entries"]), "rules": len(g["rules"]), "edges": len(g["edges"]),
            "modules": len({e["from"] for e in g["edges"]} | {e["to"] for e in g["edges"] if not e["to"].startswith(("db:", "file:", "queue:", "service:"))}),
            "resources": sorted({e["to"] for e in g["edges"] if e["to"].startswith(("db:", "file:", "queue:", "service:"))}),
            "hotspots": hotspots, "shared": [{"module": m, "features": ids} for m, ids in list(shared.items())[:10]],
            "features": total, "gaps": g["gaps"], "packs": [p["id"] for p in packs.resolve(home, cfg)], "map": features.health(g)}
    save(inside(home, "analysis/assessment.json"), data)
    return data
