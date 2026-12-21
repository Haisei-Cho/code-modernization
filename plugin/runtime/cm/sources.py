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
CODE_VALUE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{1,39}")
NOT_TEXT = {".class", ".jar", ".war", ".ear", ".zip", ".gz", ".tar", ".7z", ".png", ".gif", ".jpg", ".jpeg", ".ico", ".bmp",
            ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".so", ".dll", ".exe", ".bin", ".dat", ".db", ".mdb"}
MAX_TEXT = 2_000_000  # bytes: larger files are data, not code
URL_IN_TEXT = re.compile(r"/[A-Za-z0-9_.\-/]+(?:\?[A-Za-z0-9_.\-=&%]+)?")
DESTRUCTIVE = re.compile(r"delete|remove|destroy|cancel|logout|logoff|signout|reset|drop|truncate|削除|取消|ログアウト", re.I)
LISTED = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$")


# ---------------------------------------------------------------- documents

def _xlsx_rows(path: Path):
    """(sheet, row number, cells) from an .xlsx, with the standard library."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
        book = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        for sheet in book.find("m:sheets", ns):
            target = rels[sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")].lstrip("/")
            name = sheet.get("name")
            root = ET.fromstring(z.read(target if target.startswith("xl/") else "xl/" + target))
            for row in root.iter("{%s}row" % ns["m"]):
                cells = []
                for c in row.findall("m:c", ns):
                    v = c.find("m:v", ns)
                    inline = c.find("m:is", ns)
                    if c.get("t") == "s" and v is not None:
                        cells.append(shared[int(v.text)])
                    elif inline is not None:
                        cells.append("".join(t.text or "" for t in inline.iter("{%s}t" % ns["m"])))
                    else:
                        cells.append(v.text if v is not None and v.text else "")
                yield name, int(row.get("r", 0)), cells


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


def read_documents(home: Path, cfg: dict) -> dict:
    """Candidate features from the registered documents, each with its position. Tables with a header row are read by
    column; list items are taken as they are."""
    candidates: list[dict] = []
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
        header: list[str] | None = None
        name_col = code_col = parent_col = None
        for pos, cells, text in rows:
            if cells is not None:
                if header is None and len(cells) >= 2 and any(NAME_HEADER.search(c) for c in cells):
                    header = cells
                    named = [i for i, c in enumerate(cells) if NAME_HEADER.search(c)]
                    name_col = next((i for i in named if not CODE_HEADER.search(cells[i])), named[0])
                    parent_col = next((i for i, c in enumerate(cells) if i != name_col and PARENT_HEADER.search(c)), None)
                    code_col = next((i for i, c in enumerate(cells) if i not in (name_col, parent_col) and CODE_HEADER.search(c)), None)
                    continue
                if header is not None and any(c.strip() for c in cells):
                    name = cells[name_col].strip() if name_col is not None and name_col < len(cells) else ""
                    code = cells[code_col].strip() if code_col is not None and code_col < len(cells) else ""
                    parent = cells[parent_col].strip() if parent_col is not None and parent_col < len(cells) else ""
                    if name:
                        candidates.append({"file": rel, "pos": pos, "name": name, "urls": URL_IN_TEXT.findall(text), "text": text.strip()[:200],
                                           **({"code": code} if CODE_VALUE.fullmatch(code) else {}),
                                           **({"parent": parent} if CODE_VALUE.fullmatch(parent) else {})})
                continue
            m = LISTED.match(text)
            if m:
                item = m.group(1).strip()
                candidates.append({"file": rel, "pos": pos, "name": item, "urls": URL_IN_TEXT.findall(item), "text": item[:200]})
    return {"documents": cfg.get("documents", []), "candidates": candidates, "gaps": gaps}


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


def code_mentions(home: Path, cfg: dict, codes: list[str]) -> dict[str, set[str]]:
    """For each code of a master table, the files of the legacy code that use it: as a quoted literal, or through a
    name it is assigned to (``ORDER_ENTRY = "A1200"`` in one file, ``ORDER_ENTRY`` in another)."""
    codes = sorted({c for c in codes if CODE_VALUE.fullmatch(c)}, key=len, reverse=True)
    if not codes:
        return {}
    alt = "|".join(map(re.escape, codes))
    literal = re.compile(rf"[\"'`]({alt})[\"'`]")
    assigned = re.compile(rf"\b([A-Za-z_]\w*)\s*[:=]\s*[\"'`]({alt})[\"'`]")
    found: dict[str, set[str]] = {}
    names: dict[str, set[str]] = {}
    for rel, text in _code_texts(home, cfg):
        for m in literal.finditer(text):
            found.setdefault(m.group(1), set()).add(rel)
        for m in assigned.finditer(text):
            names.setdefault(m.group(1), set()).add(m.group(2))
    names = {n: c for n, c in names.items() if len(n) > 2}  # a one- or two-letter variable says nothing
    if names:
        named = re.compile(r"\b(" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + r")\b")
        for rel, text in _code_texts(home, cfg):
            for name in set(named.findall(text)):
                for code in names[name]:
                    found.setdefault(code, set()).add(rel)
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
