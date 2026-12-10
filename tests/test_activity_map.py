"""The postToolUse activity log and the dashboard map (topology, or read off the legacy tree)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import run_cli
from test_dashboard import get, server  # noqa: F401 - the server fixture

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "topology_mailreader.json").read_text(encoding="utf-8"))
LOGON = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/LogonAction.java"


@pytest.fixture(autouse=True)
def no_browser(monkeypatch):
    monkeypatch.setenv("MODERNIZE_NO_BROWSER", "1")


def hook(workspace, payload):
    result = run_cli("hook", "post-tool-use", cwd=workspace.root, stdin=json.dumps(payload))
    assert result.code == 0 and isinstance(json.loads(result.out), dict)


def events(workspace):
    log = workspace.root / ".modernize/activity.jsonl"
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


# ---------------------------------------------------------------- the activity log

def test_reads_and_writes_are_logged_relative_to_the_workspace(workspace):
    workspace.system("billing")
    hook(workspace, {"toolName": "view", "toolArgs": {"path": str(workspace.root / "legacy/billing/A.java")},
                     "cwd": str(workspace.root)})
    hook(workspace, {"tool_name": "edit", "tool_input": json.dumps({"file_path": "modernized/billing/B.java"}),
                     "cwd": str(workspace.root)})

    logged = events(workspace)

    assert [(e["kind"], e["path"]) for e in logged] == [("read", "legacy/billing/A.java"),
                                                         ("write", "modernized/billing/B.java")]
    assert set(logged[0]) == {"t", "kind", "path"}, "only the kind, the path and the time are kept"


PATCH = ("*** Begin Patch\n*** Add File: {root}\\analysis\\billing\\ASSESSMENT.md\n+# x\n"
         "*** Update File: modernized/billing/B.java\n@@\n-a\n+b\n*** Delete File: modernized/billing/Old.java\n"
         "*** End Patch\n")


@pytest.mark.parametrize("wrap", [lambda p: p, lambda p: {"input": p}, lambda p: json.dumps({"input": p})],
                         ids=["raw", "dict", "json"])
def test_apply_patch_writes_are_logged_from_the_patch_headers(workspace, wrap):
    """The Copilot CLI writes files with apply_patch, whose paths are only in the patch text."""
    workspace.system("billing")
    patch = PATCH.format(root=workspace.root)

    hook(workspace, {"toolName": "apply_patch", "toolArgs": wrap(patch), "cwd": str(workspace.root)})

    assert [(e["kind"], e["path"]) for e in events(workspace)] == [
        ("write", "analysis/billing/ASSESSMENT.md"), ("write", "modernized/billing/B.java"),
        ("write", "modernized/billing/Old.java")]


@pytest.mark.parametrize("payload", [
    {"toolName": "bash", "toolArgs": {"command": "cat legacy/billing/A.java"}},
    {"toolName": "view", "toolArgs": {"path": "/somewhere/else/secret.txt"}},
    {"toolName": "view", "toolArgs": {"path": ".modernize/activity.jsonl"}},
    {"toolName": "view", "toolArgs": "not json"},
])
def test_other_tools_and_paths_are_not_logged(workspace, payload):
    workspace.system("billing")

    hook(workspace, {**payload, "cwd": str(workspace.root)})

    assert events(workspace) == []


def test_nothing_is_logged_outside_a_modernization_workspace(workspace):
    hook(workspace, {"toolName": "view", "toolArgs": {"path": "README.md"}, "cwd": str(workspace.root)})

    assert not (workspace.root / ".modernize").exists()


def test_the_log_is_trimmed(workspace):
    workspace.system("billing")
    big = "\n".join(json.dumps({"t": i, "kind": "read", "path": f"legacy/billing/{'x' * 300}{i}.java"}) for i in range(3000))
    workspace.file(".modernize/activity.jsonl", big + "\n")

    hook(workspace, {"toolName": "view", "toolArgs": {"path": "legacy/billing/A.java"}, "cwd": str(workspace.root)})

    lines = (workspace.root / ".modernize/activity.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2000
    assert json.loads(lines[-1])["path"] == "legacy/billing/A.java"


# ---------------------------------------------------------------- the map over HTTP

def mapped(url):
    return json.loads(get(url + "api/map")[2])


def leaves_of(estate):
    found = []
    for domain in estate["root"]["children"]:
        found += [(domain["name"], leaf["id"]) for leaf in domain["children"]]
    return found


def test_map_uses_build_modules(server, workspace):  # noqa: F811
    workspace.file("legacy/billing/pom.xml", "<project/>")
    workspace.file("legacy/billing/core/pom.xml", "<project/>")
    workspace.file("legacy/billing/core/src/A.java", "a\nb\n")
    workspace.file("legacy/billing/web/pom.xml", "<project/>")
    workspace.file("legacy/billing/web/src/B.java", "c\n")

    estate = mapped(server)

    assert estate["mode"] == "modules"
    assert leaves_of(estate) == [("billing", "core"), ("billing", "web")]


def test_map_uses_files_without_build_files(server, workspace):  # noqa: F811
    workspace.file("legacy/billing/src/PROG1.cbl", "x\n")
    workspace.file("legacy/billing/src/PROG2.cbl", "x\n")
    workspace.file("legacy/billing/jcl/RUN.jcl", "x\n")

    estate = mapped(server)

    assert estate["mode"] == "files"
    assert sorted(l for _, l in leaves_of(estate)) == ["jcl/RUN.jcl", "src/PROG1.cbl", "src/PROG2.cbl"]


def test_map_uses_directories_for_a_large_tree(server, workspace):  # noqa: F811
    for i in range(401):
        workspace.file(f"legacy/billing/{'a' if i % 2 else 'b'}/sub{i % 3}/F{i}.c", "x\n")

    estate = mapped(server)

    assert estate["mode"] == "directories"
    assert len(leaves_of(estate)) == 6


def test_map_prefers_a_valid_topology(server, workspace):  # noqa: F811
    workspace.file("legacy/billing/pom.xml", "<project/>")
    workspace.file("analysis/billing/topology.json", json.dumps(FIXTURE, ensure_ascii=False))

    assert mapped(server)["mode"] == "topology"

    broken = dict(FIXTURE, edges=[{"source": "X", "target": "Y", "kind": "call"}])
    workspace.file("analysis/billing/topology.json", json.dumps(broken, ensure_ascii=False))
    assert mapped(server)["mode"] == "files"


def test_activity_is_matched_to_the_tile_that_contains_it(server, workspace):  # noqa: F811
    workspace.file("analysis/billing/topology.json", json.dumps(FIXTURE, ensure_ascii=False))
    workspace.file(f"legacy/billing/{LOGON}", "class LogonAction {}\n")
    hook(workspace, {"toolName": "view", "toolArgs": {"path": f"legacy/billing/{LOGON}"}, "cwd": str(workspace.root)})
    hook(workspace, {"toolName": "view", "toolArgs": {"path": "legacy/billing/apps/mailreader/pom.xml"},
                     "cwd": str(workspace.root)})

    answer = json.loads(get(server + "api/activity?after=0")[2])
    later = json.loads(get(server + f"api/activity?after={answer['events'][-1]['t']}")[2])

    assert [e["leaf"] for e in answer["events"]] == ["LogonAction", None]
    assert later["events"] == []


def test_the_treemap_script_is_served(server):  # noqa: F811
    status, headers, body = get(server + "treemap.js")

    assert status == 200 and "javascript" in headers["Content-Type"]
    assert b"ModernizeMap" in body
