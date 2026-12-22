"""One 機能 is what a person opens to do something: a screen, with the operations it calls and the screens only it opens
(ADR 0023). The entries say less than that: every URL and every page that can be opened is one. ``together`` puts them
together, from who opens whom, in this order:

1. **the same screen** (``screen``): operations that show the same page (the search and the paging of one list), and
   one that only passes on to another feature's screen, when no single screen calls it;
2. **a set of pages** (``member``): the pages the rows of one table name (a list of forms), or one computed name
   (``/form/form*.x``), ``FAMILY`` or more: one feature, with its pages listed;
3. until nothing changes, **what is reached only through one other feature** goes to that feature, whatever the path
   between them (``child``: a popup, a detail, the next step), and **an operation without a screen** (``operation``)
   goes to the feature that calls it from the most places, one of its own 業務 first.

What a menu leads to is a feature of its own. A menu is a link under a menu's heading; a screen that opens many others
(more than ``areas.HUB``); or, in a system of any size, a screen that asks for nothing and has ``MENU`` or more links a
person can follow without any data (``list.x``, not ``detail.x?id=...``). So is what other systems call and what a
schedule starts, and what three or more 業務 open (共通). A screen goes only to a feature of its own 業務, unless
nothing but its place says which 業務 it is in.

A row of a feature list is never put into another. What the list leaves out goes to the listed feature that opens it,
unless a person can open it by a link of its own name without any data: a screen that stands alone may be missing from
the list, and that is asked.

A screen nobody opens, whose name is written nowhere else in the code, is a candidate for unused (``unused``): it
stays in the inventory, apart, for a person to decide. Each part keeps why it is one (``parts``), and a person can take
it out again (``cm features group``). The result is the same on every run."""

from __future__ import annotations

from collections import Counter, defaultdict

from . import areas, core, describe, features, sources

FAMILY = 10
MENU = 2
WORKED = 3  # fields and buttons that make a page one a person works on, not a message
KINDS = {"screen": "同じ画面の操作", "operation": "画面のない操作", "child": "この機能からだけ開く画面", "member": "まとめて開く画面"}
TOP = ""  # the start of the walk from the menus down


def system_entry(entry: dict) -> bool:
    """Is the entry called by a program (another system, a schedule, a queue), not opened by a person?"""
    return entry.get("caller") == "system" or not sources.entry_url(entry)


def used_urls(g: dict, entry_id: str) -> bool:
    """Does anything but the entry's own code open it?"""
    idx = describe.index(g)
    own = {m.partition("#")[0] for m in describe.code_of(g, entry_id)}
    own |= set(describe.screens(g, entry_id))
    found = [x for x in idx["entries"].get(entry_id, []) if x["kind"] in ("link", "button", "menu")] + idx["opens"].get(entry_id, [])
    found += [x for p in describe.screens(g, entry_id) for x in idx["views"].get(p, [])]
    return any(str(x.get("module") or x["path"]).partition("#")[0] not in own for x in found)


def with_data(url: str) -> bool:
    """Does the URL carry a value the program puts in when it runs (``?id=``: written with nothing after it)? Then it
    opens something about a record; without one it opens a screen that stands alone."""
    query = url.partition("?")[2]
    return any(p and not p.partition("=")[2] and "=" in p for p in query.split("&"))


def _nearest_only(starts: set[str], openers: dict[str, set[str]]) -> dict[str, str]:
    """For each feature, the nearest one that every way from ``starts`` (the menus' own features) down to it goes
    through, or ``TOP``. The ways are the links: a feature is reached from each of its openers. (Dominators, after
    Cooper, Harvey and Kennedy.)"""
    below: dict[str, list[str]] = defaultdict(list)
    for x in sorted(openers):
        for o in sorted(openers[x]):
            below[o].append(x)
    order: list[str] = []  # postorder of a walk from the top
    seen: set[str] = set()

    def walk(first: str) -> None:
        stack = [(first, iter(below[first]))]
        seen.add(first)
        while stack:
            node, rest = stack[-1]
            nxt = next((y for y in rest if y not in seen), None)
            if nxt is None:
                order.append(node)
                stack.pop()
            else:
                seen.add(nxt)
                stack.append((nxt, iter(below[nxt])))

    tops = set(starts)
    for x in [*sorted(starts), *sorted(openers)]:  # a ring no menu leads into starts at its first feature
        if x not in seen:
            tops.add(x)
            walk(x)
    order.append(TOP)
    rank = {x: n for n, x in enumerate(order)}
    near: dict[str, str] = {TOP: TOP}
    changed = True
    while changed:
        changed = False
        for x in reversed(order[:-1]):
            found = TOP if x in tops else None
            for o in sorted(openers.get(x, ()), key=lambda o: -rank[o]):
                if o not in near:
                    continue
                if found is None:
                    found = o
                    continue
                a, b = found, o
                while a != b:
                    while rank[a] < rank[b]:
                        a = near[a]
                    while rank[b] < rank[a]:
                        b = near[b]
                found = a
            if found is not None and near.get(x) != found:
                near[x] = found
                changed = True
    return near


class _Groups:
    """The features while they are put together: which one each is part of, how and why."""

    def __init__(self, g: dict, rows: list[dict]) -> None:
        self.g, self.idx = g, describe.index(g)
        self.by_id = {f["id"]: f for f in rows}
        self.into = areas.opened(g, rows)[0]
        self.part_of: dict[str, tuple[str, str, str]] = {}
        self.alone: dict[str, set[str]] = defaultdict(set)  # what a person opens by a link of its own, without any data -> from
        for froms, to, x in areas.links(g, rows):
            if x.get("kind") in ("link", "menu") and not with_data(x["url"]) and describe.nameable(x["text"]) and not describe.NAVIGATION.search(x["text"]):
                self.alone[to] |= froms
        entries = {f["id"]: areas.present(g, f) for f in rows}
        self.system = {k for k, ids in entries.items() if any(system_entry(g["entries"][i]) for i in ids)}
        self.menu = {k for k, ids in entries.items() if any(x["kind"] == "menu" for i in ids for x in self.idx["entries"].get(i, []))}
        self.shows = {k: {s for i in ids for s in describe.screens(g, i)} for k, ids in entries.items()}
        by = Counter(p for pages in self.shows.values() for p in pages)
        self.menu |= {k for k, pages in self.shows.items() if any(by[p] == 1 and x.get("kind") == "menu" for p in pages for x in self.idx["views"].get(p, []))}
        self.screen = {k for k, pages in self.shows.items() if any(self.is_screen(p) for p in pages)}
        asks = {k for k, pages in self.shows.items() if any(x["kind"] == "field" for p in pages for x in self.idx["modules"].get(p, []))}
        leads: Counter = Counter(o for froms in self.alone.values() for o in froms)
        self.menus = {k for k, n in leads.items() if n >= MENU and k not in asks}  # it asks for nothing, and leads on
        owner = {i: k for k, ids in entries.items() for i in ids}
        self.ahead = {k: {owner[t] for t in features.transitions(g, ids) if t in owner} - {k}  # where its request moves on to
                      for k, ids in entries.items() if k not in self.screen}

    def is_screen(self, page: str) -> bool:
        kinds = Counter(x["kind"] for x in self.idx["modules"].get(page, []))
        return bool(kinds["title"]) or kinds["field"] + kinds["button"] > 1

    def root(self, x: str) -> str:
        while x in self.part_of:
            x = self.part_of[x][0]
        return x

    def put(self, x: str, to: str, kind: str, why: str) -> bool:
        x, to = self.root(x), self.root(to)
        if x == to:
            return False
        self.part_of[x] = (to, kind, why)
        return True

    def free(self, x: str) -> bool:
        """May it become part of another: worked out from the code, and nothing asked but that the list leaves it out."""
        f = self.by_id[x]
        return f["source"] == "derived" and f["status"] == "proposed" and all(a.get("kind") == "unlisted" for a in f.get("asks") or [])

    def listed(self, x: str, to: str) -> bool:
        """Is it a screen that stands alone, which the list may have forgotten, going to a row of the list?"""
        return self.by_id[to]["source"] == "document" and x in self.alone

    def area(self, x: str) -> str:
        a = self.by_id[x].get("area") or {}
        return a.get("home") or a.get("key") or areas.LOOSE

    def strong(self, x: str) -> bool:
        """Does its own permission, its menu or the list say which 業務 it is in?"""
        return (self.by_id[x].get("area") or {}).get("by", "none") not in (*areas.WEAK, "common")

    def fits(self, x: str, to: str) -> bool:
        return (self.by_id[x].get("area") or {}).get("by", "none") in areas.WEAK or self.area(x) == self.area(to)

    def members(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = defaultdict(list)
        for x in self.by_id:
            out[self.root(x)].append(x)
        return out

    def itself(self, x: str) -> bool:
        """Is it the feature's own screen (or shows the same one), not something the screen calls or opens? Only who
        opens the screen itself opens the feature: another screen may call one of its operations."""
        while x in self.part_of:
            x, kind, _ = self.part_of[x]
            if kind not in ("screen", "member"):
                return False
        return True

    def name(self, x: str) -> str:
        return str(self.by_id[x].get("name") or x)


def _same_screen(s: _Groups) -> None:
    shown: dict[str, list[str]] = defaultdict(list)
    for x, pages in s.shows.items():
        for p in pages:
            shown[p].append(x)
    for page in sorted(shown):
        those = sorted({s.root(x) for x in shown[page]})
        kinds = Counter(x["kind"] for x in s.idx["modules"].get(page, []))
        worked = kinds["field"] + kinds["button"] >= WORKED
        if len(those) < 2 or not (kinds["title"] or worked) or any(describe.FAILURE.search(x["text"]) for x in s.idx["modules"][page] if x["kind"] == "title"):
            continue
        # a page many show is an error or a message, unless it is one a person works on, of one 業務
        if len(those) > areas.SHOWN_BY and not (worked and len({s.area(x) for x in those}) == 1):
            continue
        # the main one: the list's row, else what the menu leads to, else what most open
        main = min(those, key=lambda x: (s.free(x), x not in s.menu, -len(s.into.get(x, ())), x))
        for x in those:
            if x != main and s.free(x) and x not in s.system and x not in s.menu and s.fits(x, main):
                s.put(x, main, "screen", f"同じ画面 {page} を表示する")


def _families(s: _Groups, doc: dict, names: dict[str, dict]) -> int:
    """The pages a table's rows or one computed name open, put together under a feature made for them."""
    sets: dict[tuple[str, str], set[str]] = defaultdict(set)
    at: dict[tuple[str, str], dict] = {}
    owner = {i: x for x, f in s.by_id.items() for i in f["entries"]}
    for i, xs in s.idx["opens"].items():
        for x in xs:
            key = ("table", x["module"]) if core.is_resource(x["module"]) else ("name", x["url"].split("?")[0]) if "*" in x["url"] else None
            if key and i in owner and s.free(owner[i]) and owner[i] not in s.system:
                sets[key].add(owner[i])
                at.setdefault(key, x)
    for key in [k for k in sets if k[0] == "name"]:  # a page something else opens by its own name is that one's
        files = {p for x in sets[key] for i in s.by_id[x]["entries"] for p in areas.pages(s.g, [i])}
        sets[key] -= {x for x in sets[key] for i in s.by_id[x]["entries"] for y in s.idx["opens"].get(i, [])
                      if "*" not in y["url"] and not core.is_resource(y["module"]) and y["module"].partition("#")[0] not in files}
    found: list[tuple[list[tuple[str, str]], set[str]]] = []
    for key in sorted(sets, key=lambda k: (-len(sets[k]), k)):
        if len(sets[key]) < FAMILY:
            continue
        same = next((f for f in found if len(f[1] & sets[key]) * 2 >= len(sets[key])), None)
        if same:
            same[0].append(key)
            same[1].update(sets[key])
        else:
            found.append(([key], set(sets[key])))
    made = 0
    for keys, those in found:
        roots = sorted({s.root(x) for x in those})
        roots = [x for x in roots if s.free(x)]
        if len(roots) < FAMILY:
            continue
        made += 1
        key = next((k for k in keys if k[0] == "table"), keys[0])  # a table says what the list is; a path only where it is
        shown = names[key[1]]["text"] if key[1] in names else key[1].partition(":")[2] if key[0] == "table" else key[1]
        text = f"{shown} に登録された画面" if key[0] == "table" else f"{shown} の画面"
        row = {"id": f"family-{made}", "name": text, "entries": [], "source": "derived", "evidence": "code", "status": "proposed",
               "named": {"by": "table", "text": text, "where": describe.where(at[key])},
               "asks": [{"kind": "family", "entries": [], "text": f"同じ一覧から開く画面 {len(roots)} 件を 1 つの機能にまとめました。"
                                                                    "画面ごとに移行する場合は、画面を選んで別の機能に分けてください。"}]}
        area = Counter(s.area(x) for x in roots).most_common(1)[0][0]
        row["area"] = next(s.by_id[x]["area"] for x in roots if s.area(x) == area)
        s.by_id[row["id"]] = row
        doc["features"].append(row)
        why = "、".join(f"テーブル {k[1].partition(':')[2]} の行" if k[0] == "table" else f"計算した名前 {k[1]}" for k in keys[:2]) + " から開く"
        for x in roots:
            s.put(x, row["id"], "member", why)
    return made


def _callers(s: _Groups) -> None:
    """The screens and operations reached through one feature, then the operations several call, until nothing changes.
    In this order: what an operation leads to (its results) goes to it before it goes to who calls it, so the results of
    one that a menu calls stay together."""
    while True:  # each round leaves fewer features, or is the last
        mine = s.members()
        ways = {r: [x for x in xs if s.itself(x)] for r, xs in mine.items()}
        openers = {r: {s.root(o) for x in xs for o in s.into.get(x, ())} - {r} for r, xs in ways.items()}
        shows = {r for r, xs in mine.items() if any(x in s.screen for x in xs)}
        opens: Counter = Counter(o for r in shows for o in openers[r])
        hubs = {r for r, n in opens.items() if n > areas.HUB} | (s.menus & mine.keys())
        still = {r for r, xs in mine.items() if any(x in s.menu or x in s.system for x in xs) or not all(s.free(x) for x in xs)}
        starts = {r for r in mine if r in still or r in hubs or not openers[r] or openers[r] & hubs}
        near = _nearest_only(starts, openers)
        changed = False
        for r in sorted(mine):
            to = near.get(r, TOP)
            if to != TOP and r not in still and s.fits(r, to) and not s.listed(r, to):
                changed |= s.put(r, to, "child" if r in shows else "operation", f"『{s.name(to)}』からだけ" + ("開く" if r in shows else "呼ぶ"))
        if changed:
            continue
        for r in sorted(mine):
            if r in shows or r in still or r.startswith("family-") or {s.root(o) for o in s.alone.get(r, ())} & hubs:
                continue  # a menu's own link is a feature, even when what it shows is not known
            ahead = {s.root(t) for x in mine[r] for t in s.ahead.get(x, ())} - {r}
            if len(openers[r] - hubs) != 1 and len(ahead) == 1:
                to = next(iter(ahead))
                changed |= s.put(r, to, "screen", f"『{s.name(to)}』の画面へ進む")
                continue
            calls = Counter(s.root(o) for x in ways[r] for o in s.into.get(x, ()) if s.root(o) != r)
            home = {o: n for o, n in calls.items() if s.area(o) == s.area(r)} if s.strong(r) else {}
            if not home and len({s.area(o) for o in openers[r]} - {areas.LOOSE}) >= areas.COMMON_FROM:
                continue  # called from everywhere, and no 業務's own: a common operation
            calls = home or calls  # an operation of its own 業務 is its screen's, however many others call it
            if calls:
                to = min(calls, key=lambda o: (-calls[o], o))
                changed |= not s.listed(r, to) and s.put(r, to, "operation", f"『{s.name(to)}』から呼ぶ")
        if not changed:
            return


def together(g: dict, doc: dict, unwritten: set[str] | None = None, names: dict[str, dict] | None = None) -> dict:
    """Put the proposals of ``doc`` (placed in their 業務) together, and number them again. ``unwritten``: the entries
    whose URL no other file writes (``sources.unwritten``). Returns how many were put together, by kind."""
    rows = [f for f in doc["features"] if areas.present(g, f)]
    s = _Groups(g, rows)
    _same_screen(s)
    families = _families(s, doc, names or {})
    _callers(s)
    mine = s.members()
    counts: Counter = Counter({"families": families} if families else {})
    keep = []
    for f in doc["features"]:
        if f["id"] not in s.by_id:
            keep.append(f)
            continue
        if f["id"] in s.part_of:
            counts[s.part_of[f["id"]][1]] += 1
            continue
        parts = [x for x in mine[f["id"]] if x != f["id"]]
        if parts:
            f["parts"] = [{"name": s.name(x), "entries": s.by_id[x]["entries"], "kind": s.part_of[x][1], "why": s.part_of[x][2]}
                          for x in parts if s.by_id[x]["entries"]]
            f["entries"] = f["entries"] + [i for p in f["parts"] for i in p["entries"]]
            if (f.get("named") or {}).get("by") == "entry":  # its other operations may say what its screen is called
                same = [i for p in f["parts"] if p["kind"] == "screen" for i in p["entries"]]
                named = describe.name(g, [i for i in f["entries"] if i in g["entries"] and (i in same or not any(i in p["entries"] for p in f["parts"]))]) if same else None
                if named:
                    f["name"], f["named"] = named["text"], named
            if f["source"] == "derived":  # a row of the list stays as well backed as it was: its parts hang on it
                f["evidence"] = features._weakest([s.by_id[x]["evidence"] for x in (parts if f["id"].startswith("family-") else [f["id"], *parts])])
        if not parts and unwritten is not None and _unused(s, f, unwritten):
            f["unused"] = "この画面を開くリンクも、この画面の名前も、ほかのコードにありません"
            counts["unused"] += 1
        keep.append(f)
    _number(doc, keep)
    return dict(counts)


def _unused(s: _Groups, f: dict, unwritten: set[str]) -> bool:
    x = f["id"]
    if x in s.system or x in s.menu or s.into.get(x) or not s.free(x) or f["evidence"] != "code":
        return False
    return all(i in unwritten and not used_urls(s.g, i) for i in f["entries"])


def _number(doc: dict, keep: list[dict]) -> None:
    keep.sort(key=lambda f: "unused" in f)  # the candidates for unused last
    renumber = {f["id"]: f"F-{n:03d}" for n, f in enumerate(keep, 1)}
    for f in keep:
        f["id"] = renumber[f["id"]]
        for ask in f.get("asks", []):
            if ask.get("suggest") in renumber:
                old = ask["suggest"]
                ask["suggest"] = renumber[old]
                ask["why"] = ask.get("why", "").replace(old, renumber[old], 1)
    doc["features"] = keep
