"""Intake (gate G1): look at the folder, suggest the answers, check what the person gave, and write config + AGENTS.md.

The person is asked only what cm cannot find out: the folder suggests the system's name, where the old and new code
are, and the documents; the packs recognise the old code's technology. The new side's commands (start, test, test
reports, reset) are registered by the agent when it creates the new project, never asked here. No secret goes through
the form: the database and the login are given as the *names* of environment variables, and the values stay in ``.env``.
Everything the form can change goes through the same validation as ``cm init``; the form only builds the answers.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from . import doctor, env, observe, packs, project
from .core import CONFIG, SKIP_DIRS, Problem, identifier, inside, read, require

BUILD_FILES = {"pom.xml", "build.gradle", "build.gradle.kts", "package.json", "composer.json", "requirements.txt", "pyproject.toml",
               "Makefile", "go.mod", "Cargo.toml", "Gemfile", "mix.exs"}
DOC_EXT = {".xlsx", ".xls", ".docx", ".doc", ".pdf", ".pptx", ".ppt"}
WORDS = re.compile(r'"([^"]*)"|(\S+)')
MAX_DEPTH = 3
# What the form shows of each side. Everything else of a saved component (the new side's commands, observe, batch ...)
# is kept as it is when the form is saved.
LEGACY_FIELDS = ("id", "side", "path", "stack", "artifacts", "url", "entryPaths", "start", "testOnly", "reset")
TARGET_FIELDS = ("id", "side", "path", "stack")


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


def blank_component(side: str, path: str = "") -> dict:
    if side == "legacy":
        return {"id": "old-web", "side": side, "path": path, "stack": "", "artifacts": "", "url": "", "entryPaths": "", "start": "",
                "testOnly": False, "reset": ""}
    return {"id": "new-web", "side": side, "path": path, "stack": ""}


def blank_form() -> dict:
    return {"system": "", "goal": "", "components": [blank_component("legacy"), blank_component("target")], "documents": "",
            "database": {"kind": "", "url": "", "user": "", "password": ""}, "login": {"user": "", "password": ""}, "constraints": "",
            "packAnswers": []}


def to_form(cfg: dict | None) -> dict:
    """The saved configuration, as the form shows it."""
    if not cfg:
        return blank_form()
    ref = lambda d, k: ((d or {}).get(k) or {}).get("env", "")  # noqa: E731
    comps = []
    for c in cfg["components"]:
        if c["side"] == "target":
            comps.append({"id": c["id"], "side": "target", "path": c["path"], "stack": c.get("stack", "")})
            continue
        cmd = c.get("commands") or {}
        comps.append({"id": c["id"], "side": "legacy", "path": c["path"], "stack": c.get("stack", ""),
                      "artifacts": "\n".join(c.get("artifacts", [])), "url": c.get("url", ""), "entryPaths": "\n".join(c.get("entryPaths", [])),
                      "start": join_command(cmd.get("start", [])), "testOnly": bool(c.get("testOnly")), "reset": join_command(cmd.get("reset", []))})
    db, login = cfg.get("database") or {}, cfg.get("login") or {}
    return {"system": cfg["system"], "goal": cfg.get("goal", ""), "components": comps, "documents": "\n".join(cfg.get("documents", [])),
            "database": {"kind": db.get("kind", ""), "url": ref(db, "url"), "user": ref(db, "user"), "password": ref(db, "password")},
            "login": {"user": ref(login, "user"), "password": ref(login, "password")}, "constraints": "\n".join(cfg.get("constraints", [])),
            "packAnswers": list(cfg.get("packAnswers", []))}


def draft(home: Path, answers: dict | None = None) -> dict:
    """What the folder suggests before anyone is asked (or, with ``answers``, what those answers would give), and what
    is still missing. Nothing is written."""
    found = scan(home)
    form = blank_form()

    def first(side: str) -> str:
        hits = [r["path"] for r in found["repos"] if r["side"] == side]
        return min(hits, key=lambda p: (p.count("/"), p)) if hits else ""

    legacy = first("legacy") or (found["repos"][0]["path"] if len(found["repos"]) == 1 else "")
    target = first("target") or (f"modernized/{Path(legacy).name}" if legacy else "")
    form["system"] = home.resolve().name
    form["components"] = [blank_component("legacy", legacy), blank_component("target", target)]
    form["documents"] = "\n".join(d["path"] for d in found["documents"]
                                  if not (target and (d["path"] + "/").startswith(target + "/")))
    cfg = {"version": 1, "system": form["system"], "components": [{"id": "old-web", "side": "legacy", "path": legacy},
                                                                  {"id": "new-web", "side": "target", "path": target}],
           "documents": form["documents"].splitlines()}
    if answers is not None:
        cfg = {"version": 1, "components": [], **answers}
    detected: list[dict] = []
    try:
        project.validate(home, {**cfg, "components": [dict(c) for c in cfg.get("components", []) if c.get("path")]})
        detected = packs.resolve(home, {**cfg, "components": [c for c in cfg.get("components", []) if c.get("path")]})
    except Problem:
        pass
    missing = []
    for c in cfg.get("components", []):
        if not c.get("path"):
            missing.append(f"{c.get('id')}: 場所")
        if c.get("side") == "legacy" and not c.get("url"):
            missing.append(f"{c.get('id')}: 稼働中の旧システムの URL")
        if c.get("side") == "target" and not c.get("stack"):
            missing.append(f"{c.get('id')}: 新側の技術とバージョン")
    if not cfg.get("goal"):
        missing.append("移行の目的")
    answered = {(a["pack"], a["question"]) for a in cfg.get("packAnswers", []) if isinstance(a, dict) and "pack" in a}
    return {"answers": {k: v for k, v in cfg.items() if k != "version"}, "form": form,
            "detected": [{"id": p["id"], "title": p["title"], "reason": p["reason"]} for p in detected],
            "questions": [{"pack": p["id"], "question": q} for p in detected for q in p.get("questions", []) if (p["id"], q) not in answered],
            "missing": missing}


def env_ref(value, label: str):
    name = str(value or "").strip()
    if not name:
        return None
    require(env.NAME.fullmatch(name), f"{label}: 環境変数名のみを入力してください（値は .env に書きます）。")
    return {"env": name}


def to_answers(home: Path, form: dict, old: dict | None) -> dict:
    """Build the answers of ``cm init`` from the form. What the form does not show of a saved component stays."""
    require(isinstance(form, dict), "入力データの形式が正しくありません。")
    system = project.system_name(str(form.get("system") or ""))
    old_by_id = {c["id"]: c for c in (old or {}).get("components", [])}
    comps = []
    for raw in form.get("components") or []:
        side = raw.get("side")
        require(side in ("legacy", "target"), "旧システムか新システムかを選択してください。")
        cid = identifier(str(raw.get("id") or "").strip())
        require(str(raw.get("path") or "").strip(), f"{cid}: 場所（path）を入力してください。")
        comp = {**old_by_id.get(cid, {}), "id": cid, "side": side, "path": raw["path"].strip().strip("/")}
        comp["commands"] = dict(comp.get("commands") or {})
        fields = LEGACY_FIELDS if side == "legacy" else TARGET_FIELDS
        for key in ("start", "reset"):
            if key in fields:
                argv = split_command(raw.get(key, ""))
                if argv:
                    comp["commands"][key] = argv
                else:
                    comp["commands"].pop(key, None)
        for key in ("stack", "url"):
            if key in fields:
                value = str(raw.get(key) or "").strip()
                if value:
                    comp[key] = value
                else:
                    comp.pop(key, None)
        for key in ("artifacts", "entryPaths"):
            if key in fields:
                items = lines(raw.get(key, ""))
                if items:
                    comp[key] = items
                else:
                    comp.pop(key, None)
        if "testOnly" in fields:
            comp["testOnly"] = bool(raw.get("testOnly"))
        comps.append(comp)
    require(comps, "コンポーネントを 1 つ以上入力してください。")
    require(any(c["side"] == "legacy" for c in comps), "旧システムのコンポーネントを入力してください。")
    db, login = form.get("database") or {}, form.get("login") or {}
    database = {k: v for k, v in (("kind", str(db.get("kind") or "").strip()), ("url", env_ref(db.get("url"), "データベースの接続 URL")),
                                  ("user", env_ref(db.get("user"), "データベースのユーザー名")),
                                  ("password", env_ref(db.get("password"), "データベースのパスワード"))) if v}
    credentials = {k: v for k, v in (("user", env_ref(login.get("user"), "ログイン ID")), ("password", env_ref(login.get("password"), "ログインパスワード"))) if v}
    answers = [{"pack": str(a.get("pack", "")), "question": str(a.get("question", "")), "answer": str(a.get("answer", "")).strip()}
               for a in form.get("packAnswers") or [] if isinstance(a, dict) and str(a.get("answer", "")).strip()]
    return {"system": system, "goal": str(form.get("goal") or "").strip(), "components": comps, "documents": lines(form.get("documents")),
            "constraints": lines(form.get("constraints")), "database": database, "login": credentials, "packAnswers": answers}


def check(home: Path, form: dict) -> dict:
    """Look at what was typed against the real machine. Nothing here changes a file or a system."""
    out: list[dict] = []
    add = lambda level, text: out.append({"level": level, "text": text})  # noqa: E731
    env.load(home)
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
            add("info", f"{c['id']}: {c['path']}/ はまだありません。新しいプロジェクトは modernize-migrate で作成し、起動・テストのコマンドもそのときに登録します。")
        if c["side"] == "target":
            continue
        if c.get("url"):
            up = observe.is_up(c["url"])
            add("ok" if up else "warn", f"{c['id']}: {c['url']} " + ("は応答しています。" if up else "から応答がありません。"))
        else:
            add("warn", f"{c['id']}: 稼働中の旧システムの URL が未入力です。ベースラインは旧システムを観測して作るため、後で必要になります。")
        for name, argv in (c.get("commands") or {}).items():
            exe = argv[0]
            found = shutil.which(exe) or any((base / exe).exists() for base in (where, home))
            kind = {"start": "起動", "reset": "リセット"}.get(name, name + " ")
            add("ok" if found else "warn", f"{c['id']}: {kind}コマンド「{exe}」" + ("を実行できます。" if found else "が見つかりません。"))
        if c.get("url") and not c.get("testOnly"):
            add("info", f"{c['id']}: データを更新してよいテスト環境として指定されていないため、データを更新する機能は自動で比較できません。")
        elif c.get("testOnly") and "reset" not in (c.get("commands") or {}):
            add("warn", f"{c['id']}: データを元に戻すコマンドが未入力です。データを更新する機能は自動で比較できません。")
    for d in answers["documents"]:
        add("ok" if inside(home, d).exists() else "warn", f"設計資料 {d}: " + ("見つかりました。" if inside(home, d).exists() else "見つかりません。"))
    labels = {"url": "接続 URL", "user": "ユーザー名", "password": "パスワード"}
    for label, ref in ([("データベースの" + labels.get(k, k), v) for k, v in answers["database"].items() if isinstance(v, dict)]
                       + [("ログイン" + {"user": " ID", "password": "パスワード"}.get(k, k), v) for k, v in answers["login"].items()]):
        where = env.source(ref["env"])
        add("ok" if where else "info", f"{label}: {ref['env']} は" + (f"設定されています（{where}）。" if where
                                                                       else "まだ値がありません。作業フォルダの .env に書いてください（Git には登録されません）。"))
    return {"ok": not any(x["level"] == "fail" for x in out), "checks": out}


def preview(home: Path, form: dict) -> dict:
    """The AGENTS.md block the saved form would produce, and the packs' questions (nothing is written)."""
    cfg = {"version": 1, "components": [], **to_answers(home, form, read(inside(home, CONFIG)))}
    project.validate(home, cfg)
    active = packs.resolve(home, cfg)
    return {"agents": project.guide_block(cfg, active), "activePacks": [p["id"] for p in active],
            "questions": [{"pack": p["id"], "question": q} for p in active for q in p.get("questions", [])],
            "files": ["AGENTS.md", ".gitignore", str(CONFIG)]}


def apply(home: Path, form: dict) -> dict:
    """Write the configuration and AGENTS.md (the person's own text outside the managed block stays), then check."""
    old = read(inside(home, CONFIG))
    answers = to_answers(home, form, old)
    cfg = project.init(home, answers, whole=True)
    active = packs.resolve(home, cfg)
    project.init(home, {}, active)
    result = doctor.run(home, project.load(home), seal=False)
    return {"system": cfg["system"], "files": ["AGENTS.md", ".gitignore", str(CONFIG)], "activePacks": [p["id"] for p in active],
            "doctor": result}
