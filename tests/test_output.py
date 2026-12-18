"""What cm prints stays small on a large system: the order of work, status, detect, features, the gaps."""

from __future__ import annotations

import json
import random

from cm import features


def old_order(g: dict, doc: dict, skip: set[str] | None = None) -> list[tuple]:
    """The order as it was first written: the minimum chosen afresh each time (the reference)."""
    skip = skip or set()
    pending = {f["id"]: set(features.needs(g, f)["modules"]) for f in features.active(doc)}
    built: set[str] = set()
    for key in skip:
        if key in pending:
            built |= pending.pop(key)
    result = []
    while pending:
        key = min(pending, key=lambda i: (len(pending[i] - built), len(pending[i]), i))
        mods = pending.pop(key)
        result.append((key, len(mods - built), len(mods & built)))
        built |= mods
    return result


def random_inventory(seed: int, n: int = 60) -> tuple[dict, dict]:
    rnd = random.Random(seed)
    modules = [f"src/M{i}.x" for i in range(40)]
    entries = {f"E{i}": {"id": f"E{i}", "name": f"/e{i}", "module": f"src/E{i}.x"} for i in range(n)}
    edges = [{"from": f"src/E{i}.x", "to": m, "kind": "call", "sources": ["pack:t"]}
             for i in range(n) for m in rnd.sample(modules, rnd.randint(0, 8))]
    edges += [{"from": a, "to": b, "kind": "call", "sources": ["pack:t"]} for a, b in
              ((rnd.choice(modules), rnd.choice(modules)) for _ in range(30)) if a != b]
    g = {"entries": entries, "rules": {}, "edges": edges, "gaps": [], "rejected": 0}
    doc = {"features": [{"id": f"F-{i:03d}", "name": f"f{i}", "entries": [f"E{i}"], "status": "confirmed"} for i in range(n)]}
    return g, doc


def test_the_order_is_the_same_as_choosing_the_minimum_afresh_each_time():
    for seed in range(25):
        g, doc = random_inventory(seed)
        skip = {f"F-{i:03d}" for i in range(0, 60, 7)} if seed % 2 else set()
        got = [(s["id"], s["new"], s["reused"]) for s in features.order(g, doc, skip)]
        assert got == old_order(g, doc, skip), seed
        assert all(isinstance(s["new"], int) for s in features.order(g, doc))


def test_the_order_of_a_thousand_features_is_quick():
    import time
    g, doc = random_inventory(1, n=1500)
    started = time.monotonic()
    assert len(features.order(g, doc)) == 1500
    assert time.monotonic() - started < 5
    assert json.dumps(features.order(g, doc)).__len__() < 1500 * 80  # counts, not growing lists of modules


BIG = 2000


def big_home(home, confirmed: bool = True):
    """A Home with 2000 entries in 200 areas, 600 gaps of a few kinds, and (``confirmed``) one feature per entry."""
    home.json_file(".modernize/config.json", {"version": 1, "system": "big", "components": [
        {"id": "old", "side": "legacy", "path": "legacy/big"}, {"id": "new", "side": "target", "path": "modernized/big"}]})
    (home.root / "legacy/big").mkdir(parents=True)
    entries = [{"id": f"E{i:04d}", "name": f"/area{i % 200}/op{i}", "module": f"legacy/big/src/area{i % 200}/Op{i}.x#run",
                "path": f"legacy/big/src/area{i % 200}/Op{i}.x", "line": 1, "component": "old"} for i in range(BIG)]
    edges = [{"from": e["module"], "to": f"legacy/big/src/area{i % 200}/Service.x#call{j}", "kind": "call"}
             for i, e in enumerate(entries) for j in range(3)]
    edges += [{"from": f"legacy/big/src/area{a}/Service.x#call{j}", "to": f"legacy/big/src/common/Dao{k}.x#q", "kind": "call"}
              for a in range(200) for j in range(3) for k in range(a % 7, a % 7 + 4)]
    edges += [{"from": f"legacy/big/src/common/Dao{k}.x#q", "to": f"db:TABLE_{k}", "kind": "read"} for k in range(11)]
    gaps = [f"legacy/big/conf/app{i % 50}.xml:{i} /area{i % 200}/op{i}: 遷移先 /x{i} に対応する入口が見つかりません。" for i in range(400)]
    gaps += [f"注意: legacy/big/web/page{i}.view:{i} 読み込む画面が実行時に決まる箇所が {i % 5 + 1} 件あります。" for i in range(200)]
    home.json_file("analysis/evidence/detect-old-big.json", {"source": "pack:big", "component": "old", "entries": entries,
                                                             "edges": edges, "rules": [], "gaps": gaps, "rejected": []})
    home.json_file("analysis/features.json", {"system": "big", "features": [
        {"id": f"F-{i:04d}", "name": f"操作 {i}", "entries": [e["id"]], "source": "derived", "evidence": "code",
         "status": "confirmed" if confirmed else "proposed"} for i, e in enumerate(entries)]})
    return home


def small_enough(result, limit=8192):
    assert result.code in (0, 1), result.err
    assert len(result.out.encode("utf-8")) <= limit, len(result.out.encode("utf-8"))
    return result


def test_what_cm_prints_about_a_large_system_stays_small(home):
    import time
    big_home(home)
    started = time.monotonic()
    brief = small_enough(home.cm("status", "--json")).json()
    took = time.monotonic() - started
    assert brief["phase"] == "migrate" and brief["counts"]["total"] == BIG and brief["counts"]["stages"]["baseline"] == BIG
    assert brief["current"]["id"] == brief["next"]["command"].split()[-1] and "features" not in brief
    assert len(json.dumps(brief, ensure_ascii=False).encode()) < 2048
    text = small_enough(home.cm("status"), 2048).out
    assert "完了 0 / 2000" in text and "cm status --full" in text
    full = small_enough(home.cm("status", "--json", "--full")).json()
    assert full["truncated"]["omitted"]["features"] > 0  # the rest is in the file it names
    saved = json.loads((home.root / full["truncated"]["full"]).read_text(encoding="utf-8"))
    assert len(saved["features"]) == BIG
    small_enough(home.cm("status", "--full"))
    shown = small_enough(home.cm("features", "show"), 4096).out
    assert "ほかに 1980 件" in shown
    one = small_enough(home.cm("features", "show", "--id", "F-0007", "--json")).json()
    assert [f["id"] for f in one["features"]] == ["F-0007"] and one["more"] == BIG - 1
    assert len(small_enough(home.cm("features", "order"), 20 * 1024).json()) == 20
    assert took < 60, took


def test_discovery_status_and_the_gaps_are_counted_not_listed(home):
    big_home(home, confirmed=False)
    brief = small_enough(home.cm("status", "--json")).json()
    assert brief["phase"] == "discover" and brief["counts"]["review"] == BIG and brief["counts"]["gaps"] == 600
    assert len(json.dumps(brief, ensure_ascii=False).encode()) < 2048
    summary = small_enough(home.cm("gaps")).json()
    assert summary["total"] == 600 and [k["count"] for k in summary["kinds"]] == [400, 200]
    kind = summary["kinds"][1]
    assert "実行時に決まる" in kind["text"] and len(kind["examples"]) == 3
    picked = small_enough(home.cm("gaps", "--kind", kind["kind"], "--limit", "5")).json()
    assert picked["total"] == 200 and len(picked["gaps"]) == 5 and picked["more"] == 195
    assert small_enough(home.cm("gaps", "--path", "conf/app7.xml")).json()["total"] == 8
    assert small_enough(home.cm("gaps", "--kind", "実行時に決まる")).json()["total"] == 200


def test_detect_prints_the_gaps_by_kind(home, monkeypatch):
    from cm import cli
    big_home(home)
    result = json.loads((home.root / "analysis/evidence/detect-old-big.json").read_text(encoding="utf-8"))
    pack = {"id": "big", "title": "big", "reason": "test", "side": "legacy", "tools": {"detect": "x"}, "components": ["old"],
            "version": "1"}
    monkeypatch.setattr(cli.packs, "resolve", lambda *a, **k: [pack])
    monkeypatch.setattr(cli.packs, "run_detect", lambda *a, **k: result)
    out = small_enough(home.cm("detect"), 4096).json()
    assert out["entries"] == BIG and out["gaps"]["total"] == 600 and len(out["gaps"]["kinds"]) == 2


def test_a_long_output_is_cut_to_valid_json_that_says_where_the_rest_is(home, monkeypatch):
    from cm import cli
    monkeypatch.setattr(cli, "_OUT", {"home": None, "cmd": "verify"})  # no Home set up: the rest goes to the temp folder
    value = {"feature": "F-1", "differences": [{"path": f"s/{i}", "excerpt": ["x" * 300] * 5} for i in range(200)]}
    text = cli.fit(value)
    small = json.loads(text)
    assert len(text.encode()) <= cli.LIMIT and small["feature"] == "F-1"
    assert small["truncated"]["omitted"]["differences"] > 0 and small["differences"][0]["path"] == "s/0"
    assert json.loads(open(small["truncated"]["full"], encoding="utf-8").read()) == value
    assert cli.fit({"a": 1}) == json.dumps({"a": 1}, indent=2)
