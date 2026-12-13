"""Intake (gate G1) for the live page: scan the folder, check what the person typed, and write config + AGENTS.md.

The form carries no secrets: the database and login are given as the *names* of environment variables. Everything the
form can change goes through the same validation as ``cm init``; the form only builds the answers.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from . import observe, packs, project
from .core import CONFIG, SKIP_DIRS, Problem, identifier, inside, read, require

BUILD_FILES = {"pom.xml", "build.gradle", "build.gradle.kts", "package.json", "composer.json", "requirements.txt", "pyproject.toml",
               "Makefile", "go.mod", "Cargo.toml", "Gemfile", "mix.exs"}
DOC_EXT = {".xlsx", ".xls", ".docx", ".doc", ".pdf", ".pptx", ".ppt"}
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
WORDS = re.compile(r'"([^"]*)"|(\S+)')
MAX_DEPTH = 3


def split_command(text: str) -> list[str]:
    """``a "b c" d`` -> [a, b c, d]. Backslashes are plain characters (Windows paths stay as typed)."""
    return [m.group(1) if m.group(1) is not None else m.group(2) for m in WORDS.finditer(text or "")]


def join_command(argv: list[str]) -> str:
    return " ".join(f'"{a}"' if (not a or re.search(r"\s", a)) else a for a in argv)


def lines(value) -> list[str]:
    if isinstance(value, list):
        value = "\n".join(str(v) for v in value)
    return [x.strip() for x in str(value or "").splitlines() if x.strip()]


def side_hint(rel: str) -> str | None:
    top = rel.split("/", 1)[0].casefold()
    return "legacy" if top in ("legacy", "old", "旧") else "target" if top in ("modernized", "new", "target", "新") else None


def scan(home: Path) -> dict:
    """What the folder already shows: repositories, build files, and folders that hold documents. Read-only."""
    repos, docs = [], {}
    for base, dirs, files in os.walk(home):
        rel = Path(base).relative_to(home).as_posix()
        depth = 0 if rel == "." else rel.count("/") + 1
        git = ".git" in dirs or ".git" in files
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS) if depth < MAX_DEPTH else []
        markers = sorted(f for f in files if f in BUILD_FILES)
        if rel != "." and (git or markers):
            repos.append({"path": rel, "git": git, "markers": markers, "side": side_hint(rel)})
        n = sum(1 for f in files if Path(f).suffix.casefold() in DOC_EXT)
        if n:
            docs[rel] = n
    return {"repos": repos[:40], "documents": [{"path": k, "count": v} for k, v in sorted(docs.items())][:20]}


def blank_component(side: str) -> dict:
    return {"id": "old-web" if side == "legacy" else "new-web", "side": side, "path": "", "stack": "", "url": "", "testOnly": False,
            "start": "", "reset": "", "test": "", "testReports": "", "entryPaths": ""}


def to_form(cfg: dict | None) -> dict:
    """The saved configuration, as the form shows it."""
    if not cfg:
        return {"system": "", "goal": "", "components": [blank_component("legacy"), blank_component("target")], "documents": "",
                "database": {"kind": "", "url": "", "user": "", "password": ""}, "login": {"user": "", "password": ""}, "constraints": ""}
    env = lambda d, k: ((d or {}).get(k) or {}).get("env", "")  # noqa: E731
    comps = []
    for c in cfg["components"]:
        cmd = c.get("commands") or {}
        comps.append({"id": c["id"], "side": c["side"], "path": c["path"], "stack": c.get("stack", ""), "url": c.get("url", ""),
                      "testOnly": bool(c.get("testOnly")), "start": join_command(cmd.get("start", [])), "reset": join_command(cmd.get("reset", [])),
                      "test": join_command(cmd.get("test", [])), "testReports": "\n".join(c.get("testReports", [])),
                      "entryPaths": "\n".join(c.get("entryPaths", []))})
    db, login = cfg.get("database") or {}, cfg.get("login") or {}
    return {"system": cfg["system"], "goal": cfg.get("goal", ""), "components": comps, "documents": "\n".join(cfg.get("documents", [])),
            "database": {"kind": db.get("kind", ""), "url": env(db, "url"), "user": env(db, "user"), "password": env(db, "password")},
            "login": {"user": env(login, "user"), "password": env(login, "password")}, "constraints": "\n".join(cfg.get("constraints", []))}


def env_ref(value, label: str):
    name = str(value or "").strip()
    if not name:
        return None
    require(ENV_NAME.fullmatch(name), f"{label}: 環境変数名のみを入力してください（値は入力しないでください）。")
    return {"env": name}


def to_answers(home: Path, form: dict, old: dict | None) -> dict:
    """Build the answers of ``cm init`` from the form. The old configuration's other settings (observe, canary, ...) stay."""
    require(isinstance(form, dict), "入力データの形式が正しくありません。")
    system = identifier(str(form.get("system") or "").strip())
    old_by_id = {c["id"]: c for c in (old or {}).get("components", [])}
    comps = []
    for raw in form.get("components") or []:
        side = raw.get("side")
        require(side in ("legacy", "target"), "旧システムか新システムかを選択してください。")
        cid = identifier(str(raw.get("id") or "").strip())
        require(str(raw.get("path") or "").strip(), f"{cid}: 場所（path）を入力してください。")
        comp = {**old_by_id.get(cid, {}), "id": cid, "side": side, "path": raw["path"].strip().strip("/")}
        comp["commands"] = dict(comp.get("commands") or {})
        for key, field in (("start", "start"), ("reset", "reset"), ("test", "test")):
            argv = split_command(raw.get(field, ""))
            if argv:
                comp["commands"][key] = argv
            else:
                comp["commands"].pop(key, None)
        for key, value in (("stack", raw.get("stack", "").strip()), ("url", raw.get("url", "").strip())):
            if value:
                comp[key] = value
            else:
                comp.pop(key, None)
        for key, field in (("testReports", "testReports"), ("entryPaths", "entryPaths")):
            items = lines(raw.get(field, ""))
            if items:
                comp[key] = items
            else:
                comp.pop(key, None)
        comp["testOnly"] = bool(raw.get("testOnly"))
        comp.setdefault("kind", "web" if comp.get("url") else "batch")
        comps.append(comp)
    require(comps, "コンポーネントを 1 つ以上入力してください。")
    require(any(c["side"] == "legacy" for c in comps), "旧システムのコンポーネントを入力してください。")
    db, login = form.get("database") or {}, form.get("login") or {}
    database = {k: v for k, v in (("kind", str(db.get("kind") or "").strip()), ("url", env_ref(db.get("url"), "データベースの接続 URL")),
                                  ("user", env_ref(db.get("user"), "データベースのユーザー名")),
                                  ("password", env_ref(db.get("password"), "データベースのパスワード"))) if v}
    credentials = {k: v for k, v in (("user", env_ref(login.get("user"), "ログイン ID")), ("password", env_ref(login.get("password"), "ログインパスワード"))) if v}
    return {"system": system, "goal": str(form.get("goal") or "").strip(), "components": comps, "documents": lines(form.get("documents")),
            "constraints": lines(form.get("constraints")), "database": database, "login": credentials}


def check(home: Path, form: dict) -> dict:
    """Look at what was typed against the real machine. Nothing here changes a file or a system."""
    out: list[dict] = []
    add = lambda level, text: out.append({"level": level, "text": text})  # noqa: E731
    try:
        answers = to_answers(home, form, read(inside(home, CONFIG)))
        project.validate(home, {"version": 1, **answers})
    except Problem as exc:
        return {"ok": False, "checks": [{"level": "fail", "text": str(exc)}]}
    for c in answers["components"]:
        where = inside(home, c["path"])
        side = "旧システム" if c["side"] == "legacy" else "新システム"
        if where.is_dir() and any(where.iterdir()):
            add("ok", f"{c['id']}（{side}）: {c['path']}/ が見つかりました" + ("（Git リポジトリ）" if (where / ".git").exists() else ""))
        elif c["side"] == "legacy":
            add("fail", f"{c['id']}: 旧コードの場所 {c['path']}/ が見つからないか、空です。")
        else:
            add("warn", f"{c['id']}: {c['path']}/ はまだありません（新コードの作成先として扱います）。")
        if c.get("url"):
            add("ok" if observe.is_up(c["url"]) else "warn",
                f"{c['id']}: {c['url']} " + ("は応答しています。" if observe.is_up(c["url"]) else "から応答がありません。起動コマンドが設定されていれば、cm が起動します。"))
        elif c["side"] == "legacy":
            add("warn", f"{c['id']}: 稼働中の旧システムの URL が未入力です。ベースラインは旧システムを観測して作るため、後で必要になります。")
        for name, argv in (c.get("commands") or {}).items():
            exe = argv[0]
            found = shutil.which(exe) or any((base / exe).exists() for base in (where, home))
            kind = {"start": "起動", "reset": "リセット", "test": "テスト"}.get(name, name + " ")
            add("ok" if found else "warn", f"{c['id']}: {kind}コマンド「{exe}」" + ("を実行できます。" if found else "が見つかりません。"))
        if c["side"] == "legacy" and c.get("url") and not c.get("testOnly"):
            add("warn", f"{c['id']}: データを更新してよいテスト環境として指定されていないため、データを更新する機能のベースラインは取得できません。")
        if c.get("testOnly") and "reset" not in (c.get("commands") or {}):
            add("warn", f"{c['id']}: テスト環境ですが、データのリセットコマンドが未入力です。")
    for d in answers["documents"]:
        add("ok" if inside(home, d).exists() else "warn", f"設計資料 {d}: " + ("見つかりました。" if inside(home, d).exists() else "見つかりません。"))
    names = {"url": "接続 URL", "user": "ユーザー名", "password": "パスワード"}
    for label, ref in ([("データベースの" + names.get(k, k), v) for k, v in answers["database"].items() if isinstance(v, dict)]
                       + [("ログイン" + {"user": " ID", "password": "パスワード"}.get(k, k), v) for k, v in answers["login"].items()]):
        add("ok" if os.environ.get(ref["env"]) else "info", f"{label}: 環境変数 {ref['env']} は" + ("設定されています。" if os.environ.get(ref["env"]) else "この画面を起動した環境では設定されていません（使用する時までに設定してください）。"))
    return {"ok": not any(x["level"] == "fail" for x in out), "checks": out}


def preview(home: Path, form: dict) -> dict:
    """The AGENTS.md block the saved form would produce (nothing is written)."""
    cfg = {"version": 1, "components": [], **to_answers(home, form, read(inside(home, CONFIG)))}
    project.validate(home, cfg)
    active = packs.resolve(home, cfg)
    return {"agents": project.guide_block(cfg, active), "activePacks": [p["id"] for p in active],
            "files": ["AGENTS.md", ".gitignore", str(CONFIG)]}


def apply(home: Path, form: dict) -> dict:
    """Write the configuration and AGENTS.md (the person's own text outside the managed block stays)."""
    old = read(inside(home, CONFIG))
    answers = to_answers(home, form, old)
    cfg = project.init(home, answers)
    active = packs.resolve(home, cfg)
    project.init(home, {}, active)
    return {"system": cfg["system"], "files": ["AGENTS.md", ".gitignore", str(CONFIG)], "activePacks": [p["id"] for p in active],
            "morePacksQuestions": {p["id"]: p.get("questions", []) for p in active}}
