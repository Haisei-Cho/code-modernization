"""Intake (gate G1): what the folder suggests, the form of the live page (check, apply, who may post), and .env."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from cm import cli, core, dashboard, env, intake


def form(**over) -> dict:
    base = {"system": "shop", "goal": "旧から新へ", "documents": "documents", "constraints": "旧コードは触らない\n文字コードは UTF-8",
            "database": {"kind": "sql", "url": "DB_URL", "user": "DB_USER", "password": "DB_PASSWORD"}, "login": {"user": "APP_USER", "password": "APP_PASSWORD"},
            "components": [
                {"id": "old-web", "side": "legacy", "path": "legacy/web", "stack": "old", "artifacts": "", "url": "http://localhost:18080",
                 "entryPaths": "/a\n/b", "start": 'run-old "with space" 1', "testOnly": True, "reset": "reset-old"},
                {"id": "new-web", "side": "target", "path": "modernized/web", "stack": "new"}],
            "packAnswers": []}
    base.update(over)
    return base


@pytest.fixture(autouse=True)
def nothing_answers(monkeypatch):
    """The form's URLs point nowhere; on Windows a refused connection to localhost takes four seconds. Say so at once."""
    from cm import observe

    monkeypatch.setattr(observe, "is_up", lambda url: False)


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
    # saved, then checked: the new code does not exist yet and that is fine; the old code is not recorded until the baseline
    rows = {r["id"]: r for r in result["doctor"]["checks"]}
    assert rows["new-web-path"]["level"] == "ok" and "modernize-migrate" in rows["new-web-path"]["text"]
    assert rows["old-web-start"]["level"] == "ok" and "記録はまだありません" in rows["seal"]["text"]
    # the form shows the saved configuration back, so it can be edited
    again = intake.to_form(core.read(home / ".modernize/config.json"))
    assert again["components"][0]["start"] == 'run-old "with space" 1' and again["database"]["user"] == "DB_USER"


def test_editing_keeps_the_settings_the_form_does_not_show(home: Path):
    """The new side's commands are the agent's (registered with the new project): saving the form never drops them."""
    intake.apply(home, form())
    path = home / ".modernize/config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg["components"][1].update(url="http://localhost:9090", testReports=["target/*.xml"], commands={"test": ["run-tests"]})
    cfg["components"][0]["commands"]["observe"] = ["dump"]
    path.write_text(json.dumps(cfg), encoding="utf-8")
    intake.apply(home, form(goal="目的を変えた"))
    cfg = json.loads(path.read_text(encoding="utf-8"))
    new = cfg["components"][1]
    assert cfg["goal"] == "目的を変えた" and new["commands"] == {"test": ["run-tests"]} and new["url"] == "http://localhost:9090"
    assert new["testReports"] == ["target/*.xml"] and cfg["components"][0]["commands"]["observe"] == ["dump"]


def test_the_folder_suggests_the_answers_before_anyone_is_asked(home: Path):
    found = intake.draft(home)
    legacy, target = found["form"]["components"]
    assert found["form"]["system"] == home.name and legacy["path"] == "legacy/web" and target["path"] == "modernized/web"
    assert found["form"]["documents"] == "documents" and found["answers"]["documents"] == ["documents"]
    assert "old-web: 稼働中の旧システムの URL" in found["missing"] and "new-web: 新側の技術とバージョン" in found["missing"]
    assert not (home / ".modernize/config.json").exists()
    # with answers: what they give (the packs they turn on and their questions), still without writing
    answers = {"system": "受注管理", "goal": "g", "components": [
        {"id": "old-web", "side": "legacy", "path": "legacy/web", "url": "http://localhost:1"},
        {"id": "new-web", "side": "target", "path": "modernized/web", "stack": "Spring Boot 3"}]}
    found = intake.draft(home, answers)
    assert found["missing"] == [] and "spring-boot" in [p["id"] for p in found["detected"]]
    assert any(q["pack"] == "spring-boot" for q in found["questions"]) and not (home / ".modernize/config.json").exists()


def test_a_system_name_may_be_any_one_line_and_obsolete_settings_are_dropped(home: Path):
    intake.apply(home, form(system="受注管理システム"))
    path = home / ".modernize/config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    assert cfg["system"] == "受注管理システム" and "# 受注管理システム" in (home / "AGENTS.md").read_text(encoding="utf-8")
    cfg["components"][1].update(kind="web", commands={"canary": ["x"], "analyze": ["y"], "test": ["t"]})
    path.write_text(json.dumps(cfg), encoding="utf-8")
    intake.apply(home, form(system="受注管理システム"))
    new = json.loads(path.read_text(encoding="utf-8"))["components"][1]
    assert "kind" not in new and new["commands"] == {"test": ["t"]}
    with pytest.raises(core.Problem, match="1 行"):
        intake.apply(home, form(system="二行の\n名前"))


def test_rules_the_environment_and_the_packs_answers_go_to_agents_md_but_never_a_value(home: Path):
    (home / ".env").write_text("DB_PASSWORD=hunter2\nexport DB_URL='jdbc:x'\n", encoding="utf-8")
    answer = {"pack": "java", "question": "jar は手に入りますか", "answer": "lib/ に置いた"}
    intake.apply(home, form(packAnswers=[answer, {"pack": "java", "question": "空", "answer": " "}]))
    text = (home / "AGENTS.md").read_text(encoding="utf-8")
    assert "## ルール・注意事項\n- 旧コードは触らない" in text and "DB_URL、DB_USER、DB_PASSWORD" in text
    assert "jar は手に入りますか" in text and "lib/ に置いた" in text and "空" not in text.split("パックの質問への回答")[1]
    assert "hunter2" not in text and "jdbc:x" not in text
    assert "/.env" in (home / ".gitignore").read_text(encoding="utf-8")
    example = (home / ".env.example").read_text(encoding="utf-8")
    assert "DB_PASSWORD=\n" in example and "APP_USER=" in example and "hunter2" not in example
    checked = intake.check(home, form())
    assert any("DB_PASSWORD は設定されています（.env）" in c["text"] for c in checked["checks"])
    assert any("APP_USER" in c["text"] and ".env に書いて" in c["text"] for c in checked["checks"])


def test_an_agent_registers_the_new_sides_commands_alone(home: Path, capsys):
    intake.apply(home, form())
    (home / "new.json").write_text(json.dumps({"components": [{"id": "new-web", "url": "http://localhost:9090", "testOnly": True,
                                                              "testReports": ["target/*.xml"], "commands": {"test": ["mvnw", "test"]}}]}), encoding="utf-8")
    assert cli.main(["--home", str(home), "init", "--file", str(home / "new.json")]) == 0
    out = json.loads(capsys.readouterr().out)
    cfg = core.read(home / ".modernize/config.json")
    old, new = cfg["components"]
    assert old["commands"]["reset"] == ["reset-old"] and new["path"] == "modernized/web" and new["commands"] == {"test": ["mvnw", "test"]}
    assert out["doctor"]["checks"] and not (home / ".modernize/state/seal.json").exists()  # checked, but nothing recorded yet
    (home / "new.json").write_text(json.dumps({"components": [{"id": "new-web", "commands": {"test": None}}]}), encoding="utf-8")
    cli.main(["--home", str(home), "init", "--file", str(home / "new.json")])
    assert core.read(home / ".modernize/config.json")["components"][1]["commands"] == {}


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
    assert any(c["level"] == "info" and "modernize-migrate" in c["text"] for c in good["checks"])  # the new code comes later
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
        assert info["exists"] is False and info["token"]
        legacy = info["form"]["components"][0]
        assert legacy["side"] == "legacy" and legacy["path"] == "legacy/web" and info["form"]["system"] == home.name  # suggested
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
