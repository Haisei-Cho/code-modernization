"""Hardening: findings about the new code of a feature, checked against the registered files, recorded per feature.

A finding is open or fixed. Fixing changes the new code, so the feature's implementation has to be registered again and
compared again: hardening must not change behaviour, and the comparison is what proves it.
"""

from __future__ import annotations

from pathlib import Path

from . import flow
from .core import digest, identifier, inside, now, read, require, save

FILE = "hardening.json"
SEVERITY = ("high", "medium", "low")


def record(home: Path, fid: str, data: dict) -> dict:
    flow.feature(home, fid)
    base = flow.folder(home, fid)
    impl = read(base / flow.IMPLEMENTATION)
    require(impl, f"{fid}: 実装が登録されていません。先に `cm migrate` を実行してください。")
    items = data.get("findings") if isinstance(data, dict) else None
    require(isinstance(items, list), "findings（配列）が必要です。指摘がない場合は空の配列にしてください。")
    seen: set[str] = set()
    out = []
    for f in items:
        key = identifier(f.get("id"))
        require(key not in seen, f"指摘 ID が重複しています: {key}")
        seen.add(key)
        require(f.get("severity") in SEVERITY and f.get("status") in ("open", "fixed") and str(f.get("text", "")).strip()
                and str(f.get("category", "")).strip(), f"{key}: category / severity({'/'.join(SEVERITY)}) / status(open/fixed) / text が必要です。")
        rel = f.get("path")
        require(rel in impl["files"], f"{key}: path には、登録した実装ファイルのいずれかを指定してください: {rel}")
        lines = len(inside(home, rel).read_bytes().splitlines()) if inside(home, rel).is_file() else 0
        require(type(f.get("line")) is int and 1 <= f["line"] <= max(lines, 1), f"{key}: {rel} の行番号が範囲外です（1〜{lines}）。")
        out.append({k: f[k] for k in ("id", "category", "severity", "status", "text", "path", "line")})
    result = {"feature": fid, "implementation": digest(impl["files"]), "findings": out, "time": now()}
    save(base / FILE, result)
    return result


def state(home: Path, fid: str) -> dict:
    """not-done / stale (the code changed since) / open (n findings left) / clean."""
    base = flow.folder(home, fid)
    rec, impl = read(base / FILE), read(base / flow.IMPLEMENTATION)
    if not rec:
        return {"state": "not-done", "detail": "セキュリティ強化は未実施です"}
    if not impl or rec["implementation"] != digest(impl["files"]):
        return {"state": "stale", "detail": "セキュリティ強化の後に実装が変更されています。再確認してください"}
    open_ = [f for f in rec["findings"] if f["status"] == "open"]
    if open_:
        worst = min(open_, key=lambda f: SEVERITY.index(f["severity"]))["severity"]
        return {"state": "open", "detail": f"未解決の指摘 {len(open_)} 件（最大の重大度: {worst}）"}
    return {"state": "clean", "detail": f"指摘 {len(rec['findings'])} 件はすべて解消済みです"}
