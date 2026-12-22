"""Java EE detector: what the containers run, read from the deployment descriptors and the annotations. Standard library
only. ``python detect.py <component root>`` prints JSON.

Entries: servlets and JSPs requested directly (web.xml, ``@WebServlet``), message-driven beans, EJB timers, JAX-RS
resource methods, JAX-WS and Axis 1 services, Quartz jobs, timer tasks, scheduled methods, JBoss services, and
``main`` methods a script names. Filters and listeners are interceptors: they run around the requests whose URL
matches their patterns. Edges: what the container itself dispatches (a servlet to its ``doGet``; an EJB's remote or
local interface to the bean class, which an EJB 2 bean does not implement). The call map inside the code is the Java
pack's: the IDs here (``path#method``) are the ones it uses. Labels: the text a person reads on the pages (``pagetext``).

The front controllers of other frameworks (the Struts ``ActionServlet``) are left to their packs; other servlets of a
library go to ``gaps``. Only what the files prove is reported.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))

import opens  # noqa: E402
import pagetext  # noqa: E402

SKIP = {".git", ".svn", ".hg", "node_modules", "__pycache__", ".modernize", "target", ".gradle"}
HTTP = ("service", "doGet", "doPost", "doPut", "doDelete", "doHead", "doOptions", "doTrace", "init")
VERBS = ("GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS", "PATCH")
OTHER_PACKS = ("ActionServlet",)  # front controllers whose entries another pack reads
REST_SERVLETS = re.compile(r"resteasy|jersey|ServletContainer$|CXFNonSpringJaxrsServlet|HttpServletDispatcher", re.I)
AXIS_SERVLET = re.compile(r"\.axis2?\.transport\.http\.AxisServlet$")
SCRIPTS = {".sh", ".bash", ".ksh", ".csh", ".bat", ".cmd", ".ps1", ".cron", ".crontab"}
MARKERS = re.compile(r"@(?:WebServlet|WebFilter|WebListener|MessageDriven|Schedule|Schedules|Timeout|Scheduled|WebService|Path|ApplicationPath)\b")
ANNOT = re.compile(r"@([\w.]+)\s*(\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))?\s*")
SIG = re.compile(r"(?:(?:public|protected|private|static|final|synchronized|abstract|native|default|transient|strictfp)\s+)*"
                 r"(?:<[^<>]*(?:<[^<>]*>[^<>]*)*>\s*)?(?:[\w.$]+(?:\s*<[^{};()]*?>)?(?:\s*\[\s*\])*\s+)?(\w+)\s*\(")
CLASS = re.compile(r"(?:(?:public|protected|private|static|final|abstract|strictfp)\s+)*(class|interface|enum|@interface)\s+(\w+)")


def walk(root: Path):
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for name in sorted(names):
            yield Path(current) / name


def text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp932", "euc-jp"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("iso-8859-1")


def short(*parts) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:10]


def line_at(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def mask(src: str) -> str:
    """The source with comments and the insides of string and char literals blanked (same length, same lines), so
    that braces and parentheses in them do not mislead the structure found by regular expressions."""
    out = list(src)
    for m in re.finditer(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""", src, re.S):
        start, end = m.span()
        if m[0][0] in "\"'":
            start, end = start + 1, end - 1
        for i in range(start, end):
            if out[i] != "\n":
                out[i] = " "
    return "".join(out)


def strings(raw: str) -> list[str]:
    return re.findall(r'"((?:\\.|[^"\\])*)"', raw or "")


def parse(raw: str):
    if re.search(r"<!ENTITY\b", raw, re.I):
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    for node in root.iter():
        node.tag = node.tag.split("}")[-1] if isinstance(node.tag, str) else node.tag
    return root


def first_line(raw: str, *texts: str) -> int:
    for t in texts:
        if t:
            at = raw.find(t)
            if at >= 0:
                return line_at(raw, at)
    return 1


class Source:
    """One Java file: its top-level type, what it extends and implements, and its declarations with their annotations."""

    def __init__(self, rel: str, src: str) -> None:
        self.rel, self.src = rel, src
        self.masked = mask(src)
        pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", self.masked, re.M)
        self.package = pkg.group(1) if pkg else ""
        self.stem = rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        self.fqn = f"{self.package}.{self.stem}" if self.package else self.stem
        self.imports = re.findall(r"^\s*import\s+([\w.]+(?:\.\*)?)\s*;", self.masked, re.M)
        decl = re.search(r"\b(class|interface|enum)\s+" + re.escape(self.stem) + r"\b(?:\s*<[^{]*?>)?([^{]*)\{", self.masked)
        self.kind = decl.group(1) if decl else ""
        head = decl.group(2) if decl else ""
        ext = re.search(r"\bextends\s+([\w.<>,\s]+?)(?:\bimplements\b|$)", head)
        imp = re.search(r"\bimplements\s+([\w.<>,\s]+)$", head)
        names = lambda s: [re.sub(r"<.*", "", n).strip() for n in re.split(r",(?![^<]*>)", s) if n.strip()]  # noqa: E731
        self.extends = names(ext.group(1)) if ext else []
        self.implements = names(imp.group(1)) if imp else []
        self.class_start = decl.start() if decl else 0
        self._decls: list[tuple[str, int, list[tuple[str, str]], bool]] | None = None

    def decls(self) -> list[tuple[str, int, list[tuple[str, str]], bool]]:
        """Methods and types declared in the file: (name, position, annotations [(name, raw arguments)], is a type). A method
        declaration is a signature followed by a body or ``;``; calls are not, since nothing precedes them but an
        expression. Found from each point where a declaration can start (after ``;``, ``{`` or ``}``)."""
        if self._decls is None:
            found = []
            m = self.masked
            for b in re.finditer(r"[;{}]", m):
                pos = b.end()
                annots = []
                while True:
                    ws = re.match(r"\s*", m[pos:pos + 200])
                    pos += ws.end()
                    a = ANNOT.match(m, pos)
                    if not a or m.startswith("@interface", pos):
                        break
                    annots.append((a.group(1).rsplit(".", 1)[-1], self.src[a.start(2):a.end(2)] if a.group(2) else ""))
                    pos = a.end()
                c = CLASS.match(m, pos)
                if c:
                    found.append((c.group(2), pos, annots, True))
                    continue
                s = SIG.match(m, pos)
                if s and s.group(1) not in ("if", "for", "while", "switch", "catch", "return", "new", "throw", "else", "synchronized", "try", "do"):
                    close = _close(m, s.end() - 1)
                    tail = re.match(r"\s*(?:throws\s+[\w.,\s]+)?([{;])", m[close:close + 400]) if close else None
                    if tail and (tail.group(1) == "{" or self.kind == "interface" or "abstract" in m[pos:s.start(1)]):
                        found.append((s.group(1), s.start(1), annots, False))
            self._decls = found
        return self._decls

    def defines(self, name: str) -> int | None:
        """The line of the first declaration of the method ``name`` in this file (with a body, or in an interface)."""
        for n, pos, _, is_type in self.decls():
            if n == name and not is_type:
                return line_at(self.src, pos)
        return None

    def methods(self, annotation: str | None = None) -> list[tuple[str, int, dict[str, str]]]:
        """Methods of the top-level type (not of types nested in it), with their annotations by name."""
        out = []
        for n, pos, annots, is_type in self.decls():
            if is_type or n == self.stem or pos < self.class_start or _depth(self.masked, self.class_start, pos) != 1:
                continue
            found = dict(annots)
            if annotation is None or annotation in found:
                out.append((n, line_at(self.src, pos), found))
        return out

    def type_annotations(self) -> dict[str, str]:
        for n, pos, annots, is_type in self.decls():
            if is_type and n == self.stem and pos <= self.class_start:
                return dict(annots)
        head = self.masked[:self.class_start]  # annotations at the start of the file, before the first ; { }
        return {a.group(1).rsplit(".", 1)[-1]: self.src[a.start(2):a.end(2)] if a.group(2) else "" for a in ANNOT.finditer(head)
                if not head[:a.start()].rstrip().endswith("import")}


def _close(m: str, open_at: int) -> int | None:
    depth = 0
    for i in range(open_at, min(len(m), open_at + 4000)):
        if m[i] == "(":
            depth += 1
        elif m[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def _depth(m: str, start: int, pos: int) -> int:
    return m.count("{", start, pos) - m.count("}", start, pos)


def main(root: Path) -> dict:
    files = list(walk(root))
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
    known = {rel(p) for p in files}
    by_fqn: dict[str, Source] = {}
    sources: list[Source] = []
    xmls: list[tuple[str, str]] = []
    named: list[tuple[str, bool, str]] = []  # (file, is a page, the page it names): views and parts, not entries
    scripts: list[tuple[str, str]] = []
    gaps: list[str] = []
    for p in files:
        ext = p.suffix.lower()
        if ext == ".java":
            s = Source(rel(p), text(p))
            sources.append(s)
            by_fqn.setdefault(s.fqn, s)
            named += [(s.rel, False, x) for x in re.findall(r'"([^"\s]*\.jspx?)\b', s.src)]
        elif ext in (".xml", ".wsdd"):
            raw = text(p)
            xmls.append((rel(p), raw))
            named += [(rel(p), False, x) for x in re.findall(r"[\w\-./]+\.jspx?\b", raw)]
        elif ext in (".jsp", ".jspf", ".jspx", ".inc", ".tag"):
            named += [(rel(p), True, ref) for pair in re.findall(
                r"""<%@\s*include\s+file\s*=\s*["']([^"']+)|<jsp:(?:include|forward)\s[^>]*?page\s*=\s*["']([^"'?]+)""", text(p))
                for ref in pair if ref]
        elif ext in SCRIPTS or p.name.lower() in ("crontab",):
            scripts.append((rel(p), text(p)))

    def find(name: str, s: Source | None) -> Source | None:
        """The program's source for a class named in ``s`` (qualified, imported, same package, wildcard import)."""
        name = re.sub(r"<.*", "", name).strip()
        if name in by_fqn:
            return by_fqn[name]
        if s is None or "." in name:
            return None
        for imp in s.imports:
            if imp.endswith("." + name):
                return by_fqn.get(imp)
        for scope in [s.package] + [i[:-2] for i in s.imports if i.endswith(".*")]:
            hit = by_fqn.get(f"{scope}.{name}" if scope else name)
            if hit:
                return hit
        return None

    def ancestry(s: Source) -> tuple[list[Source], set[str]]:
        """The class and its superclasses in the program, nearest first; and the simple names of every type it
        extends or implements, in the program or not (``Job`` for ``implements org.quartz.Job``)."""
        chain, names, todo, seen = [], set(), [s], set()
        while todo:
            c = todo.pop(0)
            if c.rel in seen:
                continue
            seen.add(c.rel)
            if c.kind == "class" or c is s:
                chain.append(c)
            for parent in c.extends + c.implements:
                names.add(parent.rsplit(".", 1)[-1])
                hit = find(parent, c)
                if hit:
                    todo.append(hit)
        return [c for c in chain if c.kind != "interface"], names

    def dispatch(module: str, s: Source, wanted) -> list[str]:
        """Edges from ``module`` to the methods in ``wanted`` that the class or a class above it in the program writes:
        to the class's own ID (how the Java pack names inherited code run for a subclass) and to the one that holds it."""
        chain, _ = ancestry(s)
        targets = []
        for name in wanted:
            owner = next((c for c in chain if c.defines(name)), None)
            if owner is not None:
                targets += [f"{s.rel}#{name}"] + ([f"{owner.rel}#{name}"] if owner is not s else [])
        edges.extend({"from": module, "to": t, "kind": "dispatch"} for t in targets)
        return targets

    def defined(s: Source, name: str) -> bool:
        return any(c.defines(name) for c in ancestry(s)[0])

    entries: list[dict] = []
    interceptors: list[dict] = []
    edges: list[dict] = []
    seen_entries: set[str] = set()

    def entry(kind: str, name: str, module: str, path: str, line: int, *, group: str | None = None, url: str | None = None,
              scope: str | None = None, **details):
        if module in seen_entries:
            return
        seen_entries.add(module)
        entries.append({"id": "J-" + short(kind, module), "name": name, "module": module, "path": path, "line": line,
                        **({"url": url} if url else {}), **({"group": group} if group else {}), **({"scope": scope} if scope is not None else {}),
                        **({"caller": "system"} if kind in ("rest", "soap") else {}),
                        "details": {"kind": kind, **{k: v for k, v in details.items() if v}}})

    def url_of(pattern: str) -> str | None:
        if pattern.startswith("*."):
            return None
        return pattern[:-1] if pattern.endswith("/*") else pattern or "/"

    # ---------------------------------------------------------------- deployment descriptors
    rest_prefix: list[str] = []
    rest_apps: list[str] = []  # web applications that map a JAX-RS dispatcher: where the resources are served
    axis_prefix = "/services"
    webs, ejbs, jndi, wsdds, mbeans = [], [], {}, [], []
    for name, raw in xmls:
        if not re.search(r"<(?:web-app|web-fragment|ejb-jar|jboss|weblogic-ejb-jar|deployment|server)\b", raw):
            continue
        tree = parse(raw)
        if tree is None:
            gaps.append(f"{name}: XML を解析できません（実体定義を含むか、形式が不正です）。手作業で確認してください。")
        elif tree.tag in ("web-app", "web-fragment"):
            webs.append((name, raw, tree))
        elif tree.tag == "ejb-jar":
            ejbs.append((name, raw, tree))
        elif tree.tag in ("jboss", "weblogic-ejb-jar"):
            for bean in [*tree.iter("session"), *tree.iter("entity"), *tree.iter("message-driven"), *tree.iter("weblogic-enterprise-bean")]:
                n = (bean.findtext("ejb-name") or "").strip()
                for tag in ("jndi-name", "local-jndi-name", "destination-jndi-name"):
                    v = (bean.findtext(tag) or "").strip()
                    if n and v:
                        jndi.setdefault(n, {})[tag] = v
        elif tree.tag == "deployment":
            wsdds.append((name, raw, tree))
        elif tree.tag == "server":
            mbeans.append((name, raw, tree))

    def web_root(name: str) -> str:
        """The folder of the web application a deployment descriptor belongs to (the one holding WEB-INF)."""
        return name.rsplit("WEB-INF/", 1)[0].rstrip("/") if "WEB-INF/" in name else posixpath.dirname(name)

    guarded = []  # the roles a deployment descriptor lets into URLs: a sign of the 業務 behind them
    for name, raw, tree in webs:
        for c in tree.iter("security-constraint"):
            roles = [(r.text or "").strip() for a in c.iter("auth-constraint") for r in a.iter("role-name")]
            for u in (u for w in c.iter("web-resource-collection") for u in w.iter("url-pattern")):
                pattern = (u.text or "").strip()
                for role in roles:
                    if pattern.startswith("/") and role and role != "*":
                        guarded.append({"url": pattern, "text": role[:60], "kind": "guard", "path": name,
                                        "line": first_line(raw, f">{pattern}<")})
        for p in tree.iter("context-param"):
            if (p.findtext("param-name") or "").strip() == "resteasy.servlet.mapping.prefix":
                rest_prefix.append((p.findtext("param-value") or "").strip().rstrip("/"))
        mappings: dict[str, list[str]] = {}
        for m in tree.iter("servlet-mapping"):
            mappings.setdefault((m.findtext("servlet-name") or "").strip(), []).extend((u.text or "").strip() for u in m.findall("url-pattern"))
        for servlet in tree.iter("servlet"):
            sname = (servlet.findtext("servlet-name") or "").strip()
            cls = (servlet.findtext("servlet-class") or "").strip()
            jsp = (servlet.findtext("jsp-file") or "").strip()
            patterns = mappings.get(sname, [])
            at = first_line(raw, f"<servlet-name>{sname}</servlet-name>")
            s = by_fqn.get(cls)
            if cls.rsplit(".", 1)[-1] in OTHER_PACKS or (s and ancestry(s)[1] & set(OTHER_PACKS)):
                continue
            if REST_SERVLETS.search(cls):
                rest_prefix += [p[:-2] for p in patterns if p.endswith("/*")]
                rest_apps.append(web_root(name))
                continue
            if AXIS_SERVLET.search(cls):
                axis_prefix = next((p[:-2] for p in patterns if p.endswith("/*") and "services" in p), axis_prefix)
                continue
            module = f"{name}#{sname}"
            shown = next((u for u in map(url_of, patterns) if u), None)
            if jsp:
                hit = posixpath.normpath(name.rsplit("WEB-INF/", 1)[0] + jsp.lstrip("/"))
                entry("servlet", shown or f"サーブレット {sname}", module, name, at, group=sname, url=shown, scope=web_root(name), urls=patterns, jsp=jsp)
                if hit in known:
                    edges.append({"from": module, "to": hit, "kind": "render"})
            elif s is not None:
                if not dispatch(module, s, HTTP):
                    gaps.append(f"{name}:{at} サーブレット {sname}（{cls}）の service / doGet / doPost が、プログラムのソースに見つかりません。")
                    continue
                entry("servlet", shown or f"サーブレット {sname}", module, name, at, group=sname, url=shown, scope=web_root(name), urls=patterns,
                      **{"class": cls})
            elif cls:
                gaps.append(f"{name}:{at} サーブレット {sname} はライブラリのクラス {cls} です（URL {', '.join(patterns) or 'なし'}）。"
                            "この URL で動く処理は、そのライブラリのパックか agent が調べます。")
            if not patterns and (jsp or s is not None):
                gaps.append(f"{name}:{at} サーブレット {sname} に URL の割り当て（servlet-mapping）がありません。")
        filters: dict[str, list[str]] = {}
        for m in tree.iter("filter-mapping"):
            urls = [(u.text or "").strip() for u in m.findall("url-pattern")]
            urls += [p for sn in m.findall("servlet-name") for p in mappings.get((sn.text or "").strip(), [])]
            filters.setdefault((m.findtext("filter-name") or "").strip(), []).extend(urls)
        for f in tree.iter("filter"):
            fname, cls = (f.findtext("filter-name") or "").strip(), (f.findtext("filter-class") or "").strip()
            at = first_line(raw, f"<filter-name>{fname}</filter-name>")
            urls = sorted({u for u in filters.get(fname, []) if u.startswith(("/", "*."))})
            s = by_fqn.get(cls)
            if s is None:
                if urls:
                    gaps.append(f"注意: {name}:{at} フィルター {fname} はライブラリのクラス {cls} です（{', '.join(urls)}）。"
                                "認証や文字コードを扱うなら、該当する画面のシナリオで確認してください。")
                continue
            if not urls:
                gaps.append(f"{name}:{at} フィルター {fname} の URL パターンがありません（dispatcher だけの指定か、名前の誤りの可能性があります）。")
                continue
            module = f"{s.rel}#doFilter" if any(c.defines("doFilter") for c in ancestry(s)[0]) else s.rel
            interceptors.append({"id": "I-" + short(name, fname), "name": f"フィルター {fname}", "module": module, "path": name, "line": at,
                                 "urls": urls, "scope": web_root(name)})
        for listener in tree.iter("listener"):
            cls = (listener.findtext("listener-class") or "").strip()
            s = by_fqn.get(cls)
            if s is not None:
                interceptors.append({"id": "I-" + short(name, cls), "name": f"リスナー {s.stem}", "module": s.rel, "path": name,
                                     "line": first_line(raw, cls), "urls": ["/*"], "scope": web_root(name)})

    # ---------------------------------------------------------------- EJB
    for name, raw, tree in ejbs:
        for bean in [*tree.iter("session"), *tree.iter("entity")]:
            ejb = (bean.findtext("ejb-name") or "").strip()
            impl = by_fqn.get((bean.findtext("ejb-class") or "").strip())
            if impl is None:
                continue
            chain = ancestry(impl)[0]
            for tag in ("remote", "local", "business-remote", "business-local", "service-endpoint", "home", "local-home"):
                for node in bean.findall(tag):
                    face = by_fqn.get((node.text or "").strip())
                    if face is None:
                        continue
                    home = tag in ("home", "local-home")
                    for method, _, _ in face.methods():
                        target = ("ejb" + method[0].upper() + method[1:]) if home and method.startswith(("create", "find")) else method
                        if home and target == method:
                            continue  # remove() and the like: the container's, not the bean's
                        owner = next((c for c in chain if c.defines(target)), None)
                        if owner is not None:
                            edges.append({"from": f"{face.rel}#{method}", "to": f"{owner.rel}#{target}", "kind": "dispatch"})
            if defined(impl, "ejbTimeout"):
                entry("timer", f"定期実行 {ejb}", f"{impl.rel}#ejbTimeout", impl.rel, impl.defines("ejbTimeout") or 1, group=ejb)
        for bean in tree.iter("message-driven"):
            ejb = (bean.findtext("ejb-name") or "").strip()
            impl = by_fqn.get((bean.findtext("ejb-class") or "").strip())
            dest = " ".join(x for x in [(bean.findtext("message-destination-link") or "").strip(),
                                        (jndi.get(ejb) or {}).get("destination-jndi-name", "")] if x)
            if impl is not None and defined(impl, "onMessage"):
                entry("message", f"メッセージ受信 {ejb}" + (f"（{dest}）" if dest else ""), f"{impl.rel}#onMessage",
                      name, first_line(raw, f"<ejb-name>{ejb}</ejb-name>"), group=ejb, destination=dest)

    # ---------------------------------------------------------------- annotations
    implementors: dict[str, list[Source]] = {}
    for c in sources:
        if c.kind == "class" and "abstract" not in c.masked[max(0, c.class_start - 60):c.class_start]:
            for parent in c.implements + c.extends:
                hit = find(parent, c)
                if hit is not None and hit.kind == "interface":
                    implementors.setdefault(hit.fqn, []).append(c)
    app = next((u for x in sources if "@ApplicationPath" in x.masked for u in strings(x.type_annotations().get("ApplicationPath", ""))), "")
    rest = list(dict.fromkeys(rest_prefix)) or [""]
    for s in sources:
        if not MARKERS.search(s.masked):
            continue
        types = s.type_annotations()
        at = line_at(s.src, s.class_start)
        if "WebServlet" in types:
            urls = [u for u in strings(types["WebServlet"]) if u.startswith(("/", "*."))]
            module = f"{s.rel}#@WebServlet"
            shown = next((u for u in map(url_of, urls) if u), None)
            if dispatch(module, s, HTTP):
                entry("servlet", shown or f"サーブレット {s.stem}", module, s.rel, at, group=s.stem, url=shown, urls=urls)
        if "WebFilter" in types:
            urls = sorted({u for u in strings(types["WebFilter"]) if u.startswith(("/", "*."))})
            if urls:
                interceptors.append({"id": "I-" + short(s.rel), "name": f"フィルター {s.stem}", "module": f"{s.rel}#doFilter"
                                     if s.defines("doFilter") else s.rel, "path": s.rel, "line": at, "urls": urls})
        if "WebListener" in types:
            interceptors.append({"id": "I-" + short(s.rel), "name": f"リスナー {s.stem}", "module": s.rel, "path": s.rel, "line": at, "urls": ["/*"]})
        if "MessageDriven" in types and defined(s, "onMessage"):
            entry("message", f"メッセージ受信 {s.stem}", f"{s.rel}#onMessage", s.rel, s.defines("onMessage"), group=s.stem)
        for method, mline, annots in s.methods():
            for key, kind, label in (("Schedule", "timer", "定期実行"), ("Schedules", "timer", "定期実行"), ("Timeout", "timer", "定期実行"),
                                     ("Scheduled", "timer", "定期実行")):
                if key in annots:
                    entry(kind, f"{label} {s.stem}.{method}", f"{s.rel}#{method}", s.rel, mline, group=s.stem,
                          schedule=" ".join(strings(annots[key])) or annots[key].strip("()"))
        if "WebService" in types and s.kind == "class":
            marked = [m for m in s.methods() if "WebMethod" in m[2]]
            service = next(iter(re.findall(r'serviceName\s*=\s*"([^"]+)"', types["WebService"])), s.stem)
            for method, mline, annots in marked or [m for m in s.methods() if _public(s, m[0])]:
                if "exclude" in annots.get("WebMethod", "") and "true" in annots.get("WebMethod", ""):
                    continue
                entry("soap", f"SOAP {service}.{method}", f"{s.rel}#{method}", s.rel, mline, group=service)
        if "Path" in types and s.kind in ("class", "interface"):
            # annotations on an interface hold for the classes that implement it: their methods are the entries
            runners = [s] if s.kind == "class" else implementors.get(s.fqn, [])
            if not runners:
                gaps.append(f"{s.rel}:{at} @Path のインターフェースを実装するクラスが、プログラムのソースに見つかりません。")
            base = (strings(types["Path"]) or [""])[0]
            found = False
            for method, mline, annots in s.methods():
                verbs = [v for v in VERBS if v in annots]
                if not verbs:
                    continue
                found = True
                sub = (strings(annots.get("Path", "")) or [""])[0]
                url = "/" + "/".join(x.strip("/") for x in (rest[0], app, base, sub) if x.strip("/"))
                resource = "/" + "/".join(x.strip("/") for x in (rest[0], app, base) if x.strip("/"))
                for c in runners:
                    entry("rest", f"{url} ({verbs[0]})", f"{c.rel}#{method}", s.rel, mline, group=resource, url=url, method=verbs[0],
                          scope=rest_apps[0] if len(set(rest_apps)) == 1 else None)
            if not found:
                gaps.append(f"{s.rel}:{at} @Path のクラスに、HTTP メソッド（@GET など）の付いたメソッドがありません（サブリソースの可能性があります）。")

    # ---------------------------------------------------------------- Axis 1 services, JBoss services
    for name, raw, tree in wsdds:
        for service in tree.iter("service"):
            sname = service.get("name") or ""
            params = {p.get("name"): p.get("value") or "" for p in service.findall("parameter")}
            s = by_fqn.get(params.get("className", ""))
            if s is None:
                if params.get("className"):
                    gaps.append(f"{name}: サービス {sname} のクラス {params['className']} のソースが見つかりません。")
                continue
            allowed = params.get("allowedMethods", "*").split()
            methods = [m for m in s.methods() if (allowed == ["*"] and _public(s, m[0])) or m[0] in allowed]
            url = f"{axis_prefix}/{sname}"
            for method, mline, _ in methods:
                entry("soap", f"{url} #{method}", f"{s.rel}#{method}", name, first_line(raw, f'name="{sname}"'), group=sname, url=url)
    for name, raw, tree in mbeans:
        for mb in tree.iter("mbean"):
            s = by_fqn.get(mb.get("code") or "")
            if s is not None:
                entry("service", f"サービス {s.stem}", s.rel, name, first_line(raw, mb.get("code")), group=s.stem, objectName=mb.get("name"))

    # ---------------------------------------------------------------- jobs, timer tasks, main
    mains: dict[str, Source] = {}
    for s in sources:
        if s.kind != "class":
            continue
        chain, names = ancestry(s)
        for parents, method, label in (({"Job", "StatefulJob", "InterruptableJob"}, "execute", "ジョブ"),
                                       ({"QuartzJobBean"}, "executeInternal", "ジョブ"), ({"TimerTask"}, "run", "タイマー")):
            if names & parents and "abstract" not in s.masked[max(0, s.class_start - 60):s.class_start] and defined(s, method):
                entry("job", f"{label} {s.stem}", f"{s.rel}#{method}", s.rel, s.defines(method) or line_at(s.src, s.class_start), group=s.stem)
                break
        if re.search(r"\bstatic\s+void\s+main\s*\(\s*(?:final\s+)?String", s.masked):
            mains[s.fqn] = s
    for path, raw in scripts:
        for fqn, s in mains.items():
            m = re.search(r"(?<![\w.])" + re.escape(fqn) + r"(?![\w])", raw)
            if m:
                entry("batch", f"バッチ {s.stem}", f"{s.rel}#main", path, line_at(raw, m.start()), group=s.stem, script=path)

    # ---------------------------------------------------------------- pages requested directly
    welcome = set()
    roots = sorted({name.rsplit("WEB-INF/", 1)[0] for name, _, _ in webs if "WEB-INF/" in name}, key=len, reverse=True)
    for _, _, tree in webs:
        welcome |= {(w.text or "").strip() for w in tree.iter("welcome-file")}
    openable = {}  # the pages a browser can request: component path -> (web root, path inside it)
    for path in sorted(known):
        web = next((r for r in roots if path.startswith(r)), None) if path.lower().endswith((".jsp", ".jspx")) else None
        if web is not None and not path[len(web):].upper().startswith(("WEB-INF/", "META-INF/")):
            openable[path] = (web, path[len(web):])
    by = views_named(named, roots, openable)
    mapped = {(u.text or "").strip()[2:].lower() for _, _, tree in webs for m in tree.iter("servlet-mapping") for u in m.iter("url-pattern")
              if (u.text or "").strip().startswith("*.")}
    opened, included, joined = opens.read({rel(p): p for p in files}, roots, mapped, text, {s.rel: s.src for s in sources})
    edges.extend(included)
    for page, part in joined:  # a part of the page whose include works its name out: not opened by itself
        if part in openable:
            by.setdefault(part, page)
    views = []
    for path, (web, inner) in openable.items():
        if path in by and posixpath.basename(inner) not in welcome:
            views.append({"module": path, "path": path, "line": 1, "name": "/" + inner, "url": "/" + inner, "scope": web.rstrip("/"),
                          "namedIn": by[path]})
            continue
        entry("page", "/" + inner, path, path, 1, url="/" + inner, scope=web.rstrip("/"))

    labels, counted = pagetext.read(root, files, roots)
    labels += guarded
    stats = {k: sum(1 for e in entries if e["details"]["kind"] == k) for k in sorted({e["details"]["kind"] for e in entries})}
    stats["interceptors"] = len(interceptors)
    stats["views"] = len(views)
    stats["labels"] = counted
    stats["opens"] = len(opened)
    if not webs and not ejbs and not entries:
        gaps.append("web.xml・ejb-jar.xml・コンテナが呼ぶクラスが見つかりません。Java EE のプロジェクトかどうか確認してください。")
    seen = set()
    unique = [e for e in edges if not ((k := (e["from"], e["to"], e["kind"])) in seen or seen.add(k))]
    return {"entries": entries, "interceptors": list({i["id"]: i for i in interceptors}.values()), "edges": unique, "views": views,
            "labels": labels, "opens": opened, "gaps": sorted(set(gaps)), "stats": stats}


def views_named(named: list[tuple[str, bool, str]], roots: list[str], openable: dict[str, tuple[str, str]]) -> dict[str, str]:
    """The pages something names, each with the first file that names it: views shown after processing and parts of
    other pages, not entries. A name is matched by its path, the way it is resolved at run time: an include from the
    folder of the page that writes it (or from the web root, with a leading ``/``); a path in code or configuration
    from the web root or from any folder below it (a Struts module's paths start at the module), so ``/order/list.jsp``
    names ``order/list.jsp`` and ``admin/order/list.jsp``, never ``other/list.jsp``. A path that names no page this
    way is not a page's name: a build file or a tool's report lists the sources by their place in the project
    (``src/main/webapp/x.jsp``), and that place is not a URL."""
    tails: dict[str, list[str]] = {}  # every ending of a page's path inside its web root: x.jsp, order/x.jsp, ...
    for path, (_, inner) in openable.items():
        parts = inner.split("/")
        for i in range(len(parts)):
            tails.setdefault("/".join(parts[i:]), []).append(path)
    found: dict[str, str] = {}
    for src, from_page, ref in named:
        ref = ref.strip()
        if from_page:
            web = next((r for r in roots if src.startswith(r)), None)
            if ref.startswith("/"):
                hits = [web + ref.lstrip("/")] if web is not None else []
            else:
                hits = [posixpath.normpath(posixpath.join(posixpath.dirname(src), ref))]
        else:
            hits = tails.get(re.sub(r"^(?:\.\.?/)+", "", ref).lstrip("/"), [])
        for hit in hits:
            if hit in openable:
                found.setdefault(hit, src)
    return found


def _public(s: Source, method: str) -> bool:
    for n, pos, _, is_type in s.decls():
        if n == method and not is_type:
            head = s.masked[max(0, s.masked.rfind("\n", 0, pos)):pos]
            return "public" in head and "static" not in head
    return False


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        sys.stderr.write("usage: detect.py <component root>\n")
        raise SystemExit(2)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(main(Path(sys.argv[1]).resolve()), ensure_ascii=False))
