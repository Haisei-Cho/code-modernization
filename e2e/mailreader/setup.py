"""Set up the MailReader end-to-end workspace: fetch, place and (optionally) build the legacy system.

    python e2e/mailreader/setup.py            # fetch and place legacy/mailreader
    python e2e/mailreader/setup.py --build    # ... and build it in Docker (JDK 8, Maven)

The legacy system is the Struts 1 MailReader sample from the Apache Struts 1.3.10 source release
(the web application plus its DAO module). The download is pinned by URL and SHA-256 and cached, and the
legacy tree is recreated from it on every run, so the result is always the same. Only the legacy tree is
touched: analysis/ and modernized/ in the workspace are left as they are.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE / "workspace"
CACHE = HERE / ".cache"
SYSTEM = "mailreader"
LEGACY = WORKSPACE / "legacy" / SYSTEM

ARCHIVE_URL = "https://archive.apache.org/dist/struts/1.3.10/struts-1.3.10-src.zip"
ARCHIVE_SHA256 = "c1d617d7f1de07ba2f4c131b2a5d08fa0cc3aedc2d9f387e8e79a36a6256bd16"
ARCHIVE = CACHE / "struts-1.3.10-src.zip"

# Paths taken from the archive, and where they go under legacy/mailreader/. The original layout is kept so that
# each module's parent POM is found where it expects it (struts-apps is not published to Maven Central).
MODULES = {
    "struts-1.3.10/src/mailreader-dao/": "mailreader-dao/",
    "struts-1.3.10/src/apps/mailreader/": "apps/mailreader/",
    "struts-1.3.10/src/apps/pom.xml": "apps/pom.xml",
}

# An aggregator so that one Maven command builds both modules in order. It is the only file added to the
# legacy tree; the modules keep their original POMs (struts-parent 1.3.10 comes from Maven Central).
AGGREGATOR_POM = """<?xml version="1.0" encoding="UTF-8"?>
<!-- Added by the code-modernization e2e setup: builds the MailReader DAO and web application together. -->
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>org.apache.struts.e2e</groupId>
  <artifactId>mailreader-build</artifactId>
  <version>1.3.10</version>
  <packaging>pom</packaging>
  <modules>
    <module>mailreader-dao</module>
    <module>apps/mailreader</module>
  </modules>
</project>
"""

DOCKER_IMAGE = "maven:3.9.9-eclipse-temurin-8"
MAVEN_CACHE_VOLUME = "code-modernization-e2e-m2"


def say(message: str) -> None:
    print(message, flush=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch() -> None:
    if ARCHIVE.is_file() and sha256(ARCHIVE) == ARCHIVE_SHA256:
        say(f"キャッシュを使います: {ARCHIVE.name}")
        return
    CACHE.mkdir(parents=True, exist_ok=True)
    partial = ARCHIVE.with_suffix(".part")
    say(f"ダウンロードしています: {ARCHIVE_URL}")
    with urllib.request.urlopen(ARCHIVE_URL, timeout=120) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out)
    actual = sha256(partial)
    if actual != ARCHIVE_SHA256:
        partial.unlink()
        raise SystemExit(f"SHA-256 が一致しません（期待値 {ARCHIVE_SHA256}、実際 {actual}）。中断します。")
    partial.replace(ARCHIVE)


def place() -> int:
    """Recreate legacy/mailreader from the archive. Returns the number of files placed."""
    if LEGACY.exists():
        shutil.rmtree(LEGACY)
    LEGACY.mkdir(parents=True)
    count = 0
    with zipfile.ZipFile(ARCHIVE) as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            for prefix, target in MODULES.items():
                if member.filename == prefix or (prefix.endswith("/") and member.filename.startswith(prefix)):
                    relative = PurePosixPath(target + member.filename[len(prefix):])
                    if relative.is_absolute() or ".." in relative.parts:
                        raise SystemExit(f"不正なパスを含むエントリがあります: {member.filename}")
                    destination = LEGACY / Path(*relative.parts)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(member))
                    count += 1
    (LEGACY / "pom.xml").write_text(AGGREGATOR_POM, encoding="utf-8")
    return count + 1


def build() -> int:
    """Build and test the legacy system with Maven on JDK 8 in Docker. Returns Maven's exit code."""
    if shutil.which("docker") is None:
        raise SystemExit("docker が見つかりません。Docker をインストールして起動してから、もう一度実行してください。")
    if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
        raise SystemExit("Docker が起動していません。Docker Desktop などを起動してから、もう一度実行してください。")
    say(f"Docker（{DOCKER_IMAGE}）でビルドしています…")
    command = [
        "docker", "run", "--rm",
        "-v", f"{LEGACY}:/work",
        "-v", f"{MAVEN_CACHE_VOLUME}:/root/.m2",
        "-w", "/work",
        DOCKER_IMAGE,
        "mvn", "-B", "-ntp", "package",
    ]
    return subprocess.run(command).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MailReader の e2e ワークスペースを準備します。")
    parser.add_argument("--build", action="store_true", help="Docker（JDK 8 + Maven）でビルドとテストも行う")
    args = parser.parse_args(argv)

    fetch()
    count = place()
    say(f"配置しました: {LEGACY}（{count} ファイル）")
    if not args.build:
        return 0
    code = build()
    if code == 0:
        war = LEGACY / "apps" / "mailreader" / "target" / "struts-mailreader.war"
        say(f"ビルドに成功しました: {war if war.exists() else LEGACY}")
    else:
        say(f"ビルドに失敗しました（Maven の終了コード {code}）。")
    return code


if __name__ == "__main__":
    sys.exit(main())
