"""JSP pages as Java: the code a page runs, written as one Java class per page the way a JSP container translates it, so
that the Java pack maps the page's calls together with the program's. Standard library only.

A page becomes ``_jspService`` of a class named after the page, in the package ``cm_jsp.<its folders>``: its
scriptlets in order, its expressions as ``out.print(...)``, the beans it declares (``jsp:useBean``), and its static
includes inlined (their code runs in the page, with the page's variables). Declarations (``<%! %>``) become members of
the class. Template text and EL are not Java and are left out. A custom tag with a body is a block, as a container
writes the body inside a loop. A tag of a library the component defines (its TLD) runs its handler class there: the page
calls its tag methods, and the variables the TLD gives the tag are declared; a tag of another library declares the
variable it names (``id``, with its ``type``), as Struts and JSTL tags do. Every line of the class keeps the place it
came from (``origin``), so that what is said about a line points into the page or the fragment that wrote it.
"""

from __future__ import annotations

import posixpath
import re

KEYWORDS = set("""abstract assert boolean break byte case catch char class const continue default do double else enum extends
final finally float for goto if implements import instanceof int interface long native new package private protected public
return short static strictfp super switch synchronized this throw throws transient try void volatile while true false null
var record yield""".split())
TAG = re.compile(r"<(/?)([A-Za-z_][\w-]*):([A-Za-z_][\w.-]*)")
ATTR = re.compile(r"""([\w:.-]+)\s*=\s*(?:"((?:[^"<]|<%.*?%>|<(?!%))*)"|'((?:[^'<]|<%.*?%>|<(?!%))*)')""", re.S)
EXPRESSION = re.compile(r"<%=(.*?)%>", re.S)
ESCAPED_QUOTE = re.compile(r"""\\(["'])""")  # a quote inside a quoted attribute value
IDENT = re.compile(r"[A-Za-z_$][\w$]*")
TYPE = re.compile(r"[A-Za-z_$][\w$.]*(?:\s*<[\w$.,<>?\s\[\]]*>)?(?:\s*\[\s*\])*")
DEPTH = 8  # static includes inside static includes
AUTO_IMPORTS = ("javax.servlet.*", "javax.servlet.http.*", "javax.servlet.jsp.*")
LIFECYCLE = ("doStartTag", "doInitBody", "doAfterBody", "doEndTag", "doTag")  # what a container calls on a tag handler


def java_name(part: str) -> str:
    name = re.sub(r"[^\w$]", "_", part) or "_"
    if name[0].isdigit() or name in KEYWORDS:
        name = "_" + name
    return name


def class_of(rel: str) -> tuple[str, str]:
    """(package folder, class name) of a page's class: ``cm_jsp/<folders>`` and the page's file name without extension."""
    folder, _, file = rel.rpartition("/")
    package = "/".join(["cm_jsp"] + [java_name(p) for p in folder.split("/") if p])
    return package, java_name(file.rsplit(".", 1)[0])


def tokens(text: str):
    """(kind, text, offset) of a page: text, comment, directive, declaration, expression, scriptlet, tag."""
    i, n = 0, len(text)
    while i < n:
        j = text.find("<", i)
        if j < 0:
            yield "text", text[i:], i
            return
        if j > i:
            yield "text", text[i:j], i
        if text.startswith("<%--", j):
            k = text.find("--%>", j + 4)
            end = n if k < 0 else k + 4
            yield "comment", text[j:end], j
        elif text.startswith("<%", j):
            k = text.find("%>", j + 2)
            end = n if k < 0 else k + 2
            kind = {"@": "directive", "!": "declaration", "=": "expression"}.get(text[j + 2:j + 3], "scriptlet")
            yield kind, text[j:end], j
        elif m := TAG.match(text, j):
            end = _tag_end(text, m.end())
            yield "tag", text[j:end], j
        else:
            end = j + 1
            yield "text", "<", j
        i = end


def _tag_end(text: str, i: int) -> int:
    """Where a tag ends: after its ``>``, skipping quoted values and the expressions in them."""
    n, quote = len(text), None
    while i < n:
        if text.startswith("<%", i):
            k = text.find("%>", i + 2)
            i = n if k < 0 else k + 2
            continue
        c = text[i]
        if quote:
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == ">":
            return i + 1
        i += 1
    return n


def attributes(raw: str) -> dict[str, str]:
    return {m.group(1): m.group(2) if m.group(2) is not None else (m.group(3) or "") for m in ATTR.finditer(raw)}


def _element(text: str, name: str) -> str:
    m = re.search(rf"<{name}>\s*(.*?)\s*</{name}>", text, re.S)
    return m.group(1) if m else ""


class Taglibs:
    """The tag libraries the component defines: for each tag of a TLD, the class that handles it and the scripting
    variables it declares. A page names a library by the TLD's path, by a uri a web.xml maps to that path, or by the
    uri the TLD declares. Libraries in jars are not the program's: their tags call no code of the program."""

    def __init__(self, files: dict[str, str]):
        """``files``: the component's .tld and web.xml files, by their path."""
        self.by_path: dict[str, dict] = {}
        self.by_uri: dict[str, dict] = {}
        self.locations: dict[str, str] = {}  # a uri a web.xml maps -> the path of the TLD
        for rel, text in sorted(files.items()):
            text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
            if rel.lower().endswith(".tld"):
                tags = {}
                for block in re.findall(r"<tag>(.*?)</tag>", text, re.S):
                    head = re.sub(r"<(attribute|variable)>.*?</\1>", "", block, flags=re.S)
                    name, cls = _element(head, "name"), _element(head, "tag-class") or _element(head, "tagclass")
                    if name and TYPE.fullmatch(cls):
                        tags[name] = {"class": cls, "variables": [
                            (_element(v, "name-given"), _element(v, "name-from-attribute"),
                             _element(v, "variable-class") or "java.lang.String", _element(v, "scope") or "NESTED")
                            for v in re.findall(r"<variable>(.*?)</variable>", block, re.S)]}
                self.by_path[rel] = tags
                uri = _element(re.sub(r"<tag>.*?</tag>", "", text, flags=re.S), "uri")
                if uri:
                    self.by_uri.setdefault(uri, tags)
            elif rel.endswith("WEB-INF/web.xml"):
                web = rel[:-len("WEB-INF/web.xml")]
                for block in re.findall(r"<taglib>(.*?)</taglib>", text, re.S):
                    uri, location = _element(block, "taglib-uri"), _element(block, "taglib-location")
                    if uri and location:
                        self.locations[uri] = posixpath.normpath(posixpath.join(web, location.lstrip("/")))

    def find(self, uri: str, path: str | None) -> dict | None:
        """The tags of the library a taglib directive names: ``path`` is where its uri leads as a path, if anywhere."""
        uri = uri.strip()
        if uri in self.locations:
            return self.by_path.get(self.locations[uri])
        return self.by_path.get(path) if path in self.by_path else self.by_uri.get(uri)


class Translation:
    """One page as a Java class: ``text``, ``origin`` (the (file, line) of each line), ``package`` and ``name``."""

    def __init__(self, rel: str, read, web_root: str | None, taken: set[str] | None = None, taglibs: Taglibs | None = None):
        """``read(rel)`` gives the text of a file of the component (None when there is none); ``web_root`` is the folder
        a path starting with ``/`` is resolved from; ``taken`` holds the class names already given, so that two pages
        whose names make the same class (``a-b/x.jsp`` and ``a_b/x.jsp``) get two."""
        self.rel, self.read, self.web_root, self.taglibs = rel, read, web_root, taglibs
        self.imports: list[str] = list(AUTO_IMPORTS)
        self.prefixes: set[str] = set()
        self.libraries: dict[str, dict] = {}  # prefix -> the tags of a library the component defines
        self.handlers = 0
        self.error_page = False
        self.missing: list[str] = []
        self.package, self.name = class_of(rel)
        if taken is not None:
            base, n = self.package, 1
            while f"{self.package}/{self.name}" in taken:
                n += 1
                self.package = f"{base}_{n}"
            taken.add(f"{self.package}/{self.name}")
        parts = list(self._expand(rel, read(rel) or "", 0, ()))
        self._emit(parts)

    # ------------------------------------------------------------ the page and its static includes, as one stream
    def _expand(self, rel: str, text: str, depth: int, seen: tuple):
        line, last = 1, 0
        for kind, raw, at in tokens(text):
            line += text.count("\n", last, at)
            last = at
            what = ""
            if kind == "directive":
                name = re.match(r"<%@\s*([\w.-]+)", raw)
                what = name.group(1) if name else ""
            elif kind == "tag" and (name := re.match(r"<jsp:directive\.(\w+)", raw)):  # the XML form of a directive
                what = name.group(1)
            if what:
                attrs = attributes(raw)
                if what == "include" and attrs.get("file"):
                    target = self._resolve(rel, attrs["file"])
                    body = self.read(target) if target and target not in seen and depth < DEPTH else None
                    if body is None:
                        self.missing.append(f"{rel}:{line} {attrs['file']}")
                    else:
                        yield "text", "", rel, line  # the include starts on this line of the page
                        yield from self._expand(target, body, depth + 1, (*seen, rel))
                elif what == "page":
                    self.imports += [x for x in re.split(r"[\s,;]+", attrs.get("import", "")) if x]
                    self.error_page = self.error_page or attrs.get("isErrorPage", "").strip().lower() == "true"
                elif what == "taglib" and attrs.get("prefix"):
                    self.prefixes.add(attrs["prefix"])
                    tags = self.taglibs.find(attrs["uri"], self._resolve(rel, attrs["uri"])) if self.taglibs and attrs.get("uri") else None
                    if tags:
                        self.libraries[attrs["prefix"]] = tags
            yield kind, raw, rel, line

    def _resolve(self, rel: str, ref: str) -> str | None:
        ref = ref.strip().split("?")[0]
        if ref.startswith("/"):
            return posixpath.normpath(posixpath.join(self.web_root, ref.lstrip("/"))) if self.web_root is not None else None
        return posixpath.normpath(posixpath.join(posixpath.dirname(rel), ref))

    # ------------------------------------------------------------ the class
    def _emit(self, parts: list[tuple[str, str, str, int]]) -> None:
        out: list[str] = []
        origin: list[tuple[str, int]] = [(self.rel, 1)]

        def put(code: str, rel: str, line: int) -> None:
            out.append(code)
            origin.extend((rel, line + k) for k in range(1, code.count("\n") + 1))

        imports = "".join(f"import {x}; " for x in dict.fromkeys(self.imports) if re.fullmatch(r"[\w$.]+(?:\.\*)?", x))
        package = self.package.replace("/", ".")
        put(f"package {package}; {imports}public class {self.name} {{ public void _jspService(final javax.servlet.http.HttpServletRequest"
            " request, final javax.servlet.http.HttpServletResponse response) throws java.lang.Throwable { final javax.servlet.jsp.PageContext"
            " pageContext = null; javax.servlet.http.HttpSession session = null; final javax.servlet.ServletContext application = null;"
            " final javax.servlet.ServletConfig config = null; javax.servlet.jsp.JspWriter out = null; final java.lang.Object page = this; "
            + ("java.lang.Throwable exception = null; " if self.error_page else ""), self.rel, 1)
        members: list[tuple[str, str, int]] = []
        blocks: list[tuple[str, set[str]]] = [("", set())]  # open custom tags, with the variables each declared

        def declare(name: str | None, kind: str, rel: str, line: int) -> None:
            if name and IDENT.fullmatch(name) and name not in KEYWORDS and not any(name in names for _, names in blocks):
                kind = kind if kind and TYPE.fullmatch(kind.strip()) else "java.lang.Object"
                put(f" {kind.strip()} {name} = null;", rel, line)
                blocks[-1][1].add(name)

        for kind, raw, rel, line in parts:
            if kind == "scriptlet":
                code = raw[2:-2] if raw.endswith("%>") else raw[2:]
                put(code, rel, line)
                # on a line of its own: a scriptlet may end in a // comment, or without a semicolon (an empty statement is harmless)
                put("\n;", rel, line + code.count("\n") - 1)
            elif kind == "expression":
                expr = raw[3:-2] if raw.endswith("%>") else raw[3:]
                put(f" out.print({expr});" if expr.strip() else "\n" * expr.count("\n"), rel, line)
            elif kind == "declaration":
                members.append((raw[3:-2] if raw.endswith("%>") else raw[3:], rel, line))
                put("\n" * raw.count("\n"), rel, line)
            elif kind == "tag":
                self._tag(raw, rel, line, put, declare, blocks)
            else:
                put("\n" * raw.count("\n"), rel, line)
        while len(blocks) > 1:
            blocks.pop()
            put(" }", self.rel, 1)
        put(" }", self.rel, 1)
        for code, rel, line in members:
            put("\n", rel, line - 1)
            put(code, rel, line)
        put("\n}\n", self.rel, 1)
        self.text, self.origin = "".join(out), origin

    def _tag(self, raw: str, rel: str, line: int, put, declare, blocks) -> None:
        m = TAG.match(raw)
        closing, prefix, name = m.group(1) == "/", m.group(2), m.group(3)
        for expr in EXPRESSION.findall(raw):  # attribute values are evaluated before the tag runs its body
            if expr.strip():
                put(f" out.print({ESCAPED_QUOTE.sub(r'\1', expr)});", rel, line)
        lines = raw.count("\n")
        if prefix == "jsp":
            if name == "useBean" and not closing:
                attrs = attributes(raw)
                kind = attrs.get("type") or attrs.get("class") or attrs.get("beanName")
                cls = attrs.get("class")
                if attrs.get("id") and kind and TYPE.fullmatch(kind.strip()):
                    if cls and TYPE.fullmatch(cls.strip()) and not any(attrs["id"] in names for _, names in blocks):
                        put(f" {kind.strip()} {attrs['id']} = new {cls.strip()}();", rel, line)
                        blocks[-1][1].add(attrs["id"])
                    else:
                        declare(attrs["id"], kind, rel, line)
            put("\n" * lines, rel, line)
            return
        if prefix not in self.prefixes:
            put("\n" * lines, rel, line)
            return
        tag = f"{prefix}:{name}"
        if closing:
            if any(t == tag for t, _ in blocks[1:]):
                while blocks[-1][0] != tag:
                    blocks.pop()
                    put(" }", rel, line)
                blocks.pop()
                put(" }", rel, line)
            put("\n" * lines, rel, line)
            return
        attrs = attributes(raw)
        handler = self.libraries.get(prefix, {}).get(name)
        nested: list[tuple[str, str]] = []
        if handler:  # the container runs the tag's handler here
            var, cls = f"_jspx_th{self.handlers}", handler["class"]
            self.handlers += 1
            put(f" {{ {cls} {var} = new {cls}();" + "".join(f" {var}.{m}();" for m in LIFECYCLE) + " }", rel, line)
            for given, from_attribute, kind, scope in handler["variables"]:
                variable = given or attrs.get(from_attribute, "")
                if scope.strip().upper() == "NESTED":
                    nested.append((variable, kind))
                else:  # AT_BEGIN, AT_END: visible after the tag too
                    declare(variable, kind, rel, line)
        named = [] if handler and handler["variables"] else [  # what no TLD says: the variable the tag names
            (attrs.get("id"), attrs.get("type")), (attrs.get("indexId"), "java.lang.Integer")]
        if raw.rstrip().endswith("/>"):  # no body: the variable is the page's from here on (bean:define)
            for variable, kind in named:
                declare(variable, kind, rel, line)
        else:
            put(" {", rel, line)
            blocks.append((tag, set()))
            for variable, kind in nested + named:
                declare(variable, kind, rel, line)
        put("\n" * lines, rel, line)
