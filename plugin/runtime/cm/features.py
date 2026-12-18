"""The feature inventory. Modules per feature are computed from the evidence graph, never stored."""

from __future__ import annotations

import heapq
import re
from pathlib import Path

from . import core, sources
from .core import EVIDENCE, FEATURES, Problem, digest, identifier, inside, read, require, save

STATUSES = ("proposed", "confirmed", "excluded")
LEVELS = ("triple", "document", "code", "runtime")  # which of document / code / running system back the feature
FOLLOW = ("call", "dispatch", "render", "include", "forward")  # edges that carry a feature into more modules
DATA = core.DATA_KINDS


def graph(home: Path) -> dict:
    """Merge every evidence file (detector output and validated agent reports) into one graph."""
    entries: dict[str, dict] = {}
    rules: dict[str, dict] = {}
    edges: list[dict] = []
    gaps: list[str] = []
    seen: dict[tuple, dict] = {}
    rejected = 0
    folder = inside(home, EVIDENCE)
    for file in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data = read(file)
        source = data.get("source") or "agent"
        for e in data.get("entries", []):
            entries.setdefault(e["id"], e)
        for r in data.get("rules", []):
            rules.setdefault(r["id"], r)
        for e in data.get("edges", []):  # one edge, with every report that gave it
            key = (e["from"], e["to"], e["kind"])
            if key not in seen:
                seen[key] = {"from": e["from"], "to": e["to"], "kind": e["kind"], "sources": []}
                edges.append(seen[key])
            if source not in seen[key]["sources"]:
                seen[key]["sources"].append(source)
        gaps += data.get("gaps", [])
        rejected += len(data.get("rejected", []))
    return {"entries": entries, "rules": rules, "edges": edges, "gaps": sorted(set(gaps)), "rejected": rejected}


def _index(g: dict) -> tuple[dict, dict, dict]:
    """Outgoing call-like edges, outgoing data edges, and for each file the symbols in it that have edges of their own.
    Kept in the graph: one graph is asked for many closures."""
    if "_index" not in g:
        out: dict[str, list[str]] = {}
        data: dict[str, list[str]] = {}
        for e in g["edges"]:
            (out if e["kind"] in FOLLOW else data).setdefault(e["from"], []).append(e["to"])
        members: dict[str, list[str]] = {}
        for node in sorted({*out, *data}):
            file, sep, _ = node.partition("#")
            if sep:
                members.setdefault(file, []).append(node)
        g["_index"] = (out, data, members)
    return g["_index"]


def closure(g: dict, entry_ids: list[str]) -> tuple[list[str], list[str]]:
    """Modules reached from the entries through call-like edges, and the data resources they read or write.

    A node is ``path`` (a whole file) or ``path#symbol`` (a part of it), and the two are joined so that evidence written
    at either grain meets: a symbol also does what its file does as a whole (the file's own edges), and reaching a whole
    file reaches every symbol in it that has edges. A symbol never reaches the other symbols of its file: one large
    legacy class must not tie every feature that uses a part of it to all the others."""
    out, data, members = _index(g)
    seen: set[str] = set()
    whole: set[str] = set()  # files whose own edges were followed from one of their symbols
    stack = [g["entries"][i]["module"] for i in reversed(entry_ids) if i in g["entries"]]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        nxt = list(out.get(node, []))
        file, sep, _ = node.partition("#")
        if not sep:
            nxt += members.get(node, [])
        elif file in out or file in data:
            whole.add(file)
            nxt += out.get(file, [])
        stack.extend(reversed(nxt))
    reached = seen | whole
    resources = sorted({r for n in reached for r in data.get(n, []) if core.is_resource(r)})
    return sorted(reached), resources


def computed(edge: dict) -> bool:
    """Did a pack's detector (a script) find this edge? Otherwise it rests on agents' reports only."""
    return any(s.startswith("pack:") for s in edge.get("sources", []))


def _computed_only(g: dict) -> dict:
    if "_computed" not in g:
        g["_computed"] = {"entries": g["entries"], "edges": [e for e in g["edges"] if computed(e)]}
    return g["_computed"]


def health(g: dict) -> dict:
    """How well the evidence holds together, as numbers to compare before and after each change to the map. An edge no
    entry reaches usually means a misspelt id (or code nothing uses); an entry that reaches no data usually means the
    map stops early."""
    reached = set(closure(g, list(g["entries"]))[0])
    loose: dict[str, int] = {}
    for e in g["edges"]:
        if e["from"] not in reached:
            loose[e["from"]] = loose.get(e["from"], 0) + 1
    with_data = sum(1 for i in g["entries"] if closure(g, [i])[1])
    return {"entries": len(g["entries"]), "entriesReachingData": with_data, "edges": len(g["edges"]),
            "edgesFromAgentsOnly": sum(1 for e in g["edges"] if not computed(e)),
            "edgesNoEntryReaches": sum(loose.values()),
            "unreachedFrom": [n for n, _ in sorted(loose.items(), key=lambda kv: (-kv[1], kv[0]))[:10]],
            "rejectedEdges": g.get("rejected", 0)}


def needs(g: dict, feature: dict) -> dict:
    """The modules and data a feature needs, and which of them only agents' reports reach (no detector found a path)."""
    entries = list(feature.get("entries", []))
    modules, resources = closure(g, entries)
    by_scripts = closure(_computed_only(g), entries)
    return {"modules": modules, "resources": resources,
            "agentOnly": {"modules": sorted(set(modules) - set(by_scripts[0])), "resources": sorted(set(resources) - set(by_scripts[1]))}}


def fingerprint(g: dict, feature: dict) -> str:
    """What a baseline is taken for: this feature's entries, each by its id and where it is reached. Not another
    feature's, and not the map behind them (modules, data): a better map says more about the same running system, and
    must not throw away what was observed on it (ADR 0008)."""
    entries = [g["entries"].get(i, {"id": i}) for i in feature.get("entries", [])]
    return digest({"entries": sorted((e["id"], sources.entry_url(e) or e.get("name")) for e in entries)})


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


def check(home: Path, doc: dict, g: dict | None = None) -> list[str]:
    """Every problem. A confirmed inventory must claim every entry or exclude it with a reason."""
    g = g if g is not None else graph(home)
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
    """Fewest modules not yet built first; the first feature is the pilot. ``skip`` are already finished. Each step
    says how many modules it builds (``new``) and how many it reuses (``reused``); ``cm features show`` lists them.

    Building a feature lowers the count of only the features that share its new modules, so only those are looked at
    again (a heap with stale entries skipped): the same order as choosing the minimum afresh each time, without
    comparing every pending feature with everything built so far."""
    skip = skip or set()
    mods = {f["id"]: set(closure(g, list(f.get("entries", [])))[0]) for f in active(doc)}
    names = {f["id"]: f["name"] for f in active(doc)}
    built: set[str] = set()
    for key in skip:
        if key in mods:
            built |= mods.pop(key)
    users: dict[str, list[str]] = {}
    for key, ms in mods.items():
        for m in ms - built:
            users.setdefault(m, []).append(key)
    new = {key: len(ms - built) for key, ms in mods.items()}
    heap = [(new[key], len(ms), key) for key, ms in mods.items()]
    heapq.heapify(heap)
    done: set[str] = set()
    result = []
    while heap:
        count, total, key = heapq.heappop(heap)
        if key in done or count != new[key]:
            continue  # a count that has gone down since
        done.add(key)
        fresh = mods[key] - built
        result.append({"id": key, "name": names[key], "new": len(fresh), "reused": total - len(fresh)})
        built |= fresh
        touched = set()
        for m in fresh:
            for other in users.get(m, ()):
                if other not in done:
                    new[other] -= 1
                    touched.add(other)
        for other in touched:
            heapq.heappush(heap, (new[other], len(mods[other]), other))
    return result


def save_doc(home: Path, doc: dict) -> None:
    save(inside(home, FEATURES), doc)


# A gap is a sentence from a detector or an agent: where (paths, names, numbers) and what. Taking the where out leaves
# what kind of gap it is, whatever the technology: the same sentence with other paths is the same kind.
WHERE = re.compile(r"[\x21-\x7e]+")


def gap_kind(text: str) -> str:
    kind = re.sub(r"…(?:\s*…)+", "…", WHERE.sub("…", text)).strip()
    return kind[:100] or "…"


def gap_summary(gaps: list[str], top: int = 10, examples: int = 3) -> dict:
    """How many gaps of each kind, the most common kinds first, each with a few of its gaps."""
    kinds: dict[str, list[str]] = {}
    for text in gaps:
        kinds.setdefault(gap_kind(text), []).append(text)
    rows = sorted(kinds.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return {"total": len(gaps), "kinds": [{"kind": "k-" + digest(k)[:6], "text": k, "count": len(v), "examples": v[:examples]}
                                          for k, v in rows[:top]],
            **({"otherKinds": len(rows) - top} if len(rows) > top else {})}


def gaps_of(g: dict, kind: str | None = None, path: str | None = None, feature: dict | None = None) -> list[str]:
    """The gaps of one kind (its ``k-`` id or words of its text), that name a path, or that name a file of a feature."""
    found = g["gaps"]
    if kind:
        found = [x for x in found if ("k-" + digest(gap_kind(x))[:6]) == kind or (not kind.startswith("k-") and kind in gap_kind(x))]
    if path:
        found = [x for x in found if path in x]
    if feature is not None:
        files = {m.partition("#")[0] for m in closure(g, list(feature.get("entries", [])))[0]}
        found = [x for x in found if any(f in x for f in files)]
    return found
