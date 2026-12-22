"""Compare before testing, the canary switch, the progress of long commands, background runs and ``cm wait``."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from cm import dashboard, progress
from conftest import Home
from test_flow import ready, register, routes, stage  # noqa: F401  (ready is a fixture)
from test_next import CODE, careful_tests, set_target


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(progress, "POLL", 0.05)


def marker_tests(home: Home, seconds: float = 0.0):
    """A test command that leaves a mark each time it runs (and may take a while)."""
    script = home.file("tools/marked.py", f"import pathlib, time\ntime.sleep({seconds})\npathlib.Path('ran.txt').open('a').write('x')\n")
    set_target(home, commands={"test": [sys.executable, str(script)]})
    return home.root / "modernized/orders/ran.txt"


def lines(home: Home, name: str) -> list[dict]:
    path = home.root / ".modernize/state" / name
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def check(home: Home, name: str) -> dict:
    home.cm("proof", "F-001")
    return next(c for c in home.read("migration/F-001/proof.json")["checks"] if c["id"] == name)


def test_a_difference_stops_the_comparison_before_the_tests_and_the_canary(ready: Home, systems):
    ran = marker_tests(ready)
    routes(systems[1], post_status=200)
    ready.cm("baseline", "F-001")
    register(ready)
    out = ready.cm("verify", "F-001")
    assert out.code == 1 and out.json()["testsSkipped"] == "differences" and out.json()["tests"] == {}
    assert not ran.exists()  # the fix loop does not wait for the tests
    assert check(ready, "tests")["status"] == "gap" and "差異があった" in check(ready, "tests")["detail"]
    assert check(ready, "canary")["status"] == "gap" and "差異があった" in check(ready, "canary")["detail"]

    routes(systems[1])  # fixed: nothing differs any more, so the tests run
    assert ready.cm("verify", "F-001").code == 0 and ran.read_text() == "x"


def test_a_difference_that_changes_after_it_was_accepted_needs_a_new_decision(ready: Home, systems):
    ran = marker_tests(ready)
    routes(systems[1], post_status=200)
    ready.cm("baseline", "F-001")
    register(ready)
    diffs = ready.cm("verify", "F-001").json()["differences"]
    ready.cm("accept", "F-001", "--file", "-", stdin=json.dumps([{"path": d["path"], "reason": "仕様変更"} for d in diffs]))
    assert ready.read("migration/F-001/acceptance.json")["differences"]

    systems[1].routes[("POST", "/order.do")] = lambda s: (200, {"Content-Type": "text/html"}, "<html>other</html>")
    out = ready.cm("verify", "F-001")
    assert out.code == 1 and "accepted" not in out.json() and not ran.exists()
    assert stage(ready)["stage"] == "decide"


def test_the_canary_can_be_off_in_the_config_or_for_one_run(ready: Home):
    runs = careful_tests(ready)
    ready.cm("baseline", "F-001")
    register(ready)
    out = ready.cm("verify", "F-001", "--no-canary").json()
    assert out["tests"]["new-web"]["canary"] == "off" and runs.read_text() == "x"  # the tests once, no change made
    assert any("canary は実行していません" in w for w in out["warnings"])
    canary = check(ready, "canary")
    assert canary["status"] == "gap" and "canary: off" in canary["detail"]
    assert ready.cm("proof", "F-001").json()["verdict"] != "PROVEN"

    set_target(ready, canary="off")
    assert ready.cm("verify", "F-001").json()["tests"]["new-web"]["canary"] == "off" and runs.read_text() == "xx"
    set_target(ready, canary="final")
    assert ready.cm("verify", "F-001").json()["tests"]["new-web"]["canary"] == "detected"
    assert (ready.root / CODE).read_text(encoding="utf-8").count("==") == 2

    set_target(ready, canary="sometimes")
    refused = ready.cm("verify", "F-001")
    assert refused.code == 2 and "canary は新側" in refused.err


def test_each_step_of_a_long_command_is_recorded_and_said(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    out = ready.cm("verify", "F-001")
    assert out.code == 0
    rows = [r for r in lines(ready, "progress.jsonl") if r["cmd"] == "verify"]
    run = rows[-1]["run"]
    mine = [r for r in rows if r["run"] == run]
    assert [r["phase"] for r in mine][0] == "start" and mine[-1]["phase"] == "end" and mine[-1]["code"] == 0
    steps = [r["step"] for r in mine if r["phase"] == "step"]
    assert steps.index("scenario") < steps.index("compare") < steps.index("test")  # compare first, then test
    scenario = next(r for r in mine if r["step"] == "scenario")
    assert (scenario["i"], scenario["n"], scenario["feature"], scenario["pid"]) == (1, 1, "F-001", os.getpid())
    assert "[verify F-001]" in out.err and "終了: PASS" in out.err
    # the event log keeps one line per command, and names the run
    assert next(e for e in reversed(lines(ready, "events.jsonl")) if e["cmd"] == "verify")["run"] == run
    record = ready.read(f".modernize/state/runs/{run}.json")
    assert record["end"]["code"] == 0 and record["end"]["summary"] == "PASS"


def test_a_slow_step_keeps_sending_heartbeats(ready: Home, monkeypatch):
    monkeypatch.setattr(progress, "HEARTBEAT", 0.05)
    marker_tests(ready, seconds=0.6)
    ready.cm("baseline", "F-001")
    register(ready)
    assert ready.cm("verify", "F-001").code == 0
    beats = [r for r in lines(ready, "progress.jsonl") if r["phase"] == "heartbeat" and r["cmd"] == "verify"]
    assert len([b for b in beats if b["step"] == "test"]) >= 3


def test_a_background_run_is_followed_by_wait_which_ends_as_the_command_would(ready: Home):
    ready.cm("baseline", "F-001")
    register(ready)
    # started from a process of its own that ends at once, as the agent's shell would: the run outlives it
    started = subprocess.run([sys.executable, "-I", "-X", "utf8", str(progress.RUN_PY), "--home", str(ready.root), "verify", "F-001",
                              "--background"], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert started.returncode == 0, started.stderr
    run = json.loads(started.stdout)["run"]
    done = ready.cm("wait", "F-001", "--timeout", "120")
    assert done.code == 0, done.err
    assert done.json()["verdict"] == "PASS" and done.json()["feature"] == "F-001"
    assert "[verify F-001]" in done.err and "終了: PASS" in done.err
    assert stage(ready)["stage"] == "done"
    again = ready.cm("wait", "F-001", "--run", run)  # an ended run answers at once, with the last line only
    assert again.code == 0 and again.json()["verdict"] == "PASS" and again.err.count("[verify F-001]") == 1
    assert any(e.get("run") == run and e["cmd"] == "verify" for e in lines(ready, "events.jsonl"))


def test_one_run_at_a_time_and_wait_says_when_it_is_still_running(ready: Home):
    marker_tests(ready, seconds=3)
    ready.cm("baseline", "F-001")
    register(ready)
    first = ready.cm("verify", "F-001", "--background").json()
    second = ready.cm("verify", "F-001", "--background").json()
    assert second["run"] == first["run"] and second["already"] is True
    busy = ready.cm("migrate", "F-001", "--file", "-", stdin="{}")
    assert busy.code == 2 and "実行中" in busy.err and "cm wait F-001" in busy.err
    assert "実行中: verify F-001" in ready.cm("status").out
    early = ready.cm("wait", "F-001", "--timeout", "0.2")
    assert early.code == progress.EXIT_TIMEOUT and "まだ実行中" in early.err and early.out == ""
    assert ready.cm("wait", "F-001", "--timeout", "120").code == 0
    assert ready.cm("migrate", "F-001", "--file", "-", stdin="{}").code == 2  # refused for its input now, not for a run


def fake_run(home: Home, run: str, pid, beat: float) -> None:
    home.json_file(f".modernize/state/runs/{run}.json", {"run": run, "cmd": "verify", "feature": "F-001", "pid": pid,
                                                          "started": "2026-12-18T00:00:00+00:00", "beat": beat})


def finished_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_a_run_that_stopped_without_ending_is_called_interrupted(ready: Home):
    fake_run(ready, "r-0000dead", finished_pid(), time.time())
    out = ready.cm("wait", "F-001", "--run", "r-0000dead", "--timeout", "5")
    assert out.code == progress.EXIT_INTERRUPTED and "中断" in out.err
    fake_run(ready, "r-00000old", os.getpid(), time.time() - progress.STALE - 1)  # alive, but silent for too long
    assert ready.cm("wait", "F-001", "--run", "r-00000old", "--timeout", "5").code == progress.EXIT_INTERRUPTED
    assert ready.cm("wait", "F-404").code == 2


def test_a_record_that_cannot_be_read_for_a_moment_is_not_a_run_that_stopped(ready: Home, monkeypatch):
    fake_run(ready, "r-0000live", os.getpid(), time.time())
    real, fails = progress.read, iter([True, True, False])

    def busy(path, default=None):
        if next(fails, False):  # as on Windows while the run writes its next heartbeat
            raise progress.Problem("JSON を読み込めません")
        return real(path, default)

    monkeypatch.setattr(progress, "read", busy)
    assert [r["run"] for r in progress.active(ready.root)] == ["r-0000live"]
    assert progress._load(ready.root / "none.json") is None


def test_another_command_leaves_a_canary_that_is_running_alone(ready: Home):
    from test_next import CAREFUL
    ready.file(".modernize/state/canary/backup", CAREFUL)
    ready.json_file(".modernize/state/canary-pending.json", {"path": CODE, "backup": ".modernize/state/canary/backup"})
    ready.file(CODE, CAREFUL.replace("==", "!="))
    fake_run(ready, "r-0000live", os.getpid(), time.time())  # a verify in another process, changing the file right now
    ready.cm("status")
    assert "!=" in (ready.root / CODE).read_text(encoding="utf-8").splitlines()[2]
    fake_run(ready, "r-0000live", finished_pid(), time.time())  # that process is gone: put the file back
    ready.cm("status")
    assert (ready.root / CODE).read_text(encoding="utf-8") == CAREFUL


def test_whether_a_process_runs_is_asked_without_touching_it():
    assert progress.alive(os.getpid())
    assert not progress.alive(finished_pid())
    assert not progress.alive(None) and not progress.alive(0) and not progress.alive("1")


def test_probe_in_the_background_needs_a_file(ready: Home):
    out = ready.cm("probe", "F-001", "--file", "-", "--background")
    assert out.code == 2 and "標準入力" in out.err


def test_the_live_page_is_not_rebuilt_by_what_a_running_command_writes(ready: Home):
    ready.cm("baseline", "F-001")
    known: dict = {}
    before = dashboard.model_inputs(ready.root, {}, known)
    ready.file(".modernize/state/progress.jsonl", '{"phase": "heartbeat"}\n')
    ready.file(".modernize/state/runs/r-12345678.json", "{}")
    ready.file("migration/F-001/observed/target-x/cancel/open-0.txt", "body")
    ready.file(".modernize/state/canary-pending.json", "{}")
    assert dashboard.model_inputs(ready.root, {}, known) == before
    with open(ready.root / ".modernize/state/events.jsonl", "a", encoding="utf-8") as f:
        f.write('{"cmd": "verify"}\n')  # a command ended: the activity list changes
    assert dashboard.model_inputs(ready.root, {}, known) != before
