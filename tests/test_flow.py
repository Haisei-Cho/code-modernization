"""Baseline the old system, register the new code, compare: the heart of the product, against two local HTTP servers."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from conftest import FakeSystem, Home, page

RESET = [sys.executable, "-c", "pass"]


def redirect(location: str):
    return lambda s: (302, {"Location": location, "Set-Cookie": "JSESSIONID=x; Path=/; HttpOnly"}, "")


def routes(system: FakeSystem, post_status=302):
    system.routes[("GET", "/order.do?method=form")] = page
    if post_status == 302:
        system.routes[("POST", "/order.do")] = redirect("/done.do")
    else:
        system.routes[("POST", "/order.do")] = lambda s: (200, {"Content-Type": "text/html"}, "<html>done</html>")
    system.routes[("GET", "/done.do")] = lambda s: (200, {"Content-Type": "text/html"}, "<html>done</html>")


@pytest.fixture
def ready(struts_home: Home, systems):
    """A confirmed one-feature inventory (the order feature), both systems up, a new-code file to register."""
    old, new = systems
    routes(old)
    routes(new)
    spec = {"system": "orders", "goal": "g", "components": [
        {"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3", "url": old.url, "testOnly": True,
         "commands": {"reset": RESET}},
        {"id": "new-web", "side": "target", "path": "modernized/orders", "stack": "Spring Boot", "url": new.url, "testOnly": True,
         "commands": {"reset": RESET, "test": [sys.executable, "-c", "print('ok')"]}}]}
    struts_home.cm("init", "--file", "-", stdin=json.dumps(spec))
    struts_home.cm("detect")
    struts_home.cm("features", "derive")
    ids = {e["name"]: e["id"] for f in (struts_home.root / "analysis/evidence").glob("detect-*.json")
           for e in json.loads(f.read_text(encoding="utf-8"))["entries"]}
    entries = [ids["/order.do?method=form"], ids["/order.do?method=cancel"]]
    struts_home.json_file("analysis/features.json", {"system": "orders", "features": [
        {"id": "F-001", "name": "注文の取消", "entries": entries, "source": "derived", "evidence": "triple", "status": "confirmed"},
        {"id": "F-002", "name": "ログオン", "entries": [ids["/logon.do"]], "source": "derived", "evidence": "triple", "status": "confirmed"}]}
    )
    struts_home.file("modernized/orders/src/OrderController.java", "class OrderController {}\n")
    struts_home.json_file("migration/F-001/scenarios.json", {"scenarios": [{
        "id": "cancel", "entries": entries, "writes": True,
        "steps": [{"id": "open", "path": "/order.do?method=form", "expect": 200},
                  {"id": "submit", "method": "POST", "path": "/order.do", "form": {"method": "cancel", "id": "1"}, "expect": 302}]}]})
    struts_home.entries = entries
    return struts_home


def register(home: Home):
    return home.cm("migrate", "F-001", "--file", "-", stdin=json.dumps({
        "summary": "注文の取消を実装", "files": ["modernized/orders/src/OrderController.java"],
        "mapping": {e: ["modernized/orders/src/OrderController.java"] for e in home.entries}}))


def stage(home: Home, fid="F-001"):
    return next(r for r in home.cm("status", "--json", "--full").json()["features"] if r["id"] == fid)


def test_the_baseline_is_stable_when_volatile_values_are_normalised_away(ready: Home):
    result = ready.cm("baseline", "F-001")
    assert result.code == 0, result.err
    # the session id changes on every request; the pack's rule removes it, so the two legacy runs agree
    assert result.json()["usable"] is True
    baseline = ready.read("migration/F-001/baseline.json")
    hop = baseline["observed"]["cancel"]["steps"]["submit"]["hops"][0]
    assert hop["status"] == 302 and hop["location"] == "/done.do"
    assert hop["cookies"] == [{"name": "JSESSIONID", "attrs": ["httponly", "path=/"]}]  # attributes, never values


def test_an_unnormalised_volatile_value_makes_the_baseline_unusable_and_says_where(ready: Home, systems):
    old, _ = systems
    old.routes[("GET", "/order.do?method=form")] = lambda s: (200, {"Content-Type": "text/html"}, f"<html>time {s.counter}</html>")
    result = ready.cm("baseline", "F-001")
    assert result.code == 1
    drift = result.json()["drift"]
    assert drift[0]["path"].endswith("open/0/body") and drift[0]["excerpt"]
    assert stage(ready)["stage"] == "baseline" and "揺れ" in stage(ready)["detail"]

    # a narrow, named rule in the scenario fixes it
    doc = ready.read("migration/F-001/scenarios.json")
    doc["scenarios"][0]["normalize"] = [{"name": "request-counter", "applies": ["body"], "pattern": "time \\d+", "replace": "time N"}]
    ready.json_file("migration/F-001/scenarios.json", doc)
    assert ready.cm("baseline", "F-001", "--restart").code == 0


def test_a_fixed_baseline_is_not_silently_retaken(ready: Home):
    ready.cm("baseline", "F-001")
    again = ready.cm("baseline", "F-001")
    assert again.code == 2 and "--restart" in again.err


def test_every_entry_needs_a_scenario_and_updates_need_a_resettable_test_environment(ready: Home):
    doc = ready.read("migration/F-001/scenarios.json")
    doc["scenarios"][0]["entries"] = doc["scenarios"][0]["entries"][:1]
    ready.json_file("migration/F-001/scenarios.json", doc)
    assert "シナリオのない入口" in ready.cm("baseline", "F-001").err

    cfg = ready.read(".modernize/config.json")
    cfg["components"][0]["testOnly"] = False
    ready.json_file(".modernize/config.json", cfg)
    doc["scenarios"][0]["entries"] = ready.entries
    ready.json_file("migration/F-001/scenarios.json", doc)
    assert "testOnly" in ready.cm("baseline", "F-001").err


def test_credentials_are_never_accepted_in_a_scenario(ready: Home):
    doc = ready.read("migration/F-001/scenarios.json")
    doc["scenarios"][0]["steps"][1]["form"] = {"user": "u", "password": "hunter2"}
    ready.json_file("migration/F-001/scenarios.json", doc)
    assert "環境変数" in ready.cm("baseline", "F-001").err


def test_verify_passes_when_the_new_system_matches_the_baseline(ready: Home):
    ready.cm("baseline", "F-001")
    assert register(ready).code == 0
    result = ready.cm("verify", "F-001")
    assert result.code == 0, result.out + result.err
    assert result.json()["verdict"] == "PASS" and result.json()["tests"]["new-web"]["status"] == "ok"
    assert stage(ready)["stage"] == "done"


def test_a_missing_redirect_is_a_difference_even_though_the_final_page_is_the_same(ready: Home, systems):
    _, new = systems
    routes(new, post_status=200)  # the new system answers the POST directly instead of redirecting
    ready.cm("baseline", "F-001")
    register(ready)
    result = ready.cm("verify", "F-001")
    assert result.code == 1
    paths = {d["path"]: d for d in result.json()["differences"]}
    status = paths["cancel/submit/0/status"]
    assert (status["old"], status["new"]) == (302, 200)
    assert "cancel/submit/0/location" in paths and "cancel/submit/0/cookies" in paths
    assert stage(ready)["stage"] == "decide"


def test_differences_are_accepted_only_with_a_reason_for_each_and_the_acceptance_goes_stale_with_the_result(ready: Home, systems):
    _, new = systems
    routes(new, post_status=200)
    ready.cm("baseline", "F-001")
    register(ready)
    diffs = ready.cm("verify", "F-001").json()["differences"]

    no_reason = [{"path": d["path"], "reason": ""} for d in diffs]
    assert ready.cm("accept", "F-001", "--file", "-", stdin=json.dumps(no_reason)).code == 2

    ok = [{"path": d["path"], "reason": "PRG をやめて直接応答にした。仕様変更として了承済み"} for d in diffs]
    assert ready.cm("accept", "F-001", "--file", "-", stdin=json.dumps(ok)).code == 0
    # the tests did not run while there were differences: decided, the feature goes back to be compared once more
    assert stage(ready)["stage"] == "verify" and "テスト" in stage(ready)["detail"]
    again = ready.cm("verify", "F-001")
    assert again.code == 0 and again.json()["accepted"] is True and again.json()["tests"]["new-web"]["status"] == "ok"
    assert stage(ready)["stage"] == "done" and "受け入れ済み" in stage(ready)["detail"]

    routes(new)  # fixed afterwards: a new verify is a new result, and the old acceptance no longer applies to anything
    ready.cm("verify", "F-001")
    assert stage(ready)["stage"] == "done" and "一致" in stage(ready)["detail"]


def test_changing_a_registered_file_sends_the_feature_back_before_anything_is_compared(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    ready.cm("verify", "F-001")
    ready.file("modernized/orders/src/OrderController.java", "class OrderController { int changed; }\n")

    assert stage(ready)["stage"] == "migrate" and "OrderController.java" in stage(ready)["detail"]
    assert ready.cm("verify", "F-001").code == 2


def test_regression_follows_shared_new_code_not_the_legacy_layout(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    ready.cm("verify", "F-001")
    # another feature registers the same new file: that is the overlap, and it is reported
    ready.json_file("migration/F-002/scenarios.json", {"scenarios": []})
    other = ready.cm("migrate", "F-002", "--file", "-", stdin=json.dumps({
        "summary": "ログオン", "files": ["modernized/orders/src/OrderController.java"],
        "mapping": {e: ["modernized/orders/src/OrderController.java"] for e in
                    [x for x in ready.read("analysis/features.json")["features"][1]["entries"]]}}))
    assert other.json()["sharesFilesWith"] == ["F-001"]
    # an edit to the shared file by F-002's work invalidates F-001's recorded digest automatically
    ready.file("modernized/orders/src/OrderController.java", "class OrderController { void logon() {} }\n")
    assert stage(ready, "F-001")["stage"] == "migrate"


def test_editing_one_features_name_does_not_invalidate_another_features_baseline(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    ready.cm("verify", "F-001")
    doc = ready.read("analysis/features.json")
    doc["features"][1]["name"] = "ログオン（名称変更）"
    ready.json_file("analysis/features.json", doc)
    assert stage(ready, "F-001")["stage"] == "done"


def test_a_legacy_status_that_differs_from_what_was_expected_stops_the_baseline(ready: Home, systems):
    old, _ = systems
    old.routes[("POST", "/order.do")] = lambda s: (500, {}, "boom")
    result = ready.cm("baseline", "F-001")
    assert result.code == 2 and "想定 302、実際 500" in result.err


def test_a_redirect_to_another_host_is_refused(ready: Home, systems):
    old, _ = systems
    old.routes[("POST", "/order.do")] = redirect("http://example.invalid/x")
    doc = ready.read("migration/F-001/scenarios.json")
    doc["scenarios"][0]["steps"][1]["follow"] = True
    ready.json_file("migration/F-001/scenarios.json", doc)
    result = ready.cm("baseline", "F-001")
    assert result.code == 2 and "別ホスト" in result.err


def compared(home: Home) -> None:
    assert home.cm("baseline", "F-001").code == 0
    register(home)
    assert home.cm("verify", "F-001").json()["verdict"] == "PASS"
    assert stage(home)["stage"] == "done"


def test_a_better_map_keeps_the_baseline(ready: Home):
    """The map grows (a detector improves, an agent fills a gap): the running legacy system is the same, so is what was observed."""
    compared(ready)
    ready.file("legacy/orders/src/app/OrderDao.java", 'class OrderDao {\n    void update() { run("UPDATE orders SET status = 9"); }\n}\n')
    ready.json_file("analysis/evidence/agent-more.json", {"source": "agent", "entries": [], "rules": [], "gaps": [], "edges": [
        {"from": "legacy/orders/src/app/OrderAction.java#cancel", "to": "legacy/orders/src/app/OrderDao.java#update", "kind": "call"},
        {"from": "legacy/orders/src/app/OrderDao.java#update", "to": "db:orders", "kind": "write"}]})
    row = next(r for r in ready.cm("features", "show", "--json").json()["features"] if r["id"] == "F-001")
    assert "db:orders" in row["resources"]  # the feature now reaches the table
    assert stage(ready)["stage"] == "done"
    assert ready.cm("verify", "F-001").code == 0


def test_a_changed_scenario_needs_a_new_baseline_but_a_rule_label_does_not(ready: Home):
    compared(ready)
    doc = ready.read("migration/F-001/scenarios.json")
    rules = [r for f in (ready.root / "analysis/evidence").glob("detect-*.json") for r in json.loads(f.read_text(encoding="utf-8"))["rules"]]
    doc["scenarios"][0]["rules"] = [rules[0]["id"]]  # which rules the scenario checks: nothing it sends changes
    ready.json_file("migration/F-001/scenarios.json", doc)
    assert stage(ready)["stage"] == "done"

    doc["scenarios"][0]["steps"][1]["form"]["id"] = "2"  # a different request: the old observation is not its answer
    ready.json_file("migration/F-001/scenarios.json", doc)
    assert stage(ready)["stage"] == "baseline" and "シナリオが変わった" in stage(ready)["detail"]
    refused = ready.cm("verify", "F-001")
    assert refused.code == 2 and "シナリオが変わった" in refused.err and "cm baseline F-001" in refused.err
    assert ready.cm("baseline", "F-001").code == 0  # not fixed any more: retaken without --restart
    assert ready.cm("verify", "F-001").code == 0 and stage(ready)["stage"] == "done"


def test_a_feature_with_other_entries_needs_a_new_baseline(ready: Home):
    compared(ready)
    doc = ready.read("analysis/features.json")
    doc["features"][0]["entries"] = ready.entries[:1]  # the cancel entry moves to the other feature
    doc["features"][1]["entries"].append(ready.entries[1])
    ready.json_file("analysis/features.json", doc)
    assert stage(ready)["stage"] == "baseline" and "入口が変わった" in stage(ready)["detail"]


def registering(home: Home, fid: str, files: list[str]):
    entries = next(f["entries"] for f in home.read("analysis/features.json")["features"] if f["id"] == fid)
    return home.cm("migrate", fid, "--file", "-", stdin=json.dumps({
        "summary": "実装", "files": files, "mapping": {e: files[:1] for e in entries}}))


def test_a_registration_names_the_changed_files_it_leaves_out(ready: Home):
    """The agent lists what it changed; cm compares the new side with the last registration and names what is missing."""
    assert ready.cm("baseline", "F-001").code == 0  # the new side as it was before any feature was built
    ctrl, helper = "modernized/orders/src/OrderController.java", "modernized/orders/src/OrderHelper.java"
    ready.file(ctrl, "class OrderController { void cancel() {} }\n")
    ready.file(helper, "class OrderHelper {}\n")
    first = registering(ready, "F-001", [ctrl])
    assert first.code == 1 and first.json()["unlisted"] == [helper]
    assert registering(ready, "F-001", [ctrl]).json()["unlisted"] == [helper]  # running it again does not hide it
    done = registering(ready, "F-001", [ctrl, helper])
    assert done.code == 0 and done.json()["unlisted"] == []

    # the next feature starts from there: F-001's files are not its business, the helper it changed again is
    ready.file(helper, "class OrderHelper { int shared; }\n")
    ready.file("modernized/orders/src/Logon.java", "class Logon {}\n")
    second = registering(ready, "F-002", ["modernized/orders/src/Logon.java"])
    assert second.code == 1 and second.json()["unlisted"] == [helper]
    assert registering(ready, "F-002", ["modernized/orders/src/Logon.java", helper]).json()["sharesFilesWith"] == ["F-001"]


@pytest.mark.skipif(not shutil.which("git"), reason="git is not installed")
def test_build_output_that_git_ignores_is_not_named(ready: Home):
    root = ready.root / "modernized/orders"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    ready.file("modernized/orders/.gitignore", "build/\n")
    assert ready.cm("baseline", "F-001").code == 0
    ready.file("modernized/orders/build/OrderController.class", "compiled")
    ready.file("modernized/orders/src/New.java", "class New {}\n")
    result = registering(ready, "F-001", ["modernized/orders/src/OrderController.java"])
    assert result.json()["unlisted"] == ["modernized/orders/src/New.java"]
