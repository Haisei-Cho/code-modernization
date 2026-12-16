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


def render(tmp_path: Path, model: dict) -> dict:
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    out = subprocess.run(["node", str(Path(__file__).with_name("render_page.mjs")), str(tmp_path / "page.js")], input=json.dumps(model),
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


def test_the_intake_wizard_opens_by_itself_walks_the_five_steps_and_posts_with_its_token(tmp_path: Path):
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    out = subprocess.run(["node", str(Path(__file__).with_name("render_intake.mjs")), str(tmp_path / "page.js")],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert "legacy/web" in got["first"] and "旧システムに設定" in got["first"] and "ステップ 1 / 5" in got["first"]
    assert got["autoOpen"] == "" and got["afterFill"] == "legacy/web"           # no configuration yet: the wizard is what you see
    assert "技術とバージョン" in got["stack"] and "環境変数名のみ" in got["runStep"]
    assert got["constraints"] == "文字コード: "
    assert "legacy/web/ が見つかりました" in got["checked"] and "起動コマンドが見つかりません" in got["checked"] and "旧コードは変更しない" in got["preview"]
    assert "範囲" in got["steps"] and "確認" in got["steps"]
    assert "保存しました" in got["applied"] and "modernize-discover" in got["applied"] and "質問 1" in got["applied"]
    assert [s["url"] for s in got["sent"]] == ["/api/intake/check", "/api/intake/preview", "/api/intake/apply"] and {s["token"] for s in got["sent"]} == {"T0K"}
