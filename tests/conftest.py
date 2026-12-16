"""Throwaway Home Repos, a fixture Struts 1 project, and tiny HTTP servers standing in for the old and new systems."""

from __future__ import annotations

import io
import json
import shutil
import sys
import threading
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from cm import cli

FIXTURES = Path(__file__).parent / "fixtures"


class Result:
    def __init__(self, code: int, out: str, err: str) -> None:
        self.code, self.out, self.err = code, out, err

    def json(self):
        return json.loads(self.out)


class Home:
    def __init__(self, root: Path) -> None:
        self.root = root

    def file(self, rel: str, content: str = "") -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        return path

    def json_file(self, rel: str, data) -> Path:
        return self.file(rel, json.dumps(data, ensure_ascii=False))

    def read(self, rel: str):
        return json.loads((self.root / rel).read_text(encoding="utf-8"))

    def cm(self, *args: str, stdin: str | None = None) -> Result:
        out, err = io.StringIO(), io.StringIO()
        old_stdin = sys.stdin
        if stdin is not None:
            sys.stdin = io.StringIO(stdin)
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(["--home", str(self.root), *args])
        finally:
            sys.stdin = old_stdin
        return Result(code, out.getvalue(), err.getvalue())


@pytest.fixture(autouse=True)
def no_javac(request, monkeypatch) -> None:
    """The Java pack compiles with the JDK when there is one. That is slow and machine-dependent, so only the tests
    marked ``javac`` do it; the rest read the class files committed with the fixtures (or none)."""
    if "javac" not in request.keywords:
        monkeypatch.setenv("CM_JAVAC", "none")


@pytest.fixture(autouse=True)
def no_env_left_behind():
    """A test that reads a Home's .env leaves its values in this process: take them out again."""
    from cm import env

    yield
    for name in list(env._from_file):
        import os
        os.environ.pop(name, None)
    env._from_file.clear()
    env.passed.clear()


@pytest.fixture
def home(tmp_path: Path) -> Home:
    root = tmp_path / "home"
    root.mkdir()
    return Home(root)


@pytest.fixture
def struts_home(home: Home) -> Home:
    """A Home Repo whose legacy component is the fixture Struts 1 project (not yet initialised)."""
    shutil.copytree(FIXTURES / "struts1", home.root / "legacy" / "orders")
    return home


class FakeSystem:
    """An HTTP server whose routes can be changed between runs. Each route: (status, headers, body) or a function."""

    def __init__(self) -> None:
        self.routes: dict[tuple[str, str], object] = {}
        self.counter = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: D102
                pass

            def _serve(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                route = outer.routes.get((self.command, self.path))
                outer.counter += 1
                if callable(route):
                    route = route(outer)
                status, headers, body = route or (404, {}, "not found")
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                data = body.encode("utf-8")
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


def page(system: FakeSystem) -> tuple[int, dict, str]:
    # a different session id on every request, like a real container
    return 200, {"Content-Type": "text/html; charset=utf-8"}, (
        f'<html><body><a href="/order.do;jsessionid=ABC{system.counter}">order</a>\n<p>  注文  </p></body></html>')


@pytest.fixture
def systems():
    old, new = FakeSystem(), FakeSystem()
    yield old, new
    old.close()
    new.close()
