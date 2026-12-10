"""Portfolio mode: many systems measured the same way, for a heat-map a steering committee can sequence from.

Every number is computed here with one method for every system (the metrics of the assessment, plus documentation
coverage); agents only add what needs judgment (dependency freshness, a risk grade and its reason). The page is static
HTML with no script at all. The relative scale index ranks systems; it is never a timeline or a cost.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from pathlib import Path

from modernize import metrics as metrics_mod
from modernize import scan as scan_mod
from modernize import topology as topology_mod

PORTFOLIO_JSON = "portfolio.json"
PORTFOLIO_HTML = "portfolio.html"
RISKS = ("low", "medium", "high", "critical")
LICENSE = re.compile(r"(?i)licen[sc]e|copyright|apache|gnu|mit license|all rights reserved")


def _documented(path: Path) -> bool:
    """Does the file open with a comment that describes it (not just a license header)?"""
    data = scan_mod.read_head(path)
    if not data:
        return False
    head = data[:3000].decode("utf-8", errors="replace")
    comment = re.match(r"\s*(?:/\*+(.*?)\*/|((?:\s*(?://|#|\*|--|').*\n)+)|<!--(.*?)-->)", head, re.S)
    if not comment:
        return False
    text = " ".join(g for g in comment.groups() if g)
    words = re.findall(r"\w+", re.sub(r"[*#/'-]", " ", text))
    return len(words) >= 4 and not LICENSE.search(text)


def scan(parent: Path) -> list[dict]:
    rows = []
    for directory in sorted(p for p in parent.iterdir() if p.is_dir() and not p.name.startswith(".")):
        measured = metrics_mod.measure(directory)
        if not measured.files:
            continue
        files = [p for p, _language in scan_mod.source_files(directory)]
        documented = sum(1 for p in files if _documented(p))
        top = measured.top_files[0] if measured.top_files else {}
        rows.append({
            "system": directory.name,
            "language": measured.languages[0]["language"] if measured.languages else "-",
            "ksloc": measured.ksloc,
            "files": measured.files,
            "complexityPerKsloc": measured.complexity_per_ksloc,
            "mostComplexFile": top.get("path", "-"),
            "mostComplex": top.get("complexity", 0),
            "docCoverage": round(100 * documented / len(files)) if files else 0,
            "architectureDocs": any((directory / n).exists() for n in ("README.md", "README", "docs", "ARCHITECTURE.md")),
            "index": measured.index,
        })
    return rows


def merge_notes(rows: list[dict], notes: list) -> list[dict]:
    """Add the agents' judgment (dependency freshness, risk) to the measured rows; unknown systems are ignored."""
    by_system = {n.get("system"): n for n in notes if isinstance(n, dict)}
    for row in rows:
        note = by_system.get(row["system"], {})
        row["dependencyFreshness"] = str(note.get("dependencyFreshness") or "-")[:80]
        risk = note.get("risk")
        row["risk"] = risk if risk in RISKS else "-"
        row["riskReason"] = str(note.get("riskReason") or "")[:200]
    return rows


def _grade(value: float, low: float, high: float) -> str:
    if value <= low:
        return "g0"
    if value >= high:
        return "g3"
    return "g1" if value < (low + high) / 2 else "g2"


STYLE = """:root{--bg:#f7f7f5;--card:#fff;--text:#1f2328;--muted:#656d76;--line:#d8dee4;--g0:#d6f0dc;--g1:#f3f0c4;--g2:#f7d9b5;--g3:#f4c2c2}
@media (prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#171a21;--text:#e6e8eb;--muted:#9aa3ad;--line:#2d333b;--g0:#1f3a27;--g1:#3a3a1f;--g2:#4a3420;--g3:#4a2222}}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 "Hiragino Sans","Yu Gothic UI","Meiryo",system-ui,sans-serif}
main{max-width:1200px;margin:0 auto;padding:24px 16px}h1{font-size:1.4rem}.muted{color:var(--muted)}
.table{overflow-x:auto}table{border-collapse:collapse;width:100%;background:var(--card)}
th,td{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}th{background:var(--line)}
td.num{text-align:right}.g0{background:var(--g0)}.g1{background:var(--g1)}.g2{background:var(--g2)}.g3{background:var(--g3)}
.recommendation{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:16px 0}
code{font-family:ui-monospace,Consolas,monospace;font-size:.85em}"""


def render(rows: list[dict], recommendation: str, t, language: str) -> str:
    style_hash = "sha256-" + base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode()
    e = html.escape
    risk_grade = {"low": "g0", "medium": "g1", "high": "g2", "critical": "g3"}
    head = [t(language, f"portfolio.col.{c}") for c in ("system", "language", "ksloc", "files", "complexity",
                                                         "most_complex", "freshness", "docs", "index", "risk")]
    body = []
    for row in sorted(rows, key=lambda r: -r["index"]):
        body.append("<tr>" + "".join([
            f"<td>{e(row['system'])}</td>", f"<td>{e(row['language'])}</td>", f"<td class=num>{row['ksloc']}</td>",
            f"<td class=num>{row['files']:,}</td>",
            f"<td class='num {_grade(row['complexityPerKsloc'], 30, 120)}'>{row['complexityPerKsloc']}</td>",
            f"<td><code>{e(row['mostComplexFile'])}</code> ({row['mostComplex']})</td>",
            f"<td>{e(row.get('dependencyFreshness', '-'))}</td>",
            f"<td class='num {_grade(100 - row['docCoverage'], 40, 85)}'>{row['docCoverage']}%"
            f"{'' if row['architectureDocs'] else ' ' + e(t(language, 'portfolio.no_arch_docs'))}</td>",
            f"<td class='num {_grade(row['index'], 20, 200)}'>{row['index']}</td>",
            f"<td class='{risk_grade.get(row.get('risk', ''), '')}'>{e(row.get('risk', '-'))}"
            f"{'<br><span class=muted>' + e(row['riskReason']) + '</span>' if row.get('riskReason') else ''}</td>",
        ]) + "</tr>")
    return "\n".join([
        "<!doctype html>", f'<html lang="{e(language)}">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src '{style_hash}'\">",
        f"<title>{e(t(language, 'portfolio.title'))}</title>", f"<style>{STYLE}</style>", "</head>", "<body><main>",
        f"<h1>{e(t(language, 'portfolio.title'))}</h1>", f"<p class=muted>{e(t(language, 'portfolio.index_note'))}</p>",
        f"<div class=recommendation>{e(recommendation) if recommendation else e(t(language, 'portfolio.no_recommendation'))}</div>",
        "<div class=table><table><thead><tr>" + "".join(f"<th>{e(h)}</th>" for h in head) + "</tr></thead><tbody>",
        *body, "</tbody></table></div>", "</main></body></html>", ""])


def write(folder: Path, rows: list[dict], recommendation: str, t, language: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    topology_mod.write_text(folder / PORTFOLIO_JSON, json.dumps({"systems": rows, "recommendation": recommendation},
                                                                ensure_ascii=False, indent=2) + "\n")
    topology_mod.write_text(folder / PORTFOLIO_HTML, render(rows, recommendation, t, language))
    return folder / PORTFOLIO_HTML
