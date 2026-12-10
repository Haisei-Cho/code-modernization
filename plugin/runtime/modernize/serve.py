"""Running the legacy and the new side of a module as web applications, so verify can compare them on the same inputs.

Docker only, both sides on a loopback port:

- legacy (a Maven WAR): built with tests skipped from a read-only copy of the legacy tree, then served by Tomcat 9
  (``javax.servlet``, what Struts 1 era applications need) as the root context;
- new (a Spring Boot module): packaged in its folder and started with ``java -jar``.

Containers are named ``modernize-<system>-<side>`` and recorded in ``.modernize/serve.json``; ``stop`` removes them.
"""

from __future__ import annotations

import datetime
import json
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from modernize import buildenv, fsutil

STATE = Path(".modernize") / "serve.json"
SIDES = ("legacy", "new")
TOMCAT = "tomcat:9.0-jdk{jdk}"
CONTAINER_PORT = 8080


class ServeError(Exception):
    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key = key
        self.values = values


@dataclass
class Started:
    side: str
    url: str
    container: str
    log_tail: str = ""


def container_name(system: str, side: str) -> str:
    return f"modernize-{system}-{side}"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _docker() -> str:
    return shutil.which("docker") or "docker"


def _quiet(command: list[str], timeout: float = 60) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def detect(tree: Path) -> buildenv.Detection:
    detection = buildenv.detect(tree)
    if not detection.docker.get("installed") or not detection.docker.get("running"):
        raise ServeError("serve.no_docker")
    if detection.build_system != "maven":
        raise ServeError("serve.unsupported", build=detection.build_system or "-")
    return detection


def _cache_args() -> list[str]:
    return ["-v", f"{buildenv.CACHE_VOLUME_PREFIX}maven:{buildenv.CACHE_VOLUMES['maven']}"]


def build_legacy_war(root: Path, system: str, tree: Path, log: Path, timeout: int = 1800) -> Path:
    """Package the legacy tree (tests skipped) from a read-only copy; returns the one WAR it produced."""
    detection = detect(tree)
    out = root / ".modernize" / "serve" / f"{system}-legacy"
    if out.exists():
        shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    script = _script(root, system, "legacy", BUILD_LEGACY)
    command = [_docker(), "run", "--rm", "-v", f"{tree.resolve()}:/legacy:ro", "-v", f"{out.resolve()}:/out",
               "-v", f"{script.resolve()}:/modernize-serve.sh:ro", *_cache_args(),
               "--entrypoint", "sh", detection.image or "", "/modernize-serve.sh"]
    code, tail = buildenv._run_logged(command, None, log, timeout)  # noqa: SLF001 - the shared logged runner
    if code != 0:
        raise ServeError("serve.build_failed", log=str(log), tail=tail)
    return legacy_war(out)


def legacy_war(out: Path) -> Path:
    wars = sorted(out.glob("*.war"))
    if not wars:
        raise ServeError("serve.no_war", folder=str(out))
    if len(wars) > 1:
        raise ServeError("serve.many_wars", wars=", ".join(w.name for w in wars))
    return wars[0]


def legacy_command(system: str, war: Path, jdk: int, port: int) -> list[str]:
    return [_docker(), "run", "-d", "--name", container_name(system, "legacy"),
            "-p", f"127.0.0.1:{port}:{CONTAINER_PORT}",
            "-v", f"{war.resolve()}:/usr/local/tomcat/webapps/ROOT.war:ro", TOMCAT.format(jdk=jdk)]


def new_command(root: Path, system: str, directory: Path, image: str, port: int) -> list[str]:
    script = _script(root, system, "new", RUN_NEW)
    return [_docker(), "run", "-d", "--name", container_name(system, "new"),
            "-p", f"127.0.0.1:{port}:{CONTAINER_PORT}", "-v", f"{directory.resolve()}:/work", "-w", "/work",
            "-v", f"{script.resolve()}:/modernize-serve.sh:ro", *_cache_args(),
            "--entrypoint", "sh", image, "/modernize-serve.sh"]


# The scripts run inside the containers. They are written to files and mounted, so no shell syntax ever passes
# through a host command line (Windows argument quoting).
BUILD_LEGACY = """set -e
mkdir -p /work
cp -a /legacy/. /work
cd /work
mvn -B -ntp -DskipTests package
find /work -path '*/target/*.war' -exec cp {} /out/ ';'
"""
RUN_NEW = f"""set -e
mvn -B -ntp -DskipTests package
for jar in target/*.jar; do
  case "$jar" in *.original) ;; *) exec java -jar "$jar" --server.port={CONTAINER_PORT} ;; esac
done
echo "no runnable jar in target/" >&2
exit 1
"""


def _script(root: Path, system: str, side: str, text: str) -> Path:
    path = root / ".modernize" / "serve" / f"{system}-{side}.sh"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _running(name: str) -> bool:
    result = _quiet([_docker(), "inspect", "-f", "{{.State.Running}}", name])
    return result is not None and result.returncode == 0 and result.stdout.strip() == "true"


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3):  # noqa: S310 - a loopback URL we built
            return True
    except urllib.error.HTTPError:
        return True  # any HTTP answer means the server is up
    except (urllib.error.URLError, OSError):
        return False


def remove(name: str) -> None:
    _quiet([_docker(), "rm", "-f", name])


def start(root: Path, system: str, side: str, command: list[str], port: int, timeout: int,
          extra: dict | None = None) -> Started:
    """Run ``command`` (a detached ``docker run``), wait until the port answers HTTP, record it."""
    name = container_name(system, side)
    remove(name)
    result = _quiet(command, timeout=300)
    if result is None or result.returncode != 0:
        raise ServeError("serve.run_failed", detail=(result.stderr.strip() if result else "")[-2000:])
    url = f"http://127.0.0.1:{port}/"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _answers(url):
            _record(root, side, {"url": url, "container": name, "port": port,
                                 "started": datetime.datetime.now().isoformat(timespec="seconds"), **(extra or {})})
            return Started(side, url, name)
        if not _running(name):
            break
        time.sleep(2)
    logs = _quiet([_docker(), "logs", "--tail", "40", name])
    remove(name)
    tail = ((logs.stdout + logs.stderr) if logs else "").strip()
    raise ServeError("serve.not_up", url=url, seconds=timeout, tail=tail)


def stop(root: Path, system: str, sides: tuple[str, ...] = SIDES) -> list[str]:
    removed = []
    state = load(root)
    for side in sides:
        remove(container_name(system, side))
        if state.pop(side, None) is not None:
            removed.append(side)
    _save(root, state)
    return removed


def load(root: Path) -> dict:
    try:
        data = json.loads((root / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _record(root: Path, side: str, entry: dict) -> None:
    state = load(root)
    state[side] = entry
    _save(root, state)


def _save(root: Path, state: dict) -> None:
    path = root / STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    fsutil.replace(temp, path)
