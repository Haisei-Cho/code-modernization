"""Preflight for ``cm doctor``: how the Java pack will read the sources on this machine. Prints a JSON list of rows."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import detect  # noqa: E402
import sourcemap  # noqa: E402


def rows() -> list[dict]:
    out = []
    javac = detect.find_javac()
    if javac:
        version = detect.javac_version(javac)
        out.append({"level": "ok", "id": "javac", "text": f"JDK（javac {version or '?'}）でソースをコンパイルして、呼び出しを正確に求めます。"})
    elif os.environ.get("CM_JAVAC", "").strip().lower() == "none":
        out.append({"level": "ok", "id": "javac", "text": "コンパイルは無効です（CM_JAVAC=none）。クラスファイルか、ソースの構文から読みます。"})
    else:
        out.append({"level": "warn", "id": "javac", "text": "JDK（javac）が見つかりません。クラスファイルがあればそれを、なければソースの構文を読みます"
                    "（型が推定になり、精度が落ちます）。JDK を入れるか、環境変数 CM_JAVAC で javac のパスを指定してください。"})
    if sourcemap.available():
        out.append({"level": "ok", "id": "tree-sitter", "text": "クラスファイルがないソースは、tree-sitter で構文から読みます。"})
    elif shutil.which("uv"):
        out.append({"level": "ok", "id": "tree-sitter", "text": "クラスファイルがないソースは、uv で tree-sitter を用意して構文から読みます（初回はパッケージをダウンロードします）。"})
    else:
        out.append({"level": "warn", "id": "tree-sitter", "text": "tree-sitter も uv も見つかりません。クラスファイルがないソースは解析できません。"
                    "`python -m pip install tree-sitter tree-sitter-java` で cm を動かしている Python に入れるか、uv を入れてください。"})
    return out


if __name__ == "__main__":
    json.dump(rows(), sys.stdout, ensure_ascii=False)
