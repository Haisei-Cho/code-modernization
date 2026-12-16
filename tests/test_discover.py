"""Detect → evidence → feature inventory: coverage, confirmation, computed modules, shared modules and order."""

from __future__ import annotations

import json

import pytest

from conftest import Home

SPEC = {"system": "orders", "goal": "g",
        "components": [{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3"}]}


@pytest.fixture
def detected(struts_home: Home) -> Home:
    struts_home.cm("init", "--file", "-", stdin=json.dumps(SPEC))
    assert struts_home.cm("detect").code == 0
    return struts_home


def feature_doc(home: Home):
    return home.read("analysis/features.json")


def test_detect_finds_one_entry_per_dispatch_method(detected: Home):
    names = sorted(e["name"] for f in (detected.root / "analysis/evidence").glob("*.json")
                   for e in json.loads(f.read_text(encoding="utf-8"))["entries"])
    assert names == ["/logon.do", "/order.do?method=cancel", "/order.do?method=form"]


def test_evidence_paths_are_home_relative_and_point_at_real_lines(detected: Home):
    data = next(json.loads(f.read_text(encoding="utf-8")) for f in (detected.root / "analysis/evidence").glob("detect-*-struts1.json"))
    entry = next(e for e in data["entries"] if e["name"].endswith("cancel"))
    assert entry["path"] == "legacy/orders/WEB-INF/struts-config.xml"
    assert entry["module"] == "legacy/orders/WEB-INF/struts-config.xml#/order.cancel"
    assert any(e["to"] == "legacy/orders/src/app/OrderAction.java#cancel" for e in data["edges"])


def test_an_agent_report_is_checked_against_the_real_files(detected: Home):
    good = {"edges": [{"from": "src/app/OrderAction.java#cancel", "to": "db:orders", "kind": "write"}], "gaps": []}
    assert detected.cm("evidence", "add", "--component", "old-web", "--file", "-", stdin=json.dumps(good)).code == 0

    bad_line = {"rules": [{"id": "R-1", "text": "x", "module": "m", "path": "src/app/OrderAction.java", "line": 9999}]}
    result = detected.cm("evidence", "add", "--component", "old-web", "--file", "-", stdin=json.dumps(bad_line))
    assert result.code == 2 and "行番号" in result.err

    no_file = {"rules": [{"id": "R-1", "text": "x", "module": "m", "path": "src/Nope.java", "line": 1}]}
    assert detected.cm("evidence", "add", "--component", "old-web", "--file", "-", stdin=json.dumps(no_file)).code == 2

    bad_kind = {"edges": [{"from": "a", "to": "b", "kind": "magic"}]}
    assert detected.cm("evidence", "add", "--component", "old-web", "--file", "-", stdin=json.dumps(bad_kind)).code == 2


def add_evidence(home: Home, report: dict):
    return home.cm("evidence", "add", "--component", "old-web", "--file", "-", stdin=json.dumps(report))


def test_ids_with_one_possible_meaning_are_corrected_so_the_report_joins_the_map(detected: Home):
    from cm import features

    cancel = feature_entry(detected, "/order.do?method=cancel")
    detected.file("legacy/orders/src/app/OrderDao.java", "class OrderDao {}\n")
    result = add_evidence(detected, {"edges": [
        {"from": "src/app/OrderAction#cancel", "to": "src\\app\\OrderDao#update", "kind": "call"},  # no extension, backslashes
        {"from": "legacy/orders/src/app/OrderDao.java#update", "to": "db:orders", "kind": "write"}]})  # component folder twice
    assert result.code == 0 and result.json()["rejected"] == []
    saved = next(json.loads(f.read_text(encoding="utf-8")) for f in (detected.root / "analysis/evidence").glob("agent-*.json"))
    assert saved["edges"] == [
        {"from": "legacy/orders/src/app/OrderAction.java#cancel", "to": "legacy/orders/src/app/OrderDao.java#update", "kind": "call"},
        {"from": "legacy/orders/src/app/OrderDao.java#update", "to": "db:orders", "kind": "write"}]
    modules, resources = features.closure(features.graph(detected.root), [cancel])
    assert "legacy/orders/src/app/OrderDao.java#update" in modules and resources == ["db:orders"]
    assert result.json()["map"]["entriesReachingData"] >= 1


def test_an_edge_that_cannot_be_checked_is_left_out_and_the_rest_of_the_report_is_kept(detected: Home):
    detected.file("legacy/orders/src/app/Twin.java", "class Twin {}\n")
    detected.file("legacy/orders/src/app/Twin.txt", "twin\n")
    result = add_evidence(detected, {"edges": [
        {"from": "src/app/OrderAction.java#cancel", "to": "db:orders", "kind": "write"},
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/Nope.java", "kind": "call"},
        {"from": "../../outside.java", "to": "src/app/OrderForm.java", "kind": "call"},
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/Twin", "kind": "call"},
        {"from": "src/app/OrderAction.java#cancel", "to": "db:orders", "kind": "call"},
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/OrderForm.java", "kind": "read"},
        {"from": "db:orders", "to": "src/app/OrderForm.java", "kind": "call"}]})
    assert result.code == 0
    data = result.json()
    assert data["edges"] == 1 and len(data["rejected"]) == 6
    reasons = " ".join(r["reason"] for r in data["rejected"])
    for word in ("ファイルがありません", "作業フォルダの外", "複数", "データリソースは使えません", "データリソース（"):
        assert word in reasons
    assert data["map"]["rejectedEdges"] == 6

    rule = {"rules": [{"id": "R-9", "text": "x", "module": "src/app/Nope#x", "path": "src/app/OrderAction.java", "line": 1}]}
    refused = add_evidence(detected, rule)
    assert refused.code == 2 and "module" in refused.err


def test_a_symbol_does_what_its_file_does_and_a_whole_file_reaches_its_symbols():
    from cm import features

    g = {"entries": {"E": {"module": "c.xml#/a"}}, "rules": {}, "gaps": [], "edges": [
        {"from": "c.xml#/a", "to": "A.java", "kind": "dispatch"},     # the detector knows the class only
        {"from": "A.java#run", "to": "S.java#save", "kind": "call"},  # a report knows the method
        {"from": "S.java", "to": "D.java#update", "kind": "call"},    # another report knows the class only
        {"from": "S.java#other", "to": "X.java", "kind": "call"},     # another part of S that this entry never uses
        {"from": "D.java#update", "to": "db:t", "kind": "write"},
        {"from": "Z.java#q", "to": "Y.java", "kind": "call"}]}
    modules, resources = features.closure(g, ["E"])
    assert modules == sorted(["c.xml#/a", "A.java", "A.java#run", "S.java#save", "S.java", "D.java#update"])
    assert resources == ["db:t"]
    health = features.health(g)
    assert health["entriesReachingData"] == 1 and health["edgesNoEntryReaches"] == 2
    assert health["unreachedFrom"] == ["S.java#other", "Z.java#q"]


def test_derive_and_check_wants_every_entry_claimed(detected: Home):
    assert detected.cm("features", "derive").code == 0
    assert detected.cm("features", "check").code == 0
    doc = feature_doc(detected)
    doc["features"].pop()
    detected.json_file("analysis/features.json", doc)
    result = detected.cm("features", "check")
    assert result.code == 2 and "どの機能にも属さない入口" in result.err

    doc["features"].append({"id": "F-009", "name": "ログオン", "entries": [feature_entry(detected, "/logon.do")],
                            "source": "derived", "evidence": "code", "status": "excluded"})
    detected.json_file("analysis/features.json", doc)
    assert "除外には理由" in detected.cm("features", "check").err


def feature_entry(home: Home, name: str) -> str:
    for f in (home.root / "analysis/evidence").glob("detect-*.json"):
        for e in json.loads(f.read_text(encoding="utf-8"))["entries"]:
            if e["name"] == name:
                return e["id"]
    raise AssertionError(name)


def merged(home: Home):
    """Group the three entries into two features by user outcome: order (cancel + form) and logon."""
    home.cm("features", "derive")
    cancel, form, logon = (feature_entry(home, n) for n in ("/order.do?method=cancel", "/order.do?method=form", "/logon.do"))
    doc = {"system": "orders", "features": [
        {"id": "F-001", "name": "注文の取消", "entries": [cancel, form], "source": "derived", "evidence": "triple", "status": "proposed"},
        {"id": "F-002", "name": "ログオン", "entries": [logon], "source": "derived", "evidence": "code", "status": "proposed"}]}
    home.json_file("analysis/features.json", doc)
    return doc


def test_only_features_backed_by_all_three_sources_confirm_automatically(detected: Home):
    merged(detected)
    out = detected.cm("features", "confirm", "--auto").json()
    assert out["confirmed"] == ["F-001"] and out["needsReview"] == ["F-002"]

    assert detected.cm("features", "confirm", "--ids", "F-002").json()["confirmed"] == ["F-002"]


def test_modules_are_computed_from_the_entries_and_shared_modules_found(detected: Home):
    merged(detected)
    detected.cm("features", "confirm", "--auto")
    detected.cm("features", "confirm", "--ids", "F-002")
    shown = detected.cm("features", "show", "--json").json()
    order, logon = shown["features"]
    assert "legacy/orders/src/app/OrderAction.java#cancel" in order["modules"]
    assert "legacy/orders/src/app/LogonAction.java#execute" in logon["modules"]
    # both features need the same form class and JSP, so those are shared and built once
    assert set(shown["shared"]) == {"legacy/orders/src/app/OrderForm.java", "legacy/orders/pages/order.jsp"}


def test_order_starts_with_the_feature_needing_the_fewest_modules_and_reuses_shared_ones(detected: Home):
    merged(detected)
    detected.cm("features", "confirm", "--auto")
    detected.cm("features", "confirm", "--ids", "F-002")
    steps = detected.cm("features", "order").json()
    assert [s["id"] for s in steps] == ["F-002", "F-001"]
    assert "legacy/orders/pages/order.jsp" in steps[1]["reused"]


def test_status_walks_from_intake_to_discovery_to_the_first_baseline(struts_home: Home):
    assert struts_home.cm("status", "--json").json()["next"]["command"].endswith("modernize")
    struts_home.cm("init", "--file", "-", stdin=json.dumps(SPEC))
    assert struts_home.cm("status", "--json").json()["next"]["command"].endswith("modernize-discover")
    struts_home.cm("detect")
    struts_home.cm("features", "derive")
    assert "未確定" in struts_home.cm("status", "--json").json()["next"]["reason"]
    merged(struts_home)
    struts_home.cm("features", "confirm", "--auto")
    struts_home.cm("features", "confirm", "--ids", "F-002")
    nxt = struts_home.cm("status", "--json").json()["next"]
    assert nxt["command"] == "/code-modernization:modernize-baseline F-002"
    assert "REPORT.html" and (struts_home.root / "REPORT.html").is_file()
