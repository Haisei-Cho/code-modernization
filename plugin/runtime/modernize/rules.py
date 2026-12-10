"""Business rules: shards to extract from, a deterministic citation check, merging runs, and the rendered catalog.

The model extracts rule cards and a second agent re-reads each citation; this module does what needs no judgment:
it cuts the code into shards of a size one extractor can read whole, refuses citations that point nowhere or only at
comments, merges a follow-up run without losing confirmed rules, and renders BUSINESS_RULES.md and DATA_OBJECTS.md
with a fixed structure (``### RULE-NNN: <name>`` and English field labels, which later commands parse) around prose
in the workspace language.
"""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from modernize import assess as assess_mod
from modernize import scan as scan_mod
from modernize import topology as topology_mod

RESULT_JSON = "rules_result.json"
MODULES_JSON = "extract-rules.modules.json"
BUSINESS_RULES_MD = "BUSINESS_RULES.md"
DATA_OBJECTS_MD = "DATA_OBJECTS.md"
CATEGORIES = ("Calculation", "Validation", "Lifecycle", "Policy")
PRIORITIES = ("P0", "P1", "P2")
CONFIDENCES = ("High", "Medium", "Low")
SHARD_LINES = 1500  # one extractor reads at most this much
SMALL_SHARD = 300  # shards smaller than this are merged with their neighbours in the same domain
TINY_ESTATE = 3000  # below this, whole-estate lens extraction is enough
NOT_RULE_LANGUAGES = {"CSS", "HTML", "Properties"}
# Build files and tests describe how the code is built and checked, not what the business requires.
BUILD_FILES = {"pom.xml", "build.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts",
               "package.json", "ivy.xml", "web.config", "app.config", "packages.config"}
TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testing"}


# ---------------------------------------------------------------- shards

@dataclass
class Shards:
    shards: list[dict]
    lines: int
    source: str  # topology | tree
    tiny: bool
    notes: list[tuple[str, dict]]


def _source_files(tree: Path) -> dict[str, int]:
    files = {}
    for path, language in scan_mod.source_files(tree):
        relative = path.relative_to(tree)
        if language in NOT_RULE_LANGUAGES or path.name in BUILD_FILES or TEST_DIRS & set(relative.parts[:-1]):
            continue
        data = scan_mod.read_head(path)
        if data is not None:
            files[path.relative_to(tree).as_posix()] = data.count(b"\n") + (0 if data.endswith(b"\n") or not data else 1)
    return files


def _owned(location: str, files: dict[str, int]) -> list[str]:
    location = location.rstrip("/")
    return sorted(f for f in files if f == location or f.startswith(location + "/"))


def _pack(name: str, domain: str, members: list[str], files: dict[str, int]) -> list[dict]:
    """Shards for one unit: long files cut into ranges, the rest kept together up to SHARD_LINES."""
    out, current, size = [], [], 0
    for path in members:
        length = files[path]
        if length > SHARD_LINES:
            for start in range(1, length + 1, SHARD_LINES):
                end = min(length, start + SHARD_LINES - 1)
                out.append({"name": f"{name}:{PurePosixPath(path).name}:{start}-{end}", "domain": domain,
                            "files": [path], "loc": end - start + 1, "lines": [start, end]})
            continue
        if current and size + length > SHARD_LINES:
            out.append({"name": name if not out else f"{name}#{len(out) + 1}", "domain": domain, "files": current,
                        "loc": size})
            current, size = [], 0
        current.append(path)
        size += length
    if current:
        out.append({"name": name if not out else f"{name}#{len(out) + 1}", "domain": domain, "files": current,
                    "loc": size})
    return out


def _merge_small(shards: list[dict]) -> list[dict]:
    merged: list[dict] = []
    for shard in shards:
        last = merged[-1] if merged else None
        if (last and "lines" not in shard and "lines" not in last and last["domain"] == shard["domain"]
                and (last["loc"] < SMALL_SHARD or shard["loc"] < SMALL_SHARD)
                and last["loc"] + shard["loc"] <= SHARD_LINES):
            last["name"] = f"{last['name']}+{shard['name']}"
            last["files"] += shard["files"]
            last["loc"] += shard["loc"]
        else:
            merged.append(dict(shard, files=list(shard["files"])))
    return merged


def make_shards(tree: Path, analysis: Path, pattern: str = "") -> Shards:
    files = _source_files(tree)
    notes: list[tuple[str, dict]] = []
    units: list[tuple[str, str, list[str]]] = []  # (name, domain, files)
    source = "tree"
    try:
        topo_data = topology_mod.load(analysis)
        topo = topology_mod.check(topo_data)
    except topology_mod.TopologyError:
        topo = None
    if topo is not None and topo.ok:
        source = "topology"
        claimed: set[str] = set()
        for leaf_id, leaf in topo.leaves.items():
            location = leaf.get("file")
            if not isinstance(location, str) or leaf.get("kind") == "datastore":
                continue
            owned = [f for f in _owned(location, files) if f not in claimed]
            claimed.update(owned)
            if owned:
                domain = topo.domains.get(leaf_id, {}).get("name") or "-"
                units.append((str(leaf.get("name") or leaf_id), str(domain), owned))
        unmapped = sorted(set(files) - claimed)
        if unmapped:
            notes.append(("rules.note.unmapped", {"count": len(unmapped), "examples": ", ".join(unmapped[:5])}))
            by_dir: dict[str, list[str]] = {}
            for path in unmapped:
                by_dir.setdefault(str(PurePosixPath(path).parent), []).append(path)
            units += [(directory, "-", paths) for directory, paths in sorted(by_dir.items())]
    else:
        by_dir = {}
        for path in sorted(files):
            by_dir.setdefault(str(PurePosixPath(path).parent), []).append(path)
        units = [(directory, directory.split("/", 1)[0], paths) for directory, paths in sorted(by_dir.items())]

    if pattern:
        units = [(name, domain, [f for f in paths if fnmatch.fnmatch(f, pattern) or fnmatch.fnmatch(name, pattern)
                                 or pattern in f]) for name, domain, paths in units]
        units = [u for u in units if u[2]]

    shards: list[dict] = []
    for name, domain, paths in sorted(units, key=lambda u: (u[1], u[0])):
        shards += _pack(name, domain, paths, files)
    shards = _merge_small(shards)
    cut = sorted({s["files"][0] for s in shards if "lines" in s})
    if cut:
        notes.append(("rules.note.cut", {"count": len(cut), "examples": ", ".join(cut[:5])}))
    total = sum(s["loc"] for s in shards)
    return Shards(shards, total, source, total < TINY_ESTATE, notes)


# ---------------------------------------------------------------- the deterministic citation check

CITATION = re.compile(r"^\s*`?([^\s`:,;()]+):(\d+)(?:\s*[-\u2013]\s*(\d+))?")
LINE_COMMENTS = {
    "//": {".java", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".kt", ".scala",
           ".groovy", ".go", ".rs", ".php", ".swift", ".m", ".gradle"},
    "#": {".py", ".sh", ".rb", ".pl", ".pm", ".properties", ".yml", ".yaml", ".ps1", ".r"},
    "--": {".sql"},
    "'": {".vb", ".asp", ".bas"},
}
BLOCKS = {
    (".java", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".kt", ".scala", ".groovy",
     ".go", ".rs", ".php", ".swift", ".m", ".css", ".sql", ".gradle"): ("/*", "*/"),
    (".xml", ".html", ".htm", ".jsp", ".jspf", ".tag", ".aspx", ".cshtml"): ("<!--", "-->"),
}


def split_citation(value: object) -> tuple[str, int, int] | None:
    match = CITATION.match(" ".join(str(value or "").split()))
    if not match:
        return None
    first = int(match.group(2))
    last = int(match.group(3) or first)
    return match.group(1).replace("\\", "/"), first, max(first, last)


def _code_lines(text: str, suffix: str) -> list[bool]:
    """For each line: does it hold code (not only blank space or comments)?"""
    line_marker = next((m for m, exts in LINE_COMMENTS.items() if suffix in exts), None)
    block = next((b for exts, b in BLOCKS.items() if suffix in exts), None)
    jsp = suffix in (".jsp", ".jspf", ".tag")
    result, in_block = [], False
    for raw in text.splitlines():
        line = raw
        if suffix in (".cbl", ".cob", ".cpy"):
            result.append(len(raw) > 6 and raw[6:7] not in ("*", "/") and bool(raw[7:72].strip()))
            continue
        code = ""
        while line:
            if in_block:
                end = line.find(block[1]) if block else -1
                if jsp and "--%>" in line and (end < 0 or line.find("--%>") < end):
                    end, close = line.find("--%>"), "--%>"
                else:
                    close = block[1] if block else ""
                if end < 0:
                    line = ""
                    break
                line = line[end + len(close):]
                in_block = False
                continue
            starts = []
            if block and block[0] in line:
                starts.append((line.find(block[0]), block[0]))
            if jsp and "<%--" in line:
                starts.append((line.find("<%--"), "<%--"))
            if line_marker and line_marker in line:
                index = line.find(line_marker)
                if line_marker != "//" or index == 0 or line[index - 1] != ":":  # keep URLs like http://
                    starts.append((index, "line"))
            if not starts:
                code += line
                break
            index, kind = min(starts)
            code += line[:index]
            if kind == "line":
                break
            line = line[index + len(kind):]
            in_block = True
        result.append(bool(code.strip().strip("*").strip()))
    return result


def check_citation(tree: Path, source: object, cache: dict[str, list[bool]] | None = None) -> str:
    """ok, or why the citation is refused: missing, outside, no-file, bad-range, comment-only."""
    parsed = split_citation(source)
    if parsed is None:
        return "missing"
    relative, first, last = parsed
    path = (tree / relative).resolve()
    if not path.is_relative_to(tree.resolve()):
        return "outside"
    if not path.is_file():
        return "no-file"
    key = str(path)
    if cache is None or key not in cache:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "no-file"
        lines = _code_lines(text, path.suffix.lower())
        if cache is not None:
            cache[key] = lines
    else:
        lines = cache[key]
    if first < 1 or last > len(lines) or last - first > 400:
        return "bad-range"
    return "ok" if any(lines[first - 1:last]) else "comment-only"


def _shape_problem(rule: object) -> str | None:
    if not isinstance(rule, dict):
        return "shape"
    for key in ("name", "source", "given", "when", "then"):
        if not isinstance(rule.get(key), str) or not rule[key].strip():
            return f"field:{key}"
    if rule.get("category") not in CATEGORIES:
        return "field:category"
    if rule.get("priority") not in PRIORITIES:
        return "field:priority"
    if rule.get("confidence") not in CONFIDENCES:
        return "field:confidence"
    return None


def check_candidates(tree: Path, candidates: list) -> tuple[list[dict], list[dict]]:
    """Split candidate rules into (passed, refused); each refused rule carries ``refused`` with the reason."""
    cache: dict[str, list[bool]] = {}
    passed, refused = [], []
    for rule in candidates:
        problem = _shape_problem(rule)
        if problem is None:
            status = check_citation(tree, rule["source"], cache)
            problem = None if status == "ok" else status
        if problem:
            refused.append({**(rule if isinstance(rule, dict) else {"value": rule}), "refused": problem})
        else:
            passed.append(rule)
    return passed, refused


# ---------------------------------------------------------------- merging runs

def _overlaps(a: tuple[str, int, int] | None, b: tuple[str, int, int] | None) -> bool:
    return bool(a and b and a[0] == b[0] and a[1] <= b[2] and b[1] <= a[2])


def merge(saved: dict, new: dict) -> dict:
    """Merge a follow-up run into the saved result. Shards the new run covered completely replace the saved rules of
    those shards (unless it found fewer); every other saved rule stays, and new rules at other lines are added."""
    saved_rules = list(saved.get("confirmedRules") or [])
    new_rules = list(new.get("confirmedRules") or [])
    complete = set(new.get("stats", {}).get("completeShards") or [])
    replaced: set[str] = set()
    for shard in complete:
        old = [r for r in saved_rules if r.get("shard") == shard]
        fresh = [r for r in new_rules if r.get("shard") == shard]
        if len(fresh) >= len(old):
            replaced.add(shard)
    kept = [r for r in saved_rules if r.get("shard") not in replaced]
    added = []
    for rule in new_rules:
        if rule.get("shard") in replaced:
            added.append(rule)
            continue
        citation = split_citation(rule.get("source"))
        if not any(_overlaps(citation, split_citation(k.get("source"))) for k in kept + added):
            added.append(rule)
    result = dict(saved)
    result["confirmedRules"] = kept + added
    for key in ("rejectedRules", "unverifiedRules", "injectionFlags"):
        result[key] = list(saved.get(key) or []) + list(new.get(key) or [])
    objects = {o.get("name"): o for o in saved.get("dataObjects") or [] if isinstance(o, dict)}
    for obj in new.get("dataObjects") or []:
        if isinstance(obj, dict):
            objects[obj.get("name")] = obj
    result["dataObjects"] = list(objects.values())
    stats = dict(saved.get("stats") or {})
    stats["runs"] = int(stats.get("runs") or 1) + 1
    stats["skippedShards"] = list(new.get("stats", {}).get("skippedShards") or [])
    result["stats"] = stats
    return result


def load_result(folder: Path) -> dict | None:
    try:
        data = json.loads((folder / RESULT_JSON).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------- rendering

def _one_line(value: object, limit: int = 300) -> str:
    text = " ".join(str(value if value is not None else "").split()).replace("|", "/").replace("`", "'")
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _block(value: object) -> str:
    lines = []
    for raw in str(value if value is not None else "").splitlines():
        line = raw.rstrip()
        if line.lstrip().startswith(("#", "```", "~~~")):
            line = "\\" + line.lstrip()
        lines.append(line)
    return "\n    ".join(lines).strip()


def _mask(text: str) -> tuple[str, bool]:
    """Mask credential values the extractor failed to mask (the gate keeps them out of a shared file)."""
    masked = False
    for _kind, pattern in assess_mod.SECRET_PATTERNS:
        def replace(match: re.Match[str]) -> str:
            nonlocal masked
            masked = True
            value = match.group(0)
            head = re.match(r"(?is)^(.*?[=:]\s*[\"']?|[a-z][a-z0-9+.-]*://[^\s:/@]+:)", value)
            return (head.group(1) if head else value[:4]) + "****" + ("@" if value.endswith("@") else "")
        text = pattern.sub(replace, text)
    return text, masked


def flagged(rule: dict) -> bool:
    """A rule a person must look at: a P0 rule with a suspected defect, an SME question or less than High confidence."""
    return rule.get("priority") == "P0" and bool(
        rule.get("suspectedDefect") or rule.get("smeQuestion") or rule.get("confidence") != "High")


def numbered(result: dict) -> list[tuple[str, dict]]:
    rules = sorted(result.get("confirmedRules") or [], key=lambda r: (
        CATEGORIES.index(r["category"]) if r.get("category") in CATEGORIES else 9,
        PRIORITIES.index(r["priority"]) if r.get("priority") in PRIORITIES else 1,
        str(r.get("source"))))
    return [(f"RULE-{i:03d}", rule) for i, rule in enumerate(rules, start=1)]


def render(system: str, result: dict, t, language: str) -> tuple[str, str, int]:
    """(BUSINESS_RULES.md, DATA_OBJECTS.md, number of values masked)."""
    rules = numbered(result)
    masked_count = 0

    def clean(value: object) -> str:
        nonlocal masked_count
        text, masked = _mask(str(value if value is not None else ""))
        masked_count += masked
        return text

    p0 = sum(1 for _, r in rules if r.get("priority") == "P0")
    stats = result.get("stats") or {}
    doc = [f"# Business Rules — {_one_line(system, 80)}", "",
           t(language, "rules.md.intro", rules=len(rules), p0=p0, rejected=len(result.get("rejectedRules") or []),
             depth=t(language, f"rules.depth.{stats.get('depth', 'standard')}")), "",
           "| ID | Name | Category | Priority | Source | Confidence |", "|---|---|---|---|---|---|"]
    for rid, r in rules:
        citation = split_citation(r.get("source"))
        source = f"{citation[0]}:{citation[1]}" + (f"-{citation[2]}" if citation[2] != citation[1] else "") if citation else ""
        doc.append(f"| {rid} | {_one_line(clean(r.get('name')), 80)} | {r.get('category')} | {r.get('priority')} | "
                   f"`{source}` | {r.get('confidence')} |")
    doc.append("")
    for category in CATEGORIES:
        group = [(rid, r) for rid, r in rules if r.get("category") == category]
        if not group:
            continue
        doc += [f"## {category}", ""]
        for rid, r in group:
            citation = split_citation(r.get("source"))
            source = f"{citation[0]}:{citation[1]}" + (f"-{citation[2]}" if citation[2] != citation[1] else "")
            card = [f"### {rid}: {_one_line(clean(r.get('name')), 120)}",
                    f"**Category:** {category}",
                    f"**Priority:** {r.get('priority')}",
                    f"**Source:** `{source}`"]
            if r.get("alsoCited"):
                card.append(f"**Also cited:** {_one_line(clean(r['alsoCited']), 300)}")
            card += [f"**Plain language:** {_one_line(clean(r.get('plainLanguage') or r.get('plainEnglish')), 400)}",
                     "**Specification:**",
                     f"  Given {_block(clean(r.get('given')))}",
                     f"  When  {_block(clean(r.get('when')))}",
                     f"  Then  {_block(clean(r.get('then')))}"]
            if r.get("and"):
                card.append(f"  And   {_block(clean(r['and']))}")
            if r.get("parameters"):
                card.append(f"**Parameters:** {_block(clean(r['parameters']))}")
            if r.get("edgeCases"):
                cases = r["edgeCases"] if isinstance(r["edgeCases"], list) else [r["edgeCases"]]
                card.append("**Edge cases handled:** " + "; ".join(_one_line(clean(c), 400) for c in cases))
            if r.get("suspectedDefect"):
                card.append(f"**Suspected defect:** {_block(clean(r['suspectedDefect']))}")
            question = r.get("smeQuestion")
            confidence = r.get("confidence")
            card.append(f"**Confidence:** {confidence}" +
                        (f" — {_one_line(clean(question), 400)}" if question and confidence != "High" else ""))
            doc += card + [""]

    sme = [(rid, r) for rid, r in rules if r.get("confidence") != "High"]
    doc += ["## Rules requiring SME confirmation", ""]
    doc += [f"- **{rid}** ({r.get('confidence')}): {_one_line(clean(r.get('smeQuestion') or t(language, 'rules.md.ask_sme')), 400)}"
            for rid, r in sme] or [t(language, "rules.md.no_sme")]
    doc.append("")
    flags = [f for f in result.get("injectionFlags") or [] if f]
    if flags:
        doc += ["## Instruction-shaped content found in source", "", t(language, "rules.md.injection"), ""]
        doc += [f"- {_one_line(clean(f), 300)}" for f in flags] + [""]
    gaps = [(key, items) for key, items in (("skipped", stats.get("skippedShards")),
                                            ("unverified", [_one_line(u.get("name"), 80) for u in result.get("unverifiedRules") or []
                                                            if isinstance(u, dict)]))
            if items]
    if gaps:
        doc += ["## Coverage gaps", ""]
        doc += [f"- **{t(language, f'rules.gap.{key}', count=len(items))}** " + ", ".join(_one_line(i, 200) for i in items[:30])
                for key, items in gaps] + [""]

    objects = [o for o in result.get("dataObjects") or [] if isinstance(o, dict)]
    dto = [f"# Data Objects — {_one_line(system, 80)}", ""]
    if not objects:
        dto.append(t(language, "rules.md.no_objects"))
    for obj in objects:
        dto += [f"## {_one_line(obj.get('name'), 100)}", f"Source: `{_one_line(obj.get('source'), 160)}`", "",
                "| Field | Type | Note |", "|---|---|---|"]
        for item in obj.get("fields") or []:
            if isinstance(item, dict):
                dto.append(f"| {_one_line(item.get('name'), 80)} | {_one_line(item.get('type'), 60)} | "
                           f"{_one_line(clean(item.get('note')), 160)} |")
        used = obj.get("usedBy") or obj.get("consumedBy") or []
        if used:
            dto += ["", "Used by: " + ", ".join(_one_line(u, 80) for u in used)]
        dto.append("")
    return "\n".join(doc).rstrip() + "\n", "\n".join(dto).rstrip() + "\n", masked_count


def write_json(path: Path, data: object) -> None:
    topology_mod.write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
