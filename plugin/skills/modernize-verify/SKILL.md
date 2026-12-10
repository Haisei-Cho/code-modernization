---
name: modernize-verify
description: Proves, independently, that modernized code behaves like the legacy — re-runs the tests from clean, runs its own canary, compares legacy and new outputs byte by byte including on fresh inputs nobody used — and a script gives each module one verdict (PROVEN, PARTLY PROVEN, NOT PROVEN) in VERIFICATION.md. Use when the user types /modernize-verify or asks whether the new code is proven.
---

# modernize-verify

Re-check, independently, that the modernized code behaves like the legacy, and give each built module one verdict:
**PROVEN**, **PARTLY PROVEN** or **NOT PROVEN**. Run it in a fresh session if you can: what the build left behind is a
claim, and this re-runs it. **A script computes the verdict, not you**, from files it parses itself: keep the result file
or raw log of every run and never type a count anywhere. Talk to the person in Japanese.

Never write in the legacy directory, never hand-edit the built code, tests, outputs or results to improve a verdict, and
never tick or approve anything a person owns. Stop any server you started before you finish. Before running a suite or
the legacy code, read its configuration for the databases and services it connects to: if any is not local or
throwaway, stop and ask which environment to use.

## Arguments

`<system> [module]`.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-verify/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop.

## 1 — What was built

Run `modules list <system> --json`: the built modules (state `built`) and their folders. With a module given, re-run
only that one (the pack still judges every built module from its current evidence). Nothing built: say so, give the
command `status <system>` prints, and stop.

## 2 — Which rules do the tests name?

Run `verify trace <system> --module <module>` to see each rule of the module and its evidence (before the clean run,
nothing has run, so a named rule reads `named-not-run`). Read it to know the gaps; do not fix them here.

## 3 — Run the tests again from clean, and your own canary

For each module, delete its build output first (`target/`, `build/`, `bin/`, `obj/`, caches), then run its **full**
suite with `modules test <system> --module <module>`; Maven writes JUnit XML under `target/surefire-reports`. Copy
that folder to `analysis/<system>/equivalence/runs/<module>/` so the evidence survives the next build. A failure caused
by this machine is still a failure: say why in the suite's `note`. If the toolchain does not run here, record the suite
with no result files and a note: nothing executed is NOT PROVEN.

**Canary.** Copy the module's folder to a scratch folder outside `modernized/` and `analysis/`, break one line that
matters (a threshold by one, a flipped comparison), run the tests that cover it there (same build mode: in Docker mount
the scratch copy), and copy that run's JUnit XML to `analysis/<system>/equivalence/canary/<module>/`. A `Canary:` line
in the notes is a claim; the pack does not count it. Delete the scratch copy.

## 4 — Compare outputs, then on inputs nobody used

The development cases (`analysis/<system>/equivalence/<module>/cases.json` and the outputs it lists) are never touched.

1. If they exist, re-run the new side for each case and run
   `verify compare analysis/<system>/equivalence/<module>/cases.json`.
2. **Fresh inputs.** Invent inputs development did not use, so that **at least 10 remain** after any the legacy refuses
   are left out: from `BUSINESS_RULES.md` (edge cases, one either side of each threshold, empty and very large values,
   unusual order) and the notes' deliberate deviations (an input that hits one is a difference for a person, not a
   defect). Malformed input only when `intent.json` says behavior must match exactly, quirks included; otherwise add one
   `leftOut` line saying so. For a web application like MailReader, an input is one request sequence (for example
   register → log on → add a subscription) and an output is the rendered page or response body, saved as text.
3. Run the legacy and the new code on each. For a web application, start both with the runtime:
   `verify serve <system> --side legacy` (builds the legacy WAR from a read-only copy and serves it with Tomcat) and
   `verify serve <system> --side new --module <module>`; each prints its `http://127.0.0.1:<port>/` URL (the first
   legacy build takes minutes). Send every input to both URLs, then `verify stop <system>`. Anything else runs from its
   build in Docker or a scratch copy, never inside the legacy tree. Save real outputs under `analysis/<system>/equivalence/<module>/fresh/legacy/<id>/` and `.../fresh/new/<id>/`,
   list them in `analysis/<system>/equivalence/<module>/fresh-cases.json`
   (`{"cases": [{"id": "F01-page", "input": "F01", "title": "…", "legacy": "fresh/legacy/F01/page.html", "new": "fresh/new/F01/page.html", "mask": [...]}]}`),
   and run `verify compare` on it.
4. For rendered pages set `"compare": "html"` at the top of the cases file: elements, attribute values and text must
   still match, but whitespace outside `<pre>`, attribute order, `<br/>` versus `<br>`, comments and the doctype do not
   count. Everything else stays byte for byte.
5. Mask only what legitimately varies (session ids, timestamps, CSRF tokens) and say why in each mask's `why`; one regex
   beats many ranges. Any other difference is a finding: report it, never edit an output. A difference a person accepts
   is recorded by that person (`approvedDifference` on the case, or `approvedInputs` at the top); you never do. If the
   legacy refuses an input, find out why, leave it out and list it in `leftOut`. **If the legacy cannot run here, say so
   plainly**, quoting why (the message `verify serve` printed, or what you tried): the proof is then trace-based and
   cannot be PROVEN. Never conclude that without having tried.

## 5 — Record it and write the proof pack

Write `analysis/<system>/equivalence/test-runs.json` once, paths and words only:

```json
{ "date": "YYYY-MM-DD",
  "legacy": { "ran": true, "how": "one line: how the legacy runs here", "why": "" },
  "leftOut": [ "F17: the legacy refused it (…)" ],
  "suites": [ { "module": "<module>", "name": "unit tests", "command": "<the exact command>",
                "junit": ["analysis/<system>/equivalence/runs/<module>"], "log": [], "note": "" } ],
  "canaries": [ { "module": "<module>", "change": "<what you broke>",
                  "junit": ["analysis/<system>/equivalence/canary/<module>"], "log": [] } ] }
```

Then run `verify pack <system> [--module <module>]`. It computes each verdict by fixed rules and writes
`analysis/<system>/VERIFICATION.md` and `VERIFICATION.json` (exit code 1 only means "not PROVEN"). Show the person the
verdict per module, the reasons word for word, the P0 rule table, **what this does not prove**, and the blank sign-off
block. Never soften a reason or change a verdict.

## Finish

Run `report build <system>` and `status <system>`. **PARTLY PROVEN or NOT PROVEN:** turn each reason, in order, into the
next action (a failure caused by this machine: run where the tool works, then verify again; an intended difference: a
person records it; a P0 rule not tested: the test that pins it must run and pass; anything else: the build command
again for that module). **PROVEN** is evidence, not approval: a named person signs `VERIFICATION.md`. Then give the next
command exactly as `status` printed it.
