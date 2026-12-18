"""The live page's server: it builds the model in the background, sends a summary, and a feature or the map on request."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from cm import dashboard
from conftest import Home
from test_flow import ready  # noqa: F401
from test_output import big_home
from test_proof import verified


def get(base: str, path: str, **headers):
    req = urllib.request.Request(base + path, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


@pytest.fixture
def live(ready: Home):
    verified(ready)
    server = dashboard.make_server(ready.root, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server, f"http://127.0.0.1:{server.server_port}", ready
    server.shutdown()
    server.server_close()


def test_the_page_gets_a_summary_and_asks_for_a_feature_and_the_map_when_it_shows_them(live):
    server, base, home = live
    code, body = get(base, "/api/model")
    model = json.loads(body)
    row = model["features"][0]
    assert code == 200 and "files" not in model and "edges" not in model and "modules" not in model and "order" not in model
    assert "map" not in row and "modules" not in row and set(row["detail_ext"]) <= set(dashboard.SUMMARY_DETAIL)
    assert row["size"]["files"] >= 1 and all("detail" not in c for c in row["proof"]["checks"])
    code, body = get(base, "/api/feature/F-001")
    full = json.loads(body)
    assert code == 200 and full["version"] == model["version"] and full["map"]["files"] and full["fileEdges"]
    assert full["detail_ext"]["verdict"] == "PASS" and all("detail" in c for c in full["proof"]["checks"])
    assert set(full["fileInfo"]) == {x["path"] for x in full["map"]["files"]}
    code, body = get(base, "/api/map")
    shared = json.loads(body)
    assert code == 200 and shared["fileCount"] == model["fileCount"] and "F-001" in shared["data"]
    code, body = get(base, "/api/feature/F-404")
    assert code == 404 and "F-404" in json.loads(body)["error"]
    code, _ = get(base, "/api/feature/F-001", Host="evil.example")
    assert code == 403


def test_a_request_never_waits_for_the_model_to_be_built_again(live, monkeypatch):
    """A large system's model takes seconds to build: the page gets the last one at once, and the new one when it is done."""
    server, base, home = live
    first = json.loads(get(base, "/api/model")[1])
    gate, real = threading.Event(), dashboard.build_model
    monkeypatch.setattr(dashboard, "build_model", lambda *a, **k: gate.wait(10) and real(*a, **k))
    (home.root / "modernized/orders/src/OrderController.java").write_text("class OrderController { int changed; }\n", encoding="utf-8")
    time.sleep(1.0)  # the builder has seen the change and is building
    started = time.monotonic()
    code, body = get(base, "/api/model")
    assert code == 200 and json.loads(body)["version"] == first["version"] and time.monotonic() - started < 0.5
    gate.set()
    for _ in range(50):
        newer = json.loads(get(base, "/api/model")[1])
        if newer["version"] != first["version"]:
            break
        time.sleep(0.1)
    assert next(r for r in newer["features"] if r["id"] == "F-001")["stage"] == "migrate"


def test_the_builder_stops_when_no_page_asks(live, monkeypatch):
    server, base, home = live
    monkeypatch.setattr(dashboard.Builder, "IDLE_SECONDS", 0.3)
    get(base, "/api/model")
    for _ in range(50):
        if server.builder.thread is None:
            break
        time.sleep(0.1)
    assert server.builder.thread is None
    assert get(base, "/api/model")[0] == 200  # and starts again when one does


def test_a_failed_build_is_shown_and_tried_again(live, monkeypatch):
    server, base, home = live
    get(base, "/api/model")
    monkeypatch.setattr(dashboard, "build_model", lambda *a, **k: 1 / 0)
    (home.root / "analysis/features.json").touch()
    for _ in range(50):
        body = json.loads(get(base, "/api/model")[1])
        if "error" in body:
            break
        time.sleep(0.1)
    assert "ZeroDivisionError" in body["error"] and server.builder.thread is not None
    monkeypatch.undo()
    for _ in range(50):
        body = json.loads(get(base, "/api/model")[1])
        if "error" not in body:
            break
        time.sleep(0.1)
    assert body["system"] == "orders"


def test_the_summary_of_two_thousand_features_stays_under_a_megabyte(home: Home):
    big_home(home)
    snapshot = dashboard.Snapshot(dashboard.build_model(home.root))
    assert len(snapshot.body) < 1_000_000, len(snapshot.body)
    assert len(json.loads(snapshot.body)["features"]) == 2000
    assert len(snapshot.feature("F-0007")) < 100_000
