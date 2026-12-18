"""``cm``: the command line the skills call. Exit codes: 0 done; 1 nothing to do; 2 refused or invalid input; 3 no Python."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

import time

from . import assess, dashboard, doctor, env, features, flow, harden, hook, intake, packs, progress, proof, project, quality, sources, status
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


def _wait(home, a):
    return progress.wait(home, a.id, a.run, a.timeout)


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
        for r in model.get("running", []):
            print(f"実行中: {r['text']}（`cm wait {r['feature']}` で待てます）" if r.get("feature") else f"実行中: {r['text']}")
        for r in model["features"]:
            print(f"  {r['id']} {status.LABEL[r['stage']]}: {r['name']}（{r['detail']}）")
    return 0


def _report(home, a):
    print(status.report(home, status.model(home)))


QUIET = {"status", "report", "packs", "guide", "serve", "hook", "wait"}


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    home = Path(args.home).resolve()
    started = time.monotonic()
    code, error = 0, None
    own = getattr(args, "run", None) if args.cmd in progress.BACKGROUND else None  # set in the process --background started
    later = getattr(args, "background", False)  # this process only starts the run
    tracked = args.cmd in progress.TRACKED and not later
    try:
        require(home.is_dir(), f"作業フォルダがありません: {home}")
        env.load(home)
        quality.recover(home, own)  # a canary interrupted half-way left a changed file: put it back first
        if args.cmd in progress.EXCLUSIVE and not later:
            progress.ensure_idle(home, own)
        if tracked and inside(home, CONFIG).exists():
            progress.begin(home, args.cmd, getattr(args, "id", None), own)
        code = args.handler(home, args) or 0
    except Problem as exc:
        print(str(exc), file=sys.stderr)
        code, error = 2, str(exc)
    except BaseException as exc:  # the run's record must still say that it ended, and how
        progress.finish(130 if isinstance(exc, KeyboardInterrupt) else 2, f"予期しないエラー: {exc!r}")
        raise
    if args.cmd not in QUIET and home.is_dir() and inside(home, CONFIG).exists():
        sub = getattr(args, "op", None)
        run = progress.current()
        event(home, cmd=args.cmd + (f" {sub}" if sub else ""), id=getattr(args, "id", None), code=code,
              ms=int((time.monotonic() - started) * 1000), note=take_notes() or None, error=error,
              **({"run": run.id} if run else {}))
    else:
        take_notes()
    progress.finish(code, error)
    return code
