"""A Java class file reader, standard library only: what a class declares and what each method calls.

Only the parts the call map needs are read: the constant pool, the class and its supertypes, the methods with their
calls, string constants, static field use and line numbers, lambdas and method references (invokedynamic), the text
of string concatenations, and where an inner class sits. Checked against ``javap -c -p`` on whole libraries.
"""

from __future__ import annotations

import struct

# operand bytes after each opcode; tableswitch, lookupswitch and wide are read separately
_OPERANDS = [0] * 256
for _op, _n in {0x10: 1, 0x11: 2, 0x12: 1, 0x13: 2, 0x14: 2, 0x84: 2, 0xa9: 1, 0xb9: 4, 0xba: 4, 0xbb: 2, 0xbc: 1,
                0xbd: 2, 0xc0: 2, 0xc1: 2, 0xc5: 3, 0xc6: 2, 0xc7: 2, 0xc8: 4, 0xc9: 4}.items():
    _OPERANDS[_op] = _n
for _op in [*range(0x15, 0x1a), *range(0x36, 0x3b)]:
    _OPERANDS[_op] = 1
for _op in [*range(0x99, 0xa9), *range(0xb2, 0xb9)]:
    _OPERANDS[_op] = 2
INVOKE = {0xb6: "virtual", 0xb7: "special", 0xb8: "static", 0xb9: "interface"}
BUILDERS = ("java/lang/StringBuilder", "java/lang/StringBuffer")  # a text put together piece by piece
HANDLE = {5: "virtual", 6: "static", 7: "special", 8: "special", 9: "interface"}  # method handle kinds -> invoke kinds

ACC_PRIVATE, ACC_STATIC, ACC_BRIDGE, ACC_VARARGS, ACC_INTERFACE, ACC_ABSTRACT, ACC_SYNTHETIC, ACC_ENUM = (
    0x0002, 0x0008, 0x0040, 0x0080, 0x0200, 0x0400, 0x1000, 0x4000)


class ClassFormatError(ValueError):
    pass


def read(data: bytes) -> dict:
    """The class as a dict. Raises ClassFormatError for a file that is not a class file this reader understands."""
    try:
        return _read(data)
    except (struct.error, IndexError, TypeError, KeyError, UnicodeDecodeError) as exc:
        raise ClassFormatError(str(exc)) from exc


def _read(data: bytes) -> dict:
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ClassFormatError("not a class file")
    count = struct.unpack_from(">H", data, 8)[0]
    cp: list = [None] * count
    pos, i = 10, 1
    while i < count:
        tag = data[pos]
        if tag == 1:
            n = struct.unpack_from(">H", data, pos + 1)[0]
            cp[i] = data[pos + 3:pos + 3 + n].decode("utf-8", "replace")  # modified UTF-8: only odd characters differ
            pos += 3 + n
        elif tag in (3, 4):
            pos += 5
        elif tag in (5, 6):
            pos += 9
            i += 1
        elif tag in (7, 8, 16, 19, 20):
            cp[i] = (tag, struct.unpack_from(">H", data, pos + 1)[0])
            pos += 3
        elif tag in (9, 10, 11, 12, 17, 18):
            cp[i] = (tag, *struct.unpack_from(">HH", data, pos + 1))
            pos += 5
        elif tag == 15:
            cp[i] = (tag, data[pos + 1], struct.unpack_from(">H", data, pos + 2)[0])
            pos += 4
        else:
            raise ClassFormatError(f"unknown constant pool tag {tag}")
        i += 1

    def cls(idx: int) -> str:
        return cp[cp[idx][1]]

    def member(idx: int) -> tuple[str, str, str]:  # Fieldref / Methodref / InterfaceMethodref -> (owner, name, descriptor)
        _, c, nat = cp[idx]
        return cls(c), cp[cp[nat][1]], cp[cp[nat][2]]

    def attrs(p: int) -> tuple[list, int]:
        n = struct.unpack_from(">H", data, p)[0]
        p += 2
        out = []
        for _ in range(n):
            name, length = struct.unpack_from(">HI", data, p)
            out.append((cp[name], p + 6, length))
            p += 6 + length
        return out, p

    flags, this, sup, nif = struct.unpack_from(">HHHH", data, pos)
    pos += 8
    interfaces = [cls(struct.unpack_from(">H", data, pos + 2 * k)[0]) for k in range(nif)]
    pos += 2 * nif
    nfields = struct.unpack_from(">H", data, pos)[0]
    pos += 2
    fields: dict[str, dict] = {}
    for _ in range(nfields):  # type, static, and the value of a string constant
        fflags, fname, fdesc = struct.unpack_from(">HHH", data, pos)
        fattrs, pos = attrs(pos + 6)
        value = None
        for aname, at, _ in fattrs:
            if aname == "ConstantValue":
                const = cp[struct.unpack_from(">H", data, at)[0]]
                value = cp[const[1]] if isinstance(const, tuple) and const[0] == 8 else None
        fields[cp[fname]] = {"desc": cp[fdesc], "flags": fflags, "constant": value}
    count_methods = struct.unpack_from(">H", data, pos)[0]
    pos += 2
    raw_methods = []
    for _ in range(count_methods):
        mflags, name, desc = struct.unpack_from(">HHH", data, pos)
        mattrs, pos = attrs(pos + 6)
        raw_methods.append((mflags, cp[name], cp[desc], mattrs))
    class_attrs = attrs(pos)[0]

    info: dict = {"name": cls(this), "super": cls(sup) if sup else None, "interfaces": interfaces, "flags": flags,
                  "source": None, "anonymous": False, "enclosing": None, "outer": None, "fields": fields, "methods": {}}
    bootstrap: list[tuple[int, list[int]]] = []
    for aname, at, _ in class_attrs:
        if aname == "SourceFile":
            info["source"] = cp[struct.unpack_from(">H", data, at)[0]]
        elif aname == "EnclosingMethod":  # a local or anonymous class: the method it is written in
            c, nat = struct.unpack_from(">HH", data, at)
            info["enclosing"] = (cls(c), cp[cp[nat][1]] if nat else None, cp[cp[nat][2]] if nat else None)
        elif aname == "InnerClasses":
            for k in range(struct.unpack_from(">H", data, at)[0]):
                inner, outer, iname, _ = struct.unpack_from(">HHHH", data, at + 2 + 8 * k)
                if inner and cls(inner) == info["name"]:
                    info["anonymous"] = iname == 0
                    info["outer"] = cls(outer) if outer else None
        elif aname == "BootstrapMethods":
            p = at + 2
            for _ in range(struct.unpack_from(">H", data, at)[0]):
                ref, nargs = struct.unpack_from(">HH", data, p)
                bootstrap.append((ref, list(struct.unpack_from(f">{nargs}H", data, p + 4))))
                p += 4 + 2 * nargs

    def dynamic(idx: int) -> tuple[list, list]:
        """invokedynamic: a lambda or method reference is a call of its target; a string concatenation gives its text."""
        _, bsm, nat = cp[idx]
        handle, args = bootstrap[bsm]
        owner, factory, _ = member(cp[handle][2])
        if owner == "java/lang/invoke/LambdaMetafactory" and len(args) > 1 and cp[args[1]][0] == 15:
            _, kind, ref = cp[args[1]]
            target = member(ref)
            return [(HANDLE.get(kind, "virtual"), *target)], []
        if owner == "java/lang/invoke/StringConcatFactory" and factory == "makeConcatWithConstants" and args and cp[args[0]][0] == 8:
            return [], [cp[cp[args[0]][1]].replace("\x01", "?")]
        return [], []

    for mflags, name, desc, mattrs in raw_methods:
        calls: list[tuple] = []   # (kind, owner, name, descriptor, line)
        strings: list[tuple] = []  # (text, line)
        statics: list[tuple] = []  # (owner class, line) for getstatic / putstatic
        first = last = 0
        if any(aname == "Synthetic" for aname, _, _ in mattrs):  # compilers before Java 5 mark it with an attribute
            mflags |= ACC_SYNTHETIC
        for aname, at, _ in mattrs:
            if aname != "Code":
                continue
            length = struct.unpack_from(">I", data, at + 4)[0]
            code = data[at + 8:at + 8 + length]
            ep = at + 8 + length
            lines: list[tuple[int, int]] = []
            for sname, sat, _ in attrs(ep + 2 + 8 * struct.unpack_from(">H", data, ep)[0])[0]:
                if sname == "LineNumberTable":
                    lines += [struct.unpack_from(">HH", data, sat + 2 + 4 * j) for j in range(struct.unpack_from(">H", data, sat)[0])]
            lines.sort()
            first, last = min((ln for _, ln in lines), default=0), max((ln for _, ln in lines), default=0)

            def line_at(offset: int) -> int:
                best = 0
                for start, ln in lines:
                    if start > offset:
                        break
                    best = ln
                return best

            off = 0
            left = None  # what the instruction before left on the stack, as far as text goes: "text", or "class:<name>"
            while off < len(code):
                op = code[off]
                now = None
                if op in INVOKE:
                    target = member(struct.unpack_from(">H", code, off + 1)[0])
                    calls.append((INVOKE[op], *target, line_at(off)))
                    if target[0] == "java/lang/Class" and target[1] in ("getSimpleName", "getName") and left and left.startswith("class:"):
                        named = left[6:]  # Order.class.getSimpleName(): the entity a query names, known where it is written
                        strings.append((named.rsplit("/", 1)[-1].split("$")[-1] if target[1] == "getSimpleName" else named.replace("/", "."), line_at(off)))
                        now = "text"
                    elif target[0] in BUILDERS and target[1] == "append" and left != "text":
                        strings.append(("?", line_at(off)))  # a value known when it runs, between two pieces of a text
                elif op == 0xba:
                    found, texts = dynamic(struct.unpack_from(">H", code, off + 1)[0])
                    calls += [(*c, line_at(off)) for c in found]
                    strings += [(t, line_at(off)) for t in texts]
                elif op in (0x12, 0x13):
                    idx = code[off + 1] if op == 0x12 else struct.unpack_from(">H", code, off + 1)[0]
                    if isinstance(cp[idx], tuple) and cp[idx][0] == 8:
                        strings.append((cp[cp[idx][1]], line_at(off)))
                        now = "text"
                    elif isinstance(cp[idx], tuple) and cp[idx][0] == 7:
                        now = "class:" + cls(idx)
                elif op in (0xb2, 0xb3):
                    statics.append((member(struct.unpack_from(">H", code, off + 1)[0])[0], line_at(off)))
                left = now
                if op == 0xaa:  # tableswitch
                    p = off + 1 + (-(off + 1) % 4)
                    low, high = struct.unpack_from(">ii", code, p + 4)
                    off = p + 12 + 4 * (high - low + 1)
                elif op == 0xab:  # lookupswitch
                    p = off + 1 + (-(off + 1) % 4)
                    off = p + 8 + 8 * struct.unpack_from(">i", code, p + 4)[0]
                elif op == 0xc4:  # wide
                    off += 6 if code[off + 1] == 0x84 else 4
                else:
                    off += 1 + _OPERANDS[op]
        if name == "class$" and mflags & ACC_SYNTHETIC:  # Foo.class before Java 5: Class.forName, not reflection
            calls, strings = [], []
        info["methods"][(name, desc)] = {"name": name, "desc": desc, "flags": mflags, "line": first, "last": last,
                                         "calls": calls, "strings": strings, "statics": statics}
    return info
