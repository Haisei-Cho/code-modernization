"""Which pages and URLs each file of a web application opens, whatever way the link is written. Standard library only.

``pagetext`` reads the links a person can read (a link's text and its ``href``). Most of an old system's links are not
written that way: ``window.open('x.jsp?id=' + id)``, ``popupPage(600, 800, '<%=ctx%>/order/edit.do')``, a form that a
script sends, ``$.post(url)`` in a script file, ``sendRedirect`` in Java, and a menu kept in a table whose rows an SQL
file inserts. Without them a dialog looks like a page nobody opens. They are read here as ``opens``: ``module`` (a
file, or the table: ``db:MENU``) opens ``url``, with the name a table's row gives it (``text``).

What is read is a path with one of the application's extensions (``.jsp``, and those ``web.xml`` maps: ``*.do``)
inside a string or an attribute, outside comments. A server-side expression in front of a path is the application's
own address (``<%=request.getContextPath()%>/x.jsp`` is ``/x.jsp``). A path joined with a value (``"/order/" + tab +
".jsp"``) is a pattern, ``/order/*.jsp``. A page that is included that way is made of the pages the pattern names (its
tabs): they come back as ``include`` edges, except a page of that folder another file opens by its own name. A page
that writes a script or a style (``<script src="menu.js.jsp">``) is a part of the page that loads it too.

A relative path is taken from the page's own URL; in a script file, from the pages that load the script. A path in
Java or in a table is taken from the web root.
"""

from __future__ import annotations

import posixpath
import re
from bisect import bisect_right
from pathlib import Path

PAGES = (".jsp", ".jspf", ".jspx", ".html", ".htm", ".inc", ".tag")
SCRIPTS = (".js",)
EXTENSIONS = {"jsp", "jspx", "jspf", "do", "action", "faces", "jsf", "html", "htm"}
BIG = 30_000_000  # an SQL dump larger than this is not read
VALUE = "\x01"  # stands for a value the server writes into the page
EXPRESSION = re.compile(r"<%=(.*?)%>|\$\{[^{}]*\}|#\{[^{}]*\}", re.S)
SHOWN_VALUE = re.compile(r"""<c:out\b[^<>]*?\bvalue\s*=\s*(["'])(.*?)\1[^<>]*/?>""", re.S)  # written as its value: often the application's address
PAGE_COMMENT = re.compile(r"<%--.*?--%>", re.S)
SCRIPT_BLOCK = re.compile(r"(<script\b[^>]*>.*?</script\s*>)", re.S | re.I)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
CODE_COMMENT = re.compile(r"/\*.*?\*/|(?:^|(?<=[\s;{}]))//[^\n]*", re.S)
BARE_FORM = re.compile(r"""<[\w-]+:(?:form|link|rewrite)\b[^<>]*?\b(?:action|page|forward)\s*=\s*["'](/[\w\-./]+)(?=["'?])""", re.I)
SCRIPT_SRC = re.compile(r"""<(?:script\b[^<>]*?\bsrc|link\b[^<>]*?\bhref)\s*=\s*["']([^"'?]+?\.(?:js|jsp))(?=["'?;])""", re.I)
NO_LINK = re.compile(r"""<%@\s*include\b[^>]*>|\berrorPage\s*=\s*(["']).*?\1|<(?:jsp:include|c:import|jsp:directive\.include)\b[^<>]*?\b(?:page|url|file)\s*=\s*(["'])[^"'<]*\2""", re.I)
INCLUDED = re.compile(r"""<(?:jsp:include|c:import|jsp:forward)\b[^<>]*?\b(?:page|url)\s*=\s*(["'])\s*<%=(.*?)%>""", re.S)
INSERT = re.compile(r"\binsert\s+(?:ignore\s+)?into\s+[`\"\[]?(?:\w+[`\"\]]?\.[`\"\[]?)?(\w+)", re.I)
ROW_TEXT = re.compile(r"""\(\s*(?:\d+\s*,\s*|null\s*,\s*)*(["'])((?:(?!\1)[^\\\n]){2,80})\1""", re.I)
FAMILY = 200  # pages a computed include may stand for: more, and the pattern says nothing


def paths(extensions: set[str]) -> tuple[re.Pattern, re.Pattern, re.Pattern]:
    """The patterns for a whole path, a path joined with values by ``+``, and a path with a server value inside it."""
    ext = "|".join(sorted(map(re.escape, extensions), key=len, reverse=True))
    start = rf"(?<=[\"'=(\s{VALUE}])"
    folder = r"(?:\.{0,2}/)?(?:[\w\-]+/|\.\./)*"
    whole = re.compile(rf"{start}({folder}[\w\-][\w\-.]*\.(?:{ext}))(\?[\w\-.=&%]*)?(?![\w\-./])", re.I)
    joined = re.compile(rf"[\"'{VALUE}]({folder}[\w\-]+/[\w\-]*)[\"']\s*\+[^\n;]{{1,160}}?\+\s*[\"']([\w\-]*\.(?:{ext}))(?![\w\-./])", re.I)
    inside = re.compile(rf"[\"'{VALUE}]({folder}[\w\-]+/[\w\-]*){VALUE}([\w\-]*\.(?:{ext}))(?![\w\-./])", re.I)
    return whole, joined, inside


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def page_code(src: str) -> str:
    """A page without its comments, the parts it includes and its error page (it opens neither), each server-side
    expression as one value (and its lines kept). Old pages hide a script from old browsers in ``<!-- -->``: that is
    not a comment."""
    src = NO_LINK.sub(_blank, PAGE_COMMENT.sub(_blank, src))
    parts = SCRIPT_BLOCK.split(src)
    src = "".join(CODE_COMMENT.sub(_blank, p) if n % 2 else HTML_COMMENT.sub(_blank, p) for n, p in enumerate(parts))
    src = SHOWN_VALUE.sub(lambda m: m.group(2) + "\n" * (m.group(0).count("\n") - m.group(2).count("\n")), src)
    return EXPRESSION.sub(lambda m: VALUE + "\n" * m.group(0).count("\n"), src)


def place(url: str, here: str | None) -> str | None:
    """A path as written, from the web root: a relative one from ``here`` (the URL of the page it is on)."""
    if url.startswith("/"):
        return posixpath.normpath(url)
    if here is None:
        return None
    found = posixpath.normpath(posixpath.join(posixpath.dirname(here), url))
    return None if found.startswith("/..") else found


def written(text: str, patterns: tuple[re.Pattern, ...]):
    """Every (path, query, position) in a piece of code. A path joined with a value has ``*`` where the value goes."""
    whole, joined, inside = patterns
    for m in whole.finditer(text):
        yield _rooted(m), m.group(2) or "", m.start(1)
    for rx in (joined, inside):
        for m in rx.finditer(text):
            yield f"{_rooted(m)}*{m.group(2)}", "", m.start(1)


def _rooted(m: re.Match) -> str:
    """The path as written; after a server-side value (the application's own address) it is one from the web root."""
    return from_root(m.group(1)) if m.string[m.start(1) - 1] == VALUE else m.group(1)


def from_root(url: str) -> str:
    return "/" + re.sub(r"^(?:\.{0,2}/)+", "", url)


class Opens:
    """What was found: each URL a file opens once, and the ``include`` edges."""

    def __init__(self) -> None:
        self.found: dict[tuple[str, str], dict] = {}
        self.edges: list[dict] = []

    def add(self, module: str, url: str | None, path: str, line: int, *, query: str = "", text: str = "") -> bool:
        if not url or url == "/":
            return False
        self.found.setdefault((module, url + query), {"module": module, "url": url + query, "path": path, "line": line,
                                                      **({"text": text} if text else {})})
        return True


def read(files: dict[str, Path], roots: list[str], extensions: set[str], text_of, java: dict[str, str]) -> tuple[list[dict], list[dict], list[tuple[str, str]]]:
    """(``opens``, ``include`` edges, (page, a page it includes by a computed name)) of a component. ``files``:
    component path -> file; ``roots``: the web roots, ending with ``/``; ``java``: component path -> source."""
    patterns = paths(EXTENSIONS | extensions)
    ending = re.compile(r"\.(?:" + "|".join(sorted(map(re.escape, EXTENSIONS | extensions))) + r")\b", re.I)
    found = Opens()
    scripts: dict[str, str] = {}
    loads: dict[str, list[tuple[str, str]]] = {}  # script file -> (the page that loads it, its URL)
    computed: list[tuple[str, str]] = []  # (page, a page its include may name)
    loaded: list[tuple[str, str]] = []  # (page, a page it loads as a script or a style)

    def web_of(rel: str) -> str | None:
        return next((r for r in roots if rel.startswith(r)), None if roots else "")

    for rel, file in files.items():
        ext = file.suffix.lower()
        if ext in SCRIPTS and ".min." not in file.name.lower():
            scripts[rel] = ""
        if ext not in PAGES:
            continue
        raw = text_of(file)
        web = web_of(rel)
        here = "/" + rel[len(web):] if web is not None else None
        code = page_code(raw)
        lines = [m.start() for m in re.finditer("\n", code)]
        for url, query, pos in written(code, patterns):
            found.add(rel, place(url, here), rel, bisect_right(lines, pos) + 1, query=query)
        for m in BARE_FORM.finditer(code):
            found.add(rel, m.group(1), rel, bisect_right(lines, m.start()) + 1)
        shown = [m.span() for m in INCLUDED.finditer(PAGE_COMMENT.sub(_blank, raw))]
        for m in EXPRESSION.finditer(PAGE_COMMENT.sub(_blank, raw)):  # a path built inside an expression
            if m.group(1) and ending.search(m.group(1)) and not any(a <= m.start() < b for a, b in shown):  # an include opens nothing
                for url, query, _ in written(m.group(1), patterns):
                    found.add(rel, place(url, here), rel, raw.count("\n", 0, m.start()) + 1, query=query)
        for m in SCRIPT_SRC.finditer(code):
            src = m.group(1)
            target = place(from_root(src.lstrip(VALUE)) if src.startswith(VALUE) else src, here)
            if target and web is not None and web + target.lstrip("/") in files:
                if target.endswith(".jsp"):
                    loaded.append((rel, web + target.lstrip("/")))
                else:
                    loads.setdefault(web + target.lstrip("/"), []).append((rel, here))
        for m in INCLUDED.finditer(PAGE_COMMENT.sub(_blank, raw)):
            for url, _, _ in written(m.group(2), patterns):
                target = place(url, here) if "*" in url else None
                if target is None or web is None:
                    continue
                shape = re.compile(re.escape(web + target.lstrip("/")).replace(r"\*", r"[^/]*"), re.I)
                hits = [x for x in files if shape.fullmatch(x) and x != rel]
                if 0 < len(hits) <= FAMILY:
                    computed += [(rel, x) for x in hits]
    for rel in scripts:
        raw = CODE_COMMENT.sub(_blank, text_of(files[rel]))
        if not ending.search(raw):
            continue
        lines = [m.start() for m in re.finditer("\n", raw)]
        heres = list(dict.fromkeys(h for _, h in loads.get(rel, []) if h))
        folders = {posixpath.dirname(h): h for h in heres}
        opened = False
        for url, query, pos in written(raw, patterns):
            for here in list(folders.values())[:10] or [None]:
                opened |= found.add(rel, place(url, here), rel, bisect_right(lines, pos) + 1, query=query)
        if opened:  # a script that opens pages is a part of the pages that load it
            found.edges += [{"from": page, "to": rel, "kind": "include"} for page in dict.fromkeys(p for p, _ in loads.get(rel, []))]
    for rel, src in java.items():
        if not ending.search(src):
            continue
        src = CODE_COMMENT.sub(_blank, src)
        lines = [m.start() for m in re.finditer("\n", src)]
        for url, query, pos in written(src, patterns):
            found.add(rel, from_root(url), rel, bisect_right(lines, pos) + 1, query=query)
    for rel, file in files.items():
        if file.suffix.lower() == ".sql" and file.stat().st_size <= BIG:
            _table(rel, text_of(file), patterns[0], ending, found)
    by_name: dict[str, set[str]] = {}  # URL -> the files that open it by its own name
    for module, url in found.found:
        by_name.setdefault(url.split("?")[0], set()).add(module)
    parts = [(page, x) for page, x in computed if not by_name.get("/" + x[len(web_of(x) or ""):], set()) - {x, page}]
    parts = list(dict.fromkeys(parts + loaded))
    found.edges += [{"from": page, "to": x, "kind": "include"} for page, x in parts]
    return list(found.found.values()), found.edges, parts


def _table(rel: str, raw: str, whole: re.Pattern, ending: re.Pattern, found: Opens) -> None:
    """The URLs that rows inserted into a table hold: the table opens them (a menu, a list of forms), with the first
    text of the row as the name it gives."""
    if not ending.search(raw):
        return
    inserts = [(m.start(), m.group(1)) for m in INSERT.finditer(raw)]
    starts = [p for p, _ in inserts]
    lines = [m.start() for m in re.finditer("\n", raw)]
    for m in whole.finditer(raw):
        n = bisect_right(starts, m.start()) - 1
        if n < 0 or ";\n" in raw[starts[n]:m.start()].replace(";\r", ";"):
            continue
        row = raw.rfind("(", starts[n], m.start())
        said = ROW_TEXT.match(raw, row) if row >= 0 else None
        text = said.group(2).strip() if said and "/" not in said.group(2) and not ending.search(said.group(2)) else ""
        found.add(f"db:{inserts[n][1]}", from_root(m.group(1)), rel, bisect_right(lines, m.start()) + 1, text=text)
