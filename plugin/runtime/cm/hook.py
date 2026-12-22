"""The ``subagentStop`` hook: when a subagent ends, take the evidence report out of its final answer, check it and keep it.

A report is a fenced json block whose top level has ``"cm": "evidence"`` and a ``component``. Nothing here decides
anything: ``packs.normalise`` checks every file and line, and a report that fails is recorded as rejected. The hook never
blocks the agent and never raises: a hook that fails must not stop the work.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from . import packs, project
from .core import EVIDENCE, Problem, inside, now, save

FENCE = re.compile(r"```(?:json)?\s*\n(.*?)\n\s*```", re.S)
LOG = ".modernize/state/hook-log.jsonl"


def find_report(text: str) -> dict | None:
    """The last evidence report in the text."""
    found = None
    for block in FENCE.findall(text or ""):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("cm") == "evidence" and isinstance(data.get("component"), str):
            found = data
    return found


def _log(home: Path, entry: dict) -> None:
    path = inside(home, LOG)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"time": now(), **entry}, ensure_ascii=False) + "\n")


def subagent_stop(home: Path, payload: dict) -> str | None:
    """Handle one event. Returns a line to show, or None when there was nothing to do."""
    text = payload.get("response") or payload.get("last_assistant_message") or ""
    report = find_report(text if isinstance(text, str) else "")
    if report is None or not inside(home, ".modernize/config.json").is_file():
        return None
    agent = str(payload.get("agentName") or payload.get("agent_name") or "agent")
    try:
        cfg = project.load(home)
        result = packs.normalise(home, project.component(cfg, report["component"], "legacy"), report, source=f"hook:{agent}")
        save(inside(home, EVIDENCE / f"agent-{uuid.uuid4().hex[:10]}.json"), result)
    except Problem as exc:
        _log(home, {"agent": agent, "accepted": False, "reason": str(exc)})
        return f"調査報告を拒否しました（{agent}）: {exc} 報告を修正して `cm evidence add` で登録し直してください。"
    _log(home, {"agent": agent, "accepted": True, "entries": len(result["entries"]), "edges": len(result["edges"]),
                "rejected": len(result["rejected"])})
    first = result["rejected"][0] if result["rejected"] else {}
    label = first.get("label")  # kept as it was reported, which may not be an object
    what = f"{first['from']} → {first['to']}" if "from" in first else str(label.get("text", "") if isinstance(label, dict) else label)[:40]
    left_out = f" 確認できなかったもの {len(result['rejected'])} 件は除外しました（例: {what}: {first['reason']}）。" if first else ""
    more = "".join(f"、{label} {len(result[k])} 件" for k, label in (("interceptors", "前後で動く処理"), ("explained", "届かない理由の説明"),
                                                                    ("labels", "説明・名前・質問")) if result[k])
    return f"調査報告を証拠として保存しました（{agent}）: 入口 {len(result['entries'])} 件、依存関係 {len(result['edges'])} 件{more}。{left_out}"
