"""The Modernization Brief: its structure gate, the person's approval, and the gates the build commands obey.

The model writes MODERNIZATION_BRIEF.md; this module checks the structure later commands read (the eight sections, the
phase blocks, module ids from the map, a Behavior Contract free of rules a person disputed), records an approval bound
to the exact text that was approved (a later edit voids it), and answers whether a build command may run on a module.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from modernize import rules as rules_mod
from modernize import topology as topology_mod

BRIEF_MD = "MODERNIZATION_BRIEF.md"
APPROVAL_JSON = "BRIEF_APPROVAL.json"
SECTIONS = ("Objective", "Target Architecture", "Phased Sequence", "Business Walkthroughs", "Behavior Contract",
            "Validation Strategy", "Open Questions", "Approval Block")
COMMANDS = ("modernize-transform", "modernize-uplift", "modernize-reimagine")
SCALES = ("S", "M", "L", "XL")
COVERS = ("phase1", "full")
RULE_ID = re.compile(r"\bRULE-\d{3,}\b")
PHASE = re.compile(r"^####\s+Phase\s+(\d+)\s*[—–-]\s*(.+?)\s*$", re.M)


class BriefError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


@dataclass
class Phase:
    number: int
    name: str
    command: str = ""
    modules: list[str] = field(default_factory=list)
    scale: str = ""
    entry: list[str] = field(default_factory=list)
    exit: list[str] = field(default_factory=list)


@dataclass
class Brief:
    text: str
    sections: dict[str, str]
    phases: list[Phase]
    problems: list[tuple[str, dict]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _sections(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    matches = list(re.finditer(r"^##\s+(?:\d+\.\s*)?(.+?)\s*$", text, re.M))
    for i, match in enumerate(matches):
        title = match.group(1).strip()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        for section in SECTIONS:
            if title == section or title.startswith(section + " ") or title.startswith(section + "（") or title.startswith(section + "("):
                found.setdefault(section, text[match.end():end])
    return found


def _phases(text: str) -> list[Phase]:
    matches = list(PHASE.finditer(text))
    phases = []
    for i, match in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[match.end():end]
        nxt = re.search(r"^#{1,3}\s", body, re.M)
        body = body[: nxt.start()] if nxt else body
        phase = Phase(int(match.group(1)), match.group(2))
        command = re.search(r"^Command:\s*/?(?:[\w-]+:)?(modernize-[\w-]+)", body, re.M)
        phase.command = command.group(1) if command else ""
        modules = re.search(r"^Modules:\s*(.+)$", body, re.M)
        phase.modules = [m.strip().strip("`") for m in modules.group(1).split(",") if m.strip()] if modules else []
        scale = re.search(r"^Scale:\s*(\S+)", body, re.M)
        phase.scale = scale.group(1) if scale else ""
        block = None
        for line in body.splitlines():
            if line.startswith("Entry criteria"):
                block = phase.entry
            elif line.startswith("Exit criteria"):
                block = phase.exit
            elif block is not None and re.match(r"^\s*-\s*\[[ xX]\]", line):
                block.append(line.strip())
            elif block is not None and line.strip() and not line.startswith((" ", "-", "Proposed revision")):
                block = None
        phases.append(phase)
    return phases


def parse(text: str) -> Brief:
    return Brief(text, _sections(text), _phases(text))


def load(folder: Path) -> Brief | None:
    try:
        return parse((folder / BRIEF_MD).read_text(encoding="utf-8"))
    except OSError:
        return None


def check(folder: Path, ledger: dict[str, dict]) -> Brief:
    brief = load(folder)
    if brief is None:
        raise BriefError("brief.error.missing", path=str(folder / BRIEF_MD))
    problem = brief.problems.append
    missing = [s for s in SECTIONS if s not in brief.sections]
    if missing:
        problem(("brief.check.sections", {"sections": ", ".join(missing)}))
    if not brief.phases:
        problem(("brief.check.no_phases", {}))
    try:
        topo = topology_mod.check(topology_mod.load(folder))
        leaves = set(topo.leaves)
    except topology_mod.TopologyError:
        leaves = None
    for index, phase in enumerate(brief.phases, start=1):
        if phase.number != index:
            problem(("brief.check.numbering", {"number": phase.number, "expected": index}))
        if phase.command not in COMMANDS:
            problem(("brief.check.command", {"phase": phase.number, "commands": ", ".join(COMMANDS)}))
        if not phase.modules:
            problem(("brief.check.modules", {"phase": phase.number}))
        elif leaves is not None:
            unknown = [m for m in phase.modules if m not in leaves]
            if unknown:
                problem(("brief.check.unknown_modules", {"phase": phase.number, "modules": ", ".join(unknown)}))
        if phase.scale not in SCALES:
            problem(("brief.check.scale", {"phase": phase.number}))
        if not phase.entry or not phase.exit:
            problem(("brief.check.criteria", {"phase": phase.number}))
    if re.search(r"```\s*mermaid\s*\n\s*gantt", brief.text):
        problem(("brief.check.gantt", {}))
    if re.search(r"(?i)person[- ]?(?:months?|days?|weeks?)|人月|人日|人週", brief.text):
        problem(("brief.check.estimate", {}))
    contract = brief.sections.get("Behavior Contract", "")
    disputed = sorted(r for r in set(RULE_ID.findall(contract))
                      if ledger.get(r, {}).get("verdict") in ("wrong", "discuss")
                      and not _listed_as_open(contract, r))
    if disputed:
        problem(("brief.check.disputed", {"rules": ", ".join(disputed)}))
    approval = brief.sections.get("Approval Block", "")
    if "Approved by:" not in approval or "Approval covers:" not in approval:
        problem(("brief.check.approval_block", {}))
    return brief


def _listed_as_open(contract: str, rule_id: str) -> bool:
    """A disputed rule may appear in the contract only on a line that marks it as open / blocked."""
    return all(re.search(r"(?i)open|blocked|未決|保留|要相談|ブロック", line)
               for line in contract.splitlines() if rule_id in line)


# ---------------------------------------------------------------- approval

def approval(folder: Path) -> dict | None:
    try:
        data = json.loads((folder / APPROVAL_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("name"), str) else None


def approval_state(folder: Path) -> str:
    """missing (no brief), unsigned, changed (edited after approval), or signed."""
    brief = load(folder)
    if brief is None:
        return "missing"
    record = approval(folder)
    if record is None:
        return "unsigned"
    return "signed" if record.get("sha256") == digest(brief.text) else "changed"


def sign(folder: Path, name: str, covers: str, today: str | None = None) -> dict:
    name = " ".join(name.split())
    if not name or len(name) > 80:
        raise BriefError("brief.error.name")
    if covers not in COVERS:
        raise BriefError("brief.error.covers", covers=covers)
    brief = load(folder)
    if brief is None:
        raise BriefError("brief.error.missing", path=str(folder / BRIEF_MD))
    day = today or datetime.date.today().isoformat()
    label = "Phase 1 only" if covers == "phase1" else "Full plan"
    text = re.sub(r"^Approved by:.*$", f"Approved by: {name}  Date: {day}", brief.text, count=1, flags=re.M)
    text = re.sub(r"^Approval covers:.*$", f"Approval covers: {label}", text, count=1, flags=re.M)
    topology_mod.write_text(folder / BRIEF_MD, text)
    record = {"name": name, "date": day, "covers": covers, "sha256": digest(text)}
    topology_mod.write_text(folder / APPROVAL_JSON, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return record


# ---------------------------------------------------------------- gates for the build commands

@dataclass
class Gate:
    allowed: bool
    reasons: list[tuple[str, dict]]
    phase: Phase | None
    wrong_rules: list[str]


def _module_rules(folder: Path, files: set[str] | None) -> list[tuple[str, dict]]:
    result = rules_mod.load_result(folder)
    if not result:
        return []
    numbered = rules_mod.numbered(result)
    if files is None:
        return numbered
    out = []
    for rule_id, rule in numbered:
        citation = rules_mod.split_citation(rule.get("source"))
        if citation and any(citation[0] == f or citation[0].startswith(f.rstrip("/") + "/") for f in files):
            out.append((rule_id, rule))
    return out


def gate(folder: Path, command: str, module: str | None, ledger: dict[str, dict]) -> Gate:
    reasons: list[tuple[str, dict]] = []
    state = approval_state(folder)
    if state == "missing":
        reasons.append(("gate.no_brief", {}))
    elif state == "unsigned":
        reasons.append(("gate.unsigned", {}))
    elif state == "changed":
        reasons.append(("gate.changed", {}))
    brief = load(folder)
    phase = None
    if brief is not None and module:
        phase = next((p for p in brief.phases if module in p.modules), None)
        if phase is None:
            reasons.append(("gate.not_in_plan", {"module": module}))
        elif phase.command != command:
            reasons.append(("gate.wrong_command", {"module": module, "phase": phase.number, "command": phase.command}))
        record = approval(folder) or {}
        if phase is not None and record.get("covers") == "phase1" and phase.number != 1:
            reasons.append(("gate.phase1_only", {"phase": phase.number}))
    files = None
    if module:
        try:
            topo = topology_mod.check(topology_mod.load(folder))
            location = topo.leaves.get(module, {}).get("file")
            files = {location} if isinstance(location, str) else set()
        except topology_mod.TopologyError:
            files = set()
    scoped = _module_rules(folder, files)
    discuss = [rule_id for rule_id, rule in scoped
               if rule.get("priority") == "P0" and ledger.get(rule_id, {}).get("verdict") == "discuss"]
    if discuss:
        reasons.append(("gate.p0_discuss", {"rules": ", ".join(discuss)}))
    wrong = [rule_id for rule_id, _rule in scoped if ledger.get(rule_id, {}).get("verdict") == "wrong"]
    return Gate(not reasons, reasons, phase, wrong)
