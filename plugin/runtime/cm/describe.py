"""What a person reads about the code behind a feature: what its screens and links call it, the screens it shows, and
what each of its operations does to the data.

Built from the labels the packs read in the code (a page's title, the text of the links and buttons that lead to an
entry, the fields of a form, comments) and the agents' notes, joined to the evidence graph: a label on a module
describes that module, a label with a URL describes the entries that URL reaches. Nothing here decides anything; it
names and explains, and every text keeps the place it was read from.
"""

from __future__ import annotations

import re
import unicodedata
import urllib.parse
from collections import Counter

from . import sources

SCREEN = ("title", "field", "button")  # labels that make a module a screen
FOLLOW_SCREEN = ("render", "include")  # from an entry to the pages it shows
SCREEN_DEPTH = 3  # an action, a layout definition, its parts
NAMING = ("link", "title", "comment")  # where a name is taken from, in this order: what the user clicks, what the screen
#                                        says, what the code says
GENERIC = 3  # a link text used for this many different URLs is an operation's word ("Edit", "削除"), not a name
COMMENT_NAME = 40  # a comment longer than this says what the code does; it is shown, but it is not a name
EVERYWHERE = 6  # a page more groups of entries than this show says nothing of any of them
SHARED = 3  # of this many entries put together, a name must be carried by a third of them
SUFFIX = re.compile(r"(?:画面|ページ|page|screen)$")
LETTERS = {"insert": "C", "merge": "CU", "select": "R", "update": "U", "delete": "D", "truncate": "D", "call": "X"}
CRUD = "CRUDX"  # the order the letters are shown in: X is a stored procedure, whose effect the code does not say
LETTER_NAMES = {"C": "登録", "R": "照会", "U": "更新", "D": "削除", "X": "実行", "W": "書き込み"}
NAVIGATION = re.compile(r"^\W*(?:back|return|home|top|prev(?:ious)?|next|done|close|cancel|ok|part\s*\d|page\s*\d|pg\.?\s*\d|"
                        r"click here|more)\b|\bback to\b|\((?:pg|page|part)\.?\s*\d+\)|"
                        r"^\W*(?:戻る|もどる|次へ|前へ|閉じる|トップ|ホーム|メニューへ|一覧へ|こちら)", re.I)  # where a link goes, not what is there
FAILURE = re.compile(r"\berrors?\b|\bnot found\b|\bdenied\b|エラー|失敗|見つかりません", re.I)  # a page shown when it went wrong: not what it does
CHANGING = re.compile(r"save|add|update|insert|create|regist|submit|upload|import|send|post|delete|remove|cancel|reset|clear|"
                      r"登録|更新|保存|送信|削除|取消|変更", re.I)  # an operation's name that says it changes something


def norm(text: str) -> str:
    """A text as two names are compared: width and case folded, spaces and punctuation gone, a trailing 画面 / page gone."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(c for c in text if not (c.isspace() or unicodedata.category(c)[0] in "PSZ"))
    return SUFFIX.sub("", text) or text


def _split(url: str) -> tuple[str, frozenset]:
    parts = urllib.parse.urlsplit(url)
    return parts.path or "/", frozenset(urllib.parse.parse_qsl(parts.query))


def _stem(path: str) -> str:
    head, _, last = path.rpartition("/")
    return f"{head}/{last.rsplit('.', 1)[0]}" if "." in last else path


def index(g: dict) -> dict:
    """The labels by the module they are on and by the entry their URL leads to (kept in the graph).

    A URL leads to the entries at its path whose query it contains, and of those to the most specific: a link to
    ``/order.x?op=save&id=3`` is the save operation's (``/order.x?op=save``), not the screen's (``/order.x``). A URL
    written without an extension (``/order``, as a framework's link tag writes it) leads to any entry at that path
    with one.

    ``opens`` has, for each entry, what opens it by a URL in its code (``g["opens"]``): the same rules, and two more. A
    ``*`` in the URL is a value the program puts there, and stands for any page of that folder. A URL that is no
    entry's path (the page it is written on is shown inside another, so the path starts elsewhere) is the one entry
    path that ends with it, or with most of it. ``views`` has the same for the pages that are not entries (what an
    operation shows): who opens the page opens the feature that shows it."""
    if "_texts" in g:
        return g["_texts"]
    modules: dict[str, list[dict]] = {}
    full: dict[str, list[tuple[str, frozenset]]] = {}
    stems: dict[str, list[tuple[str, frozenset]]] = {}
    for i, e in g["entries"].items():
        url = sources.entry_url(e)
        if url:
            path, query = _split(url)
            full.setdefault(path, []).append((i, query))
            stems.setdefault(_stem(path), []).append((i, query))
    entries: dict[str, list[dict]] = {}
    page_at = {v["url"]: m for m, v in (g.get("views") or {}).items() if v.get("url")}
    views: dict[str, list[dict]] = {}
    places: dict[str, set[str]] = {}  # a link's text -> the paths it leads to
    for label in g.get("labels", []):
        if label.get("module"):
            modules.setdefault(label["module"], []).append(label)
        if not label.get("url"):
            continue
        if "*" in label["url"]:  # a URL pattern (``/admin/*``): every entry it applies to
            for i, e in g["entries"].items():
                url = sources.entry_url(e)
                if url and sources.url_pattern_match(label["url"], url):
                    entries.setdefault(i, []).append(label)
            continue
        path, query = _split(label["url"])
        if label["kind"] == "link":
            places.setdefault(norm(label["text"]), set()).add(path)
        if path in page_at:
            views.setdefault(page_at[path], []).append(label)
            continue
        for i in _leads(full, stems, path, query):
            entries.setdefault(i, []).append(label)
    ends: dict[str, list[str]] = {}  # the last part of a path -> the entry paths that end with it
    for path in full:
        ends.setdefault(path.rsplit("/", 1)[-1], []).append(path)
    opens: dict[str, list[dict]] = {}
    for x in g.get("opens", []):
        path, query = _split(x["url"])
        if path in page_at:
            views.setdefault(page_at[path], []).append(x)
            continue
        if "*" in path:
            shape = re.compile(re.escape(path).replace(r"\*", "[^/]*"))
            hits = [i for p, found in full.items() if shape.fullmatch(p) for i, _ in found]
        else:
            at = path if path in full or path in stems else _nearest_path(path, ends.get(path.rsplit("/", 1)[-1], []))
            # without the operation's parameter it may be any operation at that path
            hits = (_leads(full, stems, at, query) or [i for i, _ in full.get(at, stems.get(at, []))]) if at else []
        for i in hits:
            opens.setdefault(i, []).append(x)
    g["_texts"] = {"modules": modules, "entries": entries, "opens": opens, "views": views, "generic": {t for t, p in places.items() if len(p) >= GENERIC}}
    return g["_texts"]


def _leads(full: dict, stems: dict, path: str, query: frozenset) -> list[str]:
    """The entries a URL leads to: those at its path whose query it contains, the most specific of them."""
    found = [(i, q) for i, q in (full.get(path) if "." in path.rsplit("/", 1)[-1] else stems.get(path)) or [] if q <= query]
    best = max((len(q) for _, q in found), default=0)
    return [i for i, q in found if len(q) == best]


def _nearest_path(path: str, known: list[str]) -> str | None:
    """Of the entry paths with the same last part, the one that shares the most of the path's end; None when two do."""
    want = path.split("/")[::-1]

    def shared(p: str) -> int:
        n = 0
        for a, b in zip(want, p.split("/")[::-1]):
            if a != b or not a:
                break
            n += 1
        return n

    ranked = sorted(known, key=lambda p: (-shared(p), p))
    if not ranked or (len(ranked) > 1 and shared(ranked[0]) == shared(ranked[1])):
        return None
    return ranked[0]


def _out(g: dict) -> dict[str, list[tuple[str, str]]]:
    if "_out" not in g:
        out: dict[str, list[tuple[str, str]]] = {}
        for e in g["edges"]:
            out.setdefault(e["from"], []).append((e["to"], e["kind"]))
        g["_out"] = out
    return g["_out"]


def code_of(g: dict, entry_id: str) -> list[str]:
    """The modules that are an entry's own code: its module, and what the framework dispatches it to (with their files)."""
    module = g["entries"][entry_id]["module"]
    found = [module]
    for to, kind in _out(g).get(module, []):
        if kind == "dispatch":
            found += [to, to.partition("#")[0]]
    return list(dict.fromkeys(found))


def screens(g: dict, entry_id: str) -> list[str]:
    """The pages an entry shows: its own page, and the pages it renders (through a layout), each a module some screen
    label is on. A page that is another entry is where the user goes next, not this entry's screen."""
    idx = index(g)
    starts = {e["module"] for e in g["entries"].values()}
    module = g["entries"][entry_id]["module"]
    found, seen, frontier = [], {module}, [module]
    if any(x["kind"] in SCREEN for x in idx["modules"].get(module.partition("#")[0], [])):
        found.append(module.partition("#")[0])
    for _ in range(SCREEN_DEPTH):
        nxt = []
        for node in frontier:
            for to, kind in _out(g).get(node, []):
                if kind not in FOLLOW_SCREEN or to in seen or to in starts:
                    continue
                seen.add(to)
                nxt.append(to)
                if any(x["kind"] in SCREEN for x in idx["modules"].get(to, [])) and to not in found:
                    found.append(to)
        frontier = nxt
    return found


def where(label: dict) -> str:
    return f"{label['path']}:{label['line']}"


def texts(g: dict, entry_id: str) -> dict[str, list[dict]]:
    """Every label about one entry, by kind: the links and buttons that lead to it (``link``, ``leads``), its screens'
    titles, fields and buttons, the comments on its code, and the agents' notes on it."""
    idx = index(g)
    out: dict[str, list[dict]] = {}
    for x in idx["entries"].get(entry_id, []):
        out.setdefault("link" if x["kind"] == "link" else "leads", []).append(x)
    for m in code_of(g, entry_id):
        for x in idx["modules"].get(m, []):
            if x["kind"] not in SCREEN:
                out.setdefault(x["kind"], []).append(x)
    for s in screens(g, entry_id):
        for x in idx["modules"].get(s, []):
            if x["kind"] in SCREEN:
                out.setdefault(x["kind"], []).append(x)
    return out


def everywhere(g: dict) -> set[str]:
    """The pages that more than ``EVERYWHERE`` groups of entries show (an error page, a message): what such a page says
    is not what one of them does."""
    if "_everywhere" not in g:
        shown: dict[str, set] = {}
        for i, e in g["entries"].items():
            for s in screens(g, i):
                shown.setdefault(s, set()).add(e.get("group") or i)
        g["_everywhere"] = {s for s, by in shown.items() if len(by) > EVERYWHERE}
    return g["_everywhere"]


def name(g: dict, entry_ids: list[str]) -> dict | None:
    """A name for entries put together, from the code: the text of the links that lead to them (not an operation's
    word), else their screen's title, else the comment on their code, else an agent's proposal. Of several texts, the
    one most entries carry, then the one written most often, then the first: the same name on every run. A page shown
    everywhere, and one that says something went wrong, give no name. ``agree``
    lists the other kinds of text that say the same."""
    idx = index(g)
    found: dict[str, Counter] = {k: Counter() for k in (*NAMING, "name")}
    used: dict[str, Counter] = {k: Counter() for k in found}
    first: dict[tuple[str, str], dict] = {}
    for i in entry_ids:
        url = sources.entry_url(g["entries"][i]) or ""
        own = set(screens(g, i))
        for kind, labels in texts(g, i).items():
            if kind not in found or (kind == "link" and len(entry_ids) > 1 and "?" in url):
                continue  # a link to one operation of many names that operation, not all of them
            if kind == "link":  # a page's links to itself sort and page it; "back", "next" say where, not what
                labels = [x for x in labels if x.get("path") not in own and not NAVIGATION.search(x["text"]) and norm(x["text"]) not in idx["generic"]]
            if kind == "title":
                labels = [x for x in labels if x.get("module") not in everywhere(g) and not FAILURE.search(x["text"])]
            said = Counter(x["text"] for x in labels if nameable(x["text"]) and (kind != "comment" or len(x["text"]) <= COMMENT_NAME))
            used[kind].update(said)
            for text in said:
                found[kind][text] += 1  # entries that carry it
                first.setdefault((kind, text), next(x for x in labels if x["text"] == text))
    for kind in (*NAMING, "name"):
        if found[kind]:
            text = max(found[kind], key=lambda t: (found[kind][t], used[kind][t]))  # noqa: B023
            count = found[kind][text]
            if len(entry_ids) >= SHARED and count * SHARED < len(entry_ids):
                continue  # one operation's screen among many says what that operation is, not what they all are
            agree = sorted(k for k in NAMING if k != kind and any(norm(t) == norm(text) for t in found[k]))
            return {"text": text, "by": "agent" if kind == "name" else kind, "agree": agree, "where": where(first[(kind, text)])}
    return None


def openable(g: dict, entry_id: str, reached: set[str], writes: bool, test_only: bool) -> bool:
    """May the page offer to open an entry on the legacy system? Only what cannot change it: a URL the crawl already
    opened, or, on a test system, one whose code writes nothing the map knows of and whose name says no change (a
    write through a library the map does not see leaves no edge)."""
    url = sources.entry_url(g["entries"][entry_id])
    if not url or sources.DESTRUCTIVE.search(url):
        return False
    if any(sources.url_match(url, r) for r in reached):
        return True
    return test_only and not writes and not CHANGING.search(url)


TEMPLATE = re.compile(r"\{\{|\}\}|\$\{|#\{|<%|\[\[")  # a value a template puts in when it runs: not a name


def nameable(text: str) -> bool:
    """Long enough to name something: two characters of Japanese or Chinese, four of a language written in letters
    (``OU``, ``SR`` and ``Del`` are a screen's shorthand); and written as it is shown, not a template's expression
    (``{{order.title}}``)."""
    key = norm(text)
    wide = any(unicodedata.east_asian_width(c) in "WF" for c in key)
    return len(key) >= (2 if wide else 4) and not key.isdigit() and not TEMPLATE.search(text)


def _data_out(g: dict) -> dict[str, list[dict]]:
    if "_data_out" not in g:
        out: dict[str, list[dict]] = {}
        for e in g["edges"]:
            if e["kind"] in ("read", "write"):
                out.setdefault(e["from"], []).append(e)
        g["_data_out"] = out
    return g["_data_out"]


def letters(edges: list[dict]) -> str:
    """CRUD for the reads and writes of one resource: a read is R, a write by its SQL verbs (W where they are not known)."""
    have = set()
    for e in edges:
        if e.get("ops"):
            have |= {c for o in e["ops"] for c in LETTERS.get(o, "")}
        else:
            have.add("R" if e["kind"] == "read" else "W")
    return "".join(c for c in CRUD + "W" if c in have)


def crud(g: dict, reached: list[str] | set[str]) -> dict[str, str]:
    """For each data resource the reached code reads or writes, its CRUD letters."""
    data = _data_out(g)
    by: dict[str, list[dict]] = {}
    for node in reached:
        for e in data.get(node, []):
            by.setdefault(e["to"], []).append(e)
    return {r: letters(edges) for r, edges in sorted(by.items())}


def table_names(g: dict, docs: dict | None = None) -> dict[str, dict]:
    """The name a person knows each data resource by: a table definition's comment, else a table list among the
    documents (``documents.json`` ``tables``)."""
    out: dict[str, dict] = {}
    for x in g.get("labels", []):
        if x["kind"] == "comment" and str(x.get("module", "")).startswith("db:"):
            out.setdefault(x["module"], {"text": x["text"], "where": where(x)})
    for t in (docs or {}).get("tables", []):
        out.setdefault(f"db:{t['name']}", {"text": t["text"], "where": f"{t['file']} {t['pos']}"})
    return out
