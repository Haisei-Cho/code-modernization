"""The Java EE detector: the entries the containers run (servlets, pages, beans, services, jobs, batches), the
interceptors around requests, and the EJB interfaces joined to their beans."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from conftest import Home

ROOT = Path(__file__).resolve().parents[1]

WEB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<web-app>
  <context-param><param-name>resteasy.servlet.mapping.prefix</param-name><param-value>/api</param-value></context-param>
  <filter><filter-name>auth</filter-name><filter-class>app.AuthFilter</filter-class></filter>
  <filter-mapping><filter-name>auth</filter-name><url-pattern>/secure/*</url-pattern></filter-mapping>
  <filter-mapping><filter-name>auth</filter-name><servlet-name>download</servlet-name></filter-mapping>
  <filter><filter-name>gzip</filter-name><filter-class>com.vendor.GzipFilter</filter-class></filter>
  <filter-mapping><filter-name>gzip</filter-name><url-pattern>/*</url-pattern></filter-mapping>
  <listener><listener-class>app.StartupListener</listener-class></listener>
  <servlet><servlet-name>download</servlet-name><servlet-class>app.DownloadServlet</servlet-class><load-on-startup>1</load-on-startup></servlet>
  <servlet-mapping><servlet-name>download</servlet-name><url-pattern>/download</url-pattern></servlet-mapping>
  <servlet><servlet-name>action</servlet-name><servlet-class>org.apache.struts.action.ActionServlet</servlet-class></servlet>
  <servlet-mapping><servlet-name>action</servlet-name><url-pattern>*.do</url-pattern></servlet-mapping>
  <servlet><servlet-name>charts</servlet-name><servlet-class>com.vendor.ChartServlet</servlet-class></servlet>
  <servlet-mapping><servlet-name>charts</servlet-name><url-pattern>/charts/*</url-pattern></servlet-mapping>
  <servlet><servlet-name>rest</servlet-name><servlet-class>org.jboss.resteasy.plugins.server.servlet.HttpServletDispatcher</servlet-class></servlet>
  <servlet-mapping><servlet-name>rest</servlet-name><url-pattern>/api/*</url-pattern></servlet-mapping>
  <welcome-file-list><welcome-file>index.jsp</welcome-file></welcome-file-list>
</web-app>
"""

EJB_JAR = """<?xml version="1.0"?>
<ejb-jar>
  <enterprise-beans>
    <session>
      <ejb-name>Order</ejb-name>
      <home>app.OrderHome</home>
      <remote>app.OrderRemote</remote>
      <ejb-class>app.OrderBean</ejb-class>
    </session>
    <message-driven>
      <ejb-name>Queue</ejb-name>
      <ejb-class>app.QueueBean</ejb-class>
    </message-driven>
  </enterprise-beans>
</ejb-jar>
"""

FILES = {
    "web/WEB-INF/web.xml": WEB_XML,
    "src/META-INF/ejb-jar.xml": EJB_JAR,
    "src/app/BaseServlet.java": "package app;\n\npublic abstract class BaseServlet extends javax.servlet.http.HttpServlet {\n"
                                "    protected void doGet(Object req, Object res) { handle(req); }\n    abstract void handle(Object req);\n}\n",
    "src/app/DownloadServlet.java": "package app;\n\npublic class DownloadServlet extends BaseServlet {\n"
                                    "    void handle(Object req) { }\n    protected void doPost(Object req, Object res) { handle(req); }\n}\n",
    "src/app/AuthFilter.java": "package app;\n\npublic class AuthFilter implements javax.servlet.Filter {\n"
                               "    public void doFilter(Object a, Object b, Object c) { check(); }\n    void check() { }\n}\n",
    "src/app/StartupListener.java": "package app;\n\npublic class StartupListener implements javax.servlet.ServletContextListener {\n"
                                     "    public void contextInitialized(Object e) { }\n}\n",
    "src/app/OrderRemote.java": "package app;\n\npublic interface OrderRemote extends javax.ejb.EJBObject {\n"
                                "    void cancel(String id) throws java.rmi.RemoteException;\n"
                                "    String status(String id) throws java.rmi.RemoteException;\n}\n",
    "src/app/OrderHome.java": "package app;\n\npublic interface OrderHome extends javax.ejb.EJBHome {\n"
                              "    OrderRemote create() throws Exception;\n}\n",
    "src/app/OrderBean.java": "package app;\n\npublic class OrderBean implements javax.ejb.SessionBean {\n"
                              "    public void ejbCreate() { }\n    public void cancel(String id) { if (id != null) { log(\"{\"); } }\n"
                              "    public String status(String id) { return \"x\"; }\n    private void log(String s) { }\n}\n",
    "src/app/QueueBean.java": "package app;\n\npublic class QueueBean implements javax.ejb.MessageDrivenBean, javax.jms.MessageListener {\n"
                              "    public void onMessage(javax.jms.Message m) { }\n}\n",
    "src/app/rest/ItemApi.java": "package app.rest;\n\nimport javax.ws.rs.*;\n\n@Path(\"items\")\npublic interface ItemApi {\n"
                                 "    @GET\n    @Path(\"{id}\")\n    @Produces({\"application/json\"})\n    String get(@PathParam(\"id\") String id);\n\n"
                                 "    @POST\n    void add(String body);\n}\n",
    "src/app/rest/ItemApiImpl.java": "package app.rest;\n\npublic class ItemApiImpl implements ItemApi {\n"
                                     "    public String get(String id) { return id; }\n    public void add(String body) { }\n}\n",
    "src/app/NightlyJob.java": "package app;\n\nimport org.quartz.*;\n\npublic class NightlyJob implements Job {\n"
                               "    public void execute(JobExecutionContext c) { }\n}\n",
    "src/app/Export.java": "package app;\n\npublic class Export {\n    public static void main(String[] args) { }\n}\n",
    "src/app/Scratch.java": "package app;\n\npublic class Scratch {\n    public static void main(String[] args) { }\n}\n",
    "scripts/export.sh": "#!/bin/sh\njava -cp app.jar app.Export \"$@\"\n",
    "web/index.jsp": "<html>top</html>\n",
    "web/search.jsp": "<%@ include file=\"/parts/header.jspf\" %>\n<jsp:include page=\"result.jsp\"/>\n",
    "web/result.jsp": "<html>result</html>\n",
    "web/parts/header.jspf": "<b>h</b>\n",
    "web/order.jsp": "<html>shown after the action</html>\n",
    "web/WEB-INF/struts-config.xml": "<struts-config><action path=\"/order\" forward=\"/order.jsp\"/>"
                                     "<action path=\"/m/show\" forward=\"/view.jsp\"/>"
                                     "<action path=\"/edit\" forward=\"/sub/edit.jsp\"/></struts-config>\n",
    "web/WEB-INF/views/hidden.jsp": "<html>never requested directly</html>\n",
    "web/m/view.jsp": "<html>the view of a Struts module: its paths start at the module</html>\n",
    "web/sub/edit.jsp": "<html>the view of /edit</html>\n",
    "web/other/edit.jsp": "<html>another page with the same name</html>\n",
    "web/admin/unlock.jsp": "<html>opened from a menu</html>\n",
    "tools/check-report.xml": "<report><v>src/web/admin/unlock.jsp:12 new Vector()</v><v>/web/other/edit.jsp</v></report>\n",
}


def load_detector():
    spec = importlib.util.spec_from_file_location("javaee_detect", ROOT / "plugin/skills/pack-javaee/scripts/detect.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write(root: Path) -> None:
    for rel, content in FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")


@pytest.fixture(scope="module")
def found(tmp_path_factory) -> dict:
    root = tmp_path_factory.mktemp("javaee")
    write(root)
    data = load_detector().main(root)
    data["by"] = {e["module"]: e for e in data["entries"]}
    data["pairs"] = {(e["from"], e["to"], e["kind"]) for e in data["edges"]}
    data["gaptext"] = "\n".join(data["gaps"])
    return data


def test_a_servlet_of_the_program_is_an_entry_dispatching_to_what_it_and_its_base_class_write(found: dict):
    servlet = found["by"]["web/WEB-INF/web.xml#download"]
    assert servlet["name"] == "/download" and servlet["url"] == "/download" and servlet["details"]["kind"] == "servlet"
    assert {("web/WEB-INF/web.xml#download", t, "dispatch") for t in (
        "src/app/DownloadServlet.java#doPost", "src/app/DownloadServlet.java#doGet", "src/app/BaseServlet.java#doGet")} <= found["pairs"]


def test_library_servlets_are_gaps_and_other_packs_front_controllers_are_left_alone(found: dict):
    assert "com.vendor.ChartServlet" in found["gaptext"]
    assert "ActionServlet" not in found["gaptext"] and not any("action" in m for m in found["by"])


def test_filters_and_listeners_are_interceptors_with_the_urls_they_apply_to(found: dict):
    by = {i["name"]: i for i in found["interceptors"]}
    assert by["フィルター auth"]["module"] == "src/app/AuthFilter.java#doFilter"
    assert by["フィルター auth"]["urls"] == ["/download", "/secure/*"]  # a mapping by servlet name takes that servlet's URLs
    assert by["リスナー StartupListener"]["urls"] == ["/*"] and by["リスナー StartupListener"]["module"] == "src/app/StartupListener.java"
    assert "com.vendor.GzipFilter" in found["gaptext"]


def test_an_ejb_2_interface_is_joined_to_its_bean_and_a_message_bean_is_an_entry(found: dict):
    assert ("src/app/OrderRemote.java#cancel", "src/app/OrderBean.java#cancel", "dispatch") in found["pairs"]
    assert ("src/app/OrderRemote.java#status", "src/app/OrderBean.java#status", "dispatch") in found["pairs"]
    assert ("src/app/OrderHome.java#create", "src/app/OrderBean.java#ejbCreate", "dispatch") in found["pairs"]
    assert found["by"]["src/app/QueueBean.java#onMessage"]["details"]["kind"] == "message"


def test_rest_methods_declared_on_an_interface_are_entries_of_the_class_that_implements_it(found: dict):
    get = found["by"]["src/app/rest/ItemApiImpl.java#get"]
    assert get["name"] == "/api/items/{id} (GET)" and get["url"] == "/api/items/{id}" and get["group"] == "/api/items"
    assert found["by"]["src/app/rest/ItemApiImpl.java#add"]["name"] == "/api/items (POST)"


def test_jobs_and_the_batches_a_script_starts_are_entries_and_other_main_methods_are_not(found: dict):
    assert found["by"]["src/app/NightlyJob.java#execute"]["details"]["kind"] == "job"
    batch = found["by"]["src/app/Export.java#main"]
    assert batch["path"] == "scripts/export.sh" and batch["line"] == 2
    assert "src/app/Scratch.java#main" not in found["by"]


def test_pages_requested_directly_are_entries_and_views_and_parts_are_not(found: dict):
    pages = sorted(e["name"] for e in found["entries"] if e["details"]["kind"] == "page")
    # result.jsp is included, order.jsp and sub/edit.jsp are actions' views, m/view.jsp the module's view, hidden.jsp is in WEB-INF;
    # only a tool's report names unlock.jsp, and other/edit.jsp has the name of a view, not its path
    assert pages == ["/admin/unlock.jsp", "/index.jsp", "/other/edit.jsp", "/search.jsp"]
    struts = "web/WEB-INF/struts-config.xml"
    assert {v["name"]: v["namedIn"] for v in found["views"]} == {
        "/m/view.jsp": struts, "/order.jsp": struts, "/sub/edit.jsp": struts, "/result.jsp": "web/search.jsp"}
    assert found["stats"]["views"] == 4


def test_a_page_is_a_view_only_where_its_path_is_named():
    named = load_detector().views_named
    openable = {"web/a/x.jsp": ("web/", "a/x.jsp"), "web/b/x.jsp": ("web/", "b/x.jsp"), "web/y.jsp": ("web/", "y.jsp")}
    assert named([("web/a/list.jsp", True, "x.jsp")], ["web/"], openable) == {"web/a/x.jsp": "web/a/list.jsp"}  # from its folder
    assert named([("web/b/list.jsp", True, "/y.jsp")], ["web/"], openable) == {"web/y.jsp": "web/b/list.jsp"}   # from the web root
    assert named([("src/A.java", False, "../b/x.jsp")], ["web/"], openable) == {"web/b/x.jsp": "src/A.java"}
    assert set(named([("src/A.java", False, "x.jsp")], ["web/"], openable)) == {"web/a/x.jsp", "web/b/x.jsp"}  # a bare name: anywhere
    assert set(named([("cfg.xml", False, "/y.jsp")], ["web/"], openable)) == {"web/y.jsp"}
    assert set(named([("cfg.xml", False, "/x.jsp")], ["web/"], openable)) == {"web/a/x.jsp", "web/b/x.jsp"}  # below a module
    assert named([("pom.xml", False, "web/a/x.jsp"), ("pom.xml", False, "src/main/webapp/y.jsp")], ["web/"], openable) == {}


def test_braces_in_strings_and_annotations_do_not_hide_methods(found: dict):
    impl = load_detector().Source("x/OrderBean.java", FILES["src/app/OrderBean.java"])
    assert [m for m, _, _ in impl.methods()] == ["ejbCreate", "cancel", "status", "log"]


def test_the_evidence_is_accepted_and_interceptors_join_the_entries_they_apply_to(home: Home):
    from cm import features

    write(home.root / "legacy" / "app")
    spec = {"system": "s", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/app", "stack": "Java EE"}]}
    assert home.cm("init", "--file", "-", stdin=json.dumps(spec)).code == 0
    result = home.cm("detect")
    assert result.code == 0, result.err
    saved = home.read("analysis/evidence/detect-old-javaee.json")
    assert saved["rejected"] == [] and len(saved["interceptors"]) == 2
    g = features.graph(home.root)
    servlet = next(i for i, e in g["entries"].items() if e["module"].endswith("web.xml#download"))
    reached = features.closure(g, [servlet])[0]
    assert "legacy/app/src/app/AuthFilter.java#doFilter" in reached and "legacy/app/src/app/StartupListener.java" in reached
    assert home.cm("features", "derive").code == 0
    rest = [f for f in home.read("analysis/features.json")["features"] if f["name"] == "/api/items"]
    assert len(rest) == 1 and len(rest[0]["entries"]) == 2  # one resource, one proposal


def test_an_interceptor_of_one_web_application_does_not_run_for_another_s_entries(home: Home):
    from cm import features

    write(home.root / "legacy" / "app")
    other = home.root / "legacy" / "app" / "admin" / "WEB-INF" / "web.xml"
    other.parent.mkdir(parents=True)
    other.write_text('<web-app><servlet><servlet-name>tools</servlet-name><servlet-class>app.DownloadServlet</servlet-class></servlet>'
                     '<servlet-mapping><servlet-name>tools</servlet-name><url-pattern>/secure/tools</url-pattern></servlet-mapping></web-app>\n',
                     encoding="utf-8")
    spec = {"system": "s", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/app", "stack": "Java EE"}]}
    home.cm("init", "--file", "-", stdin=json.dumps(spec))
    assert home.cm("detect").code == 0
    g = features.graph(home.root)
    by = {e["module"].rsplit("/", 3)[-3]: i for i, e in g["entries"].items() if e["module"].endswith(("#download", "#tools"))}
    assert "legacy/app/src/app/AuthFilter.java#doFilter" in features.closure(g, [by["web"]])[0]
    assert "legacy/app/src/app/AuthFilter.java#doFilter" not in features.closure(g, [by["admin"]])[0]  # /secure/* of the other application
    rest = next(i for i, e in g["entries"].items() if e["module"].endswith("ItemApiImpl.java#get"))
    assert "legacy/app/src/app/StartupListener.java" in features.closure(g, [rest])[0]  # no application known: every /* applies
