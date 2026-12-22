"""The current position and the next command, computed from disk; and REPORT.html."""

from __future__ import annotations

import html
from pathlib import Path

from . import features, flow, harden, packs, progress, project, proof
from .core import CONFIG, EVIDENCE, FEATURES, NEXT, Problem, inside, now, read, save, write_text

PREFIX = "/code-modernization:"
LABEL = {"baseline": "ベースライン確定", "migrate": "実装", "verify": "比較", "decide": "差異の判断", "done": "完了"}


HINTS = {"tests": "commands.test と testReports を登録してください", "rules": "シナリオに、確認する業務ルールの ID（rules）を付けてください",
         "same": "差異を修正するか、理由を記録して受け入れてください（`cm accept`）", "fresh": "`cm probe` で、ベースラインにない入力を 10 ステップ以上、旧と新で比較してください",
         "canary": "この機能の誤りで失敗するテストを追加して、`cm verify` をやり直してください", "untouched": "旧コードの変更を確認してください（`cm doctor`）",
         "baseline": "ベースラインを取り直してください（`cm baseline`）"}


def HINT_FOR(row: dict) -> list[str]:
    checks = (row.get("proof") or {}).get("checks", [])
    return [f"{c['name']}: {c.get('hint') or HINTS.get(c['id'], c['detail'])}" for c in checks if c["status"] != "pass"]


def row_command(row: dict) -> str | None:
    """The command to paste into the agent for this feature, whatever the others are doing."""
    stage = row["stage"]
    if stage == "done":
        return f"{PREFIX}modernize-verify {row['id']}" if row.get("todo") else None
    return f"{PREFIX}modernize-{'verify' if stage == 'decide' else stage} {row['id']}"


def model(home: Path, active: list[dict] | None = None) -> dict:
    if not inside(home, CONFIG).exists():
        return {"system": None, "phase": "intake", "features": [], "active": [],
                "next": {"command": PREFIX + "modernize", "reason": "まず初期設定として、旧コード・設計書・旧システムの URL・新コードの場所を教えてください。"}}
    cfg = project.load(home)
    if active is None:
        active = [{"id": p["id"], "title": p["title"], "reason": p["reason"]} for p in packs.resolve(home, cfg)]
    base = {"system": cfg["system"], "active": active, "features": [],
            "running": [{"run": r["run"], "cmd": r.get("cmd"), "feature": r.get("feature"), "text": progress.describe(r)}
                        for r in progress.active(home)]}
    evidence = inside(home, EVIDENCE)
    if not (evidence.is_dir() and any(evidence.glob("*.json"))):
        return {**base, "phase": "discover", "next": {"command": PREFIX + "modernize-discover",
                "reason": "旧コードの入口をまだ調査していません。機能一覧はこの調査結果をもとに作成します。"}}
    if not inside(home, FEATURES).exists():
        return {**base, "phase": "discover", "next": {"command": PREFIX + "modernize-discover", "reason": "機能一覧がまだ作成されていません。"}}
    doc = features.load(home)
    g = features.graph(home)
    problems = features.check(home, doc, g)
    review = features.pending_review(doc)
    proposed = [f for f in doc["features"] if f["status"] == "proposed"]
    unused = sum(1 for f in proposed if f.get("unused"))
    if problems or proposed:
        reason = (f"機能一覧に問題があります（{len(problems)} 件）: {problems[0]}" if problems
                  else f"確認が必要な機能が {len(review) - unused} 件、未確定の機能が {len(proposed) - unused} 件あります"
                       + (f"。ほかに未使用の候補が {unused} 件あります" if unused else "") + "（確認ポイント G2）。")
        roots = features.roots(g)
        return {**base, "phase": "discover", "gaps": g["gaps"], "review": [f["id"] for f in review], "problems": problems,
                "inventory": {"features": len(doc["features"]), "proposed": len(proposed), "review": len(review),
                           "problems": len(problems), "gaps": len(g["gaps"]),
                           "unreached": {"openFiles": len(roots["open"]), "openEdges": roots["openEdges"],
                                         **({"openViews": len(roots["views"])} if roots["views"] else {}),
                                         "unreachedEdges": roots["unreachedEdges"]}},
                "next": {"command": PREFIX + "modernize-discover", "reason": reason}}
    rows = []
    for f in features.active(doc):
        row = {"id": f["id"], "name": f["name"], **flow.stage(home, cfg, g, f)}
        if row["stage"] in ("done", "decide"):
            row["hardening"] = harden.state(home, f["id"])
        # A new baseline can invalidate the comparison without changing any target files.
        row["proof"] = proof.current(home, f["id"]) if row["stage"] in ("done", "decide") else None
        row["todo"] = HINT_FOR(row)
        row["command"] = row_command(row)
        rows.append(row)
    done = {r["id"] for r in rows if r["stage"] == "done"}
    order = features.order(g, doc, skip=done)
    by_id = {r["id"]: r for r in rows}
    nxt = {"command": None, "reason": "すべての機能が完了しています。"}
    for item in order:
        r = by_id[item["id"]]
        nxt = {"command": f"{PREFIX}modernize-{r['stage'] if r['stage'] != 'decide' else 'verify'} {r['id']}", "feature": r["id"],
               "reason": f"{r['id']} {r['name']}: {r['detail']}（新規モジュール {item['new']}、再利用 {item['reused']}）"}
        break
    if nxt["command"] is None:  # everything is compared: the next work is whatever the proof still lacks
        for r in rows:
            if r["todo"]:
                nxt = {"command": f"{PREFIX}modernize-verify {r['id']}", "feature": r["id"],
                       "reason": f"{r['id']} {r['name']}: 検収は完了していますが、証明に不足があります。{r['todo'][0]}"}
                break
    proven = [r for r in rows if (r.get("proof") or {}).get("verdict") == "PROVEN"]
    stages = {k: sum(1 for r in rows if r["stage"] == k) for k in LABEL}
    return {**base, "phase": "migrate" if order else "finished", "features": rows, "order": order, "gaps": g["gaps"], "next": nxt,
            "counts": {"total": len(rows), "done": len(done), "proven": len(proven), "stages": stages, "gaps": len(g["gaps"])}}


def brief(m: dict) -> dict:
    """What the agent needs to go on: the next command, its feature, the counts and what is running. Everything else is
    in ``--full`` (the live page and REPORT.html read the whole model directly)."""
    nxt = m["next"]
    row = next((r for r in m.get("features", []) if r["id"] == nxt.get("feature")), None)
    current = None
    if row:
        current = {k: row[k] for k in ("id", "name", "stage", "detail", "command", "todo") if k in row}
        if row.get("proof"):
            current["proof"] = row["proof"]["verdict"]
    if m.get("phase") == "discover" and m.get("problems"):
        current = {"problems": m["problems"][:5]}
    return {"system": m["system"], "phase": m["phase"], "next": {k: v for k, v in nxt.items() if k != "feature"},
            "counts": m.get("counts") or m.get("inventory"), "current": current, "running": m.get("running", [])}


def refresh(home: Path) -> bool:
    """After a change to what the work stands on: REPORT.html and the next step, worked out again. False before setup."""
    if not inside(home, CONFIG).exists():
        return False
    data = model(home)
    report(home, data)
    remember(home, data)
    return True


def remember(home: Path, data: dict) -> None:
    """Keep the next step where a hook reads it without working anything out (core.NEXT)."""
    try:
        save(inside(home, NEXT), {"time": now(), "phase": data.get("phase"), "next": data.get("next")})
    except OSError:
        pass


def report(home: Path, data: dict) -> Path:
    e = html.escape
    rows = "".join(f"<tr class='{r['stage']}'><td>{e(r['id'])}</td><td>{e(r['name'])}</td><td>{e(LABEL[r['stage']])}</td><td>{e(r['detail'])}</td><td>{e(r['hardening']['detail']) if r.get('hardening') else ''}</td></tr>"
                   for r in data["features"]) or "<tr><td colspan='5'>機能一覧はまだ確定していません</td></tr>"
    packs_html = "".join(f"<li>{e(p['title'])} <small>({e(p['reason'])})</small></li>" for p in data["active"]) or "<li>有効なパックはありません</li>"
    gaps = "".join(f"<li>{e(g)}</li>" for g in data.get("gaps", [])[:30])
    counts = data.get("counts")
    progress = f"{counts['done']} / {counts['total']} 機能が完了（証明済み {counts.get('proven', 0)}）" if counts else "—"
    page = f"""<!doctype html><html lang="ja"><meta charset="utf-8"><meta http-equiv="refresh" content="5"><title>{e(str(data['system'] or 'code-modernization'))}</title>
<style>body{{font:15px/1.6 system-ui,'Yu Gothic UI',sans-serif;margin:2rem auto;max-width:960px;padding:0 1rem;color:#1b1f24}}
h1{{font-size:1.4rem}}.next{{background:#eef6ff;border-left:4px solid #2f6fdb;padding:.8rem 1rem;margin:1rem 0}}
code{{background:#f2f4f7;padding:.1rem .4rem;border-radius:4px}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #e3e6ea;padding:.4rem .6rem;text-align:left}}tr.done td:nth-child(3){{color:#1a7f37}}
tr.decide td:nth-child(3){{color:#b54708;font-weight:600}}small{{color:#6a737d}}</style>
<h1>{e(str(data['system'] or '未設定'))} — {e(progress)}</h1>
<div class="next"><b>次の操作</b><br><code>{e(data['next']['command'] or '—')}</code><br>{e(data['next']['reason'])}</div>
<h2>機能</h2><table><tr><th>ID</th><th>機能</th><th>段階</th><th>状況</th><th>セキュリティ強化</th></tr>{rows}</table>
<h2>有効なパック</h2><ul>{packs_html}</ul>
{"<h2>未解決の事項（調査の gaps）</h2><ul>" + gaps + "</ul>" if gaps else ""}</html>"""
    path = inside(home, "REPORT.html")
    write_text(path, page)
    return path
