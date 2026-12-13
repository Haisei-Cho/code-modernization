"""The feature inventory. Modules per feature are computed from the evidence graph, never stored."""

from __future__ import annotations

from pathlib import Path

from . import core, sources
from .core import EVIDENCE, FEATURES, Problem, digest, identifier, inside, read, require, save

STATUSES = ("proposed", "confirmed", "excluded")
LEVELS = ("triple", "document", "code", "runtime")  # which of document / code / running system back the feature
FOLLOW = ("call", "dispatch", "render", "include", "forward")  # edges that carry a feature into more modules
DATA = ("read", "write")


def graph(home: Path) -> dict:
    """Merge every evidence file (detector output and validated agent reports) into one graph."""
    entries: dict[str, dict] = {}
    rules: dict[str, dict] = {}
    edges: list[dict] = []
    gaps: list[str] = []
    seen: set[tuple] = set()
    folder = inside(home, EVIDENCE)
    for file in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data = read(file)
        for e in data.get("entries", []):
            entries.setdefault(e["id"], e)
        for r in data.get("rules", []):
            rules.setdefault(r["id"], r)
        for e in data.get("edges", []):
            key = (e["from"], e["to"], e["kind"])
            if key not in seen:
                seen.add(key)
                edges.append(e)
        gaps += data.get("gaps", [])
    return {"entries": entries, "rules": rules, "edges": edges, "gaps": sorted(set(gaps))}


def closure(g: dict, entry_ids: list[str]) -> tuple[list[str], list[str]]:
    """Modules reached from the entries through call-like edges, and the data resources they read or write."""
    out: dict[str, list[str]] = {}
    data: dict[str, list[str]] = {}
    for e in g["edges"]:
        (out if e["kind"] in FOLLOW else data).setdefault(e["from"], []).append(e["to"])
    seen: list[str] = []
    stack = [g["entries"][i]["module"] for i in reversed(entry_ids) if i in g["entries"]]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.append(node)
        stack.extend(reversed(out.get(node, [])))
    resources = sorted({r for n in seen for r in data.get(n, []) if core.is_resource(r)})
    return sorted(seen), resources


def needs(g: dict, feature: dict) -> dict:
    modules, resources = closure(g, list(feature.get("entries", [])))
    return {"modules": modules, "resources": resources}


def fingerprint(g: dict, feature: dict) -> str:
    """Changes when this feature's own entries or the modules it needs change, and not when another feature does."""
    entries = [g["entries"].get(i, {"id": i}) for i in feature.get("entries", [])]
    return digest({"entries": sorted((e["id"], e.get("module"), e.get("path"), e.get("line")) for e in entries),
                   "modules": needs(g, feature)["modules"]})


def load(home: Path) -> dict:
    data = read(inside(home, FEATURES))
    require(isinstance(data, dict) and isinstance(data.get("features"), list), "機能一覧がありません。先に `cm features derive` を実行してください。")
    return data


def derive(home: Path, system: str) -> dict:
    """A first inventory: one proposed feature per entry. If the documents and the crawl of the running system were read
    (``cm sources``), each entry is checked against them: found in all three is ``triple``. What is in only one source
    goes to the person as a discrepancy (``analysis/sources/discrepancies``), not into the inventory."""
    g = graph(home)
    require(g["entries"], "入口の証拠がありません。先に `cm detect` か `cm evidence add` を実行してください。")
    docs = read(inside(home, sources.SOURCES / "documents.json")) or {}
    crawl = read(inside(home, sources.SOURCES / "crawl.json")) or {}
    cands, reached = docs.get("candidates", []), crawl.get("reached", [])
    rows, doc_used, run_used = [], set(), set()
    for n, (i, e) in enumerate(sorted(g["entries"].items()), start=1):
        url = sources.entry_url(e)
        hit_docs = [c for c in cands if (url and any(sources.url_match(url, u) for u in c["urls"])) or c["name"].casefold() == str(e["name"]).casefold()]
        hit_run = [r for r in reached if url and sources.url_match(url, r)]
        doc_used |= {(c["file"], c["pos"]) for c in hit_docs}
        run_used |= set(hit_run)
        level = ("triple" if hit_docs and hit_run else "document" if hit_docs else "runtime" if hit_run else "code")
        row = {"id": f"F-{n:03d}", "name": e["name"], "entries": [i], "source": "document" if hit_docs else "derived",
               "evidence": level, "status": "proposed"}
        if hit_docs or hit_run:
            row["sources"] = {"document": [f"{c['file']} {c['pos']}" for c in hit_docs[:3]], "runtime": hit_run[:3]}
        rows.append(row)
    gaps = [f"資料のみ（コードに対応する入口がない）: {c['name']}（{c['file']} {c['pos']}）" for c in cands if (c["file"], c["pos"]) not in doc_used]
    urls = [sources.entry_url(e) for e in g["entries"].values() if sources.entry_url(e)]
    gaps += [f"実際の動作のみ（コードの入口と対応しない）: {p['path']}" for p in crawl.get("pages", [])
             if p["status"] == 200 and not any(sources.url_match(u, p["path"]) for u in urls)]
    gaps += docs.get("gaps", []) + crawl.get("gaps", [])
    save(inside(home, sources.SOURCES / "discrepancies.json"), {"gaps": gaps})
    return {"system": system, "features": rows}


def check(home: Path, doc: dict) -> list[str]:
    """Every problem. A confirmed inventory must claim every entry or exclude it with a reason."""
    g = graph(home)
    problems: list[str] = []
    ids: set[str] = set()
    claimed: dict[str, str] = {}
    for f in doc["features"]:
        try:
            key = identifier(f.get("id"))
        except Problem as exc:
            problems.append(str(exc))
            continue
        if key in ids:
            problems.append(f"機能 ID が重複しています: {key}")
        ids.add(key)
        if not isinstance(f.get("name"), str) or not f["name"].strip():
            problems.append(f"{key}: 名前がありません。")
        if f.get("status") not in STATUSES:
            problems.append(f"{key}: status は {'/'.join(STATUSES)} のいずれかにしてください。")
        if f.get("evidence") not in LEVELS:
            problems.append(f"{key}: evidence は {'/'.join(LEVELS)} のいずれかにしてください。")
        if f.get("status") == "excluded" and not str(f.get("reason", "")).strip():
            problems.append(f"{key}: 除外には理由（reason）が必要です。")
        entries = f.get("entries")
        if not isinstance(entries, list) or not entries:
            problems.append(f"{key}: 入口がありません。")
            continue
        for i in entries:
            if i not in g["entries"]:
                problems.append(f"{key}: 入口 {i} が証拠にありません。")
            elif i in claimed:
                problems.append(f"{key}: 入口 {i} は {claimed[i]} にも含まれています。")
            else:
                claimed[i] = key
    for i, e in sorted(g["entries"].items()):
        if i not in claimed:
            problems.append(f"どの機能にも属さない入口: {i}（{e['name']}）")
    return problems


def pending_review(doc: dict) -> list[dict]:
    """Proposed features that a person has to look at: everything not backed by all three sources."""
    return [f for f in doc["features"] if f["status"] == "proposed" and f.get("evidence") != "triple"]


def confirm(doc: dict, ids: list[str] | None, auto: bool) -> list[str]:
    done = []
    for f in doc["features"]:
        if f["status"] == "proposed" and ((auto and f.get("evidence") == "triple") or (ids and f["id"] in ids)):
            f["status"] = "confirmed"
            done.append(f["id"])
    return done


def active(doc: dict) -> list[dict]:
    return [f for f in doc["features"] if f["status"] == "confirmed"]


def shared(g: dict, doc: dict) -> dict[str, list[str]]:
    users: dict[str, list[str]] = {}
    for f in active(doc):
        for m in needs(g, f)["modules"]:
            users.setdefault(m, []).append(f["id"])
    return {m: ids for m, ids in sorted(users.items()) if len(ids) > 1}


def order(g: dict, doc: dict, skip: set[str] | None = None) -> list[dict]:
    """Fewest modules not yet built first; the first feature is the pilot. ``skip`` are already finished."""
    skip = skip or set()
    pending = {f["id"]: (f, set(needs(g, f)["modules"])) for f in active(doc)}
    built: set[str] = set()
    for key in skip:
        if key in pending:
            built |= pending.pop(key)[1]
    result = []
    while pending:
        key = min(pending, key=lambda i: (len(pending[i][1] - built), len(pending[i][1]), i))
        f, mods = pending.pop(key)
        result.append({"id": key, "name": f["name"], "new": sorted(mods - built), "reused": sorted(mods & built)})
        built |= mods
    return result


def save_doc(home: Path, doc: dict) -> None:
    save(inside(home, FEATURES), doc)
