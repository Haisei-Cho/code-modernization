"""Packs: skills that carry one technology's knowledge. Found, checked and activated here; never named in the core."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from . import core
from .core import EDGE_KINDS, STATE, Problem, identifier, inside, read, require, walk

BUILTIN = Path(__file__).resolve().parents[2] / "skills"
LOCAL = ".github/skills"
PHASES = ("discover", "baseline", "migrate", "verify", "harden")
APPLIES = ("url", "location", "body")
KEYS = {"schema", "id", "version", "side", "title", "detect", "phases", "questions", "normalize", "requires", "tools", "canary"}
DETECT_SECONDS = 180  # a detector's time limit unless its pack sets tools.detectTimeout
EXPLAINED = ("unused", "indirect")  # code no entry reaches: not run in production / run, but called in a way the map cannot follow
CHECK_SECONDS = 60


def _manifest(folder: Path, builtin: bool) -> dict:
    path, guide = folder / "pack.json", folder / "SKILL.md"
    require(guide.is_file() and not core.linked(path) and not core.linked(guide), f"パックが不正です（SKILL.md がありません）: {folder.name}")
    data = read(path)
    require(isinstance(data, dict) and data.get("schema") == 1, f"{folder.name}: pack.json の schema は 1 にしてください。")
    require(set(data) <= KEYS, f"{folder.name}: 未定義のキーがあります: {sorted(set(data) - KEYS)}")
    require(folder.name == "pack-" + identifier(data.get("id")), f"{folder.name}: フォルダ名は pack-{data['id']} にしてください。")
    require(isinstance(data.get("version"), str) and re.fullmatch(r"\d+\.\d+\.\d+", data["version"]), f"{data['id']}: version の形式が不正です（例: 1.0.0）。")
    require(data.get("side") in ("legacy", "target", "combination") and data.get("title"), f"{data['id']}: side / title が不正です。")
    return {**data, "builtin": builtin, "folder": folder}


def catalog(home: Path) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for base, builtin in ((BUILTIN, True), (inside(home, LOCAL), False)):
        if not base.is_dir():
            continue
        for folder in sorted(base.glob("pack-*")):
            if (folder / "pack.json").is_file():
                pack = _manifest(folder, builtin)
                require(pack["id"] not in result, f"パック ID が重複しています: {pack['id']}")
                result[pack["id"]] = pack
    return result


def valid_rule(rule: object) -> bool:
    """A normalisation rule is data: a name, a regex, a replacement and where it applies (url, location, body, header:<name>)."""
    try:
        re.compile(rule["pattern"])  # type: ignore[index]
        return (isinstance(rule["name"], str) and isinstance(rule["replace"], str)  # type: ignore[index]
                and isinstance(rule["applies"], list) and bool(rule["applies"])  # type: ignore[index]
                and all(a in APPLIES or (isinstance(a, str) and a.startswith("header:")) for a in rule["applies"]))  # type: ignore[index]
    except (KeyError, TypeError, re.error):
        return False


def canary_problems(canary: object) -> list[str]:
    """``canary`` (new side): rules that change one line of the new code ({find: regex, replace}), and the files they
    apply to (``files`` / ``exclude`` globs relative to the component, ``skip``: a regex for lines left alone)."""
    if canary is None:
        return []
    if not isinstance(canary, dict) or not set(canary) <= {"rules", "files", "exclude", "skip"}:
        return ["canary は rules / files / exclude / skip のオブジェクトにしてください。"]
    problems = []
    for key in ("files", "exclude"):
        if not (isinstance(canary.get(key, []), list) and all(isinstance(g, str) and g for g in canary.get(key, []))):
            problems.append(f"canary.{key} は glob の配列にしてください。")
    patterns = [canary["skip"]] if "skip" in canary else []
    rules = canary.get("rules", [])
    if not isinstance(rules, list) or not all(isinstance(r, dict) and set(r) == {"find", "replace"} and all(isinstance(v, str) for v in r.values())
                                              for r in rules):
        return problems + ["canary.rules は {find, replace}（文字列）の配列にしてください。"]
    for pattern in patterns + [r["find"] for r in rules]:
        try:
            re.compile(pattern)
        except (re.error, TypeError):
            problems.append(f"canary に不正な正規表現があります: {pattern}")
    return problems


def check(home: Path) -> list[str]:
    """Every problem in every pack (a malformed pack is reported, not fatal)."""
    problems: list[str] = []
    found: dict[str, dict] = {}
    for base, builtin in ((BUILTIN, True), (inside(home, LOCAL), False)):
        for folder in sorted(base.glob("pack-*")) if base.is_dir() else []:
            try:
                pack = _manifest(folder, builtin)
            except Problem as exc:
                problems.append(str(exc))
                continue
            if pack["id"] in found:
                problems.append(f"パック ID が重複しています: {pack['id']}")
            found[pack["id"]] = pack
    for pack in found.values():
        name, folder = pack["id"], pack["folder"]
        for phase, rel in (pack.get("phases") or {}).items():
            if phase not in PHASES:
                problems.append(f"{name}: 未定義の段階があります: {phase}")
            elif not (folder / rel).is_file():
                problems.append(f"{name}: ガイドのファイルがありません: {rel}")
        detect = pack.get("detect", {})
        if not isinstance(detect, dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in detect.values()):
            problems.append(f"{name}: detect の形式が不正です。")
        for rule in pack.get("normalize", []):
            if not valid_rule(rule):
                problems.append(f"{name}: 不正な正規化ルールがあります: {rule.get('name', rule) if isinstance(rule, dict) else rule}")
        problems += [f"{name}: {p}" for p in canary_problems(pack.get("canary"))]
        for key, what in (("detect", "検出スクリプト"), ("check", "事前チェックのスクリプト")):
            tool = (pack.get("tools") or {}).get(key)
            if tool and not (folder / tool).is_file():
                problems.append(f"{name}: {what}がありません: {tool}")
        limit = (pack.get("tools") or {}).get("detectTimeout", DETECT_SECONDS)
        if type(limit) is not int or limit <= 0:
            problems.append(f"{name}: tools.detectTimeout は秒数（正の整数）で指定してください。")
        if pack["side"] == "combination" and not pack.get("requires"):
            problems.append(f"{name}: combination には requires が必要です。")
        for req in pack.get("requires", []):
            if req not in found:
                problems.append(f"{name}: requires に指定されたパックがありません: {req}")
    return problems


def _stack_match(pack: dict, stack: str) -> str | None:
    for name in pack.get("detect", {}).get("stack", []):
        parts = re.findall(r"[a-z]+|[0-9]+|[^\s\w/-]", name.lower())
        if parts and re.search(r"(?<![a-z0-9])" + r"[\s_/-]*".join(map(re.escape, parts)) + r"(?![a-z0-9])", stack.lower()):
            return f"技術名 {name}"
    return None


class Listing:
    """A component's files, read from disk only as far as someone has looked: a pattern that matches the first Java
    file does not wait for the other twenty thousand."""

    def __init__(self, root: Path) -> None:
        self.root, self.seen = root, []
        self.rest = walk(root) if root.is_dir() else iter(())

    def __iter__(self):
        i = 0
        while True:
            if i == len(self.seen):
                nxt = next(self.rest, None)
                if nxt is None:
                    return
                self.seen.append(nxt.relative_to(self.root).as_posix())
            yield self.seen[i]
            i += 1


def _file_match(pack: dict, files) -> str | None:
    for pattern in pack.get("detect", {}).get("files", []):
        hit = next((f for f in files if fnmatch.fnmatchcase("/" + f.casefold(), pattern.casefold())
                    or fnmatch.fnmatchcase(f.casefold(), pattern.casefold())), None)
        if hit:
            return f"ファイル {hit}"
    return None


def resolve(home: Path, cfg: dict) -> list[dict]:
    """Active packs, each with the component and the reason. Combination packs follow their ``requires``."""
    available = catalog(home)
    active: dict[str, dict] = {}
    for comp in cfg["components"]:
        files = Listing(inside(home, comp["path"]))
        for pack in available.values():
            if pack["side"] != comp["side"]:
                continue
            reason = _stack_match(pack, comp.get("stack", "")) or (_file_match(pack, files) if comp["side"] == "legacy" else None)
            if reason:
                active.setdefault(pack["id"], {**pack, "components": [], "reason": reason})["components"].append(comp["id"])
    for pack in available.values():
        if pack["side"] == "combination" and all(r in active for r in pack.get("requires", [])):
            active.setdefault(pack["id"], {**pack, "components": [], "reason": "requires のパックがすべて有効です"})
    return sorted(active.values(), key=lambda p: p["id"])


def can_run(cfg: dict, pack: dict) -> bool:
    return pack["builtin"] or pack["id"] in cfg.get("trustedPacks", [])


def run_check(cfg: dict, pack: dict) -> list[dict]:
    """A pack's preflight (``tools.check``): what the tools it uses on this machine allow, as ``cm doctor`` rows.

    The script prints a JSON list of {"level": "ok" | "warn", "id", "text"}. It never fails the preflight: what a pack
    cannot use on this machine becomes gaps when its detector runs."""
    tool = (pack.get("tools") or {}).get("check")
    if not tool or not can_run(cfg, pack):
        return []
    try:
        proc = subprocess.run([sys.executable, "-I", "-X", "utf8", str(pack["folder"] / tool)], capture_output=True, text=True,
                              encoding="utf-8", timeout=CHECK_SECONDS, stdin=subprocess.DEVNULL)
        data = json.loads(proc.stdout) if proc.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        data = None
    if not isinstance(data, list):
        return [{"level": "warn", "id": f"pack-{pack['id']}", "text": f"{pack['id']}: パックの事前チェックを実行できませんでした。"}]
    return [{"level": "ok" if row.get("level") == "ok" else "warn", "id": f"pack-{pack['id']}-{row.get('id') or n}",
             "text": f"{pack['id']}: {row['text'].strip()}"}
            for n, row in enumerate(data) if isinstance(row, dict) and isinstance(row.get("text"), str) and row["text"].strip()]


def run_detect(home: Path, cfg: dict, pack: dict, comp: dict) -> dict:
    """Run a pack's detector on one component and return its validated, Home-relative result.

    The detector reads the component and, from the environment, ``CM_ARTIFACTS`` (a JSON list of the component's
    build artifacts, absolute paths) and ``CM_CACHE`` (the one folder it may write to, kept between runs)."""
    tools = pack.get("tools") or {}
    tool = tools.get("detect")
    require(tool and can_run(cfg, pack), f"{pack['id']}: 検出スクリプトを実行できません（同梱のパックではなく、trustedPacks にも登録されていません）。")
    root = inside(home, comp["path"])
    env = {**os.environ, "CM_CACHE": str(inside(home, STATE / "cache" / f"{pack['id']}-{comp['id']}")),
           "CM_ARTIFACTS": json.dumps([str(inside(home, a)) for a in comp.get("artifacts", [])])}
    try:
        proc = subprocess.run([sys.executable, "-I", "-X", "utf8", str(pack["folder"] / tool), str(root)], env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=tools.get("detectTimeout", DETECT_SECONDS),
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem(f"{pack['id']}: 検出に失敗しました（{exc}）") from exc
    require(proc.returncode == 0, f"{pack['id']}: 検出が異常終了しました: {proc.stderr.strip()[:300]}")
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise Problem(f"{pack['id']}: 検出スクリプトの出力が JSON ではありません。") from exc
    return normalise(home, comp, data, source=f"pack:{pack['id']}", agent=False)


def resolve_ref(home: Path, prefix: str, ref: str, memo: dict | None = None) -> tuple[str | None, str]:
    """A node id made Home-relative and checked against the files: ``path`` or ``path#symbol``, where the path is a real
    file of the component, or a data resource (``db:`` ...). Slips with one possible meaning are corrected, not refused:
    backslashes, a leading ``./`` or ``/``, the component folder written twice, and a path without its extension when
    exactly one file of that name is in the folder. Returns (id, "") or (None, the reason)."""
    ref = ref.strip()
    if core.is_resource(ref):
        return (ref, "") if ref.partition(":")[2].strip() else (None, "データリソースの名前がありません")
    path, _, symbol = ref.partition("#")
    symbol = symbol.strip()
    memo = {} if memo is None else memo
    if path not in memo:
        memo[path] = _resolve_path(home, prefix, path)
    found, why = memo[path]
    return (found + (f"#{symbol}" if symbol else ""), "") if found else (None, why)


def _resolve_path(home: Path, prefix: str, path: str) -> tuple[str | None, str]:
    path = path.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    path = path.strip("/")
    if not path:
        return None, "パスがありません"
    tails = [path] + ([path[len(prefix) + 1:]] if prefix and path.startswith(prefix + "/") else [])
    files = []
    for tail in tails:
        rel = f"{prefix}/{tail}" if prefix else tail
        try:
            file = inside(home, rel)
        except Problem:
            return None, "作業フォルダの外か、リンクを指しています"
        if file.is_file():
            return rel, ""
        files.append((rel, file))
    for rel, file in files:  # written without the extension
        hits = sorted(p.name for p in file.parent.iterdir() if p.stem == file.name and p.is_file() and not core.linked(p)) if file.parent.is_dir() else []
        if len(hits) == 1:
            return rel[:len(rel) - len(file.name)] + hits[0], ""
        if hits:
            return None, f"拡張子を省いた名前に当たるファイルが複数あります（{', '.join(hits[:3])}）"
    return None, "ファイルがありません"


def _edge_problem(src: str | None, dst: str | None, kind: str, why_src: str, why_dst: str) -> str:
    if src is None:
        return f"from: {why_src}"
    if dst is None:
        return f"to: {why_dst}"
    if core.is_resource(src):
        return "from にデータリソースは使えません"
    if kind in core.DATA_KINDS and not core.is_resource(dst):
        return f"{kind} の先はデータリソース（{' '.join(core.RESOURCE_PREFIXES)}）にしてください"
    if kind not in core.DATA_KINDS and core.is_resource(dst):
        return f"{kind} の先にデータリソースは使えません（read か write にしてください）"
    return ""


def names_of(ref: str) -> list[str]:
    """The names a caller's text uses for ``ref``: a data resource's name; a symbol's own name (``Line.total`` is
    called as ``total``); for a whole file, its name or stem. A symbol is not stood in for by its file's name: a real
    class with a made-up method is the report to catch."""
    if core.is_resource(ref):
        name = ref.partition(":")[2].strip()
        return list(dict.fromkeys(n for n in (name, re.split(r"[./\\]", name)[-1]) if n))
    path, _, symbol = ref.partition("#")
    if symbol:
        return list(dict.fromkeys(n for n in (symbol, symbol.rsplit(".", 1)[-1]) if n))
    file = path.rsplit("/", 1)[-1]
    return list(dict.fromkeys(n for n in (file, file.rsplit(".", 1)[0]) if n))


def text_of(file: Path) -> str:
    raw = file.read_bytes()
    for codec in ("utf-8-sig", "cp932", "euc_jp"):
        try:
            return raw.decode(codec)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def mentions(text: str, names: list[str]) -> bool:
    """Is one of the names written in the text (a whole word where the name is a word; case ignored)?"""
    for name in names:
        pattern = rf"(?<![\w$]){re.escape(name)}(?![\w$])" if re.fullmatch(r"[\w$]+", name) else re.escape(name)
        if re.search(pattern, text, re.I):
            return True
    return False


def normalise(home: Path, comp: dict, data: dict, source: str, agent: bool = True) -> dict:
    """Validate a detector's or an agent's findings and make every path Home-relative. Evidence must point at real lines.

    Entries and rules are all or nothing: one that cannot be checked refuses the whole report, because they reach the
    feature inventory and the proof. An edge only shapes the map, so one that cannot be checked is left out and listed
    in ``rejected`` with its reason, and the rest of the report is kept.

    An agent's edge must also be written in its caller: the ``from`` file names the ``to`` (its symbol, its file, or the
    data resource). A detector's edges are not asked this: a script computed them (``agent=False``)."""
    require(isinstance(data, dict), "検出結果は JSON オブジェクトにしてください。")
    prefix = comp["path"].strip("/")
    memo: dict = {}
    texts: dict[str, str] = {}
    out = {"component": comp["id"], "source": source, "entries": [], "edges": [], "rules": [], "interceptors": [], "explained": [],
           "views": [], "labels": [], "opens": [], "gaps": [], "rejected": []}
    gaps = data.get("gaps", [])
    require(isinstance(gaps, list) and all(isinstance(g, str) for g in gaps), "gaps は文字列の配列にしてください。")
    out["gaps"] = gaps
    if isinstance(data.get("stats"), dict):  # what the detector read and how (shown, never judged)
        out["stats"] = data["stats"]
    for kind in ("entries", "rules", "interceptors", "explained", "views"):
        for item in data.get(kind, []):
            require(isinstance(item, dict) and isinstance(item.get("path"), str), f"{kind} の形式が不正です。")
            if kind == "views":  # can be opened directly, but something names it: not an entry unless nothing reaches it
                require(isinstance(item.get("module"), str) and item["module"], "views には module が必要です。")
            elif kind == "explained":  # code no entry reaches, and why that is so: a file, a symbol, or a whole folder
                require(item.get("kind") in EXPLAINED and isinstance(item.get("reason"), str) and item["reason"].strip()
                        and isinstance(item.get("module") or item.get("folder"), str),
                        f"explained には module（または folder）、kind（{' / '.join(EXPLAINED)}）、reason が必要です。")
            else:
                require(isinstance(item.get("module"), str) and item["module"] and (item.get("name") or item.get("text")), f"{kind} の形式が不正です。")
                identifier(item.get("id"))
            if kind == "interceptors":
                require(isinstance(item.get("urls"), list) and item["urls"] and all(isinstance(u, str) and u.startswith(("/", "*."))
                                                                                    for u in item["urls"]),
                        f"{item['id']}: urls は URL のパターン（/*、/admin/*、*.html、/login など）の配列にしてください。")
            rel = _placed(home, prefix, item["path"])
            file = inside(home, rel)
            require(file.is_file(), f"根拠のファイルがありません: {item['path']}")
            length = len(file.read_bytes().splitlines())
            require(type(item.get("line")) is int and 1 <= item["line"] <= max(length, 1), f"{item['path']} の行番号が範囲外です（1〜{length}）。")
            fixed: dict = {"path": rel, "component": comp["id"]}
            if kind == "views" and isinstance(item.get("namedIn"), str):
                fixed["namedIn"] = f"{prefix}/{item['namedIn']}"
            if kind in ("entries", "interceptors", "views") and item.get("scope") is not None:  # the folder of the application it belongs to
                scope = str(item["scope"]).replace("\\", "/").strip("/")
                require(inside(home, f"{prefix}/{scope}" if scope else prefix).is_dir(),
                        f"{item.get('id') or item['module']}: scope {item['scope']!r} のフォルダがありません。")
                fixed["scope"] = f"{prefix}/{scope}" if scope else prefix
            if kind == "explained" and not item.get("module"):
                folder = item["folder"].replace("\\", "/").strip("/")
                folder = folder[len(prefix) + 1:] if prefix and folder.startswith(prefix + "/") else folder
                require(folder and inside(home, f"{prefix}/{folder}").is_dir(), f"folder {item['folder']!r} がありません。")
                fixed["folder"] = f"{prefix}/{folder}"
            else:
                module, why = resolve_ref(home, prefix, item["module"], memo)
                require(module is not None and not core.is_resource(module),
                        f"{item.get('id') or item['module']}: module {item['module']!r} を確認できません（{why or 'データリソースは使えません'}）。"
                        "module は「コンポーネント内のパス（拡張子まで）」か「パス#シンボル」で書いてください。"
                        + ("フォルダ全体なら module の代わりに folder を使います。" if kind == "explained" else ""))
                fixed["module"] = module
            out[kind].append({**item, **fixed})
    for edge in data.get("edges", []):
        require(isinstance(edge, dict) and edge.get("kind") in EDGE_KINDS and all(isinstance(edge.get(k), str) and edge[k] for k in ("from", "to")),
                f"依存関係（edges）の形式が不正です（kind は {sorted(EDGE_KINDS)} のいずれか）。")
        (src, why_src), (dst, why_dst) = resolve_ref(home, prefix, edge["from"], memo), resolve_ref(home, prefix, edge["to"], memo)
        problem = _edge_problem(src, dst, edge["kind"], why_src, why_dst)
        if not problem and agent and src != dst:
            caller = src.partition("#")[0]
            if caller not in texts:
                texts[caller] = text_of(inside(home, caller))
            names = names_of(dst)
            if not mentions(texts[caller], names):
                problem = (f"呼び出し元の {caller.removeprefix(prefix + '/')} に、呼び出し先の名前（{'、'.join(names)}）が書かれていません。"
                           "依存関係は、呼び出し元のファイルに書かれた名前で確かめます")
        if problem:
            out["rejected"].append({"from": edge["from"], "to": edge["to"], "kind": edge["kind"], "reason": problem})
        elif src != dst:
            ops = sorted({o for o in edge.get("ops") or [] if o in core.OPS}) if edge["kind"] in core.DATA_KINDS and isinstance(edge.get("ops"), list) else []
            out["edges"].append({"from": src, "to": dst, "kind": edge["kind"], **({"ops": ops} if ops else {})})
    lines: dict[str, int | None] = {}
    for label in data.get("labels", []):
        fixed, problem = _label(home, prefix, label, agent, memo, lines)
        if problem:
            out["rejected"].append({"label": label if isinstance(label, dict) else str(label), "reason": problem})
        else:
            out["labels"].append({**fixed, "component": comp["id"]})
    for item in data.get("opens", []):
        fixed, problem = _open(home, prefix, item, memo, lines) if not agent else ({}, "opens はパックの検出スクリプトだけが出せます")
        if problem:
            out["rejected"].append({"open": item if isinstance(item, dict) else str(item), "reason": problem})
        else:
            out["opens"].append(fixed)
    return out


def _placed(home: Path, prefix: str, path: str) -> str:
    """The Home's path of a file a report names: written from the component's folder, or with that folder already in
    front, as ``cm features brief`` and the inventory write it."""
    path = path.replace("\\", "/")
    rel = f"{prefix}/{path}" if prefix else path
    if prefix and path.startswith(prefix + "/") and not inside(home, rel).exists():
        return path
    return rel


def _evidence_at(home: Path, prefix: str, item: dict, lines: dict) -> tuple[str, str]:
    """(the Home's path of the file an item names, "") if its ``path`` and ``line`` are real, else ("", the reason)."""
    path = item.get("path")
    if not isinstance(path, str) or not path:
        return "", "根拠の path がありません"
    try:
        rel = _placed(home, prefix, path)
    except Problem:
        rel = path
    if rel not in lines:
        try:
            file = inside(home, rel)
            lines[rel] = len(file.read_bytes().splitlines()) if file.is_file() and not core.linked(file) else None
        except Problem:
            lines[rel] = None
    length = lines[rel]
    if length is None:
        return "", f"根拠のファイルがありません: {path}"
    if type(item.get("line")) is not int or not 1 <= item["line"] <= max(length, 1):
        return "", f"{path} の行番号が範囲外です（1〜{length}）"
    return rel, ""


def _open(home: Path, prefix: str, item: object, memo: dict, lines: dict) -> tuple[dict, str]:
    """A URL some code opens (``module``: a file, or the table whose rows hold the URL), checked like a label."""
    if not isinstance(item, dict) or not isinstance(item.get("module"), str) or not str(item.get("url") or "").startswith("/"):
        return {}, "opens には module と、/ で始まる url が必要です"
    found, why = resolve_ref(home, prefix, item["module"], memo)
    if found is None:
        return {}, f"module {item['module']!r} を確認できません（{why}）"
    rel, problem = _evidence_at(home, prefix, item, lines)
    if problem:
        return {}, problem
    text = " ".join(str(item.get("text") or "").split())[:core.LABEL_TEXT]
    return {"module": found, "url": item["url"].split("#")[0], "path": rel, "line": item["line"], **({"text": text} if text else {})}, ""


def _label(home: Path, prefix: str, label: object, agent: bool, memo: dict, lines: dict) -> tuple[dict, str]:
    """A text a person reads (a pack's: a screen's title, the text of a link or a button, a field, a comment) or an
    agent's note (a name it proposes, what the code does, a question for the person), checked like the rest: its
    ``path`` and ``line`` must be real, and its ``module`` (where it is) or ``url`` (where it leads) must be given. One
    that cannot be checked is left out with its reason: a label only explains, it decides nothing."""
    if not isinstance(label, dict):
        return {}, "labels の形式が不正です"
    kinds = core.NOTE_KINDS if agent else core.LABEL_KINDS
    if label.get("kind") not in kinds:
        return {}, f"kind は {' / '.join(kinds)} のいずれかにしてください"
    text = " ".join(str(label.get("text") or "").split())
    if not text:
        return {}, "text がありません"
    module, url = label.get("module"), label.get("url")
    if not (isinstance(module, str) and module.strip()) and not (isinstance(url, str) and url.startswith("/")):
        return {}, "module（どこにあるか）か url（/ で始まる、どこへ行くか）が必要です"
    fixed: dict = {"kind": label["kind"], "text": text[:core.LABEL_TEXT]}
    if isinstance(module, str) and module.strip():
        found, why = resolve_ref(home, prefix, module, memo)
        if found is None:
            return {}, f"module {module!r} を確認できません（{why}）"
        if core.is_resource(found) and label["kind"] != "comment":
            return {}, "データリソースに付けられるのは comment（テーブルの論理名など）だけです"
        fixed["module"] = found
    if isinstance(url, str) and url.startswith("/"):
        fixed["url"] = url.split("#")[0]
    rel, problem = _evidence_at(home, prefix, label, lines)
    return ({}, problem) if problem else ({**fixed, "path": rel, "line": label["line"]}, "")
