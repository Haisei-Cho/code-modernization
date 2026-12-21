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


def calls_the_dao(home: Home) -> None:
    """The fixture Action calls a DAO that writes the orders table (both written for the test, on unchanged lines)."""
    action = home.root / "legacy/orders/src/app/OrderAction.java"
    action.write_text(action.read_text(encoding="utf-8").replace(
        'return mapping.findForward("done");', 'new OrderDao().update(); return mapping.findForward("done");'), encoding="utf-8")
    home.file("legacy/orders/src/app/OrderDao.java", 'class OrderDao {\n    void update() { run("UPDATE orders SET status = 9"); }\n}\n')


def test_ids_with_one_possible_meaning_are_corrected_so_the_report_joins_the_map(detected: Home):
    from cm import features

    cancel = feature_entry(detected, "/order.do?method=cancel")
    calls_the_dao(detected)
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
    calls_the_dao(detected)
    result = add_evidence(detected, {"edges": [
        {"from": "src/app/OrderDao.java#update", "to": "db:orders", "kind": "write"},
        {"from": "src/app/OrderDao.java#update", "to": "db:customers", "kind": "write"},  # not in the code
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/Nope.java", "kind": "call"},
        {"from": "../../outside.java", "to": "src/app/OrderForm.java", "kind": "call"},
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/Twin", "kind": "call"},
        {"from": "src/app/OrderAction.java#cancel", "to": "db:orders", "kind": "call"},
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/OrderForm.java", "kind": "read"},
        {"from": "db:orders", "to": "src/app/OrderForm.java", "kind": "call"}]})
    assert result.code == 0
    data = result.json()
    assert data["edges"] == 1 and len(data["rejected"]) == 7
    reasons = " ".join(r["reason"] for r in data["rejected"])
    for word in ("ファイルがありません", "作業フォルダの外", "複数", "データリソースは使えません", "データリソース（",
                 "src/app/OrderDao.java に、呼び出し先の名前（customers）が書かれていません"):
        assert word in reasons
    assert data["map"]["rejectedEdges"] == 7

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
    # the form class and the JSP are built for F-002 and reused by F-001 (counts: `features show` lists the modules)
    assert steps[1]["reused"] == 2 and steps[0]["reused"] == 0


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


def test_an_agent_s_edge_must_be_named_in_its_caller(detected: Home):
    calls_the_dao(detected)
    (detected.root / "legacy/orders/src/app/Report.java").write_bytes(
        "// 受注の集計（Shift_JIS）\nclass Report { String q = \"select * from SALES_2024 s\"; }\n".encode("cp932"))
    result = add_evidence(detected, {"edges": [
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/OrderDao.java#update", "kind": "call"},  # the method's name
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/OrderDao.java", "kind": "call"},         # the file's name
        {"from": "src/app/Report.java", "to": "db:sales_2024", "kind": "read"},                            # any case, any encoding
        {"from": "src/app/OrderAction.java#cancel", "to": "src/app/OrderDao.java#delete", "kind": "call"},
        {"from": "src/app/OrderDao.java#update", "to": "db:order", "kind": "write"},                       # "orders" is not "order"
    ]}).json()
    assert result["edges"] == 3
    assert sorted(r["to"] for r in result["rejected"]) == ["db:order", "src/app/OrderDao.java#delete"]


def test_a_detector_s_edges_are_not_asked_to_be_named(detected: Home):
    """The Struts pack links a DispatchAction's entry to its method although the config never names the Java method."""
    saved = next(json.loads(f.read_text(encoding="utf-8")) for f in (detected.root / "analysis/evidence").glob("detect-*-struts1.json"))
    assert saved["rejected"] == [] and saved["edges"]


def test_each_edge_keeps_who_found_it_and_a_feature_shows_what_only_agents_say(detected: Home):
    from cm import features

    calls_the_dao(detected)
    cancel = feature_entry(detected, "/order.do?method=cancel")
    g = features.graph(detected.root)
    pack_edge = next(e for e in g["edges"] if e["to"] == "legacy/orders/pages/order.jsp")  # the config names the page
    add_evidence(detected, {"edges": [pack_edge | {"from": pack_edge["from"].removeprefix("legacy/orders/"),
                                                   "to": pack_edge["to"].removeprefix("legacy/orders/")},
                                      {"from": "src/app/OrderAction.java#cancel", "to": "src/app/OrderDao.java#update", "kind": "call"},
                                      {"from": "src/app/OrderDao.java#update", "to": "db:orders", "kind": "write"}]})
    g = features.graph(detected.root)
    both = next(e for e in g["edges"] if e["to"] == pack_edge["to"])
    assert both["sources"] == ["agent", "pack:struts1"]
    needs = features.needs(g, {"entries": [cancel]})
    assert needs["agentOnly"] == {"modules": ["legacy/orders/src/app/OrderDao.java#update"], "resources": ["db:orders"]}
    assert features.health(g)["edgesFromAgentsOnly"] == 2


def test_the_pack_source_is_kept_for_detectors(detected: Home):
    result = detected.cm("evidence", "add", "--component", "old-web", "--source", "pack:struts1", "--file", "-", stdin='{"edges": []}')
    assert result.code == 2 and "pack:" in result.err


def test_a_link_made_in_a_config_file_goes_through_that_file(detected: Home):
    """The recipe the analyst agent is given for JNDI names and bean definitions: caller -> config#name -> class."""
    from cm import features

    detected.file("legacy/orders/src/app/Client.java", 'class Client {\n    Object find() { return ctx.lookup("ejb/Order"); }\n}\n')
    detected.file("legacy/orders/META-INF/ejb-jar.xml", "<session><ejb-name>ejb/Order</ejb-name><ejb-class>app.OrderBean</ejb-class></session>\n")
    detected.file("legacy/orders/src/app/OrderBean.java", 'class OrderBean {\n    void load() { q("SELECT * FROM orders"); }\n}\n')
    result = add_evidence(detected, {"edges": [
        {"from": "src/app/Client.java#find", "to": "src/app/OrderBean.java", "kind": "call"},  # Client never names the bean
        {"from": "src/app/Client.java#find", "to": "META-INF/ejb-jar.xml#ejb/Order", "kind": "call"},
        {"from": "META-INF/ejb-jar.xml#ejb/Order", "to": "src/app/OrderBean.java", "kind": "call"},
        {"from": "src/app/OrderBean.java#load", "to": "db:orders", "kind": "read"}]}).json()
    assert result["edges"] == 3 and [r["to"] for r in result["rejected"]] == ["src/app/OrderBean.java"]
    g = features.graph(detected.root)
    g["entries"]["X"] = {"id": "X", "module": "legacy/orders/src/app/Client.java#find"}
    assert features.closure(g, ["X"])[1] == ["db:orders"]


def unreached_code(home: Home) -> None:
    """A job nothing in the map calls, a tool beside it, and a filter: code no entry reaches."""
    home.file("legacy/orders/src/app/NightlyJob.java", "class NightlyJob {\n    void execute() { new OrderDao().update(); }\n}\n")
    home.file("legacy/orders/src/app/OrderDao.java", 'class OrderDao {\n    void update() { run("UPDATE orders SET status = 9"); }\n}\n')
    home.file("legacy/orders/tools/Dump.java", "class Dump {\n    static void main(String[] a) { new OrderDao().update(); }\n}\n")
    home.file("legacy/orders/src/app/AuthFilter.java", "class AuthFilter {\n    void doFilter() { check(); }\n    void check() {}\n}\n")
    edges = [{"from": "src/app/NightlyJob.java#execute", "to": "src/app/OrderDao.java#update", "kind": "call"},
             {"from": "src/app/OrderDao.java#update", "to": "db:orders", "kind": "write"},
             {"from": "tools/Dump.java#main", "to": "src/app/OrderDao.java#update", "kind": "call"},
             {"from": "src/app/AuthFilter.java#doFilter", "to": "src/app/AuthFilter.java#check", "kind": "call"}]
    assert add_evidence(home, {"edges": edges}).json()["edges"] == 4


def test_code_no_entry_reaches_is_listed_by_where_it_starts(detected: Home):
    from cm import features

    unreached_code(detected)
    r = features.roots(features.graph(detected.root))
    starts = {x["file"].removeprefix("legacy/orders/"): x["starts"] for x in r["groups"]}
    # OrderDao is called by both: it is not where anything starts. The error page is a view no action forwards to.
    assert starts == {"src/app/NightlyJob.java": ["execute"], "tools/Dump.java": ["main"], "src/app/AuthFilter.java": ["doFilter"],
                      "pages/error.jsp": ["(ファイル全体)"]}
    # each leads to fewer edges than are worth asking about; the page is asked about all the same
    assert r["unreachedEdges"] == 4 and [x["file"] for x in r["open"]] == ["legacy/orders/pages/error.jsp"]
    out = detected.cm("features", "roots").json()
    assert out["small"] == 3 and out["openFiles"] == 1 and out["openViews"] == 1


def test_a_start_is_explained_reached_by_a_new_entry_or_by_an_interceptor(detected: Home, monkeypatch):
    from cm import features

    monkeypatch.setattr(features, "ROOT_WEIGHT", 1)
    unreached_code(detected)
    assert {x["file"].rpartition("/")[2] for x in features.roots(features.graph(detected.root))["open"]} == {
        "NightlyJob.java", "Dump.java", "AuthFilter.java", "error.jsp"}
    report = {
        "entries": [{"id": "B-NIGHTLY", "name": "夜間バッチ", "module": "src/app/NightlyJob.java#execute", "path": "src/app/NightlyJob.java", "line": 2}],
        "interceptors": [{"id": "I-AUTH", "name": "認証フィルター", "module": "src/app/AuthFilter.java#doFilter",
                          "path": "src/app/AuthFilter.java", "line": 2, "urls": ["*.do"]}],
        "explained": [{"folder": "tools", "kind": "unused", "reason": "開発者が手で実行する調査用の道具", "path": "tools/Dump.java", "line": 2}]}
    assert add_evidence(detected, report).code == 0
    g = features.graph(detected.root)
    r = features.roots(g)
    assert r["views"] == [x["file"] for x in r["open"]] == ["legacy/orders/pages/error.jsp"]  # still asked about
    assert r["unreachedEdges"] == 1  # Dump's call, explained
    assert [x["explained"]["kind"] for x in r["groups"] if "explained" in x] == ["unused"]
    logon = next(i for i, e in g["entries"].items() if e["name"] == "/logon.do")
    assert "legacy/orders/src/app/AuthFilter.java#check" in features.closure(g, [logon])[0]  # every *.do goes through the filter
    assert "legacy/orders/src/app/AuthFilter.java#doFilter" not in features.closure(g, ["B-NIGHTLY"])[0]  # a job has no URL


def test_a_view_no_entry_reaches_is_asked_about_whatever_its_weight(detected: Home):
    """A page that can be opened directly, but that the pack did not make an entry because something names it: if no
    entry reaches it, it is a missed screen or a dead page, though it has no code of its own to weigh."""
    from cm import features

    g = features.graph(detected.root)
    # both pages are named by struts-config: the order page is the actions' view, the error page a global forward no action uses
    assert {"legacy/orders/pages/order.jsp", "legacy/orders/pages/error.jsp"} <= set(g["views"])
    detected.file("legacy/orders/admin/unlock.jsp", "<html>unlock</html>\n")
    detected.file("legacy/orders/tools/report.xml", "<v>admin/unlock.jsp</v>\n")
    view = {"module": "admin/unlock.jsp", "path": "admin/unlock.jsp", "line": 1, "name": "/admin/unlock.jsp", "namedIn": "tools/report.xml"}
    assert add_evidence(detected, {"views": [view]}).json()["views"] == 1
    r = features.roots(features.graph(detected.root))
    assert r["views"] == ["legacy/orders/admin/unlock.jsp", "legacy/orders/pages/error.jsp"]
    assert {(x["file"], x["weight"], x["views"]) for x in r["open"]} == {("legacy/orders/admin/unlock.jsp", 0, 1),
                                                                         ("legacy/orders/pages/error.jsp", 0, 1)}
    assert r["viewFolders"][0] == {"folder": "legacy/orders/admin", "files": 1, "examples": ["unlock.jsp"]}
    out = detected.cm("features", "roots", "--folder", "legacy/orders/admin").json()
    assert out["openViews"] == 2 and out["small"] == 0
    assert out["files"] == [{"file": "legacy/orders/admin/unlock.jsp", "weight": 0, "starts": ["(ファイル全体)"], "views": 1,
                             "namedIn": "legacy/orders/tools/report.xml"}]
    assert detected.cm("features", "derive").code == 0
    assert "直接開けるページ 2 件" in detected.cm("features", "check").out
    dead = {"module": "admin/unlock.jsp", "kind": "unused", "reason": "どの画面からもリンクされていない", "path": "admin/unlock.jsp", "line": 1}
    assert add_evidence(detected, {"explained": [dead]}).code == 0
    assert features.roots(features.graph(detected.root))["views"] == ["legacy/orders/pages/error.jsp"]


def test_an_id_for_inherited_code_is_not_a_root_of_its_own():
    """OrderDao's IDs for what it inherits from Dao have no code of their own: one nothing unreached calls is left out,
    and the inherited code is counted where it is written; one that unreached code calls is part of that code's root."""
    from cm import features

    def calls(src: str, dst: str, kind: str = "call") -> dict:
        return {"from": src, "to": dst, "kind": kind}

    many = lambda src, name: [calls(src, f"db:{name}{i}", "write") for i in range(12)]  # noqa: E731
    edges = [calls("app/Web.java#show", "app/OrderDao.java#find"),
             calls("app/OrderDao.java#find", "app/Dao.java#find", "inherit"), calls("app/Dao.java#find", "db:orders", "read"),
             calls("app/OrderDao.java#persist", "app/Dao.java#persist", "inherit"), *many("app/Dao.java#persist", "p"),
             calls("app/OrderDao.java#flush", "app/Dao.java#flush", "inherit"), *many("app/Dao.java#flush", "f"),
             *many("app/OrderDao.java#own", "o"),
             calls("app/Old.java#run", "app/OrderDao.java#persist")]
    g = {"entries": {"E-1": {"module": "app/Web.java#show", "name": "/show"}}, "edges": edges, "views": {}, "explained": {}}
    r = features.roots(g)
    starts = {x["file"]: x["starts"] for x in r["groups"]}
    assert starts == {"app/OrderDao.java": ["own"], "app/Dao.java": ["flush"], "app/Old.java": ["run"]}
    weight = {x["file"]: x["weight"] for x in r["groups"]}
    assert weight["app/Old.java"] == 1 + 1 + 12  # through OrderDao's ID to the code it inherits
    assert "app/OrderDao.java#find" in features.closure(g, ["E-1"])[0] and "app/Dao.java#find" in features.closure(g, ["E-1"])[0]


def test_an_explanation_needs_a_kind_and_a_reason(detected: Home):
    for bad in ({"module": "src/app/OrderAction.java", "kind": "unused", "path": "src/app/OrderAction.java", "line": 1},
                {"module": "src/app/OrderAction.java", "kind": "boring", "reason": "x", "path": "src/app/OrderAction.java", "line": 1},
                {"folder": "nowhere", "kind": "unused", "reason": "x", "path": "src/app/OrderAction.java", "line": 1}):
        assert add_evidence(detected, {"explained": [bad]}).code == 2, bad
