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


def unseen_data(before: dict | None, result: dict, doc: dict) -> list[str]:
    """The scenarios that write but whose data was not observed on both sides (no ``commands.observe``)."""
    items = doc.get("scenarios") if isinstance(doc, dict) else None
    old, new = (before or {}).get("observed", {}), result.get("observed", {})
    return [s["id"] for s in items or [] if isinstance(s, dict) and isinstance(s.get("id"), str) and s.get("writes") is True
            and not ("data" in old.get(s["id"], {}) and "data" in new.get(s["id"], {}))]


def compute(home: Path, cfg: dict, fid: str) -> dict | None:
    f = flow.feature(home, fid)
    base = flow.folder(home, fid)
    result = read(base / flow.RESULT)
    if not result:
        return None
    g = features.graph(home)
    before, impl = read(base / flow.BASELINE), read(base / flow.IMPLEMENTATION)
    checks: list[dict] = []

    def add(key: str, name: str, status: str, detail: str, hint: str = "") -> None:
        checks.append({"id": key, "name": name, "status": status, "detail": detail, **({"hint": hint} if hint else {})})

    # 1 the new system's own tests ran
    tests = result.get("tests") or {}
    again = "差異を直すか受け入れたあと、`cm verify` をもう一度実行してください（受け入れた差異は、同じ差異であればそのまま有効です）"
    if result.get("testsSkipped"):
        add("tests", "新システムのテストが実行された", "gap", "差異があったため、テストは実行していません。", again)
    elif not tests:
        add("tests", "新システムのテストが実行された", "gap", "commands.test が登録されていないため、テストは実行されていません。")
    else:
        counted = [r for r in tests.values() if isinstance(r, dict) and r.get("tests")]
        total = sum(r["tests"] for r in counted)
        add("tests", "新システムのテストが実行された", "pass" if len(counted) == len(tests) else "gap",
            f"{total} 件を実行し、失敗はありませんでした。" if len(counted) == len(tests) else "testReports が登録されていないため、テストの件数を確認できません。")

    # 2 every rule of the feature is checked by a scenario
    modules = set(features.needs(g, f)["modules"])
    rules = [r for r in g["rules"].values() if r["module"] in modules]
    docs = [read(base / flow.SCENARIOS) or {}, read(base / "probe-scenarios.json") or {}]
    covered = {rid for d in docs for s in d.get("scenarios", []) for rid in s.get("rules", [])}
    missing = [r["id"] for r in rules if r["id"] not in covered]
    if not rules:
        add("rules", "機能の業務ルールをシナリオで確認した", "pass", "この機能に関係する業務ルールは検出されていません。")
    elif missing:
        add("rules", "機能の業務ルールをシナリオで確認した", "gap", f"{len(rules)} 件中 {len(missing)} 件の業務ルールが、どのシナリオでも確認されていません: {', '.join(missing[:6])}")
    else:
        add("rules", "機能の業務ルールをシナリオで確認した", "pass", f"{len(rules)} 件すべてがシナリオの rules に含まれています。")

    # 3 same behaviour as the baseline, and for a scenario that writes, the same data too: the same screens over
    #   different writes are not the same behaviour
    state = flow.stage(home, cfg, g, f)
    diffs = result["differences"]
    accepted = flow.acceptance(base, result)
    unseen = unseen_data(before, result, docs[0])
    if state["stage"] not in ("done", "decide"):
        add("same", "ベースラインと同じ振る舞い", "gap", "比較が最新ではありません: " + state["detail"])
    elif diffs and not accepted:
        add("same", "ベースラインと同じ振る舞い", "fail", f"差異 {len(diffs)} 件が未解決です。")
    elif unseen:
        add("same", "ベースラインと同じ振る舞い", "gap",
            f"更新を伴うシナリオ {len(unseen)} 件で、データの変化を旧と新で比較していません: {', '.join(unseen[:6])}",
            "旧側と新側のコンポーネントに commands.observe（データの状態を JSON で出力するコマンド）を登録し、"
            "ベースラインを取り直して（`cm baseline --restart`）、もう一度比較してください")
    elif not diffs:
        add("same", "ベースラインと同じ振る舞い", "pass", "旧システムのベースラインとの差異はありません。")
    elif accepted:
        add("same", "ベースラインと同じ振る舞い", "pass", f"差異 {len(diffs)} 件は、理由を記録したうえで受け入れ済みです（acceptance.json）。")

    # 4 fresh inputs: legacy and new run on inputs nobody used for the baseline
    probe = read(base / PROBE)
    name = f"ベースラインにない入力（{PROBE_MIN} ステップ以上）で旧と新が一致"
    if not probe:
        add("fresh", name, "gap", "`cm probe` を実行していません。旧システムの結果を正解として、新しい入力で比較してください。")
    elif impl and probe["implementation"] != digest(impl["files"]):
        add("fresh", name, "gap", "probe の実行後に実装が変更されています。`cm probe` を再実行してください。")
    elif probe["differences"]:
        add("fresh", name, "fail", f"新しい入力で差異が {len(probe['differences'])} 件あります。")
    elif probe["steps"] < PROBE_MIN:
        add("fresh", name, "gap", f"{probe['steps']} ステップしか実行されていません（{PROBE_MIN} ステップ以上が必要です）。")
    else:
        add("fresh", name, "pass", f"{probe['steps']} ステップを旧と新で実行し、差異はありませんでした。")

    # 5 canary: the tests notice a wrong change to this feature's code (cm changes it, runs the tests, puts it back)
    name = "テストが失敗を検出できる（canary）"
    runs = [r for r in tests.values() if isinstance(r, dict) and r.get("canary") != "skipped"]
    missed = [m for r in runs for m in r.get("mutants", []) if m.get("result") == "survived"]
    if result.get("testsSkipped"):
        add("canary", name, "gap", "差異があったため、canary は実行していません。", again)
    elif not runs:
        add("canary", name, "gap", "この機能の実装があるコンポーネントで、新システムのテストが実行されていないため、確認できません。",
            "modernize-migrate で commands.test を登録してください")
    elif any(r.get("canary") == "off" for r in runs):
        add("canary", name, "gap", "canary を実行していません（config の canary: off、または --no-canary）。",
            "新側のコンポーネントの canary を final に戻すか外して、--no-canary を付けずに `cm verify` を実行してください")
    elif all(r.get("canary") == "detected" for r in runs):
        n = sum(len(r.get("mutants", [])) for r in runs)
        add("canary", name, "pass", f"この機能の実装を {n} か所意図的に変えると、いずれもテストが失敗しました（変えた箇所は元に戻しました）。")
    elif missed:
        where = "、".join(f"{m['path']}:{m['line']}（{m['from']} → {m['to']}）" for m in missed)
        add("canary", name, "gap", f"実装を変えてもテストが失敗しない箇所があります: {where}",
            f"この変更で失敗するテストを追加してください（{missed[0]['path']}:{missed[0]['line']}）")
    elif any(r.get("canary") == "unbuilt" for r in runs):
        add("canary", name, "gap", "実装を変えるとビルドできず、テストの結果が出ませんでした。",
            "新側のパックの canary の規則（変更の仕方）を確認してください")
    elif any(r.get("canary") == "none" for r in runs):
        add("canary", name, "gap", "この機能の実装に、変えて確かめられる箇所が見つかりませんでした。",
            "実装ファイルを登録し直すか、新側のパックの canary の規則を確認してください")
    else:
        add("canary", name, "gap", "canary がまだ実行されていません。", "`cm verify` をやり直してください")

    # 6 the legacy code is untouched
    seal = guard.check(home, cfg)
    if seal["state"] == "intact":
        add("untouched", "旧コードが変更されていない", "pass", "旧コードの記録と一致しています。")
    elif seal["state"] == "unsealed":
        add("untouched", "旧コードが変更されていない", "gap", "旧コードの記録がありません（`cm doctor` で作成できます）。")
    else:
        add("untouched", "旧コードが変更されていない", "fail", f"{seal['count']} 件のファイルが変更されています: {', '.join(seal['changed'][:3])}")

    # 7 the baseline itself is trustworthy
    problem = flow.baseline_problem(home, g, f, before)
    if not problem:
        add("baseline", "ベースラインが安定している", "pass", "旧システムで 2 回実行し、揺れはありませんでした。")
    else:
        add("baseline", "ベースラインが安定している", "fail", problem + "。")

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
    from . import observe, packs, progress
    f = flow.feature(home, fid)
    base = flow.folder(home, fid)
    impl = read(base / flow.IMPLEMENTATION)
    require(impl, f"{fid}: 実装が登録されていません。先に `cm migrate` を実行してください。")
    require(flow.current_files(home, impl) == impl["files"], f"{fid}: 登録後に実装ファイルが変更されています。`cm migrate` で登録し直してください。")
    items = observe.validate_scenarios(cfg, f, doc, require_all=False)
    known = {s["id"] for s in (read(base / flow.SCENARIOS) or {}).get("scenarios", [])}
    require(not known & {s["id"] for s in items}, f"probe のシナリオ ID が、ベースラインのシナリオと重なっています: {sorted(known & {s['id'] for s in items})}")
    flow.check_rules(home, items)
    active = packs.resolve(home, cfg)
    import uuid
    run = uuid.uuid4().hex[:8]
    folder = base / "observed"
    with observe.running(home, cfg, "legacy"), observe.running(home, cfg, "target"):
        first = observe.capture(home, cfg, items, active, "legacy", folder, f"probe-legacy-{run}-1", expect_strict=True, label="旧 1 回目")
        second = observe.capture(home, cfg, items, active, "legacy", folder, f"probe-legacy-{run}-2", expect_strict=False, label="旧 2 回目")
        drift = observe.differences(first, second, folder, folder)
        require(not drift, "旧システムの出力に揺れがあります（" + (f"{len(drift)} 件: {drift[0]['path']}" if drift else "") + "）。シナリオの normalize で正規化してから再実行してください。")
        after = observe.capture(home, cfg, items, active, "target", folder, f"probe-target-{run}", expect_strict=False, label="新")
    progress.step("compare", "旧と新を比較")
    diffs = observe.differences(first, after, folder, folder)
    record = {"feature": fid, "implementation": digest(impl["files"]), "scenarios": flow.executed(doc), "steps": _step_count(items),
              "differences": diffs, "time": now()}
    save(base / "probe-scenarios.json", doc)
    save(base / PROBE, record)
    return record
