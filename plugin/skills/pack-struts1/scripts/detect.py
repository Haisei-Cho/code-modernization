"""Struts 1 detector: read-only, standard library only. ``python detect.py <component root>`` prints JSON.

Only what the files prove is reported as an entry or an edge. Anything that needs a running system or a human
(wildcard mappings, custom request processors, unresolved forwards) goes to ``gaps``, with the file and line.

Besides the Struts configuration this reads the web.xml mounts (module prefixes, URL patterns, web roots), Tiles
definitions, the Spring beans behind DelegatingActionProxy / DelegatingRequestProcessor, and the includes in JSPs.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import sys
import urllib.parse
from pathlib import Path
from xml.etree import ElementTree as ET

SKIP = {".git", ".svn", ".hg", "node_modules", "__pycache__"}
DISPATCH = ("LookupDispatchAction", "MappingDispatchAction", "DispatchAction")
NOT_OPERATIONS = {"execute", "perform", "unspecified", "cancelled"}
UNSPECIFIED = re.compile(r"\b(?:public|protected)\s+(?:final\s+)?(?:[\w.]+\.)?ActionForward\s+unspecified\s*\(")
NOTES = {
    "二重送信対策（トークン）": r"\b(?:saveToken|resetToken|isTokenValid)\b",
    "独自の RequestProcessor / ActionServlet": r"\b(?:extends\s+(?:\w+\.)*(?:RequestProcessor|ActionServlet))\b",
    "セッションの利用": r"\b(?:getSession|HttpSession)\b",
    "JNDI / JDBC の直接利用": r"\b(?:InitialContext|DataSource|DriverManager)\b",
}
# files a JSP pulls in: static and dynamic includes, JSTL imports, Tiles pages and templates
INCLUDES = re.compile(r"""<%@\s*include\s+file\s*=\s*["']([^"']+)["']"""
                      r"""|<jsp:directive\.include\s+file\s*=\s*["']([^"']+)["']"""
                      r"""|<jsp:include\s[^>]*?\bpage\s*=\s*["']([^"']+)["']"""
                      r"""|<(?:c:import|tiles:insert|tiles:insertTemplate)\s[^>]*?\b(?:url|page|template)\s*=\s*["']([^"']+)["']""", re.I)
# an include whose folder is written and only the name is worked out ("/order/" + tab + ".jsp"): the Java EE pack joins its pages
COMPUTED = re.compile(r"""<%=\s*"[\w\-./]*/[\w\-]*"\s*\+[^\n]{1,160}?\+\s*"[\w\-]*\.\w+""")
TILES_INSERT = re.compile(r"""<tiles:insert(?:Definition)?\s[^>]*?\bdefinition\s*=\s*["']([^"']+)["']""", re.I)


def walk(root: Path):
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP)
        for name in sorted(names):
            yield Path(current) / name


def text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp932", "euc-jp", "iso-8859-1"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def short(*parts) -> str:
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:10]


def line_of(raw: str, pattern: str) -> int:
    m = re.search(pattern, raw)
    return raw.count("\n", 0, m.start()) + 1 if m else 1


def described(raw: str, pattern: str, a) -> tuple[str, int] | None:
    """What the configuration says an action is: its ``<description>`` or ``<display-name>``, else the XML comment
    right above it (only blank space between), with its line."""
    for tag in ("description", "display-name"):
        text = " ".join((a.findtext(tag) or "").split())
        if text:
            m = re.search(pattern, raw)
            return text[:120], raw.count("\n", 0, m.start()) + 1 if m else 1
    m = re.search(pattern, raw)
    if not m:
        return None
    before = raw[:m.start()].rstrip()
    if not before.endswith("-->"):
        return None
    start = before.rfind("<!--")
    text = " ".join(before[start + 4:-3].split()).strip(" -=*")
    if start < 0 or not text or re.search(r"<\w|copyright|license", text, re.I) or len(text) > 120:
        return None  # an action commented out, or a license
    return text, raw.count("\n", 0, start) + 1


def parse(raw: str):
    if re.search(r"<!ENTITY\b", raw, re.I):
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    return root


def action_path(target: str, patterns: list[str]) -> str:
    """The action path a forward to a URL names: ``/order/edit.do`` -> ``/order/edit`` under ``*.do``."""
    for pat in patterns or ["*.do"]:
        if pat.startswith("*.") and target.endswith(pat[1:]):
            return target[:len(target) - len(pat) + 1]
        if pat.endswith("/*") and target.startswith(pat[:-2] + "/"):
            return target[len(pat) - 2:]
    return target


def forwards(node) -> dict:
    return {f.get("name"): {k: f.get(k) for k in ("path", "redirect", "module") if f.get(k)}
            for f in node.findall("forward") if f.get("name")}


def method_forwards(src: str, line: int) -> set[str]:
    """Forward names that the method starting at ``line`` can return (empty when the body cannot be read reliably)."""
    tail = "\n".join(src.splitlines()[line - 1:])
    start = tail.find("{")
    if start < 0:
        return set()
    depth, body = 1, tail[start + 1:]
    for token in re.finditer(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{}]""", body, re.S):
        if token[0] in "{}":
            depth += 1 if token[0] == "{" else -1
            if depth == 0:
                body = body[:token.start()]
                break
    else:
        return set()
    return set(re.findall(r"findForward\s*\(\s*\"([^\"]+)\"", body))


def main(root: Path) -> dict:
    files = list(walk(root))
    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731
    java: dict[str, Path] = {}
    java_src: dict[Path, str] = {}
    known = {rel(p) for p in files}
    by_name: dict[str, list[str]] = {}
    for p in files:
        by_name.setdefault(p.name, []).append(rel(p))
    configs, validations, tiles, webs, beans = {}, {}, {}, [], {}
    gaps: list[str] = []
    for p in files:
        ext = p.suffix.lower()
        if ext == ".java":
            src = text(p)
            pkg = re.search(r"\bpackage\s+([\w.]+)\s*;", src)
            java[(pkg.group(1) + "." if pkg else "") + p.stem] = p
            java_src[p] = src
        elif ext == ".xml":
            raw = text(p)
            if not re.search(r"<(?:web-app|struts-config|form-validation|tiles-definitions|beans)\b", raw):
                continue
            tree = parse(raw)
            if tree is None:
                gaps.append(f"{rel(p)}: XML を解析できません（実体定義を含むか、形式が不正です）。手作業で確認してください。")
            elif tree.tag == "web-app":
                webs.append((rel(p), tree))
            elif tree.tag == "beans":  # Spring: the Action behind DelegatingActionProxy / DelegatingRequestProcessor
                for b in tree.iter("bean"):
                    for n in [x for x in re.split(r"[,;\s]+", b.get("name") or "") if x] + ([b.get("id")] if b.get("id") else []):
                        beans.setdefault(n, []).append((rel(p), b.get("class"), b.get("parent")))
            elif tree.tag == "struts-config":
                configs[rel(p)] = (tree, raw)
            elif tree.tag == "form-validation":
                for form in tree.iter("form"):
                    validations[form.get("name")] = (rel(p), line_of(raw, r"<form\s[^>]*name\s*=\s*[\"']" + re.escape(form.get("name") or "") + r"[\"']"),
                                                     [f.get("property") for f in form.findall("field")])
            elif tree.tag == "tiles-definitions":
                for d in tree.iter("definition"):
                    tiles[d.get("name")] = (rel(p), d.get("path") or d.get("page") or d.get("template"),
                                            [i.get("value") for i in d.findall("put") if i.get("value")], d.get("extends"))

    # web.xml: which config files and URL patterns belong to which ActionServlet module
    mounts: dict[str, tuple[str, list[str]]] = {}
    roots = sorted({name.rsplit("WEB-INF/", 1)[0] for name, _ in webs}, key=len, reverse=True)  # web roots, deepest first
    for name, tree in webs:
        base = name.rsplit("WEB-INF/", 1)[0]
        for servlet in tree.findall("servlet"):
            cls = (servlet.findtext("servlet-class") or "").strip()
            if not cls.endswith("ActionServlet"):
                if "struts" in cls.lower() or "action" in cls.lower():
                    gaps.append(f"{name}: servlet-class {cls} は標準の ActionServlet ではありません。独自の処理がないか確認してください。")
                continue
            sname = (servlet.findtext("servlet-name") or "").strip()
            patterns = [(u.text or "").strip() for m in tree.findall("servlet-mapping")
                        if (m.findtext("servlet-name") or "").strip() == sname for u in m.findall("url-pattern")]
            params = {"config": "/WEB-INF/struts-config.xml"}
            params.update({(i.findtext("param-name") or "").strip(): (i.findtext("param-value") or "").strip() for i in servlet.findall("init-param")})
            for key, value in params.items():
                if key == "config" or key.startswith("config/"):
                    for cfg in value.split(","):
                        mounts[base + cfg.strip().lstrip("/")] = (key[6:], patterns)

    def url(prefix, patterns, path):
        if not patterns:
            return prefix + path
        p = patterns[0]
        return prefix + path + p[1:] if p.startswith("*.") else (p[:-2] + prefix + path if p.endswith("/*") else prefix + path)

    def web_root(path: str) -> str:
        """The web application folder a file belongs to ("" when no web.xml says so)."""
        return next((r for r in roots if path.startswith(r)), path.rsplit("WEB-INF/", 1)[0] if "WEB-INF/" in path else "")

    def web_file(ref: str, base: str, prefix: str = "") -> tuple[str | None, int]:
        """The file a web path names: under the module's folder of the web root first (Struts prefixes a module's
        forwards with the module by default), then under the web root, then the only file anywhere whose path ends
        with it. Returns (file, candidates); a path decided at run time names nothing."""
        ref = ref.split("?")[0].strip()
        if not ref or any(m in ref for m in ("<%", "${", "#{", "://")):
            return None, 0
        clean = posixpath.normpath(ref.lstrip("/"))
        for cand in ([f"{base}{prefix.strip('/')}/{clean}"] if prefix else []) + [base + clean]:
            if cand in known:
                return cand, 1
        hits = [f for f in by_name.get(posixpath.basename(clean), []) if f == clean or f.endswith("/" + clean)]
        return (hits[0], 1) if len(hits) == 1 else (None, len(hits))

    def bean_class(name: str, depth: int = 0) -> tuple[str | None, str]:
        """The class of a Spring bean, following ``parent``. ("" when there is no such bean; "ambiguous" when the XML
        files give it different classes.)"""
        found = {cls or (bean_class(parent, depth + 1)[0] if parent and depth < 10 else None) for _, cls, parent in beans.get(name, [])}
        found.discard(None)
        return (found.pop(), "") if len(found) == 1 else (None, "ambiguous" if found else "")

    def source_class(name: str, src: str) -> Path | None:
        """The source of a class named in ``src`` (qualified, imported, same package or a wildcard import)."""
        if "." in name:
            return java.get(name)
        imported = re.search(r"^\s*import\s+([\w.]+\." + re.escape(name) + r")\s*;", src, re.M)
        if imported:
            return java.get(imported.group(1))
        pkg = re.search(r"\bpackage\s+([\w.]+)\s*;", src)
        for scope in ([pkg.group(1)] if pkg else [""]) + re.findall(r"^\s*import\s+([\w.]+)\.\*\s*;", src, re.M):
            if java.get(f"{scope}.{name}" if scope else name):
                return java[f"{scope}.{name}" if scope else name]
        return None

    def ancestry(handler: Path) -> tuple[list[Path], str]:
        """The Action's source and its superclasses' sources, nearest first, and the simple name of the library class
        they extend (``DispatchAction`` for ``OrderAction extends BaseDispatchAction extends DispatchAction``)."""
        chain: list[Path] = []
        current: Path | None = handler
        top = ""
        while current is not None and current not in chain and len(chain) < 20:
            chain.append(current)
            src = java_src[current]
            m = re.search(r"\bclass\s+" + re.escape(current.stem) + r"\s*(?:<[^{]*?>)?\s+extends\s+([\w.]+)", src)
            if not m:
                return chain, ""
            top = m.group(1)
            current = source_class(top, src)
        return chain, top.rsplit(".", 1)[-1]

    entries, edges, rules, pending, labels = [], [], [], [], []
    actions: dict[tuple[str, str], list[tuple[str, str]]] = {}  # (module prefix, action path) -> [(method, entry module)]
    dispatch_param: dict[tuple[str, str], str] = {}
    for cfg_path, (tree, raw) in sorted(configs.items()):
        prefix, patterns = mounts.get(cfg_path, ("", []))
        base = web_root(cfg_path)
        if cfg_path not in mounts:
            gaps.append(f"{cfg_path}: web.xml の ActionServlet から参照されていません。URL は推定値です。")
        forms = {f.get("name"): f for f in tree.findall("form-beans/form-bean")}
        globals_ = forwards(tree.find("global-forwards")) if tree.find("global-forwards") is not None else {}
        controller = tree.find("controller")
        delegating = (controller.get("processorClass") or "" if controller is not None else "").endswith(
            ("DelegatingRequestProcessor", "DelegatingTilesRequestProcessor"))
        for a in tree.findall("action-mappings/action"):
            path = a.get("path") or ""
            if not path:
                continue
            at = line_of(raw, r"<action\s[^>]*path\s*=\s*[\"']" + re.escape(path) + r"[\"']")
            note = described(raw, r"<action\s[^>]*path\s*=\s*[\"']" + re.escape(path) + r"[\"']", a)
            if "*" in path:
                gaps.append(f"{cfg_path}:{at} {path}: ワイルドカードのマッピングです。実際の URL は動いているシステムで確認してください。")
            kind = a.get("type") or ""
            handler = java.get(kind)
            if kind.endswith("DelegatingActionProxy") or delegating:  # the Action is the Spring bean named after the URL path
                cls, why = bean_class(prefix + path)
                if cls and java.get(cls):
                    handler = java[cls]
                elif cls:
                    gaps.append(f"{cfg_path}:{at} {path}: Spring の bean {prefix + path} のクラス {cls} のソースが見つかりません（外部ライブラリの可能性があります）。")
                elif why:
                    gaps.append(f"{cfg_path}:{at} {path}: Spring の bean {prefix + path} に、XML ごとに違うクラスが定義されています。どの設定が読み込まれるか（ContextLoaderPlugIn の contextConfigLocation）を確認してください。")
                elif kind.endswith("DelegatingActionProxy") or not handler:
                    gaps.append(f"{cfg_path}:{at} {path}: Action の実体は Spring の bean {prefix + path} ですが、その定義が見つかりません。ContextLoaderPlugIn の contextConfigLocation に書かれた XML を確認してください。")
            elif kind and not handler:
                gaps.append(f"{cfg_path}:{at} {path}: Action {kind} のソースが見つかりません（外部ライブラリの可能性があります）。")
            src = java_src.get(handler, "") if handler else ""
            chain, top = ancestry(handler) if handler else ([], "")
            variant = top if top in DISPATCH else ""
            # the framework calls execute(); when the Action or a base class of the program writes it, the entry runs it
            runs_execute = any(re.search(r"\bpublic\s+(?:final\s+)?(?:[\w.]+\.)?ActionForward\s+execute\s*\(", java_src[c]) for c in chain)
            inherited = {f for c in chain[1:] for f in re.findall(r"findForward\s*\(\s*\"([^\"]+)\"", java_src[c])}
            param = a.get("parameter")
            if param and src and not variant:
                gaps.append(f"{cfg_path}:{at} {path}: parameter={param} ですが、標準の DispatchAction ではありません。分岐の仕組みをソースで確認してください。")
            methods = [(m[1], src.count("\n", 0, m.start()) + 1, handler) for m in re.finditer(
                r"\bpublic\s+(?:final\s+)?(?:[\w.]+\.)?ActionForward\s+(\w+)\s*\(\s*(?:final\s+)?(?:[\w.]+\.)?ActionMapping\b", src)
                if m[1] not in NOT_OPERATIONS] if variant == "DispatchAction" or variant == "LookupDispatchAction" else []
            keys = re.findall(r"\.put\(\s*\"([^\"]+)\"\s*,\s*\"(\w+)\"\s*\)", src) if variant == "LookupDispatchAction" else []
            if variant == "MappingDispatchAction" and param:
                methods = [(param, 0, handler)]
            if variant in ("DispatchAction", "LookupDispatchAction"):  # run when the request names no operation
                for c in chain:
                    m = UNSPECIFIED.search(java_src[c])
                    if m:
                        methods.append(("unspecified", java_src[c].count("\n", 0, m.start()) + 1, c))
                        break
            if variant and not methods:
                gaps.append(f"{cfg_path}:{at} {path}: {variant} の操作メソッドを特定できません。")
            form = forms.get(a.get("name"))
            if a.get("name") and form is None:
                gaps.append(f"{cfg_path}:{at} {path}: フォーム {a.get('name')} が form-beans に定義されていません。")
            local = forwards(a)
            used = set(re.findall(r"findForward\s*\(\s*\"([^\"]+)\"", src)) | inherited
            label = url(prefix, patterns, path)
            for method, mline, owner in methods or [("", 0, handler)]:
                names = (method_forwards(java_src[owner], mline) | inherited) if mline else set()
                allowed = (lambda k: k in names) if names else (lambda k: True)  # noqa: E731
                fwd = {**{k: v for k, v in globals_.items() if k in used and allowed(k)}, **{k: v for k, v in local.items() if allowed(k)}}
                dests = [(v.get("path", ""), v.get("module")) for v in fwd.values()] + [(a.get(k) or "", None) for k in ("input", "forward", "include")]
                module = f"{cfg_path}#{path}" + (f".{method}" if method else "")
                actions.setdefault((prefix, path), []).append((method, module))
                if param and variant == "DispatchAction":
                    dispatch_param[(prefix, path)] = param
                if method == "unspecified":
                    shown = label if variant == "DispatchAction" else f"{label} #unspecified"  # no parameter: the plain URL
                else:
                    shown = label + (f"?{param}={method}" if method and variant == "DispatchAction" else (f" #{method}" if method else ""))
                details = {k: a.get(k) for k in ("name", "scope", "validate", "input", "parameter", "roles", "type") if a.get(k)}
                details.update({"scope": a.get("scope", "session"), "validate": a.get("validate", "true"), "dispatch": variant or None,
                                "forwards": fwd, "urls": [url(prefix, patterns, path)], "buttonKeys": [k for k, m in keys if m == method]})
                entries.append({"id": "S-" + short(cfg_path, path, method), "name": shown, "module": module, "path": cfg_path,
                                "line": at, "group": label, "scope": base.rstrip("/"), "details": details})
                if note:
                    labels.append({"module": module, "text": note[0], "kind": "comment", "path": cfg_path, "line": note[1]})
                for role in filter(None, (r.strip() for r in (a.get("roles") or "").split(","))):  # who may run it: a sign of its 業務
                    labels.append({"module": module, "text": role[:60], "kind": "guard", "path": cfg_path, "line": at})
                if handler:
                    edges.append({"from": module, "to": rel(owner) + (f"#{method}" if method else "#execute" if runs_execute else ""), "kind": "dispatch"})
                    if method and runs_execute:
                        edges.append({"from": module, "to": rel(handler) + "#execute", "kind": "dispatch"})
                if form is not None and java.get(form.get("type") or ""):
                    edges.append({"from": module, "to": rel(java[form.get("type")]), "kind": "call"})
                checks = validations.get(a.get("name")) or validations.get(path)
                if checks and a.get("validate", "true") == "true":
                    vfile, vline, props = checks
                    target = f"{vfile}#{a.get('name') or path}"
                    edges.append({"from": module, "to": target, "kind": "call"})
                    rules.append({"id": "V-" + short(target), "module": target, "path": vfile, "line": vline,
                                  "text": "入力検証: " + ", ".join(p for p in props if p)})
                for d, to_module in dests:
                    target, _, query = d.partition("?")
                    if target in tiles:
                        edges.append({"from": module, "to": f"{tiles[target][0]}#{target}", "kind": "render"})
                    elif target.endswith((".jsp", ".jspf")):
                        hit, count = web_file(target, base, prefix)
                        if hit:
                            edges.append({"from": module, "to": hit, "kind": "render"})
                        else:
                            gaps.append(f"{cfg_path}:{at} {path}: 遷移先 {target} を一意に特定できません（候補 {count} 件）。")
                    elif target.endswith(".do") or (target and "/" in target and not target.endswith((".jsp", ".html"))):
                        pending.append((module, cfg_path, prefix, patterns, at, path, target, query, to_module))

    for name, (tfile, tpath, parts, parent) in tiles.items():  # a Tiles definition renders its layout and its parts
        for part in [parent, tpath, *parts]:
            if part in tiles:  # another definition: the parent it extends, or a definition put in as a part
                edges.append({"from": f"{tfile}#{name}", "to": f"{tiles[part][0]}#{part}", "kind": "render"})
            elif part and part.endswith((".jsp", ".jspf")):
                hit, _ = web_file(part, web_root(tfile))
                if hit:
                    edges.append({"from": f"{tfile}#{name}", "to": hit, "kind": "render"})

    prefixes = sorted({p for p, _ in actions if p}, key=len, reverse=True)
    for module, cfg_path, prefix, patterns, at, path, target, query, to_module in pending:
        ap = action_path(target, patterns)
        keys = [(to_module if to_module is not None else prefix, ap)]                   # module-relative (the default)
        keys += [(p, ap[len(p):]) for p in prefixes if ap.startswith(p + "/")] + [("", ap)]  # context-relative
        key = next((k for k in keys if k in actions), None)
        if key is None:
            gaps.append(f"{cfg_path}:{at} {path}: 遷移先 {target} に対応する action が見つかりません（別の servlet、外部、または実行時に決まる遷移の可能性があります）。")
            continue
        param = dispatch_param.get(key)
        wanted = urllib.parse.parse_qs(query).get(param, [""])[0] if param else ""
        # a URL without the parameter runs unspecified(), when the program has one
        chosen = [m for meth, m in actions[key] if meth == (wanted or ("unspecified" if param else None))] or [m for _, m in actions[key]]
        edges += [{"from": module, "to": m, "kind": "forward"} for m in chosen if m != module]

    for p in files:  # JSP includes: the page is built from these files as well
        if p.suffix.lower() not in (".jsp", ".jspf", ".jspx", ".inc", ".tag"):
            continue
        page, src, dynamic = rel(p), text(p), 0
        for m in INCLUDES.finditer(src):
            ref = next(g for g in m.groups() if g is not None)
            if any(x in ref for x in ("<%", "${", "#{")):
                dynamic += 0 if COMPUTED.match(src, src.find("<%", m.start())) else 1
                continue
            if ref.startswith("/"):
                hit, _ = web_file(ref, web_root(page))
            else:
                near = posixpath.normpath(posixpath.join(posixpath.dirname(page), ref.split("?")[0]))
                hit = near if near in known else web_file(ref, web_root(page))[0]
            if hit and hit != page:
                edges.append({"from": page, "to": hit, "kind": "include"})
            elif not hit and "://" not in ref:
                gaps.append(f"注意: {page}:{src.count(chr(10), 0, m.start()) + 1} include 先 {ref} が見つかりません。")
        for m in TILES_INSERT.finditer(src):
            if m.group(1) in tiles:
                edges.append({"from": page, "to": f"{tiles[m.group(1)][0]}#{m.group(1)}", "kind": "include"})
        if dynamic:
            gaps.append(f"注意: {page}: 読み込む JSP が実行時に決まる include が {dynamic} 件あります。どの画面が表示されるかは、動いているシステムで確認してください。")

    for p, src in java_src.items():
        for note, pattern in NOTES.items():
            m = re.search(pattern, src)
            if m:
                gaps.append(f"注意: {rel(p)}:{src.count(chr(10), 0, m.start()) + 1} {note}。該当する画面では、再送信・失効・ブラウザの「戻る」操作をシナリオで確認してください。")
    if not configs:
        gaps.append("struts-config.xml が見つかりません。Struts 1 のプロジェクトかどうか確認してください。")
    seen = set()
    unique = [e for e in edges if not ((k := (e["from"], e["to"], e["kind"])) in seen or seen.add(k))]
    return {"entries": entries, "edges": unique, "rules": list({r["id"]: r for r in rules}.values()), "labels": labels, "gaps": sorted(set(gaps))}


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        sys.stderr.write("usage: detect.py <component root>\n")
        raise SystemExit(2)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(main(Path(sys.argv[1]).resolve()), ensure_ascii=False))
