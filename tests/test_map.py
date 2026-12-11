"""What /modernize-map relies on: the topology.json gate, evidence packets, checked descriptions, and the renderers."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
from pathlib import Path

import pytest

from conftest import run_cli

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "topology_mailreader.json").read_text(encoding="utf-8"))
LOGON = "apps/mailreader/src/main/java/org/apache/struts/apps/mailreader/actions/LogonAction.java"


def put(workspace, data, system="billing"):
    workspace.file(f"analysis/{system}/topology.json", json.dumps(data, ensure_ascii=False))


def topo(**changes):
    data = copy.deepcopy(FIXTURE)
    data.update(changes)
    return data


# ---------------------------------------------------------------- check

def test_a_valid_topology_passes(workspace):
    put(workspace, FIXTURE)

    result = run_cli("topology", "check", cwd=workspace.root)

    assert result.code == 0, result.err
    assert "ノード 9、ドメイン 3、辺 7、入口 2、業務フロー 1" in result.out


@pytest.mark.parametrize("mutate, message", [
    (lambda d: d["edges"].append({"source": "LogonAction", "target": "Nowhere", "kind": "call"}), "葉ノードではありません: Nowhere"),
    (lambda d: d["edges"].append({"source": "LogonAction", "target": "MainMenuAction", "kind": "jump"}), "edge の kind"),
    (lambda d: d["root"]["children"][0]["children"].append(dict(d["root"]["children"][0]["children"][0])), "id が重複"),
    (lambda d: d["root"]["children"][1]["children"][1].update(file=LOGON), "同じ場所"),
    (lambda d: d["root"]["children"][2]["children"][1].update(id="ds:postgres://app:s3cret@db/app"), "認証情報"),
    (lambda d: d["deadEnds"].append("MainMenuAction"), "呼び出し元があります"),
    (lambda d: d["flows"][0]["steps"][0]["nodes"].append("Ghost"), "業務フロー「ログオンしてメニューを開く」"),
    (lambda d: d["root"].update(kind="domain"), "root は kind"),
])
def test_broken_topologies_are_refused_with_the_reason(workspace, mutate, message):
    data = copy.deepcopy(FIXTURE)
    mutate(data)
    put(workspace, data)

    result = run_cli("topology", "check", cwd=workspace.root)

    assert result.code == 2
    assert message in result.err


def test_check_without_topology(workspace):
    workspace.system("billing", "INTENT.md")

    result = run_cli("topology", "check", cwd=workspace.root)

    assert result.code == 2 and "topology.json がありません" in result.err


# ---------------------------------------------------------------- packets and descriptions

def test_packets_carry_source_and_connections_largest_first(workspace):
    put(workspace, FIXTURE)
    workspace.file(f"legacy/billing/{LOGON}", "public class LogonAction {\n  int MAX_TRIES = 3;\n}\n")

    packets = json.loads(run_cli("topology", "packets", "--top", "3", cwd=workspace.root).out)

    assert [p["id"] for p in packets] == ["RegistrationAction", "SubscriptionAction", "MemoryUserDatabase"]
    logon = json.loads(run_cli("topology", "packets", "--top", "0", cwd=workspace.root).out)
    logon = next(p for p in logon if p["id"] == "LogonAction")
    assert "MAX_TRIES = 3" in logon["source"]
    assert logon["connections"] == {"calls": ["MainMenuAction", "MemoryUserDatabase"], "calledBy": ["Logon.jsp"]}
    store = next(p for p in json.loads(run_cli("topology", "packets", "--top", "0", cwd=workspace.root).out) if p["kind"] == "datastore")
    assert store["source"] == ""


def test_packets_never_read_outside_the_legacy_tree(workspace, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP SECRET", encoding="utf-8")
    data = copy.deepcopy(FIXTURE)
    data["root"]["children"][0]["children"][0]["file"] = "../../../" * 6 + str(secret)
    put(workspace, data)

    assert "TOP SECRET" not in run_cli("topology", "packets", "--top", "0", cwd=workspace.root).out


def test_descriptions_are_merged_only_when_backed_by_the_packet(workspace):
    put(workspace, FIXTURE)
    workspace.file(f"legacy/billing/{LOGON}", "public class LogonAction {\n  int MAX_TRIES = 3;\n}\n")
    descriptions = [
        {"id": "LogonAction", "description": "利用者のログオンを処理し、MemoryUserDatabase で確認して MainMenuAction に進みます。最大 3 回。"},
        {"id": "SubscriptionAction", "description": "購読を編集します。1 日に 500 件まで処理します（BatchLimiter 経由）。"},
        {"id": "Ghost", "description": "存在しないノード"},
    ]
    workspace.file("desc.json", json.dumps(descriptions, ensure_ascii=False))

    result = run_cli("topology", "describe", "--file", "desc.json", cwd=workspace.root)

    saved = json.loads((workspace.root / "analysis/billing/topology.json").read_text(encoding="utf-8"))
    leaves = {c["id"]: c for d in saved["root"]["children"] for c in d.get("children", [])}
    assert result.code == 0, result.err
    assert "1 件取り込みました" in result.out and "2 件は根拠が確認できない" in result.out
    assert "500" in result.out and "BatchLimiter" in result.out
    assert leaves["LogonAction"]["description"].startswith("利用者のログオン")
    assert "description" not in leaves["SubscriptionAction"]


# ---------------------------------------------------------------- render

def test_render_writes_a_self_contained_viewer_and_mermaid(workspace):
    data = topo(observations=["</script><script>alert(1)</script>"])
    put(workspace, data)

    result = run_cli("topology", "render", cwd=workspace.root)

    folder = workspace.root / "analysis/billing"
    html = (folder / "TOPOLOGY.html").read_text(encoding="utf-8")
    assert result.code == 0, result.err
    assert '<html lang="ja">' in html and "システムの構造マップ — MailReader" in html
    assert "<script>alert(1)" not in html and html.count("<script") == 2
    csp = re.search(r'Content-Security-Policy" content="([^"]+)"', html).group(1)
    script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    digest = "sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src '{digest}'" in csp and "default-src 'none'" in csp
    assert "ModernizeMap" in script
    call_graph = (folder / "call-graph.mmd").read_text(encoding="utf-8")
    assert call_graph.startswith("graph TD") and "n_dom_auth -->|2| n_dom_dao" in call_graph
    assert 'n___other["other"]' in call_graph
    assert "-.->|read|" in (folder / "data-lineage.mmd").read_text(encoding="utf-8")
    assert "s0 --> s1" in (folder / "critical-path.mmd").read_text(encoding="utf-8")


def test_render_refuses_a_broken_topology(workspace):
    data = topo()
    data["edges"].append({"source": "X", "target": "Y", "kind": "call"})
    put(workspace, data)

    assert run_cli("topology", "render", cwd=workspace.root).code == 2
    assert not (workspace.root / "analysis/billing/TOPOLOGY.html").exists()


# ---------------------------------------------------------------- status and report

def test_map_stage_and_next_step(workspace):
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")
    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-map billing"

    put(workspace, FIXTURE)

    data = run_cli("status", "--json", cwd=workspace.root).json()
    assert {"id": "map", "artifact": "topology.json", "done": True} in data["stages"]
    assert data["next"]["command"] == "/code-modernization:modernize-extract-rules billing"


def test_unsure_goal_still_returns_to_the_front_door_before_the_map(workspace):
    workspace.file("analysis/billing/intent.json", json.dumps({"goal": "unsure"}))
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")

    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize billing"


def test_report_gets_a_map_tab(workspace):
    put(workspace, FIXTURE)
    run_cli("topology", "render", cwd=workspace.root)
    run_cli("report", "build", cwd=workspace.root)

    html = (workspace.root / "analysis/billing/REPORT.html").read_text(encoding="utf-8")
    data = json.loads(re.search(r'id="report-data">(.*?)</script>', html, re.S).group(1))
    tab = next(t for t in data["tabs"] if t["id"] == "map")
    text = tab["docs"][0]["text"]
    assert tab["label"] == "構造のマップ"
    assert "ノード 9、依存関係 7" in text and "[TOPOLOGY.html](TOPOLOGY.html)" in text
    assert "### ログオンしてメニューを開く" in text and "1. ログオン画面で入力する" in text
