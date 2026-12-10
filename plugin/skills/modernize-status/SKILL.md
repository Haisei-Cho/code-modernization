---
name: modernize-status
description: Where does the modernization stand? Shows the stages done and the exact next command to run. Use when the user asks for progress, status, or what to do next in a code-modernization workspace, or types /modernize-status.
---

# modernize-status

Report where the modernization of a legacy system stands and the single next command. This skill only reads; apart from
refreshing `analysis/<system>/REPORT.html` it never modifies the workspace.

## Arguments

Whatever the user typed after `/modernize-status` is an optional system name (letters, digits, `-`, `_`). If none was
given, omit it: the runtime picks the configured system or the only one found.

## Run the runtime

The plugin runtime launcher lives in the `bin` directory two levels above this SKILL.md file (this skill's directory is
`skills/modernize-status/` inside the plugin). Resolve that absolute path first, then run it with the workspace root
(the user's current working directory) as the working directory:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> status [system]`
  (use `powershell` instead of `pwsh` if `pwsh` is not installed)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> status [system]`

`<host>` is `vscode` when you are running in VS Code (Copilot Chat), otherwise `cli`. Always pass it: the runtime then
writes every command in the form the person can type here.

If the launcher exits with code 3, Python 3.14 or newer is missing: show its message to the user as it is and stop.

Then refresh the report with the same launcher: `--host <host> report build [system]`. Exit code 1 means there is no system to
report on yet: say nothing about it. Any other failure: mention it in one line and carry on. On success, tell the user
where `REPORT.html` is (the path the runtime printed) so they can open or share it.

## Answer

Show the runtime's output to the user as it is (it is already written in the user's configured language, Japanese by
default). Do not translate it, summarize it, or add stages of your own. End your answer with the next command exactly as
the output gives it.
