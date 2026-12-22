"""One 機能 is a screen with its operations and the screens only it opens (ADR 0023): who opens whom as the Java EE pack
reads it, however the link is written, and how the core puts the entries together from it."""

from __future__ import annotations

import json
from pathlib import Path

from cm import areas, describe, features, merge, packs, sources
from conftest import Home
from test_areas import page, system

ROOT = Path(__file__).resolve().parents[1]


def names(doc: dict) -> dict[str, dict]:
    return {f["name"]: f for f in doc["features"]}


def parts(f: dict) -> dict[str, str]:
    return {p["name"]: p["kind"] for p in f.get("parts", [])}


def operation(url: str, *shows: str) -> tuple[str, dict, list[dict]]:
    """An entry a framework runs, whose code may show pages."""
    entry = {"module": f"conf.xml#{url}", "path": "conf.xml", "line": 1, "name": url, "url": url, "component": "c"}
    return url, entry, []


def opens(module: str, *urls: str) -> list[dict]:
    return [{"module": module, "url": u, "path": module if ":" not in module else "data.sql", "line": n} for n, u in enumerate(urls, 1)]


def together(g: dict, doc: dict, **more) -> dict:
    areas.assign(g, doc)
    done = merge.together(g, doc, **more)
    assert sorted(i for f in doc["features"] for i in f["entries"]) == sorted(g["entries"])  # nothing is lost
    return done


def test_the_steps_from_one_screen_are_part_of_it_whatever_the_path_and_an_operation_goes_to_who_calls_it():
    g, doc = system(page("o/list.jsp", fields=2), page("o/detail.jsp"), page("o/history.jsp"), page("o/other.jsp"), operation("/o/save.do"),
                    operation("/o/check.do"))
    g["opens"] = [*opens("o/list.jsp", "/o/detail.jsp?id=", "/o/history.jsp?id="), *opens("o/detail.jsp", "/o/history.jsp?id=", "/o/save.do", "/o/check.do"),
                  *opens("o/other.jsp", "/o/check.do")]
    assert together(g, doc) == {"child": 2, "operation": 2}
    got = names(doc)
    # the history is opened by the list and by its detail: both ways start at the list
    assert set(got) == {"o/list.jsp", "o/other.jsp"}
    assert parts(got["o/list.jsp"]) == {"o/detail.jsp": "child", "o/history.jsp": "child", "/o/save.do": "operation", "/o/check.do": "operation"}
    assert [f["id"] for f in doc["features"]] == ["F-001", "F-002"]


def test_a_form_sent_to_the_operation_that_shows_it_does_not_make_it_part_of_another_that_shows_it_too():
    # after signing in, the first screen is the order form: the order is not a part of signing in
    g, doc = system(operation("/logon.do"), operation("/order.do"), page("top.jsp"))
    g["edges"] = [{"from": f"conf.xml#{u}", "to": "order.jsp", "kind": "render"} for u in ("/logon.do", "/order.do")]
    g["opens"] = opens("order.jsp", "/order.do")
    assert not areas.opened(g, doc["features"])[0].get("F-002") and together(g, doc) == {}


def test_what_a_menu_leads_to_is_a_feature_in_a_small_system_too():
    # a menu asks for nothing and its links carry no data; the list's link does
    g, doc = system(page("menu.jsp", "o/list.jsp", "c/list.jsp", "export.do", fields=0), page("o/list.jsp"), page("c/list.jsp"),
                    page("o/detail.jsp"), operation("/export.do"))
    g["labels"].append({"url": "/o/detail.jsp?id=", "text": "明細を見る", "kind": "link", "path": "o/list.jsp", "line": 9})
    assert together(g, doc) == {"child": 1}
    assert set(names(doc)) == {"menu.jsp", "o/list.jsp", "c/list.jsp", "/export.do"}  # the export shows nothing we know of: still the menu's link
    assert parts(names(doc)["o/list.jsp"]) == {"o/detail.jsp": "child"}


def test_a_screen_that_opens_many_others_is_a_menu_and_its_operations_stay_with_their_results():
    many = [f"m/{n}.jsp" for n in range(areas.HUB + 1)]
    g, doc = system(page("top.jsp", fields=3), *(page(p) for p in many), operation("/m/control.do"), page("m/done.jsp"), page("m/failed.jsp"))
    g["opens"] = [*opens("top.jsp", *(f"/{p}?day=" for p in many), "/m/control.do?day=")]
    g["edges"] = [{"from": "conf.xml#/m/control.do", "to": f"m/{x}.jsp", "kind": "forward"} for x in ("done", "failed")]
    together(g, doc)
    got = names(doc)
    assert set(many) <= set(got) and parts(got["/m/control.do"]) == {"m/done.jsp": "child", "m/failed.jsp": "child"}
    assert "parts" not in got["top.jsp"]


def test_operations_that_show_the_same_screen_are_one_and_a_message_page_joins_nothing():
    shown = {"/s/search.do": "s/list.jsp", "/s/page.do": "s/list.jsp", "/s/delete.do": "s/list.jsp"}
    g, doc = system(*(operation(u) for u in [*shown, "/t/x.do", "/t/y.do"]))
    g["edges"] = [{"from": f"conf.xml#{u}", "to": p, "kind": "render"} for u, p in shown.items()]
    g["edges"] += [{"from": f"conf.xml#{u}", "to": "error.jsp", "kind": "render"} for u in ("/t/x.do", "/t/y.do")]
    g["labels"] += [{"module": "s/list.jsp", "text": "受注一覧", "kind": "title", "path": "s/list.jsp", "line": 1},
                    {"module": "error.jsp", "text": "エラー", "kind": "title", "path": "error.jsp", "line": 1}]
    for f in doc["features"]:
        f["named"] = {"by": "entry", "text": f["name"]}
    assert together(g, doc) == {"screen": 2}
    first = doc["features"][0]
    assert first["name"] == "受注一覧" and first["named"]["by"] == "title" and set(parts(first).values()) == {"screen"}  # named by its screen
    assert {"/t/x.do", "/t/y.do"} < set(names(doc))


def test_the_pages_a_table_lists_are_one_feature_named_by_the_table():
    forms = [f"form/f{n}.jsp" for n in range(merge.FAMILY)]
    g, doc = system(*(page(p) for p in forms), page("form/late.jsp"), page("x/a.jsp", guard="_x"))
    g["opens"] = [*opens("db:FORMS", *(f"/{p}" for p in forms)), *opens("Setup.java", "/form/*.jsp")]
    done = together(g, doc, names={"db:FORMS": {"text": "様式マスタ", "where": "ddl.sql:1"}})
    assert done == {"families": 1, "member": merge.FAMILY + 1}
    family = names(doc)["様式マスタ に登録された画面"]
    assert family["named"]["by"] == "table" and family["asks"][0]["kind"] == "family" and len(family["entries"]) == merge.FAMILY + 1
    assert family["area"]["key"] == "/form" and set(names(doc)) == {family["name"], "x/a.jsp"}
    doc["areas"] = {}
    areas.assign(g, doc)  # worked out again from its pages: it has no entry of its own
    assert names(doc)[family["name"]]["area"]["key"] == "未分類" and names(doc)[family["name"]]["sub"]["key"] == "/form"  # one feature now


def test_what_other_systems_and_schedules_call_is_never_a_part_of_a_screen():
    g, doc = system(page("a.jsp"), operation("/api/orders"), page("night.jsp"))
    g["entries"]["E2"]["caller"] = "system"
    g["entries"]["E3"] = {"module": "Night.java#run", "path": "Night.java", "line": 1, "name": "ジョブ Night"}
    doc["features"][2]["name"] = "ジョブ Night"
    g["opens"] = [*opens("a.jsp", "/api/orders")]
    assert together(g, doc, unwritten={"E1", "E2", "E3"}) == {"unused": 1}  # neither is a candidate for unused: nobody clicks them
    assert set(names(doc)) == {"a.jsp", "/api/orders", "ジョブ Night"} and "unused" in names(doc)["a.jsp"]


def test_a_screen_the_list_leaves_out_goes_to_the_row_that_opens_it_unless_it_stands_alone():
    g, doc = system(page("o/list.jsp", "o/stand.jsp"), page("o/stand.jsp"), page("o/detail.jsp"), page("o/other.jsp"))
    g["opens"] = opens("o/list.jsp", "/o/detail.jsp?id=", "/o/other.jsp?id=")
    for f in doc["features"]:
        f["asks"] = [{"kind": "unlisted", "entries": f["entries"], "text": "一覧にない"}]
    for n in (0, 3):  # two rows of the list
        doc["features"][n] |= {"source": "document", "evidence": "document", "agreed": True}
        doc["features"][n].pop("asks")
    assert together(g, doc) == {"child": 1}
    got = names(doc)
    assert parts(got["o/list.jsp"]) == {"o/detail.jsp": "child"} and got["o/list.jsp"]["agreed"] and got["o/list.jsp"]["evidence"] == "document"
    assert got["o/stand.jsp"]["asks"][0]["kind"] == "unlisted" and "o/other.jsp" in got  # a row is never a part of another


def test_a_screen_with_a_業務_of_its_own_stays_there_when_others_open_it_and_goes_to_no_other_業務():
    g, doc = system(page("rx/main.jsp", guard="_rx"), page("cal.jsp"), *(page(f"{a}/1.jsp", "rx/main.jsp", "cal.jsp", guard=f"_{a}") for a in "abc"),
                    page("rx/print.jsp", guard="_print"))
    g["opens"] = opens("rx/main.jsp", "/rx/print.jsp?id=")
    areas.assign(g, doc)
    got = names(doc)
    assert got["rx/main.jsp"]["area"]["key"] == "_rx" and got["rx/main.jsp"]["area"]["usedBy"] == 3  # not 共通: its own permission says so
    assert got["cal.jsp"]["area"]["key"] == areas.COMMON
    merge.together(g, doc)
    assert "rx/print.jsp" in names(doc)  # another permission: another 業務's screen


def test_a_permission_most_screens_check_stays_general_however_the_screens_are_put_together():
    # 6 screens of _adm are one feature, 4 more are one each: counted as screens, _adm is checked by most of them, before and after
    g, doc = system(*(page(f"x/{n}.jsp", guard="_adm") for n in range(7)), *(page(f"y/{n}.jsp", guard=f"_y{n}") for n in range(3)))
    said = areas.signs(g, doc["features"])["guard"]
    first = doc["features"][0]
    first["parts"] = [{"name": f["name"], "entries": f["entries"]} for f in doc["features"][1:7]]
    first["entries"] = [i for f in doc["features"][:7] for i in f["entries"]]
    doc["features"] = [first, *doc["features"][7:]]
    after = areas.signs(g, doc["features"])["guard"]
    assert {v[0] for v in said.values()} == {v[0] for v in after.values()} == {"_y0", "_y1", "_y2"}


def test_a_rename_keeps_the_parts_and_a_part_taken_out_is_a_feature_again():
    g, doc = system(page("o/list.jsp"), page("o/detail.jsp"), page("o/print.jsp"))
    g["opens"] = opens("o/list.jsp", "/o/detail.jsp?id=", "/o/print.jsp?id=")
    together(g, doc)
    features.regroup(g, doc, {"features": [{"name": "受注照会", "entries": ["E1", "E2", "E3"]}]})
    assert parts(doc["features"][0]) == {"o/detail.jsp": "child", "o/print.jsp": "child"}
    features.regroup(g, doc, {"features": [{"name": "受注票の印刷", "entries": ["E3"]}]})
    got = names(doc)
    assert parts(got["受注照会"]) == {"o/detail.jsp": "child"} and got["受注票の印刷"]["entries"] == ["E3"] and "parts" not in got["受注票の印刷"]


def test_a_url_leads_to_an_entry_by_its_path_its_folder_pattern_or_the_nearest_path_and_to_the_feature_that_shows_a_page():
    g, doc = system(page("o/edit.jsp"), page("tabs/a.jsp"), page("tabs/b.jsp"), operation("/o/save.do?op=add"), operation("/o/show.do"))
    g["views"] = {"o/result.jsp": {"module": "o/result.jsp", "path": "o/result.jsp", "line": 1, "name": "/o/result.jsp", "url": "/o/result.jsp"}}
    g["edges"] = [{"from": "conf.xml#/o/show.do", "to": "o/result.jsp", "kind": "render"}]
    g["labels"] += [{"module": "o/result.jsp", "text": "結果", "kind": "title", "path": "o/result.jsp", "line": 1}]
    g["opens"] = [*opens("x.js", "/tabs/*.jsp", "/main/o/edit.jsp?id=", "/o/save.do"), *opens("o/edit.jsp", "/o/result.jsp?no=")]
    idx = describe.index(g)
    assert set(idx["opens"]) == {"E1", "E2", "E3", "E4"}  # by the end of the path; by the pattern; any operation at that path
    assert [x["module"] for x in idx["views"]["o/result.jsp"]] == ["o/edit.jsp"]
    into, _ = areas.opened(g, doc["features"])
    assert into["F-005"] == {"F-001"}  # who links to the page an operation shows opens that operation's feature


def test_a_page_only_links_name_is_an_entry_and_one_some_code_shows_is_not(home: Home):
    view = lambda p: {"module": p, "path": p, "line": 1, "name": "/" + p, "url": "/" + p}  # noqa: E731
    for p in ("main.jsp", "report.jsp", "done.jsp", "lost.jsp"):
        home.file(p, "x\n")
    home.json_file("analysis/evidence/detect.json", {"component": "c", "source": "pack:p", "entries": [{"id": "E1", **view("main.jsp")}],
                                                     "views": [view(p) for p in ("report.jsp", "done.jsp", "lost.jsp")],
                                                     "edges": [{"from": "main.jsp", "to": "done.jsp", "kind": "include"}],
                                                     "opens": opens("main.jsp", "/report.jsp?y=", "/done.jsp") + opens("lost.jsp", "/lost.jsp")})
    g = features.graph(home.root)
    assert {e["module"] for e in g["entries"].values()} == {"main.jsp", "report.jsp"} and set(g["views"]) == {"done.jsp", "lost.jsp"}


def test_a_url_no_other_file_writes_is_unwritten(home: Home):
    cfg = {"components": [{"id": "c", "side": "legacy", "path": "old"}]}
    for p in ("a/used.jsp", "a/lone.jsp", "a/error.jsp", "b/error.jsp"):
        home.file("old/web/" + p, "<html></html>\n")
    home.file("old/conf.xml", '<action path="/save"/>\n<action path="/gone"/>\n')
    home.file("old/web/a/main.js", "open('used.jsp'); post('/save.do'); go('error.jsp');\n")
    home.file("old/report.xml", "<file>/web/a/lone.jsp: 3 warnings</file>\n")  # a tool's list of the files opens none of them
    entry = lambda url, module: {"url": url, "module": "old/" + module, "path": "old/" + module.partition("#")[0]}  # noqa: E731
    entries = {"used": entry("/a/used.jsp", "web/a/used.jsp"), "lone": entry("/a/lone.jsp", "web/a/lone.jsp"),
               "ea": entry("/a/error.jsp", "web/a/error.jsp"), "eb": entry("/b/error.jsp", "web/b/error.jsp"),
               "save": entry("/save.do", "conf.xml#/save"), "gone": entry("/gone.do", "conf.xml#/gone"), "job": {"name": "夜間", "module": "old/conf.xml", "path": "old/conf.xml"}}
    assert sources.unwritten(home.root, cfg, entries) == {"lone", "eb", "gone"}  # a/error.jsp is the one of that folder


def test_opened_urls_are_checked_like_the_rest_and_only_a_pack_gives_them(home: Home):
    home.file("old/a.jsp", "1\n2\n")
    comp = {"id": "c", "path": "old", "side": "legacy"}
    given = {"opens": [{"module": "a.jsp", "url": "/b.jsp?id=#top", "path": "a.jsp", "line": 2, "text": " 様式  1 "}, {"module": "db:MENU", "url": "/c.jsp", "path": "a.jsp", "line": 1},
                       {"module": "gone.jsp", "url": "/b.jsp", "path": "a.jsp", "line": 1}, {"module": "a.jsp", "url": "b.jsp", "path": "a.jsp", "line": 1},
                       {"module": "a.jsp", "url": "/b.jsp", "path": "a.jsp", "line": 9}, "x"]}
    out = packs.normalise(home.root, comp, given, source="pack:p", agent=False)
    assert out["opens"] == [{"module": "old/a.jsp", "url": "/b.jsp?id=", "path": "old/a.jsp", "line": 2, "text": "様式 1"},
                            {"module": "db:MENU", "url": "/c.jsp", "path": "old/a.jsp", "line": 1}]
    assert len(out["rejected"]) == 4 and all(r["reason"] for r in out["rejected"])
    assert packs.normalise(home.root, comp, given, source="agent")["opens"] == []


# ---------------------------------------------------------------- the pack: links however they are written

PAGES = {
    "WEB-INF/web.xml": "<web-app><servlet><servlet-name>a</servlet-name><servlet-class>x.ActionServlet</servlet-class></servlet>"
                       "<servlet-mapping><servlet-name>a</servlet-name><url-pattern>*.act</url-pattern></servlet-mapping></web-app>\n",
    "order/list.jsp": "<%@ page errorPage=\"/err.jsp\" %>\n<%@ include file=\"head.jsp\" %>\n"
                      "<%-- <a href=\"never.jsp\"> --%>\n<!-- <a href=\"old.jsp\"> -->\n"
                      "<script src=\"<c:out value=\"${ctx}/js/order.js\"/>\"></script><script src=\"<%= ctx %>/js/menu.js.jsp\"></script>\n"
                      "<script><!--\nfunction f(id) { popup(600, 'detail.jsp?id=' + id); // go('dead.jsp')\n  $.post(\"<%=request.getContextPath()%>/order/save.act\"); }\n//--></script>\n"
                      "<form action=\"find.jsp\" onsubmit=\"f(1)\"></form>\n<a href=# onClick=\"window.open('../stock/view.jsp?no=<%=no%>&k=1')\"><img src=x></a>\n",
    "order/tabs.jsp": "<jsp:include page='<%=\"/order/tab/\" + tab.replaceAll(\" \", \"_\") + \".jsp\"%>'/>\n",
    "order/tab/cost.jsp": "<b>c</b>\n", "order/tab/plan.jsp": "<b>p</b>\n", "order/tab/pick.jsp": "<b>k</b>\n",
    "order/head.jsp": "<b>h</b>\n", "order/detail.jsp": "<b>d</b>\n", "order/find.jsp": "<a href=\"tab/pick.jsp\">選ぶ</a>\n",
    "stock/view.jsp": "<b>s</b>\n", "err.jsp": "<b>e</b>\n", "js/menu.js.jsp": "var x;\n",
    "js/order.js": "/* open('dead.jsp') */\nfunction g(t) { location.href = 'print.jsp?t=' + t; load(\"/form/f\" + t + \".jsp\"); }\n",
    "js/lib.js": "function none() {}\n", "order/print.jsp": "<b>p</b>\n", "form/f1.jsp": "<b>1</b>\n",
}


def test_the_pack_reads_the_urls_scripts_forms_java_and_tables_open(tmp_path: Path):
    from test_readable import load

    for rel, text in PAGES.items():
        (tmp_path / "web" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "web" / rel).write_text(text, encoding="utf-8")
    (tmp_path / "Send.java").write_text("package a;\n\n// \"/dead.jsp\"\nclass Send { void f() { r.sendRedirect(ctx + \"/order/list.jsp?m=\" + m); } }\n", encoding="utf-8")
    (tmp_path / "menu.sql").write_text("CREATE TABLE menu (n TEXT);\nINSERT INTO `menu` VALUES (1,'在庫照会','../stock/view.jsp?a=1'),\n(2,'様式','/form/f1.jsp');\n"
                                       "UPDATE x SET y = '/order/find.jsp';\n", encoding="utf-8")
    found = load("plugin/skills/pack-javaee/scripts/detect.py", "javaee_opens").main(tmp_path)
    by: dict[str, dict[str, int]] = {}
    for x in found["opens"]:
        by.setdefault(x["module"].removeprefix("web/"), {})[x["url"]] = x["line"]
    # popups, posts, forms and handlers; not comments, the error page or what is included
    assert by["order/list.jsp"] == {"/order/detail.jsp?id=": 7, "/order/save.act": 8, "/order/find.jsp": 10, "/stock/view.jsp?no=": 11, "/js/menu.js.jsp": 5}
    assert by["js/order.js"] == {"/order/print.jsp?t=": 2, "/form/f*.jsp": 2}  # from the page that loads the script
    assert by["Send.java"] == {"/order/list.jsp?m=": 4}
    assert by["db:menu"] == {"/stock/view.jsp": 2, "/form/f1.jsp": 3}
    assert {x["text"] for x in found["opens"] if x["module"] == "db:menu"} == {"在庫照会", "様式"}
    edges = {(e["from"].removeprefix("web/"), e["to"].removeprefix("web/")) for e in found["edges"] if e["kind"] == "include"}
    # the script that opens pages, the page that is a script, and the tabs nothing else opens by name
    assert edges == {("order/list.jsp", "js/order.js"), ("order/list.jsp", "js/menu.js.jsp"), ("order/tabs.jsp", "order/tab/cost.jsp"), ("order/tabs.jsp", "order/tab/plan.jsp")}
    entries = {e["url"] for e in found["entries"]}
    assert "/order/tab/pick.jsp" in entries and not {"/order/tab/cost.jsp", "/js/menu.js.jsp", "/order/head.jsp"} & entries


def test_the_features_of_a_project_come_out_put_together_the_same_when_worked_out_again(home: Home):
    for rel, text in PAGES.items():
        home.file("old/web/" + rel, text)
    spec = {"system": "s", "goal": "g", "documents": [], "components": [{"id": "c", "side": "legacy", "path": "old", "stack": "Java EE"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    assert home.cm("detect").code == 0
    out = home.cm("features", "derive")
    assert out.code == 0 and "未使用の候補" in out.out, out.err
    doc = home.read("analysis/features.json")
    kinds = {p["name"]: p["kind"] for f in doc["features"] for p in f.get("parts", [])}
    assert kinds["/order/detail.jsp"] == "operation" and doc["together"]["unused"] == sum(1 for f in doc["features"] if "unused" in f)
    assert [("unused" in f) for f in doc["features"]] == sorted("unused" in f for f in doc["features"])  # the candidates last
    before = {f["id"]: (f["area"], f.get("sub")) for f in doc["features"]}
    assert home.cm("features", "areas").code == 0
    assert {f["id"]: (f["area"], f.get("sub")) for f in home.read("analysis/features.json")["features"]} == before


def test_the_業務_pages_stay_when_every_feature_is_confirmed_and_all_does_not_mean_the_unused_candidates(home: Home):
    from cm import dashboard

    for rel, text in PAGES.items():
        home.file("old/web/" + rel, text)
    spec = {"system": "s", "goal": "g", "documents": [], "components": [{"id": "c", "side": "legacy", "path": "old", "stack": "Java EE"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    assert home.cm("detect").code == 0 and home.cm("features", "derive").code == 0
    assert home.cm("features", "confirm").code == 2  # what to confirm is said
    rows = home.read("analysis/features.json")["features"]
    unused = [f["id"] for f in rows if "unused" in f]
    done = home.cm("features", "confirm", "--all").json()
    assert unused and done["unused"] == unused and done["needsReview"] == [] and set(done["confirmed"]) == {f["id"] for f in rows} - set(unused)
    assert f"ほかに未使用の候補が {len(unused)} 件あります" in home.cm("status").out
    assert home.cm("features", "confirm", "--ids", *unused).json() == {"confirmed": unused, "needsReview": []}  # a person says they are used

    snapshot = dashboard.Snapshot(dashboard.build_model(home.root), home.root)
    shown = json.loads(snapshot.areas())
    assert snapshot.rows and {f["status"] for f in shown["features"]} == {"confirmed"} and sum(a["features"] for a in shown["areas"]) == len(rows)
    made = next(f for f in rows if f.get("parts"))
    detail = json.loads(snapshot.proposal(made["id"]))
    assert detail["parts"] == made["parts"] and detail["area"] and detail["flow"]
