"""Deterministic judge of "does the new system give the same output as the legacy one".

The verdict comes from comparing bytes, never from a model's opinion. ``cases.json``:

    {"cases": [{"id": "C01", "input": "F01", "title": "...", "legacy": "legacy/C01.out", "new": "new/C01.out",
                "mask": [{"regex": "\\d{4}-\\d{2}-\\d{2}T[\\d:]+", "why": "run timestamp"}, {"bytes": "10-20", "why": "..."}],
                "tolerance": {"rel": 1e-9, "abs": 0, "why": "..."},
                "compare": "html",
                "approvedDifference": "why a person accepted a difference"}],
     "approvedInputs": {"F23": "why a person accepted every difference of this input"},
     "tolerance": {...}, "compare": "html"}

``compare`` is ``bytes`` (the default) or ``html``: after masking, both pages are parsed and compared as documents.
Elements, attribute values and text still have to match; what a browser ignores does not count (whitespace outside
``<pre>``/``<textarea>``, attribute order and quoting, ``<br/>`` versus ``<br>``, tag case, how an entity is written,
comments, the doctype).

Paths are relative to the cases file's folder and may not leave it. Every masked span is replaced by one fixed marker
on both sides, so a mask never hides where a difference is. A tolerance lets only numbers written with a decimal point
or an exponent differ, within it; every other byte must match; a tolerance above 1 % relative or 1e-6 absolute is
refused. A case is ``same``, ``differs`` (``approved`` when a person recorded why) or ``missing`` (never a pass).
"""

from __future__ import annotations

import datetime
import decimal
import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

MARK = b"\x00<MASK>\x00"
MAX_BYTES = 256 * 1024 * 1024
MAX_REL, MAX_ABS = 0.01, 1e-6
NUMBER = re.compile(rb"(?<![\w.])[-+]?(?:\d+\.\d*|\.\d+|\d+(?:\.\d+)?[eE][-+]?\d+)(?![\w.])")


class CasesError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


@dataclass
class Outcome:
    id: str
    status: str  # same | differs | missing
    approved: str = ""
    first_difference: int | None = None
    detail: str = ""
    max_relative: float | None = None
    input: str = ""
    empty: bool = False


def _inside(base: Path, relative: str) -> Path | None:
    path = (base / relative).resolve()
    return path if path.is_relative_to(base.resolve()) else None


def _apply_masks(data: bytes, masks: list) -> bytes:
    spans: list[tuple[int, int]] = []
    for mask in masks or []:
        if not isinstance(mask, dict):
            continue
        if isinstance(mask.get("bytes"), str) and re.fullmatch(r"\d+-\d+", mask["bytes"]):
            start, end = (int(x) for x in mask["bytes"].split("-"))
            spans.append((start, end + 1))
        if isinstance(mask.get("regex"), str):
            text = data.decode("latin-1")
            spans += [(m.start(), m.end()) for m in re.finditer(mask["regex"], text) if m.end() > m.start()]
    if not spans:
        return data
    out, cursor = bytearray(), 0
    for start, end in sorted(spans):
        if start < cursor:
            start = cursor
        if start >= end:
            continue
        out += data[cursor:start] + MARK
        cursor = end
    return bytes(out + data[cursor:])


def _tolerance(raw: object) -> tuple[decimal.Decimal, decimal.Decimal, str] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("why"), str) or not raw["why"].strip():
        raise CasesError("equivalence.error.tolerance_why")
    rel, absolute = float(raw.get("rel", 0) or 0), float(raw.get("abs", 0) or 0)
    if rel < 0 or absolute < 0 or rel > MAX_REL or absolute > MAX_ABS:
        raise CasesError("equivalence.error.tolerance_size")
    return decimal.Decimal(str(rel)), decimal.Decimal(str(absolute)), raw["why"]


def _within(a: bytes, b: bytes, tolerance) -> tuple[bool, float]:
    """Equal except numbers with a decimal point or exponent, which may differ within the tolerance."""
    rel, absolute, _why = tolerance
    split_a, split_b = NUMBER.split(a), NUMBER.split(b)
    nums_a, nums_b = NUMBER.findall(a), NUMBER.findall(b)
    if split_a != split_b or len(nums_a) != len(nums_b):
        return False, 0.0
    worst = 0.0
    for x, y in zip(nums_a, nums_b):
        if x == y:
            continue
        try:
            dx, dy = decimal.Decimal(x.decode()), decimal.Decimal(y.decode())
        except decimal.InvalidOperation:
            return False, worst
        diff = abs(dx - dy)
        scale = max(abs(dx), abs(dy))
        if diff > absolute and (scale == 0 or diff / scale > rel):
            return False, worst
        if scale:
            worst = max(worst, float(diff / scale))
    return True, worst


MODES = ("bytes", "html")
KEEP_SPACE = {"pre", "textarea", "script", "style"}


class _Canonical(HTMLParser):
    """One line per node: what a browser builds, not how the source was formatted."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.keep = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        shown = " ".join(f'{name}="{value if value is not None else ""}"' for name, value in sorted(attrs))
        self.lines.append(f"<{tag}{' ' + shown if shown else ''}>")
        if tag in KEEP_SPACE:
            self.keep += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag in KEEP_SPACE:
            self.keep -= 1

    def handle_endtag(self, tag: str) -> None:
        self.lines.append(f"</{tag}>")
        if tag in KEEP_SPACE and self.keep:
            self.keep -= 1

    def handle_data(self, data: str) -> None:
        text = data if self.keep else " ".join(data.split())
        if text:
            self.lines.append("text:" + text.replace("\n", "\\n"))


def _html(data: bytes) -> list[str]:
    parser = _Canonical()
    parser.feed(data.decode("utf-8", errors="replace"))
    parser.close()
    return parser.lines


def _mode(raw: object, default: str) -> str:
    if raw is None:
        return default
    if raw not in MODES:
        raise CasesError("equivalence.error.compare", mode=str(raw), modes=", ".join(MODES))
    return str(raw)


def compare(cases_file: Path) -> dict:
    try:
        spec = json.loads(cases_file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise CasesError("equivalence.error.read", path=str(cases_file)) from error
    cases = spec.get("cases") if isinstance(spec, dict) else None
    if not isinstance(cases, list):
        raise CasesError("equivalence.error.shape")
    base = cases_file.parent
    approved_inputs = spec.get("approvedInputs") if isinstance(spec.get("approvedInputs"), dict) else {}
    default_tolerance = _tolerance(spec.get("tolerance"))
    default_mode = _mode(spec.get("compare"), "bytes")
    outcomes: list[Outcome] = []
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str):
            raise CasesError("equivalence.error.shape")
        outcome = Outcome(case["id"], "missing", input=str(case.get("input") or ""))
        sides = []
        for side in ("legacy", "new"):
            path = _inside(base, str(case.get(side) or "")) if case.get(side) else None
            if path is None or not path.is_file():
                outcome.detail = f"{side}: missing or outside the cases folder"
                break
            data = path.read_bytes()[:MAX_BYTES]
            sides.append(data)
        if len(sides) == 2:
            outcome.empty = not sides[0] and not sides[1]
            left, right = (_apply_masks(s, case.get("mask") or []) for s in sides)
            tolerance = _tolerance(case["tolerance"]) if "tolerance" in case else default_tolerance
            if _mode(case.get("compare"), default_mode) == "html":
                nodes_left, nodes_right = _html(left), _html(right)
                index = next((i for i, (x, y) in enumerate(zip(nodes_left, nodes_right)) if x != y),
                             None if len(nodes_left) == len(nodes_right) else min(len(nodes_left), len(nodes_right)))
                if index is not None:
                    show = lambda nodes: nodes[index][:120] if index < len(nodes) else "(end)"  # noqa: E731
                    outcome.detail = f"html: node {index + 1}: {show(nodes_left)} | {show(nodes_right)}"
                left, right = ("\n".join(n).encode("utf-8") for n in (nodes_left, nodes_right))
            if left == right:
                outcome.status = "same"
            elif tolerance is not None and (verdict := _within(left, right, tolerance))[0]:
                outcome.status, outcome.max_relative = "same", verdict[1]
                outcome.detail = f"within tolerance ({tolerance[2]})"
            else:
                outcome.status = "differs"
                outcome.first_difference = next((i for i, (x, y) in enumerate(zip(left, right)) if x != y),
                                                min(len(left), len(right)))
                why = case.get("approvedDifference") or approved_inputs.get(outcome.input)
                if isinstance(why, str) and why.strip():
                    outcome.approved = why.strip()
        outcomes.append(outcome)
    executed = sum(1 for o in outcomes if o.status != "missing")
    return {
        "date": datetime.date.today().isoformat(),
        "executed": executed,
        "same": sum(1 for o in outcomes if o.status == "same"),
        "differs": sum(1 for o in outcomes if o.status == "differs" and not o.approved),
        "approved": sum(1 for o in outcomes if o.status == "differs" and o.approved),
        "missing": sum(1 for o in outcomes if o.status == "missing"),
        "inputs": sorted({o.input for o in outcomes if o.input and o.status != "missing"}),
        "allEmpty": executed > 0 and all(o.empty for o in outcomes if o.status != "missing"),
        "cases": [o.__dict__ for o in outcomes],
    }


def passed(result: dict) -> bool:
    return result["executed"] > 0 and result["differs"] == 0 and result["missing"] == 0 and not result["allEmpty"]
