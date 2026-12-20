"""The map's numbers are computed in one pass, and give the same answers as following each entry on its own."""

from __future__ import annotations

import random

from cm import features


def random_graph(seed: int) -> dict:
    """Files with and without symbols, call-like and data edges between them: the shapes closure joins."""
    rnd = random.Random(seed)
    files = [f"src/F{i}.x" for i in range(8)]
    nodes = files + [f"{f}#m{j}" for f in files for j in range(3)]
    edges = []
    for _ in range(25):
        edges.append({"from": rnd.choice(nodes), "to": rnd.choice(nodes), "kind": rnd.choice(features.FOLLOW), "sources": ["pack:x"]})
    for _ in range(4):
        edges.append({"from": rnd.choice(nodes), "to": f"db:t{rnd.randrange(3)}", "kind": rnd.choice(features.DATA), "sources": ["pack:x"]})
    # half the nodes are entries: a forward into one is a transition, into the others a step
    entries = {f"E{i}": {"id": f"E{i}", "module": n} for i, n in enumerate(nodes) if rnd.random() < 0.5}
    return {"entries": entries, "rules": {}, "edges": edges, "gaps": [], "rejected": 0}


def test_the_nodes_that_reach_data_are_those_whose_own_closure_has_data():
    for seed in range(200):
        g = random_graph(seed)
        fast = features.reaching_data(g)
        for key, entry in g["entries"].items():
            assert (entry["module"] in fast) == bool(features.closure(g, [key])[1]), (seed, entry["module"])


def test_health_counts_the_entries_that_reach_data():
    g = random_graph(7)
    expected = sum(1 for key in g["entries"] if features.closure(g, [key])[1])
    assert features.health(g)["entriesReachingData"] == expected


def test_an_entry_reaches_data_by_its_own_path_not_through_an_interceptor():
    g = {"entries": {"A": {"id": "A", "module": "a.x#run"}}, "rules": {}, "gaps": [], "rejected": 0, "edges": [
        {"from": "a.x#run", "to": "filter.x#doFilter", "kind": "call", "sources": ["pack:x"], "interceptor": "I-1"},
        {"from": "filter.x#doFilter", "to": "db:sessions", "kind": "read", "sources": ["pack:x"]}]}
    assert features.closure(g, ["A"])[1] == ["db:sessions"]  # the feature does run the filter
    assert features.health(g)["entriesReachingData"] == 0    # but its own code stops before any data


def edge(a: str, b: str, kind: str) -> dict:
    return {"from": a, "to": b, "kind": kind, "sources": ["pack:x"]}


def test_a_forward_into_another_entry_is_a_transition_and_the_closure_stops_there():
    g = {"entries": {"LIST": {"id": "LIST", "module": "cfg.xml#/list"}, "MENU": {"id": "MENU", "module": "cfg.xml#/menu"}},
         "rules": {}, "gaps": [], "rejected": 0, "edges": [
             edge("cfg.xml#/list", "ListAction.x#run", "dispatch"), edge("ListAction.x#run", "db:orders", "read"),
             edge("cfg.xml#/list", "cfg.xml#/menu", "forward"),            # back to the menu
             edge("cfg.xml#/list", "cfg.xml#/print", "forward"),           # an action no entry is: followed
             edge("cfg.xml#/print", "Printer.x#run", "dispatch"),
             edge("cfg.xml#/menu", "MenuAction.x#run", "dispatch"), edge("MenuAction.x#run", "db:menus", "read")]}
    modules, data = features.closure(g, ["LIST"])
    assert "MenuAction.x#run" not in modules and "cfg.xml#/menu" not in modules and data == ["db:orders"]
    assert "Printer.x#run" in modules
    assert features.transitions(g, ["LIST"]) == ["MENU"]
    assert features.needs(g, {"entries": ["LIST"]})["transitions"] == ["MENU"]
    both = features.needs(g, {"entries": ["LIST", "MENU"]})  # a feature that holds both entries needs both
    assert "MenuAction.x#run" in both["modules"] and both["transitions"] == []


def test_only_a_forward_is_a_transition_other_edges_into_an_entry_are_followed():
    g = {"entries": {"A": {"id": "A", "module": "a.x#run"}, "B": {"id": "B", "module": "b.x#run"}}, "rules": {}, "gaps": [], "rejected": 0,
         "edges": [edge("a.x#run", "b.x#run", "call"), edge("a.x#run", "b.x#run", "forward"), edge("b.x#run", "db:t", "write")]}
    assert features.closure(g, ["A"]) == (["a.x#run", "b.x#run"], ["db:t"])
    assert features.transitions(g, ["A"]) == []  # reached anyway


def test_a_whole_file_reached_moves_on_where_its_symbols_do():
    g = {"entries": {"A": {"id": "A", "module": "a.x"}, "B": {"id": "B", "module": "b.x#run"}}, "rules": {}, "gaps": [], "rejected": 0,
         "edges": [edge("a.x#go", "b.x#run", "forward"), edge("b.x#run", "db:t", "read")]}
    assert features.closure(g, ["A"]) == (["a.x", "a.x#go"], [])
    assert features.transitions(g, ["A"]) == ["B"]


def test_a_file_on_the_map_is_the_agent_s_only_when_every_module_of_it_is():
    from cm import dashboard

    g = {"entries": {"E": {"module": "a/Entry.java#run"}}, "edges": []}
    need = {"modules": ["a/Entry.java#run", "b/Mixed.java#one", "b/Mixed.java#two", "c/Told.java", "c/Told.java#x"],
            "resources": [], "agentOnly": {"modules": ["b/Mixed.java#two", "c/Told.java", "c/Told.java#x"], "resources": []}}
    files = {f["path"]: f for f in dashboard.file_view(g, {"entries": ["E"]}, need, {})["files"]}
    assert not files["a/Entry.java"]["agent"]
    assert not files["b/Mixed.java"]["agent"]  # a detector found one of its parts
    assert files["c/Told.java"]["agent"]  # the whole file and its part: agents only
    assert files["b/Mixed.java"]["parts"] == ["one", "two"]
