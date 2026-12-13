"""The proof of one feature: seven checks computed from the files on disk, one verdict by fixed rules.

  PROVEN         every check passes.
  NOT PROVEN     any check fails (a difference nobody accepted, a difference on fresh inputs, an unstable baseline,
                 a change to the legacy code).
  PARTLY PROVEN  nothing failed, but at least one check could not be passed: each is listed with what is missing.

Nothing here asks a model. A person is never asked either: a gap is listed, not ticked.
"""

from __future__ import annotations

from pathlib import Path

from . import features, flow, guard
from .core import digest, now, read, require, save

FILE = "proof.json"
PROBE = "probe.json"
PROBE_MIN = 10  # operations on inputs that were not part of the baseline


def _step_count(items: list[dict]) -> int:
    return sum(len(s["steps"]) for s in items)


def compute(home: Path, cfg: dict, fid: str) -> dict | None:
    f = flow.feature(home, fid)
    base = flow.folder(home, fid)
    result = read(base / flow.RESULT)
    if not result:
        return None
    g = features.graph(home)
    before, impl = read(base / flow.BASELINE), read(base / flow.IMPLEMENTATION)
    checks: list[dict] = []

    def add(key: str, name: str, status: str, detail: str) -> None:
        checks.append({"id": key, "name": name, "status": status, "detail": detail})

    # 1 the new system's own tests ran
    tests = result.get("tests") or {}
    if not tests:
        add("tests", "新側の試験が実行された", "gap", "commands.test が未登録で、試験は実行されていません。")
    else:
        counted = [r for r in tests.values() if isinstance(r, dict) and r.get("tests")]
        total = sum(r["tests"] for r in counted)
        add("tests", "新側の試験が実行された", "pass" if len(counted) == len(tests) else "gap",
            f"{total} 件が実行され、失敗なし。" if len(counted) == len(tests) else "試験の件数を確認できません（testReports が未登録）。")

    # 2 every rule of the feature is checked by a scenario
    modules = set(features.needs(g, f)["modules"])
    rules = [r for r in g["rules"].values() if r["module"] in modules]
    docs = [read(base / flow.SCENARIOS) or {}, read(base / "probe-scenarios.json") or {}]
    covered = {rid for d in docs for s in d.get("scenarios", []) for rid in s.get("rules", [])}
    missing = [r["id"] for r in rules if r["id"] not in covered]
    if not rules:
        add("rules", "機能の規則が、シナリオで確かめられた", "pass", "この機能に結び付く規則は検出されていません。")
    elif missing:
        add("rules", "機能の規則が、シナリオで確かめられた", "gap", f"{len(rules)} 件中 {len(missing)} 件を、どのシナリオも確かめていません: {', '.join(missing[:6])}")
    else:
        add("rules", "機能の規則が、シナリオで確かめられた", "pass", f"{len(rules)} 件すべて、シナリオの rules に挙げられています。")

    # 3 same behaviour as the baseline
    state = flow.stage(home, cfg, g, f)
    diffs = result["differences"]
    accepted = read(base / flow.ACCEPTANCE)
    if state["stage"] not in ("done", "decide"):
        add("same", "基準と同じ振る舞い", "gap", "比較が古い、または未実施です: " + state["detail"])
    elif not diffs:
        add("same", "基準と同じ振る舞い", "pass", "旧システムの基準と差異がありません。")
    elif accepted and accepted["result"] == digest(result):
        add("same", "基準と同じ振る舞い", "pass", f"差異 {len(diffs)} 件は、理由付きで受け入れ済みです（acceptance.json）。")
    else:
        add("same", "基準と同じ振る舞い", "fail", f"差異 {len(diffs)} 件が未解決です。")

    # 4 fresh inputs: legacy and new run on inputs nobody used for the baseline
    probe = read(base / PROBE)
    name = f"基準に無い入力（{PROBE_MIN} 操作以上）で、旧と新が一致"
    if not probe:
        add("fresh", name, "gap", "`cm probe` が未実施です。旧システムを正解として、新しい入力で比べてください。")
    elif impl and probe["implementation"] != digest(impl["files"]):
        add("fresh", name, "gap", "probe の後に実装が変わりました。`cm probe` をやり直してください。")
    elif probe["differences"]:
        add("fresh", name, "fail", f"新しい入力で差異が {len(probe['differences'])} 件あります。")
    elif probe["steps"] < PROBE_MIN:
        add("fresh", name, "gap", f"{probe['steps']} 操作しか実行されていません（{PROBE_MIN} 以上が必要）。")
    else:
        add("fresh", name, "pass", f"{probe['steps']} 操作を旧と新で実行し、差異なし。")

    # 5 canary: the tests are able to fail
    states = [r.get("canary") for r in tests.values() if isinstance(r, dict)]
    if states and all(s == "detected" for s in states):
        add("canary", "試験が落ちうる（canary）", "pass", "わざと壊すと試験が落ちることを確認し、実装が元に戻ったことも確認しました。")
    else:
        add("canary", "試験が落ちうる（canary）", "gap", "commands.canary が未登録、または未実行です。試験が空振りしていないか確認できません。")

    # 6 the legacy code is untouched
    seal = guard.check(home, cfg)
    if seal["state"] == "intact":
        add("untouched", "旧コードが変更されていない", "pass", "取り込み時の内容と一致しています。")
    elif seal["state"] == "unsealed":
        add("untouched", "旧コードが変更されていない", "gap", "取り込み時の記録がありません（`cm doctor` で記録します）。")
    else:
        add("untouched", "旧コードが変更されていない", "fail", f"{seal['count']} 件のファイルが変わっています: {', '.join(seal['changed'][:3])}")

    # 7 the baseline itself is trustworthy
    if before and before.get("usable") and before["fingerprint"] == features.fingerprint(g, f):
        add("baseline", "基準が安定している", "pass", "旧システムに 2 回当てて、揺れ 0 でした。")
    else:
        add("baseline", "基準が安定している", "fail", "基準が無い、揺れがある、または機能の範囲が変わって失効しています。")

    statuses = {c["status"] for c in checks}
    verdict = "NOT PROVEN" if "fail" in statuses else "PROVEN" if statuses == {"pass"} else "PARTLY PROVEN"
    return {"feature": fid, "verdict": verdict, "checks": checks, "result": digest(result), "implementation": digest(impl["files"]) if impl else None, "time": now()}


def refresh(home: Path, cfg: dict, fid: str) -> dict | None:
    record = compute(home, cfg, fid)
    path = flow.folder(home, fid) / FILE
    if record:
        save(path, record)
    else:
        path.unlink(missing_ok=True)
    return record


def current(home: Path, fid: str) -> dict | None:
    """The saved proof, if it is still about the latest comparison."""
    base = flow.folder(home, fid)
    saved, result, impl = read(base / FILE), read(base / flow.RESULT), read(base / flow.IMPLEMENTATION)
    fresh = (saved and result and impl and saved["result"] == digest(result) and saved["implementation"] == digest(impl["files"])
             and flow.current_files(home, impl) == impl["files"])
    return saved if fresh else None


def probe(home: Path, cfg: dict, fid: str, doc: dict) -> dict:
    """Run extra scenarios on the legacy system and on the new one and compare them directly. The legacy system is the
    oracle: no baseline is needed for inputs that did not exist when the baseline was taken."""
    from . import observe, packs
    f = flow.feature(home, fid)
    base = flow.folder(home, fid)
    impl = read(base / flow.IMPLEMENTATION)
    require(impl, f"{fid}: 実装が登録されていません。先に `cm migrate` を実行してください。")
    require(flow.current_files(home, impl) == impl["files"], f"{fid}: 登録後に実装ファイルが変わりました。`cm migrate` で登録し直してください。")
    items = observe.validate_scenarios(cfg, f, doc, require_all=False)
    known = {s["id"] for s in (read(base / flow.SCENARIOS) or {}).get("scenarios", [])}
    require(not known & {s["id"] for s in items}, f"probe のシナリオ ID が、基準のシナリオと重なっています: {sorted(known & {s['id'] for s in items})}")
    flow.check_rules(home, items)
    active = packs.resolve(home, cfg)
    import uuid
    run = uuid.uuid4().hex[:8]
    folder = base / "observed"
    with observe.running(home, cfg, "legacy"), observe.running(home, cfg, "target"):
        first = observe.capture(home, cfg, items, active, "legacy", folder, f"probe-legacy-{run}-1", expect_strict=True)
        second = observe.capture(home, cfg, items, active, "legacy", folder, f"probe-legacy-{run}-2", expect_strict=False)
        drift = observe.differences(first, second, folder, folder)
        require(not drift, "旧システムの出力に揺れがあります（" + (f"{len(drift)} 件: {drift[0]['path']}" if drift else "") + "）。シナリオの normalize で消してから、やり直してください。")
        after = observe.capture(home, cfg, items, active, "target", folder, f"probe-target-{run}", expect_strict=False)
    diffs = observe.differences(first, after, folder, folder)
    record = {"feature": fid, "implementation": digest(impl["files"]), "scenarios": digest(doc), "steps": _step_count(items),
              "differences": diffs, "time": now()}
    save(base / "probe-scenarios.json", doc)
    save(base / PROBE, record)
    return record
