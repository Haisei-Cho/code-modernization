"""``cm report --features``: the 業務 deliverables as HTML files, one page per feature, that open without a server
(ADR 0024). Everything comes from the saved files (``analysis/``, ``migration/``): nothing is detected or run.

The pages are drawn in the browser by the live page's own code, so a diagram is the same in both. A page opened from a
disk may not fetch a file: a feature's data is in its page, the whole system's in ``assets/overview.js``."""

from __future__ import annotations

import difflib
import html
import json
import re
import urllib.parse
from datetime import datetime
from pathlib import Path

from . import core, dashboard, features, flow, observe, sources, views
from .core import inside, read, require, write_text

FOLDER = Path("report")
LIVE = Path(__file__).with_name("live")
MARK = "assets/report.js"  # a folder without it was not made here: nothing in it is touched
SCRIPTS = ("dom.js", "diagrams.js", "report.js")
SYSTEM_PAGES = {"index": "業務機能構成表", "crud": "CRUD図", "relations": "業務関連図", "common": "共通部品一覧"}
SHOWN, DATA_LINES = 300, 40  # characters of one value; lines of what a case changes in the data
VERBS = {"fill": "入力", "select": "選択", "check": "チェック", "wait": "表示を待つ", "click": "クリック"}


def _script(value) -> str:
    """JSON to stand inside <script>: no text in it can end the element."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _page(title: str, data: dict, overview: bool) -> str:
    assets = data["root"] + "assets/"
    scripts = [f"<script>const CM = {_script(data)};</script>",
               *(f'<script src="{assets}{name}"></script>' for name in ([*(["overview.js"] if overview else []), "elk.js", "report.js"]))]
    return "\n".join(['<!doctype html>', '<html lang="ja" data-report>', '<head>', '<meta charset="utf-8">',
                      '<meta name="viewport" content="width=device-width,initial-scale=1">', f"<title>{html.escape(title)}</title>",
                      f'<link rel="stylesheet" href="{assets}style.css">', '</head>', '<body>', '<header id="top"></header>',
                      '<main id="view"><p>この報告書の表示には JavaScript が必要です。</p></main>', '<div id="tip" hidden></div>',
                      *scripts, '</body>', '</html>', ''])


# ---- the test cases of a feature: what the scenarios do, and what the legacy system answered

def _say(value) -> str:
    """An input or an observed value as text. A credential is only ever the name of its environment variable."""
    if isinstance(value, dict) and set(value) == {"env"}:
        return f"（環境変数 {value['env']}）"
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= SHOWN else text[:SHOWN] + "…"


def _inputs(value, name: str = "") -> list[list[str]]:
    if isinstance(value, dict) and set(value) != {"env"}:
        return [row for k, v in value.items() for row in _inputs(v, f"{name}.{k}" if name else str(k))]
    return [[name or "本文", _say(value)]]


def _step(kind: str, step: dict) -> tuple[list[str], list[list[str]]]:
    """What a tester does at this step, and what they put in."""
    if kind == "batch":
        return ["バッチを実行"], [["引数", _say(a)] for a in step.get("args", [])]
    path, _, query = step["path"].partition("?")
    encoding = observe.codec(step.get("encoding")) or "utf-8"
    given = [[k, _say(v)] for k, v in urllib.parse.parse_qsl(query, keep_blank_values=True, encoding=encoding, errors="replace")]
    for body in ("form", "json"):
        if body in step:
            given += _inputs(step[body])
    does = [f"{step.get('method', 'GET').upper()} {path}"]
    for act in step.get("actions", []):
        verb = next(k for k in VERBS if k in act)
        does.append(f"{VERBS[verb]}: {act[verb]}")
        if verb in ("fill", "select"):
            given.append([str(act[verb]), _say(act.get("value", ""))])
    return does, given


def _title(folder: Path, ref: dict) -> str | None:
    """The title of a recorded page; None when it has none or the recorded body is not on this machine (git ignores it)."""
    try:
        found = re.search(r"<title[^>]*>(.*?)</title>", inside(folder, ref["file"]).read_text(encoding="utf-8"), re.S | re.I)
    except OSError:
        return None
    return " ".join(html.unescape(found[1]).split()) or None if found else None


def _expected(folder: Path, seen: dict) -> list[list[str]]:
    """What the legacy system answered at this step, in the words a tester checks."""
    rows: list[list] = []
    if seen.get("kind") == "batch":
        rows = [["終了コード", seen["exit"]], ["標準出力", f"{seen['stdout']['lines']} 行"]]
        rows += [["ファイル", f"{name}（{ref['lines']} 行）" if ref else f"{name}（作られない）"] for name, ref in seen["files"].items()]
    elif seen.get("kind") == "browser":
        rows = [["ステータス", seen["status"]], ["画面", f"{seen['title']}　{seen['path']}".strip()]]
        rows += [["表示 " + where, " / ".join(texts) or "（なし）"] for where, texts in seen["items"].items()]
        rows += [["ダイアログ", x] for x in seen["dialogs"]] + [["ダウンロード", x["name"]] for x in seen["downloads"]]
    else:
        for hop in seen["hops"]:
            title = _title(folder, hop["body"]) if "html" in hop["type"] else None
            rows.append(["ステータス", hop["status"]])
            rows += [["リダイレクト先", hop["location"]]] if hop["location"] else []
            rows += [["画面タイトル", title]] if title else []
            rows.append(["応答", f"{hop['type']}、{hop['body']['lines']} 行"])
            rows += [["Cookie", "、".join(c["name"] for c in hop["cookies"])]] if hop["cookies"] else []
    return [[k, _say(v)] for k, v in rows]


def _changes(data: dict | None) -> list[str]:
    if not data:
        return []
    old, new = (json.dumps(data[k], ensure_ascii=False, indent=1, sort_keys=True).splitlines() for k in ("before", "after"))
    lines = [x for x in list(difflib.unified_diff(old, new, n=0, lineterm=""))[2:] if not x.startswith("@@")]
    more = [f"… ほか {len(lines) - DATA_LINES} 行"] if len(lines) > DATA_LINES else []
    return lines[:DATA_LINES] + more or ["（変化なし）"]


def cases(home: Path, cfg: dict, g: dict, f: dict) -> dict:
    """The feature's scenarios as test cases: the steps and inputs of ``scenarios.json``, the results the legacy system
    gave (``baseline.json``), and how the new system compares. A baseline that does not hold expects nothing."""
    base = flow.folder(home, f["id"])
    doc = read(base / flow.SCENARIOS)
    if doc is None:
        return {"cases": []}
    items = observe.validate_scenarios(cfg, f, doc, require_all=False)  # their shape, and that no credential is in them
    before = read(base / flow.BASELINE)
    problem = flow.baseline_problem(home, g, f, before)
    observed = {} if problem else before["observed"]
    compared = not problem and flow.stage(home, cfg, g, f)["stage"] in ("decide", "done")
    different = {d["path"].split("/")[0] for d in read(base / flow.RESULT)["differences"]} if compared else set()
    rows = []
    for s in items:
        kind, seen, steps = s.get("kind", "http"), observed.get(s["id"]) or {}, []
        for step in s["steps"]:
            does, given = _step(kind, observe.with_scenario_defaults(s, step))
            got = (seen.get("steps") or {}).get(step["id"])
            steps.append({"id": step["id"], "does": does, "input": given, "expect": _expected(base / "observed", got) if got else []})
        rows.append({"id": s["id"], "kind": kind, "writes": s["writes"], "rules": s.get("rules", []), "steps": steps,
                     "data": _changes(seen.get("data")),
                     "state": ("different" if s["id"] in different else "same") if compared else "pending"})
    return {"cases": rows, **({"problem": problem} if problem else {})}


def write(home: Path, cfg: dict) -> dict:
    """Write the whole report anew. Returns where it is and what is in it."""
    require(inside(home, core.FEATURES).exists(), "機能一覧がまだありません。先に modernize-discover を実行してください。")
    out = inside(home, FOLDER)
    require(not out.exists() or inside(out, MARK).is_file(), f"{FOLDER} フォルダは、この報告書のものではありません。名前を変えるか、別の場所へ移してください。")
    g, doc = features.graph(home), features.load(home)
    docs = read(inside(home, sources.SOURCES / "documents.json")) or {}
    ctx = views.Context(g, doc, docs)
    overview = views.overview(ctx)
    areas = overview["areas"]
    names = {a["key"]: f"{n:03d}.html" for n, a in enumerate(areas, 1)}
    # the order of the 業務機能構成表: the next page is the next row
    rows = sorted(overview["features"], key=lambda r: (bool(r.get("unused")), names.get(r["area"], "~"), not r["sub"], r["sub"], r["id"]))
    ids = [core.identifier(r["id"]) for r in rows]
    tests = {fid: cases(home, cfg, g, ctx.by_id[fid]) for fid in ids}
    counts = {fid: len(t["cases"]) for fid, t in tests.items() if t["cases"]}
    head = {"system": cfg["system"], "time": datetime.now().strftime("%Y-%m-%d %H:%M"), "areaPages": names}

    for part in ("features", "areas"):  # pages of what is no longer there
        for path in inside(out, part).glob("*.html"):
            path.unlink()
    write_text(inside(out, MARK), "\n".join((LIVE / n).read_text(encoding="utf-8") for n in SCRIPTS))
    write_text(inside(out, ".gitignore"), "*\n")  # made again at any time, and it shows what the test system holds
    write_text(inside(out, "assets/style.css"), "".join((LIVE / n).read_text(encoding="utf-8") for n in ("style.css", "report.css")))
    write_text(inside(out, "assets/elk.js"), (LIVE / "vendor/elk.bundled.js").read_text(encoding="utf-8"))
    write_text(inside(out, "assets/overview.js"), f"const OVERVIEW = {_script(overview)};\n")
    for page, title in SYSTEM_PAGES.items():
        write_text(inside(out, page + ".html"), _page(f"{title} — {cfg['system']}", {**head, "root": "", "page": page, "cases": counts}, True))
    for a in areas:
        data = {**head, "root": "../", "page": "area", "area": a["key"], "cases": counts}
        write_text(inside(out, "areas/" + names[a["key"]]), _page(f"{a['name']} — {cfg['system']}", data, True))
    for before, fid, after in zip([None, *ids], ids, [*ids[1:], None]):
        shown = {**dashboard.feature_page(ctx, fid, docs), "tests": tests[fid]}
        data = {**head, "root": "../", "page": "feature", "data": shown, "prev": before, "next": after}
        write_text(inside(out, f"features/{fid}.html"), _page(f"{fid} {shown['name']} — {cfg['system']}", data, False))
    return {"index": (FOLDER / "index.html").as_posix(), "areas": len(areas), "features": len(ids), "cases": sum(counts.values())}
