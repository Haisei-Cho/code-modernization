"""The Java pack: the call map read from class files (committed with the fixtures, or compiled by javac when a JDK is there),
and from the source text with tree-sitter where there are none."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from cm import features
from conftest import FIXTURES, Home

ROOT = Path(__file__).resolve().parents[1]
APP = FIXTURES / "java-app"
def needs_javac(test):
    return pytest.mark.javac(pytest.mark.skipif(shutil.which("javac") is None, reason="JDK（javac）がありません")(test))


def load_detect():
    spec = importlib.util.spec_from_file_location("java_detect", ROOT / "plugin/skills/pack-java/scripts/detect.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(root: Path, cache: Path | None = None, artifacts: list[Path] | None = None) -> dict:
    data = load_detect().main(root, cache, artifacts)
    data["pairs"] = {(e["from"], e["to"], e["kind"]) for e in data["edges"]}
    data["gaptext"] = "\n".join(data["gaps"])
    return data


@pytest.fixture(scope="module")
def app() -> dict:
    return run(APP)


def web(name: str) -> str:
    return f"src/shop/web/{name}"


def test_the_committed_class_files_agree_with_their_sources(app: dict):
    assert app["stats"]["sources"] == app["stats"]["classfiles"] == 14 and app["stats"]["none"] == 0


def test_a_base_class_method_runs_each_subclass_s_own_overrides_and_no_other_s(app: dict):
    pairs = app["pairs"]
    assert (web("OrderAction.java#execute"), web("BaseAction.java#execute"), "inherit") in pairs  # its own ID for the code it inherits
    assert (web("OrderAction.java#execute"), web("OrderAction.java#doExecute"), "call") in pairs
    assert (web("OrderAction.java#check"), web("OrderAction.java#permission"), "call") in pairs  # through a private method
    assert (web("ListAction.java#check"), web("BaseAction.java#permission"), "call") in pairs   # not overridden
    assert not any(f == web("BaseAction.java#doExecute") for f, _, _ in pairs)
    assert not any(f.startswith(web("OrderAction")) and t.startswith(web("ListAction")) for f, t, _ in pairs)


def test_a_call_through_an_interface_reaches_its_implementations(app: dict):
    assert (web("OrderAction.java#doExecute"), "src/shop/service/OrderService.java#cancel", "call") in app["pairs"]
    assert (web("OrderAction.java#doExecute"), "src/shop/service/OrderServiceImpl.java#cancel", "call") in app["pairs"]
    assert (web("ReportAction.java#doExecute"), "src/shop/report/PdfExporter.java#export", "call") in app["pairs"]


def test_lambdas_and_anonymous_classes_belong_to_the_method_that_writes_them(app: dict):
    assert ("src/shop/service/OrderServiceImpl.java#cancel", "src/shop/dao/OrderDao.java#release", "call") in app["pairs"]
    assert (web("ReportAction.java#doExecute"), "src/shop/report/CsvExporter.java#export", "call") in app["pairs"]
    assert ("src/shop/service/OrderServiceImpl.java#list", "src/shop/service/OrderServiceImpl.java#Line.total", "call") in app["pairs"]


def test_sql_in_strings_reads_and_writes_tables(app: dict):
    dao = "src/shop/dao/OrderDao.java"
    for edge in [(f"{dao}#findAll", "db:orders", "read"), (f"{dao}#findAll", "db:customers", "read"),  # a constant
                 (f"{dao}#items", "db:order_items", "read"),                                         # a concatenation
                 (f"{dao}#update", "db:orders", "write"),                                            # StringBuilder pieces
                 (f"{dao}#release", "db:pkg_stock.release", "write"),                                # a stored procedure
                 ("src/shop/service/OrderServiceImpl.java#Line.total", "db:order_lines", "read")]:
        assert edge in app["pairs"]
    ops = {(e["from"], e["to"]): e.get("ops") for e in app["edges"]}
    assert ops[(f"{dao}#findAll", "db:orders")] == ["select"] and ops[(f"{dao}#release", "db:pkg_stock.release")] == ["call"]
    assert ops[(f"{dao}#update", "db:orders")] == ["update"]


def test_a_static_initializer_runs_for_any_code_of_its_class(app: dict):
    assert ("src/shop/util/Security.java", "src/shop/util/Security.java#static", "call") in app["pairs"]
    assert ("src/shop/util/Security.java#static", "db:roles", "read") in app["pairs"]
    assert ("src/shop/service/OrderServiceImpl.java", "src/shop/service/OrderServiceImpl.java#OrderServiceImpl", "call") in app["pairs"]


def test_reflection_is_a_gap_not_a_guess(app: dict):
    assert "実行時に決まる箇所" in app["gaptext"] and "src/shop/web/ReportAction.java:" in app["gaptext"]


def test_too_many_implementations_link_the_declaration_only(monkeypatch):
    detect = load_detect()
    monkeypatch.setattr(detect.callgraph, "LIMIT", 1)
    data = detect.main(APP)
    pairs = {(e["from"], e["to"]) for e in data["edges"]}
    assert (web("ReportAction.java#doExecute"), "src/shop/report/Exporter.java#export") in pairs
    assert (web("ReportAction.java#doExecute"), "src/shop/report/PdfExporter.java#export") not in pairs
    assert any("どれが動くかコードからは決まらない" in g and "Exporter.java#export" in g for g in data["gaps"])


def test_class_files_older_than_the_source_are_not_used(tmp_path: Path):
    root = tmp_path / "app"
    shutil.copytree(APP, root)
    for rel in ("src/shop/dao/OrderDao.java", "src/shop/service/OrderServiceImpl.java"):
        path = root / rel
        path.write_text(path.read_text(encoding="utf-8").replace("findAll", "findEverything"), encoding="utf-8")
    data = run(root)
    assert data["stats"]["classfiles"] == 12 and data["stats"]["parsed"] == 2  # the two are read from their text instead
    assert "ソースと一致しないクラスファイルが 2 件" in data["gaptext"] and "findAll がソースにありません" in data["gaptext"]
    assert ("src/shop/dao/OrderDao.java#findEverything", "db:orders", "read") in data["pairs"]
    assert not any(f.startswith("src/shop/dao/OrderDao.java#findAll") for f, _, _ in data["pairs"])


@needs_javac
def test_compiling_the_sources_gives_the_same_map(tmp_path: Path, app: dict):
    root = tmp_path / "app"
    shutil.copytree(APP, root, ignore=shutil.ignore_patterns("build"))
    data = run(root, tmp_path / "cache")
    assert data["stats"]["compiled"] == 14 and data["stats"]["javac"]
    assert data["pairs"] == app["pairs"]
    assert run(root, tmp_path / "cache")["pairs"] == app["pairs"]  # the second run reuses the compiled classes


@needs_javac
def test_a_file_that_does_not_compile_is_left_out_and_its_missing_library_named(tmp_path: Path):
    root = tmp_path / "app"
    shutil.copytree(APP, root, ignore=shutil.ignore_patterns("build"))
    (root / "src/shop/util/Mailer.java").write_text(
        "package shop.util;\n\nimport org.missing.mail.Session;\n\npublic class Mailer {\n"
        "    public void send() {\n        new Session().send();\n    }\n}\n", encoding="utf-8")
    data = run(root, tmp_path / "cache")
    assert data["stats"]["compiled"] == 14 and data["stats"]["parsed"] == 1 and data["stats"]["none"] == 0
    assert "org.missing.mail" in data["gaptext"] and "artifacts" in data["gaptext"]
    assert "ソースの構文から読みました（例: src/shop/util/Mailer.java）" in data["gaptext"]


@needs_javac
def test_artifacts_supply_the_libraries_javac_needs(tmp_path: Path, home: Home):
    """The layered Struts project compiles once the (stand-in) Struts and servlet classes are given as an artifact."""
    shutil.copytree(FIXTURES / "struts1-layered", home.root / "legacy" / "layered", ignore=shutil.ignore_patterns("classes"))
    shutil.copytree(FIXTURES / "java-stubs", home.root / "libs" / "stubs-src")
    import subprocess
    sources = [str(p) for p in (home.root / "libs" / "stubs-src").rglob("*.java")]
    subprocess.run(["javac", "-J-Duser.language=en", "-nowarn", "-d", str(home.root / "libs" / "stubs"), *sources], check=True, capture_output=True)
    spec = {"system": "layered", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/layered",
                                                              "stack": "Struts 1.3 / Java", "artifacts": ["libs/stubs"]}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    result = home.cm("detect")
    assert result.code == 0, result.err
    assert result.json()["stats"]["java:old"]["compiled"] == 14


def test_with_the_struts_pack_every_entry_reaches_its_data(home: Home):
    shutil.copytree(FIXTURES / "struts1-layered", home.root / "legacy" / "layered")
    spec = {"system": "layered", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/layered", "stack": "Struts 1.3"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    result = home.cm("detect")
    assert result.code == 0, result.err
    data = result.json()
    assert data["rejected"] == 0
    # all but /missing.do, and the users page: its own code reads nothing, it only moves on to /report.do
    assert data["map"]["edgesNoEntryReaches"] == 0 and data["map"]["entriesReachingData"] == 4
    g = features.graph(home.root)
    names = {e["name"]: i for i, e in g["entries"].items()}
    users = next(i for n, i in names.items() if n.endswith("/users.do"))
    assert features.transitions(g, [users]) == [names["/report.do"]]
    assert features.closure(g, [names["/report.do"]])[1]
    modules, data_used = features.closure(g, [names["/order/list.do?method=list"]])
    assert set(data_used) == {"db:orders", "db:sessions"}  # the login check in the base class, then the operation
    assert "legacy/layered/src/app/BaseDispatchAction.java#execute" in modules
    assert "legacy/layered/src/app/OrderAction.java#cancel" not in modules


def test_tests_are_explained_and_roots_does_not_ask_about_them(home: Home):
    root = home.root / "legacy" / "layered"
    shutil.copytree(FIXTURES / "struts1-layered", root)
    tests = {"src/test/java/app/OrderDaoTest.java": "package app;\n\npublic class OrderDaoTest {\n"
                                                    "    public void testList() { new OrderDao().findAll(); }\n}\n",
             "tools/Check.java": "package tools;\n\nimport junit.framework.TestCase;\n\npublic class Check extends TestCase {\n"
                                 "    public void testIt() { new app.OrderDao().findAll(); }\n}\n"}
    for rel, text in tests.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    data = load_detect().main(root)
    assert {(x.get("folder") or x["module"], x["line"]) for x in data["explained"]} == {("src/test/java", 1), ("tools/Check.java", 3)}
    assert data["stats"]["tests"] == 2
    spec = {"system": "layered", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/layered", "stack": "Struts 1.3"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    assert home.cm("detect").code == 0
    groups = {r["file"]: r for r in features.roots(features.graph(home.root))["groups"]}
    for rel in tests:
        assert groups["legacy/layered/" + rel]["explained"]["kind"] == "unused"


def war_of(path: Path, files: dict[str, bytes]) -> Path:
    import zipfile
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


def test_class_files_inside_a_war_are_read(tmp_path: Path):
    layered = FIXTURES / "struts1-layered"
    root = tmp_path / "legacy"
    shutil.copytree(layered, root, ignore=shutil.ignore_patterns("classes"))
    classes = {f"WEB-INF/classes/{p.relative_to(layered / 'WEB-INF/classes').as_posix()}": p.read_bytes()
               for p in (layered / "WEB-INF/classes").rglob("*.class")}
    inner = war_of(tmp_path / "inner.war", classes)
    ear = war_of(tmp_path / "orders.ear", {"orders.war": inner.read_bytes(), "META-INF/application.xml": b"<application/>"})
    data = run(root, artifacts=[ear])
    assert data["stats"]["classfiles"] == 14 and data["stats"]["none"] == 0
    assert ("src/app/OrderServiceImpl.java#cancel", "src/app/OrderDao.java#update", "call") in data["pairs"]


def war_with_the_libraries(tmp_path: Path, war: Path) -> Path:
    """The layered Struts project without its class files, and a war whose WEB-INF/lib has the (stand-in) libraries."""
    import subprocess
    stubs = tmp_path / "stubs"
    subprocess.run(["javac", "-J-Duser.language=en", "-nowarn", "-d", str(stubs), *map(str, (FIXTURES / "java-stubs").rglob("*.java"))],
                   check=True, capture_output=True)
    jar = war_of(tmp_path / "stubs.jar", {p.relative_to(stubs).as_posix(): p.read_bytes() for p in stubs.rglob("*.class")})
    war.parent.mkdir(parents=True, exist_ok=True)
    war_of(war, {"WEB-INF/lib/stubs.jar": jar.read_bytes()})
    root = tmp_path / "legacy"
    shutil.copytree(FIXTURES / "struts1-layered", root, ignore=shutil.ignore_patterns("classes"))
    return root


@needs_javac
def test_a_library_inside_a_war_is_unpacked_for_javac_once(tmp_path: Path):
    war = tmp_path / "orders.war"
    root = war_with_the_libraries(tmp_path, war)
    first = run(root, tmp_path / "cache", [war])
    assert first["stats"]["compiled"] == 14 and not first["stats"]["reused"]
    second = run(root, tmp_path / "cache", [war])
    assert second["stats"]["reused"] and second["pairs"] == first["pairs"]


@needs_javac
def test_a_war_in_an_artifacts_folder_is_unpacked_for_javac_too(tmp_path: Path):
    root = war_with_the_libraries(tmp_path, tmp_path / "artifacts" / "orders.war")
    assert run(root, tmp_path / "cache", [tmp_path / "artifacts"])["stats"]["compiled"] == 14


# --- read from the source text (tree-sitter) ---

def test_the_source_text_gives_the_same_map_as_the_class_files(tmp_path: Path, app: dict):
    root = tmp_path / "app"
    shutil.copytree(APP, root, ignore=shutil.ignore_patterns("build"))
    data = run(root)
    assert data["stats"]["parsed"] == 14 and data["stats"]["classfiles"] == 0
    assert data["pairs"] == app["pairs"]
    assert "実行時に決まる箇所" in data["gaptext"]


def test_class_files_and_source_text_mix_file_by_file(tmp_path: Path, app: dict):
    root = tmp_path / "app"
    shutil.copytree(APP, root)
    for name in ("dao/OrderDao", "service/OrderServiceImpl", "web/BaseAction"):  # their class files are missing
        for path in (root / "build/classes/shop").glob(f"{name}*.class"):
            path.unlink()
    data = run(root)
    assert data["stats"]["classfiles"] == 11 and data["stats"]["parsed"] == 3
    assert data["pairs"] == app["pairs"]


def test_the_layered_struts_project_reads_the_same_from_its_text(tmp_path: Path):
    layered = FIXTURES / "struts1-layered"
    root = tmp_path / "layered"
    shutil.copytree(layered, root, ignore=shutil.ignore_patterns("classes"))
    data = run(root)
    assert data["stats"]["parsed"] == data["stats"]["sources"]
    assert data["pairs"] == run(layered)["pairs"]


SOURCES = {
    "Box.java": """package demo;
import java.util.ArrayList;
public class Box extends ArrayList {
    public Object get() { return new Audit().read("SELECT * FROM boxes"); }
    public Object top() { return get(); }
    public Object peek() { return get(size() - 1); }   // ArrayList.get(int), not Box.get()
}
""",
    "Cart.java": """package demo;
import static demo.Tables.CART;
public class Cart {
    private static final String WHERE = " WHERE id = ";
    public Runnable later() {
        return new Runnable() { public void run() { Cart.this.clear(); } };
    }
    public void clear() { new Audit().write("DELETE FROM " + CART + WHERE + 1); }
    public void each(Widget w) { w.clear(); }   // Widget is not known: not guessed
}
""",
    "Tables.java": """package demo;
public interface Tables { String CART = "shop." + "cart_lines"; }
""",
    "Audit.java": """package demo;
public class Audit {
    public Object read(String sql) { return null; }
    public void write(String sql) { }
}
""",
}


def write_sources(root: Path) -> Path:
    for name, text in SOURCES.items():
        (root / "src/demo").mkdir(parents=True, exist_ok=True)
        (root / "src/demo" / name).write_text(text, encoding="utf-8")
    return root


def test_overloads_are_told_apart_by_their_number_of_arguments(tmp_path: Path):
    pairs = run(write_sources(tmp_path / "demo"))["pairs"]
    assert ("src/demo/Box.java#top", "src/demo/Box.java#get", "call") in pairs
    assert ("src/demo/Box.java#peek", "src/demo/Box.java#get", "call") not in pairs


def test_source_text_follows_outer_this_constants_and_static_imports(tmp_path: Path):
    data = run(write_sources(tmp_path / "demo"))
    assert ("src/demo/Cart.java#later", "src/demo/Cart.java#clear", "call") in data["pairs"]
    assert ("src/demo/Cart.java#clear", "db:cart_lines", "write") in data["pairs"]
    assert ("src/demo/Box.java#get", "db:boxes", "read") in data["pairs"]
    assert "受け手の型が分からずつないでいない呼び出しが 1 件" in data["gaptext"] and "src/demo/Cart.java:9 w.clear" in data["gaptext"]


def test_source_text_knows_library_classes_and_what_collections_give_back(tmp_path: Path):
    root = tmp_path / "demo"
    (root / "src/demo").mkdir(parents=True)
    (root / "src/demo/Order.java").write_text("package demo;\npublic class Order {\n    public String getName() { return null; }\n"
                                              "    public String getProperty(String key) { return key; }\n    public boolean isEmpty() { return true; }\n}\n",
                                              encoding="utf-8")
    (root / "src/demo/sub").mkdir()
    (root / "src/demo/sub/Util.java").write_text("package demo.sub;\npublic class Util { public static void go() { } }\n", encoding="utf-8")
    (root / "src/demo/Report.java").write_text("""package demo;
import java.util.*;
public class Report {
    void list(List<Order> orders) { orders.get(0).getName(); }
    void each(List<Order> orders) { Iterator<Order> it = orders.iterator(); it.next().getName(); }
    void map(Map<String, ? extends Order> byId) { byId.get("a").getProperty("b"); }
    void entries(Map<String, Order> byId) { for (Map.Entry<String, Order> e : byId.entrySet()) { e.getValue().getName(); } }
    void named() { demo.sub.Util.go(); }   // the program's class by its full name
    void library() { Properties props = new Properties(); props.getProperty("x"); props.stringPropertyNames().isEmpty();
                     java.text.DateFormat.getDateInstance().getCalendar().isEmpty(); Locale.ROOT.getName(); helper.getName(); }
}
""", encoding="utf-8")
    data = run(root)
    for method, target in (("list", "getName"), ("each", "getName"), ("map", "getProperty"), ("entries", "getName")):
        assert (f"src/demo/Report.java#{method}", f"src/demo/Order.java#{target}", "call") in data["pairs"], method
    assert ("src/demo/Report.java#named", "src/demo/sub/Util.java#go", "call") in data["pairs"]
    assert not any(f == "src/demo/Report.java#library" and t.startswith("src/demo/Order") for f, t, _ in data["pairs"])
    # java.util.Properties and what its methods give back are the library's; only the call on a name nothing declares is unknown
    assert "受け手の型が分からずつないでいない呼び出しが 1 件あります（例: src/demo/Report.java:10 helper.getName）" in data["gaptext"]


def test_a_call_on_a_subclass_reaches_the_subclass_then_the_code_it_inherits(tmp_path: Path):
    """``orderDao.find()`` runs AbstractDao's code for an OrderDao: the map goes through OrderDao's own ID for it, so
    OrderDao's file (and its constructor, which says which table) is reached. A call on the base type does not."""
    root = tmp_path / "demo"
    files = {
        "AbstractDao.java": """package demo;
public abstract class AbstractDao<T> {
    private final String table;
    protected AbstractDao(String table) { this.table = table; }
    public T find(int id) { return null; }
    public static void flush() { }
}
""",
        "OrderDao.java": """package demo;
public class OrderDao extends AbstractDao<Object> {
    public OrderDao() { super(Tables.name("orders")); }
}
""",
        "Tables.java": "package demo;\npublic class Tables { public static String name(String t) { return t; } }\n",
        "Report.java": """package demo;
public class Report {
    void one(OrderDao orders) { orders.find(1); OrderDao.flush(); }
    void any(AbstractDao<?> dao) { dao.find(1); }
}
""",
    }
    for name, text in files.items():
        (root / "src/demo").mkdir(parents=True, exist_ok=True)
        (root / "src/demo" / name).write_text(text, encoding="utf-8")
    pairs = run(root)["pairs"]
    report, order, base = "src/demo/Report.java", "src/demo/OrderDao.java", "src/demo/AbstractDao.java"
    assert (report + "#one", order + "#find", "call") in pairs and (order + "#find", base + "#find", "inherit") in pairs
    assert (report + "#one", base + "#find", "call") not in pairs
    assert (report + "#one", base + "#flush", "call") in pairs  # a static method is not the object's
    assert (order, order + "#OrderDao", "call") in pairs and (order + "#OrderDao", "src/demo/Tables.java#name", "call") in pairs
    assert (report + "#any", base + "#find", "call") in pairs and (report + "#any", order + "#find", "call") not in pairs


def test_code_many_call_through_subclasses_is_a_hotspot_where_it_is_written(home: Home):
    root = home.root / "legacy" / "demo" / "src" / "demo"
    root.mkdir(parents=True)
    (root / "AbstractDao.java").write_text("package demo;\npublic abstract class AbstractDao {\n"
                                           "    public Object find(int id) { return null; }\n}\n", encoding="utf-8")
    for name in ("OrderDao", "ItemDao", "UserDao", "PayDao"):  # each has its own ID for find, to the same code
        (root / f"{name}.java").write_text(f"package demo;\npublic class {name} extends AbstractDao {{ }}\n", encoding="utf-8")
    (root / "Report.java").write_text("package demo;\npublic class Report {\n    void a(OrderDao d) { d.find(1); }\n"
                                      "    void b(OrderDao d) { d.find(2); }\n}\n", encoding="utf-8")
    spec = {"system": "demo", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/demo", "stack": "Java"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    assert home.cm("detect").code == 0
    hotspots = {h["module"]: h["dependents"] for h in home.cm("assess").json()["hotspots"]}
    base = "legacy/demo/src/demo/AbstractDao.java"
    assert hotspots[base + "#find"] == 2  # its two callers, not the four classes that inherit it
    assert hotspots[base + "#AbstractDao"] == 4  # each constructor calls super()
    assert not any(m.endswith("Dao.java#find") and not m.startswith(base) for m in hotspots)


def test_without_tree_sitter_the_pack_runs_the_reader_through_uv(tmp_path: Path, monkeypatch):
    if shutil.which("uv") is None:
        pytest.skip("uv がありません")
    detect = load_detect()
    monkeypatch.setattr(detect.sourcemap, "available", lambda: False)
    data = detect.main(write_sources(tmp_path / "demo"))
    assert data["stats"]["parsed"] == 4, data["gaps"]
    assert {"from": "src/demo/Cart.java#clear", "to": "db:cart_lines", "kind": "write", "ops": ["delete"]} in data["edges"]


def test_without_tree_sitter_or_uv_the_files_are_a_gap(tmp_path: Path, monkeypatch):
    detect = load_detect()
    monkeypatch.setattr(detect.sourcemap, "available", lambda: False)
    monkeypatch.setattr(detect.shutil, "which", lambda name: None)
    data = detect.main(write_sources(tmp_path / "demo"))
    assert data["stats"]["none"] == 4 and data["edges"] == []
    assert any("pip install tree-sitter tree-sitter-java" in g for g in data["gaps"])


# --- JSP pages: read as the class a container makes of them ---

WEBAPP = {
    "src/shop/OrderDao.java": """package shop;
import java.util.List;
public class OrderDao {
    public List<Order> findAll() { return query("SELECT * FROM orders"); }
    public void cancel(int id) { query("UPDATE orders SET status = 'C' WHERE id = " + id); }
    private List<Order> query(String sql) { return null; }
}
""",
    "src/shop/Order.java": """package shop;
public class Order {
    public String getName() { return null; }
    public String getOwner() { return null; }
}
""",
    "src/shop/Audit.java": """package shop;
public class Audit {
    public static void log(String what) { }
    public static String label(String key) { return key; }
}
""",
    "src/shop/Labels.java": "package shop;\npublic class Labels { public static String title() { return null; } }\n",
    "src/shop/Session.java": "package shop;\npublic class Session { public boolean check() { return true; } }\n",
    "src/shop/tags/LoginTag.java": """package shop.tags;
import javax.servlet.jsp.tagext.TagSupport;
public class LoginTag extends TagSupport {
    public int doStartTag() { new shop.Session().check(); return SKIP_BODY; }
}
""",
    "src/shop/tags/UserTag.java": "package shop.tags;\npublic class UserTag { }\n",
    "web/WEB-INF/web.xml": """<web-app><jsp-config><taglib>
  <taglib-uri>/shop-tags</taglib-uri><taglib-location>/WEB-INF/shop.tld</taglib-location>
</taglib></jsp-config></web-app>
""",
    "web/WEB-INF/shop.tld": """<taglib><short-name>s</short-name>
  <!-- <tag><name>login</name><tag-class>shop.Wrong</tag-class></tag> -->
  <tag><name>login</name><tag-class>shop.tags.LoginTag</tag-class>
    <attribute><name>role</name></attribute></tag>
  <tag><name>user</name><tag-class>shop.tags.UserTag</tag-class>
    <variable><name-given>current</name-given><variable-class>shop.Order</variable-class><scope>AT_BEGIN</scope></variable></tag>
</taglib>
""",
    "web/orders/list.jsp": """<%@ page import="shop.*, java.util.List" %>
<%@ taglib uri="/shop-tags" prefix="s" %>
<%@ taglib uri="http://struts.apache.org/tags-logic" prefix="logic" %>
<%@ taglib uri="http://struts.apache.org/tags-html" prefix="html" %>
<%@ include file="/common/header.jspf" %>
<s:login role="clerk"/>
<%! private String title() { return Labels.title(); } %>
<%
  OrderDao dao = new OrderDao();
  List<Order> orders = dao.findAll(); // all of them %><h1><%= title() %></h1>
<logic:iterate id="order" name="orders" type="shop.Order">
  <input value="<%= order.getName() %>">
</logic:iterate>
<s:user/><%= current.getOwner() %>
<% if (request.getParameter("cancel") != null) { dao.cancel(Integer.parseInt(request.getParameter("id"))); } %>
<html:text property="note" value="<%= Audit.label(\\"note\\") %>"/>
<%@ include file="missing.jspf" %>
""",
    "web/common/header.jspf": """<%@ page import="shop.Audit" %>
<% Audit.log("header"); helper.findAll(); %>
""",
    "web/WEB-INF/tags/box.tag": "<%@ tag body-content=\"scriptless\" %><jsp:doBody/>\n",
    "target/shop/orders/list.jsp": "<% new shop.OrderDao().findAll(); %>\n",  # the build's copy
}


def write_webapp(root: Path) -> Path:
    for rel, text in WEBAPP.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return root


def test_a_page_calls_the_program_from_its_scripts_its_includes_and_its_tags(tmp_path: Path):
    data = run(write_webapp(tmp_path / "shop"))
    page, pairs = "web/orders/list.jsp", data["pairs"]
    assert data["stats"]["pages"] == 2 and data["stats"]["pagesCalling"] == 2  # not the build's copy
    for target in ("src/shop/OrderDao.java#OrderDao", "src/shop/OrderDao.java#findAll", "src/shop/OrderDao.java#cancel",
                   "src/shop/Audit.java#log",            # from the fragment it includes
                   "src/shop/Order.java#getName",        # on the variable a Struts tag declares (id, type)
                   "src/shop/Order.java#getOwner",       # on the variable the TLD gives a tag of the component
                   "src/shop/Audit.java#label",          # an expression in a tag's attribute, its quotes escaped
                   "src/shop/tags/LoginTag.java#doStartTag", page + "#title"):  # after a scriptlet ending in a comment
        assert (page, target, "call") in pairs, target
    assert (page + "#title", "src/shop/Labels.java#title", "call") in pairs
    assert ("src/shop/tags/LoginTag.java#doStartTag", "src/shop/Session.java#check", "call") in pairs
    assert ("src/shop/OrderDao.java#findAll", "db:orders", "read") in pairs
    assert ("web/common/header.jspf", "src/shop/Audit.java#log", "call") in pairs
    assert not any(t.startswith("src/shop/Wrong") for _, t, _ in pairs)
    gaps = data["gaptext"]
    assert "受け手の型が分からずつないでいない呼び出しが 1 件あります（例: web/common/header.jspf:2 helper.findAll）" in gaps
    assert "静的な include 先が見つからない箇所が 1 件" in gaps and "web/orders/list.jsp:17 missing.jspf" in gaps
    assert "タグファイル 1 件は読んでいません（例: web/WEB-INF/tags/box.tag）" in gaps


def test_a_page_entry_reaches_the_data_its_scripts_use(home: Home):
    write_webapp(home.root / "legacy" / "shop")
    spec = {"system": "shop", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/shop", "stack": "Java EE / JSP"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    assert home.cm("detect").code == 0
    g = features.graph(home.root)
    page = next(i for i, e in g["entries"].items() if e["module"] == "legacy/shop/web/orders/list.jsp")
    modules, data_used = features.closure(g, [page])
    assert data_used == ["db:orders"] and "legacy/shop/src/shop/tags/LoginTag.java#doStartTag" in modules


def test_doctor_says_how_the_sources_will_be_read_and_which_artifacts_are_missing(home: Home):
    shutil.copytree(FIXTURES / "struts1-layered", home.root / "legacy" / "layered")
    spec = {"system": "layered", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/layered",
                                                              "stack": "Struts 1.3", "artifacts": ["libs/server.jar"]}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    checks = {c["id"]: c for c in home.cm("doctor").json()["checks"]}
    assert checks["pack-java-javac"]["level"] == "ok" and "CM_JAVAC=none" in checks["pack-java-javac"]["text"]
    assert checks["pack-java-tree-sitter"]["level"] == "ok" and "tree-sitter" in checks["pack-java-tree-sitter"]["text"]
    assert checks["old-artifacts"]["level"] == "warn" and "libs/server.jar" in checks["old-artifacts"]["text"]


def test_a_command_dispatcher_is_named_because_the_map_joins_every_caller_to_every_branch():
    detect = load_detect()
    cases = "\n".join(f"            case K{i}: return op{i}(c);" for i in range(9))
    bean = ("class Bean {\n    Object invoke(Command command) throws Exception {\n"
            f"        switch (command.getCommand()) {{\n{cases}\n            default: {{ return null; }}\n        }}\n    }}\n}}\n")
    small = "class Small {\n    Object run(Command c) {\n        switch (c.getKind()) { case A: return a(); case B: return b(); }\n    }\n}\n"
    local = ("class Local {\n    Object run(Object x) {\n        Command c = make(x);\n"
             f"        switch (c.getCommand()) {{\n{cases}\n        }}\n    }}\n}}\n")

    class Files:
        files = {"Bean.java": {"text": bean}, "Small.java": {"text": small}, "Local.java": {"text": local}}

    edges = [(f"D{i}.java#get", f"{name}.java#{m}", "call") for i in range(3) for name, m in (("Bean", "invoke"), ("Small", "run"), ("Local", "run"))]
    gaps = detect.command_switches(Files, edges)
    assert len(gaps) == 1 and gaps[0].startswith("注意: Bean.java:3 invoke は command.getCommand() の値で 9 通り")
    assert detect.command_switches(Files, edges[:2]) == []  # fewer callers: nothing to say


def test_sql_that_is_only_a_sentence_an_alias_or_an_entity_is_read_for_what_it_is():
    """A log message that starts with an SQL word names no table; a piece known only when it runs leaves its alias
    behind, which is not a table; a query of entities names the entity's table (@Table, a mapping file)."""
    import sqltables

    java = {"A.java": '@Entity\n@Table(name = "allergies")\npublic class Allergy {}',
            "B.java": '@javax.persistence.Entity(name = "Bill")\npublic class Billing {}',
            "C.java": "@Entity public class Drug {}"}
    hbm = {"x/Note.hbm.xml": '<hibernate-mapping><class name="org.x.CaseNote" table="casemgmt_note"></class></hibernate-mapping>'}
    ents = sqltables.entities(java, hbm)
    assert ents == {"Allergy": "allergies", "Billing": "bill", "Bill": "bill", "Drug": "drug", "CaseNote": "casemgmt_note"}
    assert sqltables.tables(["delete failed"]) == sqltables.tables(["update password"]) == []
    assert sqltables.tables(["Call Message.Parse for message # "]) == []  # a log message, not a procedure call
    assert sqltables.tables(["{call update_stock(?, ?)}"]) == [("update_stock", "write", "call")]
    assert sqltables.tables(["select x from ", "?", " x where x.demographicNo=?1"]) == []
    assert sqltables.tables(["select x from Allergy x where x.id = ?1"], ents) == [("allergies", "read", "select")]
    assert sqltables.tables(["UPDATE ", "Bill", " b SET b.unit = :u"], ents) == [("bill", "write", "update")]
    assert sqltables.tables(["select n from CaseNote n join n.issues i"], ents) == [("casemgmt_note", "read", "select")]
    assert sqltables.tables(["select a.id from appointment a, provider p where a.p = p.p"]) == [
        ("appointment", "read", "select"), ("provider", "read", "select")]
    assert sqltables.tables(["update demographic set name = ? where id = ?"]) == [("demographic", "write", "update")]


def test_an_alias_is_told_from_the_table_it_stands_for_and_an_entity_s_annotations_come_in_any_order():
    import sqltables

    read, update = [("orders", "read", "select")], [("orders", "write", "update")]
    for sql in ("SELECT * FROM ORDERS orders WHERE orders.id = ?", "select * from app.Orders ORDERS", "select o from Orders orders join orders.items i"):
        assert sqltables.tables([sql]) == read, sql  # a table with its own name for an alias
    assert sqltables.tables(["UPDATE ORDERS orders SET x = 1"]) == update
    assert sqltables.tables(["UPDATE o SET o.x = 1 FROM orders o"]) == read + update  # what is written is the alias's table
    assert sqltables.tables(["with t as (select * from orders) select * from t"]) == read  # a query's name is no table
    java = {"A.java": 'import x.Y;\n@Table(name = "T_ORDER", uniqueConstraints = {@UniqueConstraint(columnNames = {"a"})})\n@Entity\npublic class Order {}\n'
                      '@Entity\nclass Line { int a; }\n@Table(name = "T_NOTE")\n@Entity(name = "Note")\nclass OrderNote {}'}
    assert sqltables.entities(java, {}) == {"Order": "t_order", "Line": "line", "OrderNote": "t_note", "Note": "t_note"}
