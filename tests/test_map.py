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
    entries = {f"E{i}": {"id": f"E{i}", "module": n} for i, n in enumerate(nodes)}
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
