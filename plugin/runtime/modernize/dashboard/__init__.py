"""The local progress dashboard: a small HTTP server on 127.0.0.1 and a page that polls it.

Everything shown is read from the workspace through the same state reader as ``status`` and the report. One server per
workspace: its address is kept in ``.modernize/dashboard.json`` and a second start reuses it. The server only answers
requests addressed to itself (Host header check, against DNS rebinding), sends a strict Content-Security-Policy, and
stops by itself after a quiet spell.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from modernize import activity as activity_mod
from modernize import config as config_mod
from modernize import estate as estate_mod
from modernize import host as host_mod
from modernize import state as state_mod
from modernize import view
from modernize.i18n import t

INSTANCE = Path(".modernize") / "dashboard.json"
SESSIONS = Path(".modernize") / "dashboard-sessions.json"
IDLE_SECONDS = 30 * 60
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8"),
          "/treemap.js": ("treemap.js", "text/javascript; charset=utf-8"),
          "/review.js": ("review.js", "text/javascript; charset=utf-8")}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
LABEL_KEYS = ("title", "workspace", "system", "goal", "steps", "done", "missing", "next", "reason", "copy", "copied",
              "host", "report", "offline", "no_system", "choose", "map", "map_topology", "map_modules", "map_files",
              "map_directories", "map_empty", "read", "write", "activity", "no_activity", "entry", "dead", "other",
              "xray_hint", "sign_title", "sign_unsigned", "sign_changed", "sign_name", "sign_phase1", "sign_full",
              "sign_button", "sign_note", "signed", "modules", "phase", "state_not-started", "state_in-progress",
              "state_built", "tests", "verdict", "not_verified", "changed_since", "live")


def _asset(name: str) -> bytes:
    if name == "treemap.js":
        return resources.files("modernize").joinpath("map", name).read_bytes()
    return resources.files(__package__).joinpath("static", name).read_bytes()


def labels(language: str) -> dict[str, str]:
    return {key: t(language, f"dashboard.label.{key}") for key in LABEL_KEYS}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root: Path, port: int = 0) -> None:
        self.root = root
        self.token = secrets.token_urlsafe(16)
        self.last_request = time.monotonic()
        self.estates: dict[tuple, dict] = {}
        super().__init__(("127.0.0.1", port), Handler)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/"


class Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - quiet server
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: object) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _host_ok(self) -> bool:
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        self.server.last_request = time.monotonic()
        if not self._host_ok():
            self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain; charset=utf-8")
            return
        url = urlparse(self.path)
        if url.path in STATIC:
            name, content_type = STATIC[url.path]
            self._send(HTTPStatus.OK, _asset(name), content_type)
        elif url.path == "/api/ping":
            self._json(HTTPStatus.OK, {"app": "code-modernization", "root": str(self.server.root)})
        elif url.path == "/api/state":
            self._state(parse_qs(url.query))
        elif url.path == "/api/map":
            self._map(parse_qs(url.query))
        elif url.path == "/api/activity":
            self._activity(parse_qs(url.query))
        elif url.path == "/api/token":
            # Readable only by this origin: no CORS headers, and the Host check stops DNS rebinding.
            self._json(HTTPStatus.OK, {"token": self.server.token})
        elif url.path == "/api/review":
            self._review_cards(parse_qs(url.query))
        elif url.path == "/api/excerpt":
            self._excerpt(parse_qs(url.query))
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        self.server.last_request = time.monotonic()
        if not self._host_ok() or self.headers.get("X-Modernize-Token") != self.server.token:
            self._send(HTTPStatus.FORBIDDEN, b"forbidden", "text/plain; charset=utf-8")
            return
        path = urlparse(self.path).path
        if path == "/api/shutdown":
            self._json(HTTPStatus.OK, {"stopping": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        elif path == "/api/review":
            self._review_post()
        elif path == "/api/sign":
            self._sign_post()
        else:
            self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain; charset=utf-8")

    def _state(self, query: dict[str, list[str]]) -> None:
        system = (query.get("system") or [None])[0] or None
        host = host_mod.resolve((query.get("host") or [None])[0])
        try:
            ws = state_mod.read(self.server.root, system, host)
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid system"})
            return
        data = view.payload(ws)
        data["labels"] = labels(ws.config.language)
        data["signature"] = view.signature(self.server.root)
        self._json(HTTPStatus.OK, data)


    def _estate(self, query: dict[str, list[str]]) -> tuple[dict | None, str | None]:
        system = (query.get("system") or [None])[0] or None
        try:
            ws = state_mod.read(self.server.root, system)
        except ValueError:
            return None, None
        if ws.system is None:
            return None, None
        key = (ws.system, view.signature(self.server.root))
        if key not in self.server.estates:
            self.server.estates.clear()
            tree = ws.root / ws.config.legacy_dir / ws.system
            self.server.estates[key] = estate_mod.load(ws.root / state_mod.ANALYSIS_DIR / ws.system, tree, ws.system)
        return self.server.estates[key], f"{ws.config.legacy_dir}/{ws.system}"

    def _map(self, query: dict[str, list[str]]) -> None:
        estate, _prefix = self._estate(query)
        self._json(HTTPStatus.OK, estate or {"mode": "empty"})

    def _activity(self, query: dict[str, list[str]]) -> None:
        try:
            after = float((query.get("after") or ["0"])[0])
        except ValueError:
            after = 0.0
        estate, prefix = self._estate(query)
        events = activity_mod.since(self.server.root, after)
        for event in events:
            event["leaf"] = estate_mod.locate(estate, prefix, event.get("path", "")) if estate and prefix else None
        self._json(HTTPStatus.OK, {"events": events, "now": time.time()})


    def _review_target(self, system: str | None):
        try:
            ws = state_mod.read(self.server.root, system or None)
        except ValueError:
            return None
        if ws.system is None:
            return None
        return ws

    def _review_cards(self, query: dict[str, list[str]]) -> None:
        from modernize import reviews

        ws = self._review_target((query.get("system") or [None])[0])
        if ws is None:
            self._json(HTTPStatus.OK, {"cards": [], "error": "no system"})
            return
        scope = (query.get("scope") or ["flagged"])[0]
        folder = ws.root / state_mod.ANALYSIS_DIR / ws.system
        try:
            cards = reviews.select(folder, scope, include_decided=True)
        except reviews.ReviewError as error:
            self._json(HTTPStatus.OK, {"cards": [], "error": t(ws.config.language, error.key, **error.values)})
            return
        self._json(HTTPStatus.OK, {"system": ws.system, "scope": scope, "cards": cards,
                                   "labels": review_labels(ws.config.language)})

    def _excerpt(self, query: dict[str, list[str]]) -> None:
        from modernize import reviews

        ws = self._review_target((query.get("system") or [None])[0])
        rule = (query.get("rule") or [""])[0]
        if ws is None:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "no system"})
            return
        try:
            part = reviews.excerpt(ws.root / state_mod.ANALYSIS_DIR / ws.system,
                                   ws.root / ws.config.legacy_dir / ws.system, rule)
        except reviews.ReviewError as error:
            self._json(HTTPStatus.BAD_REQUEST, {"error": t(ws.config.language, error.key, **error.values)})
            return
        self._json(HTTPStatus.OK, part)

    def _review_post(self) -> None:
        from modernize import reviews

        try:
            length = min(int(self.headers.get("Content-Length") or 0), 64_000)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "bad request"})
            return
        ws = self._review_target(body.get("system"))
        if ws is None:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "no system"})
            return
        edit = {"rule": body.get("rule"), "verdict": body.get("verdict"), "note": body.get("note")}
        try:
            ledger = reviews.record(ws.root / state_mod.ANALYSIS_DIR / ws.system, ws.system, [edit], t,
                                    ws.config.language)
        except reviews.ReviewError as error:
            self._json(HTTPStatus.BAD_REQUEST, {"error": t(ws.config.language, error.key, **error.values)})
            return
        self._json(HTTPStatus.OK, {"review": ledger.get(edit["rule"])})


    def _sign_post(self) -> None:
        from modernize import brief as brief_mod

        try:
            length = min(int(self.headers.get("Content-Length") or 0), 16_000)
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "bad request"})
            return
        ws = self._review_target(body.get("system"))
        if ws is None:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "no system"})
            return
        folder = ws.root / state_mod.ANALYSIS_DIR / ws.system
        try:
            record = brief_mod.sign(folder, str(body.get("name") or ""), str(body.get("covers") or ""))
        except brief_mod.BriefError as error:
            self._json(HTTPStatus.BAD_REQUEST, {"error": t(ws.config.language, error.key, **error.values)})
            return
        self._json(HTTPStatus.OK, {"approval": record})


REVIEW_LABEL_KEYS = ("title", "scope_flagged", "scope_p0", "scope_all", "confirm", "wrong", "discuss", "back", "skip",
                     "lines", "undo", "close", "note", "keys", "empty", "done", "of", "given", "when", "then", "defect",
                     "question", "parameters", "decided", "open")


def review_labels(language: str) -> dict[str, str]:
    return {key: t(language, f"review.label.{key}") for key in REVIEW_LABEL_KEYS}


# ---------------------------------------------------------------- one server per workspace

def read_instance(root: Path) -> dict | None:
    """The running server for this workspace, or None (a stale record is ignored)."""
    try:
        record = json.loads((root / INSTANCE).read_text(encoding="utf-8"))
        url = record["url"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        with urllib.request.urlopen(url + "api/ping", timeout=2) as response:
            answer = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    if answer.get("app") != "code-modernization" or Path(answer.get("root", "")) != root:
        return None
    return record


def _write_instance(root: Path, server: Server) -> None:
    path = root / INSTANCE
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"url": server.url, "pid": os.getpid(), "token": server.token, "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")


def _clear_instance(root: Path, server: Server) -> None:
    with contextlib.suppress(OSError, ValueError):
        record = json.loads((root / INSTANCE).read_text(encoding="utf-8"))
        if record.get("url") == server.url:
            (root / INSTANCE).unlink()


def serve(root: Path, port: int = 0, idle_seconds: int = IDLE_SECONDS, ready=None) -> None:
    """Run the server in this process until it is stopped or has been idle for ``idle_seconds``."""
    server = Server(root, port)
    _write_instance(root, server)
    if ready:
        ready(server.url)

    def watchdog() -> None:
        while True:
            time.sleep(min(30, max(1, idle_seconds / 4)))
            if time.monotonic() - server.last_request > idle_seconds:
                server.shutdown()
                return

    threading.Thread(target=watchdog, daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        _clear_instance(root, server)


def start_detached(root: Path, timeout: float = 10.0) -> dict | None:
    """Start the server in the background for ``root`` and wait until it answers."""
    command = [sys.executable, "-I", "-X", "utf8", str(Path(__file__).resolve().parents[2] / "run.py"),
               "dashboard", "serve", "--workspace", str(root)]
    options: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                     "cwd": str(root)}
    if os.name == "nt":
        options["creationflags"] = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                                    | subprocess.CREATE_NO_WINDOW)
    else:
        options["start_new_session"] = True
    subprocess.Popen(command, **options)  # noqa: S603 - our own runtime
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = read_instance(root)
        if record:
            return record
        time.sleep(0.2)
    return None


def ensure_running(root: Path) -> tuple[dict | None, bool]:
    """The server for ``root``, starting one if needed. Returns (record, started_now)."""
    record = read_instance(root)
    if record:
        return record, False
    return start_detached(root), True


def stop(root: Path) -> bool:
    record = read_instance(root)
    if not record:
        return False
    request = urllib.request.Request(record["url"] + "api/shutdown", method="POST",
                                     headers={"X-Modernize-Token": record["token"]})
    with contextlib.suppress(OSError):
        urllib.request.urlopen(request, timeout=3).close()
    for _ in range(25):
        if read_instance(root) is None:
            return True
        time.sleep(0.2)
    return False


def page_url(record: dict, host: str | None = None, system: str | None = None) -> str:
    query = "&".join(f"{k}={v}" for k, v in (("host", host), ("system", system)) if v)
    return record["url"] + ("?" + query if query else "")


def open_once(root: Path, session: str, url: str) -> bool:
    """Open the browser for ``session`` unless it was already opened for it. Returns whether it opened now."""
    path = root / SESSIONS
    try:
        seen = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(seen, list):
            seen = []
    except (OSError, ValueError):
        seen = []
    if session in seen:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps((seen + [session])[-50:]) + "\n", encoding="utf-8", newline="\n")
    if os.environ.get("MODERNIZE_NO_BROWSER") != "1":
        with contextlib.suppress(Exception):
            webbrowser.open(url)
    return True


def panel_setting(root: Path) -> str:
    return config_mod.load(root).panel
