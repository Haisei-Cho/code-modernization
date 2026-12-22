"""The host's hooks: what they add after a ``cm`` command and when a shell finishes, how fast, and that they never fail."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from cm import progress
from conftest import Home
from test_flow import ready  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
RUN_PY = ROOT / "plugin/runtime/run.py"


def shell(home: Home, command: str, tool: str = "powershell") -> str:
    """A postToolUse event as Copilot CLI sends it for a shell tool (toolArgs is a JSON string)."""
    return json.dumps({"timestamp": 1765000000000, "cwd": str(home.root), "toolName": tool,
                       "toolArgs": json.dumps({"command": command, "description": "cm"}),
                       "toolResult": {"resultType": "success", "textResultForLlm": "..."}})


def finished(home: Home, kind: str = "shell_completed") -> str:
    return json.dumps({"timestamp": 1765000000000, "cwd": str(home.root), "notification_type": kind,
                       "title": "Shell completed", "message": "..."})


def added(result) -> str:
    assert result.code == 0 and result.err == ""
    return json.loads(result.out)["additionalContext"] if result.out else ""


def test_after_a_cm_command_the_agent_reads_the_next_step(ready: Home):
    assert ready.cm("baseline", "F-001").code == 0
    saved = ready.read(".modernize/state/next.json")
    assert saved["next"]["command"] == ready.cm("status", "--json").json()["next"]["command"]
    windows = 'powershell -NoProfile -ExecutionPolicy Bypass -File "C:/Users/me/.copilot/installed-plugins/x/code-modernization/bin/cm.ps1" baseline F-001'
    text = added(ready.cm("hook", "tool-use", stdin=shell(ready, windows)))
    assert text == f"次: {saved['next']['command']}（{saved['next']['reason']}）"
    posix = 'cd /work && sh "/home/me/.copilot/installed-plugins/code-modernization/bin/cm" features show --id F-001'
    assert added(ready.cm("hook", "tool-use", stdin=shell(ready, posix, "bash"))) == text
    assert added(ready.cm("hook", "tool-use", stdin=shell(ready, "cm doctor"))) == text  # cm on the PATH
    # nothing to add: not cm, not a shell, cm's own word on what comes next, or a background start (it says cm wait)
    for command, tool in (("git status", "bash"), ("echo cm verify", "bash"), ("sh bin/cm status --json", "bash"),
                          ("sh bin/cm verify F-001 --background", "bash"), ("sh bin/cm wait F-001", "bash"),
                          ("sh bin/cm verify F-001", "view")):
        assert added(ready.cm("hook", "tool-use", stdin=shell(ready, command, tool))) == "", command


def test_while_a_long_command_runs_the_next_step_is_to_wait_for_it(ready: Home):
    progress.begin(ready.root, "verify", "F-001")
    try:
        text = added(ready.cm("hook", "tool-use", stdin=shell(ready, 'sh "x/bin/cm" proof F-001', "bash")))
    finally:
        progress.finish(0)
    assert text.startswith("実行中: verify F-001") and "`cm wait F-001`" in text


def in_background(home: Home, cmd: str, summary: str = "") -> None:
    """A run as --background records it (begun in this process, to keep the test quick)."""
    run_id = progress.new_id()
    home.json_file(f".modernize/state/runs/{run_id}.json", {"run": run_id, "cmd": cmd, "feature": "F-001", "background": True,
                                                            "started": "2026-12-14T01:00:00+00:00", "t": time.time(), "pid": None,
                                                            "beat": time.time()})
    progress.begin(home.root, cmd, "F-001", run_id)
    if summary:
        progress.summary(summary)
    progress.finish(0)


def test_a_finished_shell_reports_a_background_run_nobody_has_read_once(ready: Home):
    assert added(ready.cm("hook", "notification", stdin=finished(ready))) == ""  # cm detect ran, in the foreground
    in_background(ready, "baseline", "確定")
    text = added(ready.cm("hook", "notification", stdin=finished(ready, "shell_detached_completed")))
    assert text.startswith("cm baseline F-001 が終了しました（終了コード 0、確定）") and "`cm wait F-001`" in text
    assert added(ready.cm("hook", "notification", stdin=finished(ready))) == ""  # said once
    in_background(ready, "baseline")
    ready.cm("wait", "F-001")  # the agent read the result itself
    assert added(ready.cm("hook", "notification", stdin=finished(ready))) == ""
    assert added(ready.cm("hook", "notification", stdin=finished(ready, "agent_idle"))) == ""


def test_a_hook_never_fails(ready: Home, tmp_path):
    for event in ("tool-use", "notification", "subagent-stop"):
        for stdin in ("", "not json", "[]", "{}", json.dumps({"cwd": 5, "toolName": "bash", "toolArgs": "{bad"})):
            result = ready.cm("hook", event, stdin=stdin)
            assert (result.code, result.out) == (0, ""), (event, stdin)
    # a folder that is not a Home: nothing to say
    elsewhere = Home(tmp_path / "elsewhere")
    elsewhere.root.mkdir()
    assert added(elsewhere.cm("hook", "tool-use", stdin=shell(elsewhere, "sh bin/cm doctor", "bash"))) == ""


def test_a_hook_starts_quickly_without_loading_the_command_line(ready: Home):
    ready.cm("baseline", "F-001")
    payload = shell(ready, 'sh "x/bin/cm" doctor', "bash")
    probe = ("import runpy, sys; sys.argv = [sys.argv[1], 'hook', 'tool-use']; "
             "import atexit; atexit.register(lambda: sys.stderr.write('cli loaded' if 'cm.cli' in sys.modules else 'cli not loaded'))\n"
             "runpy.run_path(sys.argv[0], run_name='__main__')")
    out = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", probe, str(RUN_PY)], input=payload, capture_output=True,
                         text=True, encoding="utf-8", cwd=ready.root)
    assert out.returncode == 0 and json.loads(out.stdout)["additionalContext"].startswith("次: ") and "cli not loaded" in out.stderr
    times = []
    for _ in range(3):
        started = time.monotonic()
        subprocess.run([sys.executable, "-I", "-X", "utf8", str(RUN_PY), "hook", "tool-use"], input=payload, capture_output=True,
                       text=True, encoding="utf-8", cwd=ready.root, check=True)
        times.append(time.monotonic() - started)
    assert min(times) < 0.5, times  # about 0.1 s here; the full command line alone takes longer to load


def test_every_hook_has_both_shells_and_finds_the_plugin_the_same_way():
    doc = json.loads((ROOT / "plugin/hooks.json").read_text(encoding="utf-8"))
    hooks = doc["hooks"]
    assert set(hooks) == {"subagentStop", "postToolUse", "notification", "sessionStart", "sessionEnd"}
    assert hooks["postToolUse"][0]["matcher"] == "bash|powershell|edit|create|apply_patch"
    assert hooks["notification"][0]["matcher"] == "shell_completed|shell_detached_completed"
    roots = set()
    for name, (entry,) in hooks.items():
        event = entry["bash"].split(" hook ")[1].split(";")[0]
        assert event in ("subagent-stop", "tool-use", "notification", "session-start", "session-end")
        assert entry["bash"].endswith("exit 0")
        assert f"hook {event} }}; exit 0" in entry["powershell"]
        assert "& powershell -NoProfile -ExecutionPolicy Bypass -File" in entry["powershell"]  # always there, unlike PowerShell 7
        roots.add(entry["bash"].split("[ -n \"$r\" ] &&")[0])
    assert len(roots) == 1


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell"), reason="Windows PowerShell")
def test_the_powershell_hook_runs_on_windows_powershell_and_keeps_the_text_as_it_was(tmp_path):
    """The command in hooks.json, run as the host runs it, on Windows PowerShell 5.1 (no PowerShell 7 needed): cm.ps1
    must parse there (it has a BOM), and the event's JSON must reach cm unchanged (a path in Japanese finds the Home)."""
    home = Home(tmp_path / "作業フォルダ")
    home.json_file(".modernize/config.json", {})
    home.json_file(".modernize/state/next.json", {"next": {"command": "/code-modernization:modernize-verify F-001", "reason": "比較"}})
    command = json.loads((ROOT / "plugin/hooks.json").read_text(encoding="utf-8"))["hooks"]["postToolUse"][0]["powershell"]
    out = subprocess.run(["powershell", "-NoProfile", "-Command", command], input=shell(home, 'sh "x/bin/cm" migrate F-001').encode("utf-8"),
                         capture_output=True, env={**os.environ, "PLUGIN_ROOT": str(ROOT / "plugin")}, cwd=tmp_path, timeout=60)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    assert json.loads(out.stdout.decode("utf-8"))["additionalContext"] == "次: /code-modernization:modernize-verify F-001（比較）"


def test_nothing_the_plugin_ships_needs_powershell_7():
    """An agent told to try pwsh first fails and calls again on every PC without it (ADR 0013). hooks.py knows the name
    only to recognize a host's shell tool."""
    texts = [p for p in (ROOT / "plugin").rglob("*") if p.suffix in {".md", ".json", ".ps1", ".py"} or p.name == "cm"]
    assert [p.name for p in texts if p.is_file() and "pwsh" in p.read_text(encoding="utf-8")] == ["hooks.py"]


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell"), reason="Windows PowerShell")
def test_the_windows_launcher_takes_json_from_standard_input(tmp_path):
    """Windows PowerShell refuses a lone - after -File before cm.ps1 starts, so the help says --file=-."""
    home = Home(tmp_path)
    home.json_file(".modernize/config.json", {})
    out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "plugin/bin/cm.ps1"),
                          "init", "--draft", "--file=-"], input='{"components": [{"id": "受注", "side": "target"}]}'.encode("utf-8"),
                         capture_output=True, cwd=tmp_path, timeout=60)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    assert "受注: 場所" in json.loads(out.stdout.decode("utf-8"))["missing"]


def test_the_windows_launcher_has_a_bom():
    """Windows PowerShell 5.1 reads a script without one in the system code page, and the Japanese in it breaks the parse."""
    assert (ROOT / "plugin/bin/cm.ps1").read_bytes().startswith(b"\xef\xbb\xbf")


def edit_event(home: Home, tool: str, args: dict) -> str:
    return json.dumps({"cwd": str(home.root), "toolName": tool, "toolArgs": json.dumps(args),
                       "toolResult": {"resultType": "success", "textResultForLlm": "ok"}})


def activity(home: Home) -> list[dict]:
    path = home.root / ".modernize/state/activity.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_an_edit_of_the_legacy_code_is_pointed_out_at_once(ready: Home):
    legacy = next(c["path"] for c in ready.read(".modernize/config.json")["components"] if c["side"] == "legacy")
    text = added(ready.cm("hook", "tool-use", stdin=edit_event(ready, "edit", {"path": str(ready.root / legacy / "x.jsp"), "old_str": "a", "new_str": "b"})))
    assert text.startswith(f"旧コードを変更しました（{legacy}/x.jsp）") and "`cm doctor`" in text
    patch = f"*** Begin Patch\n*** Update File: {legacy}/y.jsp\n@@\n-a\n+b\n*** End Patch"
    assert "旧コードを変更しました" in added(ready.cm("hook", "tool-use", stdin=edit_event(ready, "apply_patch", {"input": patch})))
    assert added(ready.cm("hook", "tool-use", stdin=edit_event(ready, "create", {"path": "notes/plan.md", "file_text": "x"}))) == ""
    assert [a["paths"] for a in activity(ready)] == [[f"{legacy}/x.jsp"], [f"{legacy}/y.jsp"], ["notes/plan.md"]]


def test_an_edit_of_the_new_code_while_a_run_goes_is_pointed_out(ready: Home):
    target = next(c["path"] for c in ready.read(".modernize/config.json")["components"] if c["side"] == "target")
    event = edit_event(ready, "edit", {"path": f"{target}/src/A.java"})
    assert added(ready.cm("hook", "tool-use", stdin=event)) == ""  # nothing runs: editing the new code is the work
    progress.begin(ready.root, "verify", "F-001")
    try:
        text = added(ready.cm("hook", "tool-use", stdin=event))
    finally:
        progress.finish(0)
    assert text.startswith("verify F-001") and "実行中に新コードを変更しました" in text


def test_a_session_is_told_the_next_step_and_both_ends_are_kept(ready: Home, tmp_path):
    ready.cm("baseline", "F-001")
    start = json.dumps({"cwd": str(ready.root), "source": "resume", "initialPrompt": "続けて"})
    text = added(ready.cm("hook", "session-start", stdin=start))
    assert "code-modernization" in text and "次: " in text
    assert ready.cm("hook", "session-end", stdin=json.dumps({"cwd": str(ready.root), "reason": "complete"})).out == ""
    assert [(a["kind"], a["what"]) for a in activity(ready) if a["kind"] == "session"] == [("session", "start"), ("session", "end")]
    elsewhere = Home(tmp_path / "elsewhere")
    elsewhere.root.mkdir()
    assert elsewhere.cm("hook", "session-start", stdin=json.dumps({"cwd": str(elsewhere.root)})).out == ""
    assert not (elsewhere.root / ".modernize").exists()  # a folder that is not a Home gets nothing written into it
