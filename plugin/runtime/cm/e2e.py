"""``cm e2e``: the baselines as end-to-end tests of the new system that run without the plugin (ADR 0025).

A test sends a feature's scenarios to the new system and compares what comes back with what the legacy system answered,
with the very code ``cm verify`` compares with: that code is copied into the suite, not written again."""

from __future__ import annotations

import shutil
from pathlib import Path

from . import features, flow, packs
from .core import digest, inside, read, require, save, write_text

FOLDER = Path("e2e")
RUNTIME = Path(__file__).resolve().parents[1]
MODULES = ("__init__", "core", "env", "observe", "packs", "progress", "project")  # observe and what it imports
MARK = "suite.json"
KEPT = ("id", "side", "path", "url", "testOnly", "startTimeout")
COMMANDS = ("start", "reset", "observe", "batch")


def _bodies(value) -> list[dict]:
    """Every recorded body an observation refers to."""
    if isinstance(value, dict):
        return [value] if set(value) == {"file", "sha", "lines"} else [x for v in value.values() for x in _bodies(v)]
    return [x for v in value for x in _bodies(v)] if isinstance(value, list) else []


def _recorded(base: Path, before: dict) -> dict[str, bytes]:
    """The bodies of the baseline, as they were recorded."""
    found = {}
    for scenario in before["observed"].values():
        for ref in _bodies(scenario["steps"]):  # not ``data``: its shape is the system's own
            path = inside(base / "observed", ref["file"])
            require(path.is_file(), f"{before['feature']}: 記録した応答の本文がありません（{ref['file']}）。`cm baseline {before['feature']} --restart` で取り直してください。")
            found[ref["file"]] = path.read_bytes()
            require(digest(found[ref["file"]]) == ref["sha"], f"{before['feature']}: 記録した応答の本文が変更されています（{ref['file']}）。")
    return found


def _accepted(base: Path) -> list[dict]:
    """The differences a person accepted (G3) in the last comparison: the tests expect them."""
    result = read(base / flow.RESULT)
    return result["differences"] if flow.acceptance(base, result) else []


def export(home: Path, cfg: dict, ids: list[str] | None = None) -> dict:
    """Write the suite, with the cases of every confirmed feature whose baseline holds (or of ``ids`` only: the other
    cases stay). A feature whose baseline no longer holds loses its cases: they would expect the wrong thing."""
    out = inside(home, FOLDER)
    require(not out.exists() or inside(out, MARK).is_file(), f"{FOLDER} フォルダは、cm e2e が作ったものではありません。名前を変えるか、別の場所へ移してください。")
    g = features.graph(home)
    chosen = [flow.feature(home, i) for i in ids] if ids else features.active(features.load(home))
    ready, skipped = [], {}
    for f in chosen:
        base = flow.folder(home, f["id"])
        before = read(base / flow.BASELINE)
        problem = flow.baseline_problem(home, g, f, before)
        if problem:
            require(not ids, f"{f['id']}: {problem}。")
            if before:
                skipped[f["id"]] = problem
            continue
        items, _ = flow.scenarios(home, cfg, f)
        case = {"feature": f["id"], "name": f["name"], "baseline": before["time"], "scenarios": items, "expected": before["observed"],
                "accepted": _accepted(base)}
        ready.append((f["id"], case, _recorded(base, before)))
    require(ready, "使用できるベースラインのある機能がありません。先に modernize-baseline を実行してください。")

    active = packs.resolve(home, cfg)
    suite = {"system": cfg["system"], "packs": [{"id": p["id"], "normalize": p["normalize"]} for p in active if p.get("normalize")],
             "components": [{**{k: c[k] for k in KEPT if k in c}, "commands": {k: v for k, v in (c.get("commands") or {}).items() if k in COMMANDS}}
                            for c in cfg["components"] if c["side"] == "target"]}
    save(inside(out, MARK), suite)
    write_text(inside(out, ".gitignore"), "/out/\n__pycache__/\n")
    for name in ("test_baseline.py", "README.md"):
        write_text(inside(out, name), (RUNTIME / "e2e" / name).read_text(encoding="utf-8"))
    for name in (*(f"cm/{m}.py" for m in MODULES), "probe/browser_probe.py"):
        write_text(inside(out, "runtime/" + name), (RUNTIME / name).read_text(encoding="utf-8"))
    for old in inside(out, "cases").glob("*/case.json"):
        if not ids or old.parent.name in ids:
            shutil.rmtree(inside(out, f"cases/{old.parent.name}"))
    for fid, case, bodies in ready:
        for name, raw in bodies.items():
            path = inside(out, f"cases/{fid}/observed/{name}")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        save(inside(out, f"cases/{fid}/case.json"), case)
    kinds: dict[str, int] = {}
    for _, case, _ in ready:
        for s in case["scenarios"]:
            kinds[s.get("kind", "http")] = kinds.get(s.get("kind", "http"), 0) + 1
    return {"folder": FOLDER.as_posix(), "features": len(ready), "scenarios": kinds, **({"skipped": skipped} if skipped else {}),
            "next": f"python {FOLDER.as_posix()}/test_baseline.py"}
