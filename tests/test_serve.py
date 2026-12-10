"""verify serve / stop: running the legacy and the new side in Docker so verify can compare them on the same inputs."""

from __future__ import annotations

import http.server
import json
import socket
import threading

import pytest

from conftest import run_cli

POM = "<project><modelVersion>4.0.0</modelVersion><packaging>{packaging}</packaging>{extra}</project>\n"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def http_port():
    """Something answering HTTP, standing in for the started application."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_address[1]
    server.shutdown()


def setup(workspace, tools, *, running="true"):
    workspace.system("billing", "MODERNIZATION_BRIEF.md")
    workspace.config(system="billing")
    workspace.file("legacy/billing/pom.xml", POM.format(packaging="war", extra="<properties><maven.compiler.source>1.8"
                                                        "</maven.compiler.source></properties>"))
    workspace.file("modernized/billing/mod_Welcome/pom.xml", POM.format(
        packaging="jar", extra="<properties><java.version>21</java.version></properties>"))
    tools.add("docker", stdout=running)


def serve(workspace, tools, *args):
    return run_cli("verify", "serve", "billing", *args, "--timeout", "5", cwd=workspace.root, path=[tools.folder])


def test_the_new_side_runs_in_a_jdk_container_on_a_loopback_port(workspace, tools, http_port):
    setup(workspace, tools)

    result = serve(workspace, tools, "--side", "new", "--module", "mod:Welcome", "--port", str(http_port))

    assert result.code == 0, result.err
    assert f"http://127.0.0.1:{http_port}/" in result.out
    run = next(c for c in tools.calls() if " run " in f" {c} ")
    assert f"127.0.0.1:{http_port}:8080" in run and "-d" in run.split()
    assert "eclipse-temurin-21" in run and "modernize-billing-new" in run
    assert "modernized" in run and "mod_Welcome" in run
    state = json.loads((workspace.root / ".modernize/serve.json").read_text(encoding="utf-8"))
    assert state["new"]["url"] == f"http://127.0.0.1:{http_port}/" and state["new"]["module"] == "mod:Welcome"


def test_the_legacy_side_is_built_from_a_read_only_copy_then_served_by_tomcat(workspace, tools, http_port):
    setup(workspace, tools)
    # The fake docker cannot build: drop the war where the build would leave it.
    out = workspace.root / ".modernize/serve/billing-legacy"
    tools.add("docker", stdout="true")

    result = serve(workspace, tools, "--side", "legacy", "--port", str(http_port))

    assert result.code == 1 and "war" in result.err.lower(), "no war came out of the build"
    build = next(c for c in tools.calls() if ":/legacy:ro" in c)
    assert "eclipse-temurin-8" in build and "--rm" in build.split()
    assert "-DskipTests" in (workspace.root / ".modernize/serve/billing-legacy.sh").read_text(encoding="utf-8")
    assert out.is_dir()

    (out / "billing.war").write_bytes(b"PK")
    tools.log.unlink()
    result = run_cli("verify", "serve", "billing", "--side", "legacy", "--port", str(http_port), "--timeout", "5",
                     "--no-build", cwd=workspace.root, path=[tools.folder])

    assert result.code == 0, result.err
    run = next(c for c in tools.calls() if " run " in f" {c} ")
    assert "tomcat:9.0-jdk8" in run and "ROOT.war" in run and f"127.0.0.1:{http_port}:8080" in run


def test_a_side_that_never_answers_is_stopped_and_its_log_shown(workspace, tools):
    setup(workspace, tools, running="false")

    result = serve(workspace, tools, "--side", "new", "--module", "mod:Welcome", "--port", str(free_port()))

    assert result.code == 1
    assert any(c.startswith("docker logs") for c in tools.calls())
    assert any(c.startswith("docker rm -f modernize-billing-new") for c in tools.calls())
    assert not (workspace.root / ".modernize/serve.json").exists()


def test_stop_removes_the_containers_and_the_record(workspace, tools, http_port):
    setup(workspace, tools)
    serve(workspace, tools, "--side", "new", "--module", "mod:Welcome", "--port", str(http_port))

    result = run_cli("verify", "stop", "billing", cwd=workspace.root, path=[tools.folder])

    assert result.code == 0
    assert "docker rm -f modernize-billing-new" in tools.calls()[-1] or any(
        "rm -f modernize-billing-new" in c for c in tools.calls()[-2:])
    assert json.loads((workspace.root / ".modernize/serve.json").read_text(encoding="utf-8")) == {}


def test_without_docker_the_person_is_told_to_start_it_themselves(workspace, tools):
    setup(workspace, tools)
    (tools.folder / ("docker.cmd" if (tools.folder / "docker.cmd").exists() else "docker")).unlink()

    result = serve(workspace, tools, "--side", "new", "--module", "mod:Welcome")

    assert result.code == 1 and "Docker" in result.err


def test_new_side_needs_a_built_module(workspace, tools):
    setup(workspace, tools)

    result = serve(workspace, tools, "--side", "new", "--module", "mod:Nope")

    assert result.code == 2
