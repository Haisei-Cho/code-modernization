"""Batch and browser observation, starting systems, test reports and canary, sources, the hook, hardening, the target pack."""

from __future__ import annotations

import json
import socket
import sys
from pathlib import Path

import pytest

from cm import hook, observe, sources
from conftest import Home, page
from test_flow import RESET, ready, register, routes, stage  # noqa: F401  (ready is a fixture)


def junit(tests=3, failures=0) -> str:
    return f'<testsuite name="s" tests="{tests}" failures="{failures}" errors="0" skipped="0"></testsuite>'


def set_target(home: Home, **changes):
    cfg = home.read(".modernize/config.json")
    comp = next(c for c in cfg["components"] if c["side"] == "target")
    for k, v in changes.items():
        if k == "commands":
            comp["commands"].update(v)
        else:
            comp[k] = v
    home.json_file(".modernize/config.json", cfg)


def write_report(home: Home, tests=3, failures=0):
    home.file("modernized/orders/reports/r.xml", junit(tests, failures))


def test_the_new_systems_tests_are_counted_from_the_reports_and_zero_tests_is_a_failure(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    writer = ["-c", "import pathlib;pathlib.Path('reports').mkdir(exist_ok=True);pathlib.Path('reports/r.xml').write_text('%s')"]
    set_target(ready, testReports=["reports/*.xml"], commands={"test": [sys.executable, writer[0], writer[1] % junit(0)]})
    result = ready.cm("verify", "F-001")
    assert result.code == 2 and "0 件" in result.err

    set_target(ready, commands={"test": [sys.executable, writer[0], writer[1] % junit(5)]})
    out = ready.cm("verify", "F-001").json()
    # the registered class has no comparison or flag to change: the canary cannot run, and says so
    assert out["tests"]["new-web"]["tests"] == 5 and out["tests"]["new-web"]["canary"] == "none"
    assert any("canary" in w for w in out["warnings"])


def test_a_stale_report_is_not_accepted_as_this_runs_result(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    write_report(ready)
    old = ready.root / "modernized/orders/reports/r.xml"
    import os
    os.utime(old, (1_000_000, 1_000_000))
    set_target(ready, testReports=["reports/*.xml"])
    assert "今回の実行で作られていません" in ready.cm("verify", "F-001").err


CODE = "modernized/orders/src/OrderController.java"
CAREFUL = """class OrderController {
    // a comment == is never changed
    boolean empty(int count) { return count == 0; }
    boolean open(boolean closed) { return closed != true; }
    boolean small(int n) { return n >= 1 && n <= 9; }
}
"""


def careful_tests(home: Home, notices: bool = True, builds: bool = True) -> Path:
    """New code with comparisons in it, and a test command that fails when the code is not what was written (or, with
    ``notices`` off, never fails; with ``builds`` off, a changed file leaves no report, as a build failure would).
    Each run is counted in runs.txt."""
    import hashlib

    home.file(CODE, CAREFUL)
    expected = hashlib.sha256(CAREFUL.encode()).hexdigest()
    script = home.root / "tools/check.py"
    home.file("tools/check.py", f"""import hashlib, pathlib, sys
pathlib.Path("runs.txt").open("a").write("x")
same = hashlib.sha256(pathlib.Path("src/OrderController.java").read_bytes()).hexdigest() == {expected!r}
if not same and not {builds!r}:
    sys.exit(1)
pathlib.Path("reports").mkdir(exist_ok=True)
failures = 0 if same or not {notices!r} else 1
pathlib.Path("reports/r.xml").write_text('<testsuite name="s" tests="2" failures="%d" errors="0" skipped="0"></testsuite>' % failures)
""")
    set_target(home, testReports=["reports/*.xml"], commands={"test": [sys.executable, str(script)]})
    return home.root / "modernized/orders/runs.txt"


def test_cm_changes_the_features_code_and_the_tests_must_notice(ready: Home):
    runs = careful_tests(ready)
    ready.cm("baseline", "F-001")
    register(ready)
    out = ready.cm("verify", "F-001").json()
    record = out["tests"]["new-web"]
    assert record["canary"] == "detected" and len(record["mutants"]) == 3
    assert all(m["result"] == "detected" and m["path"] == CODE and m["line"] != 2 for m in record["mutants"])  # comments stay
    assert len({m["line"] for m in record["mutants"]}) == 3 and all(m["from"] != m["to"] for m in record["mutants"])
    assert (ready.root / CODE).read_text(encoding="utf-8") == CAREFUL and not (ready.root / ".modernize/state/canary-pending.json").exists()
    assert runs.read_text() == "xxxx"  # the tests once, then once per change
    # the same code and tests: the canary's answer is kept, the tests run once
    assert ready.cm("verify", "F-001").json()["tests"]["new-web"]["canary"] == "detected" and runs.read_text() == "xxxxx"


def test_a_change_the_tests_do_not_notice_is_named(ready: Home):
    careful_tests(ready, notices=False)
    ready.cm("baseline", "F-001")
    register(ready)
    out = ready.cm("verify", "F-001").json()
    assert out["tests"]["new-web"]["canary"] == "survived"
    assert any("テストが失敗しませんでした" in w and CODE in w for w in out["warnings"])
    check = next(c for c in ready.cm("proof", "F-001").json()["checks"] if "canary" in c["name"])
    assert check["status"] == "gap" and f"{CODE}:" in check["detail"] and "テストを追加" in check["hint"]


def test_a_change_that_does_not_build_says_nothing_about_the_tests(ready: Home):
    runs = careful_tests(ready, builds=False)
    ready.cm("baseline", "F-001")
    register(ready)
    out = ready.cm("verify", "F-001").json()
    assert out["tests"]["new-web"]["canary"] == "unbuilt" and len(runs.read_text()) == 1 + 6  # the tests, then one try per place (6)
    assert (ready.root / CODE).read_text(encoding="utf-8") == CAREFUL


def test_a_canary_cut_off_half_way_is_put_back_by_the_next_command(ready: Home):
    ready.file(".modernize/state/canary/backup", CAREFUL)
    ready.json_file(".modernize/state/canary-pending.json", {"path": CODE, "backup": ".modernize/state/canary/backup"})
    ready.file(CODE, CAREFUL.replace("==", "!="))
    ready.cm("status")
    assert (ready.root / CODE).read_text(encoding="utf-8") == CAREFUL
    assert not (ready.root / ".modernize/state/canary-pending.json").exists()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_system_that_is_down_is_started_and_stopped_again(ready: Home):
    port = free_port()
    ready.file("legacy/orders/site/order.do", "x")
    cfg = ready.read(".modernize/config.json")
    legacy = cfg["components"][0]
    legacy["url"] = f"http://127.0.0.1:{port}"
    legacy["commands"]["start"] = [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", "site"]
    legacy["startTimeout"] = 30
    ready.json_file(".modernize/config.json", cfg)
    assert not observe.is_up(legacy["url"])
    doc = ready.read("migration/F-001/scenarios.json")
    doc["scenarios"][0].update(writes=False)
    doc["scenarios"][0]["steps"] = [{"id": "open", "path": "/site-missing"}, {"id": "open2", "path": "/"}]
    doc["scenarios"][0]["entries"] = ready.entries
    ready.json_file("migration/F-001/scenarios.json", doc)
    result = ready.cm("baseline", "F-001")
    assert result.code in (0, 1), result.err  # it ran: the server answered (404 is an answer)
    assert not observe.is_up(legacy["url"])  # and it is stopped again


def test_start_that_exits_at_once_is_reported_with_its_log(ready: Home):
    port = free_port()
    cfg = ready.read(".modernize/config.json")
    cfg["components"][0].update(url=f"http://127.0.0.1:{port}")
    cfg["components"][0]["commands"]["start"] = [sys.executable, "-c", "print('boom')"]
    ready.json_file(".modernize/config.json", cfg)
    err = ready.cm("baseline", "F-001").err
    assert "start が終了しました" in err and "ログ" in err


# -------------------------------------------------------------- batch / browser

def batch_setup(home: Home, new_text: str):
    old_script = "import pathlib,sys;pathlib.Path('out.txt').write_text('total=3\\n');print('done', *sys.argv[1:])"
    new_script = f"import pathlib,sys;pathlib.Path('out.txt').write_text('{new_text}\\n');print('done', *sys.argv[1:])"
    cfg = home.read(".modernize/config.json")
    cfg["components"][0]["commands"]["batch"] = [sys.executable, "-c", old_script]
    cfg["components"][1]["commands"]["batch"] = [sys.executable, "-c", new_script]
    home.json_file(".modernize/config.json", cfg)
    home.json_file("migration/F-001/scenarios.json", {"scenarios": [{
        "id": "nightly", "kind": "batch", "entries": home.entries, "writes": True,
        "steps": [{"id": "run", "args": ["2026-01-01"], "outputs": ["out.txt"], "expect": 0}]}]})
    (home.root / "modernized/orders").mkdir(parents=True, exist_ok=True)


def test_a_batch_is_compared_by_exit_value_output_and_files(ready: Home):
    batch_setup(ready, "total=3")
    assert ready.cm("baseline", "F-001").code == 0
    register(ready)
    assert ready.cm("verify", "F-001").json()["verdict"] == "PASS"

    batch_setup(ready, "total=4")
    ready.cm("baseline", "F-001", "--restart")  # the legacy side did not change; same baseline
    result = ready.cm("verify", "F-001")
    assert result.code == 1
    diff = result.json()["differences"][0]
    assert diff["path"] == "nightly/run/file:out.txt" and any("total=4" in line for line in diff["excerpt"])


def test_a_batch_scenario_needs_a_batch_command_and_writes_true(ready: Home):
    ready.json_file("migration/F-001/scenarios.json", {"scenarios": [{
        "id": "nightly", "kind": "batch", "entries": ready.entries, "writes": True, "steps": [{"id": "run"}]}]})
    assert "batch コマンドが登録されていません" in ready.cm("baseline", "F-001").err


def fake_probe(title_new: str):
    def probe(spec):
        title = title_new if spec["base"].endswith(NEW_PORT[0]) else "注文"
        return {"steps": {s["id"]: {"status": 200, "path": s["path"], "title": title, "items": {"#msg": ["完了"]},
                                    "downloads": [], "dialogs": [], "consoleErrors": []} for s in spec["steps"]}}
    return probe


NEW_PORT = [""]


def test_a_browser_scenario_records_what_the_page_showed_and_compares_it(ready: Home, systems, monkeypatch):
    _, new = systems
    NEW_PORT[0] = new.url.rsplit(":", 1)[1]
    ready.json_file("migration/F-001/scenarios.json", {"scenarios": [{
        "id": "ui", "kind": "browser", "entries": ready.entries, "writes": True,
        "steps": [{"id": "open", "path": "/order.do?method=form", "capture": ["#msg"], "expect": 200,
                   "actions": [{"fill": "#id", "value": "1"}, {"click": "#go"}]}]}]})
    monkeypatch.setattr(observe, "browser_probe", fake_probe("注文"))
    assert ready.cm("baseline", "F-001").code == 0
    register(ready)
    assert ready.cm("verify", "F-001").json()["verdict"] == "PASS"
    monkeypatch.setattr(observe, "browser_probe", fake_probe("エラー"))
    diffs = ready.cm("verify", "F-001").json()["differences"]
    assert [(d["path"], d["old"], d["new"]) for d in diffs] == [("ui/open/title", "注文", "エラー")]


def test_browser_actions_must_be_in_a_scenario_that_may_write(ready: Home):
    ready.json_file("migration/F-001/scenarios.json", {"scenarios": [{
        "id": "ui", "kind": "browser", "entries": ready.entries, "writes": False,
        "steps": [{"id": "open", "path": "/", "actions": [{"click": "#go"}]}]}]})
    assert "writes: true" in ready.cm("baseline", "F-001").err


# ------------------------------------------------------------------ sources

@pytest.fixture
def discovered(struts_home: Home, systems):
    old, _ = systems
    old.routes[("GET", "/")] = lambda s: (200, {"Content-Type": "text/html"},
        '<html><title>top</title><a href="/order.do?method=form;jsessionid=Z9">注文</a><a href="/delete.do?id=1">削除</a>'
        '<a href="/orphan.do">x</a><a href="http://elsewhere.example/">out</a></html>')
    old.routes[("GET", "/order.do?method=form")] = lambda s: (200, {"Content-Type": "text/html"}, '<html><title>注文</title><form action="/order.do" method="post"></form></html>')
    old.routes[("GET", "/orphan.do")] = lambda s: (200, {"Content-Type": "text/html"}, "<html>orphan</html>")
    spec = {"system": "orders", "goal": "g", "documents": ["docs/features.md", "docs/screens.csv", "docs/memo.docx"],
            "components": [{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3", "url": old.url}]}
    struts_home.cm("init", "--file", "-", stdin=json.dumps(spec))
    struts_home.file("docs/features.md", "# 機能一覧\n\n| 機能名 | URL |\n|---|---|\n| 注文入力 | /order.do?method=form |\n| 月次集計 | /monthly.do |\n")
    struts_home.file("docs/screens.csv", "画面名,備考\nログオン,/logon.do\n")
    struts_home.file("docs/memo.docx", "not really a docx")
    struts_home.cm("detect")
    return struts_home


def test_documents_are_read_with_positions_and_unreadable_ones_become_gaps(discovered: Home):
    out = discovered.cm("sources", "documents").json()["documents"]
    assert out["candidates"] == 3
    cands = discovered.read("analysis/sources/documents.json")["candidates"]
    assert {(c["name"], c["pos"]) for c in cands} == {("注文入力", "行5"), ("月次集計", "行6"), ("ログオン", "行2")}
    assert any("memo.docx" in g for g in out["gaps"])


def test_a_xlsx_is_read_with_the_standard_library(tmp_path: Path):
    import zipfile
    path = tmp_path / "f.xlsx"
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml", f'<workbook {ns} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="一覧" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<sst {ns}><si><t>機能名</t></si><si><t>URL</t></si><si><t>注文入力</t></si></sst>')
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData><row r="1"><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row><row r="2"><c t="s"><v>2</v></c><c t="inlineStr"><is><t>/order.do</t></is></c></row></sheetData></worksheet>')
    rows = list(sources._rows(path))  # noqa: SLF001
    assert rows[1][0] == "一覧!行2" and rows[1][1] == ["注文入力", "/order.do"]


def test_the_crawl_follows_get_links_only_and_skips_destructive_links_outside_a_test_environment(discovered: Home):
    out = discovered.cm("sources", "crawl").json()["crawl"]
    crawl = discovered.read("analysis/sources/crawl.json")
    paths = {p["path"] for p in crawl["pages"]}
    assert "/order.do?method=form" in paths and "/orphan.do" in paths  # jsessionid was removed by the pack's rule
    assert "/delete.do?id=1" in crawl["skipped"] and out["skipped"] == 1
    assert {"action": "/order.do", "method": "POST"} in next(p for p in crawl["pages"] if p["title"] == "注文")["forms"]
    assert all("elsewhere" not in r for r in crawl["reached"])
    assert not any("ログイン" in g for g in crawl["gaps"])


def test_a_login_form_served_with_200_is_a_gap_of_the_crawl(struts_home: Home, systems):
    old, _ = systems
    old.routes[("GET", "/")] = (200, {"Content-Type": "text/html"}, '<html><title>top</title><form action="/login.do" method="post">'
                                                                    '<input name="user"><input type="PASSWORD" name="pw"></form></html>')
    spec = {"system": "s", "goal": "g", "components": [{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3", "url": old.url}]}
    struts_home.cm("init", "--file", "-", stdin=json.dumps(spec))
    struts_home.cm("sources", "crawl")
    crawl = struts_home.read("analysis/sources/crawl.json")
    assert crawl["pages"][0]["login"] is True
    assert any("ログインが必要な画面があります（ログインのフォーム: /）" in g for g in crawl["gaps"])


def test_an_application_under_a_context_path_is_crawled_and_matched_without_that_path(struts_home: Home, systems):
    old, _ = systems
    html = {"Content-Type": "text/html"}
    old.routes[("GET", "/app/")] = (200, html, '<html><title>top</title><a href="order.do?method=form">注文</a>'
                                               '<a href="/app/orphan.do">x</a><a href="/other/page.html">other app</a></html>')
    old.routes[("GET", "/app/order.do?method=form")] = (200, html, '<html><title>注文</title><a href="/app/">top</a></html>')
    old.routes[("GET", "/app/orphan.do")] = (302, {"Location": "/app/order.do?method=form"}, "")
    spec = {"system": "orders", "goal": "g", "components": [
        {"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3", "url": old.url + "/app"}]}
    struts_home.cm("init", "--file", "-", stdin=json.dumps(spec))
    struts_home.cm("detect")
    struts_home.cm("sources", "crawl")
    crawl = struts_home.read("analysis/sources/crawl.json")
    assert {p["path"]: p["status"] for p in crawl["pages"]} == {"/": 200, "/order.do?method=form": 200, "/orphan.do": 200}  # redirect followed
    assert not any(r.startswith(("/app/", "/other")) for r in crawl["reached"])
    struts_home.cm("features", "derive")
    order = next(f for f in struts_home.read("analysis/features.json")["features"] if f["name"] == "/order.do")
    assert order["evidence"] == "runtime"


def test_derive_grades_each_feature_by_how_many_sources_back_it_and_lists_the_discrepancies(discovered: Home):
    discovered.cm("sources", "all")
    out = discovered.cm("features", "derive")
    assert out.code == 0, out.err
    features = {f["name"]: f for f in discovered.read("analysis/features.json")["features"]}
    # the two operations of one screen are one proposal, named as the list names it; the list gives the screen's URL,
    # the crawl reached one of them
    order = features["注文入力"]
    assert len(order["entries"]) == 2 and order["evidence"] == "triple" and order["source"] == "document"
    assert order["sources"]["document"][0].endswith("行5") and order["named"]["by"] == "document"
    assert order["clues"][0]["how"] == {"url": "/order.do?method=form"}
    assert features["ログオン"]["evidence"] == "document"  # the csv names it; the crawl never reached it
    assert features["ログオン"]["asks"][0]["kind"] == "single"  # a name alone: filled in, for a person to confirm
    gaps = discovered.read("analysis/sources/discrepancies.json")["gaps"]
    assert any("資料のみ" in g and "月次集計" in g for g in gaps)
    assert any("実際の動作のみ" in g and "/orphan.do" in g for g in gaps)
    assert "食い違い" in out.out


def test_a_master_table_matches_by_the_code_the_entry_checks_and_a_list_by_the_title_of_a_page(struts_home: Home, systems):
    old, _ = systems
    html = {"Content-Type": "text/html"}
    old.routes[("GET", "/")] = (200, html, '<html><title>top</title><a href="/order.do?method=form">o</a></html>')
    old.routes[("GET", "/order.do?method=form")] = (200, html, "<html><title>受注の登録</title></html>")
    action = struts_home.root / "legacy/orders/src/app/OrderAction.java"
    action.write_text(action.read_text(encoding="utf-8").replace("saveToken(request);", "saveToken(request); check(Perms.ORDER_ENTRY);"), encoding="utf-8")
    struts_home.file("legacy/orders/src/app/Perms.java", 'class Perms {\n    static final String ORDER_ENTRY = "ORD01";\n    static final String UNUSED = "ZZZ99";\n}\n')
    struts_home.file("docs/menu.csv", "cd_menu,ds_menu,cd_parent\nM0,業務メニュー,\nORD01,受注,M0\nLOG01,ログオン,M0\nZZZ99,廃止された機能,M0\n")
    struts_home.file("docs/screens.md", "# 画面\n\n- 受注の登録\n- 帳票の出力\n")
    spec = {"system": "orders", "goal": "g", "documents": ["docs/menu.csv", "docs/screens.md"],
            "components": [{"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3", "url": old.url}]}
    struts_home.cm("init", "--file", "-", stdin=json.dumps(spec))
    struts_home.cm("detect")
    struts_home.cm("sources", "all")
    out = struts_home.cm("features", "derive")
    assert out.code == 0, out.err
    order = next(f for f in struts_home.read("analysis/features.json")["features"] if f["name"] == "受注")  # the first document's row
    assert order["evidence"] == "triple" and set(order["sources"]["document"]) == {"docs/menu.csv 行3", "docs/screens.md 行3"}
    assert order["agreed"] is True  # the code (menu.csv) and the title (screens.md): two columns agree
    found = struts_home.read("analysis/sources/discrepancies.json")
    assert found["documents"]["docs/menu.csv"] == {"rows": 3, "matched": 1, "by": {"id": 1}, "rowsToSeveral": 0, "severalToOne": 0,
                                                   "withCode": 3, "folders": 1, "rate": 0.33}
    assert not any("業務メニュー" in g for g in found["gaps"])  # a menu folder is not a missing feature
    assert found["documents"]["docs/screens.md"]["by"] == {"title": 1}
    assert "資料 docs/menu.csv: 3 行のうち 1 行が入口と対応（33%、ID・コード 1）" in out.out


# --------------------------------------------------------------------- hook

REPORT = {"cm": "evidence", "component": "old-web", "entries": [
    {"id": "A-1", "name": "ログオン", "module": "src/app/LogonAction.java#execute", "path": "src/app/LogonAction.java", "line": 1}]}


def agent_text(report) -> str:
    return "調べました。\n```json\n" + json.dumps(report, ensure_ascii=False) + "\n```\n"


def test_the_subagent_stop_hook_saves_a_valid_report_and_rejects_a_false_one(ready: Home, tmp_path):
    out = ready.cm("hook", "subagent-stop", stdin=json.dumps({"cwd": str(ready.root), "agentName": "legacy-analyst", "response": agent_text(REPORT)}))
    assert out.code == 0 and "保存しました" in json.loads(out.out)["reason"]
    saved = [json.loads(f.read_text(encoding="utf-8")) for f in (ready.root / "analysis/evidence").glob("agent-*.json")]
    assert saved and saved[0]["source"] == "hook:legacy-analyst"

    bad = {**REPORT, "entries": [{**REPORT["entries"][0], "line": 9999}]}
    out = ready.cm("hook", "subagent-stop", stdin=json.dumps({"cwd": str(ready.root), "last_assistant_message": agent_text(bad)}))
    assert out.code == 0 and "拒否" in json.loads(out.out)["reason"]
    log = [json.loads(line) for line in (ready.root / ".modernize/state/hook-log.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [e["accepted"] for e in log] == [True, False]

    loose = {**REPORT, "edges": [{"from": "src/app/LogonAction.java#execute", "to": "src/app/Gone.java", "kind": "call"}]}
    out = ready.cm("hook", "subagent-stop", stdin=json.dumps({"cwd": str(ready.root), "response": agent_text(loose)}))
    assert "保存しました" in json.loads(out.out)["reason"] and "除外" in json.loads(out.out)["reason"]


def test_the_hook_never_fails_and_ignores_what_is_not_a_report(ready: Home):
    assert ready.cm("hook", "subagent-stop", stdin="not json").code == 0
    assert ready.cm("hook", "subagent-stop", stdin=json.dumps({"cwd": str(ready.root), "response": "ただの文章"})).out == ""
    assert hook.find_report('```json\n{"a": 1}\n```') is None


# ------------------------------------------------------------------- harden

def test_hardening_findings_must_point_at_registered_files_and_a_fix_makes_the_feature_re_verify(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    ready.cm("verify", "F-001")
    finding = {"id": "H-1", "category": "xss", "severity": "high", "status": "open", "text": "出力のエスケープ漏れ",
               "path": "modernized/orders/src/OrderController.java", "line": 1}
    ready.json_file("h.json", {"findings": [finding]})
    out = ready.cm("harden", "F-001", "--file", str(ready.root / "h.json"))
    assert out.code == 1 and out.json()["state"] == "open"
    assert stage(ready)["hardening"]["state"] == "open"

    ready.json_file("h.json", {"findings": [{**finding, "path": "legacy/orders/src/app/LogonAction.java"}]})
    assert "登録した実装ファイル" in ready.cm("harden", "F-001", "--file", str(ready.root / "h.json")).err
    ready.json_file("h.json", {"findings": [{**finding, "line": 99}]})
    assert "範囲外" in ready.cm("harden", "F-001", "--file", str(ready.root / "h.json")).err

    ready.file("modernized/orders/src/OrderController.java", "class OrderController { /* escaped */ }\n")
    assert stage(ready)["stage"] == "migrate"  # the fix changed registered code: register and compare again
    register(ready)
    assert ready.cm("verify", "F-001").code == 0
    ready.json_file("h.json", {"findings": [{**finding, "status": "fixed"}]})
    assert ready.cm("harden", "F-001", "--file", str(ready.root / "h.json")).json()["state"] == "clean"
    assert stage(ready)["hardening"]["state"] == "clean"


# --------------------------------------------------------------------- pack

def test_the_target_pack_is_valid_and_active_for_its_technology(struts_home: Home, systems):
    assert struts_home.cm("packs", "check").code == 0
    spec = {"system": "orders", "goal": "g", "components": [
        {"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Struts 1.3"},
        {"id": "new-web", "side": "target", "path": "modernized/orders", "stack": "Spring Boot 3.4"}]}
    assert set(struts_home.cm("init", "--file", "-", stdin=json.dumps(spec)).json()["activePacks"]) == {"struts1", "java", "javaee", "spring-boot"}
    guide = struts_home.cm("guide", "migrate").out
    assert "リダイレクト" in guide and "Spring" in guide


def test_the_new_sides_pack_says_what_to_change_and_the_tests_themselves_are_left_alone(tmp_path: Path):
    from cm import quality

    pack = json.loads((Path(__file__).parents[1] / "plugin/skills/pack-spring-boot/pack.json").read_text(encoding="utf-8"))
    code = {"app/src/main/java/Order.java": "import a.b;\n@Bean(x == 1)\nclass Order {\n  int f(int n) { return n + 1; }\n  Order g() { return this.order; }\n}\n",
            "app/src/test/java/OrderTest.java": "class T { void t() { assert 1 == 1; } }\n",
            "app/tests/Other.java": "class O { boolean b = true; }\n",
            "app/README.md": "a == b\n", "lib/Elsewhere.java": "x == y\n"}
    for rel, text in code.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    comp = {"id": "new", "path": "app"}
    rules = quality.settings([{**pack, "components": ["new"]}], comp)
    found = quality.places(tmp_path, comp, {rel: "x" for rel in code}, rules)
    assert {(p["path"], p["line"]) for p in found} == {("app/src/main/java/Order.java", 4), ("app/src/main/java/Order.java", 5)}
    plus = next(p for p in found if p["line"] == 4)
    assert rules["rules"][plus["rule"]]["replace"] == "\\1 - \\2"  # n + 1 becomes n - 1
    # no pack for the new side: the language-neutral rules, still without the tests
    plain = quality.places(tmp_path, comp, {rel: "x" for rel in code}, quality.settings([], comp))
    assert {p["path"] for p in plain} == {"app/src/main/java/Order.java", "app/README.md"}
    # a new-side component this feature changed nothing in has nothing to prove
    other = {"id": "batch", "path": "batch", "commands": {"test": ["never-run"]}}
    assert quality.canary(tmp_path, other, {rel: "x" for rel in code}, "F-001", []) == {"canary": "skipped", "mutants": []}
