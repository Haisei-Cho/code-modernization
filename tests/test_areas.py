"""業務 (大分類) and 中分類 of the features: the signs in their order, 共通, folding, and a person's changes (ADR 0022)."""

from __future__ import annotations

import json

from cm import areas, features, merge, views
from conftest import Home
from test_readable import PROJECT, answer, sheets


def page(path: str, *links: str, guard: str | None = None, fields: int = 1) -> tuple[str, dict, list[dict]]:
    """An entry for a page, and its labels: its title, what it asks for, the links on it, and the permission it checks."""
    entry = {"module": path, "path": path, "line": 1, "name": "/" + path, "url": "/" + path, "component": "c"}
    labels = [{"url": "/" + to, "text": f"{to} を開く", "kind": "link", "path": path, "line": 2} for to in links]
    labels += [{"module": path, "text": path, "kind": "title", "path": path, "line": 1}]
    labels += [{"module": path, "text": f"項目{n}", "kind": "field", "path": path, "line": 3 + n} for n in range(fields)]
    if guard:
        labels.append({"module": path, "text": guard, "kind": "guard", "path": path, "line": 1})
    return path, entry, labels


def system(*pages: tuple[str, dict, list[dict]], edges: list[dict] | None = None) -> tuple[dict, dict]:
    g = {"entries": {}, "edges": edges or [], "labels": [], "gaps": []}
    rows = []
    for n, (path, entry, labels) in enumerate(pages, 1):
        g["entries"][f"E{n}"] = entry
        g["labels"] += labels
        rows.append({"id": f"F-{n:03d}", "name": path, "entries": [f"E{n}"], "source": "derived", "evidence": "code", "status": "proposed"})
    return g, {"system": "s", "features": rows}


def test_a_permission_makes_the_業務_a_folder_follows_the_majority_and_a_dotted_permission_gives_the_中分類():
    g, doc = system(page("bill/a.jsp", guard="_billing"), page("bill/b.jsp", guard="_billing"), page("bill/c.jsp"),
                    page("adm/users.jsp", guard="_admin.users"), page("adm/codes.jsp", guard="_admin.codes"), page("misc/x.jsp"))
    areas.assign(g, doc)
    got = {f["name"]: f for f in doc["features"]}
    assert got["bill/a.jsp"]["area"]["key"] == "_billing" and got["bill/a.jsp"]["area"]["by"] == "guard"
    assert "agree" in got["bill/a.jsp"]["area"] and "folder" in got["bill/a.jsp"]["area"]["agree"]
    assert got["bill/c.jsp"]["area"] == {"key": "_billing", "by": "folder", "why": "フォルダ /bill の 2/2 件が _billing"}
    assert got["adm/users.jsp"]["area"]["key"] == "_admin" and got["adm/users.jsp"]["sub"] == {"key": "users", "by": "guard"}
    assert got["misc/x.jsp"]["area"]["key"] == areas.LOOSE and got["misc/x.jsp"]["sub"]["key"] == "/misc"  # one page alone: 未分類
    assert doc["areas"]["_billing"]["name"] == "billing" and doc["areas"]["_admin"]["by"] == "guard"
    summary = areas.summary(doc)
    assert [a["key"] for a in summary] == ["_billing", "_admin", areas.LOOSE]
    assert summary[1]["subs"] == [{"key": "codes", "features": 1}, {"key": "users", "features": 1}]


def test_a_menu_heading_inside_a_業務_is_its_中分類_and_one_over_a_whole_業務_names_it():
    menu = [{"url": "/adm/users.jsp", "text": "User Management", "kind": "menu", "path": "adm/menu.jsp", "line": 5},
            {"url": "/adm/roles.jsp", "text": "User Management", "kind": "menu", "path": "adm/menu.jsp", "line": 5},
            {"url": "/adm/codes.jsp", "text": "Codes", "kind": "menu", "path": "adm/menu.jsp", "line": 9},
            {"url": "/rx/a.jsp", "text": "Prescriptions", "kind": "menu", "path": "main.jsp", "line": 3},
            {"url": "/rx/b.jsp", "text": "Prescriptions", "kind": "menu", "path": "main.jsp", "line": 3}]
    g, doc = system(page("adm/users.jsp", guard="_admin"), page("adm/roles.jsp", guard="_admin"), page("adm/codes.jsp", guard="_admin"),
                    page("adm/x.jsp", guard="_admin"), page("rx/a.jsp", guard="_rx"), page("rx/b.jsp", guard="_rx"))
    g["labels"] += menu
    areas.assign(g, doc)
    got = {f["name"]: f for f in doc["features"]}
    assert got["adm/users.jsp"]["area"]["key"] == "_admin" and got["adm/users.jsp"]["sub"]["key"] == "User Management"
    assert "menu" in got["adm/users.jsp"]["area"]["agree"]
    assert doc["areas"]["_rx"] == {"name": "Prescriptions", "by": "menu"} and doc["areas"]["_admin"]["name"] == "admin"


def test_a_screen_opened_from_three_業務_is_共通_and_a_screen_only_one_feature_opens_is_part_of_it():
    g, doc = system(page("a/1.jsp", "search.jsp", "a/popup.jsp", guard="_a"), page("b/1.jsp", "search.jsp", guard="_b"),
                    page("c/1.jsp", "search.jsp", guard="_c"), page("search.jsp"), page("a/popup.jsp", guard="_a"),
                    page("a/2.jsp", guard="_a"))
    areas.assign(g, doc)
    got = {f["name"]: f for f in doc["features"]}
    assert got["search.jsp"]["area"]["key"] == areas.COMMON and got["search.jsp"]["area"]["by"] == "common"
    assert doc["areas"][areas.COMMON]["name"] == "共通"
    assert merge.together(g, doc) == {"child": 1}
    after = {f["name"]: f for f in doc["features"]}
    assert after["a/1.jsp"]["entries"] == ["E1", "E5"]
    assert after["a/1.jsp"]["parts"] == [{"name": "a/popup.jsp", "entries": ["E5"], "kind": "child", "why": "『a/1.jsp』からだけ開く"}]
    assert "a/popup.jsp" not in after and [f["id"] for f in doc["features"]] == [f"F-{n:03d}" for n in range(1, 6)]
    assert "search.jsp" in after  # 共通 is never put into one of those that open it


LISTED = "大分類,中分類,機能ID,機能名\n受注,受注管理,KNA010,受注登録\n,,KNA011,受注一覧\n,,KNA012,受注出力\n共通,,LOG001,ログオン\n,,ZZZ999,月次集計\n"


def shop(home: Home) -> dict:
    for rel, text in PROJECT.items():
        home.file("legacy/shop/" + rel, text)
    home.file("docs/機能一覧.csv", LISTED)
    spec = {"system": "shop", "goal": "g", "documents": ["docs/機能一覧.csv"],
            "components": [{"id": "old", "side": "legacy", "path": "legacy/shop", "stack": "Struts 1.3"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    assert home.cm("detect").code == 0
    assert home.cm("sources", "documents").code == 0
    out = home.cm("features", "derive")
    assert out.code == 0, out.err
    assert "業務（大分類）" in out.out
    return {f["name"]: f for f in home.read("analysis/features.json")["features"]}


def test_the_list_s_大分類_and_中分類_columns_place_its_features_and_a_person_moves_and_renames_業務(home: Home):
    by = shop(home)
    order, logon = by["受注登録"], by["ログオン"]
    assert order["area"]["key"] == "受注" and order["area"]["by"] == "document" and order["sub"] == {"key": "受注管理", "by": "document"}
    assert by["受注一覧"]["area"]["key"] == "受注" and logon["area"]["key"] == "共通"  # a merged cell holds for the rows below

    home.cm("features", "export")
    book = home.root / "analysis/inventory.xlsx"
    rows = sheets(book)["機能一覧"]
    assert [r[1] for r in rows[1:3]] == ["受注", "受注"] and rows[1][2] == "受注管理"  # listed by 業務, as a 業務機能構成表
    answer(book, {"機能一覧": {logon["id"]: {1: "システム", 2: "認証"}}})
    done = home.cm("features", "import").json()
    assert done["areas"]["moved"] == [logon["id"]]
    now = {f["id"]: f for f in home.read("analysis/features.json")["features"]}
    assert now[logon["id"]]["area"]["by"] == "given" and now[logon["id"]]["sub"] == {"key": "認証", "by": "given"}

    home.file("rename.json", json.dumps({"rename": {"受注": "受注管理業務"}}, ensure_ascii=False))
    renamed = home.cm("features", "areas", "--file", str(home.root / "rename.json"))
    assert renamed.code == 0, renamed.err
    assert renamed.json()["renamed"] == ["受注"]
    again = home.cm("features", "areas").json()  # worked out again: what the list and the person said stays
    assert again["placed"] == {"document": 2, "given": 1, "none": 1}  # the admin screen: no sign but its folder
    doc = home.read("analysis/features.json")
    assert doc["areas"]["受注"] == {"name": "受注管理業務", "by": "given"}
    assert {f["id"]: f for f in doc["features"]}[logon["id"]]["area"]["key"] == "システム"
    assert features.check(home.root, doc) == []


def test_the_packs_read_the_permissions_code_checks_and_the_headings_menu_links_sit_under(tmp_path):
    import guards
    import pagetext

    src = ('public class BillAction {\n  // sec.hasPrivilege(info, "_old", "r") in a comment checks nothing\n  void run() {\n'
           '    if (!sec.hasPrivilege(info, "_billing", "r", null)) throw new X();\n    if (request.isUserInRole("admin")) { }\n'
           '    sec.hasPrivilege(info, "_billing", "w", null);\n    log.info("hasRole(\\"x y\\")");\n  }\n}\n')
    assert [(x["text"], x["line"]) for x in guards.read({"src/BillAction.java": src})] == [("_billing", 4), ("admin", 5)]
    assert [x["text"] for x in guards.read({"A.java": 'x.hasPrivilege(info, "_admin,_admin.document", "w")'})] == ["_admin", "_admin.document"]

    web = tmp_path / "web"
    (web / "WEB-INF").mkdir(parents=True)
    links = lambda folder: "".join(f'<li><a href="{folder}/{i}.jsp">{folder} {i}</a></li>' for i in range(5))  # noqa: E731
    (web / "menu.jsp").write_text(
        '<html><body>\n<security:oscarSec objectName="_admin,_admin.misc" rights="r"><a href="admin/x.jsp">Admin</a></security:oscarSec>\n'
        f"<h3>Billing</h3><ul>{links('billing')}</ul>\n<h3>Schedule</h3><ul>{links('appt')}</ul>\n</body></html>\n", encoding="utf-8")
    (web / "page.jsp").write_text("<html><h3>One</h3><a href='a.jsp'>a</a><h3>Two</h3><a href='b.jsp'>b</a></html>\n", encoding="utf-8")
    labels, _ = pagetext.read(tmp_path, [web / "menu.jsp", web / "page.jsp"], ["web/"])
    menu = {(x["url"], x["text"]) for x in labels if x["kind"] == "menu"}
    assert ("/billing/0.jsp", "Billing") in menu and ("/appt/4.jsp", "Schedule") in menu and len(menu) == 10
    assert not any(x["path"] == "web/page.jsp" for x in labels if x["kind"] == "menu")  # two links are not a menu
    assert {x["text"] for x in labels if x["kind"] == "guard"} == {"_admin", "_admin.misc"}


def test_a_folder_a_few_checked_pages_share_is_not_their_業務():
    pages = [page("misc/a.jsp", guard="_rx"), page("misc/b.jsp", guard="_rx")] + [page(f"misc/{i}.jsp") for i in range(10)]
    g, doc = system(*pages)
    areas.assign(g, doc)
    got = {f["name"]: f["area"] for f in doc["features"]}
    assert got["misc/a.jsp"]["key"] == "_rx" and got["misc/0.jsp"]["key"] != "_rx"  # 2 of 12 do not speak for the folder
    assert got["misc/0.jsp"]["by"] == "folder" and got["misc/0.jsp"]["key"] == "/misc"


def test_a_menu_in_a_header_every_page_includes_does_not_make_its_screens_共通_or_every_page_a_menu():
    menu = [{"url": f"/{a}/{a}.jsp", "text": a, "kind": "link", "path": "header.jsp", "line": 1} for a in "abcdefgh"]
    g, doc = system(*(page(f"{a}/{a}.jsp", *(["a/popup.jsp"] if a == "a" else []), guard=f"_{a}") for a in "abcdefgh"), page("a/popup.jsp", guard="_a"),
                    edges=[{"from": f"{a}/{a}.jsp", "to": "header.jsp", "kind": "include"} for a in "abcdefgh"])
    g["labels"] += menu
    areas.assign(g, doc)
    got = {f["name"]: f for f in doc["features"]}
    assert [got[f"{a}/{a}.jsp"]["area"]["key"] for a in "abcdefgh"] == [f"_{a}" for a in "abcdefgh"]
    ctx = views.Context(g | {"rules": {}, "modules": {}}, doc)
    assert not any(ctx.into.get(got[f"{a}/{a}.jsp"]["id"]) for a in "bcdefgh")  # no 業務関連図 of everything with everything
    assert merge.together(g, doc) == {"child": 1}  # the popup only: what the shared menu opens is no part of another
    assert {f["name"] for f in doc["features"]} == {f"{a}/{a}.jsp" for a in "abcdefgh"}


def test_an_entry_gone_from_the_evidence_does_not_stop_the_業務_or_the_pages():
    g, doc = system(page("bill/a.jsp", guard="_billing"), page("bill/b.jsp", guard="_billing"), page("rx/c.jsp", guard="_rx"))
    g |= {"rules": {}, "modules": {}}
    areas.assign(g, doc)
    doc["features"][0]["entries"].append("E3")  # one of its two, and the only one of another
    doc["features"].pop()
    g = {k: v for k, v in g.items() if not k.startswith("_")} | {"entries": {"E1": g["entries"]["E1"]}}  # read again, without E2 and E3
    features.place(g, doc)
    assert [f["area"]["key"] for f in doc["features"]] == ["_billing", "_billing"]
    ctx = views.Context(g, doc)
    assert {f["id"] for f in views.overview(ctx)["features"]} == {"F-001", "F-002"}
    assert all(views.flow(ctx, i) is not None and views.code(ctx, i) is not None for i in ("F-001", "F-002"))


def test_a_中分類_a_person_emptied_stays_empty():
    g, doc = system(page("adm/users.jsp", guard="_admin.users"), page("adm/codes.jsp", guard="_admin.codes"))
    areas.assign(g, doc)
    areas.edit(doc, {"move": [{"ids": ["F-001"], "area": "_admin", "sub": ""}]})
    areas.assign(g, doc)
    assert [(f.get("sub") or {}).get("key") for f in doc["features"]] == ["", "codes"]
    assert areas.summary(doc)[0]["subs"] == [{"key": "codes", "features": 1}, {"key": "", "features": 1}]


def test_of_permissions_checked_as_often_the_first_on_the_nearest_page_counts_whatever_the_run():
    def guards(path: str, *names: str) -> list[dict]:
        return [{"module": path, "text": n, "kind": "guard", "path": path, "line": 40} for n in names]

    entry = {"module": "conf.xml#/save", "path": "conf.xml", "line": 3, "name": "/save", "url": "/save.do", "component": "c"}
    shown = [("conf.xml#/save", "z/Save.java#run", "dispatch"), ("z/Save.java#run", "z/save.jsp", "render"), ("conf.xml#/save", "y/other.jsp", "render"),
             ("z/save.jsp", "a/links.jsp", "include"), ("z/save.jsp", "b/head.jsp", "include")]
    g, doc = system(("save", entry, guards("a/links.jsp", "_links") + guards("z/Save.java", "_code") + guards("z/save.jsp", "_report", "_admin.reporting")),
                    edges=[{"from": a, "to": b, "kind": k} for a, b, k in shown])
    assert areas.pages(g, ["E1"]) == ["conf.xml", "y/other.jsp", "z/save.jsp", "z/Save.java", "a/links.jsp", "b/head.jsp"]
    areas.assign(g, doc)
    assert doc["features"][0]["area"]["key"] == "_report"  # as written: not by the alphabet, the code or a shared page
