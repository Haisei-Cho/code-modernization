---
name: modernize-uplift
description: Moves a legacy system to a newer version of the SAME technology (for example Java 8 to 21, Spring Boot 2 to 3, .NET Framework to modern .NET), keeping the code and fixing only what the new version breaks, driven by a catalog of the deltas this code hits, proven against a recorded baseline of the old version's test results. Pilot unit first. Use when the user types /modernize-uplift or asks to upgrade a runtime or framework version.
---

# modernize-uplift

Keep the code; fix only what the target version breaks. The proof is the same test suite on both versions, against a
baseline recorded from the old one. Talk to the person in Japanese; write the catalog, baseline notes, playbook and
notes in Japanese with the fixed English structure below.

## Arguments

`<system> [unit] [source-version] [target-version]`.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-uplift/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop. **Never build or modify anything in the legacy tree.**

## Step 0 — Gates and toolchains

- With an approved brief: `gate check <system> --command modernize-uplift [--module <unit>]`; exit 2 means stop and
  show the reasons. Without a brief, the catalog comes first (step 2) and the brief is written from it.
- Target and source versions: from `intent.json`, the brief's target versions table, or the arguments; versions are
  looked up with web tools, never from memory.
- Both runtimes: `.modernize/config.json` → `build.mode`. In Docker, the old version runs in an image of the old JDK
  (for Java 8: `maven:3.9.9-eclipse-temurin-8`) and the new one in the target's (`maven:3.9.9-eclipse-temurin-21`). If
  the old runtime cannot run here, the baseline is `target-only` (say so: the proof will be weaker).

## Step 1 — Working copy

Run `uplift workcopy <system>`: it copies the legacy tree once to `modernized/<system>-uplifted/` (build output and
version control left out). All work happens there.

## Step 2 — Delta catalog (the driver)

Reuse `analysis/<system>/DELTA_CATALOG.md` if it exists and is newer than the source. Otherwise build it:

- **Method A (Copilot CLI with experimental features on):** the dynamic workflow `modernize-uplift-deltas` (install
  with `workflows install` and the person's yes), args `{"system", "legacyRoot", "source", "target", "maxAgents",
  "language": "Japanese"}`.
- **Method B:** the **version-delta-analyst** custom agent as a subagent with the two versions and the legacy path.

Write the cards exactly as that agent's format says (`### DELTA-NNN: …`, `**Category:**`, `**Sites:**`, `**Fix:**`,
`**Blast radius:**`, `**Test before touch:**`), ranked by blast radius, the target versions table at the top. Run
`uplift catalog-check <system>` (categories, fix kinds, every site exists in the legacy tree) until it passes. If the
catalog says most of the code must change, stop and say this is a rewrite (`/code-modernization:modernize-transform`), not an uplift.

## Step 3 — Baseline (the oracle), before touching code

Run the **existing** suite on the old version from a scratch copy of the legacy tree (never inside it) — for Maven in
Docker: copy the tree to a temporary folder, run `mvn -B -ntp test -Dmaven.test.failure.ignore=true` in the old image
with that folder mounted, keep `target/surefire-reports` — then run
`uplift baseline <system> --junit <that reports folder>` (repeat `--junit` per module). It copies the result files into
`analysis/<system>/baseline/` and writes `baseline.json` and `BASELINE.md`, including the tests that already fail on
the old version. **Never type a baseline.** If the old version cannot run here:
`uplift baseline <system> --target-only "<why>"`.

Then start the **test-engineer** custom agent to add characterization tests at **Behavioral-silent** delta sites only,
in the working copy, each naming the delta id.

## Step 4 — Pilot ONE unit, then stop for approval

Pick the smallest, most representative unit (with a brief: `modules pick <system> --command modernize-uplift`). Migrate
it in the working copy, in this session, until it builds on the target and reproduces its baseline:
`modules test <system> --module <unit>` (run it with the target image), then
`uplift diff <system> --junit <the unit's reports folder>`. Write `analysis/<system>/PLAYBOOK.md`: the proven recipe,
step by step, with every surprise the pilot hit. Show it and **stop until the person approves the playbook**.

## Step 5 — Fan out in batches

For the remaining units, in dependency order (libraries before the apps that use them): start the **uplift-migrator**
custom agent per unit, in batches (Method A: the dynamic workflow `modernize-uplift-migrate` with
`{"system", "workcopy", "units", "maxAgents"}`), giving each the playbook, the catalog and the baseline. Fold every
playbook gap into `PLAYBOOK.md` before the next batch. Never migrate a unit the brief scoped as shared with outside
consumers without the brief's decision for it.

## Step 6 — Dual-run diff and notes

Run the full suite on the target in the working copy and `uplift diff <system> --junit …`: a test that passed before and
fails now is a regression; a person decides each (fix the code, or record it in BASELINE.md under
`## Approved differences` as `| <test> | <reason> |` — never you). Run `uplift checks <system>`: removed or heavily
changed test files are a person's review; every Behavioral-silent delta needs a test that names its site's file.

Write `modernized/<system>-uplifted/UPLIFT_NOTES.md`: one `## <unit id>` section per migrated unit (the id exactly as in
the brief) with the delta-to-fix mapping, the test counts against the baseline, and the canary
(`Canary: <change> → <N> tests failed`). Then `report build <system>` and `status <system>`; the next command is the
independent verification of what was migrated, exactly as `status` printed it.

## When NOT to use this

If the catalog shows the target forces most of the code to change (Python 2 to 3 with pervasive str/bytes, AngularJS to
Angular, Struts 1 to Spring), it is a rewrite: use `/code-modernization:modernize-transform`.
