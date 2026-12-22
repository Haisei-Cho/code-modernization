"""What the 業務機能構成表 pages draw, worked out from the evidence and the inventory (ADR 0022): the 業務 with their
中分類 and features, how the 業務 use each other (業務関連図), what each 業務 does to which table (CRUD図), what is
common (共通部品一覧), and for one feature its 画面遷移図 and プログラム構成図.

A file the code of three or more 業務 reaches is a common part; a table that most 業務 read (who may sign in, the
staff) is read by everyone and says nothing of one 業務: it is left out of the maps and the 業務's CRUD, and listed
once. The diagrams show what a person can read: a screen flow of at most ``FLOW_NODES`` screens, a code map of the
files on a path from the feature's entries to the tables that tell it apart, at most ``OWN_FILES`` of its own and
``SHARED_FILES`` common parts."""

from __future__ import annotations

from collections import Counter, defaultdict

from . import areas, describe, features, sources

COMMON_PART = 3
EVERYONE = 0.6
MASTER = 3  # a table this many 業務 read and one writes: a master the others look up
FLOW_NODES, OWN_FILES, SHARED_FILES, TABLES_SHOWN, ENTRY_PATHS = 36, 20, 12, 16, 12
PARTS_SHOWN = 300
WRITES = set("CUDXW")


class Context:
    """The graph and the inventory, with what every view needs worked out once: each feature's 業務, the code it
    reaches and the tables it uses, who opens whom, the common parts and the tables everyone reads."""

    def __init__(self, g: dict, doc: dict, docs: dict | None = None) -> None:
        self.g, self.doc = g, doc
        self.rows = [f for f in doc["features"] if isinstance(f, dict) and f.get("entries")]
        self.by_id = {f["id"]: f for f in self.rows}
        self.area = {f["id"]: (f.get("area") or {}).get("key") or areas.LOOSE for f in self.rows}
        self.names = {k: v.get("name", k) for k, v in (doc.get("areas") or {}).items()}
        self.owner = {i: f["id"] for f in self.rows for i in f["entries"] if i in g["entries"]}
        self.reach = {f["id"]: features._reach(g, [i for i in f["entries"] if i in g["entries"]]) for f in self.rows}
        self.crud = {fid: describe.crud(g, r) for fid, r in self.reach.items()}
        # by the 業務 each would be in: what is 共通 now was opened from those
        self.into, self.out = areas.opened(g, self.rows, {f["id"]: (f.get("area") or {}).get("home") or self.area[f["id"]] for f in self.rows})
        self.labels = describe.table_names(g, docs)
        real = lambda keys: keys - {areas.LOOSE, areas.COMMON}  # noqa: E731
        file_areas: dict[str, set[str]] = defaultdict(set)
        for fid, reached in self.reach.items():
            for m in reached:
                file_areas[m.partition("#")[0]].add(self.area[fid])
        self.file_areas = {p: real(s) for p, s in file_areas.items()}
        self.shared = {p for p, s in self.file_areas.items() if len(s) >= COMMON_PART}
        self.readers: dict[str, set[str]] = defaultdict(set)
        self.writers: dict[str, Counter] = defaultdict(Counter)
        for fid, used in self.crud.items():
            for t, letters in used.items():
                self.readers[t].add(self.area[fid])
                if set(letters) & WRITES:
                    self.writers[t][self.area[fid]] += 1
        placed = real(set(self.area.values()))
        self.everyone = {t for t, s in self.readers.items() if len(placed) >= 3 and len(real(s)) >= EVERYONE * len(placed)}
        idx = describe.index(g)
        self.screen_files = {m for m, xs in idx["modules"].items() if any(x["kind"] in describe.SCREEN for x in xs)}
        out_edges = describe._out(g)  # where entries are declared and the framework dispatches them to code: not processing
        self.declarations = {e["module"].partition("#")[0] for e in g["entries"].values()
                             if "#" in e["module"] and any(k == "dispatch" for _, k in out_edges.get(e["module"], []))}
        self.page_targets: dict[str, set[str]] = defaultdict(set)  # a page -> the entries its links and buttons open
        for i, xs in idx["entries"].items():
            for x in xs:
                if x["kind"] in ("link", "button", "menu") and x.get("path"):
                    self.page_targets[x["path"]].add(i)

    def name(self, key: str) -> str:
        return self.names.get(key, key)

    def opens_from(self, fid: str) -> set[str]:
        return {self.area[s] for s in self.into.get(fid, ()) if s in self.area}


def overview(ctx: Context, review: set[str] | None = None) -> dict:
    """The 業務 and their features (the tree and the 業務機能構成表), how they use each other, the CRUD of each 業務,
    and the common screens, parts and masters."""
    review = review or set()
    rows = []
    for f in ctx.rows:
        a = f.get("area") or {}
        crud = {t.removeprefix("db:"): c for t, c in ctx.crud[f["id"]].items() if t not in ctx.everyone or set(c) & WRITES}
        rows.append({"id": f["id"], "name": f.get("name"), "area": ctx.area[f["id"]], "sub": (f.get("sub") or {}).get("key", ""),
                     "status": f.get("status"), "settled": features.settled(f), "review": f["id"] in review,
                     "entries": len(f["entries"]), "by": a.get("by", "none"), "why": a.get("why", ""),
                     **({"agree": a["agree"]} if a.get("agree") else {}), **({"against": a["against"]} if a.get("against") else {}),
                     **({"home": a["home"]} if a.get("home") else {}), **({"parts": len(f["parts"])} if f.get("parts") else {}),
                     **({"usedBy": a["usedBy"]} if a.get("usedBy") else {}), **({"unused": True, "ids": f["entries"], "areaName": ctx.name(ctx.area[f["id"]]),
                         "url": features.label(ctx.g["entries"].get(f["entries"][0]) or {})}
                        if f.get("unused") and f.get("status") == "proposed" else {}),
                     **({"asks": sorted({x.get("kind") for x in f["asks"] if isinstance(x, dict)})} if f.get("asks") else {}),
                     "crud": crud, "opens": sorted(ctx.out.get(f["id"], ())), "openedBy": sorted(ctx.into.get(f["id"], ()))})
    summary = [s for s in areas.summary(ctx.doc) if s["features"]]  # not one that only candidates for unused are in
    for s in summary:
        mine = [r for r in rows if r["area"] == s["key"] and not r.get("unused")]
        s["review"] = sum(1 for r in mine if r["review"])
        s["why"] = Counter(r["by"] for r in mine).most_common()
    relations: Counter = Counter()
    for fid, targets in ctx.out.items():
        for t in targets:
            a, b = ctx.area.get(fid), ctx.area.get(t)
            if a and b and a != b and b != areas.COMMON:
                relations[(a, b, "遷移")] += 1
    owner = {t: c.most_common(1)[0][0] for t, c in ctx.writers.items()}
    for t, readers in ctx.readers.items():
        if t in ctx.everyone or t not in owner:
            continue
        for r in readers:
            if r != owner[t] and r != areas.COMMON:
                relations[(owner[t], r, "データ")] += 1
    tables = []
    for t in sorted(ctx.readers):
        by_area: dict[str, set[str]] = defaultdict(set)
        for fid, used in ctx.crud.items():
            if t in used:
                by_area[ctx.area[fid]] |= set(used[t])
        tables.append({"id": t.removeprefix("db:"), **({"label": ctx.labels[t]["text"]} if t in ctx.labels else {}),
                       **({"owner": owner[t]} if t in owner else {}), **({"everyone": True} if t in ctx.everyone else {}),
                       "areas": {a: "".join(ch for ch in "CRUDXW" if ch in cs) for a, cs in sorted(by_area.items())}})
    # with no 業務 of its own, or one that three or more others open as well
    common_screens = [{"id": r["id"], "name": r["name"], **({} if r["area"] == areas.COMMON else {"area": r["area"]}), "areas": sorted(ctx.opens_from(r["id"]) - {areas.COMMON})}
                      for r in rows if r["area"] == areas.COMMON or r.get("usedBy")]
    common_screens.sort(key=lambda x: (-len(x["areas"]), x["id"]))
    parts = sorted(ctx.shared, key=lambda p: (-len(ctx.file_areas[p]), p))
    masters = [{"id": t.removeprefix("db:"), **({"label": ctx.labels[t]["text"]} if t in ctx.labels else {}), "owner": owner[t],
                "readers": len(ctx.readers[t] - {owner[t], areas.COMMON, areas.LOOSE})}
               for t in owner if t not in ctx.everyone and len(ctx.readers[t] - {owner[t], areas.COMMON, areas.LOOSE}) >= MASTER - 1]
    masters.sort(key=lambda x: (-x["readers"], x["id"]))
    return {"areas": summary, "features": rows, "relations": [[a, b, k, n] for (a, b, k), n in sorted(relations.items())],
            "tables": tables, "everyone": sorted(t.removeprefix("db:") for t in ctx.everyone),
            "common": {"screens": common_screens, "parts": [{"path": p, "areas": len(ctx.file_areas[p])} for p in parts[:PARTS_SHOWN]],
                       "partsTotal": len(parts), "masters": masters}}


def _title(g: dict, path: str) -> str | None:
    return next((x["text"] for x in describe.index(g)["modules"].get(path, []) if x["kind"] == "title"), None)


def flow(ctx: Context, fid: str) -> dict | None:
    """The 画面遷移図 of one feature: its screens and operations, the screens they show, and where its links and
    forwards lead: a screen of its own, another feature of the same 業務, or another 業務 (one node each, with how
    many of its features). ``n``: [kind, label, more], ``e``: [from, to, 表示 | 遷移 | 転送]; ``hidden``: screens not
    drawn."""
    f = ctx.by_id.get(fid)
    if f is None:
        return None
    g = ctx.g
    mine = [i for i in f["entries"] if i in g["entries"]]
    inner, labels, kinds, more = set(mine), {}, {}, {}
    edges: Counter = Counter()

    def add(k: str, label: str, kind: str, extra=None) -> None:
        labels.setdefault(k, label)
        kinds.setdefault(k, kind)
        if extra is not None:
            more.setdefault(k, extra)

    def key(i: str) -> str:
        module = g["entries"][i]["module"]  # a page is its screen; an operation is a step between screens
        return module if "#" not in module and module in ctx.screen_files else i

    for i in mine:
        k = key(i)
        e = g["entries"][i]
        add(k, _title(g, k) or sources.entry_url(e) or str(e.get("name") or i), "screen" if k != i else "action", k if k != i else None)
    reached: dict[str, set[str]] = defaultdict(set)

    def target(t: str) -> str:
        if t in inner:
            return key(t)
        other = ctx.owner.get(t)
        if other and ctx.area.get(other) == ctx.area[fid] and ctx.area[fid] != areas.COMMON:
            k = "feat:" + other
            add(k, other + " " + str(ctx.by_id[other].get("name") or ""), "feature", other)
        else:
            a = ctx.area.get(other, areas.LOOSE) if other else areas.LOOSE
            k = "area:" + a
            add(k, ctx.name(a), "external", a)
        reached[k].add(t)
        return k

    for i in mine:
        src = key(i)
        for sc in describe.screens(g, i):
            if sc != src:
                add(sc, _title(g, sc) or sc.rsplit("/", 1)[-1], "screen", sc)
                edges[(src, sc, "表示")] += 1
            for t in ctx.page_targets.get(sc, ()):
                if t != i:
                    edges[(sc, target(t), "遷移")] += 1
        if src == key(i) and src in ctx.page_targets:
            for t in ctx.page_targets[src]:
                if t != i:
                    edges[(src, target(t), "遷移")] += 1
        for t in features.transitions(g, [i]):
            edges[(src, target(t), "転送")] += 1
    edges = Counter({k: v for k, v in edges.items() if k[0] != k[1]})
    degree: Counter = Counter()
    for a, b, _ in edges:
        degree[a] += 1
        degree[b] += 1
    outside = ("external", "feature")
    internal = [k for k in labels if kinds[k] not in outside]
    shown = set(sorted(internal, key=lambda k: (-degree[k], k))[:FLOW_NODES]) | {k for k in labels if kinds[k] in outside}
    order = sorted(shown, key=lambda k: (kinds[k] in outside, kinds[k] == "external", k))
    pos = {k: n for n, k in enumerate(order)}
    nodes = []
    for k in order:
        extra = [len(reached[k]), more.get(k)] if kinds[k] in outside else [more.get(k)] if more.get(k) else []
        nodes.append([kinds[k], labels[k], *extra])
    return {"n": nodes, "e": sorted([pos[a], pos[b], kind] for (a, b, kind) in edges if a in pos and b in pos),
            "hidden": len(internal) - sum(1 for k in internal if k in shown)}


def code(ctx: Context, fid: str) -> dict | None:
    """The プログラム構成図 of one feature, in lanes: its entries (one per URL, with the operations behind it), the
    files of its own on a path from them to the tables that tell it apart (those it writes, and those it reads that not
    everyone reads), the common parts its own code enters, and those tables. ``n``: [lane, label, more], ``e``:
    [from, to, through] (through: a common part reaches the table through other common code)."""
    f = ctx.by_id.get(fid)
    if f is None:
        return None
    g = ctx.g
    mine = [i for i in f["entries"] if i in g["entries"]]
    reached = ctx.reach[fid]
    used = ctx.crud[fid]
    out_edges = describe._out(g)
    file_out: dict[str, set[str]] = defaultdict(set)
    for m in reached:
        a = m.partition("#")[0]
        for to, kind in out_edges.get(m, []):
            b = to if kind in features.DATA else to.partition("#")[0]
            if a != b:
                file_out[a].add(b)
    fileset = {m.partition("#")[0] for m in reached} - ctx.screen_files - ctx.declarations
    told = sorted((t for t, c in used.items() if t not in ctx.everyone or set(c) & WRITES),
                  key=lambda t: (not set(used[t]) & WRITES, t))[:TABLES_SHOWN]
    paths: dict[str, list[str]] = defaultdict(list)
    for i in mine:
        e = g["entries"][i]
        paths[(sources.entry_url(e) or str(e.get("name") or i)).split("?")[0]].append(i)
    starts: dict[str, set[str]] = defaultdict(set)
    for p, ids in paths.items():
        for i in ids:
            for m in describe.code_of(g, i):
                for to, kind in out_edges.get(m, []):
                    starts[to if kind in features.DATA else to.partition("#")[0]].add(p)
                starts[m.partition("#")[0]].add(p)
    dist, frontier = {}, [t for t in starts if t in fileset]
    for t in frontier:
        dist[t] = 1
    while frontier:
        nxt = []
        for x in frontier:
            for t in file_out.get(x, ()):
                if t in fileset and t not in dist:
                    dist[t] = dist[x] + 1
                    nxt.append(t)
        frontier = nxt
    back: dict[str, set[str]] = defaultdict(set)
    for x in fileset:
        for t in file_out.get(x, ()):
            back[t].add(x)
    toward, frontier = set(), list(told)
    while frontier:
        nxt = []
        for x in frontier:
            for y in back.get(x, ()):
                if y not in toward:
                    toward.add(y)
                    nxt.append(y)
        frontier = nxt
    on_path = [x for x in fileset if x in dist and x in toward]
    rank = lambda x: (dist[x], x)  # noqa: E731
    own = sorted((x for x in on_path if x not in ctx.shared), key=rank)
    own_kept = set(own[:OWN_FILES])
    entered = {t for x in own_kept for t in file_out.get(x, ())} | set(starts)
    shared = sorted((x for x in on_path if x in ctx.shared and x in entered), key=rank)
    keep = own[:OWN_FILES] + shared[:SHARED_FILES]

    def leads(x: str) -> set[str]:  # the tables shown that a common part reaches through other common code
        seen, todo, found = {x}, [x], set()
        while todo:
            y = todo.pop()
            for t in file_out.get(y, ()):
                if t in used:
                    found.add(t)
                elif t in fileset and t not in seen and t not in own_kept:
                    seen.add(t)
                    todo.append(t)
        return found

    nodes, index = [], {}
    for p, ids in sorted(paths.items(), key=lambda kv: -len(kv[1]))[:ENTRY_PATHS]:
        index["path:" + p] = len(nodes)
        ops = sorted({(sources.entry_url(g["entries"][i]) or "").partition("?")[2] for i in ids} - {""})
        nodes.append(["入口", p, ops])
    for x in keep:
        index[x] = len(nodes)
        nodes.append(["共通部品" if x in ctx.shared else "処理", x, len(ctx.file_areas.get(x, ()))])
    for t in told:
        index[t] = len(nodes)
        nodes.append(["テーブル", t.removeprefix("db:"), used[t], *([ctx.labels[t]["text"]] if t in ctx.labels else [])])
    links = set()
    for t, ps in starts.items():
        for p in ps:
            if "path:" + p in index and t in index:
                links.add((index["path:" + p], index[t], 0))
    for x in keep:
        direct = file_out.get(x, set())
        for t in direct:
            if t in index and t != x and not (x in ctx.shared and t in ctx.shared):
                links.add((index[x], index[t], 0))
        if x in ctx.shared:
            for t in leads(x) - direct:
                if t in index:
                    links.add((index[x], index[t], 1))
    return {"n": nodes, "e": sorted(links), "more": [max(0, len(own) - OWN_FILES), max(0, len(shared) - SHARED_FILES)],
            "files": len(fileset), "paths": len(paths), "offPath": len(fileset) - len(on_path),
            "inner": sum(1 for x in on_path if x in ctx.shared) - len(shared),
            "everyone": sorted(t.removeprefix("db:") for t in used if t in ctx.everyone and not set(used[t]) & WRITES)}
