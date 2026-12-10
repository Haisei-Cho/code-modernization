"""verify record: the runtime sends each input to both sides and saves what came back, so outputs are never stale."""

from __future__ import annotations

import http.server
import json
import threading
import urllib.parse

import pytest

from conftest import run_cli


class App(http.server.BaseHTTPRequestHandler):
    """A tiny web app: a session cookie, a form post, and a page that depends on Accept-Language."""

    suffix = ""
    title_ja = "ようこそ"

    def log_message(self, *args):
        pass

    def _send(self, status, body, headers=()):
        data = body.encode("utf-8")
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Type", "text/html; charset=UTF-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        user = (self.headers.get("Cookie") or "").removeprefix("user=")
        if path == f"/Welcome{self.suffix}":
            ja = (self.headers.get("Accept-Language") or "").startswith("ja")
            self._send(200, f"<html><body><h3>{self.title_ja if ja else 'Welcome'}</h3>"
                            f"<p>{user or 'guest'}</p></body></html>")
        else:
            self._send(404, "<html><body>missing</body></html>")

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(length).decode())
        name = form.get("username", [""])[0]
        self.send_response(302)
        self.send_header("Set-Cookie", f"user={name}")
        self.send_header("Location", f"/Welcome{self.suffix}")
        self.send_header("Content-Length", "0")
        self.end_headers()


def serve(suffix, title_ja="ようこそ"):
    handler = type("H", (App,), {"suffix": suffix, "title_ja": title_ja})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def sides():
    legacy, new = serve(".do"), serve("")
    yield legacy, new
    legacy.shutdown()
    new.shutdown()


def setup(workspace, legacy, new, cases):
    workspace.system("billing", "MODERNIZATION_BRIEF.md")
    workspace.config(system="billing")
    workspace.file(".modernize/serve.json", json.dumps({
        "legacy": {"url": f"http://127.0.0.1:{legacy.server_address[1]}/"},
        "new": {"url": f"http://127.0.0.1:{new.server_address[1]}/", "module": "mod:Welcome"}}))
    return workspace.file("inputs.json", json.dumps({"cases": cases}, ensure_ascii=False))


def record(workspace, inputs, *extra):
    return run_cli("verify", "record", "billing", "--module", "mod:Welcome", "--inputs", str(inputs), *extra,
                   cwd=workspace.root)


CASES = [
    {"id": "F01", "title": "日本語", "steps": [{"path": "/Welcome.do", "newPath": "/Welcome",
                                              "headers": {"Accept-Language": "ja-JP"}}]},
    {"id": "F02", "title": "ログオン後", "steps": [
        {"method": "POST", "path": "/Logon.do", "newPath": "/Logon", "form": {"username": "hana"}}]},
]


def test_both_sides_are_recorded_and_compared_as_html(workspace, sides):
    inputs = setup(workspace, *sides, CASES)

    result = record(workspace, inputs)

    folder = workspace.root / "analysis/billing/equivalence/mod_Welcome"
    spec = json.loads((folder / "fresh-cases.json").read_text(encoding="utf-8"))
    assert result.code == 0, result.out + result.err
    assert spec["compare"] == "html"
    assert [c["id"] for c in spec["cases"]] == ["F01-page", "F01-status", "F02-page", "F02-status"]
    assert "ようこそ" in (folder / "fresh/legacy/F01/page.html").read_text(encoding="utf-8")
    assert "hana" in (folder / "fresh/new/F02/page.html").read_text(encoding="utf-8"), "cookies follow the sequence"
    assert (folder / "fresh/legacy/F02/status.txt").read_text(encoding="utf-8") == "200\n"
    assert json.loads((folder / "EQUIVALENCE.json").read_text(encoding="utf-8"))["same"] == 4


def test_a_difference_is_reported_not_hidden(workspace):
    legacy, new = serve(".do"), serve("", title_ja="Welcome")
    try:
        inputs = setup(workspace, legacy, new, CASES[:1])

        result = record(workspace, inputs)
    finally:
        legacy.shutdown()
        new.shutdown()

    assert result.code == 1 and "F01-page" in result.out


def test_outputs_are_rewritten_every_time(workspace, sides):
    inputs = setup(workspace, *sides, CASES[:1])
    stale = workspace.file("analysis/billing/equivalence/mod_Welcome/fresh/new/OLD/page.html", "old")

    record(workspace, inputs)

    assert not stale.exists()


def test_development_cases_go_to_cases_json(workspace, sides):
    inputs = setup(workspace, *sides, CASES[:1])

    assert record(workspace, inputs, "--kind", "development").code == 0
    assert (workspace.root / "analysis/billing/equivalence/mod_Welcome/cases.json").is_file()


def test_requests_only_go_to_loopback(workspace, sides):
    inputs = setup(workspace, *sides, CASES[:1])
    workspace.file(".modernize/serve.json", json.dumps({"legacy": {"url": "http://example.com/"},
                                                        "new": {"url": "http://127.0.0.1:9/"}}))

    result = record(workspace, inputs)

    assert result.code == 2 and "127.0.0.1" in result.err


def test_both_sides_must_be_served_first(workspace, sides):
    inputs = setup(workspace, *sides, CASES[:1])
    (workspace.root / ".modernize/serve.json").unlink()

    assert record(workspace, inputs).code == 2


@pytest.mark.parametrize("bad", [{"id": "../x", "steps": [{"path": "/"}]}, {"id": "F1", "steps": []},
                                 {"id": "F1", "steps": [{"path": "http://evil/"}]}])
def test_malformed_inputs_are_refused(workspace, sides, bad):
    inputs = setup(workspace, *sides, [bad])

    assert record(workspace, inputs).code == 2
