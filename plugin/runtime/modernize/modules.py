"""Built modules: which module comes next, what its tests say, and whether its notes carry the evidence.

The brief names the modules of each phase; each is built under ``modernized/<system>/<module>/``. Test results are read
from the reports runners leave (JUnit XML, Visual Studio TRX, or ``.modernize/test-report.json``), never from the
model's account of them.
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

from modernize import assess as assess_mod
from modernize import brief as brief_mod

NOTES_MD = "TRANSFORMATION_NOTES.md"
REPORT_GLOBS = ("target/surefire-reports/*.xml", "target/failsafe-reports/*.xml", "build/test-results/**/*.xml",
                "**/TestResults/*.trx", ".modernize/test-report.json", "test-results/**/*.xml")
SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def folder_name(module: str) -> str:
    """The directory name of a module under modernized/<system>/ (ids may hold characters paths cannot)."""
    name = SAFE.sub("_", module).strip("._") or "module"
    return name[:80]


def module_dir(root: Path, system: str, module: str) -> Path:
    return root / "modernized" / system / folder_name(module)


@dataclass
class Tests:
    total: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    reports: list[str] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return self.total - self.failures - self.errors - self.skipped

    @property
    def green(self) -> bool:
        return self.total > 0 and self.failures == 0 and self.errors == 0 and self.passed > 0


def _junit(path: Path, tests: Tests) -> None:
    root = ET.parse(path).getroot()  # noqa: S314 - local test reports written by the build
    suites = [root] if root.tag == "testsuite" else root.iter("testsuite")
    for suite in suites:
        cases = suite.findall("testcase")
        if cases:
            tests.total += len(cases)
            tests.failures += sum(1 for c in cases if c.find("failure") is not None)
            tests.errors += sum(1 for c in cases if c.find("error") is not None)
            tests.skipped += sum(1 for c in cases if c.find("skipped") is not None)
        else:
            tests.total += int(suite.get("tests", 0))
            tests.failures += int(suite.get("failures", 0))
            tests.errors += int(suite.get("errors", 0))
            tests.skipped += int(suite.get("skipped", 0))


def _trx(path: Path, tests: Tests) -> None:
    root = ET.parse(path).getroot()  # noqa: S314
    for counters in root.iter():
        if counters.tag.endswith("Counters"):
            tests.total += int(counters.get("total", 0))
            tests.failures += int(counters.get("failed", 0))
            tests.errors += int(counters.get("error", 0))
            tests.skipped += int(counters.get("notExecuted", 0))
            return


def read_tests(directory: Path) -> Tests:
    tests = Tests()
    seen: set[Path] = set()
    for pattern in REPORT_GLOBS:
        for path in sorted(directory.glob(pattern)):
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            try:
                if path.suffix == ".trx":
                    _trx(path, tests)
                elif path.suffix == ".json":
                    data = json.loads(path.read_text(encoding="utf-8"))
                    for key in ("total", "failures", "errors", "skipped"):
                        setattr(tests, key, getattr(tests, key) + int(data.get(key, 0)))
                else:
                    _junit(path, tests)
            except (ET.ParseError, ValueError, OSError, TypeError):
                continue
            tests.reports.append(path.relative_to(directory).as_posix())
    return tests


@dataclass
class ModuleStatus:
    module: str
    phase: int
    command: str
    folder: str
    state: str  # not-started | in-progress | built
    tests: dict


def _uplift_unit(root: Path, system: str, module: str) -> Path:
    """An uplift unit is the unit's own folder inside the working copy (the code is kept, not rewritten)."""
    from modernize import topology as topology_mod  # noqa: PLC0415

    copy = root / "modernized" / f"{system}-uplifted"
    try:
        topo = topology_mod.check(topology_mod.load(root / "analysis" / system))
        location = topo.leaves.get(module, {}).get("file")
    except topology_mod.TopologyError:
        location = None
    if not isinstance(location, str) or location in ("", "."):
        return copy
    unit = copy / location
    return unit.parent if Path(location).suffix else unit


def directory_for(root: Path, system: str, module: str) -> Path:
    """Where a module of the plan is built: its own folder (rewrite), or its unit in the working copy (uplift)."""
    plan = brief_mod.load(root / "analysis" / system)
    phase = next((p for p in plan.phases if module in p.modules), None) if plan else None
    if phase is not None and phase.command == "modernize-uplift":
        return _uplift_unit(root, system, module)
    if phase is not None and phase.command == "modernize-reimagine":
        return root / "modernized" / f"{system}-reimagined"
    return module_dir(root, system, module)


def _uplift_built(root: Path, system: str, module: str) -> bool:
    notes = root / "modernized" / f"{system}-uplifted" / "UPLIFT_NOTES.md"
    try:
        return re.search(rf"(?m)^\s*(?:#+|\|)?\s*`?{re.escape(module)}`?\b", notes.read_text(encoding="utf-8")) is not None
    except OSError:
        return False


def statuses(root: Path, system: str) -> list[ModuleStatus]:
    folder = root / "analysis" / system
    plan = brief_mod.load(folder)
    if plan is None:
        return []
    out = []
    for phase in plan.phases:
        for module in phase.modules:
            uplift = phase.command == "modernize-uplift"
            reimagine = phase.command == "modernize-reimagine"
            if reimagine:
                directory = root / "modernized" / f"{system}-reimagined"
                tests = Tests()
                state = ("built" if (directory / "AGENTS.md").is_file()
                         else "in-progress" if directory.is_dir() else "not-started")
                out.append(ModuleStatus(module, phase.number, phase.command, directory.relative_to(root).as_posix(),
                                        state, {**asdict(tests), "passed": 0, "green": False}))
                continue
            directory = _uplift_unit(root, system, module) if uplift else module_dir(root, system, module)
            tests = read_tests(directory) if directory.is_dir() else Tests()
            if uplift:
                state = ("built" if _uplift_built(root, system, module)
                         else "in-progress" if directory.is_dir() else "not-started")
            else:
                state = "built" if (directory / NOTES_MD).is_file() else "in-progress" if directory.is_dir() else "not-started"
            out.append(ModuleStatus(module, phase.number, phase.command, directory.relative_to(root).as_posix(), state,
                                    {**asdict(tests), "passed": tests.passed, "green": tests.green}))
    return out


def pick(root: Path, system: str, command: str) -> ModuleStatus | None:
    """The first module of the earliest phase of ``command`` that is not built yet."""
    return next((s for s in statuses(root, system) if s.command == command and s.state != "built"), None)


# ---------------------------------------------------------------- notes

NOTE_SECTIONS = ("Mapping", "Deviations", "Not migrated", "Evidence", "Follow-ups")
CANARY = re.compile(r"Canary:\s*(.+?)\s*(?:→|->)\s*(\d+)\s+tests?\s+failed", re.I)
CASES = re.compile(r"equivalence cases executed:\s*(\d+)", re.I)


def check_notes(directory: Path) -> list[tuple[str, dict]]:
    try:
        text = (directory / NOTES_MD).read_text(encoding="utf-8")
    except OSError:
        return [("notes.missing", {"path": str(directory / NOTES_MD)})]
    problems: list[tuple[str, dict]] = []
    headings = {m.group(1).strip() for m in re.finditer(r"^##\s+(.+?)\s*$", text, re.M)}
    missing = [s for s in NOTE_SECTIONS if not any(h == s or h.startswith(s + " ") or h.startswith(s + "（") for h in headings)]
    if missing:
        problems.append(("notes.sections", {"sections": ", ".join(missing)}))
    canary = CANARY.search(text)
    if canary is None:
        problems.append(("notes.canary", {}))
    elif int(canary.group(2)) == 0:
        problems.append(("notes.canary_zero", {}))
    cases = CASES.search(text)
    if cases is None:
        problems.append(("notes.cases", {}))
    elif int(cases.group(1)) == 0:
        problems.append(("notes.cases_zero", {}))
    for number, line in enumerate(text.splitlines(), start=1):
        if any(regex.search(line) for _kind, regex in assess_mod.SECRET_PATTERNS):
            problems.append(("notes.secret", {"line": number}))
    return problems
