"""What goes on the wire: a legacy screen in Shift_JIS gets its form and query in Shift_JIS, and a scenario can fix headers
such as Accept-Language. Both are needed to record what a real browser would have got."""

from __future__ import annotations

import http.cookiejar
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cm import observe
from cm.core import Problem


class Recorder:
    """An HTTP server that keeps every raw request and answers from a small route table."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.routes: dict[str, tuple[int, dict, bytes]] = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D102
                pass

            def _serve(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
                status, headers, data = outer.routes.get(self.path.split("?")[0], (200, {"Content-Type": "text/plain"}, b"ok"))
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _serve

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def recorder():
    r = Recorder()
    yield r
    r.close()


def run(recorder: Recorder, tmp_path, step: dict, scenario: dict | None = None) -> dict:
    scenario = {"id": "s", **(scenario or {})}
    merged = observe.with_scenario_defaults(scenario, {"id": "x", **step}) | {"_jar": http.cookiejar.CookieJar(), "_scenario": "s"}
    return observe.http_step(recorder.url, merged, "legacy", [], tmp_path, "legacy")


def test_a_form_is_sent_in_the_screens_encoding(recorder, tmp_path):
    run(recorder, tmp_path, {"method": "POST", "path": "/cancel", "form": {"reason": "顧客都合"}, "encoding": "Windows-31J"})
    assert recorder.requests[0]["body"] == urllib.parse.urlencode({"reason": "顧客都合"}, encoding="cp932").encode()


def test_the_scenarios_encoding_holds_for_every_step_unless_the_step_says_otherwise(recorder, tmp_path):
    run(recorder, tmp_path, {"method": "POST", "path": "/a", "form": {"q": "注文"}}, {"encoding": "Shift_JIS"})
    run(recorder, tmp_path, {"method": "POST", "path": "/b", "form": {"q": "注文"}, "encoding": "UTF-8"}, {"encoding": "Shift_JIS"})
    assert recorder.requests[0]["body"] == b"q=" + urllib.parse.quote_plus("注文", encoding="shift_jis").encode()
    assert recorder.requests[1]["body"] == b"q=" + urllib.parse.quote_plus("注文").encode()


def test_without_an_encoding_the_form_is_utf8_as_before(recorder, tmp_path):
    run(recorder, tmp_path, {"method": "POST", "path": "/a", "form": {"q": "注文"}})
    assert recorder.requests[0]["body"] == b"q=" + urllib.parse.quote_plus("注文").encode()


def test_a_query_with_japanese_is_percent_encoded_in_the_screens_encoding(recorder, tmp_path):
    run(recorder, tmp_path, {"path": "/search?q=注文&page=1", "encoding": "Windows-31J"})
    assert recorder.requests[0]["path"] == "/search?q=" + urllib.parse.quote("注文", encoding="cp932") + "&page=1"


def test_a_character_the_encoding_cannot_hold_is_refused_with_the_character_named(recorder, tmp_path):
    with pytest.raises(Problem, match="😀"):
        run(recorder, tmp_path, {"method": "POST", "path": "/a", "form": {"q": "😀"}, "encoding": "Shift_JIS"})
    assert recorder.requests == []


def test_headers_from_the_scenario_and_the_step_are_sent_and_survive_a_followed_redirect(recorder, tmp_path):
    recorder.routes["/start"] = (302, {"Location": "/next"}, b"")
    run(recorder, tmp_path, {"path": "/start", "follow": True, "headers": {"X-Trace": "1"}}, {"headers": {"Accept-Language": "en"}})
    first, second = recorder.requests
    assert first["headers"]["Accept-Language"] == "en" and first["headers"]["X-Trace"] == "1"
    assert second["path"] == "/next" and second["headers"]["Accept-Language"] == "en"


def test_a_step_header_overrides_the_scenarios(recorder, tmp_path):
    run(recorder, tmp_path, {"path": "/a", "headers": {"Accept-Language": "ja"}}, {"headers": {"Accept-Language": "en"}})
    assert recorder.requests[0]["headers"]["Accept-Language"] == "ja"


def test_a_header_value_can_come_from_the_environment(recorder, tmp_path, monkeypatch):
    monkeypatch.setenv("CM_TEST_TENANT", "acme")
    run(recorder, tmp_path, {"path": "/a"}, {"headers": {"X-Tenant": {"env": "CM_TEST_TENANT"}}})
    assert recorder.requests[0]["headers"]["X-Tenant"] == "acme"


def test_a_charset_python_does_not_know_falls_back_to_the_steps_encoding(recorder, tmp_path):
    recorder.routes["/page"] = (200, {"Content-Type": "text/plain; charset=x-sjis"}, "注文".encode("shift_jis"))
    result = run(recorder, tmp_path, {"path": "/page", "encoding": "Shift_JIS"})
    assert (tmp_path / result["hops"][0]["body"]["file"]).read_text(encoding="utf-8") == "注文"


CFG = {"components": [{"id": "old", "side": "legacy", "url": "http://old"}, {"id": "new", "side": "target", "url": "http://new"}]}
FEATURE = {"entries": ["E-1"]}


def scenario(**extra) -> dict:
    return {"scenarios": [{"id": "s", "entries": ["E-1"], "writes": False, "steps": [{"id": "x", "path": "/a"}], **extra}]}


@pytest.mark.parametrize("doc, message", [
    (scenario(encoding="no-such-charset"), "encoding"),
    (scenario(steps=[{"id": "x", "path": "/a", "encoding": "no-such-charset"}]), "encoding"),
    (scenario(headers={"Host": "evil"}), "headers"),
    (scenario(headers={"Accept-Language": 1}), "headers"),
    (scenario(headers={"Authorization": "Bearer abc"}), "環境変数"),
    (scenario(kind="browser", steps=[{"id": "x", "path": "/a", "headers": {"Accept-Language": "en"}}]), "シナリオ単位"),
])
def test_bad_encodings_and_headers_are_refused_before_anything_runs(doc, message):
    with pytest.raises(Problem, match=message):
        observe.validate_scenarios(CFG, FEATURE, doc)


def test_good_encodings_and_headers_pass():
    doc = scenario(encoding="Windows-31J", headers={"Accept-Language": "en", "Authorization": {"env": "TOKEN"}},
                   steps=[{"id": "x", "path": "/a", "encoding": "UTF-8", "headers": {"X-Trace": "1"}}])
    assert observe.validate_scenarios(CFG, FEATURE, doc)
