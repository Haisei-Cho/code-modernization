"""The intake form of the live page (gate G1): scan, check, apply, and who is allowed to post."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from cm import core, dashboard, intake


def form(**over) -> dict:
    base = {"system": "shop", "goal": "旧から新へ", "documents": "documents", "constraints": "旧コードは触らない\n文字コードは UTF-8",
            "database": {"kind": "sql", "url": "DB_URL", "user": "DB_USER", "password": "DB_PASSWORD"}, "login": {"user": "APP_USER", "password": "APP_PASSWORD"},
            "components": [
                {"id": "old-web", "side": "legacy", "path": "legacy/web", "stack": "old", "url": "http://localhost:18080", "testOnly": True,
                 "start": 'run-old "with space" 1', "reset": "reset-old", "test": "", "testReports": "", "entryPaths": "/a\n/b"},
                {"id": "new-web", "side": "target", "path": "modernized/web", "stack": "new", "url": "", "testOnly": False,
                 "start": "", "reset": "", "test": "run-tests", "testReports": "target/*.xml", "entryPaths": ""}]}
    base.update(over)
    return base


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "legacy/web").mkdir(parents=True)
    (tmp_path / "legacy/web/pom.xml").write_text("<x/>", encoding="utf-8")
    (tmp_path / "legacy/web/.git").mkdir()
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents/spec.xlsx").write_bytes(b"x")
    return tmp_path


def test_scan_finds_repositories_build_files_and_document_folders(home: Path):
    found = intake.scan(home)
    repo = next(r for r in found["repos"] if r["path"] == "legacy/web")
    assert repo["git"] and repo["markers"] == ["pom.xml"] and repo["side"] == "legacy"
    assert {"path": "documents", "count": 1} in found["documents"]


def test_apply_writes_config_and_agents_md_and_keeps_the_persons_own_text(home: Path):
    (home / "AGENTS.md").write_text("# 自分のメモ\n大事な話\n", encoding="utf-8")
    preview = intake.preview(home, form())
    result = intake.apply(home, form())
    cfg = json.loads((home / ".modernize/config.json").read_text(encoding="utf-8"))
    assert result["system"] == "shop" and cfg["database"]["password"] == {"env": "DB_PASSWORD"}
    old = next(c for c in cfg["components"] if c["id"] == "old-web")
    assert old["commands"]["start"] == ["run-old", "with space", "1"] and old["entryPaths"] == ["/a", "/b"] and old["testOnly"] is True
    text = (home / "AGENTS.md").read_text(encoding="utf-8")
    assert preview["agents"] in text and preview["activePacks"] == result["activePacks"]
    assert "大事な話" in text and "DB_PASSWORD" in text and "旧コードは触らない" in text and "hunter2" not in text
    # the form shows the saved configuration back, so it can be edited
    again = intake.to_form(core.read(home / ".modernize/config.json"))
    assert again["components"][0]["start"] == 'run-old "with space" 1' and again["database"]["user"] == "DB_USER"


def test_editing_keeps_the_settings_the_form_does_not_show(home: Path):
    intake.apply(home, form())
    path = home / ".modernize/config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg["components"][1]["commands"]["canary"] = ["break-it"]
    path.write_text(json.dumps(cfg), encoding="utf-8")
    intake.apply(home, form(goal="目的を変えた"))
    cfg = json.loads(path.read_text(encoding="utf-8"))
    assert cfg["goal"] == "目的を変えた" and cfg["components"][1]["commands"]["canary"] == ["break-it"]


@pytest.mark.parametrize("secret", ["p@ss word", "hunter2!", "postgres://u:pw@host/db"])
def test_a_secret_typed_where_an_environment_variable_name_belongs_is_refused(home: Path, secret: str):
    bad = form(database={"kind": "sql", "url": "DB_URL", "user": "DB_USER", "password": secret})
    with pytest.raises(core.Problem, match="環境変数"):
        intake.apply(home, bad)
    assert not (home / ".modernize/config.json").exists()


def test_check_reports_what_is_wrong_without_writing_anything(home: Path):
    out = intake.check(home, form(components=[dict(form()["components"][0], path="legacy/missing")]))
    assert out["ok"] is False and any("見つからない" in c["text"] for c in out["checks"])
    good = intake.check(home, form())
    assert good["ok"] and any(c["level"] == "ok" and "legacy/web" in c["text"] for c in good["checks"])
    assert any("run-tests" in c["text"] and c["level"] == "warn" for c in good["checks"])
    assert not (home / ".modernize/config.json").exists()


def test_a_second_system_cannot_overwrite_the_first(home: Path):
    intake.apply(home, form())
    with pytest.raises(core.Problem, match="別のシステム"):
        intake.apply(home, form(system="other"))


def serve(home: Path):
    server = dashboard.make_server(home, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


def test_second_live_server_cannot_silently_open_the_first_page(home: Path, monkeypatch):
    opened = []
    monkeypatch.setattr(dashboard.webbrowser, "open", opened.append)
    with dashboard.make_server(home, 0) as first:
        with pytest.raises(core.Problem, match=rf"{first.server_port} .*--port"):
            with dashboard.make_server(home, first.server_port):
                pytest.fail("two live servers bound the same port")
        with pytest.raises(core.Problem, match="使用中"):
            dashboard.serve(home, first.server_port, open_browser=True)
    assert not opened


def post(base: str, path: str, body: dict, token: str | None, **headers):
    h = {"Content-Type": "application/json", **headers}
    if token:
        h["X-CM-Token"] = token
    req = urllib.request.Request(base + path, data=json.dumps(body).encode("utf-8"), headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return exc.code, (json.loads(raw) if raw.startswith(b"{") else raw)


def test_page_can_stop_only_its_own_server_with_a_valid_post(home: Path):
    with dashboard.make_server(home, 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            token = json.loads(urllib.request.urlopen(base + "/api/server", timeout=5).read())["token"]
            page = urllib.request.urlopen(base, timeout=5).read().decode()
            assert f'data-token="{token}"' in page and "サーバーを停止" in page
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(base + "/api/stop", timeout=5)
            assert err.value.code == 404
            for invalid in (None, "old-token"):
                assert post(base, "/api/stop", {}, invalid)[0] == 403
            assert post(base, "/api/stop", {}, token, Origin="http://example.org")[0] == 403
            assert post(base, "/api/stop", {}, token, Host="example.org")[0] == 403
            assert post(base, "/api/stop", {}, token, Origin=base) == (200, {"stopping": True})
            thread.join(3)
            assert not thread.is_alive()
            assert not (home / ".modernize/config.json").exists()
        finally:
            server.shutdown()


def test_serve_stop_finds_the_last_port_and_checks_the_project(home: Path):
    from cm import cli

    with dashboard.make_server(home, 0) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_port
            core.event(home, cmd="serve", note=f"http://127.0.0.1:{port}/")
            core.event(home, cmd="doctor", code=0)
            with pytest.raises(core.Problem, match="作業フォルダ"):
                dashboard.stop(home / "documents", port)
            assert thread.is_alive()
            assert cli.main(["--home", str(home), "serve", "--stop"]) == 0
            thread.join(3)
            assert not thread.is_alive()
        finally:
            server.shutdown()


def test_only_the_page_with_its_token_and_a_local_origin_can_write(home: Path):
    server, base = serve(home)
    try:
        info = json.loads(urllib.request.urlopen(base + "/api/intake", timeout=10).read())
        assert info["exists"] is False and info["form"]["components"][0]["side"] == "legacy" and info["token"]
        token = info["token"]
        assert post(base, "/api/intake/apply", form(), None)[0] == 403                                  # no token
        assert post(base, "/api/intake/apply", form(), "wrong")[0] == 403                               # wrong token
        assert post(base, "/api/intake/apply", form(), token, Origin="http://evil.example")[0] == 403   # foreign page
        assert post(base, "/api/intake/apply", form(), token, Host="evil.example")[0] == 403            # rebinding
        req = urllib.request.Request(base + "/api/intake/apply", data=b"{}", headers={"X-CM-Token": token, "Content-Type": "text/plain"}, method="POST")
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(req, timeout=10)
        assert err.value.code == 403                                                                     # a plain form post
        assert not (home / ".modernize/config.json").exists()
        code, check = post(base, "/api/intake/check", form(), token, Origin=base)
        assert code == 200 and check["ok"]
        code, shown = post(base, "/api/intake/preview", form(), token, Origin=base)
        assert code == 200 and "DB_PASSWORD" in shown["agents"] and not (home / "AGENTS.md").exists()
        code, done = post(base, "/api/intake/apply", form(), token, Origin=base)
        assert code == 200 and done["system"] == "shop" and (home / "AGENTS.md").is_file()
        code, bad = post(base, "/api/intake/apply", form(system="other"), token)
        assert code == 400 and "別のシステム" in bad["error"]
        model = json.loads(urllib.request.urlopen(base + "/api/model", timeout=10).read())
        assert model["system"] == "shop" and model["next"]["command"].endswith("modernize-discover")
        assert any(e["cmd"] == "intake" for e in model["events"])
    finally:
        server.shutdown()
        server.server_close()
