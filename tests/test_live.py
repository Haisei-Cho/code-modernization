"""The live page's server: it builds the model in the background, sends a summary, and a feature or the map on request."""

from __future__ import annotations

import http.client
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from cm import dashboard
from conftest import Home
from test_flow import ready  # noqa: F401
from test_output import big_home
from test_proof import until_known, verified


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
    from cm import progress
    if progress.current() is not None:  # a test that stopped half-way: its run (and heartbeat) must not go on into the next
        progress.finish(1)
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


def listen(server, last: str | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    conn.request("GET", "/api/events", headers={"Last-Event-ID": str(last)} if last is not None else {})
    response = conn.getresponse()
    assert response.status == 200 and response.headers["Content-Type"].startswith("text/event-stream")
    return conn, response


def read_until(response, enough, seconds: float = 10.0) -> list[dict]:
    """The events (and comments) of a stream, read until ``enough(events)``."""
    got, current, deadline = [], {}, time.monotonic() + seconds
    while time.monotonic() < deadline:
        line = response.fp.readline().decode("utf-8").rstrip("\n")
        if line.startswith(":"):
            got.append({"comment": line})
        elif line:
            key, _, value = line.partition(": ")
            current[key] = json.loads(value) if key == "data" else value
        elif current:
            got.append(current)
            current = {}
        if got and enough(got):
            return got
    raise AssertionError(got)


def of(events: list[dict], name: str) -> list[dict]:
    return [e for e in events if e.get("event") == name]


def test_the_page_hears_each_step_of_a_run_as_it_happens_and_misses_none_when_it_connects_again(live):
    from cm import progress
    server, base, home = live
    settled = until_known(base)  # the slow checks are in: the model stays as it is
    conn, response = listen(server)
    got = read_until(response, lambda ev: of(ev, "model") and of(ev, "runs"))  # where things stand, at once
    assert of(got, "model")[0]["data"]["version"] == settled["version"]
    progress.begin(home.root, "verify", "F-001")
    progress.step("scenario", "シナリオ（新）s1", 1, 3)
    got = read_until(response, lambda ev: any(e["data"][0]["status"] == "running" for e in of(ev, "runs"))
                     and any(e["data"].get("phase") == "step" for e in of(ev, "progress")))
    step = next(e for e in of(got, "progress") if e["data"]["phase"] == "step")
    assert step["data"]["note"] == "シナリオ（新）s1" and step["data"]["i"] == 1 and int(step["id"].split(".")[0]) > 0
    conn.close()
    progress.step("compare", "旧と新を比較")
    progress.summary("PASS")
    progress.finish(0)
    conn, response = listen(server, last=step["id"])  # the page connects again: what it missed comes first
    got = read_until(response, lambda ev: any(e["data"][0]["status"] == "ended" for e in of(ev, "runs")))
    assert [e["data"]["phase"] for e in of(got, "progress")] == ["step", "end"]
    assert of(got, "runs")[-1]["data"][0]["summary"] == "PASS"
    conn.close()


def test_a_quiet_stream_says_it_is_there(live, monkeypatch):
    server, base, home = live
    monkeypatch.setattr(dashboard, "PING_SECONDS", 0.3)
    conn, response = listen(server)
    assert read_until(response, lambda ev: any("comment" in e for e in ev))[-1]["comment"] == ": ping"
    conn.close()


def test_an_interrupted_run_is_shown_until_the_same_command_is_run_again(home: Home):
    from cm import progress
    def run(name: str, at: float, cmd: str, feature: str | None = None, **more) -> None:
        home.json_file(f"{progress.RUNS.as_posix()}/{name}.json", {"run": name, "cmd": cmd, "feature": feature, "t": at, "started": f"2026-12-22T06:00:0{at}+00:00", "pid": 1, "beat": at, **more})

    done = {"end": {"code": 0, "time": "2026-12-22T06:22:26+00:00", "ms": 5}}
    run("r-1", 1, "detect")
    run("r-2", 2, "verify", "F-001")
    assert [r["run"] for r in progress.view(home.root)] == ["r-2", "r-1"]
    run("r-3", 3, "verify", "F-002", **done)  # another feature: F-001 is still to be verified
    run("r-4", 4, "detect", **done)
    assert [(r["run"], r["status"]) for r in progress.view(home.root)] == [("r-4", "ended"), ("r-3", "ended"), ("r-2", "interrupted")]
    run("r-5", 5, "verify", "F-001")  # cut off again: only the last one asks for it
    assert [r["run"] for r in progress.view(home.root)] == ["r-5", "r-4", "r-3"]


def test_a_run_whose_process_went_away_is_shown_as_interrupted(live):
    from cm import progress
    server, base, home = live
    gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True).stdout.strip()
    home.json_file(".modernize/state/runs/r-0000dead.json", {
        "run": "r-0000dead", "cmd": "verify", "feature": "F-001", "started": "2026-12-14T01:00:00+00:00", "t": time.time(),
        "pid": int(gone), "beat": time.time(), "state": {"step": "scenario", "note": "シナリオ（旧）s2", "i": 2, "n": 5}})
    runs = json.loads(get(base, "/api/runs")[1])
    assert runs[0]["run"] == "r-0000dead" and runs[0]["status"] == "interrupted" and runs[0]["i"] == 2
    assert progress.view(home.root)[0]["status"] == "interrupted"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_page_shows_a_run_step_by_step_through_the_event_stream(live, tmp_path):
    """The page's own script, with Node's EventSource against the real server: it shows each step as it happens, and
    when a new model is built it fetches it without waiting for its next poll."""
    from cm import progress
    server, base, home = live
    until_known(base)
    script = re.search(r"<script>(.*)</script>", dashboard.PAGE, re.S).group(1)
    (tmp_path / "page.js").write_text(script, encoding="utf-8")
    page = subprocess.Popen(["node", "--experimental-eventsource", str(Path(__file__).with_name("live_stream.mjs")),
                             str(tmp_path / "page.js"), base], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    seen: list[dict] = []

    def shows(test, seconds=10.0) -> dict:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            line = page.stdout.readline()
            if not line:
                break
            seen.append(json.loads(line))
            if test(seen[-1]):
                return seen[-1]
        raise AssertionError(seen)

    try:
        first = shows(lambda s: s["open"] and s["version"])
        progress.begin(home.root, "verify", "F-001")
        progress.step("scenario", "シナリオ（新）s1", 1, 3)
        state = shows(lambda s: "s1 1/3" in s["runs"])
        assert "実行中" in state["runs"] and "cm verify F-001" in state["runs"]
        progress.step("scenario", "シナリオ（新）s2", 2, 3)
        shows(lambda s: "s2 2/3" in s["runs"], seconds=3)  # a step, not the next poll (every 15 s while the stream is open)
        progress.summary("PASS")
        progress.finish(0)
        assert "終了" in shows(lambda s: "PASS" in s["runs"])["runs"]
        from cm import hooks
        hooks.note(home.root, {"kind": "edit", "tool": "edit", "paths": ["modernized/orders/src/OrderController.java"]})
        assert "編集: modernized/orders/src/OrderController.java" in shows(lambda s: "編集" in s["runs"], seconds=3)["runs"]
        (home.root / "modernized/orders/src/OrderController.java").write_text("class OrderController { int x; }\n", encoding="utf-8")
        shows(lambda s: s["version"] != first["version"], seconds=5)
    finally:
        page.stdin.close()
        page.wait(timeout=10)
