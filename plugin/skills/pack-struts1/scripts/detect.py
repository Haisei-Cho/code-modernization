"""Struts 1 detector: read-only, standard library only. ``python detect.py <component root>`` prints JSON.

Only what the files prove is reported as an entry or an edge. Anything that needs a running system or a human
(wildcard mappings, custom request processors, unresolved forwards) goes to ``gaps``, with the file and line.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

SKIP = {".git", ".svn", ".hg", "node_modules", "__pycache__"}
DISPATCH = ("LookupDispatchAction", "MappingDispatchAction", "DispatchAction")
NOT_OPERATIONS = {"execute", "perform", "unspecified", "cancelled"}
NOTES = {
    "二重送信対策（トークン）": r"\b(?:saveToken|resetToken|isTokenValid)\b",
    "独自の RequestProcessor / ActionServlet": r"\b(?:extends\s+(?:\w+\.)*(?:RequestProcessor|ActionServlet))\b",
    "セッションの利用": r"\b(?:getSession|HttpSession)\b",
    "JNDI / JDBC の直接利用": r"\b(?:InitialContext|DataSource|DriverManager)\b",
}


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
    jsps = [rel(p) for p in files if p.suffix.lower() in (".jsp", ".jspf")]
    configs, validations, tiles, webs = {}, {}, {}, []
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
            if not re.search(r"<(?:web-app|struts-config|form-validation|tiles-definitions)\b", raw):
                continue
            tree = parse(raw)
            if tree is None:
                gaps.append(f"{rel(p)}: XML を解析できません（実体定義を含むか、形式が不正です）。手作業で確認してください。")
            elif tree.tag == "web-app":
                webs.append((rel(p), tree))
            elif tree.tag == "struts-config":
                configs[rel(p)] = (tree, raw)
            elif tree.tag == "form-validation":
                for form in tree.iter("form"):
                    validations[form.get("name")] = (rel(p), line_of(raw, r"<form\s[^>]*name\s*=\s*[\"']" + re.escape(form.get("name") or "") + r"[\"']"),
                                                     [f.get("property") for f in form.findall("field")])
            elif tree.tag == "tiles-definitions":
                for d in tree.iter("definition"):
                    tiles[d.get("name")] = (rel(p), d.get("path") or d.get("page") or d.get("template"),
                                            [i.get("value") for i in d.findall("put") if i.get("value", "").endswith((".jsp", ".jspf"))])

    # web.xml: which config files and URL patterns belong to which ActionServlet module
    mounts: dict[str, tuple[str, list[str]]] = {}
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

    entries, edges, rules, pending = [], [], [], []
    for cfg_path, (tree, raw) in sorted(configs.items()):
        prefix, patterns = mounts.get(cfg_path, ("", []))
        if cfg_path not in mounts:
            gaps.append(f"{cfg_path}: web.xml の ActionServlet から参照されていません。URL は推定値です。")
        forms = {f.get("name"): f for f in tree.findall("form-beans/form-bean")}
        globals_ = forwards(tree.find("global-forwards")) if tree.find("global-forwards") is not None else {}
        for a in tree.findall("action-mappings/action"):
            path = a.get("path") or ""
            if not path:
                continue
            at = line_of(raw, r"<action\s[^>]*path\s*=\s*[\"']" + re.escape(path) + r"[\"']")
            if "*" in path:
                gaps.append(f"{cfg_path}:{at} {path}: ワイルドカードのマッピングです。実際の URL は動いているシステムで確認してください。")
            handler = java.get(a.get("type") or "")
            src = java_src.get(handler, "") if handler else ""
            if a.get("type") and not handler:
                gaps.append(f"{cfg_path}:{at} {path}: Action {a.get('type')} のソースが見つかりません（外部ライブラリの可能性があります）。")
            variant = next((v for v in DISPATCH if re.search(r"\bextends\s+(?:[\w.]+\.)?" + v + r"\b", src)), "")
            param = a.get("parameter")
            if param and src and not variant:
                gaps.append(f"{cfg_path}:{at} {path}: parameter={param} ですが、標準の DispatchAction ではありません。分岐の仕組みをソースで確認してください。")
            methods = [(m[1], src.count("\n", 0, m.start()) + 1) for m in re.finditer(
                r"\bpublic\s+(?:final\s+)?(?:[\w.]+\.)?ActionForward\s+(\w+)\s*\(\s*(?:final\s+)?(?:[\w.]+\.)?ActionMapping\b", src)
                if m[1] not in NOT_OPERATIONS] if variant == "DispatchAction" or variant == "LookupDispatchAction" else []
            keys = re.findall(r"\.put\(\s*\"([^\"]+)\"\s*,\s*\"(\w+)\"\s*\)", src) if variant == "LookupDispatchAction" else []
            if variant == "MappingDispatchAction" and param:
                methods = [(param, 0)]
            if variant and not methods:
                gaps.append(f"{cfg_path}:{at} {path}: {variant} の操作メソッドを特定できません。")
            form = forms.get(a.get("name"))
            if a.get("name") and form is None:
                gaps.append(f"{cfg_path}:{at} {path}: フォーム {a.get('name')} が form-beans に定義されていません。")
            local = forwards(a)
            used = set(re.findall(r"findForward\s*\(\s*\"([^\"]+)\"", src))
            label = url(prefix, patterns, path)
            for method, mline in methods or [("", 0)]:
                names = method_forwards(src, mline) if mline else set()
                allowed = (lambda k: k in names) if names else (lambda k: True)  # noqa: E731
                fwd = {**{k: v for k, v in globals_.items() if k in used and allowed(k)}, **{k: v for k, v in local.items() if allowed(k)}}
                dests = [v.get("path", "") for v in fwd.values()] + [a.get(k) or "" for k in ("input", "forward", "include")]
                module = f"{cfg_path}#{path}" + (f".{method}" if method else "")
                shown = label + (f"?{param}={method}" if method and variant == "DispatchAction" else (f" #{method}" if method else ""))
                details = {k: a.get(k) for k in ("name", "scope", "validate", "input", "parameter", "roles", "type") if a.get(k)}
                details.update({"scope": a.get("scope", "session"), "validate": a.get("validate", "true"), "dispatch": variant or None,
                                "forwards": fwd, "urls": [url(prefix, patterns, path)], "buttonKeys": [k for k, m in keys if m == method]})
                entries.append({"id": "S-" + short(cfg_path, path, method), "name": shown, "module": module, "path": cfg_path,
                                "line": at, "details": details})
                if handler:
                    edges.append({"from": module, "to": rel(handler) + (f"#{method}" if method else ""), "kind": "dispatch"})
                if form is not None and java.get(form.get("type") or ""):
                    edges.append({"from": module, "to": rel(java[form.get("type")]), "kind": "call"})
                checks = validations.get(a.get("name")) or validations.get(path)
                if checks and a.get("validate", "true") == "true":
                    vfile, vline, props = checks
                    target = f"{vfile}#{a.get('name') or path}"
                    edges.append({"from": module, "to": target, "kind": "call"})
                    rules.append({"id": "V-" + short(target), "module": target, "path": vfile, "line": vline,
                                  "text": "入力検証: " + ", ".join(p for p in props if p)})
                for d in dests:
                    d = d.split("?")[0]
                    if d in tiles:
                        tfile, tpath, parts = tiles[d]
                        edges.append({"from": module, "to": f"{tfile}#{d}", "kind": "render"})
                        for jsp in [tpath, *parts]:
                            hit = [j for j in jsps if jsp and j.endswith("/" + jsp.lstrip("/"))]
                            if len(hit) == 1:
                                edges.append({"from": f"{tfile}#{d}", "to": hit[0], "kind": "render"})
                    elif d.endswith((".jsp", ".jspf")):
                        hit = [j for j in jsps if j.endswith("/" + d.lstrip("/")) or j == d.lstrip("/")]
                        if len(hit) == 1:
                            edges.append({"from": module, "to": hit[0], "kind": "render"})
                        else:
                            gaps.append(f"{cfg_path}:{at} {path}: 遷移先 {d} を一意に特定できません（候補 {len(hit)} 件）。")
                    elif d.endswith(".do") or (d and "/" in d and not d.endswith((".jsp", ".html"))):
                        pending.append((module, cfg_path, at, path, d))

    by_path: dict[tuple, list[str]] = {}
    for e in entries:
        by_path.setdefault((e["path"], "/" + e["module"].split("#/", 1)[1].split(".")[0]), []).append(e["module"])
    for module, cfg_path, at, path, d in pending:
        target = "/" + d.split("?")[0].rsplit("/", 1)[-1].split(".")[0]
        hits = by_path.get((cfg_path, target))
        if hits:
            edges += [{"from": module, "to": m, "kind": "forward"} for m in hits]
        else:
            gaps.append(f"{cfg_path}:{at} {path}: 遷移先 {d} に対応する action が同じ設定ファイルにありません（別の設定ファイル、別の servlet、外部のいずれかの可能性があります）。")

    for p, src in java_src.items():
        for note, pattern in NOTES.items():
            m = re.search(pattern, src)
            if m:
                gaps.append(f"注意: {rel(p)}:{src.count(chr(10), 0, m.start()) + 1} {note}。該当する画面では、再送信・失効・ブラウザの「戻る」操作をシナリオで確認してください。")
    if not configs:
        gaps.append("struts-config.xml が見つかりません。Struts 1 のプロジェクトかどうか確認してください。")
    seen = set()
    unique = [e for e in edges if not ((k := (e["from"], e["to"], e["kind"])) in seen or seen.add(k))]
    return {"entries": entries, "edges": unique, "rules": list({r["id"]: r for r in rules}.values()), "gaps": sorted(set(gaps))}


if __name__ == "__main__":
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        sys.stderr.write("usage: detect.py <component root>\n")
        raise SystemExit(2)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(main(Path(sys.argv[1]).resolve()), ensure_ascii=False))
