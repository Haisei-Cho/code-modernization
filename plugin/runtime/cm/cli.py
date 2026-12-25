"""``cm``: the command line the skills call. Exit codes: 0 done; 1 nothing to do; 2 refused or invalid input; 3 no Python."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import uuid
from collections import Counter
from pathlib import Path

from . import areas, assess, dashboard, doctor, e2e, env, features, flow, harden, hooks, intake, merge, packs, progress, proof, project, quality, report, sheet, sources, status
from .core import CONFIG, EVIDENCE, FEATURES, STATE, Problem, event, inside, read, require, save, take_notes, write_text

JSON_FILE = "JSON file; --file=- reads standard input"  # not `--file -`: Windows PowerShell refuses a lone - after -File


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="cm", description="code-modernization runtime")
    cli.add_argument("--home", default=".", help="Home Repo (default: the current directory)")
    sub = cli.add_subparsers(dest="cmd", required=True)

    def add(name, help_text, handler, *, file=False, fid=False, **flags):
        p = sub.add_parser(name, help=help_text)
        if fid:
            p.add_argument("id")
        if file:
            p.add_argument("--file", required=True, help=JSON_FILE)
        for flag, text in flags.items():
            p.add_argument("--" + flag.replace("_", "-"), action="store_true", help=text)
        p.set_defaults(handler=handler)
        return p

    ini = sub.add_parser("init", help="record the person's answers: config, AGENTS.md, .gitignore (then check them)")
    ini.add_argument("--file", help=JSON_FILE)
    ini.add_argument("--draft", action="store_true", help="write nothing: what the folder suggests (with --file: what those answers give)")
    ini.set_defaults(handler=_init)
    pk = sub.add_parser("packs", help="technology packs")
    pk.add_argument("op", choices=["list", "active", "check"])
    pk.set_defaults(handler=_packs)
    add("detect", "run the active packs' read-only detectors on the legacy code", _detect)
    ev = add("evidence", "add an agent's findings as evidence (validated against the real files)", _evidence, file=True)
    ev.add_argument("op", choices=["add"])
    ev.add_argument("--component", required=True)
    ev.add_argument("--source", default="agent")
    g = sub.add_parser("guide", help="print the active packs' guidance for a phase")
    g.add_argument("phase", choices=list(packs.PHASES))
    g.set_defaults(handler=_guide)
    ft = sub.add_parser("features", help="the feature inventory")
    ft.add_argument("op", choices=["derive", "check", "show", "confirm", "order", "groups", "group", "areas", "roots", "brief", "export", "import"])
    ft.add_argument("--auto", action="store_true", help="confirm every proposed feature backed by document, code and running system")
    ft.add_argument("--ids", nargs="*", help="confirm these features")
    ft.add_argument("--id", help="show / brief: this feature only")
    ft.add_argument("--all", action="store_true", help=f"show / order: every feature (default: the first {SHOWN}); confirm: every proposal but the candidates for unused")
    ft.add_argument("--by", choices=features.BY, default="folder", help="groups: entries by the folder of their code or the first segment of their URL")
    ft.add_argument("--key", help="groups: the entries of this group only")
    ft.add_argument("--folder", help="roots: the files of this folder (and the folders in it) only")
    ft.add_argument("--file", help="group: how to put entries together (JSON; --file=- for stdin). export / import: the workbook "
                                   f"(default {INVENTORY_BOOK})")
    ft.add_argument("--json", action="store_true")
    ft.set_defaults(handler=_features)
    background = "start in a process of its own and return at once with the run's id; then `cm wait <ID>`"
    runs = [add("baseline", "run a feature's scenarios on the legacy system and fix the baseline", _baseline, fid=True,
                restart="take a new baseline (earlier comparisons become stale)", background=background)]
    add("migrate", "register the new code a feature was built in", _migrate, fid=True, file=True)
    runs.append(add("verify", "run the new system, compare with the baseline, then (nothing different) the tests and the canary",
                    _verify, fid=True, background=background, no_canary="this time, run the tests without the canary"))
    add("accept", "gate G3: accept differences, each with a reason", _accept, fid=True, file=True)
    so = sub.add_parser("sources", help="read the documents and crawl the running legacy system (2 of the 3 sources of the inventory)")
    so.add_argument("op", choices=["documents", "crawl", "all"])
    so.add_argument("--component")
    so.add_argument("--limit", type=int, default=200)
    so.set_defaults(handler=_sources)
    dr = sub.add_parser("doctor", help="preflight: is this machine and this configuration ready?")
    dr.add_argument("--run", action="store_true", help="also start each system, run reset, and stop it again")
    dr.add_argument("--reseal", action="store_true", help="accept the legacy code as it is now (a person's decision: the change was intended)")
    dr.set_defaults(handler=_doctor)
    add("assess", "size, entries, modules and hotspots of the system (analysis/assessment.json)", _assess)
    runs.append(add("probe", "compare old and new on inputs that were not in the baseline (the old system is the oracle)", _probe,
                    fid=True, file=True, background=background))
    for p in runs:
        p.add_argument("--run", help=argparse.SUPPRESS)  # set by --background for the process it starts
    wt = sub.add_parser("wait", help="wait for a run started with --background: its progress, then its output and exit code")
    wt.add_argument("id")
    wt.add_argument("--run", help="the run's id (default: the feature's latest run)")
    wt.add_argument("--timeout", type=float, default=540.0, help="seconds to wait (default 540); exit code 4 if it still runs")
    wt.set_defaults(handler=_wait)
    ee = sub.add_parser("e2e", help="write e2e/: the baselines as tests of the new system that run without the plugin")
    ee.add_argument("--ids", nargs="+", help="only these features (the cases of the others stay)")
    ee.set_defaults(handler=_e2e)
    add("proof", "recompute a feature's proof (PROVEN / PARTLY PROVEN / NOT PROVEN) from the files", _proof, fid=True)
    sv = sub.add_parser("serve", help="the live page: progress, proof and activity, refreshed every 2 seconds")
    sv.add_argument("--port", type=int, help="起動時の既定は 8765。停止時は最後に起動したポート")
    action = sv.add_mutually_exclusive_group()
    action.add_argument("--open", action="store_true", help="ブラウザで開く")
    action.add_argument("--stop", action="store_true", help="この作業フォルダのライブ画面を停止する")
    sv.set_defaults(handler=_serve)
    add("harden", "record hardening findings for a feature's new code", _harden, fid=True, file=True)
    hk = sub.add_parser("hook", help="entry point for the host's hooks")
    hk.add_argument("event", choices=hooks.EVENTS)
    hk.set_defaults(handler=_hook)
    add("status", "where things stand and the next command", _status, json="machine-readable output",
        full="every feature (and for --json the whole model)")
    gp = sub.add_parser("gaps", help="what the detectors and agents could not settle: counts by kind, or the gaps of one kind / path / feature")
    gp.add_argument("--kind", help="a kind's id (k-...) from the summary, or words of its text")
    gp.add_argument("--path", help="gaps that name this path (or any part of it)")
    gp.add_argument("--feature", help="gaps that name a file of this feature")
    gp.add_argument("--limit", type=int, default=50)
    gp.set_defaults(handler=_gaps)
    add("report", "rewrite REPORT.html", _report,
        features="also write report/: the inventory's 業務 deliverables and test cases as HTML, one page per feature")
    return cli


def data(path: str):
    result = json.load(sys.stdin) if path == "-" else read(Path(path).resolve())
    require(result is not None, f"入力 JSON がありません: {path}")
    return result


LIMIT = 8192  # bytes of one command's output: what an agent reads into its context
SHOWN = 20  # features listed when nothing asks for all of them
INVENTORY_BOOK = "analysis/inventory.xlsx"  # where the inventory is written to be answered in a spreadsheet
_OUT: dict = {"home": None, "cmd": "cm"}


def keep_full(text: str, suffix: str) -> str:
    """Save an output that is too long to print; returns where (Home-relative when the Home is set up)."""
    home = _OUT["home"]
    name = f"{_OUT['cmd'].replace(' ', '-')}{suffix}"
    if home is not None and inside(home, CONFIG).exists():
        path = inside(home, STATE / "out" / name)
        write_text(path, text)
        return path.relative_to(home).as_posix()
    path = Path(tempfile.gettempdir()) / f"cm-out-{name}"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _shrink(value, items: int, chars: int, where: str, omitted: dict):
    if isinstance(value, dict):
        return {k: _shrink(v, items, chars, f"{where}.{k}" if where else k, omitted) for k, v in value.items()}
    if isinstance(value, list):
        if len(value) > items:
            omitted[where or "items"] = omitted.get(where or "items", 0) + len(value) - items
        return [_shrink(v, items, chars, f"{where}[]", omitted) for v in value[:items]]
    if isinstance(value, str) and len(value) > chars:
        return value[:chars] + "…"
    return value


def fit(value, limit: int = LIMIT) -> str:
    """The JSON of ``value``; if longer than ``limit`` bytes, the whole of it is saved and what is printed keeps every
    key but shortens long lists and strings, and says what it left out (``truncated``). Always valid JSON."""
    text = json.dumps(value, ensure_ascii=False, indent=2)
    if len(text.encode("utf-8")) <= limit:
        return text
    where = keep_full(text, ".json")
    for items, chars in ((20, 400), (10, 200), (5, 120), (3, 80), (1, 40)):
        omitted: dict = {}
        small = _shrink(value, items, chars, "", omitted)
        note = {"full": where, "omitted": omitted, "note": "出力が長いため省略しました。全体は full のファイルにあります。"}
        small = {**small, "truncated": note} if isinstance(small, dict) else {"items": small, "truncated": note}
        shown = json.dumps(small, ensure_ascii=False, indent=2)
        if len(shown.encode("utf-8")) <= limit:
            return shown
    return json.dumps({"truncated": {"full": where, "note": "出力が長いため省略しました。全体は full のファイルにあります。"}}, ensure_ascii=False)


def out(value) -> None:
    print(fit(value))


def say(text: str, limit: int = LIMIT) -> None:
    """Text output, cut at a line when it is longer than ``limit`` bytes (the whole of it is saved)."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        print(text)
        return
    where = keep_full(text, ".txt")
    head = raw[:limit - 200].decode("utf-8", "ignore")
    head = head[:head.rfind("\n")] if "\n" in head else head
    print(head + f"\n…（長いため省略しました。全文: {where}）")


_REMEMBERED: dict = {}


def refresh(home: Path) -> None:
    if status.refresh(home):
        _REMEMBERED[home] = True


def _init(home, a):
    if a.draft:
        out(intake.draft(home, data(a.file) if a.file else None))
        return 0
    require(a.file, "--file（回答の JSON）か --draft を指定してください。")
    cfg = project.init(home, data(a.file))
    active = packs.resolve(home, cfg)
    cfg = project.init(home, {}, active)  # second pass: AGENTS.md lists the packs that the files now match
    answered = {(x["pack"], x["question"]) for x in cfg.get("packAnswers", [])}
    questions = {p["id"]: [q for q in p.get("questions", []) if (p["id"], q) not in answered] for p in active}
    checked = doctor.run(home, cfg, seal=False)
    out({"system": cfg["system"], "files": ["AGENTS.md", ".gitignore", str(CONFIG)], "activePacks": [p["id"] for p in active],
         "morePacksQuestions": {k: v for k, v in questions.items() if v}, "doctor": checked})


def _packs(home, a):
    if a.op == "check":
        problems = packs.check(home)
        for p in problems:
            print(p, file=sys.stderr)
        if problems:
            return 2
        print(f"パックに問題はありません（{len(packs.catalog(home))} 件）。")
        return 0
    if a.op == "list":
        out([{k: p[k] for k in ("id", "version", "side", "title", "builtin")} for p in packs.catalog(home).values()])
    else:
        out([{k: p[k] for k in ("id", "title", "reason", "components")} for p in packs.resolve(home, project.load(home))])
    return 0


def _detect(home, a):
    cfg = project.load(home)
    count = {"entries": 0, "edges": 0, "rejected": 0}
    gaps: list[str] = []
    stats: dict[str, dict] = {}
    ran = 0
    jobs = [(pack, cid) for pack in packs.resolve(home, cfg) if pack["side"] == "legacy" and (pack.get("tools") or {}).get("detect")
            for cid in pack["components"]]
    for n, (pack, cid) in enumerate(jobs, 1):
        progress.step("detect", f"検出（{pack['id']} / {cid}）", n, len(jobs))
        result = packs.run_detect(home, cfg, pack, project.component(cfg, cid))
        save(inside(home, EVIDENCE / f"detect-{cid}-{pack['id']}.json"), result)
        ran += 1
        count["entries"] += len(result["entries"])
        count["edges"] += len(result["edges"])
        count["rejected"] += len(result["rejected"])
        if result.get("views"):
            count["views"] = count.get("views", 0) + len(result["views"])
        gaps += result["gaps"]
        if result.get("stats"):
            stats[f"{pack['id']}:{cid}"] = result["stats"]
    require(ran, "実行できる検出スクリプトがありません。有効なパックを確認してください（cm packs active）。")
    refresh(home)
    # the gaps by kind, a few of each: an agent reads the ones it is given with `cm gaps --kind`, not all of them here
    out({**count, "gaps": {**features.gap_summary(sorted(set(gaps))), "more": "cm gaps --kind <kind>"},
         **({"stats": stats} if stats else {}), "map": features.health(features.graph(home))})


def _evidence(home, a):
    require(not a.source.startswith("pack:"), "出典 pack: は検出スクリプト（cm detect）の結果のためのものです。--source には agent の名前などを指定してください。")
    cfg = project.load(home)
    result = packs.normalise(home, project.component(cfg, a.component, "legacy"), data(a.file), source=a.source)
    save(inside(home, EVIDENCE / f"agent-{uuid.uuid4().hex[:10]}.json"), result)
    refresh(home)
    out({"entries": len(result["entries"]), "edges": len(result["edges"]), "rules": len(result["rules"]),
         **{k: len(result[k]) for k in ("interceptors", "explained", "views", "labels") if result[k]}, "gaps": result["gaps"],
         "rejected": result["rejected"], "map": features.health(features.graph(home))})


def _guide(home, a):
    cfg = project.load(home)
    active = packs.resolve(home, cfg)
    if not active:
        print("有効なパックはありません。技術固有のガイドなしで進めます。新しい技術のパックは /code-modernization:create-pack で作成できます。")
        return 0
    for p in active:
        rel = (p.get("phases") or {}).get(a.phase)
        print(f"\n# パック: {p['title']}（{p['id']} {p['version']}、対象: {', '.join(p['components']) or '組み合わせ'}）\n")
        print((p["folder"] / rel).read_text(encoding="utf-8") if rel else f"（{a.phase} のガイドはありません）")
    return 0


def _features(home, a):
    cfg = project.load(home)
    if a.op == "derive":
        require(not inside(home, "analysis/features.json").exists(), "機能一覧はすでにあります。上書きはしません。")
        doc = features.derive(home, cfg["system"])
        features.save_doc(home, doc)
        refresh(home)
        put = doc.get("together") or {}
        print(f"機能の案を {len(doc['features']) - put.get('unused', 0)} 件作成しました"
              + (f"（ほかに、未使用の候補 {put['unused']} 件）" if put.get("unused") else "") + "。入口は、開く・呼ぶ関係からまとめてあります。")
        done = "、".join(f"{merge.KINDS[k]} {put[k]}" for k in merge.KINDS if put.get(k))
        if done:
            print(f"ほかの機能の一部にした入口のまとまり: {done}。機能ごとの内訳と理由は parts にあります。")
        if put.get("unused"):
            print("未使用の候補は、開くリンクも名前もほかのコードにない画面です。一覧の最後に分けてあります。使っていなければ除外してください。")
        named = Counter((f.get("named") or {}).get("by", "entry") for f in doc["features"])
        print("名前の出典: " + "、".join(f"{NAMED_BY[k]} {named[k]}" for k in NAMED_BY if named[k])
              + f"。根拠がそろった案 {sum(1 for f in doc['features'] if features.settled(f))} 件、"
              f"人の確認が必要な案 {sum(1 for f in features.pending_review(doc) if not f.get('unused'))} 件。")
        shown = [f for f in doc["features"] if f.get("area") and not f.get("unused")]
        placed = Counter(f["area"]["by"] for f in shown)
        print(f"業務（大分類）{len({f['area']['key'] for f in shown})} 件に分けました（"
              + "、".join(f"{areas.WORDS[k]} {placed[k]}" for k in areas.WORDS if placed[k]) + "）"
              + "。")
        found = read(inside(home, "analysis/sources/discrepancies.json")) or {}
        how = {"url": "URL", "id": "ID・コード", "name": "名前", "title": "画面のタイトル"}
        for file, d in (found.get("documents") or {}).items():
            print(f"資料 {file}: {d['rows']} 行のうち {d['matched']} 行が入口と対応（{round(d['rate'] * 100)}%"
                  + "".join(f"、{how[k]} {v}" for k, v in d["by"].items()) + "）"
                  + (f"。1 行が複数の機能の案に対応: {d['rowsToSeveral']} 行" if d["rowsToSeveral"] else "")
                  + (f"。1 つの案に同じ資料の複数の行: {d['severalToOne']} 件" if d["severalToOne"] else "")
                  + (f"。ほかの行をまとめるだけの行（メニューの階層）: {d['folders']} 行" if d.get("folders") else "") + "。")
        gaps = found.get("gaps", [])
        for g in gaps[:10]:
            print("食い違い: " + g)
        if len(gaps) > 10:
            print(f"食い違いはほかに {len(gaps) - 10} 件あります（analysis/sources/discrepancies.json）。")
        return 0
    if a.op == "groups":  # also before there is an inventory: it is how the code is split between the analysts
        g = features.graph(home)
        doc = features.load(home) if inside(home, FEATURES).exists() else {"features": []}
        found = features.groups(g, doc, a.by)
        if a.key:
            one = next((r for r in found if r["key"] == a.key), None)
            require(one, f"そのまとまりはありません: {a.key}（`cm features groups --by {a.by}` で一覧を確認してください）")
            out({"key": one["key"], "entries": [{"id": i, "name": n} for i, n in zip(one["entries"], one["names"])],
                 "features": one["features"], "gaps": one["gaps"]})
            return 0
        rows = [{"key": r["key"], "entries": len(r["entries"]), "examples": r["names"][:3], "features": len(r["features"]),
                 "gaps": r["gaps"]} for r in found]
        out({"by": a.by, "groups": len(rows), "entries": len(g["entries"]), "list": rows if a.all else rows[:SHOWN],
             **({"more": len(rows) - SHOWN} if len(rows) > SHOWN and not a.all else {}),
             "next": "cm features groups --key <key> で入口の一覧、まとめたら cm features group --file <JSON>"})
        return 0
    if a.op == "roots":  # also before there is an inventory: missed entries are looked for before the inventory is made
        _roots(features.graph(home), a)
        return 0
    if a.op == "group":
        require(a.file, "--file（まとめ方の JSON）を指定してください。")
        changed = features.group_saved(home, data(a.file))
        refresh(home)
        out(changed)
        return 0
    if a.op == "areas":  # without --file: work the 業務 out again; with: rename and move as the file says
        changed = features.areas_saved(home, data(a.file) if a.file else None)
        refresh(home)
        out(changed)
        return 0
    if a.op in ("export", "import"):
        book = Path(a.file) if a.file else inside(home, INVENTORY_BOOK)
        if a.op == "export":
            done = sheet.export(home, book)
            out({**done, "next": "色の付いた列に記入してもらい、cm features import --file <ブック> で取り込む"})
            return 0
        done = sheet.apply(home, book)
        refresh(home)
        out(done)
        return 0
    if a.op == "confirm":
        require(a.ids or a.auto or a.all, "--auto（根拠がそろった案）、--ids（指定した案）、--all（未使用の候補を除くすべて）のどれかを指定してください。")
        done = features.confirm_saved(home, a.ids, a.auto, a.all)
        refresh(home)
        out(done)
        return 0
    doc = features.load(home)
    g = features.graph(home)
    if a.op == "check":
        problems = features.check(home, doc, g)
        for p in problems[:20]:
            print(p, file=sys.stderr)
        if len(problems) > 20:
            print(f"ほかに {len(problems) - 20} 件あります。", file=sys.stderr)
        if problems:
            return 2
        print(f"機能一覧に問題はありません（機能 {len(doc['features'])} 件）。")
        r = features.roots(g)
        if r["open"]:
            print(f"入口から届かず、説明もないコードがあります: ファイル {len(r['open'])} 件、依存関係 {r['openEdges']} 件"
                  f"（入口から届かない依存関係 {r['unreachedEdges']} 件のうち）"
                  + (f"。そのうち直接開けるページ {len(r['views'])} 件" if r["views"] else "")
                  + "。漏れた入口かもしれません: cm features roots")
        return 0
    if a.op == "brief":
        out(_brief(home, g, doc, a.id))
        return 0
    if a.op == "order":
        steps = features.order(g, doc)
        out(steps if a.all else steps[:SHOWN])
        if len(steps) > SHOWN and not a.all:
            print(f"ほかに {len(steps) - SHOWN} 件あります（すべて: --all）。", file=sys.stderr)
        return 0
    chosen = doc["features"]
    if a.id:
        chosen = [f for f in chosen if f["id"] == a.id]
        require(chosen, f"機能が見つかりません: {a.id}")
    elif not a.all:
        chosen = chosen[:SHOWN]
    shared = features.shared(g, doc)
    rows = []
    for f in chosen:
        need = features.needs(g, f)
        rows.append({**f, **need, "shared": [m for m in need["modules"] if m in shared],
                     "transitions": features.destinations(g, doc, need["transitions"])})
    mine = {m for r in rows for m in r["shared"]}
    rest = len(doc["features"]) - len(chosen)
    if a.json:
        out({"features": rows, "shared": {m: ids for m, ids in shared.items() if m in mine},
             **features.left(doc), **({"more": rest} if rest else {})})
    else:
        lines = []
        for r in rows:
            only = len(r["agentOnly"]["modules"])
            lines.append(f"{r['id']} [{r['status']}/{r['evidence']}] {r['name']} — モジュール {len(r['modules'])}"
                         + (f"（agent の報告だけによるもの {only}）" if only else "") + f"、共有 {len(r['shared'])}"
                         + (f"、遷移先 {len(r['transitions'])}" if r["transitions"] else ""))
        if rest:
            lines.append(f"ほかに {rest} 件あります（すべて: --all、1 件: --id <ID>）。")
        say("\n".join(lines))
    return 0


NAMED_BY = {"document": "機能一覧の行", "link": "リンクの文字", "title": "画面のタイトル", "comment": "コードのコメント",
            "table": "画面をまとめる表やフォルダ", "agent": "AI の提案", "given": "まとめたときの名前", "entry": "URL・コード上の名前だけ"}
BRIEF_FILES = 40  # files of a proposal an agent is pointed at: the ones nearest its entries


def _brief(home, g: dict, doc: dict, fid: str | None) -> dict:
    """What an analyst agent needs to describe a proposal for the person at G2, and nothing more: what the code already
    says (name and where it comes from, screens, operations, data with CRUD, comments), what is asked, and the files
    nearest its entries. Without an ID: the proposals a person will look at that have no description yet."""
    from . import describe

    if not fid:
        pending = [f for f in features.pending_review(doc) if not f.get("unused")]  # nobody describes a screen that is not used
        said = {x["module"] for x in g.get("labels", []) if x["kind"] == "summary" and x.get("module")}
        bare = [f for f in pending if not any(g["entries"].get(i, {}).get("module") in said for i in f.get("entries", []))]
        return {"needDescription": len(bare), "review": len(pending),
                "list": [{"id": f["id"], "name": f["name"], "named": (f.get("named") or {}).get("by", "entry"), "entries": len(f["entries"]),
                          **({"asks": sorted({x["kind"] for x in f["asks"]})} if f.get("asks") else {})} for f in bare][:SHOWN],
                **({"more": len(bare) - SHOWN} if len(bare) > SHOWN else {}),
                "next": "cm features brief --id <ID> を legacy-analyst に渡し、説明（summary）・名前の提案（name）・質問（question）を報告させる"}
    d = dashboard.proposal_detail(g, doc, fid, read(inside(home, "analysis/sources/documents.json")) or {})
    require(d, f"機能が見つかりません: {fid}")
    comments = [{"text": x["text"], "at": describe.where(x)} for i in doc_entries(doc, fid) if i in g["entries"]
                for x in describe.texts(g, i).get("comment", [])][:20]
    return {"id": d["id"], "name": d["name"], "named": d["named"], "asks": d["asks"], "notes": d["notes"],
            "entries": [{k: e[k] for k in ("id", "name", "module", "path", "line", "words", "crud") if k in e} for e in d["entries"]],
            "screens": d["screens"], "tables": d["tables"], "comments": comments, "rules": d["rules"][:20],
            "files": [x["path"] for x in sorted(d["files"], key=lambda x: (x["layer"] is None, x["layer"] or 0))][:BRIEF_FILES],
            "fileCount": d["fileCount"],
            "report": "labels に、入口の module を付けて書く: summary（この機能が利用者に何をするか、2〜3 文）、"
                      "name（named.by が entry・link・comment のときだけ。利用者の言葉の機能名）、question（コードから決められず、人に聞くこと）。"
                      "path と line は根拠の行。"}


def doc_entries(doc: dict, fid: str) -> list[str]:
    return next((f.get("entries", []) for f in doc["features"] if f.get("id") == fid), [])


def _roots(g: dict, a) -> None:
    r = features.roots(g)
    summary = {"unreachedEdges": r["unreachedEdges"], "openEdges": r["openEdges"], "openFiles": len(r["open"]),
               **({"openViews": len(r["views"])} if r["views"] else {}),
               "explainedFiles": sum(1 for x in r["groups"] if "explained" in x),
               "small": sum(1 for x in r["groups"] if "explained" not in x and x["weight"] < features.ROOT_WEIGHT and not x.get("views"))}
    if a.folder:
        folder = a.folder.replace("\\", "/").strip("/")
        views = set(r["views"])
        files = sorted((x for x in r["groups"] if x["file"].startswith(folder + "/") or x["file"] == folder),
                       key=lambda x: not x.get("views"))  # the pages first: each may be a missed entry, whatever its weight
        require(files, f"そのフォルダに、入口から届かないコードはありません: {a.folder}")
        rows = [{"file": x["file"], "weight": x["weight"], "starts": x["starts"][:5] + ([f"ほか {len(x['starts']) - 5} 件"] if len(x["starts"]) > 5 else []),
                 **{k: x[k] for k in ("views", "partly", "explained") if k in x},
                 **({"namedIn": g["views"][x["file"]]["namedIn"]} if x["file"] in views and g["views"][x["file"]].get("namedIn") else {})}
                for x in files]
        out({**summary, "folder": folder, "files": rows if a.all else rows[:SHOWN],
             **({"more": len(rows) - SHOWN} if len(rows) > SHOWN and not a.all else {})})
        return
    rows, pages = r["folders"], r["viewFolders"]
    out({**summary, **({"viewFolders": pages if a.all else pages[:SHOWN]} if pages else {}),
         "folders": rows if a.all else rows[:SHOWN], **({"more": len(rows) - SHOWN} if len(rows) > SHOWN and not a.all else {}),
         "next": ("viewFolders は、直接開けるのにどの入口からも届かないページです（重みが小さくても漏れた画面の可能性が高いので先に調べる）。"
                  if pages else "")
                 + "cm features roots --folder <folder> でファイルごとの起点。入口なら entries、呼び出し元があれば edges、"
                 "動かないコードや地図でたどれない呼び出しなら explained を証拠として登録してください。"})


def _background(home, a, args: list[str]):
    project.load(home)  # a missing or broken configuration is said here, not in a process nobody watches
    out(progress.spawn(home, a.cmd, a.id, args))
    return 0


def _baseline(home, a):
    if a.background:
        return _background(home, a, ["--restart"] if a.restart else [])
    record = flow.baseline(home, project.load(home), a.id, a.restart)
    refresh(home)
    progress.summary("確定" if record["usable"] else f"揺れ {len(record['drift'])} 件")
    out({"feature": a.id, "usable": record["usable"], "drift": record["drift"]})
    return 0 if record["usable"] else 1


def _migrate(home, a):
    record = flow.migrate(home, project.load(home), a.id, data(a.file))
    out(record)
    refresh(home)
    return 1 if record["unlisted"] else 0


def _verify(home, a):
    if a.background:
        return _background(home, a, ["--no-canary"] if a.no_canary else [])
    result = flow.verify(home, project.load(home), a.id, canary=not a.no_canary)
    refresh(home)
    n = len(result["differences"])
    progress.summary("PASS" if not n else f"DIFFERENCES {n}" + ("（受け入れ済み）" if result.get("accepted") else ""))
    out({k: result[k] for k in ("feature", "verdict", "accepted", "testsSkipped", "tests", "warnings", "differences") if k in result})
    return 0 if result["verdict"] == "PASS" or result.get("accepted") else 1


def _accept(home, a):
    out(flow.accept(home, a.id, data(a.file), project.load(home)))
    refresh(home)


def _sources(home, a):
    cfg = project.load(home)
    result = {}
    if a.op in ("documents", "all"):
        d = sources.save_documents(home, cfg)
        result["documents"] = {"candidates": len(d["candidates"]), "gaps": d["gaps"]}
    if a.op in ("crawl", "all"):
        c = sources.crawl(home, cfg, a.component, a.limit)
        result["crawl"] = {"pages": len(c["pages"]), "skipped": len(c["skipped"]), "gaps": c["gaps"]}
    out(result)


def _harden(home, a):
    rec = harden.record(home, a.id, data(a.file))
    refresh(home)
    out({"feature": a.id, **harden.state(home, a.id), "findings": len(rec["findings"])})
    return 0 if harden.state(home, a.id)["state"] == "clean" else 1


def _hook(home, a):
    """Never fails and never blocks: a hook that breaks must not stop the agent (run.py comes to hooks.main directly)."""
    return hooks.main(a.event, home)


def _doctor(home, a):
    result = doctor.run(home, project.load(home), a.run, a.reseal)
    refresh(home)
    out(result)
    return 0 if result["ok"] else 1


def _assess(home, a):
    data = assess.assess(home, project.load(home))
    out({k: data[k] for k in ("components", "entries", "modules", "rules", "edges", "hotspots", "shared")})


def _probe(home, a):
    if a.background:
        require(a.file != "-", "--background では --file にファイルを指定してください（標準入力は使えません）。")
        return _background(home, a, ["--file", str(Path(a.file).resolve())])
    cfg = project.load(home)
    record = proof.probe(home, cfg, a.id, data(a.file))
    proof.refresh(home, cfg, a.id)
    refresh(home)
    from .core import note
    note(f"{a.id}: 新しい入力で {record['steps']} ステップ、差異 {len(record['differences'])} 件")
    progress.summary(f"{record['steps']} ステップ、差異 {len(record['differences'])} 件")
    out({"feature": a.id, "steps": record["steps"], "differences": record["differences"], "needs": proof.PROBE_MIN})
    return 0 if not record["differences"] else 1


def _proof(home, a):
    record = proof.refresh(home, project.load(home), a.id)
    require(record, f"{a.id}: 比較結果がありません。先に `cm verify` を実行してください。")
    refresh(home)
    out({"feature": a.id, "verdict": record["verdict"], "checks": [{k: c[k] for k in ("name", "status", "detail", "hint") if k in c} for c in record["checks"]]})
    return 0 if record["verdict"] == "PROVEN" else 1


def _e2e(home, a):
    done = e2e.export(home, project.load(home), a.ids)
    from .core import note
    note(f"E2E テストを作成: {done['features']} 機能、シナリオ {sum(done['scenarios'].values())} 件")
    out(done)
    return 0


def _wait(home, a):
    return progress.wait(home, a.id, a.run, a.timeout)


def _serve(home, a):
    if a.stop:
        dashboard.stop(home, a.port)
    else:
        dashboard.serve(home, a.port if a.port is not None else 8765, a.open)


def _status(home, a):
    model = status.model(home)
    if inside(home, CONFIG).exists():
        status.remember(home, model)
    if a.json:
        out(model if a.full else status.brief(model))
        return 0
    brief = status.brief(model)
    lines = [f"システム: {model['system'] or '未設定'}", f"次の操作: {model['next']['command']}", model["next"]["reason"]]
    counts = model.get("counts") or model.get("inventory") or {}
    if model.get("inventory"):
        lines.append(f"機能 {counts['features']} 件（未確定 {counts['proposed']}、確認が必要 {counts['review']}）、"
                     f"問題 {counts['problems']} 件、調査の gaps {counts['gaps']} 件（`cm gaps`）")
    elif counts.get("stages") is not None:
        by_stage = "、".join(f"{status.LABEL[k]} {v}" for k, v in counts["stages"].items() if v)
        lines.append(f"完了 {counts['done']} / {counts['total']}（証明済み {counts['proven']}）。段階ごと: {by_stage}")
    current = brief.get("current") or {}
    for t in current.get("todo", [])[:3]:
        lines.append(f"  不足: {t}")
    for p in current.get("problems", []):
        lines.append(f"  問題: {p}")
    for r in model.get("running", []):
        lines.append(f"実行中: {r['text']}（`cm wait {r['feature']}` で待てます）" if r.get("feature") else f"実行中: {r['text']}")
    if a.full:
        lines += [f"  {r['id']} {status.LABEL[r['stage']]}: {r['name']}（{r['detail']}）" for r in model["features"]]
    elif model["features"]:
        lines.append("機能ごとの一覧: cm status --full")
    say("\n".join(lines))
    return 0


def _gaps(home, a):
    g = features.graph(home)
    feature = None
    if a.feature:
        feature = next((f for f in features.load(home)["features"] if f["id"] == a.feature), None)
        require(feature, f"機能が見つかりません: {a.feature}")
    if not (a.kind or a.path or feature):
        out(features.gap_summary(g["gaps"]))
        return 0
    found = features.gaps_of(g, a.kind, a.path, feature)
    limit = max(1, a.limit)
    out({"total": len(found), "gaps": found[:limit], **({"more": len(found) - limit} if len(found) > limit else {})})
    return 0


def _report(home, a):
    print(status.report(home, status.model(home)))
    if a.features:
        out(report.write(home, project.load(home)))


QUIET = {"status", "report", "packs", "guide", "serve", "hook", "wait", "gaps"}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    home = Path(args.home).resolve()
    started = time.monotonic()
    code, error, began = 0, None, False
    own = getattr(args, "run", None) if args.cmd in progress.BACKGROUND else None  # set in the process --background started
    later = getattr(args, "background", False)  # this process only starts the run
    tracked = args.cmd in progress.TRACKED and not later
    _OUT.update(home=home, cmd=args.cmd + (f" {args.op}" if isinstance(getattr(args, "op", None), str) else ""))
    try:
        require(home.is_dir(), f"作業フォルダがありません: {home}")
        env.load(home)
        quality.recover(home, own)  # a canary interrupted half-way left a changed file: put it back first
        if args.cmd in progress.EXCLUSIVE and not later:
            progress.ensure_idle(home, own)
        if tracked and inside(home, CONFIG).exists():
            progress.begin(home, args.cmd, getattr(args, "id", None), own)
            began = True
        code = args.handler(home, args) or 0
    except Problem as exc:
        print(str(exc), file=sys.stderr)
        code, error = 2, str(exc)
    except BaseException as exc:  # the run's record must still say that it ended, and how
        if began:
            progress.finish(130 if isinstance(exc, KeyboardInterrupt) else 2, f"予期しないエラー: {exc!r}")
        raise
    if args.cmd not in QUIET and not later and not _REMEMBERED.pop(home, False) and home.is_dir() and inside(home, CONFIG).exists():
        try:  # the next step, for the hooks: worked out once here, read by them in a few milliseconds
            status.remember(home, status.model(home))
        except (Problem, OSError):
            pass
    if args.cmd not in QUIET and home.is_dir() and inside(home, CONFIG).exists():
        sub = getattr(args, "op", None)
        run = progress.current() if began else None
        event(home, cmd=args.cmd + (f" {sub}" if sub else ""), id=getattr(args, "id", None), code=code,
              ms=int((time.monotonic() - started) * 1000), note=take_notes() or None, error=error,
              **({"run": run.id} if run else {}))
    else:
        take_notes()
    if began:  # only the run this command began: not one that a caller in the same process is recording
        progress.finish(code, error)
    return code
