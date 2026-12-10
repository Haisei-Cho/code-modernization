"""Rule reviews: a person's verdict on the business rules that need judgment.

Two writers keep ``RULE_REVIEWS.json``: the ``/modernize-review`` skill and the dashboard's review deck. Both go through
``record``, which takes a lock, re-reads the file, applies only its own changes and replaces the file atomically, so
neither loses what the other wrote. The agent-written ``BUSINESS_RULES.md`` is never edited. The file is read without
trusting it: a verdict is one of three words, ids are plain tokens, titles and notes are cut to one short line.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import re
import tempfile
import time
from pathlib import Path

from modernize import rules as rules_mod
from modernize import fsutil

REVIEWS_JSON = "RULE_REVIEWS.json"
REVIEWS_MD = "RULE_REVIEWS.md"
VERDICTS = ("confirmed", "wrong", "discuss")
SCOPES = ("flagged", "p0", "all")
MAX_NOTE = 500
MAX_TITLE = 120
RULE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")
EXCERPT_CONTEXT = 3
EXCERPT_MAX = 80


class ReviewError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


def _plain(value: object, limit: int) -> str:
    text = " ".join(str(value).split())
    return text[:limit]


def load(folder: Path) -> dict[str, dict]:
    """The ledger on disk, sanitized: {rule id: {verdict, at, title?, note?}}."""
    try:
        raw = json.loads((folder / REVIEWS_JSON).read_text(encoding="utf-8-sig")[:4_000_000])
    except (OSError, ValueError):
        return {}
    reviews = raw.get("reviews") if isinstance(raw, dict) else None
    if not isinstance(reviews, dict):
        return {}
    ledger: dict[str, dict] = {}
    for rule_id, item in list(reviews.items())[:5000]:
        if not RULE_ID.match(rule_id) or not isinstance(item, dict) or item.get("verdict") not in VERDICTS:
            continue
        entry = {"verdict": item["verdict"]}
        at = item.get("at")
        entry["at"] = at[:40] if isinstance(at, str) and re.match(r"^\d{4}-\d{2}-\d{2}", at) else ""
        for key, limit in (("title", MAX_TITLE), ("note", MAX_NOTE)):
            if isinstance(item.get(key), str) and item[key].strip():
                entry[key] = _plain(item[key], limit)
        ledger[rule_id] = entry
    return ledger


@contextlib.contextmanager
def _lock(folder: Path, timeout: float = 30.0):
    path = folder / (REVIEWS_JSON + ".lock")
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            # A lock left by a crashed writer is broken after a minute.
            with contextlib.suppress(OSError):
                if time.time() - path.stat().st_mtime > 60:
                    path.unlink()
                    continue
            if time.monotonic() > deadline:
                raise ReviewError("review.error.busy") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        os.close(fd)
        with contextlib.suppress(OSError):
            path.unlink()


def _write(folder: Path, system: str, ledger: dict[str, dict], t, language: str) -> None:
    payload = {"system": system, "version": 1, "reviews": dict(sorted(ledger.items()))}
    for name, text in ((REVIEWS_JSON, json.dumps(payload, ensure_ascii=False, indent=2) + "\n"),
                       (REVIEWS_MD, render_markdown(system, ledger, t, language))):
        fd, temp = tempfile.mkstemp(prefix=".reviews-", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
            fsutil.replace(temp, folder / name)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise


def rules_by_id(folder: Path) -> dict[str, dict]:
    result = rules_mod.load_result(folder)
    if result is None:
        raise ReviewError("review.error.no_rules")
    return dict(rules_mod.numbered(result))


def record(folder: Path, system: str, edits: list[dict], t, language: str, now: str | None = None) -> dict[str, dict]:
    """Apply ``edits`` ({rule, verdict | None, note?}) on top of what is on disk; None takes a verdict back.
    A note the edit does not carry is kept from the earlier entry."""
    known = rules_by_id(folder)
    stamp = now or datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    for edit in edits:
        rule_id = edit.get("rule")
        if rule_id not in known:
            raise ReviewError("review.error.unknown_rule", rule=rule_id)
        if edit.get("verdict") is not None and edit.get("verdict") not in VERDICTS:
            raise ReviewError("review.error.verdict", verdict=edit.get("verdict"), verdicts=", ".join(VERDICTS))
    with _lock(folder):
        ledger = load(folder)
        for edit in edits:
            rule_id = edit["rule"]
            if edit.get("verdict") is None:
                ledger.pop(rule_id, None)
                continue
            entry = {"verdict": edit["verdict"], "at": stamp, "title": _plain(known[rule_id].get("name", ""), MAX_TITLE)}
            note = edit.get("note")
            if isinstance(note, str) and note.strip():
                entry["note"] = _plain(note, MAX_NOTE)
            elif ledger.get(rule_id, {}).get("note"):
                entry["note"] = ledger[rule_id]["note"]
            ledger[rule_id] = entry
        _write(folder, system, ledger, t, language)
    return ledger


def render_markdown(system: str, ledger: dict[str, dict], t, language: str) -> str:
    def number(rule_id: str) -> tuple[int, str]:
        match = re.search(r"(\d+)$", rule_id)
        return (int(match.group(1)) if match else 0, rule_id)

    counts = {v: sum(1 for e in ledger.values() if e["verdict"] == v) for v in VERDICTS}
    lines = [f"# Rule reviews — {system}", "", t(language, "review.md.intro", **counts), "",
             "| Rule | Verdict | When | Title | Note |", "|---|---|---|---|---|"]
    for rule_id in sorted(ledger, key=number):
        entry = ledger[rule_id]
        cells = [rule_id, entry["verdict"], entry.get("at", "")[:16].replace("T", " "), entry.get("title", ""),
                 entry.get("note", "")]
        lines.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    return "\n".join(lines) + "\n"


def select(folder: Path, scope: str = "flagged", include_decided: bool = False) -> list[dict]:
    """The rules to ask about, as review cards, in RULE number order."""
    if scope not in SCOPES:
        raise ReviewError("review.error.scope", scope=scope, scopes=", ".join(SCOPES))
    ledger = load(folder)
    cards = []
    for rule_id, rule in rules_by_id(folder).items():
        if scope == "flagged" and not rules_mod.flagged(rule):
            continue
        if scope == "p0" and rule.get("priority") != "P0":
            continue
        if rule_id in ledger and not include_decided:
            continue
        cards.append(card(rule_id, rule, ledger.get(rule_id)))
    return cards


def card(rule_id: str, rule: dict, review: dict | None) -> dict:
    keys = ("name", "category", "priority", "source", "plainLanguage", "given", "when", "then", "parameters",
            "suspectedDefect", "confidence", "smeQuestion")
    return {"id": rule_id, **{k: rule.get(k) for k in keys if rule.get(k)}, "review": review}


def pending_flagged(folder: Path) -> int:
    """Flagged rules no person has decided yet."""
    try:
        return len(select(folder, "flagged"))
    except ReviewError:
        return 0


def excerpt(folder: Path, tree: Path, rule_id: str) -> dict:
    """The cited lines of a rule, with a little context, read only from inside the legacy tree."""
    rule = rules_by_id(folder).get(rule_id)
    if rule is None:
        raise ReviewError("review.error.unknown_rule", rule=rule_id)
    citation = rules_mod.split_citation(rule.get("source"))
    if citation is None:
        raise ReviewError("review.error.no_source", rule=rule_id)
    relative, first, last = citation
    path = (tree / relative).resolve()
    if not path.is_relative_to(tree.resolve()) or not path.is_file():
        raise ReviewError("review.error.no_source", rule=rule_id)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, first - EXCERPT_CONTEXT)
    end = min(len(lines), last + EXCERPT_CONTEXT, start + EXCERPT_MAX - 1)
    return {"file": relative, "first": first, "last": last,
            "lines": [{"n": n, "text": lines[n - 1], "cited": first <= n <= last} for n in range(start, end + 1)]}
