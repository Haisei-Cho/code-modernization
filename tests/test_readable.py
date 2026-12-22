"""What a person reads about the code: the labels the packs find (page titles, link and button text, fields, comments,
table comments), how the core joins them to the entries, and how a feature list is matched by clues, none of which
is taken alone as the answer (ADR 0021)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

from conftest import Home

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugin/skills/pack-javaee/scripts"))
sys.path.insert(0, str(ROOT / "plugin/skills/pack-java/scripts"))

import comments  # noqa: E402
import pagetext  # noqa: E402


def load(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- what the packs read

def test_a_page_gives_its_title_the_links_and_buttons_that_lead_somewhere_and_its_fields(tmp_path: Path):
    web = tmp_path / "web"
    (web / "WEB-INF").mkdir(parents=True)
    (web / "order").mkdir()
    (tmp_path / "msg_ja.properties").write_text("menu.list=\\u53d7\\u6ce8\\u4e00\\u89a7\nbtn.save=保存\n", encoding="utf-8")
    (tmp_path / "msg.properties").write_text("menu.list=Orders\n", encoding="utf-8")
    page = web / "order" / "edit.jsp"
    page.write_text(
        '<%-- 受注の入力画面 --%>\n<html><head><title>受注入力</title></head><body>\n'
        '<a href="<%=request.getContextPath()%>/order/list.do?page=1"><bean:message key="menu.list"/></a>\n'
        "<a href=\"#\" onclick=\"popupPage(600, 800, '../customer/find.jsp?id=<%=id%>')\">顧客を探す</a>\n"
        '<a href="http://elsewhere.example/">外のサイト</a>\n'
        '<form action="save.do"><table><tr><td>商品コード：</td><td><input type="text" name="item"></td></tr>\n'
        '<tr><td>数量</td><td><html:text property="count"/></td></tr></table>\n'
        '<input type="hidden" name="token"><input type="submit" value="<bean:message key="btn.save"/>"></form>\n'
        "</body></html>\n", encoding="utf-8")
    labels, counted = pagetext.read(tmp_path, [page, tmp_path / "msg_ja.properties", tmp_path / "msg.properties"], ["web/"])
    got = {(x["kind"], x.get("url"), x["text"]) for x in labels}
    assert ("title", None, "受注入力") in got
    assert ("link", "/order/list.do?page=1", "受注一覧") in got          # code blanked, the message in Japanese first
    assert ("link", "/customer/find.jsp?id=", "顧客を探す") in got        # a script's path, relative to the page
    assert not any("elsewhere" in str(u) for _, u, _ in got)             # another site leads nowhere here
    assert ("button", "/order/save.do", "保存") in got                    # a submit sends its form
    assert {t for k, _, t in got if k == "field"} == {"商品コード", "数量"}   # the text before it, not the hidden one
    assert ("comment", None, "受注の入力画面") in got
    assert next(x for x in labels if x["kind"] == "title")["line"] == 2 and counted["link"] == 2


def test_the_site_s_name_on_every_page_is_not_a_page_s_title(tmp_path: Path):
    pages = []
    for i in range(6):
        p = tmp_path / f"p{i}.jsp"
        p.write_text(f"<html><title>OSCAR</title><h1>画面 {i}</h1></html>\n", encoding="utf-8")
        pages.append(p)
    labels, _ = pagetext.read(tmp_path, pages, [])
    assert sorted(x["text"] for x in labels if x["kind"] == "title") == [f"画面 {i}" for i in range(6)]


def test_comments_say_what_a_class_a_method_and_a_table_are():
    src = ("/* Copyright 2004 */\npackage app;\n\n/**\n * 受注を登録する画面の処理。\n * 詳しくは仕様書を参照。\n * @author someone\n */\n"
           "@SuppressWarnings(\"x\")\npublic class OrderAction extends Base {\n"
           "    /** <pre>\n     * 機能名 : 受注登録\n     * 作成日 : 2005/01/01\n     * </pre> */\n"
           "    public ActionForward save(ActionMapping m) {\n        // the next line\n        run(1);\n        return null;\n    }\n"
           "    // getX(): an accessor says nothing about a feature\n    public String getX() { return x; }\n"
           "    // int a = 1;\n    // return a;\n    void old() { }\n}\n")
    got = {x["module"]: x["text"] for x in comments.java("src/app/OrderAction.java", src)}
    assert got == {"src/app/OrderAction.java": "受注を登録する画面の処理。", "src/app/OrderAction.java#save": "受注登録"}
    ddl = ("CREATE TABLE app.ORDERS (\n  id INT COMMENT 'id'\n) ENGINE=InnoDB COMMENT='受注';\n"
           "-- from update-2016.sql\nCREATE TABLE logs (id INT);\nCOMMENT ON TABLE \"APP\".\"LINES\" IS '受注明細';\n")
    assert {x["module"]: x["text"] for x in comments.ddl("db/ddl.sql", ddl)} == {"db:orders": "受注", "db:lines": "受注明細"}


def test_the_comment_above_an_action_or_its_description_is_said_of_the_entry():
    described = load("plugin/skills/pack-struts1/scripts/detect.py", "struts_detect").described
    from xml.etree import ElementTree as ET

    raw = ('<action-mappings>\n  <!-- KNA010 受注登録 -->\n  <action path="/order" type="a.B"/>\n'
           '  <!-- <action path="/old" type="a.C"/> -->\n  <action path="/new" type="a.C"/>\n'
           '  <action path="/d" type="a.D"><description>帳票の出力</description></action>\n</action-mappings>\n')
    actions = {a.get("path"): a for a in ET.fromstring(raw).iter("action")}

    def at(path):
        return described(raw, r'<action\s[^>]*path\s*=\s*["\']' + path + r'["\']', actions[path])

    assert at("/order") == ("KNA010 受注登録", 2)
    assert at("/new") is None                      # an action commented out is not a description
    assert at("/d") == ("帳票の出力", 6)


# ---------------------------------------------------------------- what the core makes of them

def test_labels_are_checked_like_the_rest_and_an_agent_may_only_add_notes(home: Home):
    from cm import packs

    (home.root / "legacy/app/src").mkdir(parents=True)
    (home.root / "legacy/app/src/A.java").write_text("class A {\n  void run() {}\n}\n", encoding="utf-8")
    comp = {"id": "old", "side": "legacy", "path": "legacy/app"}
    report = {"labels": [
        {"module": "src/A.java#run", "kind": "summary", "text": "  注文を  受け付ける ", "path": "src/A.java", "line": 2},
        {"module": "src/A.java", "kind": "title", "text": "画面", "path": "src/A.java", "line": 1},         # a pack's kind
        {"module": "src/A.java", "kind": "summary", "text": "x", "path": "src/A.java", "line": 9},           # no such line
        {"module": "src/Nope.java", "kind": "question", "text": "x", "path": "src/A.java", "line": 1},       # no such file
        {"kind": "name", "text": "x", "path": "src/A.java", "line": 1}]}                                    # where is it?
    out = packs.normalise(home.root, comp, report, source="agent")
    assert out["labels"] == [{"kind": "summary", "text": "注文を 受け付ける", "module": "legacy/app/src/A.java#run",
                              "path": "legacy/app/src/A.java", "line": 2, "component": "old"}]
    assert len(out["rejected"]) == 4
    pack = packs.normalise(home.root, comp, {"labels": [{"module": "db:orders", "kind": "comment", "text": "受注", "path": "src/A.java", "line": 1},
                                                        {"module": "db:orders", "kind": "title", "text": "受注", "path": "src/A.java", "line": 1},
                                                        {"url": "/a.do", "kind": "link", "text": "A", "path": "src/A.java", "line": 3}]},
                           source="pack:x", agent=False)
    assert [x["kind"] for x in pack["labels"]] == ["comment", "link"] and len(pack["rejected"]) == 1


def graph_of(labels: list[dict], edges: list[dict] | None = None) -> dict:
    entries = {"E1": {"id": "E1", "name": "/order.do", "module": "cfg.xml#/order", "path": "cfg.xml", "line": 1},
               "E2": {"id": "E2", "name": "/order.do?method=save", "module": "cfg.xml#/order.save", "path": "cfg.xml", "line": 1},
               "E3": {"id": "E3", "name": "/list.do", "module": "cfg.xml#/list", "path": "cfg.xml", "line": 5}}
    return {"entries": entries, "edges": edges or [], "labels": labels, "rules": {}, "gaps": []}


def test_a_link_leads_to_the_most_specific_entry_and_a_screen_is_what_an_entry_renders():
    from cm import describe

    lab = lambda kind, text, **at: {"kind": kind, "text": text, "path": "menu.jsp", "line": 1, **at}  # noqa: E731
    g = graph_of([lab("link", "受注", url="/order.do?x=1"), lab("button", "保存", url="/order.do?method=save&id=2"),
                  lab("link", "一覧", url="/list"),                                       # no extension: any at that path
                  lab("title", "受注入力", module="order.jsp"), lab("field", "数量", module="order.jsp"),
                  lab("comment", "受注の処理", module="Order.java")],
                 [{"from": "cfg.xml#/order", "to": "order.jsp", "kind": "render"},
                  {"from": "cfg.xml#/order", "to": "Order.java#run", "kind": "dispatch"}])
    assert [x["text"] for x in describe.texts(g, "E1").get("link", [])] == ["受注"]
    assert [x["text"] for x in describe.texts(g, "E2").get("leads", [])] == ["保存"]   # the save operation's, not the screen's
    assert "leads" not in describe.texts(g, "E1")
    assert [x["text"] for x in describe.texts(g, "E3")["link"]] == ["一覧"]
    assert describe.screens(g, "E1") == ["order.jsp"]
    said = describe.texts(g, "E1")
    assert [x["text"] for x in said["title"]] == ["受注入力"] and [x["text"] for x in said["comment"]] == ["受注の処理"]
    assert describe.name(g, ["E1"]) == {"text": "受注", "by": "link", "agree": [], "where": "menu.jsp:1"}


def test_a_name_is_taken_from_links_then_titles_then_comments_and_an_operation_s_word_is_not_one():
    from cm import describe

    lab = lambda kind, text, **at: {"kind": kind, "text": text, "path": "p.jsp", "line": 3, **at}  # noqa: E731
    links = [lab("link", "編集", url=f"/x{i}.do") for i in range(3)] + [lab("link", "編集", url="/order.do"), lab("link", "OU", url="/order.do")]
    g = graph_of(links + [lab("title", "受注入力画面", module="order.jsp")], [{"from": "cfg.xml#/order", "to": "order.jsp", "kind": "render"}])
    assert describe.name(g, ["E1"])["text"] == "受注入力画面"  # 編集 leads to many places, OU is a shorthand
    assert not describe.nameable("{{$ctrl.alert.heading}}") and not describe.nameable("${order.title}")  # filled in when it runs
    g = graph_of([lab("link", "受注入力", url="/order.do"), lab("title", "受注入力画面", module="order.jsp")],
                 [{"from": "cfg.xml#/order", "to": "order.jsp", "kind": "render"}])
    assert describe.name(g, ["E1"])["agree"] == ["title"]   # 画面 at the end is not a difference
    texts = ["受注の一覧へ", "受注登録", "新しい受注", "受注登録", "受注を追加"]
    g = graph_of([lab("link", t, url="/order.do", line=n) for n, t in enumerate(texts, 1)])
    assert describe.name(g, ["E1"])["text"] == "受注登録"    # the one most links say
    g = graph_of([lab("link", t, url="/order.do", line=n) for n, t in enumerate(texts[:3], 1)])
    assert describe.name(g, ["E1"])["where"] == "p.jsp:1"   # else the first, whatever the run


def test_what_code_does_to_a_table_is_said_as_crud():
    from cm import describe

    edges = [{"from": "a", "to": "db:t", "kind": "read", "ops": ["select"]}, {"from": "b", "to": "db:t", "kind": "write", "ops": ["insert", "update"]},
             {"from": "b", "to": "db:u", "kind": "write", "ops": ["delete"]}, {"from": "b", "to": "db:p", "kind": "write", "ops": ["call"]},
             {"from": "c", "to": "db:v", "kind": "write"}, {"from": "c", "to": "db:w", "kind": "read"}]
    g = {"edges": edges}
    assert describe.crud(g, {"a", "b", "c"}) == {"db:p": "X", "db:t": "CRU", "db:u": "D", "db:v": "W", "db:w": "R"}
    assert describe.crud(g, {"a"}) == {"db:t": "R"}


# ---------------------------------------------------------------- a feature list matched by clues

FEATURE_LIST = "機能ID,機能名\nKNA010,受注登録\nLOG001,ログオン\nKNA011,受注一覧\nKNA012,受注出力\nZZZ999,月次集計\n"
PROJECT = {
    "WEB-INF/web.xml": '<web-app><servlet><servlet-name>action</servlet-name><servlet-class>org.apache.struts.action.ActionServlet</servlet-class>'
                       '</servlet><servlet-mapping><servlet-name>action</servlet-name><url-pattern>*.do</url-pattern></servlet-mapping></web-app>\n',
    "WEB-INF/struts-config.xml": '<struts-config><action-mappings>\n'
                                 '<action path="/order" type="app.OrderAction"><forward name="form" path="/pages/order.jsp"/></action>\n'
                                 '<action path="/logon" type="app.LogonAction"><forward name="ok" path="/pages/menu.jsp"/></action>\n'
                                 '<action path="/export" type="app.ExportAction"/>\n'
                                 '<action path="/admin" type="app.AdminAction"/>\n'
                                 '</action-mappings></struts-config>\n',
    "src/app/OrderAction.java": "package app;\n\nimport org.apache.struts.action.*;\n\n/** 受注を受け付ける（機能ID: KNA010） */\n"
                                "public class OrderAction extends Action {\n    public ActionForward execute(ActionMapping m, ActionForm f, "
                                "Object q, Object r) { new OrderDao().add(); return null; }\n}\n",
    "src/app/OrderDao.java": "package app;\n\npublic class OrderDao {\n    void add() { String sql = \"INSERT INTO orders (id) VALUES (?)\"; }\n}\n",
    "src/app/LogonAction.java": "package app;\n\nimport org.apache.struts.action.*;\n\n/** ログオン */\npublic class LogonAction extends Action {\n"
                                "    public ActionForward execute(ActionMapping m, ActionForm f, Object q, Object r) { return null; }\n}\n",
    "src/app/ExportAction.java": "package app;\n\nimport org.apache.struts.action.*;\n\n/** KNA011 と KNA012 が共通で使う出力 */\n"
                                 "public class ExportAction extends Action {\n    public ActionForward execute(ActionMapping m, ActionForm f, Object q, Object r) { return null; }\n}\n",
    "src/app/AdminAction.java": "package app;\n\nimport org.apache.struts.action.*;\n\npublic class AdminAction extends Action {\n"
                                "    public ActionForward execute(ActionMapping m, ActionForm f, Object q, Object r) { return null; }\n}\n",
    "pages/order.jsp": "<html><title>受注登録</title><form action=\"../order.do\"><td>数量</td><input name=\"n\"><input type=\"submit\" value=\"登録\"></form></html>\n",
    "pages/menu.jsp": "<html><title>メニュー</title><a href=\"<%=ctx%>/order.do\">受注の登録</a> <a href=\"/admin.do\">管理の画面</a></html>\n",
    "db/ddl.sql": "CREATE TABLE orders (id INT) COMMENT='受注';\n",
}


def shop(home: Home) -> dict:
    """The shop with its feature list, detected and its inventory derived; the features by name."""
    for rel, text in PROJECT.items():
        home.file("legacy/shop/" + rel, text)
    home.file("docs/機能一覧.csv", FEATURE_LIST)
    spec = {"system": "shop", "goal": "g", "documents": ["docs/機能一覧.csv"],
            "components": [{"id": "old", "side": "legacy", "path": "legacy/shop", "stack": "Struts 1.3"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    assert home.cm("detect").code == 0
    assert home.cm("sources", "documents").code == 0
    out = home.cm("features", "derive")
    assert out.code == 0, out.err
    assert "名前の出典: 機能一覧の行 3、リンクの文字 1。根拠がそろった案 1 件、人の確認が必要な案 3 件。" in out.out
    return {f["name"]: f for f in home.read("analysis/features.json")["features"]}


def test_rows_of_a_feature_list_are_matched_by_clues_and_two_columns_that_agree_settle_a_feature(home: Home):
    by = shop(home)
    order = by["受注登録"]  # the ID in the class's comment, the name in its screen's title: two columns
    assert order["agreed"] is True and "asks" not in order and set(order["clues"][0]["how"]) == {"id", "name"}
    assert "OrderAction.java:5" in order["clues"][0]["how"]["id"] and "受注登録" in order["clues"][0]["how"]["name"]
    logon = by["ログオン"]  # the name in a comment only
    assert "agreed" not in logon and logon["asks"][0]["kind"] == "single"
    export = by["受注一覧"]  # two rows of the list name the same code: asked, never guessed
    assert export["asks"][0]["kind"] == "conflict" and "受注出力" in export["asks"][0]["text"]
    admin = next(f for f in by.values() if f["source"] == "derived")
    assert admin["named"]["by"] == "link" and admin["name"] == "管理の画面"
    assert admin["asks"][0]["kind"] == "unlisted" and admin["asks"][0]["suggest"] == logon["id"]  # its menu is the logon's screen
    gaps = home.read("analysis/sources/discrepancies.json")["gaps"]
    assert any("資料のみ" in x and "月次集計" in x for x in gaps) and not any("受注出力" in x for x in gaps)
    done = home.cm("features", "confirm", "--auto").json()
    assert done["confirmed"] == [order["id"]] and set(done["needsReview"]) == {logon["id"], export["id"], admin["id"]}

    from cm import dashboard, features

    g, doc = features.graph(home.root), features.load(home.root)
    detail = dashboard.proposal_detail(g, doc, order["id"], {}, {"old": {"url": "http://old.example/app", "testOnly": True}})
    assert detail["named"]["by"] == "document" and detail["tables"] == [{"id": "db:orders", "crud": "C", "label": "受注", "labelAt": "legacy/shop/db/ddl.sql:1"}]
    screen = detail["screens"][0]
    assert screen["title"] == "受注登録" and screen["fields"] == ["数量"] and screen["buttons"] == ["登録"]
    assert set(detail["entries"][0]["words"]) == {"登録", "受注の登録"} and "open" not in detail["entries"][0]  # it writes: not opened from here
    menu = dashboard.proposal_detail(g, doc, logon["id"], {}, {"old": {"url": "http://old.example/app", "testOnly": True}})
    assert menu["entries"][0]["open"] == "http://old.example/app/logon.do"
    brief = home.cm("features", "brief").json()
    assert brief["needDescription"] == 3 and {x["id"] for x in brief["list"]} == {logon["id"], export["id"], admin["id"]}
    one = home.cm("features", "brief", "--id", admin["id"]).json()
    assert one["entries"][0]["module"].endswith("struts-config.xml#/admin") and "summary" in one["report"]


def test_an_agent_s_description_is_kept_and_counted_by_the_hook(home: Home):
    from cm import hook

    for rel, text in PROJECT.items():
        home.file("legacy/shop/" + rel, text)
    spec = {"system": "shop", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/shop", "stack": "Struts 1.3"}]}
    home.cm("init", "--file", "-", stdin=json.dumps(spec))
    report = {"cm": "evidence", "component": "old", "labels": [
        {"module": "WEB-INF/struts-config.xml#/admin", "kind": "summary", "text": "管理者が設定を変える", "path": "src/app/AdminAction.java", "line": 5},
        {"module": "WEB-INF/struts-config.xml#/admin", "kind": "question", "text": "今も使われていますか", "path": "src/app/AdminAction.java", "line": 99}]}
    said = hook.subagent_stop(home.root, {"response": "```json\n" + json.dumps(report, ensure_ascii=False) + "\n```", "agentName": "legacy-analyst"})
    assert "説明・名前・質問 1 件" in said and "確認できなかったもの 1 件" in said


def sheets(book: Path) -> dict[str, list[list[str]]]:
    from cm import sources

    out: dict[str, list[list[str]]] = {}
    for name, _, cells in sources._xlsx_rows(book):
        out.setdefault(name, []).append(cells)
    return out


def answer(book: Path, changes: dict[str, dict[str, dict[int, str]]]) -> None:
    """Write in a workbook as a person would: {sheet: {the ID in the first column: {column: text}}}. Empty cells are
    left out of the file, as a spreadsheet program leaves them."""
    from cm import xlsx

    got = sheets(book)
    for name, rows in changes.items():
        for row in got[name]:
            for col, text in rows.get(row[0], {}).items():
                row += [""] * (col + 1 - len(row))
                row[col] = text
    xlsx.write(book, [{"name": n, "rows": [[c for c in r] for r in rows], "hidden": n == "_cm", "header": n not in ("使い方", "_cm")}
                      for n, rows in got.items()])


def test_the_inventory_is_answered_in_a_workbook_through_the_same_checks(home: Home):
    by = shop(home)
    logon, export, admin, order = by["ログオン"], by["受注一覧"], next(f for f in by.values() if f["source"] == "derived"), by["受注登録"]
    out = home.cm("features", "export").json()
    assert out["features"] == 4 and out["review"] == 3
    book = home.root / "analysis/inventory.xlsx"
    got = sheets(book)
    head, *rows = got["機能一覧"]
    assert head[:6] == ["機能ID", "大分類（業務）", "中分類", "機能名", "判断", "除外の理由"]
    row = {r[0]: dict(zip(head, r)) for r in rows}
    assert row[order["id"]]["根拠"].startswith("そろった（") and "ID: legacy/shop/src/app/OrderAction.java:5" in row[order["id"]]["根拠"] and "orders（受注）C" in row[order["id"]]["データ"]
    assert "受注出力" in row[export["id"]]["確認してほしいこと"] and row[admin["id"]]["名前の出典"].startswith("リンクの文字")
    assert [r[2] for r in got["入口"][1:] if r[0] == admin["entries"][0]] == [admin["id"]]
    assert got["_cm"][0][0] == "fingerprint"

    answer(book, {"機能一覧": {admin["id"]: {4: "除外"}}})  # no reason: refused, and nothing is saved
    refused = home.cm("features", "import")
    assert refused.code == 2 and "除外の理由" in refused.err
    assert home.read("analysis/features.json")["features"] == list(by.values())

    answer(book, {"機能一覧": {admin["id"]: {5: "管理者だけが使う"}, logon["id"]: {4: "確定"}, export["id"]: {3: "帳票出力"}},
                  "入口": {admin["entries"][0]: {}}})
    done = home.cm("features", "import").json()
    assert done["confirmed"] == [logon["id"]] and admin["id"] in done["grouped"]["made"] and done["grouped"]["problems"] == 0
    now = {f["id"]: f for f in home.read("analysis/features.json")["features"]}
    assert now[admin["id"]]["status"] == "excluded" and now[admin["id"]]["reason"] == "管理者だけが使う"
    assert now[export["id"]]["name"] == "帳票出力" and now[export["id"]]["named"]["by"] == "given"
    assert set(done["needsReview"]) == {export["id"]}
    again = home.cm("features", "import")  # written before these answers: about an inventory that is no more
    assert again.code == 2 and "もう一度書き出して" in again.err


def test_an_entry_is_moved_to_a_new_feature_in_the_workbook_and_a_decided_feature_does_not_change(home: Home):
    by = shop(home)
    order, export = by["受注登録"], by["受注一覧"]
    home.cm("features", "confirm", "--auto")
    home.cm("features", "export")
    book = home.root / "analysis/inventory.xlsx"
    answer(book, {"機能一覧": {order["id"]: {3: "受注"}}})
    refused = home.cm("features", "import")
    assert refused.code == 2 and "確定済みの機能は変えられません" in refused.err
    home.cm("features", "export")
    answer(book, {"入口": {export["entries"][0]: {3: "帳票"}}})
    done = home.cm("features", "import").json()
    made = {f["name"]: f for f in home.read("analysis/features.json")["features"]}
    assert made["帳票"]["entries"] == export["entries"] and made["帳票"]["named"] == {"by": "given", "text": "帳票"}
    assert "受注一覧" not in made and done["grouped"]["problems"] == 0


# ---------------------------------------------------------------- the documents as people write them

def read_docs(home: Home, name: str, text: str | None = None) -> dict:
    from cm import sources

    if text is not None:
        home.file(name, text)
    return sources.read_documents(home.root, {"documents": [name]})


def workbook(path: Path, sheets_: dict[str, list[dict[str, str]]], shared: str = "") -> None:
    """A workbook as a spreadsheet program saves it: empty cells are left out, texts are shared strings."""
    import zipfile

    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    texts, parts = [], {}
    for n, rows in enumerate(sheets_.values(), 1):
        out = []
        for r, row in enumerate(rows, 1):
            cells = "".join(f'<c r="{c}{r}" t="s"><v>{texts.append(t) or len(texts) - 1}</v></c>' for c, t in row.items())
            out.append(f'<row r="{r}">{cells}</row>')
        parts[f"xl/worksheets/sheet{n}.xml"] = f"<worksheet {main}><sheetData>{''.join(out)}</sheetData></worksheet>"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/sharedStrings.xml", f"<sst {main}>" + "".join(f"<si>{t if t.startswith('<') else f'<t>{t}</t>'}</si>" for t in texts) + "</sst>")
        z.writestr("xl/workbook.xml", f'<workbook {main} xmlns:r="{rel}"><sheets>'
                   + "".join(f'<sheet name="{s}" sheetId="{n}" r:id="rId{n}"/>' for n, s in enumerate(sheets_, 1)) + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets_) + 1)) + "</Relationships>")
        for name, text in parts.items():
            z.writestr(name, text)


def test_a_title_in_another_column_is_no_header_and_the_reading_of_a_text_is_not_the_text(home: Home):
    typed = '<t>受注入力</t><rPh sb="0" eb="4"><t>ジュチュウニュウリョク</t></rPh><phoneticPr fontId="1"/>'
    runs = '<r><t>受注</t></r><r><rPr><b/></rPr><t>一覧</t></r><rPh sb="0" eb="2"><t>ジュチュウ</t></rPh>'
    workbook(home.root / "list.xlsx", {"画面一覧": [{"B": "画面一覧"}, {}, {"B": "No", "C": "画面ID", "D": "画面名"},
                                                {"B": "1", "C": "KNA010", "D": typed}, {"B": "2", "C": "KNA020", "D": runs}]})
    got = read_docs(home, "list.xlsx")["candidates"]
    assert [(c["name"], c["code"]) for c in got] == [("受注入力", "KNA010"), ("受注一覧", "KNA020")]


def test_a_list_of_tables_ends_where_the_list_of_features_starts(home: Home):
    tables = [{"A": "テーブル名", "B": "論理名"}, {"A": "t_order", "B": "受注"}, {"A": "m_function", "B": "機能マスタ"}]
    listed = [{"A": "機能ID", "B": "機能名"}, {"A": "KNA010", "B": "受注入力"}]
    workbook(home.root / "two.xlsx", {"テーブル一覧": tables, "機能一覧": listed})  # on two sheets
    workbook(home.root / "one.xlsx", {"設計書": [*tables, {}, *listed]})            # one below the other
    home.file("both.md", "| テーブル名 | 論理名 |\n|---|---|\n| t_order | 受注 |\n| m_function | 機能マスタ |\n\n## 機能一覧\n\n"
                         "| 機能ID | 機能名 |\n|---|---|\n| KNA010 | 受注入力 |\n")
    for name in ("two.xlsx", "one.xlsx", "both.md"):
        got = read_docs(home, name)
        assert [(c["name"], c["code"]) for c in got["candidates"]] == [("受注入力", "KNA010")], name
        assert [(t["name"], t["text"]) for t in got["tables"]] == [("t_order", "受注"), ("m_function", "機能マスタ")], name


def test_a_list_whose_only_name_is_a_classification_is_a_list_of_those(home: Home):
    got = read_docs(home, "a.csv", "機能分類,URL\n受注,/order.do\n")["candidates"]
    assert [(c["name"], c["urls"]) for c in got] == [("受注", ["/order.do"])] and "sub" not in got[0]
    got = read_docs(home, "b.csv", "大分類,機能分類,内容\n販売,受注,x\n,出荷,y\n")["candidates"]
    assert [(c["name"], c["area"]) for c in got] == [("受注", "販売"), ("出荷", "販売")]


def test_of_two_ids_that_could_be_read_at_a_place_the_longer_one_is_written_there(home: Home):
    from cm import sources

    ids = sources.Ids(["KNA010", "KNA010A", "SMN020B"])
    said = {"KNA010A 受注照会": ["KNA010A"], "/kna010a.do": ["KNA010A"], "KNA010Action": ["KNA010"], "KNA010AAction": ["KNA010A"],
            "KNA010Bean, KNA010B": ["KNA010", "KNA010"], "KNA0101": [], "XKNA010": [], "smn020b/KNA010": ["SMN020B", "KNA010"]}
    assert {t: [c for c, _ in ids.find(t)] for t in said} == said
    home.file("legacy/app/A.java", "class A {}\n// KNA010A 受注照会\n")
    cfg = {"components": [{"id": "c", "side": "legacy", "path": "legacy/app"}]}
    assert sources.code_mentions(home.root, cfg, ["KNA010", "KNA010A"]) == {"KNA010A": {"legacy/app/A.java": [2]}}


# ---------------------------------------------------------------- what settles a proposal

def matched(cands: list[tuple[str, str, str]], hits: dict[int, dict[str, str]], run: bool) -> dict:
    """The inventory of one entry that these rows (document, name, ID) point at."""
    from cm import features

    g = graph_of([])
    g["entries"] = {"E1": {"name": "x", "module": "x.jsp", "path": "x.jsp", "line": 1, "url": "/x", "component": "c"}}
    rows = [{"file": f, "pos": f"行{n}", "name": name, "urls": [], "text": name, "code": code} for n, (f, name, code) in enumerate(cands, 2)]
    unit = {"key": ("entry", "E1"), "ids": ["E1"], "hits": hits, "run": ["/x"] if run else []}
    return features._inventory(g, "s", rows, {f: n for n, f in enumerate(dict.fromkeys(f for f, _, _ in cands))}, [unit], {}, {})[0]


def test_rows_of_one_list_that_disagree_are_asked_even_when_the_running_system_has_the_screen():
    from cm import features

    doc = matched([("a.csv", "受注登録", "KNA010"), ("a.csv", "受注照会", "KNA011")], {0: {"id": "x:1"}, 1: {"id": "x:2"}}, run=True)
    assert doc["features"][0]["evidence"] == "triple" and [a["kind"] for a in doc["features"][0]["asks"]] == ["conflict"]
    assert len(features.pending_review(doc)) == 1 and features.confirm(doc, None, True) == []
    doc = matched([("a.csv", "受注登録", "KNA010")], {0: {"id": "x:1"}}, run=True)
    assert features.confirm(doc, None, True) == ["F-001"]  # nothing says otherwise


def test_clues_for_rows_of_two_documents_that_name_different_features_do_not_add_up():
    from cm import features

    doc = matched([("a.csv", "受注登録", "KNA010"), ("b.csv", "顧客一覧", "C-1")], {0: {"id": "x:1"}, 1: {"name": "y"}}, run=False)
    ask = doc["features"][0]["asks"][0]
    assert "agreed" not in doc["features"][0] and ask["kind"] == "single" and "b.csv 行3『顧客一覧』" in ask["text"]
    assert features.confirm(doc, None, True) == []
    doc = matched([("a.csv", "受注登録", "KNA010"), ("b.csv", "顧客一覧", "C-1")], {0: {"id": "x:1", "name": "x"}, 1: {"name": "y"}}, run=False)
    assert doc["features"][0]["agreed"] is True  # two columns of one row


# ---------------------------------------------------------------- the workbook takes nothing from a person

def move(home: Home, spec: dict) -> None:
    done = home.cm("features", "areas", "--file", "-", stdin=json.dumps(spec, ensure_ascii=False))
    assert done.code == 0, done.err


def test_a_workbook_written_before_the_業務_changed_is_refused(home: Home):
    ids = sorted(f["id"] for f in shop(home).values())
    move(home, {"move": [{"ids": ids[:2], "area": "受注"}]})
    for change in ({"rename": {"受注": "受注管理"}}, {"move": [{"ids": [ids[2]], "area": "受注"}]}, {"move": [{"ids": [ids[0]], "area": "受注", "sub": "入力"}]}):
        home.cm("features", "export")
        move(home, change)
        before = home.read("analysis/features.json")
        refused = home.cm("features", "import")
        assert refused.code == 2 and "もう一度書き出して" in refused.err and home.read("analysis/features.json") == before


def test_nothing_is_taken_from_a_workbook_that_is_refused(home: Home):
    shop(home)
    doc = home.read("analysis/features.json")
    doc["features"].pop()  # an entry no feature has: nothing can be confirmed
    home.json_file("analysis/features.json", doc)
    home.cm("features", "export")
    ids = [f["id"] for f in doc["features"]]
    answer(home.root / "analysis/inventory.xlsx", {"機能一覧": {ids[0]: {1: "新しい業務"}, ids[1]: {3: "別の名前"}, ids[2]: {4: "確定"}}})
    refused = home.cm("features", "import")
    assert refused.code == 2 and "何も取り込んでいません" in refused.err and home.read("analysis/features.json") == doc


def test_an_answered_workbook_is_kept_when_a_new_one_is_written_and_no_other_file_is_written_over(home: Home):
    shop(home)
    book = home.root / "analysis/inventory.xlsx"
    assert "kept" not in home.cm("features", "export").json()
    assert "kept" not in home.cm("features", "export").json()  # nobody wrote in it
    answer(book, {"機能一覧": {"F-002": {3: "人が書いた名前"}}})
    done = home.cm("features", "export").json()
    kept = book.with_name(done["kept"])
    assert any("人が書いた名前" in r for r in sheets(kept)["機能一覧"]) and not any("人が書いた名前" in r for r in sheets(book)["機能一覧"])
    listed = home.root / "docs/list.xlsx"
    workbook(listed, {"機能一覧": [{"A": "機能ID", "B": "機能名"}]})
    raw = listed.read_bytes()
    refused = home.cm("features", "export", "--file", str(listed))
    assert refused.code == 2 and "上書きしません" in refused.err and listed.read_bytes() == raw


# ---------------------------------------------------------------- an agent's report

def test_a_path_as_the_brief_writes_it_is_accepted_and_a_label_that_is_no_object_is_named(home: Home):
    from cm import hook

    admin = next(f for f in shop(home).values() if f["source"] == "derived")
    brief = home.cm("features", "brief", "--id", admin["id"]).json()
    entry = brief["entries"][0]
    assert entry["path"].startswith("legacy/shop/")
    for name in ("path", "file"):
        label = {"module": entry["module"], "kind": "summary", "text": "管理者が使う", "line": 1, "path": entry["path"] if name == "path" else brief["files"][0]}
        said = hook.subagent_stop(home.root, {"response": "```json\n" + json.dumps({"cm": "evidence", "component": "old", "labels": [label]}) + "\n```"})
        assert "説明・名前・質問 1 件" in said and "除外" not in said
    report = {"cm": "evidence", "component": "old", "labels": ["受注を登録する"]}
    said = hook.subagent_stop(home.root, {"response": "```json\n" + json.dumps(report, ensure_ascii=False) + "\n```"})
    assert "確認できなかったもの 1 件" in said and "受注を登録する" in said
