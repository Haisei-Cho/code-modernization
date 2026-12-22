"""業務 (大分類) and 中分類 of the features, as a proposal a person checks on the 業務機能構成表 (ADR 0022).

A feature's 業務 comes from the first sign that says something about it, in this order:

1. the feature list: its 大分類 and 中分類 columns (``document``);
2. the name of a permission its own code checks (``guard``: ``_billing``, and ``_admin.billing`` is 業務 ``_admin``,
   中分類 ``billing``); a permission checked by most of the system (signing in, a site's access) says nothing;
3. the heading of the menu its links are under (``menu``): a heading most of whose features are in one 業務 is that
   業務's name when most of the 業務 is under it, else one of its 中分類 (the 請求 section of a 管理 menu);
4. its folder (``folder``: the first two folders of its URL, else of its file), when most features of that folder
   that a sign above placed are in one 業務;
5. the tables it writes and reads (``tables``), when most features that write them are in one 業務;
6. else its folder alone: a 業務 named after the first folder.

A value of a later sign that most of the features an earlier sign placed share is that 業務: a permission
``_billing`` whose screens are all under the menu heading 請求 is 請求, so a 業務 has one name whichever sign found
it. The other signs that say the same are kept (``agree``), and those that say otherwise (``against``).

A feature opened from three or more 業務 (a calendar, a code search every screen links to) is 共通 (``common``): it is
part of none. One whose own permission or menu says which 業務 it is stays there, with how many others open it
(``usedBy``): the main screen of the 処方 業務 is opened from everywhere, and is not a common part.
未分類 is no 業務, and a menu (a feature that opens more than ``HUB`` others) is no user of what it leads to. A link on a page the features of three or more 業務 show (a header's menu) says nothing of who opens it.
What a feature is made of (its operations, its popups) is worked out from who opens whom (``cm/merge.py``); a feature's
業務 comes from its own screen, not from those parts.

Each result is a proposal: what a person sets (``given``, an emptied 中分類 too) and what the list says are never
changed here. An entry no longer in the evidence is passed over (``cm features check`` names it).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from . import describe, sources

SIGNS = ("document", "guard", "menu", "folder", "tables")
KEEP = ("document", "given")  # set by the list or by a person: never worked out again
COMMON = "共通"  # the 業務 of what three or more 業務 open
COMMON_FROM = 3
WEAK = ("folder", "tables", "none")  # signs that only say where the code is, not what it is for
SHOWN_BY = 6  # a page more features than this show (an error page, a message) says nothing of any of them
HUB = 15  # a feature that opens more features than this is a menu
LOOSE = "未分類"  # the 業務 of what only a folder of a few features says anything of: its 中分類 is the folder
SMALL = 3  # a 業務 a folder alone makes needs this many features, else they are 未分類
MAJORITY = 0.7  # of the features a sign value shares with placed ones, this many in one 業務 make the value that 業務
AT_LEAST = 2  # ... and at least this many
COVER = 0.2  # ... and, for a folder, this share of its features: two checked pages do not decide a folder of twenty
GENERAL = 0.4  # a permission checked by this share of the guarded screens and operations is a general check, not a 業務
OWNER = 0.6  # of the placed features that write a table, this many in one 業務 make it that 業務's table
EVERYONE = 0.6  # a table read by this share of the 業務 (who may sign in, the staff list) says nothing of one
WORDS = {"document": "機能一覧", "menu": "メニューの見出し", "guard": "権限", "folder": "フォルダ", "tables": "使うテーブル",
         "common": "共通", "given": "人の指定", "none": "手がかりなし"}


def present(g: dict, f: dict) -> list[str]:
    """The feature's entries that are in the evidence: a new detection may have dropped one the inventory still has."""
    return [i for i in f.get("entries") or [] if i in g["entries"]]


def own(g: dict, f: dict) -> list[str]:
    """The entries of the feature itself, without those of its parts: what says which 業務 it is in. All of them when it
    is only its parts (a set of forms)."""
    parts = {i for p in f.get("parts") or [] for i in p["entries"]}
    here = present(g, f)
    return [i for i in here if i not in parts] or here


def pages(g: dict, entry_ids: list[str]) -> list[str]:
    """The files that are the entries' own, those that say most of what they are first: the files of the entries
    themselves, the pages they render, the code the framework dispatches them to, and the pages those include (which
    other features may include too), whether or not a label is on them. In one order whatever the run."""
    out_edges = describe._out(g)
    starts = {e["module"] for e in g["entries"].values()}
    itself = [g["entries"][i]["module"] for i in entry_ids]
    rendered: list[str] = []
    included: list[str] = []
    for i in entry_ids:
        frontier = [(node, False) for node in describe.code_of(g, i)]
        seen = {node for node, _ in frontier}
        for _ in range(describe.SCREEN_DEPTH):
            nxt: dict[str, bool] = {}  # page -> reached by an include somewhere on the way
            for node, inside in frontier:
                for to, kind in out_edges.get(node, []):
                    if kind in describe.FOLLOW_SCREEN and to not in seen and to not in starts:
                        nxt[to] = nxt.get(to, True) and (inside or kind == "include")
            seen |= set(nxt)
            frontier = sorted(nxt.items())
            for to, inside in frontier:
                (included if inside else rendered).append(to)
    code = [m for i in entry_ids for m in describe.code_of(g, i)]
    return list(dict.fromkeys(m.partition("#")[0] for m in [*itself, *rendered, *code, *included]))


def folders(g: dict, entry_ids: list[str]) -> tuple[str, str]:
    """(the first two folders, the first folder) of the entries' URL, else of their file: where they sit."""
    for i in entry_ids:
        url = sources.entry_url(g["entries"][i])
        if url:
            dirs = [s for s in url.split("?")[0].split("/")[:-1] if s and "{" not in s]  # not a value put in the path
            return "/" + "/".join(dirs[:2]), "/" + (dirs[0] if dirs else "")
    path = str(g["entries"][entry_ids[0]].get("path") or g["entries"][entry_ids[0]]["module"]).partition("#")[0]
    dirs = path.split("/")[:-1]
    return "/".join(dirs[-2:]) or ".", dirs[-1] if dirs else "."


def guard_key(text: str) -> tuple[str, str]:
    """A permission's name as (業務, 中分類): ``_admin.billing`` -> (``_admin``, ``billing``), ``ROLE_ADMIN`` -> (``admin``, "")."""
    t = re.sub(r"^role_", "", text.strip(), flags=re.I).lower()
    head, _, rest = t.partition(".")
    return head, rest


def links(g: dict, rows: list[dict], placed: dict[str, str] | None = None):
    """Every place that opens a feature: (the features whose pages or code it is on, the feature it opens, the label or
    the opened URL). With ``placed`` (feature ID -> 業務), a page the features of ``COMMON_FROM`` or more 業務 show is
    left out: the menu in a header all pages include opens everything from everywhere. A link on a page the feature
    itself shows (a form sent to itself) says nothing of who opens it, whoever else shows that page."""
    idx = describe.index(g)
    owner = {i: f["id"] for f in rows for i in f["entries"]}
    at = placed if placed is not None else {f["id"]: (f.get("area") or {}).get("key") for f in rows}
    by_file: dict[str, set[str]] = defaultdict(set)
    for f in rows:
        for p in pages(g, present(g, f)):
            by_file[p].add(f["id"])
    if placed is not None:
        by_file = {p: fids for p, fids in by_file.items() if len({placed[x] for x in fids if x in placed} - {COMMON}) < COMMON_FROM}

    def froms(x: dict) -> set[str]:
        return by_file.get(str(x.get("module") if "kind" not in x else x.get("path")).partition("#")[0], set())

    for found in (idx["entries"], idx["opens"]):
        for i, xs in found.items():
            for x in xs if i in owner else ():
                if x.get("kind") in (None, "link", "button", "menu") and froms(x) and owner[i] not in froms(x):
                    yield froms(x), owner[i], x
    for page, xs in idx["views"].items():  # a page a feature shows: who links to the page opens the feature
        shown = by_file.get(page, set())
        if len(shown) > SHOWN_BY and (len({at.get(fid) for fid in shown}) > 1 or None in {at.get(fid) for fid in shown}):
            continue
        for x in xs:
            if x.get("kind") in (None, "link", "button", "menu") and froms(x):
                for fid in sorted(shown - froms(x)):
                    yield froms(x), fid, x


def opened(g: dict, rows: list[dict], placed: dict[str, str] | None = None) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """For each feature, the features that open it (``links``, or a forward from their code), and those it opens."""
    from . import features

    owner = {i: f["id"] for f in rows for i in f["entries"]}
    into: dict[str, set[str]] = defaultdict(set)
    for froms, to, _ in links(g, rows, placed):
        into[to] |= froms
    for f in rows:
        for i in features.transitions(g, f["entries"]):
            if i in owner and owner[i] != f["id"]:
                into[owner[i]].add(f["id"])
    out: dict[str, set[str]] = defaultdict(set)
    for t, froms in into.items():
        for s in froms:
            out[s].add(t)
    return into, out


def _checks(g: dict, idx: dict, entry_ids: list[str]) -> list[dict]:
    """The labels of the permissions the entries check, those on their nearest pages first."""
    found = [x for p in pages(g, entry_ids) for x in idx["modules"].get(p, []) if x["kind"] == "guard"]
    return found + [x for i in entry_ids for x in idx["entries"].get(i, []) if x["kind"] == "guard"]


def signs(g: dict, rows: list[dict]) -> dict[str, dict[str, tuple[str, str, str]]]:
    """For each sign, the features it says something of: feature ID -> (業務, 中分類, why)."""
    idx = describe.index(g)
    found: dict[str, dict[str, tuple[str, str, str]]] = {s: {} for s in SIGNS}
    guarded: dict[str, Counter] = {}
    where: dict[str, dict[str, dict]] = {}  # feature ID -> permission -> the first label that checks it
    spread: Counter = Counter()
    units = 0
    for f in rows:
        listed = f.get("listed") or {}
        if listed.get("area"):
            found["document"][f["id"]] = (listed["area"], listed.get("sub", ""), f"{(f.get('named') or {}).get('where', '')} の 大分類")
        entries = own(g, f)
        heads = Counter(x["text"] for i in entries for x in idx["entries"].get(i, []) if x["kind"] == "menu")
        if heads:
            text, _ = heads.most_common(1)[0]
            at = next(x for i in entries for x in idx["entries"].get(i, []) if x["kind"] == "menu" and x["text"] == text)
            found["menu"][f["id"]] = (text, "", f"メニュー『{text}』の下（{describe.where(at)}）")
        # of permissions checked as often, the first one written on its nearest page says what the feature is
        checked = _checks(g, idx, entries)
        if checked:
            guarded[f["id"]] = Counter(x["text"] for x in checked)
            where[f["id"]] = {x["text"]: x for x in reversed(checked)}
        # how general a permission is: over all the screens and operations, however they were put together
        for ids in [entries, *([i for i in p["entries"] if i in g["entries"]] for p in f.get("parts") or [])]:
            of = checked if ids is entries else _checks(g, idx, ids)
            if of:
                units += 1
                spread.update({guard_key(x["text"])[0] for x in of})
    general = {k for k, n in spread.items() if units >= 10 and n >= GENERAL * units}
    for fid, checks in guarded.items():
        usable = [(t, n) for t, n in checks.items() if guard_key(t)[0] not in general and guard_key(t)[0]]
        if usable:
            text = min(usable, key=lambda tn: -tn[1])[0]
            head, rest = guard_key(text)
            found["guard"][fid] = (head, rest, f"権限『{text}』を確認（{describe.where(where[fid][text])}）")
    for f in rows:
        fine, coarse = folders(g, own(g, f))
        found["folder"][f["id"]] = (fine, coarse, "")
    return found


def _share(values: dict[str, str], placed: dict[str, str], cover: float = 0.0) -> dict[str, tuple[str, int, int]]:
    """For each value, the 業務 most features that have it and are placed are in, if most are and they are at least
    ``cover`` of all the features with the value: (業務, those, all placed)."""
    co: dict[str, Counter] = defaultdict(Counter)
    size: Counter = Counter(values.values())
    for fid, v in values.items():
        if fid in placed:
            co[v][placed[fid]] += 1
    out = {}
    for v, c in co.items():
        top, n = c.most_common(1)[0]
        total = sum(c.values())
        if n >= AT_LEAST and n >= MAJORITY * total and n >= cover * size[v]:
            out[v] = (top, n, total)
    return out


def assign(g: dict, doc: dict, tables: dict[str, dict[str, str]] | None = None) -> dict:
    """Set each feature's ``area`` ({key, by, why, agree, against}) and ``sub`` ({key, by}), and the 業務's names in
    ``doc["areas"]``. ``tables``: feature ID -> {table: CRUD letters}, for the tables sign (left out when not given).
    What the list says and what a person set are kept. Returns the count of features by the sign that placed them."""
    rows = [f for f in doc["features"] if present(g, f)]
    said = signs(g, rows)
    placed: dict[str, str] = {}
    how: dict[str, tuple[str, str]] = {}
    subs: dict[str, tuple[str, str]] = {}
    names: dict[str, tuple[str, str]] = {}  # 業務 -> (name, by)
    for f in rows:
        a = f.get("area") or {}
        if a.get("by") in KEEP and a.get("key"):
            placed[f["id"]], how[f["id"]] = a["key"], (a["by"], a.get("why", ""))
            sub = f.get("sub") or {}
            if sub.get("key") or sub.get("by") == "given":  # "" when a person emptied it: kept so
                subs[f["id"]] = (sub["key"], sub.get("by", a["by"]))
    agree: dict[str, list[str]] = defaultdict(list)
    against: dict[str, list[str]] = defaultdict(list)
    named = {_norm(k): k for k in sorted(set(placed.values()))}  # a 業務 by its name without case and marks: _billing is Billing
    for sign in ("document", "guard", "menu"):
        values = {fid: v[0] for fid, v in said[sign].items()}
        maps = {} if sign == "document" else _share(values, placed)
        same = set()  # values most of their 業務 also have: another name for the 業務, not a part of it
        for value, (key, _, _) in maps.items():
            have = [fid for fid in values if placed.get(fid) == key]
            if sum(1 for fid in have if values[fid] == value) >= MAJORITY * len(have):
                same.add(value)
                if sign == "menu" and names.get(key, ("", "guard"))[1] == "guard":
                    names[key] = (value, sign)  # a heading people read names the 業務 better than a permission's code
        for fid, (value, sub, why) in said[sign].items():
            key = maps[value][0] if value in maps else named.get(_norm(value), value)
            if sign == "menu" and key != value and names.get(key, ("", "guard"))[1] == "guard" and _norm(value) == _norm(key):
                names[key] = (value, sign)
            if sign == "menu" and value in maps and value not in same:
                sub = value  # a heading inside a 業務 (its menu's section): a 中分類 of it
            if fid not in placed:
                placed[fid], how[fid] = key, (sign, why)
                names.setdefault(key, (value, sign))
                named.setdefault(_norm(key), key)
                if sub:
                    subs.setdefault(fid, (sub, sign))
            elif placed[fid] == key:
                agree[fid].append(sign)
                if sub and fid not in subs:
                    subs[fid] = (sub, sign)
            else:
                against[fid].append(f"{WORDS[sign]}では {value}")
    fine = {fid: v[0] for fid, v in said["folder"].items()}
    coarse = {fid: v[1] for fid, v in said["folder"].items()}
    by_fine, by_coarse = _share(fine, placed, COVER), _share(coarse, placed, COVER)
    for fid in fine:
        hit = (fine[fid], by_fine.get(fine[fid])) if fine[fid] in by_fine else (coarse[fid], by_coarse.get(coarse[fid]))
        same_name = next((f for f in (fine[fid].rsplit("/", 1)[-1], coarse[fid]) if _norm(f) in named), None)
        if hit[1] is None and same_name:  # a folder named as a 業務 is: /billing is _billing, /web/tickler is _tickler
            key = named[_norm(same_name)]
            if fid not in placed:
                placed[fid], how[fid] = key, ("folder", f"フォルダ {fine[fid]} は {key} と同じ名前")
            elif placed[fid] == key:
                agree[fid].append("folder")
            continue
        if hit[1] is None:
            continue
        key, n, total = hit[1]
        if fid not in placed:
            placed[fid], how[fid] = key, ("folder", f"フォルダ {hit[0]} の {n}/{total} 件が {key}")
        elif placed[fid] == key:
            agree[fid].append("folder")
    if tables:
        writers: dict[str, Counter] = defaultdict(Counter)
        readers: dict[str, set[str]] = defaultdict(set)
        for fid, used in tables.items():
            for t, letters in used.items():
                if fid in placed:
                    readers[t].add(placed[fid])
                    if set(letters) - {"R"}:
                        writers[t][placed[fid]] += 1
        areas_n = len(set(placed.values())) or 1
        everyone = {t for t, a in readers.items() if len(a) >= max(3, EVERYONE * areas_n)}
        owner = {}
        for t, c in writers.items():
            top, n = c.most_common(1)[0]
            if n >= AT_LEAST and n >= OWNER * sum(c.values()) and t not in everyone:
                owner[t] = top
        for fid, used in tables.items():
            votes: Counter = Counter()
            for t, letters in used.items():
                if t in owner:
                    votes[owner[t]] += 2 if set(letters) - {"R"} else 1
            if not votes:
                continue
            key, n = votes.most_common(1)[0]
            if n * 2 < sum(votes.values()):
                continue
            if fid not in placed:
                shown = [t.removeprefix("db:") for t in used if owner.get(t) == key][:4]
                placed[fid], how[fid] = key, ("tables", f"{key} のテーブル {', '.join(shown)} を使う")
            elif placed[fid] == key:
                agree[fid].append("tables")
    alone = Counter(coarse[fid] for fid in fine if fid not in placed)
    for fid in fine:
        if fid not in placed:
            if alone[coarse[fid]] >= SMALL and coarse[fid] not in ("/", "."):
                placed[fid], how[fid] = coarse[fid], ("folder", f"フォルダ {coarse[fid]}（ほかの手がかりがありません）")
                names.setdefault(coarse[fid], (coarse[fid], "folder"))
            else:
                placed[fid], how[fid] = LOOSE, ("none", f"フォルダ {coarse[fid]} のほかに手がかりがありません")
                subs[fid] = (coarse[fid], "folder")
    into, out = opened(g, rows, placed)
    menus = {fid for fid, those in out.items() if len(those) > HUB}  # a menu leads everywhere: it says nothing of who uses a screen
    counts: Counter = Counter()
    for f in rows:
        fid = f["id"]
        key, (by, why) = placed[fid], how[fid]
        froms = sorted({placed[s] for s in into.get(fid, ()) if s in placed and s not in menus} - {COMMON, LOOSE, key})
        home = None
        used = len(froms) if len(froms) + 1 >= COMMON_FROM else 0
        if by in WEAK and used:
            home, key, by, why = key, COMMON, "common", f"{len(froms) + 1} の業務から開かれる（{'、'.join(froms[:4])} ほか）"
        f["area"] = {"key": key, "by": by, "why": why, **({"agree": agree[fid]} if agree.get(fid) else {}),
                     **({"against": against[fid][:3]} if against.get(fid) else {}), **({"home": home} if home else {}),
                     **({"usedBy": used} if used and not home else {})}
        if key == COMMON:
            f.pop("sub", None)
        elif fid in subs:
            f["sub"] = {"key": subs[fid][0], "by": subs[fid][1]}
        else:
            sub = _folder_sub(fine[fid], key)
            if sub:
                f["sub"] = {"key": sub, "by": "folder"}
            else:
                f.pop("sub", None)
        counts[by] += 1
    known = doc.setdefault("areas", {})
    for key in sorted({f["area"]["key"] for f in rows}):
        if key in known:
            continue
        name, by = names.get(key, (key, "folder"))
        known[key] = {"name": key if key in (COMMON, LOOSE) else _display(name, by), "by": by}
    return dict(counts)


def _norm(name: str) -> str:
    return re.sub(r"[\W_]+", "", name).casefold()


def _folder_sub(fine: str, key: str) -> str:
    parts = [p for p in fine.split("/") if p]
    return parts[1].casefold() if len(parts) >= 2 and _norm(parts[1]) != _norm(key) else ""


def _display(name: str, by: str) -> str:
    """The name a 業務 is shown with until a person gives one: a permission without its marks, a folder as a path."""
    if by == "guard":
        return name.strip("_").replace("_", " ") or name
    return name


def edit(doc: dict, spec: dict) -> dict:
    """A person's changes to the 業務: ``{"rename": {業務: 名前}, "move": [{"ids": [機能 ID], "area": 業務 or 名前, "sub": 中分類}]}``.
    A name that is no 業務 yet makes one. What is moved is the person's (``given``) and is never worked out again.
    Returns what changed."""
    from .core import require

    require(isinstance(spec, dict) and (spec.get("rename") or spec.get("move")), "rename か move を指定してください。")
    known = doc.setdefault("areas", {})
    renamed = []
    for key, name in (spec.get("rename") or {}).items():
        require(key in known, f"業務 {key} がありません。")
        require(isinstance(name, str) and name.strip(), f"業務 {key} の新しい名前がありません。")
        known[key] = {"name": name.strip()[:80], "by": "given"}
        renamed.append(key)
    by_id = {f["id"]: f for f in doc["features"]}
    by_name = {v["name"]: k for k, v in known.items()}
    moved = []
    for m in spec.get("move") or []:
        require(isinstance(m, dict) and isinstance(m.get("ids"), list) and m["ids"], "move の各項目に ids（機能 ID の一覧）が必要です。")
        target = str(m.get("area") or "").strip()
        require(target, "move の各項目に area（業務）が必要です。")
        key = target if target in known else by_name.get(target, target)
        if key not in known:
            known[key] = {"name": target[:80], "by": "given"}
        for fid in m["ids"]:
            require(fid in by_id, f"機能が見つかりません: {fid}")
            f = by_id[fid]
            f["area"] = {"key": key, "by": "given", "why": "人が指定"}
            sub = str(m.get("sub") or "").strip()
            if sub:
                f["sub"] = {"key": sub[:80], "by": "given"}
            elif "sub" in m:
                f["sub"] = {"key": "", "by": "given"}  # none, and not to be worked out again
            moved.append(fid)
    return {"renamed": renamed, "moved": moved}


def summary(doc: dict) -> list[dict]:
    """The 業務 in the order of the list: each with its name, how it was found, its 中分類 and its features by status.
    The candidates for unused are counted apart (``unused``) until a person decides."""
    known = doc.get("areas") or {}
    out: dict[str, dict] = {}
    for f in doc["features"]:
        a = f.get("area") or {"key": LOOSE, "by": "none"}
        row = out.setdefault(a["key"], {"key": a["key"], "name": (known.get(a["key"]) or {}).get("name", a["key"]),
                                         "by": (known.get(a["key"]) or {}).get("by", a.get("by")), "features": 0,
                                         "proposed": 0, "confirmed": 0, "excluded": 0, "unused": 0, "subs": Counter()})
        if f.get("unused") and f["status"] == "proposed":
            row["unused"] += 1
            continue
        row["features"] += 1
        row[f["status"]] += 1
        row["subs"][(f.get("sub") or {}).get("key", "")] += 1
    rows = sorted(out.values(), key=lambda r: (r["key"] in (COMMON, LOOSE), r["key"] == LOOSE, -r["features"], r["name"]))
    for r in rows:
        r["subs"] = [{"key": k, "features": n} for k, n in sorted(r["subs"].items(), key=lambda kv: (kv[0] == "", -kv[1], kv[0]))]
    return rows
