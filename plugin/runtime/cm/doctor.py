"""Preflight: is this machine and this configuration able to do the work? Every check is a fact read from disk or a probe."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import guard, observe, packs, project
from .core import MIGRATION, STATE, Problem, event, inside, read, save


def checks(home: Path, cfg: dict, run: bool = False) -> list[dict]:
    rows: list[dict] = []

    def add(level: str, key: str, text: str) -> None:
        rows.append({"level": level, "id": key, "text": text})

    add("ok", "python", f"Python {sys.version_info.major}.{sys.version_info.minor}（3.14 以上）")
    active = packs.resolve(home, cfg)
    for side in ("legacy", "target"):
        comps = [c for c in cfg["components"] if c["side"] == side]
        if not comps:
            add("fail", f"{side}-missing", f"{side} のコンポーネントが config にありません。")
        if comps and not any(p["side"] == side for p in active):
            add("warn", f"{side}-pack", f"{side} 側に有効なパックがありません。技術固有の指針なしで進みます（create-pack で足せます）。")
    for c in cfg["components"]:
        root = inside(home, c["path"])
        cid = c["id"]
        if not root.is_dir() or not any(root.iterdir()):
            add("fail", f"{cid}-path", f"{cid}: {c['path']} がありません、または空です。")
            continue
        commands = c.get("commands") or {}
        if c.get("url"):
            up = observe.is_up(c["url"])
            if up:
                add("ok", f"{cid}-up", f"{cid}: {c['url']} が応答しています（cm は止めません）。")
            elif "start" in commands:
                add("ok", f"{cid}-start", f"{cid}: 停止中。commands.start で起動できます（--run で実際に試します）。")
            else:
                add("fail", f"{cid}-down", f"{cid}: {c['url']} が応答せず、commands.start もありません。")
            if not c.get("testOnly"):
                add("warn", f"{cid}-testonly", f"{cid}: testOnly が false です。更新を伴うシナリオは実行できません。")
            elif "reset" not in commands:
                add("warn", f"{cid}-reset", f"{cid}: testOnly ですが commands.reset がありません。更新を伴うシナリオは実行できません。")
        if c["side"] == "target":
            if "test" not in commands:
                add("warn", f"{cid}-test", f"{cid}: commands.test が未登録です。新側の試験は実行されません。")
            elif not c.get("testReports"):
                add("warn", f"{cid}-reports", f"{cid}: testReports が未登録です。試験の件数（0 件の検出）を確認できません。")
            if "canary" not in commands:
                add("warn", f"{cid}-canary", f"{cid}: commands.canary が未登録です。試験が空振りしていないか確認できません（証明は PARTLY PROVEN まで）。")
    sealed = guard.seal(home, cfg)
    if sealed:
        add("ok", "seal", f"旧コードの内容を記録しました（{', '.join(sealed)}）。以後、変更を検出します。")
    else:
        seal = guard.check(home, cfg)
        add("ok" if seal["state"] == "intact" else "fail", "seal",
            "旧コードは取り込み時から変わっていません。" if seal["state"] == "intact"
            else f"旧コードが変わっています（{seal['count']} 件: {', '.join(seal['changed'][:3])}）。意図した変更なら `cm doctor --reseal`。")
    settings = inside(home, ".claude/settings.json")
    legacy_paths = [c["path"] for c in cfg["components"] if c["side"] == "legacy"]
    if settings.is_file() and all(p.strip("/") in settings.read_text(encoding="utf-8", errors="replace") for p in legacy_paths):
        add("ok", "permissions", ".claude/settings.json が旧コードへの書き込みを拒否しています。")
    else:
        add("warn", "permissions", "旧コードへの書き込みを拒否する権限規則がありません。.claude/settings.json の permissions.deny に "
            + ", ".join(f'"Edit(/{p.strip("/")}/**)"' for p in legacy_paths) + " を入れると、規則でも守れます。")
    kinds = set()
    for f in sorted(inside(home, MIGRATION).glob("*/scenarios.json")) if inside(home, MIGRATION).is_dir() else []:
        kinds |= {s.get("kind", "http") for s in (read(f) or {}).get("scenarios", [])}
    if "browser" in kinds:
        ok = subprocess.run([sys.executable, "-c", "import playwright"], capture_output=True).returncode == 0
        add("ok" if ok else "fail", "playwright", "Playwright が使えます。" if ok else "browser のシナリオがありますが、Playwright がありません（`pip install playwright` と `playwright install chromium`）。")
    if run:
        for side in ("legacy", "target"):
            try:
                with observe.running(home, cfg, side):
                    for c in (c for c in cfg["components"] if c["side"] == side):
                        if c.get("testOnly") and "reset" in (c.get("commands") or {}):
                            observe.run_command(home, c, "reset")
                add("ok", f"run-{side}", f"{side}: 起動と reset を実行できました。")
            except Problem as exc:
                add("fail", f"run-{side}", f"{side}: {exc}")
    return rows


def run(home: Path, cfg: dict, do_run: bool = False, reseal: bool = False) -> dict:
    if reseal:
        guard.seal(home, cfg, renew=True)
        event(home, cmd="doctor", note="旧コードの記録を取り直しました（人が意図した変更として承認）")
    rows = checks(home, cfg, do_run)
    result = {"ok": not any(r["level"] == "fail" for r in rows), "checks": rows}
    save(inside(home, STATE / "doctor.json"), result)
    return result
