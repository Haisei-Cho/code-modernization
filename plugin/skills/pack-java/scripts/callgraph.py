"""The call map of a Java program: edges between methods, and from methods to the tables their SQL names.

Input is one dict per class of the program, from the class file reader or the source reader (library classes are left
out, so a call into a library is not an edge). The source reader does not know parameter types: its descriptors are
the number of parameters (``#2``, ``#2+`` for varargs; ``""`` when unknown), and such a call matches the methods of
that name that take that many arguments. Node IDs follow the map's rules: ``File.java#method`` for a method of the class named after the file,
``File.java#Inner.method`` for a nested class, ``File.java#Class`` (its simple name) for a constructor and
``File.java#static`` for a static initializer. Overloads share one ID.

Overridable calls (the hard part):

- ``this.m()`` is resolved in the class of the object. A method a class inherits from a class of the program gets
  its own ID in the subclass (``Sub.java#m``), whose calls on ``this`` are resolved again for the subclass. Its edge to
  the code it inherits is ``inherit`` (``call`` when the subclass writes a method of that name too: the ID is shared). This is
  how a base class's ``execute()`` reaches each subclass's ``doExecute()`` without tying all subclasses together.
- ``x.m()`` on another object may run the declaration or any implementation below the static type of ``x``. All
  of them are linked when there are at most LIMIT; with more, only the declaration is, and the call is counted in
  ``ambiguous`` (a dispatch table, not one call path). When the static type is a class of the program that inherits
  ``m`` from a superclass of the program, the declaration is that class's own ID for it (``OrderDao.java#find``, which
  leads to ``AbstractDao.java#find``): the object is an ``OrderDao``, so its file (its constructor) is reached too.
- The code of lambdas, accessors and local and anonymous classes is part of the method that holds or creates it.

A class's static initializer and constructors run before its methods do, so the file links to them (``File.java`` ->
``File.java#static`` / ``File.java#Class``) when they call anything: every method of the file follows those edges.
"""

from __future__ import annotations

from classfile import ACC_ABSTRACT, ACC_INTERFACE, ACC_PRIVATE, ACC_STATIC, ACC_SYNTHETIC, ACC_VARARGS
import sqltables

LIMIT = 5
RUNTIME = {  # calls whose target is decided at run time: reflection and JNDI lookups
    ("java/lang/Class", "forName"), ("java/lang/Class", "newInstance"), ("java/lang/Class", "getMethod"),
    ("java/lang/Class", "getDeclaredMethod"), ("java/lang/reflect/Method", "invoke"),
    ("java/lang/reflect/Constructor", "newInstance"), ("javax/naming/Context", "lookup"),
    ("javax/naming/InitialContext", "lookup"),
}


def arity(desc: str, flags: int = 0) -> tuple[int, bool] | None:
    """(number of parameters, varargs) of a class file descriptor or a source reader's ``#n`` / ``#n+``; None if unknown."""
    if not desc:
        return None
    if desc[0] == "#":
        return int(desc[1:].rstrip("+")), desc.endswith("+")
    n, i = 0, 1
    while desc[i] != ")":
        while desc[i] == "[":
            i += 1
        i = desc.index(";", i) + 1 if desc[i] == "L" else i + 1
        n += 1
    return n, bool(flags & ACC_VARARGS)


class Program:
    def __init__(self, classes: dict[str, dict], entities: dict[str, str] | None = None):
        """``classes``: binary name -> class, each with ``file`` (its source, component-relative) added. ``entities``:
        an entity's names -> its table (``sqltables.entities``), for queries of entities."""
        self.classes = classes
        self.entities = entities or {}
        for c in classes.values():
            parts = c["name"].rsplit("/", 1)[-1].split("$")
            stem = c["file"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
            c["simple"] = parts[-1]
            c["prefix"] = "".join(p + "." for p in (parts[1:] if parts[0] == stem else parts))  # Outer$Inner -> "Inner."
            c["folded"] = c.get("enclosing") is not None or c.get("anonymous", False)
        self.children: dict[str, list[str]] = {}
        for c in classes.values():
            for parent in [c["super"], *c["interfaces"]]:
                if parent in classes:
                    self.children.setdefault(parent, []).append(c["name"])
        self._subs: dict[str, list[str]] = {}
        self._this: dict[tuple, bool] = {}
        self._expanded: dict[tuple, tuple] = {}
        self.ambiguous: dict[str, list[int]] = {}  # declaration -> [implementations, calls]
        self.runtime: dict[str, list[int]] = {}

    # --- names ---
    def symbol(self, c: dict, name: str) -> str:
        if name == "<clinit>":
            return f"{c['file']}#{c['prefix']}static"
        return f"{c['file']}#{c['prefix']}{c['simple'] if name == '<init>' else name}"

    # --- lookups ---
    @staticmethod
    def method(c: dict, name: str, desc: str) -> dict | None:
        m = c["methods"].get((name, desc))
        if m is not None or not (desc[:1] in ("", "#") or c.get("loose")):
            return m
        want = arity(desc)  # read from source on one side: by name and number of arguments
        for (n, d), x in c["methods"].items():
            if n == name:
                got = arity(d, x["flags"])
                if want is None or got is None or want[0] == got[0] or (got[1] and want[0] >= got[0] - 1):
                    return x
        return None

    def find(self, owner: str, name: str, desc: str, interfaces: bool = True) -> tuple[dict, dict] | None:
        """The class of the program that declares the method an object of ``owner`` has (superclasses, then interfaces)."""
        c = self.classes.get(owner)
        chain = []
        while c is not None:
            m = self.method(c, name, desc)
            if m is not None:
                return c, m
            chain.append(c)
            c = self.classes.get(c["super"])
        if interfaces:
            queue = [i for k in chain for i in k["interfaces"]]
            while queue:
                i = self.classes.get(queue.pop(0))
                if i is not None:
                    m = self.method(i, name, desc)
                    if m is not None:
                        return i, m
                    queue += i["interfaces"]
        return None

    def subtypes(self, owner: str) -> list[str]:
        if owner not in self._subs:
            seen, queue = {owner}, [owner]
            while queue:
                for child in self.children.get(queue.pop(), []):
                    if child not in seen:
                        seen.add(child)
                        queue.append(child)
            self._subs[owner] = sorted(seen)
        return self._subs[owner]

    # --- method bodies ---
    def expand(self, c: dict, m: dict) -> tuple[list, list, list]:
        """A method's calls, strings and static field uses, with the code it carries: lambdas and accessors (synthetic
        methods of the program) and the local and anonymous classes it creates."""
        key = (c["name"], m["name"], m["desc"])
        if key in self._expanded:
            return self._expanded[key]
        calls, strings, statics = [], [], []
        stack, seen = [(c, m)], {key}
        while stack:
            cc, mm = stack.pop()
            strings += mm["strings"]
            statics += mm["statics"]
            for call in mm["calls"]:
                kind, owner, name, desc, line = call
                target = self.classes.get(owner)
                if target is not None and target["folded"]:
                    if name == "<init>":  # a local or anonymous class: all its code belongs to the creating method
                        for tm in target["methods"].values():
                            if (owner, tm["name"], tm["desc"]) not in seen:
                                seen.add((owner, tm["name"], tm["desc"]))
                                stack.append((target, tm))
                    else:  # a method it inherits from a class of the program
                        found = self.find(owner, name, desc)
                        if found and not found[0]["folded"]:
                            calls.append(("static" if found[1]["flags"] & ACC_STATIC else "special", found[0]["name"], name, desc, line))
                    continue
                found = self.find(owner, name, desc) if target is not None and name != "<init>" else None
                if found and found[1]["flags"] & ACC_SYNTHETIC:
                    k = (found[0]["name"], name, desc)
                    if k not in seen:
                        seen.add(k)
                        stack.append(found)
                    continue
                calls.append(call)
        self._expanded[key] = (calls, strings, statics)
        return self._expanded[key]

    def is_this(self, d: dict, call: tuple) -> bool:
        """A call on ``this`` (approximately: on the static type of ``this``), so it is resolved in the object's class."""
        kind, owner, name, desc, _ = call
        if owner != d["name"] or name == "<init>" or kind not in ("virtual", "special"):
            return False
        found = self.find(owner, name, desc, interfaces=False)
        return found is not None and not found[1]["flags"] & ACC_STATIC and (kind == "virtual" or bool(found[1]["flags"] & ACC_PRIVATE))

    def uses_this(self, c: dict, m: dict) -> bool:
        key = (c["name"], m["name"], m["desc"])
        if key not in self._this:
            self._this[key] = any(self.is_this(c, call) for call in self.expand(c, m)[0])
        return self._this[key]

    def run(self, s: dict, name: str, desc: str) -> str | None:
        """The ID of the method an object of class ``s`` runs for ``name``."""
        found = self.find(s["name"], name, desc, interfaces=False) or self.find(s["name"], name, desc)
        if found is None:
            return None
        d, m = found
        if d is s or m["flags"] & (ACC_STATIC | ACC_ABSTRACT) or d["flags"] & ACC_INTERFACE or s["folded"] or not self.uses_this(d, m):
            return self.symbol(d, name)
        return self.symbol(s, name)  # inherited code that calls methods of this object: resolved for the subclass

    @staticmethod
    def inherited(c: dict, found: tuple[dict, dict]) -> bool:
        """Whether a ``c`` runs ``found``, a method of one of its superclasses, as code it inherits: then ``c`` has its
        own ID for it (``edges``), which leads to that code."""
        d, m = found
        return (d is not c and not (c["flags"] | d["flags"]) & ACC_INTERFACE and not c["folded"]
                and not m["flags"] & (ACC_STATIC | ACC_SYNTHETIC | ACC_ABSTRACT) and not m["name"].startswith("<"))

    def targets(self, s: dict, d: dict, call: tuple) -> list[str]:
        """What one call can run. ``d`` holds the code; ``s`` is the class of the object it runs for."""
        kind, owner, name, desc, line = call
        oc = self.classes.get(owner)
        if oc is None:
            if (owner, name) in RUNTIME:
                self.runtime.setdefault(d["file"], []).append(line)
            return []
        if name == "<init>":
            return [self.symbol(oc, name)]
        if self.is_this(d, call):
            found = self.run(s, name, desc)
            return [found] if found else []
        found = self.find(owner, name, desc)
        out = [self.symbol(found[0], name)] if found else []
        if kind in ("static", "special"):  # static, super.m() and private: no overriding
            return out
        inherited = found is not None and self.inherited(oc, found)
        if inherited:  # the object is an oc: oc's own ID for the code it inherits, which leads to that code
            out = [self.symbol(oc, name)]
        impls = sorted({r for t in self.subtypes(owner) for k in [self.classes[t]]
                        if not k["flags"] & (ACC_INTERFACE | ACC_ABSTRACT) and not k["folded"]
                        for r in [self.run(k, name, desc)] if r and not (inherited and r == self.symbol(found[0], name))})
        if len(impls) <= LIMIT:
            out += impls
        else:
            self.ambiguous.setdefault(out[0] if out else self.symbol(oc, name), [len(impls), 0])[1] += 1
        return out

    # --- the map ---
    def edges(self) -> set[tuple[str, str, str]]:
        out: set[tuple[str, str, str]] = set()
        statics: dict[str, set[str]] = {}  # static initializer ID -> classes whose static fields are used

        def body(sym: str, s: dict, d: dict, m: dict) -> None:
            calls, strings, uses = self.expand(d, m)
            for call in calls:
                for t in self.targets(s, d, call):
                    out.add((sym, t, "call"))
            for owner, _ in uses:
                if owner in self.classes and owner != d["name"]:
                    statics.setdefault(self.symbol(self.classes[owner], "<clinit>"), set()).add(sym)
            for table, kind, verb in sqltables.tables([t for t, _ in strings], self.entities):
                out.add((sym, f"db:{table}", f"{kind}:{verb}"))  # the verb rides in the kind until the edges are written

        for c in self.classes.values():
            if c["folded"]:
                continue
            for m in c["methods"].values():
                if m["flags"] & ACC_SYNTHETIC or m["flags"] & ACC_ABSTRACT:
                    continue
                body(self.symbol(c, m["name"]), c, c, m)
            if c["flags"] & ACC_INTERFACE:
                continue
            a = self.classes.get(c["super"])
            while a is not None:  # what c inherits from classes of the program, as run for a c
                for m in a["methods"].values():
                    if m["name"] in ("<init>", "<clinit>") or m["flags"] & (ACC_STATIC | ACC_SYNTHETIC | ACC_ABSTRACT):
                        continue
                    found = self.find(c["name"], m["name"], m["desc"], interfaces=False)
                    if found is None or found[0] is not a:  # overridden below a
                        continue
                    sym, code = self.symbol(c, m["name"]), self.symbol(a, m["name"])
                    own = any(n == m["name"] for n, _ in c["methods"])  # an overload c writes shares the ID
                    out.add((sym, code, "call" if own else "inherit"))
                    for call in self.expand(a, m)[0]:
                        if self.is_this(a, call):
                            found = self.run(c, call[2], call[3])
                            if found and found != code:  # an overload of the same code: already there
                                out.add((sym, found, "call"))
                a = self.classes.get(a["super"])
        has_edges = {f for f, _, _ in out}
        for c in self.classes.values():
            if c["folded"]:
                continue
            sym = self.symbol(c, "<clinit>")
            if sym in has_edges:  # a class's static initializer runs before any of its code
                out.add((c["file"], sym, "call"))
                out |= {(user, sym, "call") for user in statics.get(sym, ())}
            sym = self.symbol(c, "<init>")
            if sym in has_edges and not c["flags"] & ACC_INTERFACE:  # its methods run on an object its constructor made
                out.add((c["file"], sym, "call"))
        return {(f, t, k) for f, t, k in out if f != t}
