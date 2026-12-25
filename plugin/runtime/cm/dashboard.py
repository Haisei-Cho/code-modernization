"""The live page: ``cm serve`` shows progress, proof and activity, read from the files on disk (never from memory).

The model is built in a background thread whenever the files it is built from change; a request answers at once with
the last one built. ``/api/model`` is the summary every view reads; one feature's details and map
(``/api/feature/<ID>``) and the files and data shared between features (``/api/map``) are sent when a view shows them.
``/api/events`` streams what a long command is doing (server-sent events), so the page shows each step without the model
being built again; ``/api/runs`` is the same for a page that polls. Before G2, one proposed feature with what a person
needs to judge it (``/api/proposal/<ID>``) is worked out when the page shows it.

On 127.0.0.1 only, and it answers only to a Host that is the machine itself (a page on another site cannot read it through DNS
rebinding). Everything the page draws from the model goes in as text, never as markup. The POST routes need the per-run
token, a local Origin and a JSON body. Two of them write: intake/apply (the setup, G1: ADR 0005) and inventory/confirm and
inventory/group (the answers at G2, as ``cm features confirm`` and ``cm features group`` take them: ADR 0020).
"""

from __future__ import annotations

import errno
import hmac
import http.client
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import assess, core, features, flow, guard, hooks, intake, observe, packs, progress, project, proof, sources, status, views
from .core import CONFIG, inside, read

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


class LiveServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR lets two live servers listen on the same address.
    allow_reuse_address = os.name != "nt"
    watch = None
    builder = None

    def server_close(self) -> None:
        for worker in (self.watch, self.builder):
            if worker is not None:
                worker.stop()
        super().server_close()


@lru_cache(maxsize=8192)
def _lines(path: Path, modified: int, size: int) -> int | None:
    data = path.read_bytes()
    return None if b"\0" in data else len(data.splitlines())


def _module_lines(home: Path, roots: list[Path], rel: str) -> int | None:
    try:
        path = inside(home, rel)
        if ".git" in path.parts or not any(path.is_relative_to(root) for root in roots) or not path.is_file():
            return None
        info = path.stat()
        if info.st_size <= assess.MAX_BYTES:
            return _lines(path, info.st_mtime_ns, info.st_size)
    except (OSError, ValueError):
        pass  # Not every module denotes a file.
    return None


def feature_detail(home: Path, row: dict, rules: list[dict]) -> dict:
    base = flow.folder(home, row["id"])
    before, impl = read(base / flow.BASELINE), read(base / flow.IMPLEMENTATION)
    current = row["stage"] in ("decide", "done")
    result = read(base / flow.RESULT) if current else None
    probe = read(base / proof.PROBE)
    detail = {"differences": [], "probe": None, "tests": {}, "files": sorted((impl or {}).get("files", {}))}
    if before:
        detail["steps"] = sum(len(s["steps"]) for s in before["observed"].values())
        detail["drift"] = len(before["drift"])
    if result:
        detail["verdict"] = result["verdict"]
        detail["tests"] = result.get("tests") or {}
        detail["warnings"] = result.get("warnings", [])
        detail["time"] = result["time"]
        for d in result["differences"]:
            item = {k: str(d[k])[:200] if d[k] is not None else "なし" for k in ("old", "new") if k in d}
            detail["differences"].append({**item, "path": d["path"], "kind": d["kind"],
                                          "excerpt": [line[:500] for line in d.get("excerpt", [])]})
        detail["differenceCount"] = len(result["differences"])
        accepted = flow.acceptance(base, result)
        detail["accepted"] = bool(accepted)
        if detail["accepted"]:
            for item, decision in zip(detail["differences"], accepted["exceptions"]):
                item["reason"] = decision["reason"]
    if probe and impl and row["stage"] not in ("baseline", "migrate") and probe["implementation"] == core.digest(impl["files"]):
        detail["probe"] = {"steps": probe["steps"], "differences": len(probe["differences"]), "time": probe["time"]}
    # Never send scenario inputs (headers, credentials, etc.) to the page.
    coverage: dict[str, list[dict]] = {}
    detail["scenarioCount"] = 0
    for name, record, comparison in ((flow.SCENARIOS, before, result),
                                     ("probe-scenarios.json", probe, probe if detail["probe"] else None)):
        doc = read(base / name) or {}
        if not isinstance(doc, dict) or not isinstance(doc.get("scenarios"), list):
            continue
        fresh = comparison and record and record["scenarios"] == flow.executed(doc)
        changed = {d["path"].split("/")[0] for d in comparison["differences"]} if fresh else set()
        for scenario in doc.get("scenarios", []):
            if not isinstance(scenario, dict) or not isinstance(scenario.get("id"), str):
                continue
            detail["scenarioCount"] += 1
            sid = scenario["id"]
            state = ("different" if sid in changed else "same") if fresh else "pending"
            if isinstance(scenario.get("rules"), list):
                for rid in scenario["rules"]:
                    if isinstance(rid, str):
                        coverage.setdefault(rid, []).append({"id": sid, "probe": name != flow.SCENARIOS, "state": state})
    detail["rules"] = [{**r, "scenarios": coverage.get(r["id"], [])} for r in rules]
    return detail


def edges_from(graph: dict) -> dict[str, list[dict]]:
    """The graph's edges by the module they leave: a feature's map reads the edges of its own modules, not all of them."""
    out: dict[str, list[dict]] = {}
    for e in graph["edges"]:
        out.setdefault(e["from"], []).append(e)
    return out


def file_view(graph: dict, feature: dict, need: dict, leaving: dict[str, list[dict]] | None = None) -> dict:
    """One feature's map at the grain a person reads it: files (with the parts of each it uses), how many steps each is
    from the feature's entries, and the data it reads and writes. Module ids are ``path`` or ``path#symbol``.
    ``leaving`` is ``edges_from(graph)``, made once for all the features."""
    reached = set(need["modules"])
    leaving = edges_from(graph) if leaving is None else leaving
    agent = set(need["agentOnly"]["modules"])
    parts: dict[str, list[str]] = {}
    by_agent: dict[str, bool] = {}  # every module of the file (the whole file or its parts) is reached through agents only
    for m in need["modules"]:
        file, sep, symbol = m.partition("#")
        parts.setdefault(file, [])
        by_agent[file] = by_agent.get(file, True) and m in agent
        if sep:
            parts[file].append(symbol)
    out: dict[str, set[str]] = {}
    data: dict[str, set[str]] = {}
    for e in (e for m in need["modules"] for e in leaving.get(m, ())):
        src = e["from"].partition("#")[0]
        if e["kind"] in features.FOLLOW and e["to"] in reached:
            out.setdefault(src, set()).add(e["to"].partition("#")[0])
        elif e["kind"] in features.DATA and core.is_resource(e["to"]):
            data.setdefault(e["to"], set()).add("W" if e["kind"] == "write" else "R")
    layer = {graph["entries"][i]["module"].partition("#")[0]: 0 for i in feature["entries"] if i in graph["entries"]}
    todo = list(layer)
    while todo:
        nxt = []
        for f in todo:
            for g in sorted(out.get(f, ())):
                if g not in layer:
                    layer[g] = layer[f] + 1
                    nxt.append(g)
        todo = nxt
    files = [{"path": f, "layer": layer.get(f), "parts": sorted(set(p)), "agent": by_agent[f]} for f, p in parts.items()]
    files.sort(key=lambda x: (x["layer"] is None, x["layer"] or 0, x["path"]))
    agent_data = set(need["agentOnly"]["resources"])
    return {"files": files, "data": [{"id": r, "mode": "".join(sorted(data.get(r, {"R"}))),
                                      "agent": r in agent_data} for r in need["resources"]]}


def _add_map(home: Path, cfg: dict, model: dict) -> None:
    graph = features.graph(home)
    doc = features.load(home)
    inventory = {f["id"]: f for f in features.active(doc)}
    roots = [inside(home, c["path"]) for c in cfg["components"] if c["side"] == "legacy"]
    modules: dict = {}
    files: dict = {}
    leaving = edges_from(graph)
    order = {item["id"]: i for i, item in enumerate(model["order"])}
    model["features"].sort(key=lambda row: order.get(row["id"], -1))
    for row in model["features"]:
        feature = inventory[row["id"]]
        need = features.needs(graph, feature)
        paths = need["modules"]
        row.update(evidence=feature["evidence"], modules=paths, agentOnly=need["agentOnly"], entries=[],
                   map=file_view(graph, feature, need, leaving), transitions=features.destinations(graph, doc, need["transitions"]))
        for item in row["map"]["files"]:
            files.setdefault(item["path"], {"users": []})["users"].append(row["id"])
        for key in feature["entries"]:
            entry = graph["entries"][key]
            row["entries"].append({"name": features.label(entry) or key, "module": entry["module"]})
        for path in paths:
            modules.setdefault(path, {"users": []})["users"].append(row["id"])
        rules = [{"id": r["id"], "text": r.get("text") or r.get("name"), "path": r["path"], "line": r["line"]}
                 for r in graph["rules"].values() if r["module"] in paths]
        row["detail_ext"] = feature_detail(home, row, rules)
    counted: dict[str, int | None] = {}  # many modules (methods) share a file: count each file once

    def lines(rel: str) -> int | None:
        if rel not in counted:
            counted[rel] = _module_lines(home, roots, rel)
        return counted[rel]

    for path, module in modules.items():
        module["lines"] = lines(path.partition("#")[0])
    for path, item in files.items():
        item["lines"] = lines(path)
    model["modules"] = modules
    model["files"] = files
    # an edge that only an agent reported (no pack's detector found it) is marked, so the page can draw it apart
    model["edges"] = [{**{k: e[k] for k in ("from", "to", "kind")}, **({} if features.computed(e) else {"agent": True})}
                      for e in graph["edges"] if e["from"] in modules and
                      ((e["kind"] in features.FOLLOW and e["to"] in modules)
                       or (e["kind"] in features.DATA and core.is_resource(e["to"])))]


def _add_inventory(home: Path, m: dict) -> None:
    """While the inventory is made (before G2): the proposed features as a person reviews them, and how well each
    document matched the entries (``cm features derive``)."""
    doc = read(inside(home, core.FEATURES))
    if not isinstance(doc, dict) or not isinstance(doc.get("features"), list):
        return
    review = set(m.get("review") or [])
    m["proposals"] = [{"id": f.get("id"), "name": f.get("name"), "evidence": f.get("evidence"), "status": f.get("status"),
                       "entries": len(f.get("entries") or []), "review": f.get("id") in review,
                       "named": (f.get("named") or {}).get("by") or "entry", "settled": features.settled(f),
                       **({"area": f["area"].get("key")} if isinstance(f.get("area"), dict) else {}),
                       **({"asks": sorted({a.get("kind") for a in f["asks"] if isinstance(a, dict)})} if isinstance(f.get("asks"), list) and f["asks"] else {}),
                       **({"unused": True} if f.get("unused") and f.get("status") == "proposed" else {}),
                       **({"parts": len(f["parts"])} if isinstance(f.get("parts"), list) else {}),
                       **({"reason": str(f["reason"])} if f.get("reason") else {})}
                      for f in doc["features"] if isinstance(f, dict)]
    found = read(inside(home, sources.SOURCES / "discrepancies.json")) or {}
    m["documents"] = {"files": found.get("documents") or {}, "discrepancies": len(found.get("gaps") or [])}


PROPOSAL_FILES = 200  # the files of a proposal listed one by one; more are counted
OPERATIONS = 40  # entries of a proposal whose data is worked out one by one (each is a walk of the map)
SCREENS = 12  # screens of a proposal shown
SCREEN_ITEMS = 12  # fields and buttons shown per screen


def proposal_detail(g: dict, doc: dict, fid: str, docs: dict | None = None, bases: dict[str, dict] | None = None,
                    reached: list[str] | None = None) -> dict | None:
    """One proposed feature as a person judges it at G2, in the order they read it: what it is called and where the
    name comes from, what an agent says it does, what is asked of them (rows of a list that disagree, a single clue, an
    entry no list names, an agent's question), what backs it, its screens (titles, fields, buttons, a link to open it
    on the legacy system), its operations with what each does to the data (CRUD), the data with the names a person
    knows the tables by; then the technical part: files, transitions, rules, gaps. ``bases`` are the legacy systems by
    component (``url``, ``testOnly``), ``reached`` the URLs the crawl opened: an entry is offered to open only where
    that cannot change the system (``describe.openable``). None if the inventory has no such feature."""
    from . import describe

    f = next((x for x in doc["features"] if isinstance(x, dict) and x.get("id") == fid), None)
    if f is None:
        return None
    need = features.needs(g, f)
    view = file_view(g, f, need)
    names = describe.table_names(g, docs)
    entries, notes = [], {"summary": [], "question": [], "name": []}
    many = len(f.get("entries") or []) > OPERATIONS
    for i in f.get("entries") or []:
        e = g["entries"].get(i)
        if e is None:
            entries.append({"id": i, "name": i, "missing": True})
            continue
        details = e.get("details") if isinstance(e.get("details"), dict) else {}
        said = describe.texts(g, i)
        for kind in notes:
            notes[kind] += [{"text": x["text"], "where": describe.where(x), "entry": i} for x in said.get(kind, [])]
        own = {} if many else describe.crud(g, features.closure(g, [i])[0])
        words = list(dict.fromkeys(x["text"] for x in said.get("leads", []) + said.get("link", []) if describe.nameable(x["text"]) or len(x["text"]) >= 2))
        url = sources.entry_url(e)
        changes = any(set(v) & set("CUDXW") for v in own.values())
        system = (bases or {}).get(e.get("component") or "") or {}
        base = system.get("url") if not many and describe.openable(g, i, set(reached or []), changes, bool(system.get("testOnly"))) else None
        entries.append({"id": i, "name": features.label(e) or i, "module": e["module"], "path": e.get("path"), "line": e.get("line"),
                        **({"kind": str(details["kind"])} if details.get("kind") else {}), "words": words[:3],
                        **({"crud": own} if own else {}), "changes": changes,
                        **({"open": base.rstrip("/") + url} if base and url else {})})
    shown = []
    for i in f.get("entries") or []:
        if i not in g["entries"]:
            continue
        for s in describe.screens(g, i):
            if s in {x["module"] for x in shown} or len(shown) >= SCREENS:
                continue
            on = describe.index(g)["modules"].get(s, [])
            title = next((x for x in on if x["kind"] == "title"), None)
            shown.append({"module": s, "entry": i, **({"title": title["text"], "where": describe.where(title)} if title else {}),
                          "fields": list(dict.fromkeys(x["text"] for x in on if x["kind"] == "field"))[:SCREEN_ITEMS],
                          "buttons": list(dict.fromkeys(x["text"] for x in on if x["kind"] == "button"))[:SCREEN_ITEMS]})
    data = describe.crud(g, need["modules"])
    tables = sorted(({"id": r, "crud": c, **({"label": names[r]["text"], "labelAt": names[r]["where"]} if r in names else {}),
                      **({"agent": True} if r in need["agentOnly"]["resources"] else {})} for r, c in data.items()),
                    key=lambda t: (t["crud"] == "R", t["id"]))
    mine = set(need["modules"])
    rules = [{"id": r["id"], "text": r.get("text") or r.get("name"), "path": r["path"], "line": r["line"]}
             for r in g["rules"].values() if r["module"] in mine]
    gaps = features.gaps_of(g, feature=f)
    return {"id": f["id"], "name": f.get("name"), "status": f.get("status"), "evidence": f.get("evidence"),
            **({"reason": str(f["reason"])} if f.get("reason") else {}), "sources": f.get("sources") or {},
            "named": f.get("named") or {"by": "entry", "text": f.get("name")}, "settled": features.settled(f),
            "clues": f.get("clues") or [], "asks": f.get("asks") or [], "notes": notes, **({"unused": f["unused"]} if f.get("unused") else {}),
            "entries": entries, "screens": shown, "tables": tables, "manyEntries": many,
            "files": view["files"][:PROPOSAL_FILES], "fileCount": len(view["files"]), "data": view["data"],
            "agentOnly": {"modules": len(need["agentOnly"]["modules"]), "resources": len(need["agentOnly"]["resources"])},
            "transitions": features.destinations(g, doc, need["transitions"]), "rules": rules,
            "gaps": gaps[:10], "gapCount": len(gaps)}


def feature_page(ctx: views.Context, fid: str, docs: dict | None = None, bases: dict[str, dict] | None = None,
                 reached: list[str] | None = None) -> dict | None:
    """What a feature's page shows of the inventory, on the live page and in ``cm report --features``: the proposal's
    details with its place among the 業務, what was put into it, its 画面遷移図 and its プログラム構成図."""
    detail = proposal_detail(ctx.g, ctx.doc, fid, docs, bases, reached)
    if detail is not None:
        f = ctx.by_id.get(fid) or {}
        detail.update(area=f.get("area"), sub=f.get("sub"), parts=f.get("parts") or [], areaName=ctx.name(ctx.area.get(fid, "")),
                      flow=views.flow(ctx, fid), code=views.code(ctx, fid))
    return detail


def change_inventory(home: Path, op: str, form) -> dict:
    """An answer given on the page at G2, taken as the command line takes it (ADR 0020): ``confirm`` is
    ``cm features confirm --ids``, ``group`` is ``cm features group`` (a name, entries put together or moved, an
    exclusion with its reason). The same checks refuse the same answers; the event log says it came from the page."""
    core.require(isinstance(form, dict), "JSON のオブジェクトを送ってください。")
    if op == "confirm":
        ids = form.get("ids")
        core.require(isinstance(ids, list) and ids and all(isinstance(i, str) for i in ids), "確定する機能の ID を指定してください。")
        result = features.confirm_saved(home, ids)
        done = result["confirmed"]
        note = ("ライブ画面で確定: " + "、".join(done[:5]) + (f" ほか {len(done) - 5} 件" if len(done) > 5 else "")) if done else "ライブ画面で確定（変更なし）"
    elif op == "areas":
        result = features.areas_saved(home, form)
        note = "ライブ画面で業務を変更: " + "、".join([*result.get("renamed", []), *result.get("moved", [])][:5])
    else:
        result = features.group_saved(home, form)
        note = "ライブ画面でまとめ方を変更: " + "、".join(result["made"][:5]) + (f"（問題 {result['problems']} 件）" if result["problems"] else "")
    status.refresh(home)
    core.event(home, cmd="features " + op, code=0, note=note)
    return result


def active_packs(home: Path, cfg: dict) -> list[dict]:
    return [{"id": p["id"], "title": p["title"], "reason": p["reason"]} for p in packs.resolve(home, cfg)]


def seal_state(home: Path, cfg: dict, known: dict | None = None) -> str:
    return guard.check(home, cfg, known)["state"] if inside(home, guard.SEAL).exists() else "unsealed"


class Watch:
    """The slow facts of the live page, kept fresh by a background thread while a page keeps asking, so that a request
    never waits for them: whether each system answers (a refused connection takes about two seconds on Windows),
    whether the legacy code still matches its seal (every file is hashed) and which packs apply (may list the files).
    The thread stops when no page has asked for a while."""

    UP_SECONDS, SLOW_SECONDS, IDLE_SECONDS = 5.0, 30.0, 10.0

    def __init__(self, home: Path) -> None:
        self.home = home
        self.facts: dict = {}
        self.known: dict = {}  # file stamps and hashes of the last seal check: only changed files are hashed again
        self.asked = 0.0
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.again = threading.Event()  # the configuration changed: look again now
        self.stopping = threading.Event()

    def ask(self) -> dict:
        with self.lock:
            self.asked = time.monotonic()
            if not (self.thread and self.thread.is_alive()) and not self.stopping.is_set():
                self.thread = threading.Thread(target=self._run, name="cm-live-watch", daemon=True)
                self.thread.start()
            return dict(self.facts)

    def peek(self) -> dict:
        """The facts as far as they are known, without keeping the watcher going (only a page does that)."""
        with self.lock:
            return dict(self.facts)

    def stop(self) -> None:
        self.stopping.set()

    def _run(self) -> None:
        up_at = slow_at = float("-inf")
        while not self.stopping.is_set() and time.monotonic() - self.asked < self.IDLE_SECONDS:
            if self.again.is_set():
                self.again.clear()
                up_at = slow_at = float("-inf")
            try:
                cfg = project.load(self.home) if inside(self.home, CONFIG).exists() else None
            except core.Problem:
                cfg = None
            if cfg is not None:
                if time.monotonic() - up_at >= self.UP_SECONDS:
                    urls = {c["id"]: c["url"] for c in cfg["components"] if c.get("url")}
                    with ThreadPoolExecutor(max(1, len(urls))) as pool:  # each refused connection waits on its own
                        up = dict(zip(urls, pool.map(observe.is_up, urls.values())))
                    with self.lock:
                        self.facts["up"] = up
                    up_at = time.monotonic()
                if time.monotonic() - slow_at >= self.SLOW_SECONDS:
                    found = {"active": active_packs(self.home, cfg), "seal": seal_state(self.home, cfg, self.known)}
                    with self.lock:
                        self.facts.update(found)
                    slow_at = time.monotonic()
            self.stopping.wait(0.25)


# Written while a command runs, never read by the model: the progress of runs, system logs, the canary's backup and
# the observed bodies (the model reads the baseline and result files that name them). Watching them would build the
# model again at every heartbeat.
UNWATCHED_DIRS = {"runs", "logs", "canary", "observed"}
UNWATCHED_FILES = {"progress.jsonl", "progress.1.jsonl", "activity.jsonl", "activity.1.jsonl", "canary-pending.json"}


def _listing(folder: Path, rows: list) -> None:
    try:
        with os.scandir(folder) as found:
            for entry in found:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name not in UNWATCHED_DIRS:
                        _listing(Path(entry.path), rows)
                elif entry.is_file(follow_symlinks=False) and entry.name not in UNWATCHED_FILES:
                    info = entry.stat(follow_symlinks=False)  # from the listing itself on Windows: no file is opened
                    rows.append((entry.path, info.st_mtime_ns, info.st_size))
    except OSError:
        pass


def model_inputs(home: Path, facts: dict, known: dict) -> str:
    """A cheap fingerprint of what the model is built from: every file under analysis/, migration/ and .modernize/ (by
    time and size), the new-code files the features registered, and the slow facts. The same fingerprint gives the same
    model, so the live page builds it again only when one of them changed. ``known`` keeps each implementation.json's
    file list between calls."""
    rows: list = []
    for name in ("analysis", "migration", ".modernize"):
        _listing(home / name, rows)
    for path, *stamp in [r for r in rows if os.path.basename(r[0]) == flow.IMPLEMENTATION]:
        if known.get(path, (None,))[0] != stamp:
            try:
                known[path] = (stamp, sorted((read(Path(path)) or {}).get("files") or {}))
            except core.Problem:
                known[path] = (stamp, [])
        for rel in known[path][1]:
            try:
                info = os.stat(home / rel)
                rows.append((rel, info.st_mtime_ns, info.st_size))
            except (OSError, ValueError):
                rows.append((rel, None, None))
    return core.digest({"files": sorted(rows), "facts": json.dumps(facts, sort_keys=True, default=str)})


def build_model(home: Path, facts: dict | None = None, seen: dict | None = None) -> dict:
    """The page's model. With ``facts`` (from a Watch) the slow parts come from there, as far as they are known;
    without, everything is computed here (the command line and tests). With ``seen``, a registered new-code file whose
    time and size are unchanged keeps its last digest (flow.SEEN)."""
    token = flow.SEEN.set(seen)
    try:
        return _build_model(home, facts)
    finally:
        flow.SEEN.reset(token)


def _build_model(home: Path, facts: dict | None) -> dict:
    m = status.model(home, (facts or {}).get("active"))  # not known yet: worked out here once (files listed lazily)
    cfg = project.load(home) if inside(home, CONFIG).exists() else None
    systems = []
    if cfg is not None:
        if m["features"]:
            _add_map(home, cfg, m)
        elif m.get("phase") == "discover":
            _add_inventory(home, m)
        for c in cfg["components"]:
            if not c.get("url"):
                continue
            up = facts.get("up", {}).get(c["id"]) if facts is not None else observe.is_up(c["url"])
            systems.append({"id": c["id"], "side": c["side"], "url": c["url"], "up": up})  # None: not known yet
        m["goal"] = cfg.get("goal", "")
        m["seal"] = facts.get("seal", "checking") if facts is not None else seal_state(home, cfg)
    m["systems"] = systems
    m["assessment"] = read(inside(home, "analysis/assessment.json"))
    m["doctor"] = read(inside(home, core.STATE / "doctor.json"))
    m["events"] = core.events(home, 40)[::-1]
    m["generatedAt"] = core.now()
    m["version"] = core.digest({k: v for k, v in m.items() if k != "generatedAt"})[:12]
    return m


def _bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


# what the lists need of a feature's comparison; the rest is sent with the feature (/api/feature/<ID>)
SUMMARY_DETAIL = ("verdict", "accepted", "differenceCount", "scenarioCount")


def summary_row(row: dict, files: dict) -> dict:
    """A feature as the lists show it: its map, modules and comparison details are left out, and counted."""
    out = {k: v for k, v in row.items() if k not in ("map", "modules", "agentOnly", "detail_ext", "entries", "transitions")}
    if "entries" in row:
        out["entries"] = [{"name": e["name"]} for e in row["entries"]]
    if "detail_ext" in row:
        out["detail_ext"] = {k: row["detail_ext"][k] for k in SUMMARY_DETAIL if k in row["detail_ext"]}
    if row.get("proof"):  # the verdict and each check's state: the reasons are in the feature's details
        out["proof"] = {**row["proof"], "checks": [{k: c[k] for k in ("id", "name", "status") if k in c}
                                                    for c in row["proof"].get("checks", [])]}
    if "map" in row:
        paths = [x["path"] for x in row["map"]["files"]]
        out["size"] = {"files": len(paths), "shared": sum(len(files.get(p, {}).get("users", ())) > 1 for p in paths),
                       "data": len(row["map"]["data"])}
    return out


class Snapshot:
    """One built model, in the pieces the page asks for: the summary every view reads (``/api/model``), one feature
    with its details and map (``/api/feature/<ID>``), and the files and data shared between features (``/api/map``).
    A piece is put together when first asked for and kept with the model it came from."""

    def __init__(self, model: dict, home: Path | None = None) -> None:
        self.home = home
        self.version = model.get("version")
        self.listed = bool(model.get("proposals") or model.get("features"))  # there is an inventory, before G2 or after it
        self.inventory: tuple[dict, dict] | None = None  # the graph and the inventory, read when a view first needs them
        self.context: views.Context | None = None  # what the 業務 views need, worked out when one is first asked for
        self.review = set(model.get("review") or [])
        self.lock = threading.Lock()
        rows = model.get("features") or []
        self.rows = {r["id"]: r for r in rows}
        self.files = model.get("files") or {}
        self.edges: dict[str, list[dict]] = {}
        for e in model.get("edges") or []:
            self.edges.setdefault(e["from"], []).append(e)
        if "error" in model:
            self.body = _bytes({"error": model["error"]})
        else:
            # the rows are in the order of work already: the order itself (with its counts) is not drawn
            brief = {k: v for k, v in model.items() if k not in ("modules", "files", "edges", "features", "order")}
            self.body = _bytes({**brief, "features": [summary_row(r, self.files) for r in rows], "fileCount": len(self.files)})
        self.parts: dict[str, bytes | None] = {}

    def file_edges(self, row: dict) -> list[list]:
        """The feature's module edges joined into file edges; a file edge is the agent's only if every edge behind it is.
        Only edges within the feature: not a transition to another feature's entry, nor into another feature's code."""
        pairs: dict[tuple[str, str], bool] = {}
        mine = set(row.get("modules") or [])
        for module in mine:
            for e in self.edges.get(module, ()):
                if e["kind"] not in features.DATA and e["to"] not in mine:
                    continue
                a = e["from"].partition("#")[0]
                b = e["to"] if e["kind"] in features.DATA else e["to"].partition("#")[0]
                if a != b:
                    pairs[(a, b)] = pairs.get((a, b), True) and bool(e.get("agent"))
        return [[a, b, agent] for (a, b), agent in pairs.items()]

    def feature(self, fid: str) -> bytes | None:
        key = "feature:" + fid
        if key not in self.parts:
            row = self.rows.get(fid)
            self.parts[key] = None if row is None else _bytes({
                **row, "version": self.version, "fileEdges": self.file_edges(row),
                "fileInfo": {x["path"]: self.files[x["path"]] for x in (row.get("map") or {"files": []})["files"]
                             if x["path"] in self.files}})
        return self.parts[key]

    def _read(self) -> None:
        with self.lock:
            if self.inventory is None:
                cfg = read(inside(self.home, core.CONFIG)) or {}
                bases = {c["id"]: {"url": c["url"], "testOnly": bool(c.get("testOnly"))} for c in cfg.get("components", [])
                         if isinstance(c, dict) and c.get("side") == "legacy" and isinstance(c.get("url"), str)}
                crawl = read(inside(self.home, sources.SOURCES / "crawl.json")) or {}
                self.inventory = (features.graph(self.home), features.load(self.home),
                                  read(inside(self.home, sources.SOURCES / "documents.json")) or {}, bases, crawl.get("reached") or [])
            if self.context is None:
                self.context = views.Context(*self.inventory[:3])

    def proposal(self, fid: str) -> bytes | None:
        key = "proposal:" + fid
        if key not in self.parts:
            if self.home is None or not self.listed:
                return None
            self._read()
            detail = feature_page(self.context, fid, *self.inventory[2:])
            self.parts[key] = None if detail is None else _bytes({**detail, "version": self.version})
        return self.parts[key]

    def areas(self) -> bytes | None:
        """The 業務 view of the inventory (``views.overview``): the tree, the 業務機能構成表, the CRUD図, the 業務関連図
        and the 共通部品一覧 draw from it."""
        if "areas" not in self.parts:
            if self.home is None or not self.listed:
                return None
            self._read()
            self.parts["areas"] = _bytes({**views.overview(self.context, self.review), "version": self.version})
        return self.parts["areas"]

    def map(self) -> bytes:
        if "map" not in self.parts:
            self.parts["map"] = _bytes({
                "version": self.version, "fileCount": len(self.files),
                "files": {p: x for p, x in self.files.items() if len(x["users"]) > 1},
                "data": {fid: r["map"]["data"] for fid, r in self.rows.items() if r.get("map")}})
        return self.parts["map"]


class Builder:
    """Builds the page's model in a background thread whenever what it is built from changes, so that a request
    answers at once with the last model built (a large system's model takes seconds). Like the Watch, it runs only while
    a page keeps asking; it reads the Watch's facts without keeping the Watch going."""

    CHECK_SECONDS, IDLE_SECONDS, FIRST_WAIT = 0.5, 10.0, 30.0

    def __init__(self, home: Path, watch: Watch) -> None:
        self.home, self.watch = home, watch
        self.snapshot: Snapshot | None = None
        self.inputs: str | None = None
        self.known: dict = {}
        self.seen: dict = {}
        self.asked = 0.0
        self.started = self.finished = 0  # looks at the inputs, counted
        self.need = 0  # the first look that began after a change saved through the page
        self.cond = threading.Condition()
        self.thread: threading.Thread | None = None
        self.again = threading.Event()
        self.stopping = threading.Event()

    def changed(self) -> None:
        """Something was saved through the page: the next answer waits for a model that has it."""
        with self.cond:
            self.need = self.started + 1
            self.inputs = None
            self.again.set()

    def ask(self, wait: bool = True) -> Snapshot | None:
        """The last model built. Only the first request (or one after a change saved through the page) waits for one;
        with ``wait`` false, none does (the event stream asks every half second)."""
        with self.cond:
            self.asked = time.monotonic()
            if self.thread is None and not self.stopping.is_set():
                self.thread = threading.Thread(target=self._run, name="cm-live-model", daemon=True)
                self.thread.start()
            if wait:
                self.cond.wait_for(lambda: self.stopping.is_set() or (self.snapshot is not None and self.finished >= self.need),
                                   self.FIRST_WAIT)
            return self.snapshot

    def stop(self) -> None:
        self.stopping.set()
        with self.cond:
            self.cond.notify_all()

    def _run(self) -> None:
        while True:
            with self.cond:  # decided under the lock that ask() starts a thread under: no request waits for a thread that left
                if self.stopping.is_set() or time.monotonic() - self.asked >= self.IDLE_SECONDS:
                    self.thread = None
                    self.cond.notify_all()
                    return
                self.started += 1
                look = self.started
            facts = self.watch.peek()
            try:
                inputs = model_inputs(self.home, facts, self.known)
                if inputs != self.inputs:
                    snapshot = Snapshot(build_model(self.home, facts, self.seen), self.home)
                    with self.cond:
                        self.snapshot, self.inputs = snapshot, inputs
            except Exception as exc:  # noqa: BLE001 - the thread must not die: the page shows why, and the next look tries again
                text = str(exc) if isinstance(exc, core.Problem) else f"ライブ画面のモデルを作れませんでした: {exc!r}"
                with self.cond:
                    self.snapshot, self.inputs = Snapshot({"error": text}), None
            with self.cond:
                self.finished = look
                self.cond.notify_all()
            self.again.wait(self.CHECK_SECONDS)
            self.again.clear()


def _home_id(home: Path) -> str:
    return core.digest(os.path.normcase(str(home.resolve())))


def stop(home: Path, port: int | None = None) -> None:
    """Ask only the live server for this Home to stop. Never terminate a process by port."""
    if port is None:
        for event in reversed(core.events(home, 10000)):
            if event.get("cmd") != "serve":
                continue
            match = re.fullmatch(r"http://127\.0\.0\.1:(\d{1,5})/", event.get("note") or "")
            if match:
                port = int(match[1])
                break
        else:
            port = 8765
    core.require(0 < port <= 65535, "停止するポートは 1〜65535 で指定してください。")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/api/server")
        response = conn.getresponse()
        core.require(response.status == 200, f"ポート {port} に停止操作に対応したライブ画面がありません。")
        info = json.loads(response.read(1024))
        core.require(isinstance(info, dict) and info.get("home") == _home_id(home)
                     and isinstance(info.get("token"), str) and re.fullmatch(r"[a-zA-Z0-9_-]{32}", info["token"]),
                     f"ポート {port} はこの作業フォルダのライブ画面ではありません。")
        conn.request("POST", "/api/stop", body=b"{}", headers={"Content-Type": "application/json", "X-CM-Token": info["token"]})
        response = conn.getresponse()
        core.require(response.status == 200 and json.loads(response.read(1024)) == {"stopping": True},
                     f"ライブ画面の停止に失敗しました（ポート {port}）。")
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
        raise core.Problem(f"ポート {port} のライブ画面に接続できません。作業フォルダと --port を確認してください。") from exc
    finally:
        conn.close()
    print(f"ライブ画面に停止を要求しました（ポート {port}）。")


EVENT_POLL, RUNS_SECONDS, PING_SECONDS = 0.5, 2.0, 15.0
POSTS = ("/api/intake/check", "/api/intake/apply", "/api/intake/preview", "/api/inventory/confirm", "/api/inventory/group",
         "/api/inventory/areas", "/api/stop")


def _event(name: str, data, event_id: str | None = None) -> str:
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def make_server(home: Path, port: int = 8765) -> ThreadingHTTPServer:
    watch = Watch(home)
    builder = Builder(home, watch)
    token = secrets.token_urlsafe(24)
    write_lock = threading.Lock()
    stopping = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        server_version = "cm-live"

        def log_message(self, *args):  # noqa: D102
            pass

        def _send(self, code: int, body: bytes, kind: str, etag: str | None = None) -> None:
            self.send_response(code)
            if etag:
                self.send_header("ETag", f'"{etag}"')
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body)

        def _local(self) -> bool:
            host = self.headers.get("Host") or ""
            host = "[::1]" if host.startswith("[") else host.rsplit(":", 1)[0]
            return host in LOCAL_HOSTS

        def _json(self, code: int, data) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _events(self) -> None:
            """Server-sent events. ``progress``: each new record of the progress log; ``activity``: each new record of the
            agent's activity log (the hooks write it). An event's id is where it leaves both logs (``<progress>.<activity>``
            byte offsets): a page that connects again sends it as Last-Event-ID and misses nothing. ``runs``: the last
            runs, when one starts or ends and when a step changes (checked every few seconds: a run whose process went
            away shows as interrupted). ``model``: the version of a newly built model. A comment every 15 seconds keeps
            the line open."""
            logs = (progress.LOG, hooks.ACTIVITY)
            last = (self.headers.get("Last-Event-ID") or "").split(".")
            offsets = []
            for n, log in enumerate(logs):
                try:
                    offsets.append(int(last[n]))
                except (IndexError, ValueError):  # a new page: from now on (the runs event says where each run is)
                    try:
                        offsets.append((home / log).stat().st_size)
                    except OSError:
                        offsets.append(0)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            runs, runs_at, version, quiet = None, float("-inf"), None, time.monotonic()
            try:
                while not (stopping.is_set() or builder.stopping.is_set()):
                    watch.ask()  # a page is open: keep its facts and its model fresh
                    snapshot = builder.ask(wait=False)
                    before = offsets[1]  # each id says what was sent before it: the progress first, then the activity
                    found, offsets[0] = progress.tail(home, offsets[0])
                    done, offsets[1] = progress.tail(home, offsets[1], log=hooks.ACTIVITY)
                    chunks = [_event("progress", rec, f"{at}.{before}") for rec, at in found]
                    chunks += [_event("activity", rec, f"{offsets[0]}.{at}") for rec, at in done]
                    if any(rec.get("phase") in ("start", "end", "step") for rec, _ in found) or time.monotonic() - runs_at >= RUNS_SECONDS:
                        now_runs, runs_at = progress.view(home), time.monotonic()
                        if now_runs != runs:
                            runs = now_runs
                            chunks.append(_event("runs", runs))
                    if snapshot is not None and snapshot.version and snapshot.version != version:
                        version = snapshot.version
                        chunks.append(_event("model", {"version": version}))
                    if not chunks and time.monotonic() - quiet >= PING_SECONDS:
                        chunks.append(": ping\n\n")
                    if chunks:
                        self.wfile.write("".join(chunks).encode("utf-8"))
                        self.wfile.flush()
                        quiet = time.monotonic()
                    builder.stopping.wait(EVENT_POLL)
            except OSError:  # the page went away
                return

        def do_POST(self):  # noqa: N802
            path = urllib.parse.urlsplit(self.path).path
            origin = self.headers.get("Origin")
            same = origin is None or origin in {f"http://{host}:{self.server.server_port}" for host in LOCAL_HOSTS}
            ok = (self._local() and same and path in POSTS
                  and (self.headers.get("Content-Type") or "").split(";")[0].strip() == "application/json"
                  and hmac.compare_digest(self.headers.get("X-CM-Token") or "", token))
            size = int(self.headers.get("Content-Length") or 0)
            if not ok:
                if size <= 262144:  # read first: a socket closed with unread data is reset on Windows, and the refusal lost
                    self.rfile.read(size)
                return self._send(403, "Forbidden".encode(), "text/plain; charset=utf-8")
            if size > 262144:
                return self._json(413, {"error": "入力が大きすぎます。"})
            try:
                form = json.loads(self.rfile.read(size).decode("utf-8"))
                with write_lock:
                    if stopping.is_set():
                        return self._json(409, {"error": "ライブ画面を停止しています。"})
                    if path == "/api/stop":
                        stopping.set()
                        try:
                            self._json(200, {"stopping": True})
                        finally:
                            self.server.shutdown()  # request handler runs outside serve_forever
                        return
                    if path.startswith("/api/inventory/"):
                        result = change_inventory(home, path.rsplit("/", 1)[1], form)
                        builder.changed()
                        return self._json(200, result)
                    if path.endswith("/check"):
                        return self._json(200, intake.check(home, form))
                    if path.endswith("/preview"):
                        return self._json(200, intake.preview(home, form))
                    result = intake.apply(home, form)
                    watch.again.set()
                    builder.changed()
                    core.event(home, cmd="intake", code=0, note=f"初期設定を保存しました（{result['system']}）")
                    return self._json(200, result)
            except (core.Problem, ValueError) as exc:
                return self._json(400, {"error": str(exc)})

        def do_GET(self):  # noqa: N802
            if not self._local():
                return self._send(403, "Forbidden".encode(), "text/plain; charset=utf-8")
            path = urllib.parse.urlsplit(self.path).path
            if path == "/":
                return self._send(200, PAGE.replace("__CM_TOKEN__", token).encode("utf-8"), "text/html; charset=utf-8")
            if path == "/api/server":
                return self._json(200, {"home": _home_id(home), "token": token})
            if path == "/api/intake":
                try:
                    cfg = project.load(home) if inside(home, CONFIG).exists() else None
                except core.Problem:
                    cfg = None
                form = intake.to_form(cfg) if cfg is not None else intake.draft(home)["form"]  # nothing saved yet: what the folder suggests
                return self._json(200, {"token": token, "exists": cfg is not None, "scan": intake.scan(home), "form": form})
            if path == "/healthz":
                return self._send(200, b"ok", "text/plain")
            if path == "/api/events":
                return self._events()
            if path == "/api/runs":
                return self._json(200, progress.view(home))
            if path in VENDOR:  # a library the page uses, as it was published (see its license next to it)
                return self._send(200, VENDOR[path], "text/javascript; charset=utf-8")
            if path in ("/api/model", "/api/map", "/api/areas") or path.startswith(("/api/feature/", "/api/proposal/")):
                watch.ask()  # a page is open: keep the slow facts fresh
                snapshot = builder.ask()
                if snapshot is None:
                    return self._json(503, {"error": "ライブ画面のモデルを作成しています。しばらくお待ちください。"})
                kind = "application/json; charset=utf-8"
                if path == "/api/map":
                    return self._send(200, snapshot.map(), kind)
                if path == "/api/areas":
                    try:
                        body = snapshot.areas()
                    except core.Problem as exc:
                        return self._json(409, {"error": str(exc)})
                    return self._send(200, body, kind) if body is not None else self._json(404, {"error": "機能一覧がまだありません。"})
                if path.startswith(("/api/feature/", "/api/proposal/")):
                    which, _, fid = path.removeprefix("/api/").partition("/")
                    fid = urllib.parse.unquote(fid)
                    try:
                        body = snapshot.feature(fid) if which == "feature" else snapshot.proposal(fid)
                    except core.Problem as exc:
                        return self._json(409, {"error": str(exc)})
                    return self._send(200, body, kind) if body is not None else self._json(404, {"error": f"機能が見つかりません: {fid}"})
                if snapshot.version and self.headers.get("If-None-Match") == f'"{snapshot.version}"':
                    return self._send(304, b"", kind, snapshot.version)  # the page has it already
                return self._send(200, snapshot.body, kind, snapshot.version)
            self._send(404, b"not found", "text/plain")

    try:
        server = LiveServer(("127.0.0.1", port), Handler)
        server.watch, server.builder = watch, builder
        return server
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) != 10048:
            raise
        raise core.Problem(f"ポート {port} は使用中です。起動中の cm serve を Ctrl+C で停止してから再起動するか、"
                           "別のポートを --port で指定してください。") from exc


def serve(home: Path, port: int = 8765, open_browser: bool = False) -> None:
    server = make_server(home, port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"ライブ画面: {url}\n作業フォルダ: {home}\n停止: 画面の「サーバーを停止」、Ctrl+C または cm serve --stop --port {server.server_port}", flush=True)
    core.event(home, cmd="serve", note=url)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever(poll_interval=0.05)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


LIVE = Path(__file__).with_name("live")


def _page() -> str:
    """Keep the response self-contained so the local-only CSP needs no asset routes."""
    html = (LIVE / "index.html").read_text(encoding="utf-8")
    styles = (LIVE / "style.css").read_text(encoding="utf-8")
    scripts = ("dom.js", "dashboard.js", "maps.js", "detail.js", "diagrams.js", "areas.js", "inventory.js", "intake.js")
    js = "\n".join((LIVE / name).read_text(encoding="utf-8") for name in scripts)
    return html.replace("/* styles */", styles).replace("/* scripts */", js)


PAGE = _page()
VENDOR = {"/vendor/elk.js": (LIVE / "vendor/elk.bundled.js").read_bytes()}
