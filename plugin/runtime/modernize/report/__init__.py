"""REPORT.html: one self-contained page with everything known about a system so far.

The page is rebuilt from disk every time; every input file is optional. The artifacts come from untrusted code,
so their text is treated as hostile: it travels only as escaped JSON inside a non-executable script block, the
page builds its DOM with ``textContent`` and ``createElement`` (never HTML strings), and a Content-Security-Policy
allows only the page's own script and style (pinned by hash) and blocks every external request. Files named
``*.local.*`` or ``SECRETS*``, links, and anything outside the workspace are never read.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from modernize import state as state_mod
from modernize.i18n import t
from modernize import fsutil

REPORT_NAME = "REPORT.html"
FILE_CAP = 3 << 20  # bytes read from one file
TOTAL_CAP = 6 << 20  # bytes read from all files together

# Tabs after the overview, each with the documents it shows (in order). A tab appears only when one exists.
TABS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("assessment", ("ASSESSMENT.md",)),
    ("rules", ("BUSINESS_RULES.md", "RULE_REVIEWS.md", "DATA_OBJECTS.md")),
    ("brief", ("MODERNIZATION_BRIEF.md",)),
    ("security", ("SECURITY_FINDINGS.md",)),
    ("delta", ("DELTA_CATALOG.md", "BASELINE.md", "PLAYBOOK.md")),
    ("spec", ("AI_NATIVE_SPEC.md", "REIMAGINED_ARCHITECTURE.md")),
    ("proof", ("VERIFICATION.md",)),
)
OVERVIEW_DOCS = ("INTENT.md", "PREFLIGHT.md")


class NothingToReport(Exception):
    """There is no system to report on (no name given and none found, or no analysis folder for it)."""


@dataclass
class Reader:
    """Every read from the workspace goes through here: caps, refusals and notes for the page."""

    root: Path
    language: str
    used: int = 0
    notes: list[str] = field(default_factory=list)
    found: list[dict] = field(default_factory=list)

    def read(self, path: Path, label: str) -> dict | None:
        name = path.name.lower()
        if ".local." in name or name.startswith("secrets"):
            return None
        try:
            info = os.lstat(path)
        except OSError:
            return None
        real = Path(os.path.realpath(path))
        if not stat.S_ISREG(info.st_mode) or not real.is_relative_to(self.root):
            self.notes.append(t(self.language, "report.note.not_read", name=label))
            return None
        budget = min(FILE_CAP, TOTAL_CAP - self.used)
        if budget <= 0:
            self.notes.append(t(self.language, "report.note.total_cap", name=label))
            return None
        with open(path, "rb") as stream:
            raw = stream.read(budget + 1)
        truncated = len(raw) > budget
        raw = raw[:budget]
        self.used += len(raw)
        if truncated:
            self.notes.append(t(self.language, "report.note.truncated", name=label))
        modified = _day(info.st_mtime)
        self.found.append({"name": label, "size": info.st_size, "modified": modified})
        text = raw.decode("utf-8", errors="replace").replace("\x00", "")
        return {"name": label, "modified": modified, "text": text}


def _day(timestamp: float) -> str:
    return datetime.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")


def collect(root: Path, system: str | None, host: str = "cli") -> dict:
    """Everything the page shows, as plain data (also what the tests look at)."""
    ws = state_mod.read(root, system, host)
    if ws.system is None:
        raise NothingToReport(t(ws.config.language, "report.error.no_system"))
    lang = ws.config.language
    folder = ws.root / state_mod.ANALYSIS_DIR / ws.system
    if not folder.is_dir():
        raise NothingToReport(t(lang, "report.error.no_analysis", system=ws.system))

    reader = Reader(ws.root, lang)

    def docs(names: tuple[str, ...]) -> list[dict]:
        return [d for d in (reader.read(folder / n, n) for n in names) if d is not None]

    overview = docs(OVERVIEW_DOCS)
    tabs = [{"id": "overview", "label": t(lang, "report.tab.overview"), "docs": overview}]
    map_doc = _map_summary(folder, reader, lang)
    if map_doc:
        tabs.append({"id": "map", "label": t(lang, "report.tab.map"), "docs": [map_doc]})
    for tab_id, names in TABS:
        found = docs(names)
        if found:
            tabs.append({"id": tab_id, "label": t(lang, f"report.tab.{tab_id}"), "docs": found})

    return {
        "lang": lang,
        "system": ws.system,
        "goal": t(lang, f"goal.{ws.intent.goal}") if ws.intent else None,
        "generated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "stages": [
            {"id": s.id, "label": t(lang, f"stage.{s.id}"), "artifact": s.artifact, "done": s.done} for s in ws.stages
        ],
        "next": {"command": ws.next.command, "reason": t(lang, ws.next.reason, **ws.next.reason_values)},
        "tabs": tabs,
        "found": reader.found,
        "notes": reader.notes,
        "labels": {key: t(lang, f"report.label.{key}") for key in LABEL_KEYS},
    }


def _map_summary(folder: Path, reader: Reader, lang: str) -> dict | None:
    """The map tab: counts, observations and flows from topology.json, with a link to TOPOLOGY.html."""
    raw = reader.read(folder / "topology.json", "topology.json")
    if raw is None:
        return None
    try:
        data = json.loads(raw["text"])
        leaves = []

        def walk(node: dict) -> None:
            for child in node.get("children", []):
                (walk if "children" in child else leaves.append)(child)

        walk(data["root"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"name": "topology.json", "modified": raw["modified"], "text": t(lang, "report.map.unreadable")}
    lines = [t(lang, "report.map.counts", leaves=len(leaves), edges=len(data.get("edges", [])),
               entries=len(data.get("entryPoints", [])), dead=len(data.get("deadEnds", [])))]
    if (folder / "TOPOLOGY.html").is_file():
        lines += ["", t(lang, "report.map.open")]
    observations = [o for o in data.get("observations", []) if isinstance(o, str)]
    if observations:
        lines += ["", "## " + t(lang, "map.label.observations"), ""] + [f"- {o}" for o in observations]
    for flow in data.get("flows", []) or []:
        if not isinstance(flow, dict):
            continue
        lines += ["", f"### {flow.get('name', '')}", ""]
        if flow.get("description"):
            lines += [str(flow["description"]), ""]
        lines += [f"{i}. {step.get('label', '')}" for i, step in enumerate(flow.get("steps", []), start=1)
                  if isinstance(step, dict)]
    return {"name": "topology.json", "modified": raw["modified"], "text": "\n".join(lines)}


LABEL_KEYS = (
    "title", "generated", "goal", "next", "reason", "copy", "copied", "steps", "done", "missing", "files", "file",
    "size", "modified", "notes", "empty", "no_docs",
)


def _json_for_html(data: dict) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for raw, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        text = text.replace(raw, escaped)
    return text


def _sha256(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def _asset(name: str) -> str:
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")


def render(data: dict) -> str:
    script, style = _asset("app.js"), _asset("style.css")
    csp = (
        "default-src 'none'; "
        f"script-src '{_sha256(script)}'; style-src '{_sha256(style)}'; "
        "img-src data:; base-uri 'none'; form-action 'none'"
    )
    page = _asset("template.html")
    # The workspace data goes in last, so that no marker text inside it can be substituted afterwards.
    for marker, value in (
        ("@@LANG@@", _escape(data["lang"])),
        ("@@TITLE@@", _escape(data["labels"]["title"] + " — " + data["system"])),
        ("@@CSP@@", csp),
        ("@@STYLE@@", style),
        ("@@SCRIPT@@", script),
        ("@@DATA@@", _json_for_html(data)),
    ):
        page = page.replace(marker, value, 1)
    return page


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def build(root: Path, system: str | None, out: Path | None = None, host: str = "cli") -> Path:
    """Write the report and return its path. Raises NothingToReport when there is nothing to report on."""
    data = collect(root, system, host)
    target = out or (root.resolve() / state_mod.ANALYSIS_DIR / data["system"] / REPORT_NAME)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".report-", suffix=".html", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(render(data))
        fsutil.replace(temp, target)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
    return target
