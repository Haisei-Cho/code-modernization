"""Command line of the runtime: ``python -m modernize <subcommand>``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modernize import state as state_mod
from modernize.i18n import t


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modernize", description="code-modernization runtime")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__import__('modernize').__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="where the modernization stands and the next command")
    status.add_argument("system", nargs="?", help="system name (default: config, or the only one found)")
    status.add_argument("--workspace", type=Path, default=Path.cwd(), help="workspace root (default: current directory)")
    status.add_argument("--json", action="store_true", help="machine-readable output")
    status.set_defaults(handler=_status)

    report = sub.add_parser("report", help="REPORT.html")
    report_sub = report.add_subparsers(dest="report_command", required=True)
    report_build = report_sub.add_parser("build", help="rebuild analysis/<system>/REPORT.html from disk")
    report_build.add_argument("system", nargs="?", help="system name (default: config, or the only one found)")
    report_build.add_argument("--workspace", type=Path, default=Path.cwd(), help="workspace root (default: current directory)")
    report_build.add_argument("--out", type=Path, help="write the page here instead")
    report_build.set_defaults(handler=_report_build)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    return args.handler(args)


def _status(args: argparse.Namespace) -> int:
    root: Path = args.workspace
    if not root.is_dir():
        sys.stderr.write(t("ja", "error.no_workspace", path=str(root)) + "\n")
        return 2
    try:
        ws = state_mod.read(root, args.system)
    except ValueError:
        lang = state_mod.config_mod.load(root.resolve()).language
        sys.stderr.write(t(lang, "error.invalid_system", system=args.system) + "\n")
        return 2

    lang = ws.config.language
    reason = t(lang, ws.next.reason, **ws.next.reason_values)
    if args.json:
        payload = {
            "workspace": str(ws.root),
            "language": lang,
            "systems": list(ws.systems),
            "system": ws.system,
            "stages": [{"id": s.id, "artifact": s.artifact, "done": s.done} for s in ws.stages],
            "next": {"command": ws.next.command, "reason": reason},
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    lines = [t(lang, "status.title"), "", t(lang, "status.workspace", path=str(ws.root))]
    lines.append(t(lang, "status.system", system=ws.system) if ws.system else t(lang, "status.no_system"))
    lines += ["", t(lang, "status.table_header")]
    for s in ws.stages:
        mark = t(lang, "status.done" if s.done else "status.missing")
        lines.append(t(lang, "status.row", stage=t(lang, f"stage.{s.id}"), artifact=s.artifact, mark=mark))
    lines += ["", t(lang, "status.next", command=ws.next.command), t(lang, "status.reason", reason=reason)]
    print("\n".join(lines))
    return 0


def _report_build(args: argparse.Namespace) -> int:
    from modernize import report

    root: Path = args.workspace
    if not root.is_dir():
        sys.stderr.write(t("ja", "error.no_workspace", path=str(root)) + "\n")
        return 2
    lang = state_mod.config_mod.load(root.resolve()).language
    try:
        path = report.build(root, args.system, args.out)
    except ValueError:
        sys.stderr.write(t(lang, "error.invalid_system", system=args.system) + "\n")
        return 2
    except report.NothingToReport as reason:
        sys.stderr.write(f"{reason}\n")
        return 1
    print(t(lang, "report.written", path=str(path)))
    return 0
