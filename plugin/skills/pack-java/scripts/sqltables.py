"""The tables SQL in a method's string constants reads and writes. Standard library only.

Legacy code builds SQL from pieces (``StringBuilder.append``, constants split over lines), so a statement is a string
that starts with an SQL verb plus the pieces right after it that continue it. Table names are lower-cased and lose
their schema, because the same table is written both ways in one program. A stored procedure call counts as a write.
"""

from __future__ import annotations

import re

START = re.compile(r"^\s*(?:select|insert|update|delete|merge|with|truncate|\{\s*(?:\?\s*=\s*)?call|call|exec(?:ute)?)\b", re.I)
GOES_ON = re.compile(r"^(?:\s|,|\(|\)|=|\?|(?:from|where|and|or|not|join|inner|left|right|outer|full|cross|natural|on|set|values|"
                     r"order|group|having|union|into|limit|offset|fetch|for|select|as|in|exists|between|like|is|null|case|when|then|else|end|"
                     r"using|returning|connect|start|minus|intersect|except|top|distinct|with)\b)", re.I)
OPEN = re.compile(r"(?:[,(=+*/<>|-]|\b(?:from|join|where|and|or|set|on|select|by|into|values|in|not|as|update|table|using))\s*$", re.I)
NAME = r"(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z_#$][\w#$]*)(?:\s*\.\s*(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z_#$][\w#$]*))*"
WRITE = re.compile(rf"\b(?:insert\s+into|update|delete\s+from|delete|merge\s+into|truncate\s+table|truncate)\s+(?!set\b|from\b)({NAME})", re.I)
CALL = re.compile(rf"(?:^|\{{)\s*(?:\?\s*=\s*)?(?:call|exec(?:ute)?)\s+({NAME})", re.I)
READ = re.compile(rf"\b(?:from|join)\s+({NAME}(?:\s+(?:as\s+)?(?!where\b|on\b|join\b|inner\b|left\b|right\b|full\b|cross\b|natural\b|group\b|order\b|union\b|having\b)[A-Za-z_]\w*)?(?:\s*,\s*{NAME}(?:\s+(?:as\s+)?(?!where\b|on\b|join\b)[A-Za-z_]\w*)?)*)", re.I)
CTE = re.compile(r"(?:\bwith|,)\s*([A-Za-z_]\w*)\s+as\s*\(", re.I)
NOT_TABLES = {"dual", "table", "lateral", "unnest", "select", "values", "where", "set", "the", "a", "an"}


def statements(strings: list[str]) -> list[str]:
    out, current = [], None
    for text in strings:
        if START.match(text):
            if current is not None:
                out.append(current)
            current = text
        elif current is not None and text and (GOES_ON.match(text) or OPEN.search(current)):
            current += " " + text
        elif current is not None:
            out.append(current)
            current = None
    if current is not None:
        out.append(current)
    return out


def _clean(name: str) -> str:
    last = re.split(r"\s*\.\s*", name)[-1]
    return last.strip("\"`[]").lower()


def tables(strings: list[str]) -> list[tuple[str, str]]:
    """(table, "read" | "write") for each table the method's SQL names."""
    found: set[tuple[str, str]] = set()
    for sql in statements(strings):
        sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
        sql = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S)
        ctes = {n.lower() for n in CTE.findall(sql)}
        call = CALL.search(sql)
        if call:
            found.add((".".join(p.strip("\"`[]").lower() for p in re.split(r"\s*\.\s*", call.group(1))), "write"))
            continue
        written = set()
        for m in WRITE.finditer(sql):
            name = _clean(m.group(1))
            if name not in NOT_TABLES and name not in ctes:
                written.add(name)
                found.add((name, "write"))
        for m in READ.finditer(sql):
            if m.group(0).lower().startswith("from") and re.search(r"\bdelete\s+$", sql[:m.start()], re.I):
                continue  # DELETE FROM t: the write above
            for item in m.group(1).split(","):
                name = _clean(item.strip().split()[0]) if item.strip() else ""
                if name and name not in NOT_TABLES and name not in ctes and not name.startswith("?"):
                    found.add((name, "read"))
    return sorted(found)
