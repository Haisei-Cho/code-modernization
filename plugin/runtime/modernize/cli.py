"""Command line of the runtime: ``python -m modernize [--host cli|vscode] <subcommand>``.

Exit codes: 0 done; 1 nothing to act on (e.g. no system yet); 2 invalid input or refused.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modernize import assess as assess_mod
from modernize import buildenv as buildenv_mod
from modernize import config as config_mod
from modernize import preflight as preflight_mod
from modernize import rules as rules_mod
from modernize import source as source_mod
from modernize import topology as topology_mod
from modernize import host as host_mod
from modernize import intent as intent_mod
from modernize import metrics as metrics_mod
from modernize import scan as scan_mod
from modernize import secrets as secrets_mod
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

    src = sub.add_parser("source", help="where a system's code lives (<legacyDir>/<system>)")
    src_sub = src.add_subparsers(dest="source_command", required=True)
    src_link = src_sub.add_parser("link", help="link <legacyDir>/<system> to the code; never copies, never replaces")
    src_link.add_argument("system")
    src_link.add_argument("--source", type=Path, required=True)
    _workspace_arg(src_link)
    src_link.set_defaults(handler=_source_link)
    src_show = src_sub.add_parser("show", help="say where <legacyDir>/<system> points")
    src_show.add_argument("system")
    _workspace_arg(src_show)
    src_show.set_defaults(handler=_source_show)

    benv = sub.add_parser("buildenv", help="where builds run: Docker, the local toolchain, or what to install")
    benv_sub = benv.add_subparsers(dest="buildenv_command", required=True)
    benv_detect = benv_sub.add_parser("detect", help="look (never install) and record the result in the config")
    _system_arg(benv_detect)
    _workspace_arg(benv_detect)
    benv_detect.add_argument("--json", action="store_true", help="machine-readable output")
    benv_detect.set_defaults(handler=_buildenv_detect)
    benv_smoke = benv_sub.add_parser("smoke", help="build and test a copy of the legacy code; record BUILD_CHECK.json")
    _system_arg(benv_smoke)
    _workspace_arg(benv_smoke)
    benv_smoke.add_argument("--timeout", type=int, default=1800, help="seconds (default 1800)")
    benv_smoke.set_defaults(handler=_buildenv_smoke)

    pre = sub.add_parser("preflight", help="PREFLIGHT.md")
    pre_sub = pre.add_subparsers(dest="preflight_command", required=True)
    pre_write = pre_sub.add_parser("write", help="render PREFLIGHT.md from the findings in a JSON file")
    pre_write.add_argument("system")
    pre_write.add_argument("--file", type=Path, required=True)
    _workspace_arg(pre_write)
    pre_write.set_defaults(handler=_preflight_write)

    met = sub.add_parser("metrics", help="inventory and complexity of the legacy code; records metrics.json")
    _system_arg(met)
    _workspace_arg(met)
    met.add_argument("--json", action="store_true", help="machine-readable output")
    met.set_defaults(handler=_metrics)

    sec = sub.add_parser("secrets", help="where a credential inventory may be written")
    sec_sub = sec.add_subparsers(dest="secrets_command", required=True)
    sec_guard = sec_sub.add_parser("guard", help="prepare analysis/.gitignore and print where SECRETS.local.md goes")
    _system_arg(sec_guard)
    _workspace_arg(sec_guard)
    sec_guard.set_defaults(handler=_secrets_guard)

    ass = sub.add_parser("assess", help="ASSESSMENT.md")
    ass_sub = ass.add_subparsers(dest="assess_command", required=True)
    ass_check = ass_sub.add_parser("check", help="required sections, a usable recommendation, no credential values")
    _system_arg(ass_check)
    _workspace_arg(ass_check)
    ass_check.set_defaults(handler=_assess_check)

    topo = sub.add_parser("topology", help="topology.json: check, describe and render the map")
    topo_sub = topo.add_subparsers(dest="topology_command", required=True)
    topo_check = topo_sub.add_parser("check", help="schema and cross-references of topology.json")
    _system_arg(topo_check)
    _workspace_arg(topo_check)
    topo_check.set_defaults(handler=_topology_check)
    topo_render = topo_sub.add_parser("render", help="write TOPOLOGY.html and the Mermaid diagrams")
    _system_arg(topo_render)
    _workspace_arg(topo_render)
    topo_render.set_defaults(handler=_topology_render)
    topo_packets = topo_sub.add_parser("packets", help="evidence packets for describing nodes (JSON on stdout or --out)")
    _system_arg(topo_packets)
    _workspace_arg(topo_packets)
    topo_packets.add_argument("--top", type=int, default=topology_mod.DESCRIBE_DEFAULT,
                              help="the largest N nodes by loc (0 = all)")
    topo_packets.add_argument("--out", type=Path, help="write the packets to this JSON file")
    topo_packets.set_defaults(handler=_topology_packets)
    topo_describe = topo_sub.add_parser("describe", help="merge node descriptions backed by their packets")
    _system_arg(topo_describe)
    _workspace_arg(topo_describe)
    topo_describe.add_argument("--file", type=Path, required=True, help='JSON list of {"id", "description"}')
    topo_describe.set_defaults(handler=_topology_describe)

    rul = sub.add_parser("rules", help="business rules: shards, citation check, save/merge, render")
    rul_sub = rul.add_subparsers(dest="rules_command", required=True)
    rul_shards = rul_sub.add_parser("shards", help="cut the code into shards for per-module extraction")
    _system_arg(rul_shards)
    _workspace_arg(rul_shards)
    rul_shards.add_argument("--pattern", default="", help="only files or modules matching this pattern")
    rul_shards.add_argument("--json", action="store_true", help="print the shard list")
    rul_shards.set_defaults(handler=_rules_shards)
    rul_check = rul_sub.add_parser("check", help="refuse candidate rules whose citation points nowhere or at comments")
    rul_check.add_argument("system")
    rul_check.add_argument("--file", type=Path, required=True, help="JSON list of candidate rule cards")
    rul_check.add_argument("--out", type=Path, required=True, help='write {"passed": [...], "refused": [...]} here')
    _workspace_arg(rul_check)
    rul_check.set_defaults(handler=_rules_check)
    rul_save = rul_sub.add_parser("save", help="save (or --merge) a run's result as rules_result.json")
    rul_save.add_argument("system")
    rul_save.add_argument("--file", type=Path, required=True, help="the run's result JSON")
    rul_save.add_argument("--merge", action="store_true", help="merge into the saved result instead of replacing it")
    rul_save.add_argument("--drop-unchecked", action="store_true",
                          help="move rules whose citation fails the check to rejectedRules instead of refusing the result")
    _workspace_arg(rul_save)
    rul_save.set_defaults(handler=_rules_save)
    rul_render = rul_sub.add_parser("render", help="write BUSINESS_RULES.md and DATA_OBJECTS.md")
    _system_arg(rul_render)
    _workspace_arg(rul_render)
    rul_render.set_defaults(handler=_rules_render)

    rev = sub.add_parser("review", help="a person's verdicts on business rules (RULE_REVIEWS.json)")
    rev_sub = rev.add_subparsers(dest="review_command", required=True)
    rev_list = rev_sub.add_parser("list", help="the rules to ask about")
    _system_arg(rev_list)
    _workspace_arg(rev_list)
    rev_list.add_argument("--scope", default="flagged", choices=["flagged", "p0", "all"])
    rev_list.add_argument("--include-decided", action="store_true", help="also rules that already have a verdict")
    rev_list.add_argument("--json", action="store_true", help="machine-readable output")
    rev_list.set_defaults(handler=_review_list)
    rev_record = rev_sub.add_parser("record", help="record verdicts (one with --rule, or many with --file)")
    rev_record.add_argument("system")
    rev_record.add_argument("--rule")
    rev_record.add_argument("--verdict", choices=["confirmed", "wrong", "discuss"])
    rev_record.add_argument("--note", help="the reviewer's own words")
    rev_record.add_argument("--file", type=Path, help='JSON list of {"rule", "verdict", "note"?}')
    _workspace_arg(rev_record)
    rev_record.set_defaults(handler=_review_record)
    rev_undo = rev_sub.add_parser("undo", help="take a verdict back")
    rev_undo.add_argument("system")
    rev_undo.add_argument("--rule", required=True)
    _workspace_arg(rev_undo)
    rev_undo.set_defaults(handler=_review_undo)
    rev_lines = rev_sub.add_parser("lines", help="show the cited legacy lines of a rule")
    rev_lines.add_argument("system")
    rev_lines.add_argument("--rule", required=True)
    _workspace_arg(rev_lines)
    rev_lines.set_defaults(handler=_review_lines)

    bri = sub.add_parser("brief", help="MODERNIZATION_BRIEF.md: check, approval state, sign")
    bri_sub = bri.add_subparsers(dest="brief_command", required=True)
    bri_check = bri_sub.add_parser("check", help="sections, phases, module ids, a contract free of disputed rules")
    _system_arg(bri_check)
    _workspace_arg(bri_check)
    bri_check.set_defaults(handler=_brief_check)
    bri_state = bri_sub.add_parser("state", help="is the brief approved, and is it still the text that was approved?")
    _system_arg(bri_state)
    _workspace_arg(bri_state)
    bri_state.set_defaults(handler=_brief_state)
    bri_sign = bri_sub.add_parser("sign", help="record a person's approval of the brief as it stands")
    bri_sign.add_argument("system")
    bri_sign.add_argument("--name", required=True, help="the approver's name")
    bri_sign.add_argument("--covers", required=True, choices=["phase1", "full"])
    _workspace_arg(bri_sign)
    bri_sign.set_defaults(handler=_brief_sign)

    gat = sub.add_parser("gate", help="may a build command run (on a module)?")
    gat_sub = gat.add_subparsers(dest="gate_command", required=True)
    gat_check = gat_sub.add_parser("check", help="exit 0 when allowed, 2 with the reasons when not")
    gat_check.add_argument("system")
    gat_check.add_argument("--command", required=True, choices=["modernize-transform", "modernize-uplift", "modernize-reimagine"])
    gat_check.add_argument("--module", help="the module id (from topology.json) about to be built")
    _workspace_arg(gat_check)
    gat_check.set_defaults(handler=_gate_check)

    mod = sub.add_parser("modules", help="built modules: list, pick the next, run their tests, check their notes")
    mod_sub = mod.add_subparsers(dest="modules_command", required=True)
    mod_list = mod_sub.add_parser("list", help="every module of the brief with its state and test results")
    _system_arg(mod_list)
    _workspace_arg(mod_list)
    mod_list.add_argument("--json", action="store_true")
    mod_list.set_defaults(handler=_modules_list)
    mod_pick = mod_sub.add_parser("pick", help="the first module of the earliest phase of a command not built yet")
    mod_pick.add_argument("system")
    mod_pick.add_argument("--command", required=True, choices=["modernize-transform", "modernize-uplift", "modernize-reimagine"])
    _workspace_arg(mod_pick)
    mod_pick.set_defaults(handler=_modules_pick)
    mod_test = mod_sub.add_parser("test", help="run a built module's tests (Docker or local) and read the reports")
    mod_test.add_argument("system")
    mod_test.add_argument("--module", required=True)
    mod_test.add_argument("--timeout", type=int, default=1800)
    _workspace_arg(mod_test)
    mod_test.set_defaults(handler=_modules_test)
    mod_notes = mod_sub.add_parser("notes-check", help="TRANSFORMATION_NOTES.md carries the evidence")
    mod_notes.add_argument("system")
    mod_notes.add_argument("--module", required=True)
    _workspace_arg(mod_notes)
    mod_notes.set_defaults(handler=_modules_notes)

    ver = sub.add_parser("verify", help="independent proof: compare outputs, trace rules to tests, the proof pack")
    ver_sub = ver.add_subparsers(dest="verify_command", required=True)
    ver_compare = ver_sub.add_parser("compare", help="judge a cases.json byte by byte (masks, tolerance, approvals)")
    ver_compare.add_argument("cases", type=Path)
    ver_compare.add_argument("--out", type=Path, help="write the result here (default: EQUIVALENCE.json beside it)")
    ver_compare.set_defaults(handler=_verify_compare)
    ver_trace = ver_sub.add_parser("trace", help="which rules of a module the tests name, and with what evidence")
    ver_trace.add_argument("system")
    ver_trace.add_argument("--module", required=True)
    ver_trace.add_argument("--junit", action="append", default=[], help="a JUnit XML file or folder of a run")
    _workspace_arg(ver_trace)
    ver_trace.set_defaults(handler=_verify_trace)
    ver_pack = ver_sub.add_parser("pack", help="compute the verdicts and write VERIFICATION.md / .json")
    ver_pack.add_argument("system")
    ver_pack.add_argument("--module")
    _workspace_arg(ver_pack)
    ver_pack.set_defaults(handler=_verify_pack)
    ver_serve = ver_sub.add_parser("serve", help="start the legacy or the new side in Docker on a loopback port")
    ver_serve.add_argument("system")
    ver_serve.add_argument("--side", choices=["legacy", "new"], required=True)
    ver_serve.add_argument("--module", help="the built module to start (the new side)")
    ver_serve.add_argument("--port", type=int, help="the host port (default: a free one)")
    ver_serve.add_argument("--timeout", type=int, default=900, help="seconds to wait for the first HTTP answer")
    ver_serve.add_argument("--no-build", action="store_true", help="legacy: reuse the WAR of the last serve")
    _workspace_arg(ver_serve)
    ver_serve.set_defaults(handler=_verify_serve)
    ver_record = ver_sub.add_parser("record", help="send the inputs to both served sides, save the outputs, compare")
    ver_record.add_argument("system")
    ver_record.add_argument("--module", required=True)
    ver_record.add_argument("--inputs", type=Path, required=True, help="the request sequences (JSON)")
    ver_record.add_argument("--kind", choices=["fresh", "development"], default="fresh")
    _workspace_arg(ver_record)
    ver_record.set_defaults(handler=_verify_record)
    ver_stop = ver_sub.add_parser("stop", help="stop what verify serve started")
    ver_stop.add_argument("system")
    ver_stop.add_argument("--side", choices=["legacy", "new"])
    _workspace_arg(ver_stop)
    ver_stop.set_defaults(handler=_verify_stop)

    sec_c = sub.add_parser("security", help="hardening: check SECURITY_FINDINGS.md and the remediation patch")
    sec_c_sub = sec_c.add_subparsers(dest="security_command", required=True)
    sec_check = sec_c_sub.add_parser("check", help="sections, no credential values, the patch applies (dry run)")
    _system_arg(sec_check)
    _workspace_arg(sec_check)
    sec_check.set_defaults(handler=_security_check)

    upl = sub.add_parser("uplift", help="same-stack uplift: working copy, delta catalog, baseline, diff, checks")
    upl_sub = upl.add_subparsers(dest="uplift_command", required=True)
    upl_copy = upl_sub.add_parser("workcopy", help="copy the legacy tree to modernized/<system>-uplifted once")
    upl_copy.add_argument("system")
    _workspace_arg(upl_copy)
    upl_copy.set_defaults(handler=_uplift_workcopy)
    upl_cat = upl_sub.add_parser("catalog-check", help="DELTA_CATALOG.md: categories, fixes, sites that exist")
    upl_cat.add_argument("system")
    _workspace_arg(upl_cat)
    upl_cat.set_defaults(handler=_uplift_catalog)
    upl_base = upl_sub.add_parser("baseline", help="record the old runtime's test results as the baseline")
    upl_base.add_argument("system")
    upl_base.add_argument("--junit", action="append", default=[], help="JUnit XML file or folder of the old run")
    upl_base.add_argument("--target-only", default="", help="why the old runtime cannot run here")
    _workspace_arg(upl_base)
    upl_base.set_defaults(handler=_uplift_baseline)
    upl_diff = upl_sub.add_parser("diff", help="a run on the new version against the baseline")
    upl_diff.add_argument("system")
    upl_diff.add_argument("--junit", action="append", default=[], required=True)
    _workspace_arg(upl_diff)
    upl_diff.set_defaults(handler=_uplift_diff)
    upl_checks = upl_sub.add_parser("checks", help="tests kept, silent deltas pinned by a test")
    upl_checks.add_argument("system")
    _workspace_arg(upl_checks)
    upl_checks.set_defaults(handler=_uplift_checks)

    rei = sub.add_parser("reimagine", help="rebuild on a new architecture: spec, architecture, approval, services")
    rei_sub = rei.add_subparsers(dest="reimagine_command", required=True)
    rei_spec = rei_sub.add_parser("spec-check", help="AI_NATIVE_SPEC.md sections, an ER diagram, no credential values")
    rei_spec.add_argument("system")
    _workspace_arg(rei_spec)
    rei_spec.set_defaults(handler=_reimagine_spec)
    rei_arch = rei_sub.add_parser("architecture-check", help="REIMAGINED_ARCHITECTURE.md sections, services, every P0 rule housed")
    rei_arch.add_argument("system")
    _workspace_arg(rei_arch)
    rei_arch.set_defaults(handler=_reimagine_arch)
    rei_approve = rei_sub.add_parser("approve", help="record a person's approval of the architecture as it stands")
    rei_approve.add_argument("system")
    rei_approve.add_argument("--name", required=True)
    _workspace_arg(rei_approve)
    rei_approve.set_defaults(handler=_reimagine_approve)
    rei_services = rei_sub.add_parser("services", help="the services, as JSON (args for the scaffold workflow) or with state")
    rei_services.add_argument("system")
    rei_services.add_argument("--json", action="store_true")
    _workspace_arg(rei_services)
    rei_services.set_defaults(handler=_reimagine_services)

    port = sub.add_parser("portfolio", help="many systems measured the same way: a heat-map")
    port_sub = port.add_subparsers(dest="portfolio_command", required=True)
    port_scan = port_sub.add_parser("scan", help="measure every subfolder of a directory; write portfolio.json/.html")
    port_scan.add_argument("parent", type=Path)
    _workspace_arg(port_scan)
    port_scan.add_argument("--json", action="store_true", help="print the rows (args for the survey workflow)")
    port_scan.set_defaults(handler=_portfolio_scan)
    port_render = port_sub.add_parser("render", help="add the surveyors' notes and the recommendation, re-render")
    _workspace_arg(port_render)
    port_render.add_argument("--notes", type=Path, help='JSON list of {"system", "dependencyFreshness", "risk", "riskReason"}')
    port_render.add_argument("--recommendation", default="", help="2-3 sentences: which system goes first and why")
    port_render.set_defaults(handler=_portfolio_render)

    wf = sub.add_parser("workflows", help="the plugin's dynamic workflows for Copilot CLI")
    wf_sub = wf.add_subparsers(dest="workflows_command", required=True)
    wf_status = wf_sub.add_parser("status", help="are the workflows installed in this workspace?")
    _workspace_arg(wf_status)
    wf_status.set_defaults(handler=_workflows_status)
    wf_install = wf_sub.add_parser("install", help="copy them to .github/extensions/code-modernization/")
    _workspace_arg(wf_install)
    wf_install.set_defaults(handler=_workflows_install)

    dash = sub.add_parser("dashboard", help="the local progress dashboard")
    dash_sub = dash.add_subparsers(dest="dashboard_command", required=True)
    dash_open = dash_sub.add_parser("open", help="start the dashboard in the background if needed and open it")
    _system_arg(dash_open)
    _workspace_arg(dash_open)
    dash_open.add_argument("--no-browser", action="store_true", help="only start it and print the address")
    dash_open.set_defaults(handler=_dashboard_open)
    dash_serve = dash_sub.add_parser("serve", help="run the dashboard server in the foreground")
    _workspace_arg(dash_serve)
    dash_serve.add_argument("--port", type=int, default=0, help="port on 127.0.0.1 (default: any free port)")
    dash_serve.set_defaults(handler=_dashboard_serve)
    dash_stop = dash_sub.add_parser("stop", help="stop the dashboard of this workspace")
    _workspace_arg(dash_stop)
    dash_stop.set_defaults(handler=_dashboard_stop)

    hook = sub.add_parser("hook", help="Copilot hook handlers (event JSON on stdin, JSON on stdout)")
    hook.add_argument("event", choices=["session-start", "post-tool-use", "post-tool-use-failure"])
    hook.set_defaults(handler=_hook)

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


# ---------------------------------------------------------------- source

def _system_or_fail(args: argparse.Namespace, lang: str) -> str | None:
    try:
        return state_mod.check_system(args.system)
    except ValueError:
        _err(t(lang, "error.invalid_system", system=args.system))
        return None


def _say_location(lang: str, location: source_mod.Location) -> None:
    if location.target is None:
        print(t(lang, "source.plain", path=str(location.path)))
    else:
        key = "source.created" if location.created else "source.points"
        print(t(lang, key, path=str(location.path), target=str(location.target)))


def _source_link(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    cfg = config_mod.load(root)
    system = _system_or_fail(args, cfg.language)
    if system is None:
        return 2
    try:
        location = source_mod.link(root, cfg.legacy_dir, system, args.source)
    except source_mod.SourceError as error:
        _err(t(cfg.language, error.key, **error.values))
        return 2
    _say_location(cfg.language, location)
    return 0


def _source_show(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    cfg = config_mod.load(root)
    system = _system_or_fail(args, cfg.language)
    if system is None:
        return 2
    location = source_mod.describe(root / cfg.legacy_dir / system)
    if location is None:
        _err(t(cfg.language, "source.missing", path=str(root / cfg.legacy_dir / system)))
        return 1
    _say_location(cfg.language, location)
    return 0


# ---------------------------------------------------------------- buildenv

def _legacy_tree(args: argparse.Namespace) -> tuple[state_mod.WorkspaceState, Path] | None:
    ws = _read_state(args)
    if ws is None:
        return None
    if ws.system is None:
        _err(t(ws.config.language, "report.error.no_system"))
        return None
    tree = ws.root / ws.config.legacy_dir / ws.system
    if not tree.is_dir():
        _err(t(ws.config.language, "source.missing", path=str(tree)))
        return None
    return ws, tree


def _missing_key(item: dict) -> str:
    if item["what"] == "docker":
        return "buildenv.missing.docker_stopped" if item.get("running") else "buildenv.missing.docker"
    if item["what"] in ("java", "build-system"):
        return f"buildenv.missing.{item['what']}"
    return "buildenv.missing.tool"


def _print_detection(lang: str, detection: buildenv_mod.Detection) -> None:
    build = detection.build_system or t(lang, "buildenv.unknown")
    print(t(lang, "buildenv.found", build=build, manifests=", ".join(detection.manifests[:3]) or "-"))
    if detection.jdk:
        print(t(lang, "buildenv.jdk", jdk=detection.jdk))
    docker = detection.docker
    state = "running" if docker["running"] else "stopped" if docker["installed"] else "absent"
    print(t(lang, f"buildenv.docker.{state}"))
    if detection.local.get("tool"):
        print(t(lang, "buildenv.local_tool", tool=detection.local["tool"], java=detection.local.get("java") or "-"))
    print(t(lang, f"buildenv.mode.{detection.mode}", image=detection.image or "-",
            tool=detection.local.get("tool") or "-"))
    for item in detection.missing:
        print(t(lang, _missing_key(item), tool=item["what"], version=item.get("version") or "",
                hint=item.get("hint") or ""))


def _buildenv_detect(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _legacy_tree(args)
    if found is None:
        return 1
    ws, tree = found
    detection = buildenv_mod.detect(tree)
    config_mod.set_build(ws.root, buildenv_mod.to_config(detection))
    if args.json:
        from dataclasses import asdict

        print(json.dumps(asdict(detection), ensure_ascii=False, indent=2))
    else:
        _print_detection(ws.config.language, detection)
    return 0 if detection.mode != "none" else 1


def _buildenv_smoke(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _legacy_tree(args)
    if found is None:
        return 1
    ws, tree = found
    lang = ws.config.language
    detection = buildenv_mod.detect(tree)
    config_mod.set_build(ws.root, buildenv_mod.to_config(detection))
    folder = ws.root / state_mod.ANALYSIS_DIR / ws.system
    print(t(lang, f"buildenv.smoke.start.{detection.mode}", image=detection.image or "-",
            tool=detection.local.get("tool") or "-"), flush=True)
    result = buildenv_mod.smoke(tree, detection, folder / buildenv_mod.LOG_NAME, args.timeout)
    path = buildenv_mod.save_result(folder, detection, result)
    if result.reason:
        _print_detection(lang, detection)
        print(t(lang, result.reason))
        return 1
    if result.ok:
        print(t(lang, "buildenv.smoke.ok", seconds=result.seconds, path=str(path)))
        return 0
    print(t(lang, "buildenv.smoke.failed", code=result.exit_code, log=str(folder / buildenv_mod.LOG_NAME)))
    print(result.log_tail)
    return 1


# ---------------------------------------------------------------- preflight

def _preflight_write(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    lang = config_mod.load(root).language
    system = _system_or_fail(args, lang)
    if system is None:
        return 2
    try:
        raw = json.loads(args.file.read_text(encoding="utf-8-sig"))
    except OSError:
        _err(t(lang, "intent.error.file", path=str(args.file)))
        return 2
    except ValueError:
        _err(t(lang, "intent.error.json", path=str(args.file)))
        return 2
    try:
        path = preflight_mod.write(root / state_mod.ANALYSIS_DIR / system, system, raw, lang)
    except preflight_mod.PreflightError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(t(lang, "preflight.written", path=str(path)))
    return 0


# ---------------------------------------------------------------- assess support

def _metrics(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _legacy_tree(args)
    if found is None:
        return 1
    ws, tree = found
    lang = ws.config.language
    result = metrics_mod.measure(tree)
    path = metrics_mod.save(ws.root / state_mod.ANALYSIS_DIR / ws.system, result)
    if args.json:
        from dataclasses import asdict

        print(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        return 0
    print(t(lang, "metrics.summary", files=f"{result.files:,}", sloc=f"{result.sloc:,}", ksloc=result.ksloc,
            index=result.index, complexity=f"{result.complexity:,}", per_ksloc=result.complexity_per_ksloc))
    print(t(lang, "metrics.index_note"))
    print()
    print(metrics_mod.markdown(result, t(lang, "metrics.col.language"), t(lang, "metrics.col.files"),
                               t(lang, "metrics.col.sloc"), t(lang, "metrics.col.complexity")))
    print()
    print(t(lang, "metrics.saved", path=str(path)))
    return 0


def _secrets_guard(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    ws = _read_state(args)
    if ws is None:
        return 2
    if ws.system is None:
        _err(t(ws.config.language, "report.error.no_system"))
        return 1
    result = secrets_mod.guard(ws.root, ws.system)
    print(t(ws.config.language, result.reason))
    print(t(ws.config.language, "secrets.path", path=str(result.path)))
    return 0


def _assess_check(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    ws = _read_state(args)
    if ws is None:
        return 2
    lang = ws.config.language
    if ws.system is None:
        _err(t(lang, "report.error.no_system"))
        return 1
    result = assess_mod.check(ws.root / state_mod.ANALYSIS_DIR / ws.system)
    if result is None:
        _err(t(lang, "assess.check.missing", system=ws.system))
        return 1
    if result.ok:
        print(t(lang, "assess.check.ok", pattern=result.pattern, route=result.route))
        return 0
    for key, values in result.problems:
        _err(t(lang, key, **values))
    return 2


# ---------------------------------------------------------------- dashboard and hooks

def _dashboard_open(args: argparse.Namespace) -> int:
    from modernize import dashboard

    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    lang = config_mod.load(root).language
    if dashboard.panel_setting(root) == "off":
        print(t(lang, "dashboard.off"))
        return 1
    record, started = dashboard.ensure_running(root)
    if record is None:
        _err(t(lang, "dashboard.failed"))
        return 2
    url = dashboard.page_url(record, args.host, args.system)
    print(t(lang, "dashboard.started" if started else "dashboard.running", url=url))
    if not args.no_browser:
        import webbrowser

        webbrowser.open(url)
    return 0


def _dashboard_serve(args: argparse.Namespace) -> int:
    from modernize import dashboard

    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    lang = config_mod.load(root).language
    record = dashboard.read_instance(root)
    if record:
        print(t(lang, "dashboard.running", url=record["url"]), flush=True)
        return 0
    dashboard.serve(root, args.port, ready=lambda url: print(t(lang, "dashboard.started", url=url), flush=True))
    return 0


def _dashboard_stop(args: argparse.Namespace) -> int:
    from modernize import dashboard

    if not _check_workspace(args.workspace):
        return 2
    lang = config_mod.load(args.workspace.resolve()).language
    stopped = dashboard.stop(args.workspace.resolve())
    print(t(lang, "dashboard.stopped" if stopped else "dashboard.not_running"))
    return 0


def _hook(args: argparse.Namespace) -> int:
    from modernize import hooks

    return hooks.run(args.event)


# ---------------------------------------------------------------- topology

def _topology_folder(args: argparse.Namespace) -> tuple[state_mod.WorkspaceState, Path] | None:
    ws = _read_state(args)
    if ws is None:
        return None
    if ws.system is None:
        _err(t(ws.config.language, "report.error.no_system"))
        return None
    return ws, ws.root / state_mod.ANALYSIS_DIR / ws.system


def _load_topology(lang: str, folder: Path) -> dict | None:
    try:
        return topology_mod.load(folder)
    except topology_mod.TopologyError as error:
        _err(t(lang, error.key, **error.values))
        return None


def _report_problems(lang: str, topo: topology_mod.Topology) -> None:
    for key, values in topo.problems[:50]:
        _err(t(lang, key, **{k: str(v) for k, v in values.items()}))
    if len(topo.problems) > 50:
        _err(t(lang, "topology.check.more", count=len(topo.problems) - 50))


def _topology_check(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _topology_folder(args)
    if found is None:
        return 1
    ws, folder = found
    lang = ws.config.language
    data = _load_topology(lang, folder)
    if data is None:
        return 2
    topo = topology_mod.check(data)
    if not topo.ok:
        _report_problems(lang, topo)
        return 2
    described = sum(1 for leaf in topo.leaves.values() if leaf.get("description"))
    print(t(lang, "topology.check.ok", leaves=len(topo.leaves), domains=len({d["id"] for d in topo.domains.values()}),
            edges=len(data.get("edges", [])), entries=len(data.get("entryPoints", [])),
            flows=len(data.get("flows", []) or []), described=described))
    return 0


def _map_labels(lang: str) -> dict:
    keys = ("title", "search", "edges", "edge_call", "edge_dispatch", "edge_read", "edge_write", "entry", "dead",
            "flows", "no_flow", "observations", "hint", "close", "loc", "no_description", "prev", "next", "persona",
            "other", "conn_calls", "conn_calledBy", "conn_reads", "conn_writes", "conn_readBy", "conn_writtenBy")
    return {key: t(lang, f"map.label.{key}") for key in keys}


def _topology_render(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _topology_folder(args)
    if found is None:
        return 1
    ws, folder = found
    lang = ws.config.language
    data = _load_topology(lang, folder)
    if data is None:
        return 2
    topo = topology_mod.check(data)
    if not topo.ok:
        _report_problems(lang, topo)
        return 2
    topology_mod.write_text(folder / topology_mod.TOPOLOGY_HTML, topology_mod.render_html(data, _map_labels(lang), lang))
    for name, text in topology_mod.mermaid(data).items():
        topology_mod.write_text(folder / name, text)
    print(t(lang, "topology.rendered", path=str(folder / topology_mod.TOPOLOGY_HTML)))
    return 0


def _topology_packets(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _topology_folder(args)
    if found is None:
        return 1
    ws, folder = found
    lang = ws.config.language
    data = _load_topology(lang, folder)
    if data is None:
        return 2
    tree = ws.root / ws.config.legacy_dir / ws.system
    result = topology_mod.packets(data, tree, None if args.top == 0 else args.top)
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        topology_mod.write_text(args.out, text)
        print(t(lang, "topology.packets_written", count=len(result), path=str(args.out)))
    else:
        print(text, end="")
    return 0


def _topology_describe(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _topology_folder(args)
    if found is None:
        return 1
    ws, folder = found
    lang = ws.config.language
    data = _load_topology(lang, folder)
    if data is None:
        return 2
    try:
        descriptions = json.loads(args.file.read_text(encoding="utf-8-sig"))
        if not isinstance(descriptions, list):
            raise ValueError("not a list")
    except (OSError, ValueError):
        _err(t(lang, "intent.error.json", path=str(args.file)))
        return 2
    tree = ws.root / ws.config.legacy_dir / ws.system
    data, merged, rejected = topology_mod.merge_descriptions(data, tree, descriptions)
    topology_mod.write_text(folder / topology_mod.TOPOLOGY_JSON, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    print(t(lang, "topology.described", merged=len(merged), rejected=len(rejected)))
    for node_id, tokens in rejected.items():
        print(t(lang, "topology.rejected", id=node_id, tokens=", ".join(tokens)))
    return 0


# ---------------------------------------------------------------- rules

def _read_json(lang: str, path: Path) -> object | None:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError:
        _err(t(lang, "intent.error.file", path=str(path)))
    except ValueError:
        _err(t(lang, "intent.error.json", path=str(path)))
    return None


def _rules_shards(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _legacy_tree(args)
    if found is None:
        return 1
    ws, tree = found
    lang = ws.config.language
    folder = ws.root / state_mod.ANALYSIS_DIR / ws.system
    result = rules_mod.make_shards(tree, folder, args.pattern)
    rules_mod.write_json(folder / rules_mod.MODULES_JSON, result.shards)
    if args.json:
        print(json.dumps(result.shards, ensure_ascii=False, indent=2))
        return 0 if result.shards else 1
    print(t(lang, "rules.shards", count=len(result.shards), lines=f"{result.lines:,}",
            source=t(lang, f"rules.source.{result.source}"), path=str(folder / rules_mod.MODULES_JSON)))
    if result.tiny and result.shards:
        print(t(lang, "rules.tiny"))
    for key, values in result.notes:
        print(t(lang, key, **values))
    if not result.shards:
        print(t(lang, "rules.no_shards"))
        return 1
    return 0


def _rules_check(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    cfg = config_mod.load(root)
    lang = cfg.language
    system = _system_or_fail(args, lang)
    if system is None:
        return 2
    candidates = _read_json(lang, args.file)
    if candidates is None:
        return 2
    if not isinstance(candidates, list):
        _err(t(lang, "rules.error.list"))
        return 2
    tree = root / cfg.legacy_dir / system
    passed, refused = rules_mod.check_candidates(tree, candidates)
    rules_mod.write_json(args.out, {"passed": passed, "refused": refused})
    print(t(lang, "rules.checked", passed=len(passed), refused=len(refused), path=str(args.out)))
    reasons: dict[str, int] = {}
    for rule in refused:
        reasons[rule["refused"]] = reasons.get(rule["refused"], 0) + 1
    for reason, count in sorted(reasons.items()):
        print(t(lang, "rules.refused_reason", reason=reason, count=count))
    return 0


def _rules_save(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    cfg = config_mod.load(root)
    lang = cfg.language
    system = _system_or_fail(args, lang)
    if system is None:
        return 2
    new = _read_json(lang, args.file)
    if new is None:
        return 2
    if not isinstance(new, dict) or not isinstance(new.get("confirmedRules"), list):
        _err(t(lang, "rules.error.result"))
        return 2
    passed, refused = rules_mod.check_candidates(root / cfg.legacy_dir / system, new["confirmedRules"])
    if refused and not args.drop_unchecked:
        for rule in refused[:20]:
            _err(t(lang, "rules.error.unconfirmed", name=str(rule.get("name")), reason=rule["refused"]))
        return 2
    if refused:
        new = {**new, "confirmedRules": passed, "rejectedRules": list(new.get("rejectedRules") or []) + [
            {"name": r.get("name"), "source": r.get("source"), "reason": f"citation: {r['refused']}"} for r in refused]}
        print(t(lang, "rules.dropped", count=len(refused)))
    folder = root / state_mod.ANALYSIS_DIR / system
    saved = rules_mod.load_result(folder) if args.merge else None
    result = rules_mod.merge(saved, new) if saved else new
    rules_mod.write_json(folder / rules_mod.RESULT_JSON, result)
    print(t(lang, "rules.saved", count=len(result["confirmedRules"]), path=str(folder / rules_mod.RESULT_JSON)))
    return 0


def _rules_render(args: argparse.Namespace) -> int:
    if not _check_workspace(args.workspace):
        return 2
    found = _topology_folder(args)
    if found is None:
        return 1
    ws, folder = found
    lang = ws.config.language
    result = rules_mod.load_result(folder)
    if result is None:
        _err(t(lang, "rules.error.no_result", path=str(folder / rules_mod.RESULT_JSON)))
        return 1
    business, objects, masked = rules_mod.render(ws.system, result, t, lang)
    topology_mod.write_text(folder / rules_mod.BUSINESS_RULES_MD, business)
    topology_mod.write_text(folder / rules_mod.DATA_OBJECTS_MD, objects)
    rules = rules_mod.numbered(result)
    sme = sum(1 for _, r in rules if r.get("confidence") != "High")
    flagged = sum(1 for _, r in rules if rules_mod.flagged(r))
    print(t(lang, "rules.rendered", count=len(rules), p0=sum(1 for _, r in rules if r.get("priority") == "P0"),
            sme=sme, flagged=flagged, objects=len(result.get("dataObjects") or []), path=str(folder)))
    by_category: dict[str, int] = {}
    for _, rule in rules:
        by_category[rule["category"]] = by_category.get(rule["category"], 0) + 1
    print(" / ".join(f"{k} {v}" for k, v in by_category.items()))
    if masked:
        print(t(lang, "rules.masked", count=masked))
    return 0


# ---------------------------------------------------------------- workflows

def _workflows_status(args: argparse.Namespace) -> int:
    from modernize import workflows

    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    state = workflows.status(root)
    print(t(_language(root), f"workflows.{state}", path=str(workflows.target(root))))
    return 0 if state == "installed" else 1


def _workflows_install(args: argparse.Namespace) -> int:
    from modernize import workflows

    if not _check_workspace(args.workspace):
        return 2
    root = args.workspace.resolve()
    folder = workflows.install(root)
    print(t(_language(root), "workflows.installed_now", path=str(folder)))
    return 0


# ---------------------------------------------------------------- reviews

def _review_folder(args: argparse.Namespace) -> tuple[Path, str, str, Path] | None:
    """(analysis folder, system, language, legacy tree) for a review command."""
    if not _check_workspace(args.workspace):
        return None
    ws = _read_state(args)
    if ws is None:
        return None
    if ws.system is None:
        _err(t(ws.config.language, "report.error.no_system"))
        return None
    return (ws.root / state_mod.ANALYSIS_DIR / ws.system, ws.system, ws.config.language,
            ws.root / ws.config.legacy_dir / ws.system)


def _review_list(args: argparse.Namespace) -> int:
    from modernize import reviews

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, _tree = found
    try:
        cards = reviews.select(folder, args.scope, args.include_decided)
        decided = len(reviews.load(folder))
    except reviews.ReviewError as error:
        _err(t(lang, error.key, **error.values))
        return 1
    if args.json:
        print(json.dumps({"system": system, "scope": args.scope, "decided": decided, "cards": cards},
                         ensure_ascii=False, indent=2))
        return 0
    print(t(lang, "review.listed", count=len(cards), scope=args.scope, decided=decided,
            minutes=max(1, round(len(cards) / 10))))
    for item in cards:
        print(f"- {item['id']} [{item.get('priority')}/{item.get('confidence')}] {item.get('name')} ({item.get('source')})")
    return 0


def _review_record(args: argparse.Namespace) -> int:
    from modernize import reviews

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, _tree = found
    if args.file:
        edits = _read_json(lang, args.file)
        if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
            _err(t(lang, "review.error.file"))
            return 2
    elif args.rule and args.verdict:
        edits = [{"rule": args.rule, "verdict": args.verdict, "note": args.note}]
    else:
        _err(t(lang, "review.error.args"))
        return 2
    try:
        ledger = reviews.record(folder, system, edits, t, lang)
    except reviews.ReviewError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(t(lang, "review.recorded", count=len(edits), total=len(ledger), path=str(folder / reviews.REVIEWS_MD)))
    return 0


def _review_undo(args: argparse.Namespace) -> int:
    from modernize import reviews

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, _tree = found
    try:
        reviews.record(folder, system, [{"rule": args.rule, "verdict": None}], t, lang)
    except reviews.ReviewError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(t(lang, "review.undone", rule=args.rule))
    return 0


def _review_lines(args: argparse.Namespace) -> int:
    from modernize import reviews

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, tree = found
    try:
        part = reviews.excerpt(folder, tree, args.rule)
    except reviews.ReviewError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(f"{part['file']}:{part['first']}-{part['last']}")
    for line in part["lines"]:
        print(f"{'>' if line['cited'] else ' '} {line['n']:>5} | {line['text']}")
    return 0


# ---------------------------------------------------------------- brief and gates

def _brief_check(args: argparse.Namespace) -> int:
    from modernize import brief as brief_mod
    from modernize import reviews

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    try:
        result = brief_mod.check(folder, reviews.load(folder))
    except brief_mod.BriefError as error:
        _err(t(lang, error.key, **error.values))
        return 1
    if not result.ok:
        for key, values in result.problems:
            _err(t(lang, key, **values))
        return 2
    print(t(lang, "brief.check.ok", phases=len(result.phases),
            commands=", ".join(sorted({p.command for p in result.phases}))))
    return 0


def _brief_state(args: argparse.Namespace) -> int:
    from modernize import brief as brief_mod

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    state = brief_mod.approval_state(folder)
    record = brief_mod.approval(folder) or {}
    print(t(lang, f"brief.state.{state}", name=record.get("name", ""), date=record.get("date", ""),
            covers=t(lang, f"brief.covers.{record.get('covers', 'full')}")))
    return 0 if state == "signed" else 1


def _brief_sign(args: argparse.Namespace) -> int:
    from modernize import brief as brief_mod

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    try:
        record = brief_mod.sign(folder, args.name, args.covers)
    except brief_mod.BriefError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(t(lang, "brief.signed", name=record["name"], date=record["date"],
            covers=t(lang, f"brief.covers.{record['covers']}")))
    return 0


def _gate_check(args: argparse.Namespace) -> int:
    from modernize import brief as brief_mod
    from modernize import reviews

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    result = brief_mod.gate(folder, args.command, args.module, reviews.load(folder))
    if result.wrong_rules:
        print(t(lang, "gate.wrong_rules", rules=", ".join(result.wrong_rules)))
    if result.allowed:
        print(t(lang, "gate.allowed", phase=result.phase.number if result.phase else "-"))
        return 0
    for key, values in result.reasons:
        _err(t(lang, key, **values))
    return 2


# ---------------------------------------------------------------- modules

def _modules_list(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from modernize import modules

    found = _review_folder(args)
    if found is None:
        return 2
    _folder, system, lang, _tree = found
    items = modules.statuses(args.workspace.resolve(), system)
    if args.json:
        print(json.dumps([asdict(m) for m in items], ensure_ascii=False, indent=2))
        return 0
    if not items:
        print(t(lang, "modules.none"))
        return 1
    for m in items:
        tests = m.tests
        result = (t(lang, "modules.tests", passed=tests["passed"], total=tests["total"],
                    failed=tests["failures"] + tests["errors"], skipped=tests["skipped"]) if tests["total"] else "-")
        print(f"{m.phase}. {m.module} [{t(lang, 'modules.state.' + m.state)}] {result}")
    return 0


def _modules_pick(args: argparse.Namespace) -> int:
    from modernize import modules

    found = _review_folder(args)
    if found is None:
        return 2
    _folder, system, lang, _tree = found
    picked = modules.pick(args.workspace.resolve(), system, args.command)
    if picked is None:
        print(t(lang, "modules.all_built", command=args.command))
        return 1
    print(json.dumps({"module": picked.module, "phase": picked.phase, "folder": picked.folder}, ensure_ascii=False))
    return 0


def _modules_test(args: argparse.Namespace) -> int:
    from modernize import modules

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, _tree = found
    root = args.workspace.resolve()
    directory = modules.directory_for(root, system, args.module)
    if not directory.is_dir():
        _err(t(lang, "modules.no_dir", path=str(directory)))
        return 1
    detection = buildenv_mod.detect(directory)
    print(t(lang, f"modules.test.start.{detection.mode}", image=detection.image or "-",
            tool=detection.local.get("tool") or "-"), flush=True)
    log = folder / f"TESTS-{modules.folder_name(args.module)}.log"
    result = buildenv_mod.run_tests(directory, detection, log, args.timeout)
    if result.reason:
        _print_detection(lang, detection)
        return 1
    tests = modules.read_tests(directory)
    print(t(lang, "modules.tests", passed=tests.passed, total=tests.total, failed=tests.failures + tests.errors,
            skipped=tests.skipped))
    if tests.total == 0:
        print(t(lang, "modules.no_reports", log=str(log)))
        return 1
    if not result.ok or not tests.green:
        print(t(lang, "modules.red", log=str(log)))
        print(result.log_tail)
        return 1
    return 0


def _modules_notes(args: argparse.Namespace) -> int:
    from modernize import modules

    found = _review_folder(args)
    if found is None:
        return 2
    _folder, system, lang, _tree = found
    problems = modules.check_notes(modules.directory_for(args.workspace.resolve(), system, args.module))
    if problems:
        for key, values in problems:
            _err(t(lang, key, **values))
        return 2
    print(t(lang, "notes.ok"))
    return 0


# ---------------------------------------------------------------- verify

def _verify_compare(args: argparse.Namespace) -> int:
    from modernize import equivalence

    lang = "ja"
    try:
        result = equivalence.compare(args.cases)
    except equivalence.CasesError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    out = args.out or args.cases.with_name("EQUIVALENCE.json")
    topology_mod.write_text(out, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(t(lang, "equivalence.summary", executed=result["executed"], same=result["same"], differs=result["differs"],
            approved=result["approved"], missing=result["missing"], path=str(out)))
    for case in result["cases"]:
        if case["status"] != "same":
            print(f"- {case['id']}: {case['status']}" + (f" ({case['approved']})" if case["approved"] else "")
                  + (f" @{case['first_difference']}" if case["first_difference"] is not None else "")
                  + (f" {case['detail']}" if case["detail"] else ""))
    return 0 if equivalence.passed(result) else 1


def _verify_trace(args: argparse.Namespace) -> int:
    from modernize import modules, verify

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, _tree = found
    root = args.workspace.resolve()
    scoped = verify.module_rules(folder, args.module)
    cases = verify.junit_cases([(root / j).resolve() for j in args.junit])
    evidence = verify.trace(modules.directory_for(root, system, args.module), [r for r, _ in scoped], cases)
    for rule_id, rule in scoped:
        print(f"{rule_id} {rule.get('priority')} {evidence[rule_id]}: {rule.get('name')}")
    if not scoped:
        print(t(lang, "verify.no_rules", module=args.module))
    return 0


def _verify_pack(args: argparse.Namespace) -> int:
    from modernize import verify

    found = _review_folder(args)
    if found is None:
        return 2
    _folder, system, lang, _tree = found
    root = args.workspace.resolve()
    data = verify.pack(root, system, config_mod.load(root).legacy_dir, t, lang, args.module)
    if not data["modules"]:
        print(t(lang, "verify.nothing_built"))
        return 1
    for entry in data["modules"].values():
        print(f"{entry['module']}: {entry['verdict']}")
        for reason in entry["reasons"]:
            print(f"  - {reason['text']}")
    proven = all(e["verdict"] == "PROVEN" for e in data["modules"].values())
    return 0 if proven else 1


def _verify_serve(args: argparse.Namespace) -> int:
    from modernize import modules, serve

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, tree = found
    root = args.workspace.resolve()
    port = args.port or serve.free_port()
    try:
        if args.side == "new":
            if not args.module:
                _err(t(lang, "serve.need_module"))
                return 2
            directory = modules.directory_for(root, system, args.module)
            if not (directory / "pom.xml").is_file():
                _err(t(lang, "modules.no_dir", path=str(directory)))
                return 2
            detection = serve.detect(directory)
            print(t(lang, "serve.starting", side=args.side, image=detection.image), flush=True)
            command = serve.new_command(root, system, directory, detection.image or "", port)
            started = serve.start(root, system, "new", command, port, args.timeout, {"module": args.module})
        else:
            detection = serve.detect(tree)
            out = root / ".modernize" / "serve" / f"{system}-legacy"
            if args.no_build:
                war = serve.legacy_war(out)
            else:
                print(t(lang, "serve.building", image=detection.image), flush=True)
                war = serve.build_legacy_war(root, system, tree, folder / "SERVE-legacy.log")
            image = serve.TOMCAT.format(jdk=detection.jdk or 8)
            print(t(lang, "serve.starting", side=args.side, image=image), flush=True)
            command = serve.legacy_command(system, war, detection.jdk or 8, port)
            started = serve.start(root, system, "legacy", command, port, args.timeout, {"war": war.name})
    except serve.ServeError as error:
        _err(t(lang, error.key, **error.values))
        return 1
    print(t(lang, "serve.up", side=args.side, url=started.url, container=started.container))
    return 0


def _verify_record(args: argparse.Namespace) -> int:
    from modernize import equivalence, modules, record

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    root = args.workspace.resolve()
    target = folder / "equivalence" / modules.folder_name(args.module)
    try:
        cases = record.load_inputs((root / args.inputs) if not args.inputs.is_absolute() else args.inputs)
        cases_file = record.run(root, target, cases, "fresh" if args.kind == "fresh" else "development")
        result = equivalence.compare(cases_file)
    except record.RecordError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    except equivalence.CasesError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    out = cases_file.with_name("EQUIVALENCE.json" if args.kind == "fresh" else "EQUIVALENCE.development.json")
    topology_mod.write_text(out, json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(t(lang, "record.done", count=len(cases), path=str(cases_file)))
    print(t(lang, "equivalence.summary", executed=result["executed"], same=result["same"], differs=result["differs"],
            approved=result["approved"], missing=result["missing"], path=str(out)))
    for case in result["cases"]:
        if case["status"] != "same":
            print(f"- {case['id']}: {case['status']}" + (f" {case['detail']}" if case["detail"] else ""))
    return 0 if equivalence.passed(result) else 1


def _verify_stop(args: argparse.Namespace) -> int:
    from modernize import serve

    found = _review_folder(args)
    if found is None:
        return 2
    _folder, system, lang, _tree = found
    sides = (args.side,) if args.side else serve.SIDES
    removed = serve.stop(args.workspace.resolve(), system, sides)
    print(t(lang, "serve.stopped", sides=", ".join(removed) or "-"))
    return 0


# ---------------------------------------------------------------- security

def _security_check(args: argparse.Namespace) -> int:
    from modernize import security

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, tree = found
    problems = security.check(folder, tree)
    if problems:
        for key, values in problems:
            _err(t(lang, key, **values))
        return 1 if problems[0][0] == "security.missing" else 2
    print(t(lang, "security.ok"))
    return 0


# ---------------------------------------------------------------- uplift

def _uplift_workcopy(args: argparse.Namespace) -> int:
    from modernize import uplift

    found = _review_folder(args)
    if found is None:
        return 2
    _folder, system, lang, _tree = found
    root = args.workspace.resolve()
    try:
        path, created = uplift.make_workcopy(root, system, config_mod.load(root).legacy_dir)
    except uplift.UpliftError as error:
        _err(t(lang, error.key, **error.values))
        return 1
    print(t(lang, "uplift.workcopy.created" if created else "uplift.workcopy.exists", path=str(path)))
    return 0


def _uplift_catalog(args: argparse.Namespace) -> int:
    from modernize import uplift

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, tree = found
    deltas, problems = uplift.check_catalog(folder, tree)
    if problems:
        for key, values in problems:
            _err(t(lang, key, **values))
        return 1 if problems[0][0] == "uplift.catalog.missing" else 2
    counts = {c: sum(1 for d in deltas if d.category == c) for c in uplift.CATEGORIES}
    print(t(lang, "uplift.catalog.ok", count=len(deltas), detail=", ".join(f"{k} {v}" for k, v in counts.items())))
    return 0


def _uplift_baseline(args: argparse.Namespace) -> int:
    from modernize import uplift

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    root = args.workspace.resolve()
    if not args.junit and not args.target_only:
        _err(t(lang, "uplift.baseline.args"))
        return 2
    try:
        data = uplift.record_baseline(root, folder, [(root / j).resolve() for j in args.junit], args.target_only)
    except uplift.UpliftError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    if data["targetOnly"]:
        print(t(lang, "uplift.baseline.target_only", why=data["targetOnly"]))
    else:
        print(t(lang, "uplift.baseline.recorded", count=len(data["tests"]),
                failed=sum(1 for v in data["tests"].values() if v == "failed")))
    return 0


def _uplift_diff(args: argparse.Namespace) -> int:
    from modernize import uplift, verify

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    root = args.workspace.resolve()
    cases = verify.junit_cases([(root / j).resolve() for j in args.junit])
    try:
        result = uplift.diff(folder, cases)
    except uplift.UpliftError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(t(lang, f"uplift.diff.{result['verdict']}", regressions=len(result["regressions"]),
            removed=len(result["removed"]), fixed=len(result["fixed"]), new=len(result["new"]),
            approved=len(result["approved"])))
    for test in result["unapproved"][:20]:
        print(f"- {test}")
    return 0 if result["verdict"] == "matches" else 1


def _uplift_checks(args: argparse.Namespace) -> int:
    from modernize import uplift

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, tree = found
    root = args.workspace.resolve()
    kept = uplift.tests_kept(tree, uplift.workcopy(root, system))
    silent = uplift.uncovered_silent_deltas(folder, tree, uplift.workcopy(root, system))
    print(t(lang, "uplift.checks.tests", removed=len(kept["removed"]), changed=len(kept["changed"]), added=len(kept["added"])))
    for name in kept["removed"] + kept["changed"]:
        print(f"- {name}")
    print(t(lang, "uplift.checks.silent", deltas=", ".join(silent) or t(lang, "preflight.md.none")))
    return 0 if not (kept["removed"] or kept["changed"] or silent) else 1


# ---------------------------------------------------------------- reimagine

def _reimagine_report(lang: str, problems: list, ok_key: str, **values) -> int:
    if problems:
        for key, vals in problems:
            _err(t(lang, key, **vals))
        return 2
    print(t(lang, ok_key, **values))
    return 0


def _reimagine_spec(args: argparse.Namespace) -> int:
    from modernize import reimagine

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    return _reimagine_report(lang, reimagine.check_spec(folder), "reimagine.spec.ok")


def _reimagine_arch(args: argparse.Namespace) -> int:
    from modernize import reimagine

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    return _reimagine_report(lang, reimagine.check_architecture(folder), "reimagine.architecture.ok",
                             count=len(reimagine.services(folder)))


def _reimagine_approve(args: argparse.Namespace) -> int:
    from modernize import reimagine

    found = _review_folder(args)
    if found is None:
        return 2
    folder, _system, lang, _tree = found
    try:
        record = reimagine.approve(folder, args.name)
    except reimagine.ReimagineError as error:
        _err(t(lang, error.key, **error.values))
        return 2
    print(t(lang, "reimagine.approved", name=record["name"], date=record["date"]))
    return 0


def _reimagine_services(args: argparse.Namespace) -> int:
    from dataclasses import asdict

    from modernize import reimagine

    found = _review_folder(args)
    if found is None:
        return 2
    folder, system, lang, _tree = found
    root = args.workspace.resolve()
    if args.json:
        print(json.dumps({"approval": reimagine.approval_state(folder), "services": reimagine.services(folder),
                          "status": [asdict(s) for s in reimagine.service_statuses(root, system)]},
                         ensure_ascii=False, indent=2))
        return 0
    print(t(lang, f"reimagine.approval.{reimagine.approval_state(folder)}"))
    for status in reimagine.service_statuses(root, system):
        tests = status.tests
        print(f"- {status.name} [{status.state}] " +
              (t(lang, "modules.tests", passed=tests["passed"], total=tests["total"],
                 failed=tests["failures"] + tests["errors"], skipped=tests["skipped"]) if tests["total"] else "-") +
              (f" pending: {', '.join(status.pending)}" if status.pending else ""))
    return 0


# ---------------------------------------------------------------- portfolio

def _portfolio_scan(args: argparse.Namespace) -> int:
    from modernize import portfolio

    if not _check_workspace(args.workspace):
        return 2
    lang = _language(args.workspace)
    parent = args.parent if args.parent.is_absolute() else args.workspace / args.parent
    if not parent.is_dir():
        _err(t(lang, "scan.not_dir", path=str(parent)))
        return 2
    rows = portfolio.merge_notes(portfolio.scan(parent), [])
    if not rows:
        _err(t(lang, "portfolio.empty", path=str(parent)))
        return 1
    path = portfolio.write(args.workspace.resolve() / state_mod.ANALYSIS_DIR, rows, "", t, lang)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print(t(lang, "portfolio.scanned", count=len(rows), path=str(path)))
    return 0


def _portfolio_render(args: argparse.Namespace) -> int:
    from modernize import portfolio

    if not _check_workspace(args.workspace):
        return 2
    lang = _language(args.workspace)
    folder = args.workspace.resolve() / state_mod.ANALYSIS_DIR
    try:
        saved = json.loads((folder / portfolio.PORTFOLIO_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _err(t(lang, "portfolio.no_scan"))
        return 1
    notes = _read_json(lang, args.notes) if args.notes else []
    if notes is None or not isinstance(notes, list):
        return 2
    rows = portfolio.merge_notes(saved["systems"], notes)
    path = portfolio.write(folder, rows, args.recommendation or saved.get("recommendation", ""), t, lang)
    print(t(lang, "portfolio.rendered", path=str(path)))
    return 0
