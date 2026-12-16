"""Preflight: is this machine and this configuration able to do the work? Every check is a fact read from disk or a probe."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import env, guard, observe, packs, project
from .core import MIGRATION, STATE, Problem, event, inside, read, save


def checks(home: Path, cfg: dict, run: bool = False, seal: bool = True) -> list[dict]:
    """Every check, as rows. Without ``seal`` (right after the setup is saved) the legacy code is not recorded yet:
    the first baseline records it."""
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
            add("warn", f"{side}-pack", f"{side} 側に有効なパックがありません。技術固有のガイドなしで進めます（create-pack で追加できます）。")
    for c in cfg["components"]:
        root = inside(home, c["path"])
        cid = c["id"]
        if not root.is_dir() or not any(root.iterdir()):
            if c["side"] == "target":  # created in modernize-migrate, which also registers its commands
                add("ok", f"{cid}-path", f"{cid}: 新コード {c['path']}/ はまだありません。modernize-migrate で作成し、起動・テストのコマンドもそのときに登録します。")
            else:
                add("fail", f"{cid}-path", f"{cid}: {c['path']} が存在しないか、空です。")
            continue
        for art in c.get("artifacts", []):
            if not inside(home, art).exists():
                add("warn", f"{cid}-artifacts", f"{cid}: artifacts に登録された {art} が見つかりません。")
        commands = c.get("commands") or {}
        if c.get("url"):
            up = observe.is_up(c["url"])
            if up:
                add("ok", f"{cid}-up", f"{cid}: {c['url']} は起動済みです（cm からは停止しません）。")
            elif "start" in commands:
                add("ok", f"{cid}-start", f"{cid}: 停止しています。commands.start で起動できます（--run を付けると実際に起動を試します）。")
            else:
                add("fail" if c["side"] == "legacy" else "warn", f"{cid}-down",
                    f"{cid}: {c['url']} が応答しません。システムを起動してから確認し直してください（cm から起動させる場合は commands.start を登録します）。")
            if not c.get("testOnly"):
                add("warn", f"{cid}-testonly", f"{cid}: testOnly が false です。更新を伴うシナリオは実行できません。")
            elif "reset" not in commands:
                add("warn", f"{cid}-reset", f"{cid}: testOnly は true ですが、commands.reset が登録されていません。更新を伴うシナリオは実行できません。")
        if c["side"] == "target":
            if "test" not in commands:
                add("warn", f"{cid}-test", f"{cid}: commands.test が登録されていません。新システムのテストと canary（テストが誤りを検出できるかの確認）は実行されません（modernize-migrate で登録します）。")
            elif not c.get("testReports"):
                add("warn", f"{cid}-reports", f"{cid}: testReports が登録されていません。テストの件数を確認できないため、0 件でも気付けません。")
    bad = env.load(home)
    if bad:
        add("warn", "env-file", f".env の {', '.join(map(str, bad[:5]))} 行目を読めません（NAME=値 の形にしてください）。")
    for name in env.names(cfg):
        where = env.source(name)
        add("ok" if where else "warn", f"env-{name}", f"環境変数 {name}: " + (f"設定されています（{where}）。" if where
                                                                           else "値がありません。作業フォルダの .env に書いてください（Git には登録されません）。"))
    for pack in active:  # what each pack's tools can do on this machine
        for row in packs.run_check(cfg, pack):
            add(row["level"], row["id"], row["text"])
    sealed = guard.seal(home, cfg) if seal else []
    if sealed:
        add("ok", "seal", f"旧コードの記録を作成しました（{', '.join(sealed)}）。以後、旧コードが変更されると検出します。")
    elif not inside(home, guard.SEAL).exists():
        add("ok", "seal", "旧コードの記録はまだありません。最初のベースラインのとき（または `cm doctor`）に記録します。")
    else:
        seal = guard.check(home, cfg)
        add("ok" if seal["state"] == "intact" else "fail", "seal",
            "旧コードは記録時から変更されていません。" if seal["state"] == "intact"
            else f"旧コードが変更されています（{seal['count']} 件: {', '.join(seal['changed'][:3])}）。意図した変更であれば `cm doctor --reseal` で記録を取り直してください。")
    settings = inside(home, ".claude/settings.json")
    legacy_paths = [c["path"] for c in cfg["components"] if c["side"] == "legacy"]
    if settings.is_file() and all(p.strip("/") in settings.read_text(encoding="utf-8", errors="replace") for p in legacy_paths):
        add("ok", "permissions", ".claude/settings.json で旧コードへの書き込みが拒否されています。")
    else:
        add("warn", "permissions", "旧コードへの書き込みを拒否する deny ルールがありません。.claude/settings.json の permissions.deny に "
            + ", ".join(f'"Edit(/{p.strip("/")}/**)"' for p in legacy_paths) + " を追加すると、権限設定でも旧コードを保護できます。")
    kinds = set()
    for f in sorted(inside(home, MIGRATION).glob("*/scenarios.json")) if inside(home, MIGRATION).is_dir() else []:
        kinds |= {s.get("kind", "http") for s in (read(f) or {}).get("scenarios", [])}
    if "browser" in kinds:
        ok = subprocess.run([sys.executable, "-c", "import playwright"], capture_output=True).returncode == 0
        add("ok" if ok else "fail", "playwright", "Playwright が使えます。" if ok else "browser シナリオがありますが、Playwright がインストールされていません（`pip install playwright` と `playwright install chromium` を実行してください）。")
    if run:
        for side in ("legacy", "target"):
            try:
                with observe.running(home, cfg, side):
                    for c in (c for c in cfg["components"] if c["side"] == side):
                        if c.get("testOnly") and "reset" in (c.get("commands") or {}):
                            observe.run_command(home, c, "reset")
                add("ok", f"run-{side}", f"{side}: 起動と reset に成功しました。")
            except Problem as exc:
                add("fail", f"run-{side}", f"{side}: {exc}")
    return rows


def run(home: Path, cfg: dict, do_run: bool = False, reseal: bool = False, seal: bool = True) -> dict:
    if reseal:
        guard.seal(home, cfg, renew=True)
        event(home, cmd="doctor", note="旧コードの記録を取り直しました（意図した変更として承認済み）")
    rows = checks(home, cfg, do_run, seal)
    result = {"ok": not any(r["level"] == "fail" for r in rows), "checks": rows}
    save(inside(home, STATE / "doctor.json"), result)
    return result
