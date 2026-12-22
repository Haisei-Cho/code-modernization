# /// script
# requires-python = ">=3.14"
# dependencies = ["tree-sitter>=0.25,<1", "tree-sitter-java>=0.23,<1"]
# ///
"""Java source reader (tree-sitter): for sources no class file covers, the class shape the class file reader gives.

Without a compiler the types are worked out here: names through the imports, the package and nested classes; the
receiver of a call through locals, parameters, fields, casts, ``new`` and the return types of the program's methods.
A call whose receiver type is unknown is not guessed: it is listed in ``unresolved`` when the program has a method of
that name. A name that is not the program's, in a file that imports a library package whole (``import java.util.*``),
is a class of that library: calls on it are the library's, not unknown, and so are calls on what a library method gives
back, except what a collection gives back: the type argument it is declared with (``List<Order>`` ``get``,
``Iterator<Order>`` ``next``, ``Map<String, Order>`` ``get``), or unknown when the declaration is not at hand. Parameter types are not resolved: a method's descriptor is its number of parameters (``#2``, ``#2+`` for
varargs) and a call's is its number of arguments, so overloads are told apart by count only.

As in a class file, string concatenations are one text (``?`` for the parts that are not constants), string constants
are inlined where they are used, instance field initializers belong to the constructor and static ones to the static
initializer, and lambdas, anonymous and local classes belong to the method they are written in.

Run as a script (``uv run --script sourcemap.py``) it reads ``{"files": {path: text}, "index": {...}}`` on stdin and
writes ``{"classes": [...], "unresolved": [...]}``, so the pack can use it where tree-sitter is not installed.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from classfile import ACC_ABSTRACT, ACC_ENUM, ACC_INTERFACE, ACC_PRIVATE, ACC_STATIC, ACC_SYNTHETIC, ACC_VARARGS  # noqa: E402

try:
    import tree_sitter_java
    from tree_sitter import Language, Parser
except ImportError:  # the pack runs this file through uv instead
    Parser = None

TYPES = ("class_declaration", "interface_declaration", "enum_declaration", "record_declaration")
COMMENTS = ("line_comment", "block_comment")
PRIMITIVES = {"int", "long", "short", "byte", "char", "boolean", "float", "double", "void", "var"}
JAVA_LANG = {"Object", "String", "Class", "Integer", "Long", "Short", "Byte", "Character", "Boolean", "Float", "Double",
             "Number", "Math", "System", "Thread", "Runnable", "StringBuilder", "StringBuffer", "Exception", "Error",
             "RuntimeException", "Throwable", "Iterable", "Comparable", "Enum", "Void", "Record", "CharSequence",
             "IllegalArgumentException", "IllegalStateException", "NullPointerException", "ClassLoader", "Process",
             "Runtime", "ThreadLocal", "AutoCloseable", "Cloneable"}
LIBRARY = "?"  # the package of a library class known only by its simple name
ELEMENTS = {"get", "next", "previous", "elementAt", "firstElement", "lastElement", "nextElement", "remove", "poll", "peek",
            "pop", "getFirst", "getLast", "getValue", "getKey", "orElse"}  # what a collection gives back: a type argument
VALUE_PARENTS = {"argument_list", "assignment_expression", "variable_declarator", "return_statement",
                 "parenthesized_expression", "ternary_expression", "element_value_pair", "array_initializer"}


def available() -> bool:
    return Parser is not None


def text(node) -> str:
    return node.text.decode("utf-8", "replace") if node is not None else ""


def line(node) -> int:
    return node.start_point[0] + 1


def modifiers(node) -> set[str]:
    return set(text(next((c for c in node.children if c.type == "modifiers"), None)).split())


def literal(node) -> str:
    """The value of a string literal (text blocks included); escapes are kept, which SQL detection does not mind."""
    raw = text(node)
    if raw.startswith('"""'):
        return " ".join(raw[3:-3].split())
    return raw[1:-1].replace('\\"', '"')


def plus_terms(node) -> list:
    """The operands of ``a + b + c`` (iteratively: a long SQL built with + is a deep tree)."""
    out, stack = [], [node]
    while stack:
        n = stack.pop()
        while n.type == "parenthesized_expression" and len(n.named_children) == 1:
            n = n.named_children[0]
        if n.type == "binary_expression" and text(n.child_by_field_name("operator")) == "+":
            stack += [n.child_by_field_name("right"), n.child_by_field_name("left")]
        else:
            out.append(n)
    return out


def is_plus(node) -> bool:
    return node is not None and node.type == "binary_expression" and text(node.child_by_field_name("operator")) == "+"


def params(node) -> str:
    """The source descriptor of a method or constructor declaration: ``#n``, ``#n+`` for varargs."""
    plist = node.child_by_field_name("parameters")
    kinds = [c.type for c in (plist.named_children if plist is not None else [])]
    count = sum(k in ("formal_parameter", "spread_parameter") for k in kinds)
    return f"#{count}" + ("+" if "spread_parameter" in kinds else "")


def args(node) -> str:
    """The source descriptor of a call: ``#n``, its number of arguments."""
    alist = node.child_by_field_name("arguments")
    return f"#{sum(c.type not in COMMENTS for c in alist.named_children)}" if alist is not None else ""


def base_type(raw: str) -> tuple[str, int]:
    """``final java.util.List<Order>[] `` -> ("java.util.List", 1)."""
    raw = re.sub(r"@[\w.]+(?:\([^)]*\))?", " ", raw)
    while "<" in raw:
        reduced = re.sub(r"<[^<>]*>", "", raw)
        if reduced == raw:
            break
        raw = reduced
    dims = raw.count("[") + (1 if "..." in raw else 0)
    raw = re.sub(r"\[\s*\]|\.\.\.|\bfinal\b", " ", raw)
    return "".join(raw.split()), dims


def type_arguments(raw: str) -> list[str]:
    """``Map<String, List<Order>>`` -> ["String", "List<Order>"]: the type arguments of the outermost type."""
    start = raw.find("<")
    if start < 0:
        return []
    depth, parts, current = 0, [], ""
    for ch in raw[start + 1:]:
        if ch == "<":
            depth += 1
        elif ch == ">":
            if depth == 0:
                break
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(current)
            current = ""
            continue
        current += ch
    parts.append(current)
    return [re.sub(r"^\?\s*(?:extends\b|super\b)?", "", p.strip()).strip() for p in parts]


def from_descriptor(desc: str) -> str | None:
    return desc[1:-1] if desc.startswith("L") and desc.endswith(";") else None


class Unit:
    """One source file: its package and imports."""

    def __init__(self, rel: str, tree):
        self.rel = rel
        self.package = ""
        self.imports: dict[str, str] = {}        # simple name -> dotted name
        self.wildcards: list[str] = []           # dotted packages or classes
        self.static_single: dict[str, str] = {}  # member -> dotted class
        self.static_wild: list[str] = []         # dotted classes
        for node in tree.root_node.children:
            if node.type == "package_declaration":
                self.package = next((text(c) for c in node.named_children if c.type in ("scoped_identifier", "identifier")), "").replace(".", "/")
            elif node.type == "import_declaration":
                name = next((text(c) for c in node.named_children if c.type in ("scoped_identifier", "identifier")), "")
                static = any(c.type == "static" for c in node.children)
                wild = any(c.type == "asterisk" for c in node.children)
                if static and wild:
                    self.static_wild.append(name)
                elif static:
                    self.static_single[name.rsplit(".", 1)[-1]] = name.rsplit(".", 1)[0]
                elif wild:
                    self.wildcards.append(name)
                elif name:
                    self.imports[name.rsplit(".", 1)[-1]] = name


class Decl:
    """One class, interface, enum or record declared in a source file (top level or as a member)."""

    def __init__(self, unit: Unit, node, outer: "Decl | None"):
        self.unit, self.node, self.outer = unit, node, outer
        self.simple = text(node.child_by_field_name("name"))
        if outer is not None:
            self.binary = f"{outer.binary}${self.simple}"
        else:
            self.binary = f"{unit.package}/{self.simple}" if unit.package else self.simple
        tparams = node.child_by_field_name("type_parameters")
        self.type_params = {text(p.named_children[0]) for p in tparams.named_children if p.named_children} if tparams is not None else set()
        self.kind = node.type.split("_")[0]
        body = node.child_by_field_name("body")
        members = []
        for child in body.named_children if body is not None else []:
            members += child.named_children if child.type == "enum_body_declarations" else [child]
        self.members = members
        self.modifiers = modifiers(node)


class Reader:
    def __init__(self, files: dict[str, str], index: dict):
        self.parser = Parser(Language(tree_sitter_java.language()))
        self.types: dict[str, dict] = dict(index)  # binary name -> {"super", "interfaces", "interface", "methods", "fields"}
        self.decls: list[Decl] = []
        self.unresolved: list[str] = []
        for rel, source in sorted(files.items()):
            tree = self.parser.parse(source.encode("utf-8"))
            unit = Unit(rel, tree)
            for node in tree.root_node.named_children:
                if node.type in TYPES:
                    self._declare(unit, node, None)
        for d in self.decls:
            self.types[d.binary] = {"super": None, "interfaces": [], "interface": d.kind == "interface", "methods": {}, "fields": {}}
        self.dotted = {b.replace("/", ".").replace("$", "."): b for b in self.types}
        self.program_packages = {b.rpartition("/")[0] for b in self.types}
        self.program_prefixes = {p[:i] for p in self.program_packages for i in range(len(p) + 1) if i == len(p) or p[i] == "/"}
        for d in self.decls:
            self._supertypes(d)
        for d in self.decls:
            self._members(d)
        self.method_names = {n for info in self.types.values() for n in info["methods"]}

    def _declare(self, unit: Unit, node, outer: Decl | None) -> None:
        d = Decl(unit, node, outer)
        self.decls.append(d)
        for member in d.members:
            if member.type in TYPES:
                self._declare(unit, member, d)

    # --- names and types ---
    def resolve(self, raw: str, d: Decl) -> str | None:
        """The binary name of a type written in ``d``: a class of the program, an import, java.lang. None for
        primitives, type parameters and names it does not know."""
        name, _ = base_type(raw)
        if not name or name in PRIMITIVES:
            return None
        first, _, rest = name.partition(".")
        found = self._simple(first, d)
        if found:
            if not rest:
                return found
            nested = found + "".join("$" + p for p in rest.split("."))
            return nested if nested in self.types or found not in self.types else self.dotted.get(name, nested)
        if name in self.dotted:
            return self.dotted[name]
        return name.replace(".", "/") if "." in name and first[:1].islower() else None

    def _simple(self, name: str, d: Decl) -> str | None:
        scope: Decl | None = d
        while scope is not None:
            if name in scope.type_params:
                return None
            if scope.simple == name:
                return scope.binary
            if f"{scope.binary}${name}" in self.types:
                return f"{scope.binary}${name}"
            sup, seen = self.types.get(scope.binary, {}).get("super"), set()
            while sup in self.types and sup not in seen:  # a member class it inherits
                seen.add(sup)
                if f"{sup}${name}" in self.types:
                    return f"{sup}${name}"
                sup = self.types[sup]["super"]
            scope = scope.outer
        unit = d.unit
        if name in unit.imports:
            return self.dotted.get(unit.imports[name], unit.imports[name].replace(".", "/"))
        same = f"{unit.package}/{name}" if unit.package else name
        if same in self.types:
            return same
        for wild in unit.wildcards:
            if f"{wild}.{name}" in self.dotted:
                return self.dotted[f"{wild}.{name}"]
        if name in JAVA_LANG:
            return f"java/lang/{name}"
        if name[:1].isupper() and any(w.replace(".", "/") not in self.program_packages and w not in self.dotted for w in unit.wildcards):
            return f"{LIBRARY}/{name}"  # from a library package the file imports whole
        return None

    def _supertypes(self, d: Decl) -> None:
        info = self.types[d.binary]
        sup = d.node.child_by_field_name("superclass")
        info["super"] = self.resolve(text(sup.named_children[0]), d.outer or d) if sup is not None and sup.named_children else (
            None if d.kind == "interface" else "java/lang/Enum" if d.kind == "enum" else
            "java/lang/Record" if d.kind == "record" else "java/lang/Object")
        ifaces = d.node.child_by_field_name("interfaces") or next((c for c in d.node.named_children if c.type == "extends_interfaces"), None)
        if ifaces is not None:
            lst = next((c for c in ifaces.named_children if c.type == "type_list"), None)
            info["interfaces"] = [t for t in (self.resolve(text(c), d) for c in (lst.named_children if lst is not None else [])) if t]

    def _members(self, d: Decl) -> None:
        info = self.types[d.binary]
        for member in d.members:
            mods = modifiers(member)
            if member.type == "method_declaration":
                info["methods"].setdefault(text(member.child_by_field_name("name")), {
                    "returns": self.resolve(text(member.child_by_field_name("type")), d), "static": "static" in mods})
            elif member.type in ("field_declaration", "constant_declaration"):
                raw = text(member.child_by_field_name("type"))
                static = "static" in mods or d.kind == "interface"
                final = "final" in mods or d.kind == "interface"
                for decl in member.children_by_field_name("declarator"):
                    value = decl.child_by_field_name("value")
                    info["fields"][text(decl.child_by_field_name("name"))] = {
                        "type": self.resolve(raw, d), "array": base_type(raw)[1] > 0 or decl.child_by_field_name("dimensions") is not None,
                        "static": static, "constant": None, "value": (value, d) if static and final and value is not None else None}
            elif member.type == "enum_constant":
                info["fields"][text(member.child_by_field_name("name"))] = {"type": d.binary, "array": False, "static": True, "constant": None}

    def constant(self, node, d: Decl, depth: int = 0) -> str | None:
        """A compile-time string constant: a literal, or literals and constants joined with +."""
        if node is None or depth > 20:
            return None
        while node.type == "parenthesized_expression" and len(node.named_children) == 1:
            node = node.named_children[0]
        if node.type == "string_literal":
            return literal(node)
        if is_plus(node):
            parts = [self.constant(t, d, depth + 1) for t in plus_terms(node)]
            return "".join(parts) if all(p is not None for p in parts) else None
        if node.type == "method_invocation":  # Order.class.getSimpleName(): the entity a query names
            obj, name = node.child_by_field_name("object"), text(node.child_by_field_name("name"))
            if obj is not None and obj.type == "class_literal" and obj.named_children and name in ("getSimpleName", "getName"):
                raw = text(obj.named_children[0])
                binary = self.resolve(raw, d) or raw.replace(".", "/")
                return binary.rsplit("/", 1)[-1].split("$")[-1] if name == "getSimpleName" else binary.replace("/", ".")
            return None
        field = None
        if node.type == "identifier":
            field = self.field(d.binary, text(node), d) or self.imported_field(text(node), d)
        elif node.type == "field_access":
            owner = self.resolve(text(node.child_by_field_name("object")), d)
            field = self.field(owner, text(node.child_by_field_name("field")), None) if owner else None
        if field is None:
            return None
        if field.get("constant") is None and field.get("value"):  # a source constant, worked out on first use
            value, where = field.pop("value")
            field["constant"] = self.constant(value, where, depth + 1)
        return field.get("constant")

    def field(self, owner: str | None, name: str, d: Decl | None) -> dict | None:
        """A field of ``owner`` or its supertypes; for a bare name also of the classes ``d`` is nested in."""
        queue, seen = [owner], set()
        while queue:
            cur = queue.pop(0)
            if cur not in self.types or cur in seen:
                continue
            seen.add(cur)
            found = self.types[cur]["fields"].get(name)
            if found is not None:
                return found
            queue += [self.types[cur]["super"], *self.types[cur]["interfaces"]]
        if d is not None and d.outer is not None:
            return self.field(d.outer.binary, name, d.outer)
        return None

    def imported_field(self, name: str, d: Decl) -> dict | None:
        """A field named by a static import."""
        owners = ([d.unit.static_single[name]] if name in d.unit.static_single else []) + d.unit.static_wild
        for owner in owners:
            found = self.field(self.resolve(owner, d), name, None)
            if found is not None:
                return found
        return None

    def method(self, owner: str | None, name: str) -> tuple[str, dict] | None:
        """(declaring class, method info) for ``name`` on ``owner``: superclasses, then interfaces."""
        queue, seen = [owner], set()
        while queue:
            cur = queue.pop(0)
            if cur not in self.types or cur in seen:
                continue
            seen.add(cur)
            found = self.types[cur]["methods"].get(name)
            if found is not None:
                return cur, found
            queue += [self.types[cur]["super"], *self.types[cur]["interfaces"]]
        return None

    # --- bodies ---
    def classes(self) -> list[dict]:
        return [self._build(d) for d in self.decls]

    def _build(self, d: Decl) -> dict:
        info = self.types[d.binary]
        flags = (ACC_INTERFACE | ACC_ABSTRACT if d.kind == "interface" else 0) | (ACC_ABSTRACT if "abstract" in d.modifiers else 0) \
            | (ACC_ENUM if d.kind == "enum" else 0)
        methods: dict[tuple[str, str], dict] = {}
        explicit_ctor = False

        def entry(name: str, desc: str, node, flags: int = 0) -> dict:
            m = methods.get((name, desc))
            if m is None:
                m = methods[(name, desc)] = {"name": name, "desc": desc, "line": line(node), "last": node.end_point[0] + 1,
                                             "flags": flags, "calls": [], "strings": [], "statics": []}
            elif not flags & ACC_ABSTRACT:
                m["flags"] &= ~ACC_ABSTRACT
            return m

        for member in d.members:
            mods = modifiers(member)
            if member.type == "method_declaration":
                body = member.child_by_field_name("body")
                static = "static" in mods
                desc = params(member)
                m = entry(text(member.child_by_field_name("name")), desc, member,
                          (ACC_STATIC if static else 0) | (ACC_PRIVATE if "private" in mods else 0) | (ACC_VARARGS if desc.endswith("+") else 0)
                          | (ACC_ABSTRACT if body is None and not static else 0))
                if body is not None:
                    self._walk([member.child_by_field_name("parameters"), body], d, m)
            elif member.type in ("constructor_declaration", "compact_constructor_declaration"):
                explicit_ctor = True
                m = entry("<init>", params(member), member)
                body = member.child_by_field_name("body")
                if not any(c.type == "explicit_constructor_invocation" for c in (body.named_children if body is not None else [])):
                    self._super_call(d, m, member)
                self._walk([member.child_by_field_name("parameters"), body], d, m)
            elif member.type == "static_initializer":
                self._walk(member.named_children, d, entry("<clinit>", "#0", member, ACC_STATIC))
            elif member.type == "block":  # an instance initializer: part of every constructor
                self._walk([member], d, entry("<init>", "", member))
            elif member.type in ("field_declaration", "constant_declaration"):
                static = "static" in mods or d.kind == "interface"
                for decl in member.children_by_field_name("declarator"):
                    value = decl.child_by_field_name("value")
                    if value is None or (static and self.constant(value, d) is not None):
                        continue  # nothing runs, or a constant the compiler puts where it is used
                    self._walk([value], d, entry("<clinit>", "#0", member, ACC_STATIC) if static else entry("<init>", "", member))
            elif member.type == "enum_constant":
                m = entry("<clinit>", "#0", member, ACC_STATIC)
                m["calls"].append(("special", d.binary, "<init>", args(member), line(member)))
                self._walk([member], d, m)
        if d.kind in ("class", "enum") and not explicit_ctor:  # the implicit constructor calls super()
            self._super_call(d, entry("<init>", "#0", d.node), d.node)
        return {"name": d.binary, "super": info["super"], "interfaces": info["interfaces"], "flags": flags,
                "source": d.unit.rel.rsplit("/", 1)[-1], "anonymous": False, "enclosing": None,
                "outer": d.outer.binary if d.outer else None, "fields": {}, "loose": True, "file": d.unit.rel,
                "methods": methods}

    def _super_call(self, d: Decl, m: dict, node) -> None:
        sup = self.types[d.binary]["super"]
        if sup and d.kind == "class":
            m["calls"].append(("special", sup, "<init>", "#0", line(node)))

    def _walk(self, roots: list, d: Decl, m: dict) -> None:
        """Calls, strings and static field uses under ``roots``, in the order they are written.

        A scope is (class, names of the methods its own body writes, or None for a declared class): the method's
        class and the classes it is nested in; inside an anonymous or local class, in front of them, that class's
        supertype (None when it is not the program's) and the methods it writes."""
        local: dict[str, tuple] = {}  # name -> ("type", raw) | ("value", node) | ("unknown",)
        used: set[int] = set()        # nodes already read as part of a concatenation
        strings: list[tuple[int, str, int]] = []
        calls, statics = m["calls"], m["statics"]
        chain, scope = [], d
        while scope is not None:
            chain.append((scope.binary, None))
            scope = scope.outer
        outer_scopes = tuple(chain)

        def declare(name_node, raw: str | None = None, value=None) -> None:
            if name_node is not None:
                local[text(name_node)] = ("type", raw) if raw and raw.strip() != "var" else ("value", value) if value is not None else ("unknown",)

        def bare_field(name: str, scopes: tuple) -> dict | None:
            for owner, _ in scopes:
                found = self.field(owner, name, None)
                if found is not None:
                    return found
            return self.imported_field(name, d)

        def type_of(node, scopes: tuple, depth: int = 0) -> tuple[str | None, bool]:
            """(binary name of the expression's type, whether the expression names a type)."""
            t = node.type
            if depth > 30:
                return None, False
            if t == "identifier":
                name = text(node)
                if name in local:
                    kind = local[name]
                    if kind[0] == "type":
                        return (None if base_type(kind[1])[1] else self.resolve(kind[1], d)), False
                    return (type_of(kind[1], scopes, depth + 1)[0] if kind[0] == "value" else None), False
                found = bare_field(name, scopes)
                if found is not None:
                    return (None if found["array"] else found["type"]), False
                found = self.resolve(name, d)
                return (found, True) if found else (None, False)
            if t == "this":
                return scopes[0][0], False
            if t == "field_access":
                obj, fname = node.child_by_field_name("object"), node.child_by_field_name("field")
                if fname is not None and fname.type == "this":  # Outer.this
                    return self.resolve(text(obj), d), False
                owner, is_type = type_of(obj, scopes, depth + 1)
                if owner is None and not is_type:
                    found = self.resolve(text(node), d)  # a qualified type name: java.util.List, Outer.Inner
                    if found and found in self.types:
                        return found, True
                    qualified = "".join(text(node).split())
                    first = qualified.split(".")[0]
                    if (first[:1].islower() and first not in local and bare_field(first, scopes) is None
                            and qualified.replace(".", "/") not in self.program_prefixes):
                        return f"{LIBRARY}/{LIBRARY}", True  # a library's package or class by its full name: java.net.URLEncoder
                    return None, False  # or the start of one of the program's: the next name says which class
                found = self.field(owner, text(fname), None)
                if found is not None:
                    return (None if found["array"] else found["type"]), False
                nested = f"{owner}${text(fname)}"
                if is_type and nested in self.types:
                    return nested, True
                return (f"{LIBRARY}/{LIBRARY}", False) if owner not in self.types else (None, False)  # a library's field
            if t == "method_invocation":
                target = call_target(node, scopes, quiet=True, depth=depth + 1)
                name = text(node.child_by_field_name("name"))
                found = self.method(target[1], name) if target else None
                if found:
                    return found[1]["returns"], False
                if target and target[1] not in self.types and name not in ELEMENTS:  # a library's method: what it gives
                    return f"{LIBRARY}/{LIBRARY}", False                           # back is the library's too
                return element(node.child_by_field_name("object"), name), False
            if t in ("object_creation_expression", "cast_expression"):
                return self.resolve(text(node.child_by_field_name("type")), d), False
            if t == "parenthesized_expression" and node.named_children:
                return type_of(node.named_children[0], scopes, depth + 1)
            if t == "string_literal" or (is_plus(node) and any(x.type == "string_literal" for x in plus_terms(node))):
                return "java/lang/String", False
            if t == "ternary_expression":
                return type_of(node.child_by_field_name("consequence"), scopes, depth + 1)
            if t == "array_access":
                arr = node.child_by_field_name("array")
                if arr.type == "identifier" and local.get(text(arr), ("",))[0] == "type":
                    return self.resolve(local[text(arr)][1], d), False
                if arr.type == "identifier":
                    found = bare_field(text(arr), scopes)
                    return (found["type"] if found else None), False
            return None, False

        def element(obj, name: str) -> str | None:
            """What a library collection held in a local gives back: its type argument (the last one; a map's key first)."""
            if obj is None or obj.type != "identifier" or name not in ELEMENTS or local.get(text(obj), ("",))[0] != "type":
                return None
            args = type_arguments(local[text(obj)][1])
            arg = (args[0] if name == "getKey" else args[-1]) if args else ""
            return self.resolve(arg, d) if arg and not base_type(arg)[1] else None

        def on_scope(scope: tuple, name: str) -> tuple[str, str] | None | bool:
            """A bare call ``name()`` in one scope: (kind, owner), None to look further out, False for no edge."""
            owner, own = scope
            if own is not None and name in own:  # a method the anonymous or local class writes: part of this method
                return False
            found = self.method(owner, name)
            if not found:
                return None
            if found[1]["static"]:
                return "static", found[0]
            return ("special", found[0]) if own is not None else ("virtual", owner)

        def call_target(node, scopes: tuple, quiet: bool = False, depth: int = 0) -> tuple[str, str] | None:
            """(kind, owner) of a method invocation, as javac would write it; None for no edge."""
            name = text(node.child_by_field_name("name"))
            obj = node.child_by_field_name("object")
            if obj is not None and obj.type != "super" and any(c.type == "super" for c in node.children):  # Outer.super.m()
                sup = self.types.get(self.resolve(text(obj), d), {}).get("super")
                return ("special", sup) if sup else None
            if obj is None:
                for scope in scopes:
                    found = on_scope(scope, name)
                    if found is not None:
                        return found or None
                owner = d.unit.static_single.get(name)
                if owner:
                    return "static", self.resolve(owner, d) or owner.replace(".", "/")
                for owner in d.unit.static_wild:
                    binary = self.resolve(owner, d)
                    if binary and self.method(binary, name):
                        return "static", binary
                return None
            if obj.type == "this":
                return on_scope(scopes[0], name) or None
            if obj.type == "super":
                sup = self.types.get(scopes[0][0], {}).get("super")
                return ("special", sup) if sup else None
            owner, is_type = type_of(obj, scopes, depth)
            if owner is None:
                if not quiet and name in self.method_names:
                    self.unresolved.append(f"{d.unit.rel}:{line(node)} {text(obj)[:40]}.{name}")
                return None
            if is_type:
                return "static", owner
            return ("interface" if self.types.get(owner, {}).get("interface") else "virtual"), owner

        def concat(node) -> str:
            parts = []
            for term in plus_terms(node):
                value = self.constant(term, d)
                if value is not None:
                    used.add(term.id)
                parts.append(value if value is not None else "?")
            return "".join(parts)

        def class_scope(super_raw: str | None, body, scopes: tuple) -> tuple:
            own = {text(c.child_by_field_name("name")) for c in (body.named_children if body is not None else []) if c.type == "method_declaration"}
            sup = self.resolve(super_raw, d) if super_raw else None
            return ((sup if sup in self.types else None, own),) + scopes

        stack = [(r, outer_scopes) for r in reversed(roots) if r is not None]
        while stack:
            n, scopes = stack.pop()
            t = n.type
            children = n.children
            if t in ("formal_parameter", "catch_formal_parameter"):
                raw = n.child_by_field_name("type") or next((c for c in n.named_children if c.type == "catch_type"), None)
                if raw is not None and raw.type == "catch_type":
                    raw = raw.named_children[0] if raw.named_children else None
                declare(n.child_by_field_name("name"), text(raw) + ("[]" if n.child_by_field_name("dimensions") is not None else ""))
            elif t == "spread_parameter":
                declare(next((c.child_by_field_name("name") for c in n.named_children if c.type == "variable_declarator"), None), "Object[]")
            elif t in ("local_variable_declaration", "field_declaration"):
                raw = text(n.child_by_field_name("type"))
                for decl in n.children_by_field_name("declarator"):
                    declare(decl.child_by_field_name("name"), raw + ("[]" if decl.child_by_field_name("dimensions") is not None else ""),
                            decl.child_by_field_name("value"))
            elif t in ("enhanced_for_statement", "resource"):
                declare(n.child_by_field_name("name"), text(n.child_by_field_name("type")), n.child_by_field_name("value"))
            elif t == "instanceof_expression" and n.child_by_field_name("name") is not None:
                declare(n.child_by_field_name("name"), text(n.child_by_field_name("right")))
            elif t == "lambda_expression":
                ps = n.child_by_field_name("parameters")
                for p in ([ps] if ps is not None and ps.type == "identifier" else ps.named_children if ps is not None and ps.type == "inferred_parameters" else []):
                    declare(p)
            elif t == "method_invocation":
                target = call_target(n, scopes)
                if target:
                    calls.append((target[0], target[1], text(n.child_by_field_name("name")), args(n), line(n)))
            elif t == "object_creation_expression":
                owner = self.resolve(text(n.child_by_field_name("type")), d)
                if owner:
                    calls.append(("special", owner, "<init>", args(n), line(n)))
                body = next((c for c in n.named_children if c.type == "class_body"), None)
                if body is not None:  # an anonymous class: its code belongs to this method
                    stack.append((body, class_scope(text(n.child_by_field_name("type")), body, scopes)))
                    children = [c for c in children if c is not body]
            elif t in TYPES:  # a local class
                body = n.child_by_field_name("body")
                sup = n.child_by_field_name("superclass")
                if body is not None:
                    stack.append((body, class_scope(text(sup.named_children[0]) if sup is not None and sup.named_children else None, body, scopes)))
                children = []
            elif t == "explicit_constructor_invocation":
                which = n.child_by_field_name("constructor")
                owner = self.types.get(scopes[0][0], {}).get("super") if which is not None and which.type == "super" else scopes[0][0]
                if owner:
                    calls.append(("special", owner, "<init>", args(n), line(n)))
            elif t == "method_reference":
                head, name = (n.named_children[0] if n.named_children else None), text(n.children[-1])
                if head is not None and name == "new":
                    owner = self.resolve(text(head), d)
                    if owner:
                        calls.append(("special", owner, "<init>", "", line(n)))
                elif head is not None and head.type == "this":
                    target = on_scope(scopes[0], name)
                    if target:
                        calls.append((target[0], target[1], name, "", line(n)))
                elif head is not None:
                    owner, is_type = type_of(head, scopes)
                    if owner:
                        found = self.method(owner, name)
                        calls.append(("static" if is_type and (found is None or found[1]["static"]) else "virtual", owner, name, "", line(n)))
            elif is_plus(n) and not is_plus(n.parent):
                joined = concat(n)
                if joined.strip("?"):
                    strings.append((n.start_byte, joined, line(n)))
            elif t == "string_literal":
                if n.id not in used:
                    strings.append((n.start_byte, literal(n), line(n)))
                children = []
            elif t in ("identifier", "field_access") and n.id not in used and n.parent is not None and n.parent.type in VALUE_PARENTS \
                    and n.parent.child_by_field_name("name") != n and n.parent.child_by_field_name("left") != n:
                value = self.constant(n, d)
                if value is not None:
                    strings.append((n.start_byte, value, line(n)))
                    children = []
            if t == "field_access" and n.id not in used:
                owner, is_type = type_of(n.child_by_field_name("object"), scopes)
                if is_type and owner in self.types and owner != d.binary:
                    found = self.field(owner, text(n.child_by_field_name("field")), None)
                    if found and found["static"] and self.constant(n, d) is None:
                        statics.append((owner, line(n)))
            stack.extend((c, scopes) for c in reversed(children))
        m["strings"] += [(s, ln) for _, s, ln in sorted(strings)]


def index_of(classes: dict[str, dict]) -> dict:
    """What class files tell the source reader about types: supertypes, return types, fields and constants."""
    out = {}
    for name, c in classes.items():
        methods: dict[str, dict] = {}
        for m in c["methods"].values():
            if not m["flags"] & ACC_SYNTHETIC and not m["name"].startswith("<"):
                methods.setdefault(m["name"], {"returns": from_descriptor(m["desc"].rsplit(")", 1)[-1]), "static": bool(m["flags"] & ACC_STATIC)})
        fields = {n: {"type": from_descriptor(f["desc"].lstrip("[")), "array": f["desc"].startswith("["),
                      "static": bool(f["flags"] & ACC_STATIC), "constant": f.get("constant")} for n, f in c.get("fields", {}).items()}
        out[name] = {"super": c["super"], "interfaces": c["interfaces"], "interface": bool(c["flags"] & ACC_INTERFACE),
                     "methods": methods, "fields": fields}
    return out


def read(files: dict[str, str], index: dict) -> tuple[list[dict], list[str]]:
    """The classes declared in ``files`` (path -> source text), and the calls whose receiver type is unknown."""
    reader = Reader(files, index)
    return reader.classes(), reader.unresolved


def to_json(classes: list[dict]) -> list[dict]:
    return [{**c, "methods": list(c["methods"].values())} for c in classes]


def from_json(classes: list[dict]) -> list[dict]:
    out = []
    for c in classes:
        methods = {}
        for m in c["methods"]:
            m.update(calls=[tuple(x) for x in m["calls"]], strings=[tuple(x) for x in m["strings"]], statics=[tuple(x) for x in m["statics"]])
            methods[(m["name"], m["desc"])] = m
        out.append({**c, "methods": methods})
    return out


if __name__ == "__main__":
    request = json.load(sys.stdin)
    found, unresolved = read(request["files"], request["index"])
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump({"classes": to_json(found), "unresolved": unresolved}, sys.stdout, ensure_ascii=False)
