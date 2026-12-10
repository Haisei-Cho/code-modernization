"""Where builds run: Docker when it is there, else the local toolchain, else a list of what to install.

``detect`` only looks (it never installs anything); ``smoke`` proves a build of the legacy code works, always on a
copy, so the legacy tree is never written to.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", ".svn", ".hg", ".idea", ".vscode", "node_modules", "target", "build", "dist", "out", "bin", "obj",
             ".gradle", ".venv", "venv", "__pycache__"}

# Build system: (manifest names, local tools that can run it, Docker image template or None)
BUILD_SYSTEMS: dict[str, tuple[tuple[str, ...], tuple[str, ...], str | None]] = {
    "maven": (("pom.xml",), ("mvnw", "mvn"), "maven:3.9.9-eclipse-temurin-{jdk}"),
    "gradle": (("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"), ("gradlew", "gradle"),
               "gradle:8.14-jdk{jdk}"),
    "ant": (("build.xml",), ("ant",), None),
    "dotnet": ((".sln", ".csproj", ".vbproj", ".fsproj"), ("dotnet",), "mcr.microsoft.com/dotnet/sdk:8.0"),
    "npm": (("package.json",), ("npm",), "node:22"),
}
# The command that builds and tests each build system, inside the build copy.
BUILD_COMMANDS: dict[str, tuple[str, ...]] = {
    "maven": ("mvn", "-B", "-ntp", "package"),
    "gradle": ("gradle", "--no-daemon", "build"),
    "ant": ("ant",),
    "dotnet": ("dotnet", "test"),
    "npm": ("sh", "-c", "npm ci && npm test"),
}
# Running only the tests of a built module (in place: build output under modernized/ is expected).
TEST_COMMANDS: dict[str, tuple[str, ...]] = {
    "maven": ("mvn", "-B", "-ntp", "test"),
    "gradle": ("gradle", "--no-daemon", "test"),
    "ant": ("ant", "test"),
    "dotnet": ("dotnet", "test", "--logger", "trx"),
    "npm": ("sh", "-c", "npm ci && npm test"),
}
JAVA_BUILDS = ("maven", "gradle", "ant")
CACHE_VOLUMES = {"maven": "/root/.m2", "gradle": "/home/gradle/.gradle", "npm": "/root/.npm", "dotnet": "/root/.nuget"}
CACHE_VOLUME_PREFIX = "code-modernization-cache-"
INSTALL_HINTS = {
    "docker": "https://docs.docker.com/get-started/get-docker/",
    "java": "https://adoptium.net/",
    "maven": "https://maven.apache.org/download.cgi",
    "gradle": "https://gradle.org/install/",
    "ant": "https://ant.apache.org/bindownload.cgi",
    "dotnet": "https://dotnet.microsoft.com/download",
    "npm": "https://nodejs.org/",
}
RESULT_NAME = "BUILD_CHECK.json"
LOG_NAME = "BUILD_CHECK.log"


@dataclass
class Detection:
    build_system: str | None
    manifests: list[str]
    jdk: int | None
    docker: dict
    local: dict
    mode: str  # docker | local | none
    image: str | None
    missing: list[dict] = field(default_factory=list)
    detected_at: str = ""


def _run(command: list[str], timeout: float = 20) -> subprocess.CompletedProcess | None:
    # Resolve through PATH and PATHEXT first: on Windows a tool may be a .cmd/.bat shim, which CreateProcess
    # would not find by its bare name.
    command = [shutil.which(command[0]) or command[0], *command[1:]]
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def _which(name: str) -> str | None:
    return shutil.which(name)


def find_manifests(tree: Path, limit: int = 2000) -> list[str]:
    """Build manifests under ``tree`` (relative POSIX paths), shallowest first. Links are not followed."""
    wanted = {name for names, _, _ in BUILD_SYSTEMS.values() for name in names if not name.startswith(".")}
    suffixes = {name for names, _, _ in BUILD_SYSTEMS.values() for name in names if name.startswith(".")}
    found: list[str] = []
    for current, dirs, names in os.walk(tree, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(current, d)))
        for name in sorted(names):
            if name in wanted or os.path.splitext(name)[1] in suffixes:
                found.append(Path(current, name).relative_to(tree).as_posix())
                if len(found) >= limit:
                    return found
    return sorted(found, key=lambda p: (p.count("/"), p))


def build_system_of(manifests: list[str]) -> str | None:
    """The build system of the shallowest manifest (the root of the build)."""
    for manifest in manifests:
        name = manifest.rsplit("/", 1)[-1]
        for system, (names, _, _) in BUILD_SYSTEMS.items():
            if name in names or os.path.splitext(name)[1] in names:
                return system
    return None


JAVA_LEVEL = re.compile(
    r"<(?:maven\.compiler\.(?:source|target|release)|java\.version|source|target|release)>\s*(?:1\.)?(\d+)\s*<", re.I)


def java_level(tree: Path, manifests: list[str]) -> int:
    """The JDK the legacy build needs: the highest level its build files name, at least 8 (the oldest JDK images)."""
    levels: list[int] = []
    for manifest in manifests[:200]:
        if not manifest.endswith((".xml", ".gradle", ".kts")):
            continue
        try:
            text = (tree / manifest).read_text(encoding="utf-8", errors="replace")[:200_000]
        except OSError:
            continue
        levels += [int(m) for m in JAVA_LEVEL.findall(text)]
        levels += [int(m) for m in re.findall(r"(?:sourceCompatibility|targetCompatibility)\s*=\s*['\"]?(?:1\.)?(\d+)", text)]
    return max([8, *[lv for lv in levels if lv <= 30]])


def docker_status() -> dict:
    path = _which("docker")
    if not path:
        return {"installed": False, "running": False}
    info = _run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=30)
    running = info is not None and info.returncode == 0 and bool(info.stdout.strip())
    return {"installed": True, "running": running, "version": info.stdout.strip() if running else None}


def java_version() -> str | None:
    if not _which("java"):
        return None
    result = _run(["java", "-version"])
    if result is None or result.returncode != 0:
        return None
    match = re.search(r'version "([^"]+)"', result.stderr + result.stdout)
    return match.group(1) if match else None


def java_major(version: str | None) -> int | None:
    if not version:
        return None
    parts = version.split(".")
    try:
        return int(parts[1]) if parts[0] == "1" else int(parts[0])
    except (IndexError, ValueError):
        return None


def detect(tree: Path) -> Detection:
    manifests = find_manifests(tree) if tree.is_dir() else []
    system = build_system_of(manifests)
    jdk = java_level(tree, manifests) if system in JAVA_BUILDS else None
    docker = docker_status()

    local: dict = {}
    if system:
        _names, tools, _image = BUILD_SYSTEMS[system]
        wrapper = next((t for t in tools if (tree / t).is_file() or (tree / f"{t}.cmd").is_file()), None)
        local["tool"] = wrapper or next((t for t in tools if _which(t)), None)
        local["wrapper"] = wrapper is not None
    if system in JAVA_BUILDS:
        version = java_version()
        local["java"] = version
        local["javaMajor"] = java_major(version)

    template = BUILD_SYSTEMS[system][2] if system else None
    image = template.format(jdk=jdk) if template else None
    missing: list[dict] = []
    if system is None:
        mode = "none"
        missing.append({"what": "build-system"})
    elif docker["running"] and image:
        mode = "docker"
    elif local.get("tool") and (system not in JAVA_BUILDS or local.get("javaMajor")):
        mode = "local"
    else:
        mode = "none"
        if image:
            missing.append({"what": "docker", "running": docker["installed"], "hint": INSTALL_HINTS["docker"]})
        if system in JAVA_BUILDS and not local.get("javaMajor"):
            missing.append({"what": "java", "version": jdk, "hint": INSTALL_HINTS["java"]})
        if not local.get("tool"):
            missing.append({"what": system, "hint": INSTALL_HINTS[system]})

    return Detection(system, manifests[:20], jdk, docker, local, mode, image, missing,
                     datetime.datetime.now().isoformat(timespec="seconds"))


def to_config(detection: Detection) -> dict:
    """What ``detect`` stores in ``.modernize/config.json`` under ``build``."""
    return {
        "mode": detection.mode,
        "buildSystem": detection.build_system,
        "jdk": detection.jdk,
        "image": detection.image,
        "localTool": detection.local.get("tool"),
        "detectedAt": detection.detected_at,
    }


# ---------------------------------------------------------------- smoke build

@dataclass
class Smoke:
    ok: bool
    mode: str
    command: list[str]
    exit_code: int | None
    seconds: float
    log_tail: str
    reason: str = ""  # i18n key when the build could not be attempted


def _ignore(directory: str, names: list[str]) -> set[str]:
    return {n for n in names if n in SKIP_DIRS or os.path.islink(os.path.join(directory, n))}


def smoke(tree: Path, detection: Detection, log_path: Path, timeout: int = 1800) -> Smoke:
    """Build and test a copy of ``tree`` the way ``detection`` says. The legacy tree itself is only read."""
    system = detection.build_system
    if detection.mode == "none" or system is None:
        return Smoke(False, detection.mode, [], None, 0.0, "", "buildenv.smoke.no_mode")
    build = list(BUILD_COMMANDS[system])
    started = datetime.datetime.now()

    if detection.mode == "docker":
        cache = CACHE_VOLUMES.get(system)
        command = [shutil.which("docker") or "docker", "run", "--rm", "-v", f"{tree.resolve()}:/legacy:ro"]
        if cache:
            command += ["-v", f"{CACHE_VOLUME_PREFIX}{system}:{cache}"]
        script = "cp -a /legacy/. /work && cd /work && " + " ".join(_sh_quote(p) for p in build)
        command += ["--entrypoint", "sh", detection.image, "-c", "mkdir -p /work && " + script]
        result = _run_logged(command, None, log_path, timeout)
    else:
        work = Path(tempfile.mkdtemp(prefix="modernize-build-"))
        try:
            copy = work / "src"
            shutil.copytree(tree, copy, symlinks=True, ignore=_ignore)
            tool = detection.local.get("tool")
            if detection.local.get("wrapper") and tool:
                wrapper = copy / (f"{tool}.cmd" if os.name == "nt" and (copy / f"{tool}.cmd").exists() else tool)
                build[0] = str(wrapper)
            elif tool:
                build[0] = shutil.which(tool) or tool
            command = build
            result = _run_logged(command, copy, log_path, timeout)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    seconds = (datetime.datetime.now() - started).total_seconds()
    code, tail = result
    return Smoke(code == 0, detection.mode, command, code, round(seconds, 1), tail)


def _sh_quote(part: str) -> str:
    return part if re.fullmatch(r"[\w./=:@+-]+", part) else "'" + part.replace("'", "'\\''") + "'"


def _run_logged(command: list[str], cwd: Path | None, log_path: Path, timeout: int) -> tuple[int | None, str]:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "w", encoding="utf-8", errors="replace", newline="\n") as log:
        try:
            proc = subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
            code: int | None = proc.returncode
        except subprocess.TimeoutExpired:
            log.write(f"\n[modernize] timed out after {timeout} s\n")
            code = None
        except OSError as error:
            log.write(f"\n[modernize] could not start {command[0]}: {error}\n")
            code = None
    text = log_path.read_text(encoding="utf-8", errors="replace")
    return code, "\n".join(text.splitlines()[-40:])


def save_result(folder: Path, detection: Detection, result: Smoke) -> Path:
    path = folder / RESULT_NAME
    folder.mkdir(parents=True, exist_ok=True)
    payload = {"detection": asdict(detection), "smoke": asdict(result)}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def run_tests(directory: Path, detection: Detection, log_path: Path, timeout: int = 1800) -> Smoke:
    """Run the tests of a built module where it lives (Docker mounts it read-write; local runs in place)."""
    system = detection.build_system
    if detection.mode == "none" or system is None:
        return Smoke(False, detection.mode, [], None, 0.0, "", "buildenv.smoke.no_mode")
    build = list(TEST_COMMANDS[system])
    started = datetime.datetime.now()
    if detection.mode == "docker":
        cache = CACHE_VOLUMES.get(system)
        command = [shutil.which("docker") or "docker", "run", "--rm", "-v", f"{directory.resolve()}:/work", "-w", "/work"]
        if cache:
            command += ["-v", f"{CACHE_VOLUME_PREFIX}{system}:{cache}"]
        command += [detection.image, *build]
        code, tail = _run_logged(command, None, log_path, timeout)
    else:
        tool = detection.local.get("tool")
        if detection.local.get("wrapper") and tool:
            wrapper = directory / (f"{tool}.cmd" if os.name == "nt" and (directory / f"{tool}.cmd").exists() else tool)
            build[0] = str(wrapper)
        elif tool:
            build[0] = shutil.which(tool) or tool
        command = build
        code, tail = _run_logged(command, directory, log_path, timeout)
    seconds = (datetime.datetime.now() - started).total_seconds()
    return Smoke(code == 0, detection.mode, command, code, round(seconds, 1), tail)
