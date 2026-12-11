---
name: modernize-transform
description: Rewrites one legacy module in the target stack (for example Struts 1 to Spring Boot 4.2 + Java 21 with Thymeleaf) as one slice of the approved plan, with characterization tests that pin its behavior, proof the tests can fail, and TRANSFORMATION_NOTES.md. Pilot module first. Use when the user types /modernize-transform or asks to rewrite a module.
---

# modernize-transform

Transform one module of the system into the target stack, with proof of behavioral equivalence. One vertical slice of
the strangler fig; output goes to `modernized/<system>/<module folder>/`. Talk to the person in Japanese; write
`TRANSFORMATION_NOTES.md` in Japanese with the fixed English headings below.

## Arguments

`<system> [module] [target-stack]`.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-transform/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop. **Never modify anything under the legacy directory.** Stop any server you started before you finish.

## Step 0 — Which module, and may it be built? (gates)

- No module given: run `modules pick <system> --command modernize-transform` and use the module it prints (the first
  module of the earliest transform phase not built yet: the pilot first). Say which one.
- Run `gate check <system> --command modernize-transform --module <module>`. Exit code 2 means **stop**: show the
  reasons (an unapproved or edited brief, a module outside the approved scope, a P0 rule still 要相談). Never work
  around a gate. Note the rules it names as wrong: they are never a test oracle.
- Run `modules list <system> --json` for the module's folder under `modernized/<system>/`.

## Step 1 — Toolchain and the plan (a person decides)

**Target toolchain.** The build must run where the plan says: `.modernize/config.json` → `build.mode` (Docker or local).
For Spring Boot 4.2 + Java 21 in Docker, the tests run in `maven:3.9.9-eclipse-temurin-21` through `modules test`; with a
local toolchain, `java -version` must show 21 or newer. If neither works, stop and point to `/code-modernization:modernize-preflight`.

**Target versions** come from the brief's target versions table; anything not supported and not decided is a question
for the plan. A dependency with no row takes the newest compatible stable release the registry reports.

**The brief is binding.** Read the phase that covers the module: its scope, entry criteria (an unmet one is the next
step: meet it, never re-plan around it), exit criteria, and any edits the approver made. The view layer and the other
choices recorded in the brief (for example Thymeleaf) are not reopened.

**Old system, safely.** Record baselines only from the legacy code running on this machine or a test environment the
person named; never call production or third-party services unless the person approved that exact target. Mask any
token, password or session cookie in a recorded response before it is saved.

Read the module's source (its location is in `topology.json`), the rules in `BUSINESS_RULES.md` that cite it, and
`RULE_REVIEWS.json`. Present the plan: files in scope, target structure (packages, controllers, services, templates),
the rules it implements, how equivalence is proven, and what needs a decision. Ask with the structured question tool
(「この計画で進めますか？」), and **write no code until the person approves**.

## Step 2 — Characterization tests first

Start the **test-engineer** custom agent as a subagent: write characterization tests for the module under
`modernized/<system>/<folder>/src/test/`, in the target's test framework (JUnit 5 + Spring Boot Test for Spring Boot),
each naming the `RULE-NNN` it pins, with fake same-shape values for anything credential-like. Without subagents, write
them yourself with the same rules. Show the person the test file and get a yes before going on.

## Step 3 — Idiomatic transformation

Write the implementation under `modernized/<system>/<folder>/src/main/` as a senior engineer of the target stack would
write it **from the specification**, not from the legacy structure: no Struts Actions copied line by line into
controllers, no ActionForms kept as god objects. Spring Boot for example: `@Controller` + Thymeleaf templates for screens,
services for business rules, Bean Validation for input checks, configuration in `application.yml`. Link each class to
the rule ids it implements in a one-line comment. The module folder is a standalone build (its own `pom.xml`).

## Step 4 — Prove it, and prove the proof can fail

1. Run `modules test <system> --module <module>`. It runs the tests in the module's folder the way the build
   environment says (Docker or local) and reads the counts from the runner's reports. Fix and rerun until it reports
   all tests passed. **Zero tests executed is not passing.**
2. **Canary.** Break the new code in one small way that matters (a threshold off by one, a flipped comparison), run
   `modules test` again, confirm at least one test fails, restore the code, run it once more. Record
   `Canary: <the change> → <N> tests failed`. If nothing failed, strengthen the tests first.
3. Run both on the same inputs: `verify serve <system> --side legacy` and `verify serve <system> --side new --module
   <module>`, the inputs in `.modernize/inputs-<module>-dev.json` (the shape `/code-modernization:modernize-verify` describes), then
   `verify record <system> --module <module> --inputs .modernize/inputs-<module>-dev.json --kind development`, and
   `verify stop <system>`. Do not fetch the pages yourself. These are the development cases; fix what differs that the
   brief or the notes do not explain. The independent comparison is `/code-modernization:modernize-verify`'s job.

Never edit `.modernize/config.json`: its `build` entry describes the legacy build, not the new one.

## Step 5 — Notes

Write `modernized/<system>/<folder>/TRANSFORMATION_NOTES.md` with these `##` headings: `## Mapping` (legacy
`file:lines` → target `file:lines`, per behavior and rule id), `## Deviations` (deliberate, with the reason),
`## Not migrated` (and why), `## Evidence` (the test counts, `equivalence cases executed: N`, and the canary line), and
`## Follow-ups` (for the next module). Show one representative behavior side by side. Mask any credential-like literal.
Run `modules notes-check <system> --module <module>` and fix what it reports.

## Step 6 — Architecture review

Start the **architecture-critic** custom agent as a subagent on the module's folder; apply every HIGH finding (then
rerun `modules test`), list the rest under `## Follow-ups`.

Finish with `report build <system>` and `status <system>`: report tests passing, the canary, lines of legacy retired,
where the artifacts are, and the next command exactly as `status` printed it (the independent verification of this
module comes before the next module).
