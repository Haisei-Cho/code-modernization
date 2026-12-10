"""topology.json: the map of a system's pieces, checked, described and rendered.

The model writes an extraction script for the stack and produces ``topology.json``; this module is the gate and the
renderer: it checks the schema and the rules later commands rely on (unique leaf locations, edges between leaves,
logical datastore names without credentials), builds per-node evidence packets for the describing subagents, merges
their paragraphs only when every name and number in them is backed by the packet, and renders TOPOLOGY.html and the
Mermaid diagrams.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from modernize import fsutil

TOPOLOGY_JSON = "topology.json"
TOPOLOGY_HTML = "TOPOLOGY.html"
LEAF_KINDS = ("module", "datastore", "job", "screen")
CONTAINER_KINDS = ("system", "domain")
EDGE_KINDS = ("call", "dispatch", "read", "write")
PACKET_LINES = 150
DESCRIBE_DEFAULT = 40
CREDENTIAL_IN_NAME = re.compile(r"://[^/\s@]+:[^/\s@]*@|[?&;](?:password|pwd|secret|token|key)=", re.I)


class TopologyError(ValueError):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key, self.values = key, values


@dataclass
class Topology:
    data: dict
    leaves: dict[str, dict] = field(default_factory=dict)
    domains: dict[str, dict] = field(default_factory=dict)  # leaf id -> its domain node
    problems: list[tuple[str, dict]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def load(folder: Path) -> dict:
    try:
        data = json.loads((folder / TOPOLOGY_JSON).read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise TopologyError("topology.error.missing", path=str(folder / TOPOLOGY_JSON)) from error
    except ValueError as error:
        raise TopologyError("topology.error.json", error=str(error)) from error
    if not isinstance(data, dict):
        raise TopologyError("topology.error.json", error="not an object")
    return data


def check(data: dict) -> Topology:
    """Check the schema and the cross-references; every problem is collected, nothing stops early."""
    topo = Topology(data)
    problem = topo.problems.append
    root = data.get("root")
    if not isinstance(root, dict) or root.get("kind") != "system":
        problem(("topology.check.root", {}))
        return topo

    seen: set[str] = set()
    locations: dict[str, str] = {}

    def walk(node: dict, domain: dict | None) -> None:
        node_id = node.get("id")
        kind = node.get("kind")
        if not isinstance(node_id, str) or not node_id:
            problem(("topology.check.id", {"name": node.get("name")}))
            return
        if node_id in seen:
            problem(("topology.check.duplicate", {"id": node_id}))
        seen.add(node_id)
        if not isinstance(node.get("name"), str):
            problem(("topology.check.name", {"id": node_id}))
        if kind in CONTAINER_KINDS:
            children = node.get("children", [])
            if not isinstance(children, list):
                problem(("topology.check.children", {"id": node_id}))
                return
            for child in children:
                if isinstance(child, dict):
                    walk(child, node if kind == "domain" else domain)
                else:
                    problem(("topology.check.children", {"id": node_id}))
        elif kind in LEAF_KINDS:
            topo.leaves[node_id] = node
            if domain is not None:
                topo.domains[node_id] = domain
            location = node.get("file")
            if isinstance(location, str) and location:
                if location in locations:
                    problem(("topology.check.location", {"a": locations[location], "b": node_id, "file": location}))
                locations[location] = node_id
            if kind == "datastore" and (CREDENTIAL_IN_NAME.search(node_id) or CREDENTIAL_IN_NAME.search(str(node.get("name")))):
                problem(("topology.check.credential", {"id": node_id}))
            loc = node.get("loc")
            if loc is not None and (not isinstance(loc, int) or loc < 0):
                problem(("topology.check.loc", {"id": node_id}))
        else:
            problem(("topology.check.kind", {"id": node_id, "kind": kind}))

    walk(root, None)

    edges = data.get("edges", [])
    if not isinstance(edges, list):
        problem(("topology.check.edges", {}))
        edges = []
    for edge in edges:
        if not isinstance(edge, dict) or edge.get("kind") not in EDGE_KINDS:
            problem(("topology.check.edge_kind", {"edge": json.dumps(edge, ensure_ascii=False)[:120]}))
            continue
        for end in ("source", "target"):
            if edge.get(end) not in topo.leaves:
                problem(("topology.check.edge_end", {"id": edge.get(end), "end": end}))

    for key in ("entryPoints", "deadEnds"):
        for node_id in data.get(key, []) or []:
            if node_id not in topo.leaves:
                problem(("topology.check.list_ref", {"list": key, "id": node_id}))
    dead = set(data.get("deadEnds", []) or [])
    for edge in edges:
        if isinstance(edge, dict) and edge.get("target") in dead:
            problem(("topology.check.dead_with_inbound", {"id": edge["target"]}))
            dead.discard(edge["target"])

    for flow in data.get("flows", []) or []:
        for step in flow.get("steps", []) if isinstance(flow, dict) else []:
            for node_id in step.get("nodes", []) if isinstance(step, dict) else []:
                if node_id not in topo.leaves:
                    problem(("topology.check.flow_ref", {"flow": flow.get("name"), "id": node_id}))
    for text in data.get("observations", []) or []:
        if isinstance(text, str) and CREDENTIAL_IN_NAME.search(text):
            problem(("topology.check.credential", {"id": "observations"}))
    return topo


# ---------------------------------------------------------------- describing nodes

def _neighbours(data: dict, node_id: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"calls": [], "calledBy": [], "reads": [], "writes": [], "readBy": [], "writtenBy": []}
    for edge in data.get("edges", []):
        kind, src, dst = edge.get("kind"), edge.get("source"), edge.get("target")
        if src == node_id:
            out["reads" if kind == "read" else "writes" if kind == "write" else "calls"].append(dst)
        if dst == node_id:
            out["readBy" if kind == "read" else "writtenBy" if kind == "write" else "calledBy"].append(src)
    return {k: sorted(set(v)) for k, v in out.items() if v}


def _source_excerpt(tree: Path, location: str | None) -> str:
    if not location:
        return ""
    path = (tree / location).resolve()
    if not path.is_relative_to(tree.resolve()) or not path.is_file():
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            lines = [next(stream, None) for _ in range(PACKET_LINES)]
    except OSError:
        return ""
    return "".join(line for line in lines if line is not None)


def packets(data: dict, tree: Path, top: int | None = DESCRIBE_DEFAULT) -> list[dict]:
    """One evidence packet per leaf to describe: the largest ``top`` by loc (all when None)."""
    topo = check(data)
    leaves = sorted(topo.leaves.values(), key=lambda n: (-(n.get("loc") or 0), n["id"]))
    chosen = leaves if top is None else leaves[:top]
    result = []
    for node in chosen:
        result.append({
            "id": node["id"],
            "name": node.get("name"),
            "kind": node.get("kind"),
            "domain": topo.domains.get(node["id"], {}).get("name"),
            "file": node.get("file"),
            "loc": node.get("loc"),
            "connections": _neighbours(data, node["id"]),
            "source": "" if node.get("kind") == "datastore" else _source_excerpt(tree, node.get("file")),
        })
    return result


NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])")
IDENTIFIER = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*(?:[A-Z][A-Za-z0-9_]*|_[A-Za-z0-9_]+|\d[A-Za-z0-9_]*)\b|\b[A-Z][A-Z0-9_-]{2,}\b")


def unsupported_tokens(description: str, packet: dict) -> list[str]:
    """Numbers and identifier-like names in ``description`` that do not occur in the packet."""
    haystack = json.dumps(packet, ensure_ascii=False).lower()
    tokens = set(NUMBER.findall(description)) | set(IDENTIFIER.findall(description))
    return sorted(token for token in tokens if token.lower() not in haystack)


def merge_descriptions(data: dict, tree: Path, descriptions: list[dict]) -> tuple[dict, list[str], dict[str, list[str]]]:
    """Merge the paragraphs that are backed by their packet. Returns (data, merged ids, rejected id -> tokens)."""
    topo = check(data)
    merged: list[str] = []
    rejected: dict[str, list[str]] = {}
    by_id = {packet["id"]: packet for packet in packets(data, tree, None)}
    for item in descriptions:
        node_id, text = item.get("id"), item.get("description")
        if node_id not in topo.leaves or not isinstance(text, str) or not text.strip():
            rejected[str(node_id)] = ["?"]
            continue
        missing = unsupported_tokens(text, by_id[node_id])
        if missing:
            rejected[node_id] = missing
            continue
        topo.leaves[node_id]["description"] = text.strip()
        merged.append(node_id)
    return data, merged, rejected


# ---------------------------------------------------------------- mermaid

def _mermaid_id(text: str) -> str:
    return "n_" + re.sub(r"[^A-Za-z0-9_]", "_", text)


def _label(text: object) -> str:
    return str(text).replace('"', "'").replace("\n", " ")[:60]


def mermaid(data: dict) -> dict[str, str]:
    """Domain-level call graph, data lineage and the first flow, each small enough to stay readable."""
    topo = check(data)
    other = "__other"
    domain_of = {leaf: topo.domains.get(leaf, {}).get("id", other) for leaf in topo.leaves}
    domain_names = {d["id"]: d.get("name", d["id"]) for d in topo.domains.values()}
    if other in domain_of.values():
        domain_names[other] = "other"
    entry_domains = {domain_of[e] for e in data.get("entryPoints", []) if e in domain_of}

    calls: dict[tuple[str, str], int] = {}
    for edge in data.get("edges", []):
        if edge.get("kind") in ("call", "dispatch"):
            a, b = domain_of.get(edge["source"]), domain_of.get(edge["target"])
            if a and b and a != b:
                calls[(a, b)] = calls.get((a, b), 0) + 1
    lines = ["graph TD"]
    for domain_id, name in sorted(domain_names.items()):
        lines.append(f'  {_mermaid_id(domain_id)}["{_label(name)}"]')
    for (a, b), count in sorted(calls.items(), key=lambda x: -x[1])[:40]:
        lines.append(f"  {_mermaid_id(a)} -->|{count}| {_mermaid_id(b)}")
    for domain_id in sorted(entry_domains):
        lines.append(f"  style {_mermaid_id(domain_id)} stroke-width:3px")
    call_graph = "\n".join(lines) + "\n"

    lines = ["graph LR"]
    data_edges = [e for e in data.get("edges", []) if e.get("kind") in ("read", "write")][:40]
    nodes = {e["source"] for e in data_edges} | {e["target"] for e in data_edges}
    for node_id in sorted(nodes):
        leaf = topo.leaves.get(node_id, {})
        shape = ('[("', '")]') if leaf.get("kind") == "datastore" else ('["', '"]')
        lines.append(f"  {_mermaid_id(node_id)}{shape[0]}{_label(leaf.get('name', node_id))}{shape[1]}")
    for edge in data_edges:
        arrow = "-->|write|" if edge["kind"] == "write" else "-.->|read|"
        lines.append(f"  {_mermaid_id(edge['source'])} {arrow} {_mermaid_id(edge['target'])}")
    lineage = "\n".join(lines) + "\n"

    lines = ["flowchart TD"]
    flows = data.get("flows") or []
    if flows:
        steps = flows[0].get("steps", [])
        for index, step in enumerate(steps):
            lines.append(f'  s{index}["{_label(step.get("label", ""))}"]')
            if index:
                lines.append(f"  s{index - 1} --> s{index}")
    critical = "\n".join(lines) + "\n"
    return {"call-graph.mmd": call_graph, "data-lineage.mmd": lineage, "critical-path.mmd": critical}


# ---------------------------------------------------------------- rendering

def _asset(name: str) -> str:
    return resources.files(__package__).joinpath("map", name).read_text(encoding="utf-8")


def _sha256(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def _json_for_html(data: object) -> str:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for raw, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        text = text.replace(raw, escaped)
    return text


def render_html(data: dict, labels: dict, language: str) -> str:
    """TOPOLOGY.html: one self-contained page (offline, no network) with the map viewer."""
    script = _asset("treemap.js") + "\n" + _asset("viewer.js")
    style = _asset("viewer.css")
    csp = (f"default-src 'none'; script-src '{_sha256(script)}'; style-src '{_sha256(style)}'; img-src data:; "
           "base-uri 'none'; form-action 'none'")
    page = _asset("viewer.html")
    title = str(data.get("system") or data.get("root", {}).get("name") or "")
    for marker, value in (
        ("@@LANG@@", language), ("@@TITLE@@", _escape(labels["title"] + " — " + title)), ("@@CSP@@", csp),
        ("@@STYLE@@", style), ("@@SCRIPT@@", script),
        ("@@DATA@@", _json_for_html({"topology": data, "labels": labels})),
    ):
        page = page.replace(marker, value, 1)
    return page


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".topology-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        fsutil.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
