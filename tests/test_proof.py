"""Proof grading, fresh-input probes, the source seal, doctor, assess, the event log and the live page."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from cm import dashboard
from conftest import FakeSystem, Home
from test_flow import ready, register, routes, stage  # noqa: F401
from test_next import careful_tests


OBSERVE = [sys.executable, "-c", "import json; print(json.dumps({'orders': 1}))"]


def observing(home: Home) -> None:
    """Both sides can print the state of their data (``commands.observe``)."""
    cfg = home.read(".modernize/config.json")
    for comp in cfg["components"]:
        comp["commands"]["observe"] = OBSERVE
    home.json_file(".modernize/config.json", cfg)


def verified(home: Home):
    home.cm("baseline", "F-001")
    register(home)
    assert home.cm("verify", "F-001").code == 0


def proof_of(home: Home):
    return home.cm("proof", "F-001").json()


def by_id(record) -> dict:
    return {c["name"]: c["status"] for c in record["checks"]}


def probe_doc(home: Home, n: int, rules=()):
    steps = [{"id": f"s{i}", "path": "/order.do?method=form"} for i in range(n)]
    return {"scenarios": [{"id": "extra", "entries": home.entries[:1], "writes": False, "steps": steps, "rules": list(rules)}]}


def test_a_verified_feature_is_only_partly_proven_and_each_gap_says_what_is_missing(ready: Home):
    verified(ready)
    out = ready.cm("proof", "F-001")
    assert out.code == 1
    record = out.json()
    assert record["verdict"] == "PARTLY PROVEN"
    status = by_id(record)
    assert status["ベースラインが安定している"] == "pass" and status["旧コードが変更されていない"] == "pass"
    # the cancel scenario writes, and neither side can show its data: the same screens are not yet the same behaviour
    same = next(c for c in record["checks"] if c["name"] == "ベースラインと同じ振る舞い")
    assert same["status"] == "gap" and "データの変化" in same["detail"] and "cancel" in same["detail"] and "commands.observe" in same["hint"]
    assert status["テストが失敗を検出できる（canary）"] == "gap"
    assert next(c for c in record["checks"] if "ベースラインにない入力" in c["name"])["status"] == "gap"
    row = stage(ready)
    assert row["proof"]["verdict"] == "PARTLY PROVEN" and any("probe" in t for t in row["todo"])
    assert any("commands.observe" in t for t in row["todo"])


def test_every_gap_closed_makes_it_proven(ready: Home):
    careful_tests(ready)  # tests that notice when cm changes the feature's code
    observing(ready)
    verified(ready)
    assert ready.read("migration/F-001/baseline.json")["observed"]["cancel"]["data"]["after"] == {"orders": 1}
    rules = [r["id"] for f in (ready.root / "analysis/evidence").glob("detect-*.json") for r in json.loads(f.read_text(encoding="utf-8"))["rules"]]
    ready.json_file("p.json", probe_doc(ready, 10, rules=rules))
    out = ready.cm("probe", "F-001", "--file", str(ready.root / "p.json"))
    assert out.code == 0, out.out + out.err
    record = proof_of(ready)
    gaps = [c["name"] for c in record["checks"] if c["status"] != "pass"]
    assert record["verdict"] == "PROVEN", gaps
    assert stage(ready)["proof"]["verdict"] == "PROVEN"
    assert rules is not None


def test_a_probe_with_too_few_operations_or_a_difference_does_not_prove(ready: Home, systems):
    _, new = systems
    verified(ready)
    ready.json_file("p.json", probe_doc(ready, 3))
    assert ready.cm("probe", "F-001", "--file", str(ready.root / "p.json")).code == 0
    fresh = next(c for c in proof_of(ready)["checks"] if "ベースラインにない入力" in c["name"])
    assert fresh["status"] == "gap" and "3 ステップ" in fresh["detail"]

    new.routes[("GET", "/order.do?method=form")] = lambda s: (200, {"Content-Type": "text/html"}, "<html>different</html>")
    ready.json_file("p.json", probe_doc(ready, 12))
    out = ready.cm("probe", "F-001", "--file", str(ready.root / "p.json"))
    assert out.code == 1 and out.json()["differences"]
    assert proof_of(ready)["verdict"] == "NOT PROVEN"


def test_probe_ids_must_not_reuse_baseline_ids_and_rules_must_exist(ready: Home):
    verified(ready)
    doc = probe_doc(ready, 10)
    doc["scenarios"][0]["id"] = "cancel"
    ready.json_file("p.json", doc)
    assert "重なっています" in ready.cm("probe", "F-001", "--file", str(ready.root / "p.json")).err
    doc = probe_doc(ready, 10, rules=["V-nonexistent"])
    ready.json_file("p.json", doc)
    assert "証拠にない業務ルール" in ready.cm("probe", "F-001", "--file", str(ready.root / "p.json")).err


def test_changing_the_legacy_code_makes_the_proof_fail_until_a_person_accepts_it(ready: Home):
    verified(ready)
    assert by_id(proof_of(ready))["旧コードが変更されていない"] == "pass"
    ready.file("legacy/orders/src/app/LogonAction.java", "// edited by mistake\n")
    record = proof_of(ready)
    assert record["verdict"] == "NOT PROVEN"
    assert by_id(record)["旧コードが変更されていない"] == "fail"
    assert ready.cm("doctor").code == 1
    ready.cm("doctor", "--reseal")
    assert by_id(proof_of(ready))["旧コードが変更されていない"] == "pass"


def test_a_change_to_the_registered_code_makes_the_saved_proof_stale(ready: Home):
    verified(ready)
    ready.cm("proof", "F-001")
    assert stage(ready)["proof"] is not None
    ready.file("modernized/orders/src/OrderController.java", "class OrderController { /* changed */ }\n")
    assert stage(ready)["proof"] is None  # the page must not show a verdict about code that is no longer there


def test_rules_named_by_no_scenario_are_a_gap_and_naming_them_closes_it(ready: Home):
    ready.json_file("analysis/evidence/agent-rule.json", {"component": "old-web", "source": "t", "entries": [], "edges": [], "gaps": [], "rules": [
        {"id": "R-1", "text": "出荷済みは取消できない", "module": ready.read("analysis/evidence/" + next(f.name for f in (ready.root / "analysis/evidence").glob("detect-*-struts1.json")))["entries"][0]["module"],
         "path": "legacy/orders/src/app/OrderAction.java", "line": 1, "component": "old-web"}]})
    graph_modules = {e["module"] for f in (ready.root / "analysis/evidence").glob("detect-*.json") for e in json.loads(f.read_text(encoding="utf-8"))["entries"]}
    rule = json.loads((ready.root / "analysis/evidence/agent-rule.json").read_text(encoding="utf-8"))["rules"][0]
    assert rule["module"] in graph_modules
    # attach the rule to the module the feature starts from
    module = next(e["module"] for f in (ready.root / "analysis/evidence").glob("detect-*.json") for e in json.loads(f.read_text(encoding="utf-8"))["entries"] if e["id"] == ready.entries[0])
    data = ready.read("analysis/evidence/agent-rule.json")
    data["rules"][0]["module"] = module
    ready.json_file("analysis/evidence/agent-rule.json", data)
    verified(ready)
    rules = next(c for c in proof_of(ready)["checks"] if "業務ルール" in c["name"])
    assert rules["status"] == "gap" and "R-1" in rules["detail"]
    doc = ready.read("migration/F-001/scenarios.json")
    detected = [r["id"] for f in (ready.root / "analysis/evidence").glob("detect-*.json") for r in json.loads(f.read_text(encoding="utf-8"))["rules"]]
    assert "V-" in "".join(detected) and "R-1" in rules["detail"]
    doc["scenarios"][0]["rules"] = ["R-1", *detected]
    ready.json_file("migration/F-001/scenarios.json", doc)
    b = ready.cm("baseline", "F-001", "--restart")
    v = ready.cm("verify", "F-001")
    assert (b.code, v.code) == (0, 0), (b.err, v.err)
    detail = next(c for c in proof_of(ready)["checks"] if "業務ルール" in c["name"])
    assert detail["status"] == "pass", detail


def test_doctor_reports_what_is_missing_and_seals_the_legacy_code(ready: Home):
    out = ready.cm("doctor")
    result = out.json()
    ids = {c["id"] for c in result["checks"]}
    assert "new-web-canary" not in ids and "new-web-reports" in ids and "permissions" in ids and "seal" in ids  # cm runs the canary
    assert (ready.root / ".modernize/state/seal.json").is_file()
    assert result["ok"] is True  # missing reports are a warning, not a failure
    cfg = ready.read(".modernize/config.json")
    cfg["components"][0]["url"] = "http://127.0.0.1:1"
    ready.json_file(".modernize/config.json", cfg)
    assert ready.cm("doctor").code == 1  # down and no start command


def test_doctor_run_starts_resets_and_stops_each_system(ready: Home):
    assert ready.cm("doctor", "--run").json()["ok"] is True


def test_assess_counts_the_code_and_finds_what_many_features_share(ready: Home):
    ready.cm("baseline", "F-001")
    out = ready.cm("assess").json()
    legacy = next(c for c in out["components"] if c["side"] == "legacy")
    assert legacy["files"] > 5 and legacy["lines"] > 50 and out["entries"] >= 3
    assert (ready.root / "analysis/assessment.json").is_file()


def test_every_command_leaves_a_line_in_the_event_log_with_what_it_found(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    ready.cm("verify", "F-001")
    ready.cm("verify", "F-404")
    log = [json.loads(line) for line in (ready.root / ".modernize/state/events.jsonl").read_text(encoding="utf-8").splitlines()]
    by_cmd = {e["cmd"]: e for e in log if e.get("id") == "F-001"}
    assert "ベースライン確定" in by_cmd["baseline"]["note"] and "PASS" in by_cmd["verify"]["note"]
    assert any(e["code"] == 2 and e["error"] for e in log)  # a refused command is in the log, with the reason
    assert not any(e["cmd"] == "status" for e in log)


def until_known(base: str) -> dict:
    """The page asks every 2 seconds; whether the systems answer is filled in by the server's watcher meanwhile."""
    for _ in range(100):
        model = json.loads(urllib.request.urlopen(base + "/api/model", timeout=10).read())
        if all(s["up"] is not None for s in model["systems"]) and model["seal"] != "checking":
            return model
        time.sleep(0.1)
    raise AssertionError(model)


def test_a_request_never_waits_for_the_slow_checks(ready: Home, monkeypatch):
    """A system that is down takes seconds to refuse on Windows, and the seal hashes every legacy file: the watcher
    does both, the page gets the model at once and sees what is not known yet."""
    gate = threading.Event()

    def slow_up(url):
        gate.wait(5)
        return True

    monkeypatch.setattr(dashboard.observe, "is_up", slow_up)
    monkeypatch.setattr(dashboard.Watch, "IDLE_SECONDS", 0.5)
    ready.cm("doctor")  # seals the legacy code
    server = dashboard.make_server(ready.root, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        started = time.monotonic()
        first = json.loads(urllib.request.urlopen(base + "/api/model", timeout=10).read())
        assert time.monotonic() - started < 2
        assert [s["up"] for s in first["systems"]] == [None, None]
        gate.set()
        model = until_known(base)
        assert [s["up"] for s in model["systems"]] == [True, True] and model["seal"] == "intact"
        for _ in range(50):  # nobody asks any more: the watcher stops by itself
            if not server.watch.thread.is_alive():
                break
            time.sleep(0.1)
        assert not server.watch.thread.is_alive()
    finally:
        gate.set()
        server.shutdown()
        server.server_close()


def test_the_live_page_serves_the_model_only_to_the_machine_itself(ready: Home):
    verified(ready)
    ready.cm("proof", "F-001")
    server = dashboard.make_server(ready.root, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        model = until_known(base)
        assert model["system"] == "orders" and model["counts"]["done"] == 1
        row = next(r for r in model["features"] if r["id"] == "F-001")
        assert row["proof"]["verdict"] == "PARTLY PROVEN" and row["detail_ext"]["verdict"] == "PASS"
        assert {s["id"]: s["up"] for s in model["systems"]} == {"old-web": True, "new-web": True}
        assert model["events"] and model["events"][0]["time"] >= model["events"][-1]["time"]  # newest first
        page = urllib.request.urlopen(base + "/", timeout=10)
        assert b"textContent" in page.read() and "script-src" in page.headers["Content-Security-Policy"]
        req = urllib.request.Request(base + "/api/model", headers={"Host": "evil.example"})
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=10)
        assert err.value.code == 403
    finally:
        server.shutdown()
        server.server_close()


def test_the_live_page_builds_the_model_only_when_something_changed_and_sends_it_only_when_it_is_new(ready: Home, monkeypatch):
    verified(ready)
    builds = []
    real = dashboard.build_model
    monkeypatch.setattr(dashboard, "build_model", lambda *a, **k: builds.append(1) or real(*a, **k))
    server = dashboard.make_server(ready.root, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def ask(tag=None):
        time.sleep(0.6)  # the server looks again twice a second, in the background
        req = urllib.request.Request(base + "/api/model", headers={"If-None-Match": tag} if tag else {})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.headers["ETag"], r.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers["ETag"], exc.read()

    try:
        model = until_known(base)
        code, tag, body = ask()
        assert code == 200 and tag == f'"{model["version"]}"' and json.loads(body)["version"] == model["version"]
        counted = len(builds)
        assert ask(tag)[:3] == (304, tag, b"") and ask(tag)[0] == 304 and len(builds) == counted  # nothing changed: not built again
        code_file = ready.root / "modernized/orders/src/OrderController.java"  # registered by F-001
        code_file.write_text("class OrderController { int changed; }" + chr(10), encoding="utf-8")
        for _ in range(20):
            code, new_tag, body = ask(tag)
            if code == 200:
                break
        row = next(r for r in json.loads(body)["features"] if r["id"] == "F-001")
        assert code == 200 and new_tag != tag and row["stage"] == "migrate" and len(builds) == counted + 1
    finally:
        server.shutdown()
        server.server_close()


def test_only_the_live_page_keeps_a_digest_while_the_files_time_and_size_stay(ready: Home):
    from cm import flow

    rel = "modernized/orders/src/OrderController.java"
    path = ready.root / rel
    impl = {"files": {rel: "x"}}
    before = flow.current_files(ready.root, impl)
    info = path.stat()
    path.write_bytes(path.read_bytes().replace(b"Order", b"Ordex"))  # same size
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))  # and the same time
    seen = {rel: ((info.st_mtime_ns, info.st_size), before[rel])}
    token = flow.SEEN.set(seen)
    try:
        assert flow.current_files(ready.root, impl) == before  # the live page: kept, as designed
    finally:
        flow.SEEN.reset(token)
    assert flow.current_files(ready.root, impl) != before  # every judgment reads the file


def test_live_map_follows_real_edges_and_never_exposes_scenario_inputs(ready: Home):
    from cm import features

    graph = features.graph(ready.root)
    shared = "legacy/orders/src/common#lookup"
    ready.file("legacy/orders/src/common", "one\ntwo\n")
    ready.json_file("analysis/evidence/shared.json", {
        "edges": [{"kind": "call", "from": e["module"], "to": shared} for e in graph["entries"].values()]
                 + [{"kind": "read", "from": shared, "to": "db:ORDERS"}],
        "rules": [{"id": "R1", "text": "ルール", "module": shared, "path": "legacy/orders/src/common", "line": 2}],
    })
    doc = ready.read("migration/F-001/scenarios.json")
    doc["scenarios"][0]["rules"] = ["R1"]
    doc["scenarios"][0]["steps"][1]["form"]["internal"] = "never-on-the-dashboard"
    ready.json_file("migration/F-001/scenarios.json", doc)
    verified(ready)
    model = dashboard.build_model(ready.root)
    assert model["modules"][shared] == {"lines": 2, "users": ["F-001", "F-002"]}
    # the shared module and its table came from an evidence file nobody's detector wrote: marked as an agent's report
    assert {"kind": "read", "from": shared, "to": "db:ORDERS", "agent": True} in model["edges"]
    assert not any(e.get("agent") for e in model["edges"] if e["to"] != shared and e["from"] != shared)
    assert model["features"][0]["agentOnly"] == {"modules": [shared], "resources": ["db:ORDERS"]}
    # the page reads files, not every method in them: one file per path, its parts, how far from an entry, who uses it
    assert model["files"]["legacy/orders/src/common"] == {"users": ["F-001", "F-002"], "lines": 2}
    view = model["features"][0]["map"]
    common = next(f for f in view["files"] if f["path"] == "legacy/orders/src/common")
    assert common == {"path": "legacy/orders/src/common", "layer": 1, "parts": ["lookup"], "agent": True}
    assert view["files"][0]["layer"] == 0 and all(f["layer"] is not None for f in view["files"])
    assert view["data"] == [{"id": "db:ORDERS", "mode": "R", "agent": True}]
    assert "never-on-the-dashboard" not in json.dumps(model)
    row = model["features"][0]
    assert row["id"] == "F-001" and row["evidence"] == "triple" and len(row["entries"]) == 2
    detail = row["detail_ext"]
    assert detail["steps"] == 2 and detail["drift"] == 0 and detail["scenarioCount"] == 1
    assert detail["files"] == ["modernized/orders/src/OrderController.java"]
    rule = next(r for r in detail["rules"] if r["id"] == "R1")
    assert rule["scenarios"] == [{"id": "cancel", "probe": False, "state": "same"}]


def test_dashboard_shows_g3_reasons_only_for_the_current_comparison(ready: Home, systems):
    routes(systems[1], post_status=200)
    ready.cm("baseline", "F-001")
    register(ready)
    diffs = ready.cm("verify", "F-001").json()["differences"]

    def current():
        return next(f for f in dashboard.build_model(ready.root)["features"] if f["id"] == "F-001")

    row = current()
    assert row["stage"] == "decide" and row["detail_ext"]["differenceCount"] == len(diffs)
    decisions = [{"path": d["path"], "reason": f"確認済み {i}"} for i, d in enumerate(diffs)]
    assert ready.cm("accept", "F-001", "--file", "-", stdin=json.dumps(decisions)).code == 0
    assert current()["stage"] == "verify"  # decided; the tests run with the next comparison
    assert ready.cm("verify", "F-001").code == 0
    row = current()
    assert row["stage"] == "done"
    assert [d["reason"] for d in row["detail_ext"]["differences"]] == [d["reason"] for d in decisions]
    before = ready.read("migration/F-001/baseline.json")
    ready.json_file("migration/F-001/baseline.json", {**before, "time": "2026-12-14T01:00:00Z"})
    row = current()
    assert row["stage"] == "verify" and row["proof"] is None
    assert row["detail_ext"]["differences"] == []


def test_data_seen_on_one_side_only_is_a_difference(ready: Home):
    """The legacy side shows its data, the new side cannot: that is not hidden, it is a difference to decide."""
    cfg = ready.read(".modernize/config.json")
    next(c for c in cfg["components"] if c["side"] == "legacy")["commands"]["observe"] = OBSERVE
    ready.json_file(".modernize/config.json", cfg)
    ready.cm("baseline", "F-001")
    register(ready)
    result = ready.cm("verify", "F-001").json()
    assert [d["path"] for d in result["differences"]] == ["cancel/data"]
    same = next(c for c in proof_of(ready)["checks"] if c["name"] == "ベースラインと同じ振る舞い")
    assert same["status"] == "fail"


def test_the_live_seal_check_rehashes_only_what_changed_and_still_sees_a_change(ready: Home):
    from cm import guard, project

    ready.cm("doctor")
    cfg, known = project.load(ready.root), {}
    assert guard.check(ready.root, cfg, known)["state"] == "intact" and known["old-web"]
    path = ready.root / "legacy/orders/src/app/OrderAction.java"
    stamp = path.stat().st_mtime_ns
    path.write_text(path.read_text(encoding="utf-8") + "// changed\n", encoding="utf-8")
    os.utime(path, ns=(stamp + 1_000_000_000, stamp + 1_000_000_000))
    seen = guard.check(ready.root, cfg, known)
    assert seen["state"] == "changed" and seen["changed"] == ["legacy/orders/src/app/OrderAction.java"]
