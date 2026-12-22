"""Java detector: the call map of the legacy Java code. ``python detect.py <component root>``.

Each source file is read, best first, from:

1. class files compiled from it with the JDK (``javac``), into the cache folder cm passes in ``CM_CACHE``. They
   match the source exactly. Files that do not compile (a missing library, old syntax) are left out one by one.
2. class files already in the component, or in the build artifacts the configuration names (``CM_ARTIFACTS``, a
   JSON list of folders and jar / war / ear files), used only when they agree with the source (its methods and
   calls are in the source, its line numbers fit), because a deployed build can be older.
3. its text, parsed with tree-sitter (``sourcemap.py``). Types are inferred, so a call whose receiver type is not
   known is not linked, and the count is in ``gaps``. tree-sitter is imported when the Python running cm has it;
   otherwise ``uv`` runs the reader with the dependencies it declares.

JSP pages (``.jsp``, ``.jspf``) are Java too: each is written as the class a JSP container would make of it
(``jsp.py``) and read with the sources in step 3, so that a page calls the program's classes, and the tag handlers of
the libraries the component defines, from the page's own node (its path). The pages are not compiled: that needs the
container's servlet and JSP API, and a page is read whole even when part of it does not parse.

A source file none of these reads is listed in ``gaps``. The pack writes nothing outside ``CM_CACHE``; only uv,
the first time, downloads the tree-sitter packages.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import callgraph  # noqa: E402
import classfile  # noqa: E402
import comments  # noqa: E402
import guards  # noqa: E402
import jsp  # noqa: E402
import sourcemap  # noqa: E402
import sqltables  # noqa: E402

SKIP_DIRS = {".git", ".svn", ".hg", "node_modules", "__pycache__", ".modernize", ".venv", "target-new"}
ARCHIVES = (".jar", ".war", ".ear", ".zip", ".rar")
RELEASE = "8"  # legacy code: compile against the Java 8 API, which still has JAXB, CORBA and friends
ROUNDS = 8
PAGES = (".jsp", ".jspf")  # JSP pages and fragments: read as Java
TAG_FILES = re.compile(r"(?:^|/)(?:WEB-INF|META-INF)/tags/.*\.tagx?$|\.jspx$")  # JSP documents (XML) and tag files: not read
BUILD_OUTPUT = "target"                    # Maven copies the web pages here


def walk(root: Path):
    for current, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not (Path(current) / d).is_symlink())
        for name in sorted(names):
            path = Path(current) / name
            if path.is_file() and not path.is_symlink():
                yield path


def decode(raw: bytes) -> tuple[str, str]:
    """(text, encoding for javac). Pure ASCII is "ascii": it compiles under any encoding."""
    if raw.isascii():
        return raw.decode("ascii"), "ascii"
    for codec, name in (("utf-8-sig", "UTF-8"), ("cp932", "windows-31j"), ("euc_jp", "EUC-JP")):
        try:
            return raw.decode(codec), name
        except UnicodeDecodeError:
            continue
    return raw.decode("iso-8859-1"), "ISO-8859-1"


class Sources:
    """The component's Java sources: by package path + file stem, with their text and encoding."""

    def __init__(self, root: Path):
        self.root = root = root.resolve()
        self.files: dict[str, dict] = {}   # component-relative path -> {"key", "text", "encoding", "package"}
        self.by_key: dict[str, list[str]] = {}
        self.packages: set[str] = set()
        self.pages: list[str] = []           # JSP pages, by component-relative path
        self.unread_pages: list[str] = []
        self.web_roots: set[str] = set()     # folders holding a WEB-INF ("" for the component's root)
        self.tag_files: dict[str, str] = {}  # .tld and web.xml: which classes handle the component's tags
        self.sql: list[Path] = []            # table definition scripts: the comments they give the tables
        self.mappings: dict[str, str] = {}   # Hibernate and JPA mapping files: the tables of entities
        for path in walk(root):
            if path.suffix != ".java":
                rel = path.relative_to(root).as_posix()
                if BUILD_OUTPUT in rel.split("/")[:-1]:
                    continue
                suffix = path.suffix.lower()
                at = ("/" + rel).find("/WEB-INF/")
                if at >= 0:
                    self.web_roots.add(rel[:at])
                if suffix in (".sql", ".ddl"):
                    self.sql.append(path)
                if suffix in PAGES:
                    self.pages.append(rel)
                elif TAG_FILES.search(rel):
                    self.unread_pages.append(rel)
                elif suffix == ".tld" or rel.endswith("WEB-INF/web.xml"):
                    self.tag_files[rel] = decode(path.read_bytes())[0]
                if rel.lower().endswith((".hbm.xml", "/orm.xml")):
                    self.mappings[rel] = decode(path.read_bytes())[0]
                continue
            text, enc = decode(path.read_bytes())
            pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.M)
            pdir = pkg.group(1).replace(".", "/") if pkg else ""
            rel = path.relative_to(root).as_posix()
            key = f"{pdir}/{path.stem}" if pdir else path.stem
            self.files[rel] = {"key": key, "text": text, "encoding": enc, "package": pdir, "path": path}
            self.by_key.setdefault(key, []).append(rel)
            self.packages.add(pdir)
        self._idents: dict[str, set[str]] = {}
        self._loose = {k for k in self.by_key if "/" not in k}  # classes without a package

    def wanted(self, entry: str) -> bool:
        """Is this class file (by its path in a folder or an archive) possibly one of the program's classes?"""
        folder, _, name = (entry[:-6] if entry.endswith(".class") else entry).rpartition("/")
        parts = folder.split("/") if folder else []
        if any("/".join(parts[i:]) in self.packages for i in range(len(parts))):
            return True
        return name.split("$")[0] in self._loose

    def key_of(self, cls: dict) -> str:
        pkg, _, name = cls["name"].rpartition("/")
        stem = cls["source"].rsplit(".", 1)[0] if cls.get("source") else name.split("$")[0]
        return f"{pkg}/{stem}" if pkg else stem

    def idents(self, rel: str) -> set[str]:
        if rel not in self._idents:
            self._idents[rel] = set(re.findall(r"[A-Za-z_$][\w$]*", self.files[rel]["text"]))
        return self._idents[rel]

    def disagreement(self, rel: str, group: list[dict], program_packages: set[str]) -> str:
        """Why these class files were not compiled from this source ("" when they agree)."""
        lines = self.files[rel]["text"].count("\n") + 1
        idents = self.idents(rel)
        for c in group:
            generated = c["super"] == "java/lang/Record"
            for m in c["methods"].values():
                name = m["name"]
                if m["last"] > lines:
                    return f"{name} の行番号 {m['last']} がソースの行数 {lines} を超えています"
                if not (m["flags"] & classfile.ACC_SYNTHETIC or name.startswith("<") or generated
                        or (c["flags"] & classfile.ACC_ENUM and name in ("values", "valueOf"))) and name not in idents:
                    return f"メソッド {name} がソースにありません"
                for _, owner, callee, _, _ in m["calls"]:
                    if (owner.rpartition("/")[0] in program_packages and not callee.startswith(("<", "access$", "lambda$", "$"))
                            and callee not in ("values", "valueOf", "ordinal") and callee not in idents):
                        return f"{name} から呼ばれる {callee} がソースにありません"
        return ""


def class_blobs(base: Path, sources: Sources, origin: str):
    """(origin, entry, bytes) for the class files under a folder or in an archive (nested archives included)."""
    def from_zip(zf: zipfile.ZipFile, where: str):
        for info in zf.infolist():
            name = info.filename
            if name.endswith(".class") and sources.wanted(name):
                yield origin, f"{where}!/{name}", zf.read(info)
            elif name.lower().endswith(ARCHIVES) and info.file_size < 1 << 30:
                try:
                    with zipfile.ZipFile(io.BytesIO(zf.read(info))) as inner:
                        yield from from_zip(inner, f"{where}!/{name}")
                except zipfile.BadZipFile:
                    continue

    if base.is_dir():
        for path in walk(base):
            rel = path.relative_to(base).as_posix()
            if path.suffix == ".class" and sources.wanted(rel):
                yield origin, path.as_posix(), path.read_bytes()
            elif path.suffix.lower() in ARCHIVES:
                yield from class_blobs(path, sources, origin)
    elif base.is_file() and base.suffix.lower() in ARCHIVES:
        try:
            with zipfile.ZipFile(base) as zf:
                yield from from_zip(zf, base.as_posix())
        except zipfile.BadZipFile:
            return


def translate_pages(sources: Sources) -> dict[str, jsp.Translation]:
    """The component's JSP pages as Java classes (``jsp.py``), by their path."""
    root, texts = sources.root, {}

    def read(rel: str) -> str | None:  # a file a page includes: only inside the component
        if rel not in texts:
            path = root / rel
            inside = not rel.startswith(("../", "/")) and path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root)
            texts[rel] = decode(path.read_bytes())[0] if inside else None
        return texts[rel]

    taglibs = jsp.Taglibs(sources.tag_files)
    roots = sorted(sources.web_roots, key=len, reverse=True)
    taken: set[str] = set()
    return {rel: jsp.Translation(rel, read, next((r for r in roots if rel.startswith(r)), None), taken, taglibs) for rel in sources.pages}


def page_nodes(edges, classes: dict[str, dict], pages: dict) -> set[tuple[str, str, str]]:
    """The edges with a page's nodes named after the page: its code (``_jspService``) is the page's path itself, and
    what its declarations write is ``page.jsp#member``."""
    prefixes = {c["file"]: c["prefix"] for c in classes.values() if c["file"] in pages and c.get("outer") is None}

    def name(node: str) -> str:
        rel, sep, member = node.partition("#")
        if not sep or rel not in prefixes:
            return node
        member = member.removeprefix(prefixes[rel])
        return rel if member == "_jspService" else f"{rel}#{member}"

    renamed = {(name(f), name(t), k) for f, t, k in edges}
    return {(f, t, k) for f, t, k in renamed if f != t}


def page_place(pages: dict, rel: str, line: int) -> str:
    """``rel:line`` in the page or the fragment that wrote that line of a page's class."""
    t = pages.get(rel)
    if t is None or not 0 < line <= len(t.origin):
        return f"{rel}:{line}"
    file, at = t.origin[line - 1]
    return f"{file}:{at}"


# --- compiling with the JDK ---

def find_javac() -> str | None:
    """``CM_JAVAC`` picks the JDK (a path to javac, for example an old JDK for old code) or turns compiling off (none)."""
    chosen = os.environ.get("CM_JAVAC", "").strip()
    if chosen:
        return None if chosen.lower() == "none" else (chosen if Path(chosen).is_file() else shutil.which(chosen))
    found = shutil.which("javac")
    if not found and os.environ.get("JAVA_HOME"):
        cand = Path(os.environ["JAVA_HOME"]) / "bin" / ("javac.exe" if os.name == "nt" else "javac")
        found = str(cand) if cand.is_file() else None
    return found


def javac_version(javac: str) -> str:
    try:
        out = subprocess.run([javac, "-version"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(r"javac\s+([\w.+-]+)", out.stdout + out.stderr)
    return m.group(1) if m else ""


def class_path(root: Path, artifacts: list[Path], cache: Path) -> list[str]:
    """Libraries for javac: the component's jars, and the artifacts (archives are unpacked into the cache)."""
    entries = [p.as_posix() for p in walk(root) if p.suffix.lower() == ".jar"]
    for n, art in enumerate(artifacts):
        if art.is_dir():
            entries.append(art.as_posix())
            entries += [p.as_posix() for p in walk(art) if p.suffix.lower() == ".jar"]
            entries += [d.as_posix() for d in art.rglob("classes") if d.is_dir() and d.parent.name in ("WEB-INF", "APP-INF")]
            for k, p in enumerate(p for p in walk(art) if p.suffix.lower() in (".war", ".ear")):  # a build put in the folder
                entries += unpack(p, cache / "artifacts" / f"{n}-{k}-{p.stem}")
        elif art.suffix.lower() == ".jar":
            entries.append(art.as_posix())
        elif art.suffix.lower() in ARCHIVES:
            entries += unpack(art, cache / "artifacts" / f"{n}-{art.stem}")
    return list(dict.fromkeys(entries))


def unpack(archive: Path, dest: Path) -> list[str]:
    """The jars and class folders inside a war / ear, written under ``dest`` so javac can read them."""
    out: list[str] = []
    classes = dest / "classes"

    def walk_zip(zf: zipfile.ZipFile, prefix: str) -> None:
        for info in zf.infolist():
            name = info.filename
            low = name.lower()
            if low.endswith(".jar"):
                target = dest / "lib" / f"{len(out)}-{Path(name).name}"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(info))
                out.append(target.as_posix())
            elif low.endswith((".war", ".ear", ".zip", ".rar")):
                try:
                    with zipfile.ZipFile(io.BytesIO(zf.read(info))) as inner:
                        walk_zip(inner, prefix + name + "!/")
                except zipfile.BadZipFile:
                    continue
            elif low.endswith(".class"):
                m = re.search(r"(?:^|/)(?:WEB-INF|APP-INF)/classes/(.+)$", name)
                if m:
                    target = classes / m.group(1)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(zf.read(info))

    shutil.rmtree(dest, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as zf:
            walk_zip(zf, "")
    except zipfile.BadZipFile:
        return []
    return ([classes.as_posix()] if classes.is_dir() else []) + out


ERROR = re.compile(r"^(.+?\.java):\d+: error: (.*)$", re.M)
MISSING = re.compile(r"package ([\w.]+) does not exist")


def compile_sources(sources: Sources, artifacts: list[Path], cache: Path) -> dict:
    """Compile every source file that compiles. Returns {"out", "compiled", "failed", "missing", "javac", "note"}."""
    javac = find_javac()
    if not javac:
        off = os.environ.get("CM_JAVAC", "").strip().lower() == "none"
        return {"javac": None, "compiled": [], "failed": {}, "missing": {},
                "note": "" if off else "JDK（javac）が見つかりません（環境変数 CM_JAVAC で javac のパスを指定できます）"}
    version = javac_version(javac)
    cache.mkdir(parents=True, exist_ok=True)
    inputs = [p for p in walk(sources.root) if p.suffix.lower() == ".jar"]
    for art in artifacts:
        inputs += list(walk(art)) if art.is_dir() else [art]
    stamp = hashlib.sha256(json.dumps({  # the sources by content, the libraries by size and time
        "javac": version, "release": RELEASE,
        "sources": sorted((rel, hashlib.sha256(f["path"].read_bytes()).hexdigest()) for rel, f in sources.files.items()),
        "libraries": sorted((p.as_posix(), p.stat().st_size, int(p.stat().st_mtime)) for p in inputs),
    }).encode()).hexdigest()
    record = cache / "compile.json"
    out = cache / "classes"
    if record.is_file() and out.is_dir():
        try:
            old = json.loads(record.read_text(encoding="utf-8"))
            if old.get("stamp") == stamp:
                return {**old, "out": out, "reused": True}
        except ValueError:
            pass
    cp = class_path(sources.root, artifacts, cache)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    roots = sorted({f["path"].as_posix()[:-len(f["key"] + ".java") - 1] if f["path"].as_posix().endswith("/" + f["key"] + ".java")
                    else f["path"].parent.as_posix() for f in sources.files.values()})
    groups: dict[str, list[str]] = {}
    encodings = [f["encoding"] for f in sources.files.values() if f["encoding"] != "ascii"]
    common = max(set(encodings), key=encodings.count) if encodings else "UTF-8"
    for rel, f in sources.files.items():  # ASCII files compile with the files around them
        groups.setdefault(common if f["encoding"] == "ascii" else f["encoding"], []).append(rel)
    major = version.split(".")[0] if version else ""
    release = ["--release", RELEASE] if major.isdigit() and int(major) >= 9 else []
    compiled: list[str] = []
    failed: dict[str, str] = {}
    missing: dict[str, int] = {}
    by_abs = {os.path.normcase(os.path.abspath(f["path"])): rel for rel, f in sources.files.items()}
    for enc, files in sorted(groups.items(), key=lambda g: -len(g[1])):
        todo = list(files)
        sourcepath = True
        for _ in range(ROUNDS):
            if not todo:
                break
            argfile = cache / "javac.args"
            args = ["-J-Duser.language=en", "-Xmaxerrs", "1000000", "-nowarn", "-Xlint:none", "-Xlint:-options",
                    "-g", "-proc:none", "-implicit:none", *release, "-encoding", enc, "-d", out.as_posix()]
            libs = cp + [out.as_posix()]
            if libs:
                args += ["-cp", os.pathsep.join(libs)]
            if sourcepath:
                args += ["-sourcepath", os.pathsep.join(roots)]
            argfile.write_text("\n".join(f'"{a}"' if not a.startswith("-J") else a for a in args[1:])
                               + "\n" + "\n".join(f'"{sources.files[r]["path"].as_posix()}"' for r in todo), encoding="utf-8")
            try:
                proc = subprocess.run([javac, args[0], f"@{argfile}"], capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", timeout=3000, stdin=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired) as exc:
                failed.update({r: f"javac を実行できません（{exc}）" for r in todo})
                todo = []
                break
            if proc.returncode == 0:
                compiled += todo
                todo = []
                break
            bad: dict[str, str] = {}
            for path, detail in ERROR.findall(proc.stdout + proc.stderr):
                rel = by_abs.get(os.path.normcase(os.path.abspath(path)))
                package = MISSING.search(detail)
                if package:
                    missing[package.group(1)] = missing.get(package.group(1), 0) + 1
                if rel in todo and rel not in bad:
                    bad[rel] = detail.strip()[:200]
            if not bad:
                if sourcepath:  # the errors are in files javac read for reference: compile without them
                    sourcepath = False
                    continue
                reason = next((ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()), "javac が異常終了しました")
                failed.update({r: reason[:200] for r in todo})
                todo = []
                break
            failed.update(bad)
            todo = [r for r in todo if r not in bad]
        failed.update({r: "コンパイルが収束しませんでした" for r in todo})
    result = {"stamp": stamp, "javac": version, "compiled": sorted(compiled), "failed": failed, "missing": missing}
    record.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return {**result, "out": out}


# --- reading the sources ---

def read_sources(files: dict[str, str], index: dict) -> tuple[list[dict] | None, list[str], str]:
    """(classes, calls not linked, "") from source texts; (None, [], why) when tree-sitter is not available."""
    if sourcemap.available():
        found, unresolved = sourcemap.read(files, index)
        return found, unresolved, ""
    uv = shutil.which("uv")
    if not uv:
        return None, [], "tree-sitter も uv も見つかりません"
    try:
        proc = subprocess.run([uv, "run", "--quiet", "--no-project", "--python", sys.executable, "--script",
                               str(Path(__file__).with_name("sourcemap.py"))], input=json.dumps({"files": files, "index": index}),
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, [], f"uv で tree-sitter を用意できません（{exc}）"
    if proc.returncode != 0:
        last = next((ln for ln in reversed(proc.stderr.splitlines()) if ln.strip()), f"終了コード {proc.returncode}")
        return None, [], f"uv で tree-sitter を用意できません（{last.strip()[:200]}）"
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return None, [], "uv で実行したソースの読み取りが JSON を返しませんでした"
    return sourcemap.from_json(data["classes"]), data["unresolved"], ""


# --- the detector ---

def main(root: Path, cache: Path | None = None, artifacts: list[Path] | None = None) -> dict:
    root = root.resolve()
    cache = cache.resolve() if cache is not None else None
    sources = Sources(root)
    gaps: list[str] = []
    stats = {"sources": len(sources.files), "compiled": 0, "classfiles": 0, "parsed": 0, "none": 0, "javac": None}
    if not sources.files:
        return {"entries": [], "edges": [], "rules": [], "gaps": [], "stats": stats}
    artifacts = [a.resolve() for a in (artifacts or []) if a.exists()]

    def classes_of(blobs) -> tuple[dict[str, list[tuple[str, dict]]], int]:
        found: dict[str, list[tuple[str, dict]]] = {}
        broken = 0
        for origin, _, data in blobs:
            try:
                c = classfile.read(data)
            except classfile.ClassFormatError:
                broken += 1
                continue
            for rel in sources.by_key.get(sources.key_of(c), []):
                found.setdefault(rel, []).append((origin, c))
        return found, broken

    chosen: dict[str, list[dict]] = {}  # source file -> its classes
    if cache is not None:
        result = compile_sources(sources, artifacts, cache)
        stats["javac"] = result.get("javac")
        stats["reused"] = bool(result.get("reused"))
        if result.get("note"):
            gaps.append(f"注意: {result['note']}。クラスファイルがある場合はそれを使います。")
        if result.get("compiled"):
            done = set(result["compiled"])
            found, _ = classes_of(class_blobs(result["out"], sources, "compiled"))
            for rel, items in found.items():
                if rel in done:
                    chosen[rel] = [c for _, c in items]
        if result.get("failed"):
            top = sorted(result.get("missing", {}).items(), key=lambda kv: -kv[1])[:5]
            gaps.append(f"注意: javac でコンパイルできないソースが {len(result['failed'])} 件あります"
                        + (f"（見つからないパッケージ: {', '.join(p for p, _ in top)}）" if top else
                           f"（例: {next(iter(sorted(result['failed'])))}: {result['failed'][next(iter(sorted(result['failed'])))]}）")
                        + "。そのライブラリの jar やサーバーのライブラリを config の artifacts に加えると、コンパイルして解析できます。")

    origins = [("component", root)] + [(f"artifact:{a.name}", a) for a in artifacts]
    provided: dict[str, list[tuple[str, dict]]] = {}
    broken = 0
    for name, base in origins:
        found, bad = classes_of(class_blobs(base, sources, name))
        broken += bad
        for rel, items in found.items():
            provided.setdefault(rel, []).extend(items)
    program_packages = sources.packages
    stale: list[str] = []
    for rel in sorted(sources.files):
        if rel in chosen:
            stats["compiled"] += 1
            continue
        groups: dict[str, dict[str, dict]] = {}
        for origin, c in provided.get(rel, []):
            groups.setdefault(origin, {}).setdefault(c["name"], c)
        why = ""
        for origin, group in groups.items():
            why = sources.disagreement(rel, list(group.values()), program_packages)
            if not why:
                chosen[rel] = list(group.values())
                stats["classfiles"] += 1
                break
        else:
            if why:
                stale.append(f"{rel}（{why}）")
    if broken:
        gaps.append(f"注意: 読めないクラスファイルが {broken} 件あります。")
    if stale:
        gaps.append(f"注意: ソースと一致しないクラスファイルが {len(stale)} 件あり、使っていません（例: {'、'.join(stale[:3])}）。"
                    "ビルドが古い可能性があります。")

    classes: dict[str, dict] = {}
    for rel, group in chosen.items():
        for c in group:
            classes.setdefault(c["name"], {**c, "file": rel})
    rest = sorted(rel for rel in sources.files if rel not in chosen)
    pages = translate_pages(sources)
    stats["pages"] = len(pages)
    if rest or pages:  # no class file, and the pages: read the source text
        texts = {rel: sources.files[rel]["text"] for rel in rest} | {rel: t.text for rel, t in pages.items()}
        found, unresolved, why = read_sources(texts, sourcemap.index_of(classes))
        if found is None:
            stats["none"] = len(rest)
            if rest:
                gaps.append(f"注意: 依存関係を解析できなかった Java のソースが {len(rest)} 件あります（例: {', '.join(rest[:3])}）。"
                            f"クラスファイルがなく、ソースを読むための tree-sitter も使えません（{why}）。cm を動かしている Python に "
                            "`python -m pip install tree-sitter tree-sitter-java` で入れるか、uv を入れると読めます。")
            if pages:
                gaps.append(f"注意: JSP {len(pages)} 件から呼ぶ Java を解析できませんでした（例: {', '.join(sorted(pages)[:3])}）。"
                            f"ページのスクリプトを読むための tree-sitter が使えません（{why}）。")
        else:
            stats["parsed"] = len(rest)
            for c in found:
                classes.setdefault(c["name"], c)
            in_pages = []  # by the place in the page or fragment: a fragment is read in every page that includes it
            for i, u in enumerate(unresolved):
                m = re.match(r"(.*?):(\d+) (.*)", u, re.S)
                if m and m.group(1) in pages:
                    in_pages.append(f"{page_place(pages, m.group(1), int(m.group(2)))} {m.group(3)}")
                    unresolved[i] = ""
            unresolved = [u for u in unresolved if u]
            in_pages = list(dict.fromkeys(in_pages))
            if rest:
                gaps.append(f"注意: クラスファイルがない Java のソース {len(rest)} 件は、ソースの構文から読みました（例: {', '.join(rest[:3])}）。"
                            "型は推定のため、javac でコンパイルできたファイルより精度が落ちます。"
                            + (f"受け手の型が分からずつないでいない呼び出しが {len(unresolved)} 件あります（例: {'、'.join(unresolved[:3])}）。"
                               if unresolved else ""))
            if in_pages:
                gaps.append(f"注意: JSP のスクリプトで、受け手の型が分からずつないでいない呼び出しが {len(in_pages)} 件あります"
                            f"（例: {'、'.join(in_pages[:3])}）。")
    missing = [m for t in pages.values() for m in t.missing]
    if missing:
        gaps.append(f"注意: 静的な include 先が見つからない箇所が {len(missing)} 件あります（例: {'、'.join(missing[:3])}）。"
                    "そのファイルのスクリプトは、ページの一部として読んでいません。")
    if sources.unread_pages:
        gaps.append(f"注意: JSP ドキュメント（XML 形式）とタグファイル {len(sources.unread_pages)} 件は読んでいません"
                    f"（例: {', '.join(sources.unread_pages[:3])}）。そこから呼ぶ Java は地図にありません。")
    program = callgraph.Program(classes, sqltables.entities({rel: info["text"] for rel, info in sources.files.items()}, sources.mappings))
    stats["entities"] = len(set(program.entities.values()))
    edges = sorted(program.edges())
    if pages:
        edges = sorted(page_nodes(edges, classes, pages))
        stats["pagesCalling"] = len({f.partition("#")[0] for f, _, _ in edges if f.partition("#")[0] in pages})
    if program.ambiguous:
        top = sorted(program.ambiguous.items(), key=lambda kv: -kv[1][0])[:3]
        gaps.append(f"注意: 実装が {callgraph.LIMIT} 個を超えるため、どれが動くかコードからは決まらない呼び出しが "
                    f"{sum(n for _, n in program.ambiguous.values())} 件あります（例: {'、'.join(f'{d}（実装 {k} 個）' for d, (k, _) in top)}）。"
                    "宣言にだけつないでいます。")
    if program.runtime:
        sites = [page_place(pages, f, min(lines)) for f, lines in sorted(program.runtime.items())]
        gaps.append(f"注意: 呼び出し先が実行時に決まる箇所（リフレクション、JNDI の lookup）が {sum(map(len, program.runtime.values()))} 件あります"
                    f"（例: {', '.join(sites[:3])}）。その先は地図にありません。")
    stats["classes"] = len(classes)
    gaps += command_switches(sources, edges)
    explained = test_code(sources)
    stats["tests"] = sum(1 for rel in sources.files if any(_covers(x, rel) for x in explained))
    labels = comments.read(root, {rel: info["text"] for rel, info in sources.files.items()}, sources.sql)
    stats["comments"] = len(labels)
    checked = guards.read({rel: info["text"] for rel, info in sources.files.items()})
    stats["guards"] = len(checked)
    labels += checked
    return {"entries": [], "edges": written(edges), "rules": [], "explained": explained, "labels": labels, "gaps": gaps, "stats": stats}


def written(edges) -> list[dict]:
    """The edges as the pack writes them: a read or a write carries the SQL verbs that touch the table (``ops``)."""
    out: dict[tuple[str, str, str], dict] = {}
    for f, t, k in sorted(edges):
        kind, _, verb = k.partition(":")
        edge = out.setdefault((f, t, kind), {"from": f, "to": t, "kind": kind})
        if verb:
            edge.setdefault("ops", []).append(verb)
    return list(out.values())


TEST_FOLDER = "src/test/java"  # where Maven and Gradle keep the test sources
TEST_IMPORT = re.compile(r"^[ \t]*import\s+(?:static\s+)?(?:org\.junit|junit\.framework|org\.testng)\.", re.M)


def test_code(sources: "Sources") -> list[dict]:
    """The tests: code no entry reaches because the build runs it, never production. Said as ``explained``, so that
    ``cm features roots`` does not ask about them: the test folders of the build's layout, and any other source that
    imports a test framework (an Ant project keeps its tests where it likes)."""
    folders: dict[str, str] = {}  # folder -> the first source in it, where the evidence points
    files: list[dict] = []
    for rel in sorted(sources.files):
        at = rel.find(TEST_FOLDER + "/")
        if at == 0 or (at > 0 and rel[at - 1] == "/"):
            folders.setdefault(rel[:at + len(TEST_FOLDER)], rel)
            continue
        m = TEST_IMPORT.search(sources.files[rel]["text"])
        if m:
            files.append({"module": rel, "kind": "unused", "path": rel, "line": sources.files[rel]["text"].count("\n", 0, m.start()) + 1,
                          "reason": "テストのコード（テストのフレームワークを import している）。本番では動かない"})
    return [{"folder": f, "kind": "unused", "path": first, "line": 1,
             "reason": f"テストのソース（ビルドの決まりで {TEST_FOLDER} に置くもの）。本番では動かない"} for f, first in folders.items()] + files


def _covers(item: dict, rel: str) -> bool:
    return rel == item.get("module") or ("folder" in item and rel.startswith(item["folder"] + "/"))


SWITCH = re.compile(r"\bswitch\s*\(\s*(\w+)\s*\.\s*(get\w*)\s*\(\s*\)\s*\)\s*\{")
SIGNATURE = re.compile(r"(\w+)\s*\(([^;{)]*)\)\s*(?:throws\s+[\w.,\s]+)?\{")
NOT_METHODS = {"if", "for", "while", "switch", "catch", "synchronized", "try", "do", "else"}
CASES = 8      # branches a switch needs to be a dispatch table
CALLERS = 3    # callers that are then joined to every branch


def command_switches(sources: "Sources", edges) -> list[str]:
    """A method that branches on a field of what it was given (``switch (command.getType())``) with many cases is a
    command dispatcher: each caller passes one kind of command, but a call map joins every caller to every branch. The
    map is then wider than the program, so say where. Only switches on a getter of the method's own parameter count."""
    callers: dict[str, set[str]] = {}
    for f, t, _ in edges:
        callers.setdefault(t, set()).add(f)
    out = []
    for rel, info in sorted(sources.files.items()):
        text = info["text"]
        if "switch" not in text:
            continue
        for m in SWITCH.finditer(text):
            depth, i, cases = 1, m.end(), 0
            while i < len(text) and depth:
                c = text[i]
                if c in "{}":
                    depth += 1 if c == "{" else -1
                elif depth == 1 and text.startswith("case", i) and not (text[i - 1].isalnum() or text[i - 1] == "_"):
                    cases += 1
                i += 1
            if cases < CASES:
                continue
            sig = [x for x in SIGNATURE.finditer(text, 0, m.start()) if x.group(1) not in NOT_METHODS]
            if not sig or not re.search(r"\b" + re.escape(m.group(1)) + r"\b", sig[-1].group(2)):
                continue
            node = f"{rel}#{sig[-1].group(1)}"
            n = len(callers.get(node, ()))
            if n >= CALLERS:
                out.append(f"注意: {rel}:{text.count(chr(10), 0, m.start()) + 1} {sig[-1].group(1)} は {m.group(1)}.{m.group(2)}() の値で "
                           f"{cases} 通りに分かれます（コマンドの振り分け）。呼び出し元 {n} 件は、地図上ではすべての分岐に届きます"
                           "（実際より広い）。機能ごとに使う分岐は、呼び出し元が渡す値で決まります。")
    return out


if __name__ == "__main__":
    cache_dir = os.environ.get("CM_CACHE")
    arts = [Path(a) for a in json.loads(os.environ.get("CM_ARTIFACTS") or "[]")]
    json.dump(main(Path(sys.argv[1]), Path(cache_dir) if cache_dir else None, arts), sys.stdout, ensure_ascii=False)
