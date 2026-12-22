"""The live page's script, run for real in Node against a tiny DOM stand-in: it must draw the model, and draw text as text."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from cm import dashboard

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

MODEL = {"system": "employees", "goal": "G", "version": "v1", "generatedAt": "2026-12-14T01:00:00+00:00",
         "counts": {"total": 2, "done": 1, "proven": 0}, "next": {"command": "/code-modernization:modernize-verify F-001", "reason": "理由"},
         "systems": [{"id": "old-web", "side": "legacy", "url": "http://localhost:18080", "up": True}], "seal": "intact",
         "features": [{"id": "F-001", "name": "<img src=x onerror=alert(1)>", "stage": "done", "detail": "一致", "command": "/code-modernization:modernize-verify F-001",
                       "proof": {"verdict": "PARTLY PROVEN", "checks": [{"id": "fresh", "name": "n", "status": "gap", "detail": "d"}]}, "todo": ["probe"], "detail_ext": {"differences": [], "tests": {}}},
                      {"id": "F-002", "name": "second", "stage": "decide", "detail": "差異 2 件の判断が必要です", "command": "/code-modernization:modernize-verify F-002", "proof": None, "todo": [],
                       "detail_ext": {"differences": [], "tests": {}}}],
         "events": [{"time": "2026-12-14T01:00:00+00:00", "cmd": "verify", "id": "F-001", "code": 0, "note": "PASS"}],
         "assessment": {"components": [{"id": "old", "files": 3, "lines": 1234, "languages": [{"ext": ".java", "files": 2, "lines": 1000}]}],
                        "entries": 12, "modules": 9, "edges": 30, "rules": 2, "shared": [], "hotspots": [{"module": "a/Dao.java", "dependents": 4}]},
         "gaps": ["g1"], "doctor": {"checks": [{"level": "warn", "text": "canary 未登録"}]}}


RUNS = [{"run": "r-00000002", "cmd": "verify", "feature": "F-002", "status": "running", "started": "2026-12-14T01:00:00+00:00",
         "step": "scenario", "note": "シナリオ（旧 1 回目）s3", "i": 3, "n": 10},
        {"run": "r-00000001", "cmd": "baseline", "feature": "F-001", "status": "interrupted", "started": "2026-12-14T00:50:00+00:00",
         "step": "scenario", "note": "シナリオ（旧 2 回目）s1", "i": 1, "n": 4}]


def render(tmp_path: Path, model: dict, **flags) -> dict:
    """The page drawn from what the server sends for ``model``: its summary, and each feature and the map when asked."""
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    snapshot = dashboard.Snapshot(model)
    parts = {"/api/feature/" + fid: json.loads(snapshot.feature(fid)) for fid in snapshot.rows}
    parts["/api/map"] = json.loads(snapshot.map())
    parts["/api/runs"] = RUNS
    parts.update(flags.pop("parts", {}))  # what the server works out when a view asks for it (a proposal's details)
    sent = {"model": json.loads(snapshot.body), "parts": parts, "withMap": "files" in model, **flags}
    out = subprocess.run(["node", str(Path(__file__).with_name("render_page.mjs")), str(tmp_path / "page.js")], input=json.dumps(sent),
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_page_script_draws_the_model_and_never_as_markup(tmp_path: Path):
    drawn = render(tmp_path, MODEL)
    home = drawn["home"]
    assert "/ 2 機能が検収済み" in home and "modernize-verify F-001" in home and drawn["nav"] == "active"
    assert "G3 差異の判断" in home and "F-002" in home and "canary 未登録" in home and "g1" in home
    assert "<img src=x onerror=alert(1)>" in drawn["features"] and "PARTLY PROVEN" in drawn["features"]  # text, not an element
    assert "second" in drawn["searched"] and "<img" not in drawn["searched"]
    assert "second" in drawn["chipped"] and "<img" not in drawn["chipped"]
    assert "cm verify F-001" in drawn["history"] and "PASS" in drawn["history"]
    assert "old-web" in drawn["systems"] and "応答中" in drawn["systems"] and "変更なし" in drawn["seal"]
    assert drawn["navCount"] == "2" and "この機能は一覧にありません" in drawn["missing"]
    # the page tells the server which model it has; an unchanged model comes back as 304 and nothing is redrawn
    assert drawn["asked"] == [None, '"v1"'] and drawn["unchanged"] is True
    assert drawn["fetched"] == []  # no view here needed more than the summary
    # a page without the event stream asks for the runs: one running (at its step), one cut off
    assert "実行中" in drawn["runs"] and "cm verify F-002" in drawn["runs"] and "s3 3/10" in drawn["runs"]
    assert "中断" in drawn["runs"] and "cm baseline F-001" in drawn["runs"] and "s1 1/4 で止まりました" in drawn["runs"]


def with_map(agent: bool = False) -> dict:
    model = json.loads(json.dumps(MODEL))
    edit, shared = "web/Edit.java", "lib/Shared.java"
    model["files"] = {edit: {"users": ["F-002"], "lines": 40}, shared: {"users": ["F-001", "F-002"], "lines": 38}}
    model["modules"] = {edit + "#execute": {"users": ["F-002"]}, shared + "#find": {"users": ["F-001", "F-002"]}}
    model["edges"] = [{"from": edit + "#execute", "to": shared + "#find", "kind": "call"},
                      {"from": shared + "#find", "to": "db:ORDERS", "kind": "read", **({"agent": True} if agent else {})},
                      {"from": edit + "#execute", "to": "db:ORDERS", "kind": "write"}]
    first, second = model["features"]
    first.update(entries=[{"name": "/list", "module": shared + "#find"}], modules=[shared + "#find"],
                 map={"files": [{"path": shared, "layer": 0, "parts": ["find"], "agent": False}],
                      "data": [{"id": "db:ORDERS", "mode": "R", "agent": False}]})
    second.update(entries=[{"name": "/entry", "module": edit + "#execute"}], modules=[edit + "#execute", shared + "#find"],
                  transitions=[{"entry": "S-1", "name": "/list", "feature": "F-001"}, {"entry": "S-9", "name": "/gone"}],
                  map={"files": [{"path": edit, "layer": 0, "parts": ["execute"], "agent": False},
                                 {"path": shared, "layer": 1, "parts": ["find"], "agent": agent}],
                       "data": [{"id": "db:ORDERS", "mode": "RW", "agent": agent}]})
    second["detail_ext"].update(
        rules=[{"id": "R1", "text": "端数処理", "path": shared, "line": 5, "scenarios": []}],
        files=["new/price"], scenarioCount=1, differenceCount=1,
        differences=[{"path": "order/price", "old": "2", "new": "3", "kind": "changed"}])
    return model


def test_a_feature_shows_its_files_by_layer_and_the_pages_share_them(tmp_path: Path):
    drawn = render(tmp_path, with_map())
    assert "読み込んでいます" in drawn["loading"] and "second" in drawn["loading"]  # the summary's row, until the rest comes
    # each part is asked for once for this model: what the feature is made of and its detail when shown, the map once
    # for both the files and the data
    assert drawn["fetched"] == ["/api/feature/F-002", "/api/proposal/F-002", "/api/map"]
    assert "2 ファイル" in drawn["features"] and "共有 1 · データ 1" in drawn["features"]
    detail = drawn["detail"]
    for text in ("Edit.java", "Shared.java", "db:ORDERS", "F-001", "端数処理", "new/price", "order/price", "/entry", "入口", "1 段先"):
        assert text in detail, text
    assert drawn["paths"] == 3                                        # one curve per file pair, not one per method
    assert "遷移先 2" in detail and "/gone" in detail and "リクエストが移る先" in detail  # where the request moves on
    assert "この機能だけ1 ファイル" in detail and "一部の機能と共有（2〜2 機能）1 ファイル" in detail
    assert "Shared.java" in drawn["map"] and "Edit.java" not in drawn["map"]      # only what several features use
    assert "Shared.java" not in drawn["filtered"]                     # every feature uses it: hidden on request
    assert "db:ORDERS" in drawn["data"] and "RW" in drawn["data"] and "second" in drawn["data"]
    assert "agent の報告だけ" not in detail + drawn["data"] and drawn["detailAgent"] == drawn["agentNodes"] == drawn["dataAgent"] == 0


def test_a_feature_that_reaches_many_files_shows_its_own_part_and_folds_the_common_rest(tmp_path: Path):
    model = with_map()
    second = model["features"][1]
    common = ["F-001", "F-002", "F-003"]  # 3 of the features: the common code here
    rest = [f"lib/common/a/A{i}.java" for i in range(20)] + [f"lib/common/b/B{i}.java" for i in range(16)]
    own = ["web/Entry.java", "web/own/A.java", "web/own/B.java"]
    files = {**{p: {"users": ["F-002"], "lines": 10} for p in own}, **{p: {"users": common, "lines": 5} for p in ["lib/base/Door.java", *rest]}}
    tables = [f"db:T{i}" for i in range(10)]
    edges = [("web/Entry.java", "web/own/A.java"), ("web/Entry.java", "web/own/B.java"), ("web/own/A.java", "lib/base/Door.java"),
             ("web/own/B.java", "lib/base/Door.java"), *[("lib/base/Door.java", p) for p in rest]]
    model["files"] = files
    model["modules"] = {p + "#x": {"users": f["users"]} for p, f in files.items()}
    model["edges"] = [{"from": a + "#x", "to": b + "#x", "kind": "call"} for a, b in edges] + [
        {"from": "web/own/A.java#x", "to": t, "kind": "read"} for t in tables]
    layer = {"web/Entry.java": 0, "web/own/A.java": 1, "web/own/B.java": 1, "lib/base/Door.java": 2}
    second.update(modules=[p + "#x" for p in files], transitions=[],
                  map={"files": [{"path": p, "layer": layer.get(p, 3), "parts": ["x"], "agent": False} for p in files],
                       "data": [{"id": t, "mode": "R", "agent": False} for t in tables]})
    drawn = render(tmp_path, model, clicks=["その先 36", "common/a/", "開いた箱をまとめ直す"])
    detail = drawn["detail"]
    for text in ("この機能だけ3 ファイル", "多くの機能が使う（3 機能以上）37 ファイル", "Door.java", "その先 36 ファイル", "データ 10 件"):
        assert text in detail, text
    assert "A0.java" not in drawn["diagram"] and drawn["paths"] == 6  # entry > own (2), own > door (2), door > the rest, own > the data
    opened, folder, again = drawn["clicked"]  # the diagram after each click
    assert "common/a/20 ファイル" in opened and "common/b/16 ファイル" in opened and "A0.java" not in opened  # by folder
    assert "A0.java" in folder and "（下の一覧）" in folder  # one folder's files; a column that is still too long is cut
    assert "その先 36 ファイル" in again and "A0.java" not in again


def test_what_only_an_agent_reported_is_drawn_apart_with_a_legend(tmp_path: Path):
    drawn = render(tmp_path, with_map(agent=True))
    assert drawn["detailAgent"] == 1 and drawn["agentNodes"] == 2 and drawn["dataAgent"] == 1
    assert "agent の報告だけによる依存関係" in drawn["detail"] and "agent の報告だけによる依存関係" in drawn["data"]


def proposed_model() -> dict:
    return {**MODEL, "features": [], "counts": None, "phase": "discover", "review": ["F-002", "F-003"],
             "problems": ["どの機能にも属さない入口: E-1"],
             "inventory": {"features": 3, "proposed": 3, "review": 2, "problems": 1, "gaps": 1,
                           "unreached": {"openFiles": 2182, "openEdges": 9, "unreachedEdges": 9}},
             "proposals": [{"id": "F-001", "name": "/order", "evidence": "triple", "status": "proposed", "entries": 2, "review": False},
                           {"id": "F-002", "name": "<b>bold</b>", "evidence": "code", "status": "proposed", "entries": 1, "review": True},
                           {"id": "F-003", "name": "/batch", "evidence": "document", "status": "proposed", "entries": 1, "review": True}],
             "documents": {"files": {"docs/menu.csv": {"rows": 12, "matched": 9, "by": {"code": 9}, "rowsToSeveral": 0,
                                                       "severalToOne": 0, "withCode": 12, "folders": 2, "rate": 0.9}},
                           "discrepancies": 3}}


def test_before_g2_the_page_shows_the_proposed_inventory_and_how_the_documents_matched(tmp_path: Path):
    drawn = render(tmp_path, proposed_model(), discover=True)
    home = drawn["home"]
    for text in ("機能一覧の作成", "3機能の案", "人の確認が必要な案", "どの入口からも届かないファイル2,182", "docs/menu.csv", "90%", "9 / 10 行",
                 "食い違い 3 件", "確認が必要な案", "確認待ち 2 件 / 案 3 件", "機能一覧の問題", "どの機能にも属さない入口: E-1"):
        assert text in home, text
    assert "機能一覧（案）" in drawn["features"] and "/order" in drawn["features"] and "<b>bold</b>" in drawn["features"]
    assert "<b>bold</b>" in drawn["chipped"] and "/order" not in drawn["chipped"]  # only the code-only proposals
    assert drawn["navCount"] == "3"


def test_while_the_first_model_is_built_the_page_says_so_without_an_error(tmp_path: Path):
    drawn = render(tmp_path, MODEL, preparing=True)
    assert "画面を準備しています" in drawn["preparing"] and "作成しています" in drawn["preparing"]
    assert drawn["preparingStamp"].startswith("準備中") and drawn["preparingBanner"] is True
    assert "/ 2 機能が検収済み" in drawn["home"]  # drawn once the model is there


def test_every_script_in_the_page_parses(tmp_path: Path):
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    out = subprocess.run(["node", "--check", str(tmp_path / "page.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr


def test_the_setup_asks_one_question_at_a_time_with_the_suggested_answers_and_posts_with_its_token(tmp_path: Path):
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    out = subprocess.run(["node", str(Path(__file__).with_name("render_intake.mjs")), str(tmp_path / "page.js")],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["autoOpen"] == "" and got["progress"] == "ステップ 1 / 10"  # no configuration yet: the setup is what you see
    assert "推定した値" in got["first"] and "システムの名前" in got["first"] and got["suggested"] == "shop-folder"
    assert "旧コードに設定" in got["legacy"] and "legacy/web" in got["legacy"] and got["afterFill"] == "legacy/web"
    assert "documents" in got["docs"] and "設計書" in got["docs"]
    assert "稼働中の旧システムの URL" in got["url"]
    assert "変更してよい" in got["before"] and "元に戻すコマンド" not in got["before"] and "元に戻すコマンド" in got["data"]
    assert ".env" in got["data"] and "環境変数名" in got["login"]
    assert "modernize-migrate" in got["target"] and "テストコマンド" not in got["target"] and "起動コマンド" not in got["target"]
    assert got["constraints"] == "文字コード: "
    assert "判定しています" in got["asking"] and "p1" in got["packs"] and "質問 1" in got["packs"]
    assert "legacy/web/ が見つかりました" in got["checked"] and "旧コードは変更しない" in got["preview"]
    assert "ルール・注意事項" in got["steps"] and "確認と保存" in got["steps"] and "次へ" not in got["last"]
    assert "保存しました" in got["applied"] and "DB_PASSWORD" in got["applied"] and "modernize-discover" in got["applied"]
    assert "Python" not in got["applied"] and "OK が 1 件" in got["applied"]                # the fine rows are only counted
    urls = [s["url"] for s in got["sent"]]
    assert urls == ["/api/intake/preview", "/api/intake/check", "/api/intake/preview", "/api/intake/apply"] and {s["token"] for s in got["sent"]} == {"T0K"}
    saved = got["sent"][-1]["body"]
    assert saved["system"] == "受注管理" and saved["packAnswers"] == [{"pack": "p1", "question": "質問 1", "answer": "lib/ にあります"}]


def test_before_g2_a_proposal_shows_what_it_reaches_and_the_page_sends_the_answers_with_its_token(tmp_path: Path):
    def entry(i: str, name: str) -> dict:
        return {"id": i, "name": name, "module": "legacy/web/struts.xml#" + name, "path": "legacy/web/struts.xml", "line": 3, "kind": "action"}

    logon = {"id": "F-002", "name": "<b>bold</b>", "status": "proposed", "evidence": "code", "sources": {},
             "named": {"by": "link", "text": "<b>bold</b>", "agree": ["title"], "where": "legacy/web/menu.jsp:4"}, "settled": False,
             "clues": [], "asks": [{"kind": "single", "entries": ["E-2"], "text": "根拠が 1 つだけです: 名前（画面のタイトル『ログオン』）"}],
             "notes": {"summary": [{"text": "利用者 ID とパスワードで本人を確かめる", "where": "legacy/web/LogonAction.java:5", "entry": "E-2"}],
                       "question": [{"text": "ログオフは別の機能ですか", "where": "legacy/web/LogoffAction.java:1", "entry": "E-4"}], "name": []},
             "screens": [{"module": "legacy/web/logon.jsp", "entry": "E-2", "title": "ログオン", "where": "legacy/web/logon.jsp:3",
                          "fields": ["利用者 ID", "パスワード"], "buttons": ["ログオン"]}],
             "tables": [{"id": "db:LOGINS", "crud": "C", "label": "ログイン履歴"}, {"id": "db:USERS", "crud": "R", "label": "利用者"}],
             "entries": [{**entry("E-2", "/logon.do"), "words": ["ログオン"], "crud": {"db:LOGINS": "C", "db:USERS": "R"}, "changes": True},
                         {**entry("E-4", "/logoff.do"), "words": [], "changes": False, "open": "http://old/logoff.do"}],
             "files": [{"path": "legacy/web/struts.xml", "layer": 0, "parts": ["/logon"], "agent": False},
                       {"path": "legacy/web/LogonAction.java", "layer": 1, "parts": ["execute"], "agent": False}],
             "fileCount": 2, "data": [{"id": "db:USERS", "mode": "R", "agent": False}], "agentOnly": {"modules": 0, "resources": 0},
             "transitions": [{"entry": "E-1", "name": "/order", "feature": "F-001"}],
             "rules": [{"id": "R1", "text": "パスワードの誤りは 3 回まで", "path": "legacy/web/LogonAction.java", "line": 9}],
             "gaps": ["legacy/web/LogonAction.java: 受け手の型が分からない呼び出し"], "gapCount": 1, "version": "v1"}
    batch = {**logon, "id": "F-003", "name": "/batch", "evidence": "document", "entries": [entry("E-3", "/batch")],
             "sources": {"document": ["docs/menu.csv 3 行目"], "runtime": []}, "rules": [], "gaps": [], "gapCount": 0,
             "named": {"by": "document", "text": "/batch", "where": "docs/menu.csv 3 行目"}, "screens": [], "tables": [],
             "notes": {"summary": [], "question": [], "name": []},
             "clues": [{"entries": ["E-3"], "row": "docs/menu.csv 3 行目", "how": {"id": "legacy/web/Batch.java:2"}}],
             "asks": [{"kind": "unlisted", "entries": ["E-3"], "text": "機能一覧のどの行とも対応しません", "suggest": "F-002", "why": "F-002: 同じコード"}]}
    grouped = {"removed": [], "features": 3, "problems": 0}
    drawn = render(tmp_path, proposed_model(), discover=True, review=True,
                   parts={"/api/proposal/F-002": logon, "/api/proposal/F-003": batch},
                   replies={"/api/inventory/confirm": [{"confirmed": ["F-002"], "needsReview": ["F-003"]}],
                            "/api/inventory/group": [{**grouped, "made": ["F-002"]}, {**grouped, "made": ["F-004"]},
                                                     {**grouped, "made": ["F-002"], "removed": ["F-003"]}]})
    assert drawn["pickedButton"] == "選んだ案を確定（1 件）"
    assert "確定しました: F-002。確認が必要な案は残り 1 件です。" in drawn["listSaid"]
    for text in ("<b>bold</b>", "コードだけから推定した案", "/logon.do", "/logoff.do", "legacy/web/struts.xml:3", "db:USERS",
                 "入口", "1 段先", "LogonAction.java", "execute", "/order", "F-001", "パスワードの誤りは 3 回まで", "受け手の型",
                 "対応する行はありません", "この案を確定する", "名前を変更", "除外する",
                 # what it is, where its name comes from, what is asked, its screens, what each operation does to the data
                 "名前の出典: リンクの文字", "画面のタイトル と一致", "利用者 ID とパスワードで本人を確かめる", "根拠が 1 つだけです",
                 "この内容で確定する", "ログオフは別の機能ですか", "入力: 利用者 ID、パスワード", "ボタン: ログオン", "ログイン履歴",
                 "1 件を書き換え · 1 件を読むだけ", "読むだけのデータ", "技術的な詳細"):
        assert text in drawn["proposal"], text
    assert "除外の理由を入力してください。" in drawn["warned"]                    # nothing is sent without a reason
    assert "docs/menu.csv 3 行目" in drawn["other"] and "巡回で到達していません" in drawn["other"]
    assert "名前の出典: 機能一覧の行" in drawn["other"] and "F-002『<b>bold</b>』にまとめる" in drawn["other"]  # where it is closest
    sent = [(p["url"].rsplit("/", 1)[1], p["body"]) for p in drawn["posts"]]
    assert sent == [("confirm", {"ids": ["F-002"]}),
                    ("group", {"features": [{"name": "ログイン", "entries": ["E-2", "E-4"]}]}),
                    ("group", {"features": [{"name": "ログオフ", "entries": ["E-4"]}]}),
                    # into another proposal: its entries are asked for, and this one's are added to them
                    ("group", {"features": [{"name": "<b>bold</b>", "entries": ["E-2", "E-4", "E-3"]}]})]
    assert {p["token"] for p in drawn["posts"]} == {"T0K"}
    assert drawn["fetched"] == ["/api/proposal/F-002", "/api/proposal/F-003", "/api/proposal/F-002"]
    assert drawn["followed"] == "#feature/F-002"  # this proposal is gone: the page follows its entries


def test_the_業務_pages_draw_the_tree_the_lists_and_the_diagrams_and_a_feature_shows_its_place(tmp_path: Path):
    from cm import areas, views
    from test_areas import page, system

    g, doc = system(page("bill/a.jsp", "bill/b.jsp", "search.jsp", guard="_billing"), page("bill/b.jsp", guard="_billing"),
                    page("adm/users.jsp", "search.jsp", guard="_admin.users"), page("adm/codes.jsp", guard="_admin.codes"),
                    page("rx/a.jsp", "search.jsp", guard="_rx"), page("search.jsp"),
                    edges=[{"from": "bill/a.jsp", "to": "db:INVOICE", "kind": "write"}, {"from": "adm/users.jsp", "to": "db:INVOICE", "kind": "read"}])
    g |= {"rules": {}, "modules": {}}
    areas.assign(g, doc)
    ctx = views.Context(g, doc)
    fid = next(f["id"] for f in doc["features"] if f["name"] == "bill/a.jsp")
    detail = dashboard.proposal_detail(g, doc, fid)
    detail.update(area=ctx.by_id[fid]["area"], sub=ctx.by_id[fid].get("sub"), parts=[], areaName=ctx.name(ctx.area[fid]),
                  flow=views.flow(ctx, fid), code=views.code(ctx, fid), version="v1")
    model = {**proposed_model(), "proposals": [{"id": f["id"], "name": f["name"], "evidence": "code", "status": "proposed",
                                                "entries": 1, "review": True, "area": f["area"]["key"]} for f in doc["features"]]}
    drawn = render(tmp_path, model, discover=True,
                   visits=["#areas", "#area/_billing", "#area/_billing|機能関連図", "#area/_billing|CRUD図", "#area/_admin/users|業務機能構成表",
                           "#crud", "#relations", "#common", "#feature/" + fid, "#area/_rx", "#area/_rx|▸ billing", "#area/_rx|= billing",
                           "#area/_rx|= billing|= billing", "#areas|権限", "#areas|共通"],
                   parts={"/api/areas": {**views.overview(ctx, {f["id"] for f in doc["features"]}), "version": "v1"},
                          "/api/proposal/" + fid: detail})
    seen = drawn["visits"]
    for text in ("業務の一覧", "billing", "admin", "共通", "権限", "推定のしかた"):
        assert text in seen["#areas"], text
    assert "bill/a.jsp" in seen["#area/_billing"] and "bill/b.jsp" in seen["#area/_billing"] and "選んだ機能を確定" in seen["#area/_billing"]
    table = seen["#area/_admin/users|業務機能構成表"].split("CRUD図", 1)[1]  # after the tree (every feature of the 業務) and the tabs
    assert "adm/users.jsp" in table and "adm/codes.jsp" not in table  # one 中分類
    graph = seen["#area/_billing|機能関連図"]  # no layout library in the test: the boxes are listed instead
    assert "bill/a.jsp → bill/b.jsp" in graph and "ほかの業務へ（1）" in graph and "共通" in graph  # another 業務's screens are one box
    assert "INVOICE" in seen["#area/_billing|CRUD図"] and "INVOICE" in seen["#crud"]
    assert "billing" in seen["#relations"] and "search.jsp" in seen["#common"]
    for text in ("業務での位置", "billing", "権限", "画面遷移図", "プログラム構成図", "bill/b.jsp"):
        assert text in seen["#feature/" + fid], text
    assert "/api/areas" in drawn["fetched"]
    # the tree: ▸ opens another 業務 where it is, the rest of its line (the numbers too) goes to its page; there it closes
    assert "bill/a.jsp" not in seen["#area/_rx"]
    assert "bill/a.jsp" in seen["#area/_rx|▸ billing"] and "業務機能構成表 › rx" in seen["#area/_rx|▸ billing"]
    assert "業務機能構成表 › billing" in seen["#area/_rx|= billing"]
    assert seen["#area/_rx|= billing"].count("bill/a.jsp") == seen["#area/_rx|= billing|= billing"].count("bill/a.jsp") + 1
    assert "権限 で決めた機能がある" in seen["#areas|権限"] and "共通 で決めた機能がある 1 業務" in seen["#areas|共通"]


def test_the_page_shows_what_a_feature_is_made_of_and_the_unused_screens_apart(tmp_path: Path):
    from cm import areas, merge, views
    from test_areas import page, system

    g, doc = system(page("bill/list.jsp", guard="_billing"), page("bill/detail.jsp"), page("bill/old.jsp", guard="_billing"),
                    page("rx/a.jsp", guard="_rx"))
    g |= {"rules": {}, "modules": {}, "opens": [{"module": "bill/list.jsp", "url": "/bill/detail.jsp?id=", "path": "bill/list.jsp", "line": 4}]}
    areas.assign(g, doc)
    assert merge.together(g, doc, unwritten={"E3"}) == {"child": 1, "unused": 1}
    areas.assign(g, doc)
    ctx = views.Context(g, doc)
    made, old = doc["features"][0], doc["features"][-1]
    assert old["name"] == "bill/old.jsp" and old["unused"]

    def detail(f: dict) -> dict:
        return dashboard.proposal_detail(g, doc, f["id"]) | {"area": f["area"], "sub": f.get("sub"), "parts": f.get("parts") or [], "version": "v1",
                                                             "areaName": ctx.name(ctx.area[f["id"]])}

    model = {**proposed_model(), "proposals": [{"id": f["id"], "name": f["name"], "evidence": "code", "status": "proposed", "entries": len(f["entries"]), "review": True,
                                                **({"unused": True} if "unused" in f else {}), **({"parts": len(f["parts"])} if f.get("parts") else {}),
                                                "area": f["area"]["key"]} for f in doc["features"]]}
    shown = views.overview(ctx, {f["id"] for f in doc["features"]}) | {"version": "v1"}
    assert [(a["key"], a["features"], a["unused"], a["review"]) for a in shown["areas"]] == [("_billing", 1, 1, 1), ("_rx", 1, 0, 1)]
    drawn = render(tmp_path, model, discover=True,
                   visits=["#home", "#areas", "#areas|一覧を開く", "#area/_billing", "#feature/" + made["id"], "#feature/" + old["id"], "#features|未使用の候補"],
                   parts={"/api/areas": shown, **{"/api/proposal/" + f["id"]: detail(f) for f in (made, old)}})
    seen = drawn["visits"]
    assert "ほかに未使用の候補 1" in seen["#home"]
    assert "2 機能を 2 業務に分けました" in seen["#areas"] and "未使用の候補1 件" in seen["#areas"] and "bill/old.jsp" not in seen["#areas"]
    assert "bill/old.jsp" in seen["#areas|一覧を開く"] and "選んだ画面を除外する（0 件）" in seen["#areas|一覧を開く"]
    assert "bill/old.jsp" not in seen["#area/_billing"] and "ほかに未使用の候補 1 件" in seen["#area/_billing"]
    for text in ("この機能に含まれるもの", "この機能からだけ開く画面", "bill/detail.jsp", "『bill/list.jsp』からだけ開く", "別の機能にする"):
        assert text in seen["#feature/" + made["id"]], text
    assert "未使用の候補" in seen["#feature/" + old["id"]] and "ほかのコードにありません" in seen["#feature/" + old["id"]]
    assert "bill/old.jsp" in seen["#features|未使用の候補"] and "bill/list.jsp" not in seen["#features|未使用の候補"]


def test_a_confirmed_feature_keeps_its_place_its_parts_and_its_diagrams_and_its_業務_shows_how_far_it_is(tmp_path: Path):
    from cm import areas, merge, views
    from test_areas import page, system

    g, doc = system(page("bill/list.jsp", guard="_billing"), page("bill/detail.jsp"), page("rx/a.jsp", guard="_rx"))
    g |= {"rules": {}, "modules": {}, "opens": [{"module": "bill/list.jsp", "url": "/bill/detail.jsp?id=", "path": "bill/list.jsp", "line": 4}]}
    areas.assign(g, doc)
    merge.together(g, doc)
    for f in doc["features"]:
        f["status"] = "confirmed"
    ctx = views.Context(g, doc)
    f = doc["features"][0]
    detail = dashboard.proposal_detail(g, doc, f["id"]) | {"area": f["area"], "parts": f["parts"], "areaName": "billing", "version": "v1",
                                                           "flow": views.flow(ctx, f["id"]), "code": views.code(ctx, f["id"])}
    model = with_map()
    assert [r["id"] for r in model["features"]] == ["F-001", "F-002"] == [x["id"] for x in doc["features"]]
    drawn = render(tmp_path, model, visits=["#areas", "#area/_billing", "#crud", "#feature/F-001"],
                   parts={"/api/areas": views.overview(ctx) | {"version": "v1"}, "/api/proposal/F-001": detail})
    seen = drawn["visits"]
    assert "2 機能を 2 業務に分けました" in seen["#areas"] and "読み込めませんでした" not in seen["#crud"]
    assert "bill/list.jsp" in seen["#area/_billing"] and "選んだ機能を確定" not in seen["#area/_billing"]  # nothing left to answer
    stage = {"baseline": "ベースライン待ち", "migrate": "実装待ち", "verify": "比較待ち", "decide": "差異の判断待ち", "done": "検収済み"}[model["features"][0]["stage"]]
    assert stage in seen["#area/_billing"]
    for text in ("業務での位置", "この機能に含まれるもの", "bill/detail.jsp", "画面遷移図", "プログラム構成図"):
        assert text in seen["#feature/F-001"], text
    assert "別の機能にする" not in seen["#feature/F-001"]  # a confirmed feature does not change
    buttons = seen["#feature/F-001"].split("入口ごとに見る: ", 1)[1].split("図を", 1)[0]  # up to the diagram itself
    assert buttons.startswith("すべて") and "list.jsp" in buttons and "detail.jsp" in buttons  # a button for each entry
