"""The feature inventory. Modules per feature are computed from the evidence graph, never stored."""

from __future__ import annotations

import heapq
import re
from pathlib import Path

from . import core, sources
from .core import EVIDENCE, FEATURES, Problem, digest, identifier, inside, read, require, save

STATUSES = ("proposed", "confirmed", "excluded")
LEVELS = ("triple", "document", "code", "runtime")  # which of document / code / running system back the feature
FOLLOW = ("call", "dispatch", "render", "include", "forward", "inherit")  # edges that carry a feature into more modules
INHERIT = "inherit"  # from a class's ID for code it inherits to that code: the ID has no code of its own
MOVE = "forward"  # into another entry: the request moves on to that entry, whose code is its own feature's (ADR 0015)
DATA = core.DATA_KINDS


def graph(home: Path) -> dict:
    """Merge every evidence file (detector output and validated agent reports) into one graph.

    An interceptor (code the container runs around every request whose URL matches a pattern: a filter, a session
    listener) becomes a ``call`` edge from each entry it applies to, so its code belongs to those features.
    ``explained`` is code no entry reaches, with why: not run in production (a test, a tool, dead code), or run but
    called in a way the map cannot follow (a class name read from a table). Keyed by module or folder. ``views`` is
    what can be opened directly but is not an entry because something names it (a page shown after processing), keyed
    by module: if nothing reaches one, it is a missed entry or dead, and ``roots`` asks about it."""
    entries: dict[str, dict] = {}
    rules: dict[str, dict] = {}
    interceptors: dict[str, dict] = {}
    explained: dict[str, dict] = {}
    views: dict[str, dict] = {}
    edges: list[dict] = []
    gaps: list[str] = []
    seen: dict[tuple, dict] = {}
    rejected = 0

    def add(src: str, dst: str, kind: str, source: str, **mark) -> None:  # one edge, with every report that gave it
        key = (src, dst, kind)
        if key not in seen:
            seen[key] = {"from": src, "to": dst, "kind": kind, "sources": [], **mark}
            edges.append(seen[key])
        if source not in seen[key]["sources"]:
            seen[key]["sources"].append(source)

    folder = inside(home, EVIDENCE)
    for file in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data = read(file)
        source = data.get("source") or "agent"
        for e in data.get("entries", []):
            entries.setdefault(e["id"], e)
        for r in data.get("rules", []):
            rules.setdefault(r["id"], r)
        for i in data.get("interceptors", []):
            interceptors.setdefault(i["id"], {**i, "source": source})
        for x in data.get("explained", []):
            explained.setdefault(x.get("module") or x["folder"] + "/", {**x, "source": source})
        for v in data.get("views", []):
            views.setdefault(v["module"], {**v, "source": source})
        for e in data.get("edges", []):
            add(e["from"], e["to"], e["kind"], source)
        gaps += data.get("gaps", [])
        rejected += len(data.get("rejected", []))
    apps = {x["scope"] for x in (*interceptors.values(), *entries.values()) if x.get("scope")}

    def app_of(e: dict) -> str | None:  # the application an entry belongs to: its scope, or the one its evidence is in
        return e.get("scope") or next((a for a in sorted(apps, key=len, reverse=True) if e["path"].startswith(a + "/")), None)

    for i in interceptors.values():
        for e in entries.values():
            url = sources.entry_url(e)
            if not url or e["module"] == i["module"] or not any(sources.url_pattern_match(p, url) for p in i["urls"]):
                continue
            # an interceptor of one application runs for that application's entries, and for entries whose application
            # is not known; not for another application's
            app = app_of(e)
            if not i.get("scope") or app is None or app == i["scope"]:
                add(e["module"], i["module"], "call", i["source"], interceptor=i["id"])
    return {"entries": entries, "rules": rules, "edges": edges, "gaps": sorted(set(gaps)), "rejected": rejected,
            "interceptors": interceptors, "explained": explained, "views": views}


def _index(g: dict) -> tuple[dict, dict, dict, dict]:
    """Outgoing call-like edges, outgoing data edges, for each file the symbols in it that have edges of their own, and
    the transitions: forwards into an entry's module, which the closure records and does not follow (ADR 0015).
    Kept in the graph: one graph is asked for many closures."""
    if "_index" not in g:
        starts = {e["module"] for e in g["entries"].values()}
        out: dict[str, list[str]] = {}
        data: dict[str, list[str]] = {}
        moves: dict[str, list[str]] = {}
        for e in g["edges"]:
            if e["kind"] == MOVE and e["to"] in starts:
                moves.setdefault(e["from"], []).append(e["to"])
            else:
                (out if e["kind"] in FOLLOW else data).setdefault(e["from"], []).append(e["to"])
        members: dict[str, list[str]] = {}
        for node in sorted({*out, *data, *moves}):
            file, sep, _ = node.partition("#")
            if sep:
                members.setdefault(file, []).append(node)
        g["_index"] = (out, data, members, moves)
    return g["_index"]


def closure(g: dict, entry_ids: list[str]) -> tuple[list[str], list[str]]:
    """Modules reached from the entries through call-like edges, and the data resources they read or write.

    A node is ``path`` (a whole file) or ``path#symbol`` (a part of it), and the two are joined so that evidence written
    at either grain meets: a symbol also does what its file does as a whole (the file's own edges), and reaching a whole
    file reaches every symbol in it that has edges. A symbol never reaches the other symbols of its file: one large
    legacy class must not tie every feature that uses a part of it to all the others.

    A forward into an entry's module is a transition: the request moves on to that entry, and the closure stops there
    (``transitions`` lists where to). Followed, a link back to a menu would put the menu's every action in every
    feature that has the link."""
    reached = _reach(g, entry_ids)
    return sorted(reached), _resources(g, reached)


def _reach(g: dict, entry_ids: list[str]) -> set[str]:
    out, data, members, _ = _index(g)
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
    return seen | whole


def _resources(g: dict, reached: set[str]) -> list[str]:
    data = _index(g)[1]
    return sorted({r for n in reached for r in data.get(n, []) if core.is_resource(r)})


def _transitions(g: dict, reached: set[str], entry_ids: list[str]) -> list[str]:
    """The entries the request moves on to from the reached code, other than the given ones and those reached anyway."""
    moves = _index(g)[3]
    to = {m for n in reached for m in moves.get(n, ())} - reached
    own = set(entry_ids)
    return sorted(i for i, e in g["entries"].items() if e["module"] in to and i not in own)


def transitions(g: dict, entry_ids: list[str]) -> list[str]:
    """Entry ids the given entries' processing forwards the request to (where ``closure`` stops)."""
    return _transitions(g, _reach(g, entry_ids), entry_ids)


def computed(edge: dict) -> bool:
    """Did a pack's detector (a script) find this edge? Otherwise it rests on agents' reports only."""
    return any(s.startswith("pack:") for s in edge.get("sources", []))


def _computed_only(g: dict) -> dict:
    if "_computed" not in g:
        g["_computed"] = {"entries": g["entries"], "edges": [e for e in g["edges"] if computed(e)]}
    return g["_computed"]


def _steps(g: dict, node: str) -> list[str]:
    """Where ``closure`` goes from one node: its edges; for a whole file, its symbols; for a symbol, its file's own edges."""
    out, data, members, _ = _index(g)
    file, sep, _ = node.partition("#")
    if not sep:
        return out.get(node, []) + members.get(node, [])
    return out.get(node, []) + (out.get(file, []) if file in out or file in data else [])


def reaching_data(g: dict) -> set[str]:
    """Every node whose closure reads or writes a data resource: the same answer as ``closure(g, [node])[1]`` being
    non-empty, for all nodes at once (one walk backwards from the data, instead of one closure per entry)."""
    out, data, _, _ = _index(g)

    def touches(node: str) -> bool:
        file, sep, _ = node.partition("#")
        own = any(core.is_resource(r) for r in data.get(node, []))
        return own or bool(sep and (file in out or file in data) and any(core.is_resource(r) for r in data.get(file, [])))

    nodes = {e["from"] for e in g["edges"]} | {e["to"] for e in g["edges"] if not core.is_resource(e["to"])}
    nodes |= {e["module"] for e in g["entries"].values()}
    back: dict[str, list[str]] = {}
    for node in nodes:
        for nxt in _steps(g, node):
            back.setdefault(nxt, []).append(node)
    found = {n for n in nodes if touches(n)}
    todo = list(found)
    while todo:
        for prev in back.get(todo.pop(), ()):
            if prev not in found:
                found.add(prev)
                todo.append(prev)
    return found


def health(g: dict) -> dict:
    """How well the evidence holds together, as numbers to compare before and after each change to the map. An edge no
    entry reaches usually means a misspelt id (or code nothing uses); an entry that reaches no data usually means the
    map stops early."""
    reached = set(closure(g, list(g["entries"]))[0])
    loose: dict[str, int] = {}
    for e in g["edges"]:
        if e["from"] not in reached:
            loose[e["from"]] = loose.get(e["from"], 0) + 1
    # whether an entry's own path reaches data: an interceptor that reads a table would make every entry reach it
    data = reaching_data({"entries": g["entries"], "edges": [e for e in g["edges"] if not e.get("interceptor")]})
    with_data = sum(1 for e in g["entries"].values() if e["module"] in data)
    return {"entries": len(g["entries"]), "entriesReachingData": with_data, "edges": len(g["edges"]),
            "edgesFromAgentsOnly": sum(1 for e in g["edges"] if not computed(e)),
            "edgesNoEntryReaches": sum(loose.values()),
            "unreachedFrom": [n for n, _ in sorted(loose.items(), key=lambda kv: (-kv[1], kv[0]))[:10]],
            "rejectedEdges": g.get("rejected", 0)}


ROOT_WEIGHT = 10  # a root group that reaches fewer unreached edges than this is listed, but need not be explained


def _components(nodes: set[str], steps) -> list[list[str]]:
    """Strongly connected components (iterative Tarjan), so that code calling itself in a ring has a root too."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on: set[str] = set()
    stack: list[str] = []
    found: list[list[str]] = []
    counter = 0
    for start in sorted(nodes):
        if start in index:
            continue
        work = [(start, iter(steps(start)))]
        index[start] = low[start] = counter
        counter += 1
        stack.append(start)
        on.add(start)
        while work:
            node, it = work[-1]
            for nxt in it:
                if nxt not in nodes:
                    continue
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on.add(nxt)
                    work.append((nxt, iter(steps(nxt))))
                    break
                if nxt in on:
                    low[node] = min(low[node], index[nxt])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    part = []
                    while True:
                        n = stack.pop()
                        on.discard(n)
                        part.append(n)
                        if n == node:
                            break
                    found.append(part)
    return found


def explanation(g: dict, node: str) -> dict | None:
    """Why no entry reaching ``node`` is fine, if the evidence says so: for the node, its file, or a folder it is in."""
    explained = g.get("explained") or {}
    if not explained:
        return None
    file = node.partition("#")[0]
    found = explained.get(node) or explained.get(file)
    parts = file.split("/")
    for n in range(len(parts) - 1, 0, -1):
        found = found or explained.get("/".join(parts[:n]) + "/")
    return found


def roots(g: dict) -> dict:
    """Code no entry reaches, by where it starts: the nodes nothing else calls (a ring of code calling itself counts as
    one), by file, each with how many edges it leads to that no entry reaches. A missed entry shows up here (a job, an
    API, a servlet no pack knew); so does code called in a way the map does not follow, and code nothing runs.

    A file is ``open`` until it is reached (an entry, an edge or an interceptor in the evidence) or explained; one whose
    code leads to fewer than ``ROOT_WEIGHT`` edges (a setter a framework calls, say) is counted but not asked about,
    unless it leads to a view (``views``: it can be opened directly, so nothing reaching it is a missed entry or a dead
    page, however little code it has). ``partly``: other code of the same file is reached (an operation behind a URL a
    pack did not list, say).

    An ID for code a class inherits (it has an ``inherit`` edge) is not code of its own: when nothing unreached leads
    to it, it is left out, and the code it inherits is counted where it is written. Otherwise every class would show
    every method it inherits and no one calls on it."""
    out, data, _, moves = _index(g)
    reached = set(closure(g, list(g["entries"]))[0])
    degree: dict[str, int] = {}
    inherited: set[str] = set()
    for e in g["edges"]:
        degree[e["from"]] = degree.get(e["from"], 0) + 1
        if e["kind"] == INHERIT:
            inherited.add(e["from"])
    views = {v for v in g.get("views") or {} if v not in reached and not explanation(g, v)}
    nodes = {n for n in (*out, *data, *moves, *views) if n not in reached}
    steps = lambda n: [s for s in _steps(g, n) if s in nodes]  # noqa: E731

    def spread(first) -> set[str]:
        seen, todo = set(), list(first)
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                todo.extend(steps(n))
        return seen

    if inherited & nodes:
        nodes -= inherited - spread(nodes - inherited)
    parts = _components(nodes, steps)
    part_of = {n: i for i, p in enumerate(parts) for n in p}
    fed = {part_of[s] for n in nodes for s in steps(n) if part_of[s] != part_of[n]}
    starts: dict[str, list[str]] = {}
    for i, p in enumerate(parts):
        if i not in fed or views.intersection(p):  # a view is where a request can start, whatever else leads to it
            for n in p:
                starts.setdefault(n.partition("#")[0], []).append(n)
    touched = {n.partition("#")[0] for n in reached}
    groups = []
    for file, first in starts.items():
        ahead = spread(first)
        weight = sum(degree.get(n, 0) for n in ahead)
        shown = sum(1 for n in ahead if n in views)
        why = explanation(g, file) or (explanation(g, first[0]) if all(explanation(g, n) for n in first) else None)
        groups.append({"file": file, "weight": weight, "starts": sorted(n.partition("#")[2] or "(ファイル全体)" for n in first),
                       **({"views": shown} if shown else {}), **({"partly": True} if file in touched else {}),
                       **({"explained": {"kind": why["kind"], "reason": why["reason"]}} if why else {})})
    groups.sort(key=lambda r: (-r["weight"], r["file"]))
    open_ = [r for r in groups if "explained" not in r and (r["weight"] >= ROOT_WEIGHT or r.get("views"))]
    folders: dict[str, dict] = {}
    for r in open_:
        f = folders.setdefault(r["file"].rpartition("/")[0], {"files": 0, "weight": 0, "examples": []})
        f["files"] += 1
        f["weight"] += r["weight"]
        if len(f["examples"]) < 3:
            f["examples"].append(r["file"].rpartition("/")[2])
    pages: dict[str, dict] = {}  # the views no entry reaches, by their own folder
    for v in sorted(views):
        f = pages.setdefault(v.rpartition("/")[0], {"files": 0, "examples": []})
        f["files"] += 1
        if len(f["examples"]) < 3:
            f["examples"].append(v.rpartition("/")[2])
    leads = spread(n for r in open_ for n in starts[r["file"]])
    return {"groups": groups, "open": open_, "views": sorted(views),
            "folders": sorted(({"folder": k, **v} for k, v in folders.items()), key=lambda f: (-f["weight"], f["folder"])),
            "viewFolders": sorted(({"folder": k, **v} for k, v in pages.items()), key=lambda f: (-f["files"], f["folder"])),
            "unreachedEdges": sum(degree.get(n, 0) for n in nodes), "openEdges": sum(degree.get(n, 0) for n in leads)}


def needs(g: dict, feature: dict) -> dict:
    """The modules and data a feature needs, which of them only agents' reports reach (no detector found a path), and
    the entries its processing moves the request on to (``transitions``: their code is not counted here)."""
    entries = list(feature.get("entries", []))
    reached = _reach(g, entries)
    modules, resources = sorted(reached), _resources(g, reached)
    by_scripts = closure(_computed_only(g), entries)
    return {"modules": modules, "resources": resources, "transitions": _transitions(g, reached, entries),
            "agentOnly": {"modules": sorted(set(modules) - set(by_scripts[0])), "resources": sorted(set(resources) - set(by_scripts[1]))}}


def label(entry: dict) -> str:
    """How an entry is shown and remembered: its URL (or a name that is one, with the operation), else its name."""
    return next((v for v in (entry.get("url"), entry.get("name")) if isinstance(v, str) and v.startswith("/")), None) or entry.get("name") or entry.get("id", "")


def destinations(g: dict, doc: dict, entry_ids: list[str]) -> list[dict]:
    """Transitions as a reader needs them: each entry with how it is shown and the feature that holds it."""
    owner = {i: f["id"] for f in doc.get("features", []) for i in f.get("entries", [])}
    return [{"entry": i, "name": label(g["entries"][i]), **({"feature": owner[i]} if i in owner else {})}
            for i in entry_ids if i in g["entries"]]


def fingerprint(g: dict, feature: dict) -> str:
    """What a baseline is taken for: this feature's entries, each by its id and where it is reached. Not another
    feature's, and not the map behind them (modules, data): a better map says more about the same running system, and
    must not throw away what was observed on it (ADR 0008)."""
    entries = [g["entries"].get(i, {"id": i}) for i in feature.get("entries", [])]

    def where(e: dict):  # the entry's url or name as it is written: a baseline taken before stays valid
        return next((v for v in (e.get("url"), e.get("name")) if isinstance(v, str) and v.startswith("/")), None) or e.get("name")

    return digest({"entries": sorted((e["id"], where(e)) for e in entries)})


def load(home: Path) -> dict:
    data = read(inside(home, FEATURES))
    require(isinstance(data, dict) and isinstance(data.get("features"), list), "機能一覧がありません。先に `cm features derive` を実行してください。")
    return data


def derive(home: Path, system: str) -> dict:
    """A first inventory: one proposed feature per group of entries a pack put together (``group``: one screen, one
    resource, one service), and per entry where there is none. If the documents and the crawl of the running system
    were read (``cm sources``), each entry is checked against them; a source backs a feature when it backs one of its
    entries (a document lists screens, not each button of one). Found in all three is ``triple``. What is in only one
    source goes to the person as a discrepancy (``analysis/sources/discrepancies``), not into the inventory.

    A row of a document backs an entry by its URL, by its name (also the title of a page the crawl reached), or by its
    code: a master table's code that the entry's own code uses (its module's file, or the file it dispatches to). How
    well each document matched is kept with the discrepancies (``documents``)."""
    from . import project

    g = graph(home)
    require(g["entries"], "入口の証拠がありません。先に `cm detect` か `cm evidence add` を実行してください。")
    docs = read(inside(home, sources.SOURCES / "documents.json")) or {}
    crawl = read(inside(home, sources.SOURCES / "crawl.json")) or {}
    cands, reached = docs.get("candidates", []), crawl.get("reached", [])
    titled: dict[str, list[str]] = {}
    for page in crawl.get("pages", []):
        if page.get("status") == 200 and (page.get("title") or "").strip():
            titled.setdefault(page["title"].strip().casefold(), []).append(page["path"])
    mentions = sources.code_mentions(home, project.load(home), [c["code"] for c in cands if c.get("code")])
    dispatched: dict[str, set[str]] = {}
    for edge in g["edges"]:
        if edge["kind"] == "dispatch":
            dispatched.setdefault(edge["from"], set()).add(edge["to"].partition("#")[0])
    together: dict[tuple, list[tuple[str, dict]]] = {}
    for i, e in sorted(g["entries"].items()):
        group = e.get("group")
        together.setdefault(("group", e.get("component"), group) if isinstance(group, str) and group.strip() else ("entry", i), []).append((i, e))
    rows, doc_used, run_used = [], set(), set()
    matched: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for n, (key, members) in enumerate(together.items(), start=1):
        hit_docs, hit_run = [], []
        urls = [u for u in (sources.entry_url(e) for _, e in members) if u]
        names = {str(e["name"]).casefold() for _, e in members}
        if key[0] == "group":
            names.add(key[2].casefold())
            urls += [key[2]] if key[2].startswith("/") else []
        files = {e["module"].partition("#")[0] for _, e in members} | {f for _, e in members for f in dispatched.get(e["module"], ())}
        for c in cands:
            how = ("url" if any(sources.url_match(u, d) for u in urls for d in c["urls"]) else
                   "name" if c["name"].casefold() in names else
                   "title" if any(sources.url_match(u, d) for u in urls for d in titled.get(c["name"].strip().casefold(), ())) else
                   "code" if c.get("code") and mentions.get(c["code"], set()) & files else None)
            if how:
                hit_docs.append(c)
                matched.setdefault((c["file"], c["pos"]), []).append((f"F-{n:03d}", how))
        hit_run = [r for r in reached if any(sources.url_match(u, r) for u in urls)]
        doc_used |= {(c["file"], c["pos"]) for c in hit_docs}
        run_used |= set(hit_run)
        level = ("triple" if hit_docs and hit_run else "document" if hit_docs else "runtime" if hit_run else "code")
        name = members[0][1]["name"] if len(members) == 1 else key[2]
        row = {"id": f"F-{n:03d}", "name": name, "entries": [i for i, _ in members], "source": "document" if hit_docs else "derived",
               "evidence": level, "status": "proposed"}
        if hit_docs or hit_run:
            row["sources"] = {"document": [f"{c['file']} {c['pos']}" for c in hit_docs[:3]], "runtime": hit_run[:3]}
        rows.append(row)
    folders = {(c["file"], c["parent"]) for c in cands if c.get("parent")}  # rows other rows are in: a menu, not a feature
    for c in cands:
        c["folder"] = bool(c.get("code")) and (c["file"], c["code"]) in folders
    gaps = [f"資料のみ（コードに対応する入口がない）: {c['name']}（{c['file']} {c['pos']}）" for c in cands
            if (c["file"], c["pos"]) not in doc_used and not c["folder"]]
    urls = [sources.entry_url(e) for e in g["entries"].values() if sources.entry_url(e)]
    gaps += [f"実際の動作のみ（コードの入口と対応しない）: {p['path']}" for p in crawl.get("pages", [])
             if p["status"] == 200 and not any(sources.url_match(u, p["path"]) for u in urls)]
    gaps += docs.get("gaps", []) + crawl.get("gaps", [])
    save(inside(home, sources.SOURCES / "discrepancies.json"), {"gaps": gaps, "documents": document_fit(cands, matched)})
    return {"system": system, "features": rows}


def document_fit(cands: list[dict], matched: dict[tuple[str, str], list[tuple[str, str]]]) -> dict[str, dict]:
    """How each document lines up with the code's entries: the share of its rows that match, how (URL, name, page
    title, code), and where the grain differs: a row that matches several proposals (the document is coarser, or one
    permission guards several screens), and a proposal several rows of one document match (the document is finer).
    A row other rows name as their parent is a menu folder: counted apart, unless it matches an entry itself."""
    out: dict[str, dict] = {}
    per_feature: dict[tuple[str, str], int] = {}
    for (file, _), hits in matched.items():
        for fid in {f for f, _ in hits}:
            per_feature[(file, fid)] = per_feature.get((file, fid), 0) + 1
    for c in cands:
        d = out.setdefault(c["file"], {"rows": 0, "matched": 0, "by": {}, "rowsToSeveral": 0, "severalToOne": 0, "withCode": 0, "folders": 0})
        if c.get("folder") and not matched.get((c["file"], c["pos"])):
            d["folders"] += 1  # a menu that holds other rows: not counted as a row to match
            continue
        d["rows"] += 1
        d["withCode"] += 1 if c.get("code") else 0
        hits = matched.get((c["file"], c["pos"]), [])
        if hits:
            d["matched"] += 1
            how = sorted({h for _, h in hits}, key=("url", "name", "title", "code").index)[0]
            d["by"][how] = d["by"].get(how, 0) + 1
            d["rowsToSeveral"] += 1 if len({f for f, _ in hits}) > 1 else 0
    for (file, _), count in per_feature.items():
        out[file]["severalToOne"] += 1 if count > 1 else 0
    for d in out.values():
        d["rate"] = round(d["matched"] / d["rows"], 2) if d["rows"] else 0.0
    return out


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


def confirm_saved(home: Path, ids: list[str] | None, auto: bool = False) -> dict:
    """``cm features confirm`` and the live page's 確定: only an inventory without problems is confirmed (every entry
    claimed or excluded with a reason). An ID that is not in the inventory is refused; one already decided is left as
    it is. Saved; returns what was confirmed and what still needs a person."""
    doc, g = load(home), graph(home)
    known = {f["id"] for f in doc["features"]}
    unknown = [i for i in ids or [] if i not in known]
    require(not unknown, f"機能が見つかりません: {'、'.join(unknown[:5])}")
    problems = check(home, doc, g)
    require(not problems, "機能一覧に問題があるため確定できません: " + (problems[0] if problems else ""))
    done = confirm(doc, ids, auto)
    save_doc(home, doc)
    return {"confirmed": done, "needsReview": [f["id"] for f in pending_review(doc)]}


def group_saved(home: Path, spec: dict) -> dict:
    """``cm features group`` and the live page's changes to a proposal (its name, its entries, its exclusion): the
    entries are put together as ``spec`` says (``regroup``), and the inventory is saved with what is still wrong."""
    doc, g = load(home), graph(home)
    changed = regroup(g, doc, spec)
    problems = check(home, doc, g)
    save_doc(home, doc)
    return {**changed, "problems": len(problems), **({"firstProblems": problems[:5]} if problems else {})}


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


# ---- grouping entries into features --------------------------------------------------------------------------------
# A feature is what a user sets out to do; it may have several entries. The groups below are only where to start: the
# entries that sit together (in one folder of the code, or under one first segment of the URL). Nothing here knows a
# technology: only the shape of the path counts.
BY = ("folder", "url")


def area(entry: dict, by: str = "folder") -> str:
    if by == "url":
        url = sources.entry_url(entry)
        if url:
            first = url.split("?")[0].strip("/").split("/")[0]
            return "/" + first.rsplit(".", 1)[0] if first else "/"
    path = str(entry.get("path") or entry.get("module", "")).partition("#")[0]
    return path.rsplit("/", 1)[0] if "/" in path else "."


def groups(g: dict, doc: dict, by: str = "folder") -> list[dict]:
    """The entries by area, the largest areas first: each with its entries, the features that hold them now, and the
    gaps that name its folder (an area is what one legacy-analyst can be given)."""
    owner = {i: f["id"] for f in doc.get("features", []) for i in f.get("entries", [])}
    found: dict[str, list[str]] = {}
    for i, e in sorted(g["entries"].items()):
        found.setdefault(area(e, by), []).append(i)
    out = []
    for key, ids in found.items():
        folders = {area(g["entries"][i], "folder") for i in ids}
        out.append({"key": key, "entries": ids, "names": [str(g["entries"][i].get("name") or i) for i in ids],
                    "features": sorted({owner[i] for i in ids if i in owner}),
                    "gaps": sum(1 for x in g["gaps"] if any(f + "/" in x for f in folders if f != "."))})
    out.sort(key=lambda r: (-len(r["entries"]), r["key"]))
    return out


def _weakest(levels: list[str]) -> str:
    """The evidence of features put together: what all of them have (triple only if every one is triple)."""
    have = set(levels)
    if have <= {"triple"}:
        return "triple"
    if have <= {"triple", "document"}:
        return "document"
    if have <= {"triple", "runtime"}:
        return "runtime"
    return "code"


def regroup(g: dict, doc: dict, spec: dict) -> dict:
    """Put entries together into features, or exclude them with a reason, as ``spec`` says:
    ``{"features": [{"name", "entries": [...]}], "exclude": [{"entries": [...], "reason"}]}``. Only proposed features
    change; each new feature keeps the smallest ID of those it takes entries from, and its evidence is what all of them
    had (the script works it out: it is never written by hand). Returns what changed."""
    require(isinstance(spec, dict), "まとめ方は JSON のオブジェクトで指定してください。")
    wanted = [(r, False) for r in spec.get("features") or []] + [(r, True) for r in spec.get("exclude") or []]
    require(wanted, "features か exclude を指定してください。")
    rows = doc["features"]
    holder = {i: f for f in rows for i in f.get("entries", [])}
    seen: set[str] = set()
    plans = []
    for r, excluded in wanted:
        require(isinstance(r, dict) and isinstance(r.get("entries"), list) and r["entries"], "各項目に entries（入口の ID の一覧）が必要です。")
        reason = r.get("reason")
        if excluded:
            require(isinstance(reason, str) and reason.strip(), f"除外には理由（reason）が必要です: {r['entries'][:3]}")
        else:
            require(isinstance(r.get("name"), str) and r["name"].strip(), f"機能名（name）がありません: {r['entries'][:3]}")
        for i in r["entries"]:
            require(i in g["entries"], f"入口 {i} が証拠にありません。")
            require(i not in seen, f"入口 {i} が 2 つの項目に入っています。")
            seen.add(i)
            f = holder.get(i)
            require(f is None or f["status"] == "proposed", f"入口 {i} は確定済み（または除外済み）の機能 {f and f['id']} にあります。確定済みの機能は変えられません。")
        plans.append((r, reason if excluded else None, excluded))
    used = {f["id"] for f in rows}
    taken = {i for r, _, _ in plans for i in r["entries"]}
    kept = []
    for f in rows:  # what is left of each old feature: its other entries
        rest = [i for i in f.get("entries", []) if i not in taken]
        if f["status"] != "proposed" or rest == f.get("entries"):
            kept.append(f)
        elif rest:
            kept.append({**f, "entries": rest})
    free = sorted({f["id"] for f in rows} - {f["id"] for f in kept})
    made, number = [], len(rows) + 1
    for r, reason, excluded in plans:
        olds = list({id(f): f for f in (holder[i] for i in r["entries"] if i in holder)}.values())
        ids = sorted({f["id"] for f in olds if f["id"] in free})
        if ids:
            fid = ids[0]
            free.remove(fid)
        else:
            while f"F-{number:03d}" in used:
                number += 1
            fid = f"F-{number:03d}"
            used.add(fid)
        levels = [f.get("evidence", "code") for f in olds] or ["code"]
        row = {"id": fid, "name": r.get("name") or (olds[0]["name"] if olds else r["entries"][0]), "entries": list(r["entries"]),
               "source": "document" if any(f.get("source") == "document" for f in olds) else "derived",
               "evidence": _weakest(levels), "status": "excluded" if excluded else "proposed"}
        merged = {"document": [], "runtime": []}
        for f in olds:
            for k in merged:
                merged[k] += [x for x in (f.get("sources") or {}).get(k, []) if x not in merged[k]]
        if any(merged.values()):
            row["sources"] = {k: v[:3] for k, v in merged.items()}
        if excluded:
            row["reason"] = reason
        made.append(row)
    order = {f["id"]: n for n, f in enumerate(rows)}
    doc["features"] = sorted(kept + made, key=lambda f: (order.get(f["id"], len(rows)), f["id"]))
    removed = sorted({f["id"] for f in rows} - {f["id"] for f in doc["features"]})
    return {"made": [f["id"] for f in made], "removed": removed, "features": len(doc["features"])}
