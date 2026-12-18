"""Home Repo configuration (``.modernize/config.json``) and the managed part of AGENTS.md."""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

from . import env as envfile
from .core import CONFIG, Problem, identifier, inside, read, require, save, write_text

MARK_BEGIN = "<!-- code-modernization begin -->"
MARK_END = "<!-- /code-modernization -->"
COMMANDS = {"start", "test", "reset", "observe", "batch"}
# No longer read: cm runs the canary itself, and nothing ever ran analyze/build or read a component's kind.
OBSOLETE_COMMANDS = {"analyze", "build", "canary"}
SECRET_WORD = re.compile(r"(?i)(?:^|[^a-z0-9])(?:password|passwd|pwd|secret|token|api[-_]?key|authorization|cookie)(?:$|[^a-z0-9])")
SECRET_VALUE = re.compile(r"(?i)(?:password|passwd|secret|token|api[-_]?key)\s*[:=]\s*[^\s,;]+|://[^\s/@]+:[^\s/@]*@|-----BEGIN [A-Z ]*PRIVATE KEY")


def validate_url(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    require(p.scheme in ("http", "https") and p.hostname and p.username is None and p.password is None
            and not p.query and not p.fragment and not any(c.isspace() for c in url),
            f"URL は認証情報・クエリを含まない HTTP(S) のベース URL にしてください: {url}")
    return url.rstrip("/")


def no_secrets(value, where="config") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if SECRET_WORD.search(str(key)):
                require(isinstance(item, dict) and set(item) == {"env"}, f"認証情報は環境変数名で指定してください（{where}.{key}）")
            no_secrets(item, f"{where}.{key}")
    elif isinstance(value, list):
        for item in value:
            no_secrets(item, where)
    elif isinstance(value, str):
        require(not SECRET_VALUE.search(value), f"認証情報と思われる値が含まれているため、受け付けません（{where}）。環境変数名で指定してください。")


def system_name(value: object) -> str:
    """The system's name is only shown (AGENTS.md, the pages), so any one line of text will do."""
    require(isinstance(value, str) and value.strip() and len(value) <= 80 and value.isprintable(),
            f"システム名は 1 行・80 文字以内で指定してください: {value!r}")
    return value.strip()  # type: ignore[union-attr]


def validate(home: Path, cfg: dict) -> dict:
    require(isinstance(cfg, dict) and cfg.get("version") == 1, "設定のバージョンが不正です（version: 1）。")
    no_secrets(cfg)
    cfg["system"] = system_name(cfg.get("system"))
    comps = cfg.get("components", [])
    require(isinstance(comps, list), "components は配列にしてください。")
    seen: set[str] = set()
    for c in comps:
        require(isinstance(c, dict), "components の要素が不正です。")
        c.pop("kind", None)
        for name in OBSOLETE_COMMANDS & set(c.get("commands") or {}):
            c["commands"].pop(name)
        key = identifier(c.get("id")).casefold()
        require(key not in seen, f"コンポーネント ID が重複しています: {c['id']}")
        seen.add(key)
        require(c.get("side") in ("legacy", "target"), f"{c['id']}: side は legacy か target にしてください。")
        require(isinstance(c.get("path"), str) and c["path"].strip(), f"{c['id']}: path が必要です。")
        inside(home, c["path"])
        if c.get("url"):
            c["url"] = validate_url(c["url"])
        require(type(c.get("testOnly", False)) is bool, f"{c['id']}: testOnly は true か false にしてください。")
        require(c.get("canary", "final") in ("final", "off") and (c["side"] == "target" or "canary" not in c),
                f"{c['id']}: canary は新側のコンポーネントに final（差異がなくなった比較のあとに実行。既定）か off（実行しない）で指定してください。")
        require(type(c.get("startTimeout", 1)) is int and c.get("startTimeout", 1) > 0, f"{c['id']}: startTimeout は秒数（正の整数）で指定してください。")
        require(isinstance(c.get("testReports", []), list) and all(isinstance(x, str) and x for x in c.get("testReports", [])),
                f"{c['id']}: testReports は、component からの相対パスの glob（文字列）の配列で指定してください。")
        require(isinstance(c.get("artifacts", []), list) and all(isinstance(x, str) and x for x in c.get("artifacts", [])),
                f"{c['id']}: artifacts は、ビルド成果物とライブラリの、Home からの相対パスの配列で指定してください。")
        for x in c.get("artifacts", []):
            inside(home, x)
        require(isinstance(c.get("entryPaths", []), list) and all(isinstance(x, str) and x.startswith("/") for x in c.get("entryPaths", [])),
                f"{c['id']}: entryPaths は / で始まる path の配列で指定してください。")
        for name, args in (c.get("commands") or {}).items():
            require(name in COMMANDS and isinstance(args, list) and args and all(isinstance(a, str) for a in args),
                    f"{c['id']}: コマンド {name} は引数の配列で指定してください。")
    for name in ("documents", "trustedPacks", "constraints"):
        require(isinstance(cfg.get(name, []), list) and all(isinstance(x, str) for x in cfg.get(name, [])),
                f"{name} は文字列の配列にしてください。")
    answers = cfg.get("packAnswers", [])
    require(isinstance(answers, list) and all(isinstance(a, dict) and set(a) == {"pack", "question", "answer"}
                                              and all(isinstance(v, str) for v in a.values()) for a in answers),
            "packAnswers は {pack, question, answer}（文字列）の配列にしてください。")
    for name in envfile.names(cfg):
        require(envfile.NAME.fullmatch(name), f"環境変数名が不正です: {name!r}")
    return cfg


def load(home: Path) -> dict:
    data = read(inside(home, CONFIG))
    require(data is not None, "設定がありません。先に /code-modernization:modernize を実行してください。")
    return validate(home, data)


def component(cfg: dict, key: str, side: str | None = None) -> dict:
    for c in cfg["components"]:
        if c["id"] == key and (side is None or c["side"] == side):
            return c
    raise Problem(f"登録されていないコンポーネントです: {key}")


def sole(cfg: dict, side: str) -> dict:
    found = [c for c in cfg["components"] if c["side"] == side]
    require(len(found) == 1, f"{side} のコンポーネントを 1 つに特定できません。シナリオに {side}（コンポーネント ID）を指定してください。")
    return found[0]


def guide_block(cfg: dict, packs: list[dict]) -> str:
    rows = [f"# {cfg['system']}", "", cfg.get("goal", "") or "目的: 未記入", "", "## リポジトリ構成"]
    for c in cfg["components"]:
        role = "旧側・読み取り専用" if c["side"] == "legacy" else "新側"
        found = "、".join(p["id"] for p in packs if c["id"] in p.get("components", []))
        stack = c.get("stack", "") or (f"（パックが判定: {found}）" if found else "")
        rows.append(f"- {c['id']}（{role}） `{c['path']}/` {stack}".rstrip())
        if c.get("url"):
            rows.append(f"  - 動作確認 URL: {c['url']}" + ("（テスト環境・リセット可）" if c.get("testOnly") else ""))
    rows += ["", "## 作業ルール",
             "- 旧コードは変更しない。成果物は `analysis/` と `migration/` と新コードにだけ書く。",
             "- 機能（`analysis/features.json`）単位で進める。ベースラインは、動いている旧システムを観測して作る。",
             "- 判定は `cm` が計算する。エージェントの報告は、`cm` で検証してから事実として扱う。",
             "- 迷ったら `/code-modernization:modernize-status`。"]
    if cfg.get("constraints"):
        rows += ["", "## ルール・注意事項"] + [f"- {x}" for x in cfg["constraints"]]
    db, login = cfg.get("database") or {}, cfg.get("login") or {}
    if db or login:
        rows += ["", "## 環境変数（値は .env か環境変数に置く。ここには名前だけを書く）"]
        refs = lambda d: "、".join(v["env"] for v in d.values() if isinstance(v, dict))  # noqa: E731
        if db:
            rows.append(f"- データベース（{db.get('kind') or '種類は未記入'}）: {refs(db) or '名前は未記入'}")
        if login:
            rows.append(f"- テスト用ログイン: {refs(login)}")
    if packs:
        rows += ["", "## 有効なパック"] + [f"- {p['id']} {p['version']}（{p['title']}）" for p in packs]
    if cfg.get("documents"):
        rows += ["", "## 設計資料"] + [f"- `{d}`" for d in cfg["documents"]]
    if cfg.get("packAnswers"):
        rows += ["", "## パックの質問への回答"] + [f"- {a['pack']}: {a['question']}\n  - {a['answer']}" for a in cfg["packAnswers"]]
    return "\n".join(rows)


def managed(path: Path, body: str, begin: str = MARK_BEGIN, end: str = MARK_END) -> str:
    """Replace (or append) the block between the markers and leave the rest of the file as the person wrote it."""
    old = path.read_text(encoding="utf-8") if path.is_file() else ""
    require(old.count(begin) == old.count(end) <= 1, f"{path.name} の管理範囲マーカーを確認してください。")
    block = f"{begin}\n{body}\n{end}"
    if begin in old:
        return old[:old.index(begin)] + block + old[old.index(end) + len(end):]
    return old + ("\n\n" if old else "") + block + "\n"


def merge_components(old: list, new: list) -> list:
    """Each component of ``new`` updates the one with its id (its commands one by one; null removes a key), or is added.
    Components that ``new`` does not name stay as they were."""
    result = [dict(c) for c in old]
    for item in new:
        require(isinstance(item, dict) and isinstance(item.get("id"), str), "components の要素には id が必要です。")
        at = next((i for i, c in enumerate(result) if c.get("id") == item["id"]), None)
        base = result[at] if at is not None else {}
        merged = {**base, **item}
        if isinstance(item.get("commands"), dict):
            merged["commands"] = {**(base.get("commands") or {}), **item["commands"]}
            merged["commands"] = {k: v for k, v in merged["commands"].items() if v is not None}
        merged = {k: v for k, v in merged.items() if v is not None}
        if at is None:
            result.append(merged)
        else:
            result[at] = merged
    return result


def init(home: Path, answers: dict, packs: list[dict] | None = None, *, whole: bool = False) -> dict:
    """Write the config from the answers and refresh AGENTS.md. Never overwrites a different system.

    The answers' components update the saved ones by id (an agent can register the new side's commands alone); with
    ``whole`` (the page's form, which always sends every component) they replace them."""
    old = read(inside(home, CONFIG))
    cfg = {"version": 1, "components": [], "documents": [], "trustedPacks": [], "constraints": [], **(old or {}), **answers}
    if old and "components" in answers and not whole:
        cfg["components"] = merge_components(old.get("components", []), answers["components"])
    require(not old or old.get("system") == system_name(cfg.get("system")), "別のシステムの設定がすでにあります。")
    validate(home, cfg)
    save(inside(home, CONFIG), cfg)
    path = inside(home, "AGENTS.md")
    write_text(path, managed(path, guide_block(cfg, packs or [])))
    ignore = inside(home, ".gitignore")
    ignored = ["/.modernize/state/", "/migration/*/observed/", "/REPORT.html", "/" + envfile.FILE.as_posix()]
    ignored += [f"/{c['path'].strip('/')}/" for c in cfg["components"]]
    write_text(ignore, managed(ignore, "\n".join(ignored), "# code-modernization begin", "# code-modernization end"))
    example = inside(home, envfile.EXAMPLE)
    if envfile.names(cfg) or example.exists():
        write_text(example, managed(example, envfile.example(cfg), "# code-modernization begin", "# code-modernization end"))
    envfile.load(home)
    return cfg
