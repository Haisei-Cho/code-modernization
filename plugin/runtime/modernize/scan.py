"""A quick look at a code tree: which languages, how many files and lines. Never follows links, never writes."""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = {".git", ".svn", ".hg", ".idea", ".vscode", "node_modules", "target", "build", "dist", "out", "bin", "obj",
             ".gradle", ".venv", "venv", "__pycache__", ".modernize"}
LANGUAGES = {
    ".java": "Java", ".jsp": "JSP", ".jspf": "JSP", ".tag": "JSP", ".xml": "XML", ".properties": "Properties",
    ".cbl": "COBOL", ".cob": "COBOL", ".cpy": "COBOL", ".jcl": "JCL", ".pli": "PL/I", ".rpg": "RPG", ".rpgle": "RPG",
    ".cs": "C#", ".vb": "VB.NET", ".aspx": "ASP.NET", ".asp": "Classic ASP", ".cshtml": "Razor",
    ".js": "JavaScript", ".mjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript",
    ".py": "Python", ".rb": "Ruby", ".php": "PHP", ".pl": "Perl", ".pm": "Perl", ".go": "Go", ".rs": "Rust",
    ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++", ".cc": "C++", ".kt": "Kotlin", ".scala": "Scala",
    ".groovy": "Groovy", ".gradle": "Gradle", ".sql": "SQL", ".html": "HTML", ".htm": "HTML", ".css": "CSS",
    ".sh": "Shell", ".bat": "Batch", ".cmd": "Batch", ".ps1": "PowerShell", ".swift": "Swift", ".m": "Objective-C",
}
MAX_FILES = 200_000
READ_CAP = 4 << 20


@dataclass(frozen=True)
class Scan:
    files: int
    lines: int
    languages: tuple[tuple[str, int, int], ...]  # (language, files, lines), most lines first
    truncated: bool


def source_files(root: Path) -> Iterator[tuple[Path, str]]:
    """Every source file under ``root`` with its language, in a stable order. Links and build output are skipped;
    stops after MAX_FILES (the caller can tell by counting)."""
    count = 0
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(current, d)))
        for name in sorted(names):
            path = os.path.join(current, name)
            language = LANGUAGES.get(os.path.splitext(name)[1].lower())
            if language is None or os.path.islink(path):
                continue
            if count >= MAX_FILES:
                return
            count += 1
            yield Path(path), language


def read_head(path: Path) -> bytes | None:
    try:
        with open(path, "rb") as stream:
            return stream.read(READ_CAP)
    except OSError:
        return None


def scan(root: Path) -> Scan:
    files = lines = 0
    by_files: Counter[str] = Counter()
    by_lines: Counter[str] = Counter()
    for path, language in source_files(root):
        data = read_head(path)
        if data is None:
            continue
        count = data.count(b"\n")
        files += 1
        lines += count
        by_files[language] += 1
        by_lines[language] += count
    ranked = tuple(sorted(((lang, by_files[lang], by_lines[lang]) for lang in by_files), key=lambda x: (-x[2], x[0])))
    return Scan(files, lines, ranked, files >= MAX_FILES)
