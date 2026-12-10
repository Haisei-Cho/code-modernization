"""Reimagine: rebuild from extracted intent on a new architecture, with two human checkpoints.

The legacy system is the specification source, not the template. This module gates what the people approve and what
the scaffolders build from: the spec (AI_NATIVE_SPEC.md), the architecture (REIMAGINED_ARCHITECTURE.md, with its
services), the person's approval of the architecture (bound to its exact text), and the state of each service under
``modernized/<system>-reimagined/``. The handoff for the new system is its AGENTS.md (Copilot reads it).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from modernize import assess as assess_mod
from modernize import modules as modules_mod
from modernize import topology as topology_mod

SPEC_MD = "AI_NATIVE_SPEC.md"
ARCHITECTURE_MD = "REIMAGINED_ARCHITECTURE.md"
APPROVAL_JSON = "ARCHITECTURE_APPROVAL.json"
HANDOFF_MD = "AGENTS.md"
SPEC_SECTIONS = ("Capabilities", "Domain Model", "Interface Contracts", "Non-functional requirements", "Behavior Contract")
ARCH_SECTIONS = ("Container Diagram", "Services", "Technology", "Target versions", "Data migration", "Critique")
SERVICE = re.compile(r"^###\s+Service:\s*([a-z0-9][a-z0-9-]{0,40})\s*$", re.M)


class ReimagineError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


def target(root: Path, system: str) -> Path:
    return root / "modernized" / f"{system}-reimagined"


def _sections(text: str, wanted: tuple[str, ...]) -> list[str]:
    headings = {m.group(1).strip() for m in re.finditer(r"^##\s+(?:\d+\.\s*)?(.+?)\s*$", text, re.M)}
    return [s for s in wanted if not any(h == s or h.startswith(s + " ") or h.startswith(s + "（") for h in headings)]


def _secrets(name: str, text: str) -> list[tuple[str, dict]]:
    return [("reimagine.secret", {"file": name, "line": n}) for n, line in enumerate(text.splitlines(), start=1)
            if any(regex.search(line) for _k, regex in assess_mod.SECRET_PATTERNS)]


def check_spec(folder: Path) -> list[tuple[str, dict]]:
    try:
        text = (folder / SPEC_MD).read_text(encoding="utf-8")
    except OSError:
        return [("reimagine.spec.missing", {})]
    problems = []
    missing = _sections(text, SPEC_SECTIONS)
    if missing:
        problems.append(("reimagine.sections", {"file": SPEC_MD, "sections": ", ".join(missing)}))
    if "erDiagram" not in text:
        problems.append(("reimagine.spec.er", {}))
    return problems + _secrets(SPEC_MD, text)


def services(folder: Path) -> list[dict]:
    """The services of the architecture: ``### Service: <name>`` blocks with Responsibilities and Rules lines."""
    try:
        text = (folder / ARCHITECTURE_MD).read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    matches = list(SERVICE.finditer(text))
    for i, match in enumerate(matches):
        body = text[match.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        responsibilities = re.search(r"^Responsibilities:\s*(.+)$", body, re.M)
        rules = re.search(r"^Rules:\s*(.+)$", body, re.M)
        out.append({"name": match.group(1),
                    "responsibilities": responsibilities.group(1).strip() if responsibilities else "",
                    "rules": re.findall(r"RULE-\d{3,}", rules.group(1)) if rules else []})
    return out


def check_architecture(folder: Path) -> list[tuple[str, dict]]:
    try:
        text = (folder / ARCHITECTURE_MD).read_text(encoding="utf-8")
    except OSError:
        return [("reimagine.architecture.missing", {})]
    problems = []
    missing = _sections(text, ARCH_SECTIONS)
    if missing:
        problems.append(("reimagine.sections", {"file": ARCHITECTURE_MD, "sections": ", ".join(missing)}))
    found = services(folder)
    if not found:
        problems.append(("reimagine.architecture.no_services", {}))
    for service in found:
        if not service["responsibilities"]:
            problems.append(("reimagine.architecture.responsibilities", {"service": service["name"]}))
    names = [s["name"] for s in found]
    if len(names) != len(set(names)):
        problems.append(("reimagine.architecture.duplicate", {}))
    assigned = {r for s in found for r in s["rules"]}
    p0 = _p0_rules(folder)
    homeless = sorted(set(p0) - assigned)
    if homeless:
        problems.append(("reimagine.architecture.homeless", {"rules": ", ".join(homeless)}))
    if re.search(r"(?i)person[- ]?(?:months?|days?)|人月|人日", text):
        problems.append(("reimagine.estimate", {}))
    return problems + _secrets(ARCHITECTURE_MD, text)


def _p0_rules(folder: Path) -> list[str]:
    from modernize import rules as rules_mod  # noqa: PLC0415

    result = rules_mod.load_result(folder)
    if not result:
        return []
    return [rule_id for rule_id, rule in rules_mod.numbered(result) if rule.get("priority") == "P0"]


# ---------------------------------------------------------------- checkpoint 2: the architecture approval

def _digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def approval_state(folder: Path) -> str:
    try:
        text = (folder / ARCHITECTURE_MD).read_text(encoding="utf-8")
    except OSError:
        return "missing"
    try:
        record = json.loads((folder / APPROVAL_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unsigned"
    return "signed" if record.get("sha256") == _digest(text) else "changed"


def approve(folder: Path, name: str) -> dict:
    name = " ".join(name.split())
    if not name or len(name) > 80:
        raise ReimagineError("brief.error.name")
    problems = check_architecture(folder)
    if problems:
        raise ReimagineError("reimagine.approve.not_ready")
    text = (folder / ARCHITECTURE_MD).read_text(encoding="utf-8")
    record = {"name": name, "date": datetime.date.today().isoformat(), "sha256": _digest(text)}
    topology_mod.write_text(folder / APPROVAL_JSON, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return record


# ---------------------------------------------------------------- services as built

@dataclass
class ServiceStatus:
    name: str
    folder: str
    state: str  # not-started | scaffolded
    tests: dict
    pending: list[str]


def service_statuses(root: Path, system: str) -> list[ServiceStatus]:
    folder = root / "analysis" / system
    base = target(root, system)
    out = []
    for service in services(folder):
        directory = base / service["name"]
        tests = modules_mod.read_tests(directory) if directory.is_dir() else modules_mod.Tests()
        pending = []
        for path in sorted(directory.rglob("*")) if directory.is_dir() else []:
            if path.is_file() and path.suffix in (".java", ".kt", ".ts", ".js", ".py", ".cs", ".go"):
                text = path.read_text(encoding="utf-8", errors="replace")
                pending += re.findall(r"(?i)(?:@Disabled|pending|skip|xfail|todo)\W{1,10}[^\n]{0,40}?(RULE-\d{3,})", text)
        out.append(ServiceStatus(service["name"], directory.relative_to(root).as_posix(),
                                 "scaffolded" if directory.is_dir() else "not-started",
                                 {**asdict(tests), "passed": tests.passed, "green": tests.green}, sorted(set(pending))))
    return out


def handed_off(root: Path, system: str) -> bool:
    return (target(root, system) / HANDOFF_MD).is_file()
