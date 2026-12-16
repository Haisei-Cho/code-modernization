"""``cm``: the command line the skills call. Exit codes: 0 done; 1 nothing to do; 2 refused or invalid input; 3 no Python."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import time

from . import assess, dashboard, doctor, env, features, flow, harden, hook, intake, packs, proof, project, quality, sources, status
from .core import CONFIG, EVIDENCE, Problem, event, inside, read, require, save, take_notes


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="cm", description="code-modernization runtime")
    cli.add_argument("--home", default=".", help="Home Repo (default: the current directory)")
    sub = cli.add_subparsers(dest="cmd", required=True)

    def add(name, help_text, handler, *, file=False, fid=False, **flags):
        p = sub.add_parser(name, help=help_text)
        if fid:
            p.add_argument("id")
        if file:
            p.add_argument("--file", required=True, help="JSON file, or - for standard input")
        for flag, text in flags.items():
            p.add_argument("--" + flag.replace("_", "-"), action="store_true", help=text)
        p.set_defaults(handler=handler)
        return p

    ini = sub.add_parser("init", help="record the person's answers: config, AGENTS.md, .gitignore (then check them)")
    ini.add_argument("--file", help="JSON file, or - for standard input")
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
    ft.add_argument("op", choices=["derive", "check", "show", "confirm", "order"])
    ft.add_argument("--auto", action="store_true", help="confirm every proposed feature backed by document, code and running system")
    ft.add_argument("--ids", nargs="*", help="confirm these features")
    ft.add_argument("--json", action="store_true")
    ft.set_defaults(handler=_features)
    add("baseline", "run a feature's scenarios on the legacy system and fix the baseline", _baseline, fid=True,
        restart="take a new baseline (earlier comparisons become stale)")
    add("migrate", "register the new code a feature was built in", _migrate, fid=True, file=True)
    add("verify", "run the new system and compare with the baseline", _verify, fid=True)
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
    add("probe", "compare old and new on inputs that were not in the baseline (the old system is the oracle)", _probe, fid=True, file=True)
    add("proof", "recompute a feature's proof (PROVEN / PARTLY PROVEN / NOT PROVEN) from the files", _proof, fid=True)
    sv = sub.add_parser("serve", help="the live page: progress, proof and activity, refreshed every 2 seconds")
    sv.add_argument("--port", type=int, help="起動時の既定は 8765。停止時は最後に起動したポート")
    action = sv.add_mutually_exclusive_group()
    action.add_argument("--open", action="store_true", help="ブラウザで開く")
    action.add_argument("--stop", action="store_true", help="この作業フォルダのライブ画面を停止する")
    sv.set_defaults(handler=_serve)
    add("harden", "record hardening findings for a feature's new code", _harden, fid=True, file=True)
    hk = sub.add_parser("hook", help="entry point for the host's hooks")
    hk.add_argument("event", choices=["subagent-stop"])
    hk.set_defaults(handler=_hook)
    add("status", "where things stand and the next command", _status, json="machine-readable output")
    add("report", "rewrite REPORT.html", _report)
    return cli


def data(path: str):
    result = json.load(sys.stdin) if path == "-" else read(Path(path).resolve())
    require(result is not None, f"入力 JSON がありません: {path}")
    return result


def out(value) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def refresh(home: Path) -> None:
    if inside(home, CONFIG).exists():
        status.report(home, status.model(home))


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
    for pack in packs.resolve(home, cfg):
        if pack["side"] != "legacy" or not (pack.get("tools") or {}).get("detect"):
            continue
        for cid in pack["components"]:
            result = packs.run_detect(home, cfg, pack, project.component(cfg, cid))
            save(inside(home, EVIDENCE / f"detect-{cid}-{pack['id']}.json"), result)
            ran += 1
            count["entries"] += len(result["entries"])
            count["edges"] += len(result["edges"])
            count["rejected"] += len(result["rejected"])
            gaps += result["gaps"]
            if result.get("stats"):
                stats[f"{pack['id']}:{cid}"] = result["stats"]
    require(ran, "実行できる検出スクリプトがありません。有効なパックを確認してください（cm packs active）。")
    refresh(home)
    out({**count, "gaps": sorted(set(gaps)), **({"stats": stats} if stats else {}), "map": features.health(features.graph(home))})


def _evidence(home, a):
    require(not a.source.startswith("pack:"), "出典 pack: は検出スクリプト（cm detect）の結果のためのものです。--source には agent の名前などを指定してください。")
    cfg = project.load(home)
    result = packs.normalise(home, project.component(cfg, a.component, "legacy"), data(a.file), source=a.source)
    save(inside(home, EVIDENCE / f"agent-{uuid.uuid4().hex[:10]}.json"), result)
    refresh(home)
    out({"entries": len(result["entries"]), "edges": len(result["edges"]), "rules": len(result["rules"]), "gaps": result["gaps"],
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
        print(f"機能の案を {len(doc['features'])} 件作成しました。利用者の目的ごとにまとめて名前を付け、evidence を設定してください。")
        gaps = (read(inside(home, "analysis/sources/discrepancies.json")) or {}).get("gaps", [])
        for g in gaps[:30]:
            print("食い違い: " + g)
        return 0
    doc = features.load(home)
    g = features.graph(home)
    if a.op == "check":
        problems = features.check(home, doc)
        for p in problems[:50]:
            print(p, file=sys.stderr)
        if problems:
            return 2
        print(f"機能一覧に問題はありません（機能 {len(doc['features'])} 件）。")
        return 0
    if a.op == "confirm":
        problems = features.check(home, doc)
        require(not problems, "機能一覧に問題があるため確定できません: " + (problems[0] if problems else ""))
        done = features.confirm(doc, a.ids, a.auto)
        features.save_doc(home, doc)
        refresh(home)
        out({"confirmed": done, "needsReview": [f["id"] for f in features.pending_review(doc)]})
        return 0
    if a.op == "order":
        out(features.order(g, doc))
        return 0
    shared = features.shared(g, doc)
    rows = [{**f, **features.needs(g, f), "shared": [m for m in features.needs(g, f)["modules"] if m in shared]} for f in doc["features"]]
    if a.json:
        out({"features": rows, "shared": shared, "needsReview": [f["id"] for f in features.pending_review(doc)]})
    else:
        for r in rows:
            only = len(r["agentOnly"]["modules"])
            print(f"{r['id']} [{r['status']}/{r['evidence']}] {r['name']} — モジュール {len(r['modules'])}"
                  + (f"（agent の報告だけによるもの {only}）" if only else "") + f"、共有 {len(r['shared'])}")
    return 0


def _baseline(home, a):
    record = flow.baseline(home, project.load(home), a.id, a.restart)
    refresh(home)
    out({"feature": a.id, "usable": record["usable"], "drift": record["drift"]})
    return 0 if record["usable"] else 1


def _migrate(home, a):
    record = flow.migrate(home, project.load(home), a.id, data(a.file))
    out(record)
    refresh(home)
    return 1 if record["unlisted"] else 0


def _verify(home, a):
    result = flow.verify(home, project.load(home), a.id)
    refresh(home)
    out({k: result[k] for k in ("feature", "verdict", "tests", "warnings", "differences")})
    return 0 if result["verdict"] == "PASS" else 1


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
    """Never fails and never blocks: a hook that breaks must not stop the agent."""
    try:
        payload = json.load(sys.stdin)
        cwd = Path(payload.get("cwd") or home)
        line = hook.subagent_stop(cwd if (cwd / CONFIG).is_file() else home, payload)
    except (ValueError, OSError, Problem, AttributeError, TypeError):
        return 0
    if line:
        print(json.dumps({"decision": "allow", "reason": line}, ensure_ascii=False))
    return 0


def _doctor(home, a):
    result = doctor.run(home, project.load(home), a.run, a.reseal)
    refresh(home)
    out(result)
    return 0 if result["ok"] else 1


def _assess(home, a):
    data = assess.assess(home, project.load(home))
    out({k: data[k] for k in ("components", "entries", "modules", "rules", "edges", "hotspots", "shared")})


def _probe(home, a):
    cfg = project.load(home)
    record = proof.probe(home, cfg, a.id, data(a.file))
    proof.refresh(home, cfg, a.id)
    refresh(home)
    from .core import note
    note(f"{a.id}: 新しい入力で {record['steps']} ステップ、差異 {len(record['differences'])} 件")
    out({"feature": a.id, "steps": record["steps"], "differences": record["differences"], "needs": proof.PROBE_MIN})
    return 0 if not record["differences"] else 1


def _proof(home, a):
    record = proof.refresh(home, project.load(home), a.id)
    require(record, f"{a.id}: 比較結果がありません。先に `cm verify` を実行してください。")
    refresh(home)
    out({"feature": a.id, "verdict": record["verdict"], "checks": [{k: c[k] for k in ("name", "status", "detail", "hint") if k in c} for c in record["checks"]]})
    return 0 if record["verdict"] == "PROVEN" else 1


def _serve(home, a):
    if a.stop:
        dashboard.stop(home, a.port)
    else:
        dashboard.serve(home, a.port if a.port is not None else 8765, a.open)


def _status(home, a):
    model = status.model(home)
    if a.json:
        out(model)
    else:
        print(f"システム: {model['system'] or '未設定'}\n次の操作: {model['next']['command']}\n{model['next']['reason']}")
        for r in model["features"]:
            print(f"  {r['id']} {status.LABEL[r['stage']]}: {r['name']}（{r['detail']}）")
    return 0


def _report(home, a):
    print(status.report(home, status.model(home)))


QUIET = {"status", "report", "packs", "guide", "serve", "hook"}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    home = Path(args.home).resolve()
    started = time.monotonic()
    code, error = 0, None
    try:
        require(home.is_dir(), f"作業フォルダがありません: {home}")
        env.load(home)
        quality.recover(home)  # a canary interrupted half-way left a changed file: put it back first
        code = args.handler(home, args) or 0
    except Problem as exc:
        print(str(exc), file=sys.stderr)
        code, error = 2, str(exc)
    if args.cmd not in QUIET and home.is_dir() and inside(home, CONFIG).exists():
        sub = getattr(args, "op", None)
        event(home, cmd=args.cmd + (f" {sub}" if sub else ""), id=getattr(args, "id", None), code=code,
              ms=int((time.monotonic() - started) * 1000), note=take_notes() or None, error=error)
    else:
        take_notes()
    return code
