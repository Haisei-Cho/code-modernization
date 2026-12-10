"""Command line of the runtime: ``python -m modernize [--host cli|vscode] <subcommand>``.

Exit codes: 0 done; 1 nothing to act on (e.g. no system yet); 2 invalid input or refused.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modernize import config as config_mod
from modernize import host as host_mod
from modernize import intent as intent_mod
from modernize import scan as scan_mod
from modernize import state as state_mod
from modernize.i18n import t


def _workspace_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="workspace root (default: current directory)")


def _system_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("system", nargs="?", help="system name (default: config, or the only one found)")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modernize", description="code-modernization runtime")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__import__('modernize').__version__}")
    parser.add_argument("--host", choices=host_mod.HOSTS, help="which Copilot the output is for (default: cli)")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="where the modernization stands and the next command")
    _system_arg(status)
    _workspace_arg(status)
    status.add_argument("--json", action="store_true", help="machine-readable output")
    status.set_defaults(handler=_status)

    report = sub.add_parser("report", help="REPORT.html")
    report_sub = report.add_subparsers(dest="report_command", required=True)
    report_build = report_sub.add_parser("build", help="rebuild analysis/<system>/REPORT.html from disk")
    _system_arg(report_build)
    _workspace_arg(report_build)
    report_build.add_argument("--out", type=Path, help="write the page here instead")
    report_build.set_defaults(handler=_report_build)

    cfg = sub.add_parser("config", help=".modernize/config.json")
    cfg_sub = cfg.add_subparsers(dest="config_command", required=True)
    cfg_init = cfg_sub.add_parser("init", help="create the file, or add missing keys; never overwrites a value")
    _workspace_arg(cfg_init)
    cfg_init.add_argument("--system", help="system to follow")
    cfg_init.add_argument("--legacy-dir", help="directory holding the legacy systems")
    cfg_init.set_defaults(handler=_config_init)
    cfg_get = cfg_sub.add_parser("get", help="print the effective settings as JSON")
    _workspace_arg(cfg_get)
    cfg_get.set_defaults(handler=_config_get)
    cfg_set = cfg_sub.add_parser("set", help="change one setting")
    cfg_set.add_argument("key", choices=sorted(config_mod.SCHEMA))
    cfg_set.add_argument("value")
    _workspace_arg(cfg_set)
    cfg_set.set_defaults(handler=_config_set)

    intent = sub.add_parser("intent", help="what the person wants, recorded once")
    intent_sub = intent.add_subparsers(dest="intent_command", required=True)
    intent_write = intent_sub.add_parser("write", help="record the answers from a JSON file")
    intent_write.add_argument("system")
    intent_write.add_argument("--file", type=Path, required=True, help="JSON file with the answers")
    intent_write.add_argument("--replace", action="store_true", help="overwrite an intent already recorded")
    _workspace_arg(intent_write)
    intent_write.set_defaults(handler=_intent_write)

    road = sub.add_parser("road", help="the commands ahead for the recorded intent")
    _system_arg(road)
    _workspace_arg(road)
    road.set_defaults(handler=_road)

    scan = sub.add_parser("scan", help="languages, files and lines of a code tree")
    scan.add_argument("path", type=Path)
    scan.add_argument("--json", action="store_true", help="machine-readable output")
    scan.set_defaults(handler=_scan)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    args.host = host_mod.resolve(args.host)
    return args.handler(args)


def _err(text: str) -> None:
    sys.stderr.write(text + "\n")


def _language(root: Path) -> str:
    return config_mod.load(root.resolve()).language if root.is_dir() else "ja"


def _check_workspace(root: Path) -> bool:
    if root.is_dir():
        return True
    _err(t("ja", "error.no_workspace", path=str(root)))
    return False


def _read_state(args: argparse.Namespace) -> state_mod.WorkspaceState | None:
    try:
        return state_mod.read(args.workspace, args.system, args.host)
    except ValueError:
        _err(t(_language(args.workspace), "error.invalid_system", system=args.system))
        return None


# ---------------------------------------------------------------- status

def _status(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    ws = _read_state(args)
    if ws is None:
        return 2

    lang = ws.config.language
    reason = t(lang, ws.next.reason, **ws.next.reason_values)
    goal = ws.intent.goal if ws.intent else None
    if args.json:
        payload = {
            "workspace": str(ws.root),
            "host": ws.host,
            "language": lang,
            "systems": list(ws.systems),
            "system": ws.system,
            "goal": goal,
            "stages": [{"id": s.id, "artifact": s.artifact, "done": s.done} for s in ws.stages],
            "next": {"command": ws.next.command, "reason": reason},
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    lines = [t(lang, "status.title"), "", t(lang, "status.workspace", path=str(ws.root))]
    lines.append(t(lang, "status.system", system=ws.system) if ws.system else t(lang, "status.no_system"))
    if goal:
        lines.append(t(lang, "status.goal", goal=t(lang, f"goal.{goal}")))
    lines += ["", t(lang, "status.table_header")]
    for s in ws.stages:
        mark = t(lang, "status.done" if s.done else "status.missing")
        lines.append(t(lang, "status.row", stage=t(lang, f"stage.{s.id}"), artifact=s.artifact, mark=mark))
    lines += ["", t(lang, "status.next", command=ws.next.command), t(lang, "status.reason", reason=reason)]
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------- report

def _report_build(args: argparse.Namespace) -> int:
    from modernize import report

    if not _check_workspace(args.workspace):
        return 2
    lang = _language(args.workspace)
    try:
        path = report.build(args.workspace, args.system, args.out, host=args.host)
    except ValueError:
        _err(t(lang, "error.invalid_system", system=args.system))
        return 2
    except report.NothingToReport as reason:
        _err(str(reason))
        return 1
    print(t(lang, "report.written", path=str(path)))
    return 0


# ---------------------------------------------------------------- config

def _config_init(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    values = {}
    if args.system:
        try:
            values["system"] = state_mod.check_system(args.system)
        except ValueError:
            _err(t(_language(args.workspace), "error.invalid_system", system=args.system))
            return 2
    if args.legacy_dir:
        values["legacyDir"] = args.legacy_dir
    path, created = config_mod.init(args.workspace.resolve(), **values)
    print(t(_language(args.workspace), "config.created" if created else "config.kept", path=str(path)))
    return 0


def _config_get(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    cfg = config_mod.load(args.workspace.resolve())
    print(json.dumps({"system": cfg.system, "track": cfg.track, "panel": cfg.panel, "xray": cfg.xray,
                      "legacyDir": cfg.legacy_dir, "language": cfg.language}, ensure_ascii=False, indent=2))
    return 0


def _config_set(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    lang = _language(args.workspace)
    if args.key == "system" and args.value:
        try:
            state_mod.check_system(args.value)
        except ValueError:
            _err(t(lang, "error.invalid_system", system=args.value))
            return 2
    try:
        path = config_mod.set_value(args.workspace.resolve(), args.key, args.value)
    except config_mod.ConfigError as error:
        allowed = config_mod.SCHEMA[error.key][0]
        choices = ", ".join(allowed) if isinstance(allowed, tuple) else "true, false" if allowed is bool else "…"
        _err(t(lang, "config.invalid", key=error.key, value=error.value, allowed=choices))
        return 2
    print(t(_language(args.workspace), "config.updated", key=args.key, path=str(path)))
    return 0


# ---------------------------------------------------------------- intent and road

def _intent_write(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    lang = _language(args.workspace)
    try:
        system = state_mod.check_system(args.system)
    except ValueError:
        _err(t(lang, "error.invalid_system", system=args.system))
        return 2
    try:
        raw = json.loads(args.file.read_text(encoding="utf-8-sig"))
    except OSError:
        _err(t(lang, "intent.error.file", path=str(args.file)))
        return 2
    except ValueError:
        _err(t(lang, "intent.error.json", path=str(args.file)))
        return 2
    folder = args.workspace.resolve() / state_mod.ANALYSIS_DIR / system
    try:
        intent_mod.write(folder, system, raw, lang, replace=args.replace)
    except intent_mod.IntentError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(t(lang, "intent.written", path=str(folder / intent_mod.INTENT_MD)))
    return 0


def _road(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    ws = _read_state(args)
    if ws is None:
        return 2
    lang = ws.config.language
    if ws.system is None or ws.intent is None:
        _err(t(lang, "road.no_intent", command=host_mod.command(ws.host, "modernize", *([ws.system] if ws.system else []))))
        return 1
    lines = intent_mod.road_lines(ws.system, ws.intent, lang, ws.host)
    lines += ["", t(lang, "status.next", command=ws.next.command),
              t(lang, "status.reason", reason=t(lang, ws.next.reason, **ws.next.reason_values))]
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------- scan

def _scan(args: argparse.Namespace) -> int:
    lang = "ja"
    if not args.path.is_dir():
        _err(t(lang, "scan.not_dir", path=str(args.path)))
        return 2
    result = scan_mod.scan(args.path)
    if args.json:
        print(json.dumps({
            "files": result.files, "lines": result.lines, "truncated": result.truncated,
            "languages": [{"language": n, "files": f, "lines": l} for n, f, l in result.languages],
        }, ensure_ascii=False, indent=2))
        return 0
    if not result.files:
        print(t(lang, "scan.empty", path=str(args.path)))
        return 0
    top = "、".join(t(lang, "scan.language", language=n, files=f, lines=f"{l:,}") for n, f, l in result.languages[:5])
    print(t(lang, "scan.summary", files=f"{result.files:,}", lines=f"{result.lines:,}", languages=top))
    if result.truncated:
        print(t(lang, "scan.truncated"))
    return 0
