"""Two of the three sources of the feature inventory, read by script: the documents, and the running legacy system.

What each finds is stored under ``analysis/sources/`` and compared with the code's entries by ``features.derive``.
A document may be a master table exported from the system's database (menus, permissions, screens): its code column
joins a row to the code that checks that code, which a name or a URL could not.
"""

from __future__ import annotations

import csv
import io
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

from . import observe, packs, project
from .core import Problem, inside, linked, require, save, write_text

SOURCES = Path("analysis/sources")
NAME_HEADER = re.compile(r"機能名|画面名|処理名|機能|画面|処理|功能|名称|名前|メニュー|feature|screen|function|name|menu|label|title|descr", re.I)
# a column of codes: what the program checks (a permission, an activity, a screen ID), not what people read
CODE_HEADER = re.compile(r"コード|ｺｰﾄﾞ|code|権限|^\s*(?:cd|id)(?:_|\s*$)|(?:_|^)(?:cd|id)\s*$|機能ID|画面ID|ＩＤ", re.I)
PARENT_HEADER = re.compile(r"親|上位|parent", re.I)  # in a tree of menus: the folder a row is in
# the levels above a feature in a list laid out as an SI lays out its 業務機能構成表: 大分類 (the 業務), 中分類 (a group
# of its features); 小分類 is the feature itself
AREA_HEADER = re.compile(r"大分類|業務名|^\s*業務\s*$|サブシステム|システム区分|業務区分|category|subsystem", re.I)
SUB_HEADER = re.compile(r"中分類|機能分類|機能群|機能区分|sub\s*category|group", re.I)
LEAF_HEADER = re.compile(r"小分類", re.I)
TABLE_HEADER = re.compile(r"テーブル|ﾃｰﾌﾞﾙ|物理名|table", re.I)  # a list of tables, not of features
LOGICAL_HEADER = re.compile(r"論理名|和名|日本語名|名称|コメント|説明|logical|comment|descr", re.I)
FEATURE_HEADER = re.compile(r"機能|画面|処理|功能|feature|screen|function|menu", re.I)
ID_LIKE = re.compile(r"(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9][A-Za-z0-9_\-]{2,39}")  # letters and digits: a feature or screen ID
CODE_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{1,39}")
NOT_TEXT = {".class", ".jar", ".war", ".ear", ".zip", ".gz", ".tar", ".7z", ".png", ".gif", ".jpg", ".jpeg", ".ico", ".bmp",
            ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".so", ".dll", ".exe", ".bin", ".dat", ".db", ".mdb"}
MAX_TEXT = 2_000_000  # bytes: larger files are data, not code
LINES = 50  # lines kept per file where a code is used
URL_IN_TEXT = re.compile(r"/[A-Za-z0-9_.\-/]+(?:\?[A-Za-z0-9_.\-=&%]+)?")
DESTRUCTIVE = re.compile(r"delete|remove|destroy|cancel|logout|logoff|signout|reset|drop|truncate|削除|取消|ログアウト", re.I)
LISTED = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$")
# a cell that is only ever a heading of a list of features: what tells its header row from a row of the table above it
FEATURE_COLUMN = re.compile(r"\s*(?:(?:機能|画面|処理|メニュー)\s*(?:ID|ＩＤ|コード|番号|No\.?|名称?)|(?:feature|screen|function|menu)[ _]?(?:id|code|no|name))\s*", re.I)


# ---------------------------------------------------------------- documents

def _xlsx_rows(path: Path):
    """(sheet, row number, cells) from an .xlsx, with the standard library."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append(_written(si, ns))
        book = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        for sheet in book.find("m:sheets", ns):
            target = rels[sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")].lstrip("/")
            name = sheet.get("name")
            root = ET.fromstring(z.read(target if target.startswith("xl/") else "xl/" + target))
            for row in root.iter("{%s}row" % ns["m"]):
                cells: list[str] = []
                for c in row.findall("m:c", ns):
                    v = c.find("m:v", ns)
                    inline = c.find("m:is", ns)
                    if c.get("t") == "s" and v is not None:
                        text = shared[int(v.text)]
                    elif inline is not None:
                        text = _written(inline, ns)
                    else:
                        text = v.text if v is not None and v.text else ""
                    column = _column(c.get("r") or "")
                    cells += [""] * (max(column, len(cells)) - len(cells))  # an empty cell is left out of the file
                    cells.append(text)
                yield name, int(row.get("r", 0)), cells


def _written(node, ns: dict) -> str:
    """The text of a cell: its own and its runs', not the reading (``rPh``: the furigana a Japanese spreadsheet program
    keeps of what was typed)."""
    return "".join(t.text or "" for t in [*node.findall("m:t", ns), *node.findall("m:r/m:t", ns)])


def _column(ref: str) -> int:
    """The column of a cell reference, from 0 (``C7`` is 2); -1 when there is none."""
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _rows(path: Path):
    """Yield (position, cells-or-None, text) for each line/row of a document."""
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        for sheet, n, cells in _xlsx_rows(path):
            yield f"{sheet}!行{n}", cells, " ".join(cells)
    elif suffix in (".csv", ".tsv"):
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp932"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeError:
                continue
        else:
            text = raw.decode("utf-8", errors="replace")
        for n, cells in enumerate(csv.reader(io.StringIO(text), delimiter="\t" if suffix == ".tsv" else ","), start=1):
            yield f"行{n}", cells, " ".join(cells)
    elif suffix in (".md", ".txt", ".markdown"):
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
            if line.strip().startswith("|"):
                cells = [c.strip() for c in line.strip().strip("|").split("|")]
                if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    continue
                yield f"行{n}", cells, " ".join(cells)
            else:
                yield f"行{n}", None, line
    else:
        raise Problem(f"未対応のファイル形式です: {path.name}（対応形式: md / txt / csv / tsv / xlsx。それ以外はエージェントに読ませてください）")


def _columns(cells: list[str]) -> dict[str, int | None]:
    """Which column of a list of features says what, from its header row. A list whose only name is a classification
    (機能分類, URL) is a list of those: the finest one is the name."""
    def first(regex: re.Pattern, *but: int | None) -> int | None:
        return next((i for i, c in enumerate(cells) if i not in but and regex.search(c)), None)

    leaf = first(LEAF_HEADER)
    area = first(AREA_HEADER, leaf)
    sub = first(SUB_HEADER, leaf, area)
    named = [i for i, c in enumerate(cells) if NAME_HEADER.search(c) and i not in (area, sub)]
    name = next((i for i in named if not CODE_HEADER.search(cells[i])), leaf if leaf is not None else named[0] if named else None)
    if name is None:
        name, area, sub = (sub, area, None) if sub is not None else (area, None, None)
    parent = first(PARENT_HEADER, name, area, sub)
    return {"name": name, "area": area, "sub": sub, "parent": parent, "code": first(CODE_HEADER, name, parent, area, sub)}


def read_documents(home: Path, cfg: dict) -> dict:
    """Candidate features from the registered documents, each with its position. Tables with a header row are read by
    column; list items are taken as they are. A table whose header names tables (テーブル名, 物理名) and not features
    is a list of tables: its rows give the name a person knows each table by (``tables``), not features. A list ends
    with its sheet or its Markdown table, or where the header row of a list of features starts another."""
    candidates: list[dict] = []
    tables: list[dict] = []
    gaps: list[str] = []
    for rel in cfg.get("documents", []):
        path = inside(home, rel)
        if not path.is_file() or linked(path):
            gaps.append(f"資料が見つかりません: {rel}")
            continue
        try:
            rows = list(_rows(path))
        except Problem as exc:
            gaps.append(str(exc))
            continue
        except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError) as exc:
            gaps.append(f"資料を読み込めません: {rel}（{exc}）")
            continue
        columns: dict[str, int | None] | None = None  # of the list of features the rows are in
        above = {"area": "", "sub": ""}
        table_cols: tuple[int, int] | None = None  # of the list of tables the rows are in
        sheet = None
        for pos, cells, text in rows:
            if cells is None or pos.rpartition("!")[0] != sheet:  # the table ended: the next one has its own header
                columns = table_cols = None
                sheet = pos.rpartition("!")[0]
            if cells is not None:
                filled = sum(1 for c in cells if c.strip())  # a title alone on its row is no header, whatever its column
                starts = filled >= 2 and any(FEATURE_COLUMN.fullmatch(c) for c in cells)
                if columns is None and table_cols is None and filled >= 2 and not any(FEATURE_HEADER.search(c) for c in cells):
                    t = next((i for i, c in enumerate(cells) if TABLE_HEADER.search(c) and not LOGICAL_HEADER.search(c)), None)
                    n = next((i for i, c in enumerate(cells) if i != t and LOGICAL_HEADER.search(c)), None)
                    if t is not None and n is not None:
                        table_cols = (t, n)
                        continue
                if table_cols is not None and not starts:
                    t, n = table_cols
                    name = cells[t].strip() if t < len(cells) else ""
                    text_ = cells[n].strip() if n < len(cells) else ""
                    if CODE_VALUE.fullmatch(name.split(".")[-1].strip('"`[]')) and text_:
                        tables.append({"file": rel, "pos": pos, "name": name.split(".")[-1].strip('"`[]').lower(), "text": text_[:120]})
                    continue
                if starts or (columns is None and filled >= 2 and any(NAME_HEADER.search(c) or LEAF_HEADER.search(c) for c in cells)):
                    columns, table_cols = _columns(cells), None
                    above = {"area": "", "sub": ""}  # a merged cell is written on its first row only: it holds for the rows below
                    continue
                if columns is not None and filled:
                    cell = lambda c: cells[columns[c]].strip() if columns[c] is not None and columns[c] < len(cells) else ""  # noqa: B023, E731
                    name, code, parent = cell("name"), cell("code"), cell("parent")
                    if cell("area"):
                        above = {"area": cell("area"), "sub": ""}
                    if cell("sub"):
                        above["sub"] = cell("sub")
                    if name:
                        candidates.append({"file": rel, "pos": pos, "name": name, "urls": URL_IN_TEXT.findall(text), "text": text.strip()[:200],
                                           **({"code": code} if CODE_VALUE.fullmatch(code) else {}),
                                           **({"parent": parent} if CODE_VALUE.fullmatch(parent) else {}),
                                           **({"area": above["area"][:80]} if above["area"] else {}),
                                           **({"sub": above["sub"][:80]} if above["sub"] else {})})
                continue
            m = LISTED.match(text)
            if m:
                item = m.group(1).strip()
                candidates.append({"file": rel, "pos": pos, "name": item, "urls": URL_IN_TEXT.findall(item), "text": item[:200]})
    return {"documents": cfg.get("documents", []), "candidates": candidates, "tables": tables, "gaps": gaps}


# -------------------------------------------------------------------- crawl

class Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.forms: list[dict] = []
        self.title = ""
        self.password = False  # a password field: a login form, whatever the status code of the page
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag in ("frame", "iframe") and a.get("src"):
            self.links.append(a["src"])
        elif tag == "form":
            self.forms.append({"action": a.get("action") or "", "method": (a.get("method") or "GET").upper()})
        elif tag == "input" and (a.get("type") or "").lower() == "password":
            self.password = True
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data.strip()


def _local(base: str, current: str, href: str, rules: list[dict]) -> str | None:
    """Path+query of a link within the application, relative to the application's own path, or None. A URL with a path
    (``http://host:7001/app``) is an application under a context path: its links are kept without that path, the way
    the entries name them, and links to another application on the same server are not followed. Volatile parts
    (session ids and the like) go through the pack's url rules."""
    if href.startswith(("#", "mailto:", "javascript:", "tel:")):
        return None
    target = urllib.parse.urlsplit(urllib.parse.urljoin(current, href))
    origin = urllib.parse.urlsplit(base)
    if (target.scheme, target.netloc) != (origin.scheme, origin.netloc):
        return None
    root, path = origin.path.rstrip("/"), target.path
    if root:
        if path != root and not path.startswith(root + "/"):
            return None
        path = path[len(root):] or "/"
    shown = path + (("?" + target.query) if target.query else "")
    return observe.apply_rules(shown, rules, "url") or "/"


def crawl(home: Path, cfg: dict, comp_id: str | None = None, limit: int = 200) -> dict:
    """Walk the running legacy system with GET only, from its entry pages. Forms are recorded, never submitted. On a system
    that is not marked ``testOnly``, links that look destructive are not followed."""
    comp = project.component(cfg, comp_id, "legacy") if comp_id else project.sole(cfg, "legacy")
    require(comp.get("url"), f"{comp['id']}: URL が config にありません。")
    rules = [r for p in packs.resolve(home, cfg) for r in p.get("normalize", []) if r.get("side") in (None, "legacy")]
    base = comp["url"]
    opener = urllib.request.build_opener(observe.NoRedirect)
    queue = list(comp.get("entryPaths") or ["/"])
    seen: set[str] = set()
    pages: list[dict] = []
    reached: set[str] = set()
    skipped: list[str] = []
    gaps: list[str] = []
    with observe.running(home, cfg, "legacy"):
        while queue and len(pages) < limit:
            path = queue.pop(0)
            if path in seen:
                continue
            seen.add(path)
            if not comp.get("testOnly") and DESTRUCTIVE.search(path):
                skipped.append(path)
                continue
            url = base.rstrip("/") + path
            status, body, location = None, b"", None
            for _ in range(observe.MAX_HOPS):
                try:
                    try:
                        resp = opener.open(urllib.request.Request(url), timeout=30)
                    except urllib.error.HTTPError as exc:
                        resp = exc
                    with resp:
                        status, body, head = resp.getcode(), resp.read(2_000_000), resp.headers
                except OSError as exc:
                    raise Problem(f"{url} に接続できません（{getattr(exc, 'reason', exc)}）") from None
                location = head.get("Location")
                if status and 300 <= status < 400 and location:
                    nxt = _local(base, url, location, rules)
                    if nxt is None:
                        break
                    reached.add(nxt)
                    url = base.rstrip("/") + nxt
                    continue
                break
            parser = Links()
            mime = head.get_content_type() if head else ""
            if "html" in mime:
                parser.feed(body.decode(head.get_content_charset() or "utf-8", errors="replace"))
            links = [x for x in (_local(base, url, h, rules) for h in parser.links) if x]
            forms = [{"action": _local(base, url, f["action"], rules) or path, "method": f["method"]} for f in parser.forms]
            reached |= set(links) | {f["action"] for f in forms} | {path}
            pages.append({"path": path, "status": status, "title": parser.title, "links": len(links), "forms": forms,
                          **({"login": True} if parser.password else {})})
            queue.extend(x for x in links if x not in seen)
    if queue:
        gaps.append(f"{limit} 画面で巡回を打ち切りました（未巡回 {len(set(queue) - seen)} 件）。--limit で上限を増やせます。")
    # a login is asked for by a status (401 / 403, or a redirect to the login page) or by a page that shows a login form
    # with 200, as many systems do at their top page
    login = [p["path"] for p in pages if p.get("login")]
    if login or any(p["status"] in (401, 403) or (p["status"] and 300 <= p["status"] < 400) for p in pages):
        gaps.append("ログインが必要な画面があります" + (f"（ログインのフォーム: {', '.join(login[:3])}）" if login else "")
                    + "。ログイン後にしか到達できない機能は巡回できていません。")
    if skipped:
        gaps.append(f"テスト環境（testOnly）ではないため、更新を伴う可能性があるリンク {len(skipped)} 件はたどっていません。")
    result = {"component": comp["id"], "base": base, "pages": pages, "reached": sorted(reached), "skipped": skipped, "gaps": gaps}
    save(inside(home, SOURCES / "crawl.json"), result)
    return result


def _code_texts(home: Path, cfg: dict):
    """(Home-relative path, text) of every text file of the legacy components."""
    from .core import walk

    for comp in cfg.get("components", []):
        if comp.get("side") != "legacy":
            continue
        base = inside(home, comp["path"])
        for path in walk(base) if base.is_dir() else []:
            if path.suffix.lower() in NOT_TEXT or path.stat().st_size > MAX_TEXT:
                continue
            raw = path.read_bytes()
            if b"\0" in raw[:4096]:
                continue
            yield path.relative_to(home).as_posix(), packs.text_of(path)


WRITTEN = re.compile(r"[\w\-./]+")  # a path or a name, as code writes it


def unwritten(home: Path, cfg: dict, entries: dict[str, dict]) -> set[str]:
    """The entries whose URL no other file of the legacy code writes: neither its last part (``list.x``) nor, for one
    declared in a configuration file, its path without the extension (``/list``). A file that only declares it, or that
    is the page itself, is not counted; of a name several entries have (``error.x``), only one written with its folder,
    or in it; and a path that says where the file is in the project (a build file, a tool's report) is no use of the URL.
    An entry without a URL is not asked."""
    wanted: dict[str, set[str]] = {}
    own: dict[str, set[str]] = {}
    folder: dict[str, str] = {}
    place: dict[str, tuple[str, str]] = {}  # its URL's path, and its file's
    paths: dict[str, set[str]] = {}
    for i, e in entries.items():
        path = (entry_url(e) or "").split("?")[0].casefold()
        head, _, last = path.rpartition("/")
        if last:
            own[i], folder[i] = {e["path"], e["module"].partition("#")[0]}, head.rsplit("/", 1)[-1]
            place[i] = (path, "/" + e["module"].partition("#")[0].casefold())
            for name in {last, last.rsplit(".", 1)[0]} if "#" in e["module"] or "." not in last else {last}:
                wanted.setdefault(name, set()).add(i)
                paths.setdefault(name, set()).add(path)
    left = set(own)
    for rel, text in _code_texts(home, cfg):
        here = rel.casefold().split("/")[-2] if "/" in rel else ""
        for name in set(WRITTEN.findall(text)):
            head, _, last = name.casefold().rpartition("/")
            before = head.rsplit("/", 1)[-1].strip(".")
            if last in wanted and ("." in last or "/" in name):  # a name several paths share, written alone or under another folder, is another page's
                full = "/" + name.lstrip("./")
                left -= {i for i in wanted[last] if rel not in own[i] and (len(paths[last]) == 1 or folder[i] == (before or here))
                         and not (len(full) > len(place[i][0]) and place[i][1].endswith(full))}  # its place in the project: a tool's report
    return left


def _shape(code: str) -> str:
    """A pattern for codes written like this one (``KNA010``: three letters, three digits). It ends where the code does:
    no digit goes on, and after a last letter no word it would be the start of (``KNA010A`` is not in ``KNA010Action``,
    but is in ``KNA010AAction``)."""
    parts = re.findall(r"[A-Za-z]+|\d+|[^A-Za-z\d]+", code)
    return ("".join(rf"[A-Za-z]{{{len(r)}}}" if r[0].isalpha() else rf"\d{{{len(r)}}}" if r[0].isdigit() else re.escape(r) for r in parts)
            + (r"(?![a-z0-9]|[A-Z](?![a-z]))" if parts[-1][0].isalpha() else r"(?![0-9])"))


class Ids:
    """The documents' codes that look like an ID (letters and digits: ``KNA010``), found where a text writes them,
    whatever the case. Of the known IDs that could be read at one place the longest is the one written: ``KNA010A``
    does not mention ``KNA010`` when the documents have both."""

    def __init__(self, codes) -> None:
        self.known = {c.upper(): c for c in codes if ID_LIKE.fullmatch(c)}
        by_length = {_shape(c): len(c) for c in self.known.values()}
        shapes = sorted(by_length, key=lambda x: (-by_length[x], x))
        self.shapes = [re.compile(x) for x in shapes]
        self.start = re.compile(r"(?<![A-Za-z0-9])(?=" + "|".join(shapes) + ")") if shapes else None

    def find(self, text: str):
        """(code, position) for each place an ID is written."""
        for at in self.start.finditer(text) if self.start else ():
            for shape in self.shapes:
                m = shape.match(text, at.start())
                if m and m.group().upper() in self.known:
                    yield self.known[m.group().upper()], at.start()
                    break


def code_mentions(home: Path, cfg: dict, codes: list[str]) -> dict[str, dict[str, list[int]]]:
    """For each code of a document (a master table's code, a feature or screen ID), the files of the legacy code that
    use it, each with the lines (the first ``LINES``): as a quoted literal, or through a name it is assigned to (``ORDER_ENTRY =
    "A1200"`` in one file, ``ORDER_ENTRY`` in another). A code that looks like an ID (letters and digits: ``KNA010``)
    is also found anywhere it is written: a comment, a class name (``KNA010Action``), a URL, and the file's own name
    (line 0). Case is ignored for an ID; a longer ID is not a shorter one (``KNA0101`` is not ``KNA010``, see ``Ids``)."""
    codes = sorted({c for c in codes if CODE_VALUE.fullmatch(c)}, key=len, reverse=True)
    if not codes:
        return {}
    alt = "|".join(map(re.escape, codes))
    literal = re.compile(rf"[\"'`]({alt})[\"'`]")
    assigned = re.compile(rf"\b([A-Za-z_]\w*)\s*[:=]\s*[\"'`]({alt})[\"'`]")
    ids = Ids(codes)
    found: dict[str, dict[str, list[int]]] = {}
    names: dict[str, set[str]] = {}

    def add(code: str, rel: str, text: str, pos: int) -> None:
        lines = found.setdefault(code, {}).setdefault(rel, [])
        line = text.count("\n", 0, pos) + 1 if pos >= 0 else 0
        if len(lines) < LINES and line not in lines:
            lines.append(line)

    for rel, text in _code_texts(home, cfg):
        for m in literal.finditer(text):
            add(m.group(1), rel, text, m.start())
        for m in assigned.finditer(text):
            names.setdefault(m.group(1), set()).add(m.group(2))
        for code, _ in ids.find(rel.rsplit("/", 1)[-1]):
            add(code, rel, text, -1)
        for code, pos in ids.find(text):
            add(code, rel, text, pos)
    names = {n: c for n, c in names.items() if len(n) > 2}  # a one- or two-letter variable says nothing
    if names:
        named = re.compile(r"\b(" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")\b")
        for rel, text in _code_texts(home, cfg):
            for m in named.finditer(text):
                for code in names[m.group(1)]:
                    add(code, rel, text, m.start())
    return found


def save_documents(home: Path, cfg: dict) -> dict:
    result = read_documents(home, cfg)
    save(inside(home, SOURCES / "documents.json"), result)
    return result


# -------------------------------------------------------------- matching

def entry_url(entry: dict) -> str | None:
    """The URL of an entry: its ``url`` field, or its name when the name is a path. A name may say more after the URL
    (``/order #cancel``: which operation behind one URL); that part is not the URL."""
    for value in (entry.get("url"), entry.get("name")):
        if isinstance(value, str) and value.startswith("/"):
            return value.split()[0]
    return None


def url_pattern_match(pattern: str, url: str) -> bool:
    """Does a URL pattern apply to a URL (its path)? ``/*`` is every URL, ``/admin/*`` a prefix, ``*.html`` an extension,
    anything else the exact path. These are the patterns web containers use to map URLs to code."""
    path = urllib.parse.urlsplit(url).path or "/"
    if pattern == "/*":
        return True
    if pattern.endswith("/*"):
        return path == pattern[:-2] or path.startswith(pattern[:-1])
    if pattern.startswith("*."):
        return path.endswith(pattern[1:])
    return path == pattern


def url_match(wanted: str, seen: str) -> bool:
    """Same path, and every query parameter of ``wanted`` is present in ``seen``."""
    a, b = urllib.parse.urlsplit(wanted), urllib.parse.urlsplit(seen)
    if a.path != b.path:
        return False
    need, have = urllib.parse.parse_qsl(a.query), urllib.parse.parse_qsl(b.query)
    return all(p in have for p in need)
