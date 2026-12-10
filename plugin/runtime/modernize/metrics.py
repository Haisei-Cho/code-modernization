"""Inventory and complexity measured the same way for every system: the numbers an assessment cites.

SLOC counts non-blank lines. Complexity counts decision points (branches, loops, handlers) per file with one keyword
set per language family, so systems can be ranked against each other. The relative scale index is
``2.94 × KSLOC^1.10`` (the COCOMO shape): **a size measure for ranking, never a timeline or a cost.**
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from modernize import scan as scan_mod

METRICS_JSON = "metrics.json"
TOP_FILES = 25

_C_FAMILY = re.compile(rb"\b(?:if|for|while|case|catch)\b|&&|\|\|")
DECISIONS: dict[str, re.Pattern[bytes]] = {
    **{lang: _C_FAMILY for lang in ("Java", "C#", "JavaScript", "TypeScript", "C", "C++", "Kotlin", "Scala", "Groovy",
                                     "Go", "Rust", "PHP", "Swift", "Objective-C")},
    "COBOL": re.compile(rb"(?i)\b(?:IF|EVALUATE|WHEN|PERFORM\s+UNTIL|PERFORM\s+VARYING)\b"),
    "Python": re.compile(rb"\b(?:if|elif|for|while|except|and|or)\b"),
    "Ruby": re.compile(rb"\b(?:if|elsif|unless|while|until|when|rescue)\b"),
    "Perl": re.compile(rb"\b(?:if|elsif|unless|while|until|for|foreach)\b"),
    "VB.NET": re.compile(rb"(?i)\b(?:If|ElseIf|For|While|Case|Catch)\b"),
    "Classic ASP": re.compile(rb"(?i)\b(?:If|ElseIf|For|While|Case)\b"),
    "JSP": re.compile(rb"<(?:c:if|c:when|c:forEach|logic:\w+)\b|\b(?:if|for|while)\s*\("),
    "PL/I": re.compile(rb"(?i)\b(?:IF|SELECT|WHEN|DO\s+WHILE)\b"),
    "RPG": re.compile(rb"(?i)\b(?:IF|ELSEIF|DOW|DOU|FOR|WHEN)\b"),
    "Shell": re.compile(rb"\b(?:if|elif|for|while|case)\b"),
}


@dataclass(frozen=True)
class FileMetric:
    path: str
    language: str
    sloc: int
    complexity: int


@dataclass(frozen=True)
class Metrics:
    files: int
    sloc: int
    ksloc: float
    index: float
    complexity: int
    complexity_per_ksloc: float
    languages: list[dict]
    top_files: list[dict]
    truncated: bool


def measure(root: Path) -> Metrics:
    per_file: list[FileMetric] = []
    by_language: dict[str, list[int]] = {}
    for path, language in scan_mod.source_files(root):
        data = scan_mod.read_head(path)
        if data is None:
            continue
        sloc = sum(1 for line in data.splitlines() if line.strip())
        pattern = DECISIONS.get(language)
        complexity = len(pattern.findall(data)) if pattern else 0
        per_file.append(FileMetric(path.relative_to(root).as_posix(), language, sloc, complexity))
        totals = by_language.setdefault(language, [0, 0, 0])
        totals[0] += 1
        totals[1] += sloc
        totals[2] += complexity

    sloc = sum(f.sloc for f in per_file)
    ksloc = sloc / 1000
    complexity = sum(f.complexity for f in per_file)
    languages = sorted(({"language": lang, "files": f, "sloc": s, "complexity": c}
                        for lang, (f, s, c) in by_language.items()), key=lambda x: (-x["sloc"], x["language"]))
    top = sorted((f for f in per_file if f.complexity), key=lambda f: (-f.complexity, f.path))[:TOP_FILES]
    return Metrics(
        files=len(per_file),
        sloc=sloc,
        ksloc=round(ksloc, 2),
        index=round(2.94 * ksloc ** 1.10, 1) if ksloc else 0.0,
        complexity=complexity,
        complexity_per_ksloc=round(complexity / ksloc, 1) if ksloc else 0.0,
        languages=languages,
        top_files=[asdict(f) for f in top],
        truncated=len(per_file) >= scan_mod.MAX_FILES,
    )


def save(folder: Path, metrics: Metrics) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / METRICS_JSON
    path.write_text(json.dumps(asdict(metrics), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def markdown(metrics: Metrics, language_label: str, files_label: str, sloc_label: str, complexity_label: str) -> str:
    """The inventory table and the most complex files, ready to paste into ASSESSMENT.md."""
    lines = [f"| {language_label} | {files_label} | {sloc_label} | {complexity_label} |", "|---|---:|---:|---:|"]
    lines += [f"| {l['language']} | {l['files']:,} | {l['sloc']:,} | {l['complexity']:,} |" for l in metrics.languages]
    lines += ["", f"| {files_label} | {sloc_label} | {complexity_label} |", "|---|---:|---:|"]
    lines += [f"| `{f['path']}` | {f['sloc']:,} | {f['complexity']:,} |" for f in metrics.top_files[:10]]
    return "\n".join(lines)
