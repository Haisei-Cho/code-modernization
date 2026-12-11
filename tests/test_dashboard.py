"""The local dashboard and the sessionStart hook, tested over HTTP and stdin/stdout like Copilot and a browser use them."""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlparse

import pytest

from conftest import RUNTIME, run_cli


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    monkeypatch.setenv("MODERNIZE_NO_BROWSER", "1")


@pytest.fixture
def stop_after(workspace):
    yield
    run_cli("dashboard", "stop", cwd=workspace.root)


def instance(workspace) -> dict:
    return json.loads((workspace.root / ".modernize/dashboard.json").read_text(encoding="utf-8"))


def get(url: str, host: str | None = None) -> tuple[int, dict, bytes]:
    parsed = urlparse(url)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    headers = {"Host": host} if host else {}
    connection.request("GET", parsed.path + (f"?{parsed.query}" if parsed.query else ""), headers=headers)
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, dict(response.getheaders()), body


@pytest.fixture
def server(workspace):
    """A dashboard running in the foreground in a child process, stopped at the end."""
    env = dict(os.environ, PYTHONPATH=str(RUNTIME), PYTHONUTF8="1")
    proc = subprocess.Popen([sys.executable, "-m", "modernize", "dashboard", "serve"], cwd=workspace.root, env=env,
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")
    line = proc.stdout.readline()
    url = line[line.index("http"):].strip()
    yield url
    run_cli("dashboard", "stop", cwd=workspace.root)
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


# ---------------------------------------------------------------- the server

def test_page_and_assets_are_served_with_a_strict_policy(server):
    status, headers, body = get(server)

    assert status == 200
    assert '<html lang="ja">' in body.decode()
    assert "default-src 'none'" in headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert get(server + "app.js")[0] == 200 and get(server + "style.css")[0] == 200
    assert get(server + "../etc/passwd")[0] == 404


def test_state_api_matches_status(server, workspace):
    workspace.system("billing", "INTENT.md")

    status, _headers, body = get(server + "api/state?host=vscode")
    data = json.loads(body)

    assert status == 200
    assert data["system"] == "billing"
    assert data["next"]["commands"] == {"vscode": "/code-modernization:modernize-preflight billing",
                                        "cli": "/code-modernization:modernize-preflight billing"}
    assert data["labels"]["next"] == "次のコマンド"
    assert [s["done"] for s in data["stages"]][:3] == [True, False, False]
    assert not any(s["done"] for s in data["stages"][1:])


def test_state_signature_changes_when_files_change(server, workspace):
    workspace.system("billing", "INTENT.md")
    first = json.loads(get(server + "api/state")[2])["signature"]

    workspace.file("analysis/billing/PREFLIGHT.md", "# PREFLIGHT\n")
    second = json.loads(get(server + "api/state")[2])

    assert second["signature"] != first
    assert second["next"]["command"] == "/code-modernization:modernize-assess billing"


def test_requests_for_another_host_name_are_refused(server):
    assert get(server + "api/state", host="evil.example:80")[0] == 403


def test_posts_need_the_token(server):
    parsed = urlparse(server)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    connection.request("POST", "/api/shutdown", headers={"X-Modernize-Token": "wrong"})

    assert connection.getresponse().status == 403
    assert get(server + "api/ping")[0] == 200


def test_invalid_system_is_a_bad_request(server):
    assert get(server + "api/state?system=../x")[0] == 400


def test_a_second_serve_reuses_the_running_one(server, workspace):
    started = time.monotonic()

    result = run_cli("dashboard", "serve", cwd=workspace.root)

    assert result.code == 0 and "すでに起動しています" in result.out
    assert server in result.out
    assert time.monotonic() - started < 10


def test_stop_removes_the_instance_record(server, workspace):
    assert run_cli("dashboard", "stop", cwd=workspace.root).out.startswith("ダッシュボードを停止しました")

    assert not (workspace.root / ".modernize/dashboard.json").exists()
    assert "起動していません" in run_cli("dashboard", "stop", cwd=workspace.root).out


# ---------------------------------------------------------------- open (background) and settings

def test_open_starts_it_in_the_background(workspace, stop_after):
    result = run_cli("--host", "vscode", "dashboard", "open", "--no-browser", cwd=workspace.root)

    url = instance(workspace)["url"]
    assert result.code == 0, result.err
    assert "ダッシュボードを起動しました" in result.out and "host=vscode" in result.out
    with urllib.request.urlopen(url + "api/ping", timeout=5) as response:
        assert json.loads(response.read())["app"] == "code-modernization"


def test_open_is_refused_when_the_panel_is_off(workspace):
    workspace.config(panel="off")

    result = run_cli("dashboard", "open", "--no-browser", cwd=workspace.root)

    assert result.code == 1 and "panel: off" in result.out
    assert not (workspace.root / ".modernize/dashboard.json").exists()


def test_a_stale_instance_record_is_ignored(workspace, stop_after):
    workspace.file(".modernize/dashboard.json", json.dumps({"url": "http://127.0.0.1:9/", "token": "x"}))

    result = run_cli("dashboard", "open", "--no-browser", cwd=workspace.root)

    assert "ダッシュボードを起動しました" in result.out
    assert instance(workspace)["url"] != "http://127.0.0.1:9/"


# ---------------------------------------------------------------- sessionStart hook

def hook(workspace, payload) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    result = run_cli("hook", "session-start", cwd=workspace.root, stdin=text)
    assert result.code == 0
    return json.loads(result.out)


def test_hook_starts_the_dashboard_once_per_session(workspace, stop_after):
    workspace.system("billing", "INTENT.md")
    payload = {"sessionId": "s-1", "cwd": str(workspace.root), "source": "startup"}

    first = hook(workspace, payload)
    second = hook(workspace, payload)
    hook(workspace, {"session_id": "s-2", "cwd": str(workspace.root)})

    assert "ダッシュボード" in first["additionalContext"]
    assert second["additionalContext"] == first["additionalContext"]
    sessions = json.loads((workspace.root / ".modernize/dashboard-sessions.json").read_text(encoding="utf-8"))
    assert sessions == ["s-1", "s-2"]


def test_hook_does_nothing_without_analysis(workspace):
    assert hook(workspace, {"sessionId": "s", "cwd": str(workspace.root)}) == {}
    assert not (workspace.root / ".modernize/dashboard.json").exists()


@pytest.mark.parametrize("panel", ["command", "off"])
def test_hook_respects_the_panel_setting(workspace, panel):
    workspace.config(panel=panel)
    workspace.system("billing")

    assert hook(workspace, {"sessionId": "s", "cwd": str(workspace.root)}) == {}
    assert not (workspace.root / ".modernize/dashboard.json").exists()


@pytest.mark.parametrize("garbage", ["", "not json", "[1, 2]"])
def test_hook_never_fails_the_session(workspace, garbage):
    assert hook(workspace, garbage) == {}
