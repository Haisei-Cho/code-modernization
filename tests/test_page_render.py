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
         "features": [{"id": "F-001", "name": "<img src=x onerror=alert(1)>", "stage": "done", "detail": "一致",
                       "proof": {"verdict": "PARTLY PROVEN", "checks": [{"id": "fresh", "name": "n", "status": "gap", "detail": "d"}]},
                       "todo": ["probe"], "detail_ext": {"differences": [], "tests": {}}}],
         "events": [{"time": "2026-12-14T01:00:00+00:00", "cmd": "verify", "id": "F-001", "code": 0, "note": "PASS"}],
         "assessment": {"components": [{"id": "old", "files": 3, "lines": 1234, "languages": [{"ext": ".java", "files": 2, "lines": 1000}]}],
                        "entries": 12, "modules": 9, "edges": 30, "rules": 2, "shared": [], "hotspots": [{"module": "a/Dao.java", "dependents": 4}]},
         "gaps": ["g1"], "doctor": {"checks": [{"level": "warn", "text": "canary 未登録"}]}}


def test_the_page_script_draws_the_model_and_never_as_markup(tmp_path: Path):
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    out = subprocess.run(["node", str(Path(__file__).with_name("render_page.mjs")), str(tmp_path / "page.js")], input=json.dumps(MODEL),
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    drawn = json.loads(out.stdout)
    assert drawn["prog"] == "1 / 2 機能" and "modernize-verify F-001" in drawn["next"]
    assert "<img src=x onerror=alert(1)>" in drawn["rows"] and "PARTLY PROVEN" in drawn["rows"]  # text, not an element
    assert "old-web" in drawn["systems"] and "応答中" in drawn["systems"] and "canary 未登録" in drawn["notes"]
