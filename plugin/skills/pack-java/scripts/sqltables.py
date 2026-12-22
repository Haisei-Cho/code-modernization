"""The tables SQL in a method's string constants reads and writes. Standard library only.

Legacy code builds SQL from pieces (``StringBuilder.append``, constants split over lines), so a statement is a string
that starts with an SQL verb plus the pieces right after it that continue it. Table names are lower-cased and lose
their schema, because the same table is written both ways in one program. A stored procedure call counts as a write.
Each table comes with the verb that touches it (``insert``, ``update``, ``delete``, ``merge``, ``truncate``, ``select``,
``call``): a person reads a feature's data as what it registers, changes, removes and looks up.

A text that only starts like SQL is not taken for it: an ``update`` needs its ``set``, a ``delete`` its ``from`` or
``where`` (a log message "update failed" names no table). A piece known only when the program runs is ``?`` (the
readers write it so): a name after it, or in its place, is an alias, not a table. A query of entities (JPQL, HQL) names
classes: a name written as an entity's class is that entity's table (``entities``), and a join along an alias
(``join o.items i``) is not a table either.
"""

from __future__ import annotations

import re

START = re.compile(r"^\s*(?:select|insert|update|delete|merge|with|truncate|\{\s*(?:\?\s*=\s*)?call|call|exec(?:ute)?)\b", re.I)
GOES_ON = re.compile(r"^(?:\s|,|\(|\)|=|\?|(?:from|where|and|or|not|join|inner|left|right|outer|full|cross|natural|on|set|values|"
                     r"order|group|having|union|into|limit|offset|fetch|for|select|as|in|exists|between|like|is|null|case|when|then|else|end|"
                     r"using|returning|connect|start|minus|intersect|except|top|distinct|with)\b)", re.I)
OPEN = re.compile(r"(?:[,(=+*/<>|-]|\b(?:from|join|where|and|or|set|on|select|by|into|values|in|not|as|update|table|using))\s*$", re.I)
NAME = r"(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z_#$][\w#$]*)(?:\s*\.\s*(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z_#$][\w#$]*))*"
WRITE = re.compile(rf"\b(insert\s+into|update|delete\s+from|delete|merge\s+into|truncate\s+table|truncate)\s+(?!set\b|from\b)({NAME})", re.I)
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


def shaped(sql: str) -> bool:
    """Written as SQL, not a sentence that starts with one of its words."""
    verb = sql.lstrip().lstrip("{").lstrip().split(None, 1)[0].lower() if sql.strip(" {") else ""
    if verb == "update":
        return bool(re.search(r"\bset\b", sql, re.I))
    if verb == "delete":
        return bool(re.search(r"\b(?:from|where)\b", sql, re.I))
    if verb == "insert":
        return bool(re.search(r"\binsert\s+into\b", sql, re.I))
    if verb == "select":
        return bool(re.search(r"\bfrom\b", sql, re.I))
    if verb in ("call", "exec", "execute"):  # a procedure is called with its arguments, or with nothing after it
        return bool(re.match(rf"\s*\{{?\s*(?:call|exec(?:ute)?)\s+{NAME}\s*(?:\(|\}}|;|$)", sql, re.I))
    return True


ALIAS = re.compile(rf"\b(?:from|join|update|into)\s+({NAME})\s+(?:as\s+)?([A-Za-z_]\w*)", re.I)
KEYWORDS = {"where", "on", "join", "inner", "left", "right", "full", "cross", "natural", "group", "order", "union", "having", "set",
            "values", "select", "limit", "for", "fetch", "using", "with", "as", "and", "or"}


def tables(strings: list[str], entities: dict[str, str] | None = None) -> list[tuple[str, str, str]]:
    """(table, "read" | "write", verb) for each table the method's SQL names. ``entities``: a class's simple name (and
    the name an ``@Entity`` gives it) -> its table, for queries of entities."""
    found: set[tuple[str, str, str]] = set()
    entities = entities or {}

    def table(raw: str, stands_for: dict[str, str], real: set[str]) -> str | None:
        parts = [x.strip("\"`[]") for x in re.split(r"\s*\.\s*", raw.strip())]
        if not parts[-1] or parts[-1].startswith("?") or (len(parts) > 1 and parts[0].lower() in stands_for):
            return None  # known when it runs, or a path along an alias (join o.items)
        if parts[-1] in entities:
            return entities[parts[-1]]
        name = parts[-1].lower()
        if len(parts) == 1 and name in stands_for and name not in real:  # UPDATE o SET ... FROM orders o: the table of the alias
            return table(stands_for[name], stands_for, real) if stands_for[name] else None
        return None if name in NOT_TABLES else name

    for sql in statements(strings):
        sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
        sql = re.sub(r"--[^\n]*|/\*.*?\*/", " ", sql, flags=re.S)
        if not shaped(sql):
            continue
        ctes = {n.lower() for n in CTE.findall(sql)}
        # alias -> its table ("" when that is known only when it runs: "from ? x", or is a WITH query)
        stands_for = {m.group(1).lower(): "" for m in re.finditer(r"\?\s+(?:as\s+)?([A-Za-z_]\w*)", sql) if m.group(1).lower() not in KEYWORDS}
        given = [(m.group(1), m.group(2).lower()) for m in ALIAS.finditer(sql) if m.group(2).lower() not in KEYWORDS]
        stands_for |= {alias: raw for raw, alias in given} | {c: "" for c in ctes}
        real = {_clean(raw) for raw, _ in given} - ctes  # a table may have its own name for an alias: FROM ORDERS orders
        call = CALL.search(sql)
        if call:
            found.add((".".join(p.strip("\"`[]").lower() for p in re.split(r"\s*\.\s*", call.group(1))), "write", "call"))
            continue
        for m in WRITE.finditer(sql):
            name = table(m.group(2), stands_for, real)
            if name:
                found.add((name, "write", m.group(1).split()[0].lower()))
        for m in READ.finditer(sql):
            if m.group(0).lower().startswith("from") and re.search(r"\bdelete\s+$", sql[:m.start()], re.I):
                continue  # DELETE FROM t: the write above
            for item in m.group(1).split(","):
                head = item.strip().split()[0] if item.strip() else ""
                name = table(head, stands_for, real) if head else None
                if name:
                    found.add((name, "read", "select"))
    return sorted(found)


# ---- the tables of entities: what a query of entities (JPQL, HQL) names ---------------------------------------------
ENTITY = re.compile(r"@(?:javax\.persistence\.|jakarta\.persistence\.)?Entity\b(\s*\([^)]*\))?")
TABLE_ANNOTATION = re.compile(r"@(?:javax\.persistence\.|jakarta\.persistence\.)?Table\s*\(([^)]*)\)")
NAME_ATTR = re.compile(r"""\bname\s*=\s*"([^"]+)\"""")
DECLARED = re.compile(r"\b(?:class|record)\s+([A-Za-z_$][\w$]*)")
MAPPED_CLASS = re.compile(r"<(?:class|subclass|joined-subclass|union-subclass)\b([^>]*)>", re.I)
ORM_ENTITY = re.compile(r"<entity\b([^>]*)>(.*?)</entity>", re.I | re.S)
ATTR = re.compile(r"""([\w-]+)\s*=\s*["']([^"']*)["']""")


def _table_name(raw: str) -> str:
    return re.split(r"\s*\.\s*", raw.strip())[-1].strip("\"`[]").lower()


def entities(java: dict[str, str], mappings: dict[str, str]) -> dict[str, str]:
    """An entity's names (its class's simple name, and the name ``@Entity`` or a mapping file gives it) -> its table:
    from ``@Entity`` / ``@Table`` in the sources, Hibernate ``*.hbm.xml`` and JPA ``orm.xml``. A table not given is
    the entity's name, as the default is."""
    out: dict[str, str] = {}
    for text in java.values():
        if "Entity" not in text:
            continue
        for m in ENTITY.finditer(text):
            declared = DECLARED.search(text, m.end())
            if not declared:
                continue
            # the annotations of this class, in any order: from the class before it (or the start of the file)
            start = max((d.end() for d in DECLARED.finditer(text, 0, m.start())), default=0)
            named = NAME_ATTR.search(m.group(1) or "")
            table = TABLE_ANNOTATION.search(text, start, declared.start())
            table_name = NAME_ATTR.search(table.group(1)) if table else None
            name = named.group(1) if named else declared.group(1)
            target = _table_name(table_name.group(1) if table_name else name)
            out.setdefault(declared.group(1), target)
            out.setdefault(name, target)
    for rel, text in mappings.items():
        if rel.lower().endswith(".hbm.xml"):
            for m in MAPPED_CLASS.finditer(text):
                attrs = dict(ATTR.findall(m.group(1)))
                cls = (attrs.get("name") or "").rsplit(".", 1)[-1].split("$")[-1]
                name = attrs.get("entity-name") or cls
                if cls or name:
                    target = _table_name(attrs.get("table") or name)
                    for key in {cls, name} - {""}:
                        out.setdefault(key, target)
        else:
            for m in ORM_ENTITY.finditer(text):
                attrs = dict(ATTR.findall(m.group(1)))
                cls = (attrs.get("class") or "").rsplit(".", 1)[-1].split("$")[-1]
                name = attrs.get("name") or cls
                table = re.search(r"<table\b([^>]*)>", m.group(2), re.I)
                given = dict(ATTR.findall(table.group(1))).get("name") if table else None
                if cls:
                    target = _table_name(given or name)
                    for key in {cls, name} - {""}:
                        out.setdefault(key, target)
    return out
