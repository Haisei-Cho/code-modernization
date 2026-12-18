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


def render(tmp_path: Path, model: dict) -> dict:
    """The page drawn from what the server sends for ``model``: its summary, and each feature and the map when asked."""
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    snapshot = dashboard.Snapshot(model)
    parts = {"/api/feature/" + fid: json.loads(snapshot.feature(fid)) for fid in snapshot.rows}
    parts["/api/map"] = json.loads(snapshot.map())
    parts["/api/runs"] = RUNS
    sent = {"model": json.loads(snapshot.body), "parts": parts, "withMap": "files" in model}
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
    # each part is asked for once for this model: the detail when shown, the map once for both the files and the data
    assert drawn["fetched"] == ["/api/feature/F-002", "/api/map"]
    assert "2 ファイル · 共有 1" in drawn["features"] and "データ 1" in drawn["features"]
    detail = drawn["detail"]
    for text in ("Edit.java", "Shared.java", "db:ORDERS", "F-001", "端数処理", "new/price", "order/price", "/entry", "入口", "1 段先"):
        assert text in detail, text
    assert drawn["paths"] == 3                                        # one curve per file pair, not one per method
    assert "Shared.java" in drawn["map"] and "Edit.java" not in drawn["map"]      # only what several features use
    assert "Shared.java" not in drawn["filtered"]                     # every feature uses it: hidden on request
    assert "db:ORDERS" in drawn["data"] and "RW" in drawn["data"] and "second" in drawn["data"]
    assert "agent の報告だけ" not in detail + drawn["data"] and drawn["detailAgent"] == drawn["agentNodes"] == drawn["dataAgent"] == 0


def test_what_only_an_agent_reported_is_drawn_apart_with_a_legend(tmp_path: Path):
    drawn = render(tmp_path, with_map(agent=True))
    assert drawn["detailAgent"] == 1 and drawn["agentNodes"] == 2 and drawn["dataAgent"] == 1
    assert "agent の報告だけによる依存関係" in drawn["detail"] and "agent の報告だけによる依存関係" in drawn["data"]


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
