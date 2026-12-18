"""Per feature: baseline the running legacy system, register the new code, compare, and record the decision on differences."""

from __future__ import annotations

import contextvars
import subprocess
import uuid
from pathlib import Path

from . import features, guard, observe, packs, progress, project, quality
from .core import MIGRATION, STATE, Problem, digest, identifier, inside, linked, note, now, read, require, save

BASELINE, IMPLEMENTATION, RESULT, ACCEPTANCE, SCENARIOS = ("baseline.json", "implementation.json", "result.json",
                                                         "acceptance.json", "scenarios.json")
TARGET_FILES = STATE / "target-files.json"  # the new side's files at the last registration: what changed since then
GIT_SECONDS = 60


def folder(home: Path, fid: str) -> Path:
    return inside(home, MIGRATION / identifier(fid))


def feature(home: Path, fid: str) -> dict:
    doc = features.load(home)
    found = next((f for f in doc["features"] if f["id"] == fid), None)
    require(found, f"機能が見つかりません: {fid}")
    require(found["status"] == "confirmed", f"{fid} はまだ確定していません（status: {found['status']}）。先に機能一覧を確定してください。")
    return found


def check_rules(home: Path, items: list[dict]) -> None:
    """A scenario may name the rules it checks; every name must be a rule that the evidence knows."""
    known = features.graph(home)["rules"]
    for s in items:
        unknown = [r for r in s.get("rules", []) if r not in known]
        require(not unknown, f"{s['id']}: 証拠にない業務ルール ID が指定されています: {unknown[:3]}")


def scenarios(home: Path, cfg: dict, f: dict) -> tuple[list[dict], dict]:
    doc = read(folder(home, f["id"]) / SCENARIOS)
    require(doc is not None, f"{f['id']}: migration/{f['id']}/scenarios.json がありません。シナリオを作成してください。")
    items = observe.validate_scenarios(cfg, f, doc)
    check_rules(home, items)
    return items, doc


def executed(doc) -> str:
    """The digest of what scenarios.json runs: all of it but the business rules each scenario is said to check, which
    are added later (proof check 2) without changing a request."""
    items = doc.get("scenarios") if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return digest(doc)
    return digest({**doc, "scenarios": [{k: v for k, v in s.items() if k != "rules"} if isinstance(s, dict) else s for s in items]})


def baseline_problem(home: Path, g: dict, f: dict, before: dict | None) -> str:
    """Why this feature's baseline cannot be used now ("" when it can). The one place that decides it."""
    if not before:
        return "ベースラインがありません"
    if not before.get("usable"):
        return f"旧システムの出力に揺れがあります（{len(before['drift'])} 件）。normalize で正規化してから取り直してください"
    if before["fingerprint"] != features.fingerprint(g, f):
        return "機能の入口が変わったため、ベースラインが無効になりました"
    if before.get("scenarios") != executed(read(folder(home, f["id"]) / SCENARIOS)):
        return "実行するシナリオが変わったため、ベースラインが無効になりました（rules だけの変更は含みません）"
    return ""


def baseline(home: Path, cfg: dict, fid: str, restart: bool = False) -> dict:
    """Run the scenarios on the legacy system twice. Anything that differs between the two runs is instability to
    normalise away first; a baseline with instability is recorded but unusable."""
    f = feature(home, fid)
    g = features.graph(home)
    items, doc = scenarios(home, cfg, f)
    base = folder(home, fid)
    old = read(base / BASELINE)
    fp = features.fingerprint(g, f)
    require(restart or not (old and old.get("usable") and old["fingerprint"] == fp and old["scenarios"] == executed(doc)),
            "ベースラインは確定済みです。取り直す場合は --restart を付けてください（新しいベースラインになり、以前の比較結果は無効になります）。")
    active = packs.resolve(home, cfg)
    guard.seal(home, cfg)  # from here on, a change to the legacy code is detected
    first_snapshot(home, cfg)
    run = uuid.uuid4().hex[:8]
    obs_dir = base / "observed"
    with observe.running(home, cfg, "legacy"):
        first = observe.capture(home, cfg, items, active, "legacy", obs_dir, f"legacy-{run}-1", expect_strict=True, label="旧 1 回目")
        second = observe.capture(home, cfg, items, active, "legacy", obs_dir, f"legacy-{run}-2", expect_strict=False, label="旧 2 回目")
    progress.step("compare", "1 回目と 2 回目を比較（揺れの確認）")
    drift = observe.differences(first, second, obs_dir, obs_dir)
    record = {"feature": fid, "fingerprint": fp, "scenarios": executed(doc), "observed": first, "drift": drift,
              "usable": not drift, "time": now()}
    save(base / BASELINE, record)
    note(f"{fid}: ベースライン" + ("確定" if record["usable"] else f"に揺れ {len(drift)} 件（使用不可）") + f"、シナリオ {len(items)} 件")
    return record


def kept_by_git(root: Path) -> list[str] | None:
    """The files git keeps in ``root`` (tracked or new, not ignored), relative to it; None when git cannot say. Build
    output is ignored by the project's own .gitignore, which knows its layout better than any fixed list."""
    try:
        proc = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                               "--exclude-standard"], capture_output=True, timeout=GIT_SECONDS, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode:
        return None
    return [n for n in proc.stdout.decode("utf-8", "replace").split("\0") if n and ".." not in Path(n).parts]


def target_files(home: Path, cfg: dict) -> dict[str, str]:
    """Every file of the new side by its content, keyed by its Home-relative path."""
    files: dict[str, str] = {}
    for comp in cfg["components"]:
        root = inside(home, comp["path"])
        if comp["side"] != "target" or not root.is_dir():
            continue
        names = kept_by_git(root)
        found = guard.tree(root) if names is None else {
            n: digest((root / n).read_bytes()) for n in names[:guard.MAX_FILES] if (root / n).is_file() and not linked(root / n)}
        prefix = root.relative_to(home).as_posix()
        files.update({f"{prefix}/{n}": d for n, d in found.items()})
    return files


def first_snapshot(home: Path, cfg: dict) -> None:
    """Before the first feature is built, so its registration can be checked too."""
    if not inside(home, TARGET_FILES).exists():
        save(inside(home, TARGET_FILES), {"by": None, "base": None, "files": target_files(home, cfg)})


def unlisted(home: Path, cfg: dict, fid: str, files: dict[str, str]) -> list[str] | None:
    """New-side files changed since the last registration that this registration does not list (None: nothing to
    compare with yet). Registering the same feature again keeps its starting point: a warning does not go away by
    running the command twice."""
    state = read(inside(home, TARGET_FILES)) or {}
    base = state.get("base") if state.get("by") == fid else state.get("files")
    current = target_files(home, cfg)
    save(inside(home, TARGET_FILES), {"by": fid, "base": base, "files": current})
    if base is None:
        return None
    return sorted(p for p, d in current.items() if base.get(p) != d and p not in files)


def migrate(home: Path, cfg: dict, fid: str, data: dict) -> dict:
    """Register the new code a feature was built in. Regression is decided from these files, not from the legacy layout."""
    f = feature(home, fid)
    require(isinstance(data, dict) and str(data.get("summary", "")).strip() and isinstance(data.get("files"), list) and data["files"],
            "summary と files（変更したファイルの Home 相対パス）が必要です。")
    roots = [inside(home, c["path"]) for c in cfg["components"] if c["side"] == "target"]
    require(roots, "新側（side: target）のコンポーネントが config にありません。")
    files: dict[str, str] = {}
    for rel in data["files"]:
        path = inside(home, rel)
        require(path.is_file() and not linked(path) and any(path.is_relative_to(r) for r in roots) and ".git" not in path.parts,
                f"新側のコンポーネント内のファイルを指定してください: {rel}")
        files[path.relative_to(home).as_posix()] = digest(path.read_bytes())
    mapping = data.get("mapping")
    require(isinstance(mapping, dict) and set(mapping) == set(f["entries"])
            and all(isinstance(v, list) and v and set(v) <= set(files) for v in mapping.values()),
            f"mapping で、機能のすべての入口 {f['entries']} を、それを実装したファイル（files に含まれるもの）に対応付けてください。")
    missed = unlisted(home, cfg, fid, files)
    record = {"feature": fid, "summary": data["summary"], "files": files, "mapping": mapping, "unlisted": missed, "time": now()}
    save(folder(home, fid) / IMPLEMENTATION, record)
    if missed:
        note(f"{fid}: 前回の登録以降に変更されたのに、files にないファイルが {len(missed)} 件あります: {', '.join(missed[:3])}")
    others = []
    for other in features.active(features.load(home)):
        if other["id"] != fid:
            theirs = read(folder(home, other["id"]) / IMPLEMENTATION)
            if theirs and set(theirs["files"]) & set(files):
                others.append(other["id"])
    return {**record, "sharesFilesWith": others}


# Only the live page sets this: it asks about every feature every two seconds, so a file whose time and size are those
# of its last digest keeps that digest. Commands that judge (migrate, verify, proof) always read the file.
SEEN: contextvars.ContextVar[dict | None] = contextvars.ContextVar("cm_seen_digests", default=None)


def current_files(home: Path, impl: dict) -> dict[str, str]:
    seen = SEEN.get()
    result = {}
    for rel in impl["files"]:
        path = inside(home, rel)
        if not path.is_file():
            result[rel] = "(missing)"
        elif seen is None:
            result[rel] = digest(path.read_bytes())
        else:
            info = path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
            if seen.get(rel, (None,))[0] != stamp:
                seen[rel] = (stamp, digest(path.read_bytes()))
            result[rel] = seen[rel][1]
    return result


def acceptance(base: Path, result: dict | None) -> dict | None:
    """The person's decision (G3) that holds for this result: made on it, or on the very same differences found again
    by a later comparison (the same paths, values and changed lines). A difference that changes in any way needs a new
    decision."""
    record = read(base / ACCEPTANCE)
    if record and result and result.get("differences") and (
            record.get("result") == digest(result) or record.get("differences") == digest(result["differences"])):
        return record
    return None


def canary_on(comp: dict) -> bool:
    return comp.get("canary", "final") != "off"


def verify(home: Path, cfg: dict, fid: str, canary: bool = True) -> dict:
    """Compare first, then test. While the new system differs from the baseline, its tests and the canary are not run:
    the code is about to change again, and each canary runs the tests several times. They run once nothing differs, or
    when every difference is one a person has already accepted."""
    f = feature(home, fid)
    g = features.graph(home)
    base = folder(home, fid)
    before = read(base / BASELINE)
    require(before and before.get("usable"), f"{fid}: 使用できるベースラインがありません。先に modernize-baseline を実行してください。")
    problem = baseline_problem(home, g, f, before)
    require(not problem, f"{fid}: {problem}。`cm baseline {fid}` で取り直してください。")
    impl = read(base / IMPLEMENTATION)
    require(impl, f"{fid}: 実装が登録されていません。先に modernize-migrate で `cm migrate` を実行してください。")
    require(current_files(home, impl) == impl["files"], f"{fid}: 登録後に実装ファイルが変更されています。`cm migrate` で登録し直してください。")
    items, _ = scenarios(home, cfg, f)
    active = packs.resolve(home, cfg)
    obs_dir = base / "observed"
    tag = f"target-{uuid.uuid4().hex[:8]}"
    with observe.running(home, cfg, "target"):
        after = observe.capture(home, cfg, items, active, "target", obs_dir, tag, expect_strict=False, label="新")
    progress.step("compare", "ベースラインと比較")
    diffs = observe.differences(before["observed"], after, obs_dir, obs_dir)
    accepted = read(base / ACCEPTANCE) or {}
    held = bool(diffs) and accepted.get("differences") == digest(diffs)
    tests, warnings, skipped = {}, [], None
    if diffs and not held:
        skipped = "differences"
        warnings.append("差異があるため、テストと canary は実行していません。差異がなくなるか、すべての差異を受け入れたあとの `cm verify` で実行します。")
    else:
        for comp in (c for c in cfg["components"] if c["side"] == "target"):
            if "test" in (comp.get("commands") or {}):
                record, notes = quality.run(home, comp, impl["files"], lambda: current_files(home, impl), fid, active,
                                            with_canary=canary and canary_on(comp))
                tests[comp["id"]] = record
                warnings += notes
        if not tests:
            warnings.append("新側のテストコマンド（commands.test）が登録されていないため、テストと canary は実行していません（modernize-migrate で登録します）。")
    result = {"feature": fid, "baseline": digest(before), "implementation": digest(impl["files"]), "tests": tests,
              **({"testsSkipped": skipped} if skipped else {}), **({"accepted": True} if held else {}),
              "warnings": warnings, "observed": after, "differences": diffs, "verdict": "PASS" if not diffs else "DIFFERENCES",
              "time": now()}
    save(base / RESULT, result)
    ran = sum(r.get("tests", 0) for r in tests.values() if isinstance(r, dict))
    note(f"{fid}: {result['verdict']}、差異 {len(diffs)} 件" + ("（受け入れ済み）" if held else "")
         + ("、テストは差異の解消後に実行" if skipped else f"、テスト {ran} 件"))
    from . import proof
    proof.refresh(home, cfg, fid)
    return result


def accept(home: Path, fid: str, decisions: list[dict], cfg: dict | None = None) -> dict:
    """Gate G3: every difference is either fixed (then verify again) or accepted here with a reason."""
    base = folder(home, fid)
    result = read(base / RESULT)
    require(result and result["differences"], f"{fid}: 受け入れる差異がありません。")
    paths = [d["path"] for d in result["differences"]]
    require(isinstance(decisions, list) and [d.get("path") for d in decisions] == paths
            and all(isinstance(d.get("reason"), str) and d["reason"].strip() for d in decisions),
            "すべての差異について、同じ順序で path と reason（受け入れる理由）を指定してください。")
    record = {"feature": fid, "result": digest(result), "differences": digest(result["differences"]), "exceptions": decisions,
              "time": now()}
    save(base / ACCEPTANCE, record)
    note(f"{fid}: 差異 {len(decisions)} 件を受け入れ済み")
    if cfg:
        from . import proof
        proof.refresh(home, cfg, fid)
    return record


def stage(home: Path, cfg: dict, g: dict, f: dict) -> dict:
    """Where one feature stands, computed from the files on disk (never remembered)."""
    base = folder(home, f["id"])
    before = read(base / BASELINE)
    problem = baseline_problem(home, g, f, before)
    if problem:
        return {"stage": "baseline", "detail": problem}
    impl = read(base / IMPLEMENTATION)
    if not impl:
        return {"stage": "migrate", "detail": "実装が登録されていません"}
    changed = sorted(k for k, v in current_files(home, impl).items() if impl["files"].get(k) != v)
    if changed:
        return {"stage": "migrate", "detail": f"登録後にファイルが変更されています（他の機能の変更による影響かもしれません）: {', '.join(changed[:3])}"}
    result = read(base / RESULT)
    if not result or result["baseline"] != digest(before) or result["implementation"] != digest(impl["files"]):
        return {"stage": "verify", "detail": "比較を実施していないか、結果が古くなっています"}
    if result["differences"]:
        if not acceptance(base, result):
            return {"stage": "decide", "detail": f"差異 {len(result['differences'])} 件の判断が必要です"}
        if result.get("testsSkipped"):
            return {"stage": "verify", "detail": f"差異 {len(result['differences'])} 件は受け入れ済みです。テストと canary を実行するため、もう一度比較してください"}
        return {"stage": "done", "detail": f"差異 {len(result['differences'])} 件を受け入れ済み"}
    return {"stage": "done", "detail": "旧システムと一致しています"}
