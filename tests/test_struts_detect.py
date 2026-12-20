"""The Struts 1 detector on a layered project: nested action paths, modules, Spring-managed Actions, Tiles and JSP includes."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from conftest import Home

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "struts1-layered"
CFG, ADMIN, TILES = "WEB-INF/struts-config.xml", "WEB-INF/struts-config-admin.xml", "WEB-INF/tiles-defs.xml"


@pytest.fixture(scope="module")
def found() -> dict:
    spec = importlib.util.spec_from_file_location("struts1_detect", ROOT / "plugin/skills/pack-struts1/scripts/detect.py")
    detect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(detect)
    data = detect.main(FIXTURE)
    data["pairs"] = {(e["from"], e["to"], e["kind"]) for e in data["edges"]}
    data["gaptext"] = "\n".join(data["gaps"])
    return data


def test_a_forward_to_a_nested_action_path_is_found(found: dict):
    assert (f"{CFG}#/order/list.cancel", f"{CFG}#/order/edit", "forward") in found["pairs"]
    assert "action が見つかりません" not in found["gaptext"]


def test_a_forward_that_names_the_dispatch_method_reaches_that_method_only(found: dict):
    assert (f"{CFG}#/order/edit", f"{CFG}#/order/list.list", "forward") in found["pairs"]
    assert (f"{CFG}#/order/edit", f"{CFG}#/order/list.cancel", "forward") not in found["pairs"]


def test_an_action_behind_spring_is_the_bean_named_after_its_path(found: dict):
    assert (f"{CFG}#/report", "src/app/ReportAction.java#execute", "dispatch") in found["pairs"]
    # DelegatingRequestProcessor: the bean (through its parent) wins over the type in struts-config
    assert (f"{ADMIN}#/users", "src/app/AdminUserAction.java#execute", "dispatch") in found["pairs"]
    assert not any(e[1] == "src/app/UserAction.java" for e in found["pairs"])
    assert "Spring の bean /missing" in found["gaptext"]
    assert "DelegatingActionProxy のソースが見つかりません" not in found["gaptext"]


def test_a_page_is_looked_up_in_the_module_folder_then_the_web_root(found: dict):
    assert (f"{ADMIN}#/users", "admin/index.jsp", "render") in found["pairs"]
    assert (f"{CFG}#/report", "index.jsp", "render") in found["pairs"]
    assert (f"{ADMIN}#/users", f"{CFG}#/report", "forward") in found["pairs"]  # module="" forwards to the default module
    assert "一意に特定できません" not in found["gaptext"]


def test_a_tiles_definition_renders_its_parent_and_its_parts(found: dict):
    for edge in [(f"{CFG}#/order/edit", f"{TILES}#page.order.edit", "render"),
                 (f"{TILES}#page.order.edit", f"{TILES}#layout.main", "render"),
                 (f"{TILES}#page.order.edit", "pages/order/edit.jsp", "render"),
                 (f"{TILES}#layout.main", "pages/layout.jsp", "render"),
                 (f"{TILES}#layout.main", "pages/common/header.jsp", "render")]:
        assert edge in found["pairs"]


def test_jsp_includes_are_edges_and_the_ones_decided_at_run_time_or_missing_are_gaps(found: dict):
    assert ("pages/order/list.jsp", "pages/common/header.jsp", "include") in found["pairs"]
    assert ("pages/order/list.jsp", "pages/order/footer.jsp", "include") in found["pairs"]  # relative to the page
    assert "pages/order/list.jsp: 読み込む JSP が実行時に決まる include が 1 件" in found["gaptext"]
    assert "pages/order/edit.jsp:1 include 先 /pages/common/gone.jsp が見つかりません" in found["gaptext"]


def test_every_edge_the_detector_writes_passes_the_runtime_checks(home: Home):
    shutil.copytree(FIXTURE, home.root / "legacy" / "layered")
    spec = {"system": "layered", "goal": "g", "components": [{"id": "old", "side": "legacy", "path": "legacy/layered", "stack": "Struts 1.3"}]}
    home.cm("init", "--file", "-", stdin=json.dumps(spec))
    result = home.cm("detect")
    assert result.code == 0
    data = result.json()
    assert data["rejected"] == 0 and data["entries"] == 6
    assert data["map"]["edgesNoEntryReaches"] == 0


def test_a_dispatch_action_behind_a_base_class_of_the_program_is_still_split_by_method(found: dict):
    """OrderAction extends BaseDispatchAction (in the source) extends DispatchAction: one entry per method, and each
    runs the base class's execute() (the login check) before the method."""
    assert (f"{CFG}#/order/list.list", "src/app/OrderAction.java#list", "dispatch") in found["pairs"]
    assert (f"{CFG}#/order/list.list", "src/app/OrderAction.java#execute", "dispatch") in found["pairs"]
    assert "標準の DispatchAction ではありません" not in found["gaptext"]


def test_unspecified_is_an_entry_for_the_url_without_an_operation(tmp_path: Path):
    """unspecified() runs when the request names no operation; it may be written in a base class of the program."""
    shutil.copytree(Path(__file__).parent / "fixtures" / "struts1", tmp_path / "app")
    action = tmp_path / "app/src/app/OrderAction.java"
    action.write_text(action.read_text(encoding="utf-8").replace("extends DispatchAction", "extends BaseAction"), encoding="utf-8")
    (tmp_path / "app/src/app/BaseAction.java").write_text(
        "package app;\n\nimport org.apache.struts.actions.DispatchAction;\nimport org.apache.struts.action.*;\n\n"
        "public abstract class BaseAction extends DispatchAction {\n"
        "    protected ActionForward unspecified(ActionMapping mapping, ActionForm form, javax.servlet.http.HttpServletRequest request,\n"
        "                                        javax.servlet.http.HttpServletResponse response) throws Exception {\n"
        "        return mapping.findForward(\"form\");\n    }\n}\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("struts1_detect_u", ROOT / "plugin/skills/pack-struts1/scripts/detect.py")
    detect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(detect)
    data = detect.main(tmp_path / "app")
    plain = next(e for e in data["entries"] if e["module"] == f"{CFG}#/order.unspecified")
    assert plain["name"] == "/order.do"
    assert {"from": plain["module"], "to": "src/app/BaseAction.java#unspecified", "kind": "dispatch"} in data["edges"]
    assert sorted(e["name"] for e in data["entries"]) == ["/logon.do", "/order.do", "/order.do?method=cancel", "/order.do?method=form"]
