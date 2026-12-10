---
name: modernize-panel
description: Opens the local progress dashboard for the modernization workspace in the browser (steps done, the next command with a copy button). Use when the user types /modernize-panel or asks to see the dashboard, panel or progress view.
---

# modernize-panel

Open the local progress dashboard. It runs on this machine only (127.0.0.1), reads the workspace's files, and refreshes
itself every two seconds. Talk to the person in Japanese.

## Arguments

An optional system name (letters, digits, `-`, `_`).

## Run it

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-panel/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> dashboard open [system]`
  (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> dashboard open [system]`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`: the dashboard then shows commands in the form the
person types here (they can switch it on the page).

- Exit code 0: tell the person the address it printed; the browser opens by itself.
- Exit code 1: the dashboard is turned off in the settings (`panel: off`). Show the message as it is; do not change the
  setting yourself.
- Exit code 3: Python 3.14+ is missing; show the message and stop.

To stop the dashboard, run the same launcher with `dashboard stop`. It also stops by itself after 30 minutes without
anyone looking at it.
