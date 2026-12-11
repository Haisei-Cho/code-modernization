---
name: modernize-brief
description: Writes the phased Modernization Brief (MODERNIZATION_BRIEF.md, in Japanese) — the plan a person approves and the build commands execute against — after confirming the migration choices (for example JSP to Thymeleaf), and records the person's approval. Use when the user types /modernize-brief, asks for the plan, or wants to approve it (--approve).
---

# modernize-brief

Synthesize everything in `analysis/<system>/` into a **Modernization Brief**: the single document a person approves and
engineering executes. Talk to the person in Japanese; write the brief's prose in Japanese, with the fixed English
headings and field names below (the runtime and the build commands read them).

## Arguments

`<system> [target-stack] [--approve]`. With `--approve`, skip to **Approval**.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-brief/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop.

## 1 — Inputs

Read in `analysis/<system>/`: `ASSESSMENT.md`, `topology.json` and the `.mmd` files (never `TOPOLOGY.html`),
`BUSINESS_RULES.md` (except for a same-technology uplift, whose contract is the recorded baseline), and when they exist
`intent.json` / `INTENT.md` (the objective: never override it with a guess; its goal decides each phase's command),
`PREFLIGHT.md` (the person's answers and the scope boundary: never override them), `RULE_REVIEWS.json` (a rule marked
`wrong` or `discuss` is never settled behavior: list it in Open Questions with the reviewer's note and block the phase
that covers its module), and `DELTA_CATALOG.md` (**required** for an uplift: if missing, say the uplift command produces
it first, and stop). If `ASSESSMENT.md`, `topology.json` or (except for an uplift) `BUSINESS_RULES.md` is missing,
say which command produces it and stop.

Target versions are looked up with web tools, never from memory; nothing out of support unless the person chose it.

## 2 — Confirm the migration choices (a person decides)

Before writing, ask with the structured question tool (VS Code `askQuestions`, Copilot CLI `ask_user`), in Japanese,
the choices the plan depends on that `intent.json` does not already settle — at most four questions, each with a
recommended option first. For a Struts 1 / JSP web application moving to Spring Boot, for example:

- 「画面（JSP）の置き換え先は？」 — 「Thymeleaf（推奨）」「REST API + 別のフロントエンド」「JSP のまま（Spring MVC）」
- 「ActionForm の入力検証は？」 — 「Bean Validation（推奨）」「Spring の Validator」
- 「認証の扱いは？」 — 「Spring Security（推奨）」「今のセッション管理を移植」

Record the answers in the brief (Objective and Target Architecture) and, in Open Questions, anything left open.
Without the tool, take the recommended options and list them as open questions for the approver.

## 3 — Write the brief

Write `analysis/<system>/MODERNIZATION_BRIEF.md` with these sections, in this order, headed exactly `## 1. Objective`
… `## 8. Approval Block`:

1. **Objective** — one paragraph: from what, to what, why now.
2. **Target Architecture** — a Mermaid C4 container diagram, a table mapping each legacy component to its target, and
   the target versions table (component, version, support end, source and date checked, status).
3. **Phased Sequence** — 3–6 phases: strangler fig (lowest risk, fewest dependencies first) for a cross-stack rewrite,
   build-graph leaf first for an uplift (the test harness first if it cannot run on the target; a delta every consumer
   shares as its own coordinated phase; a node with consumers outside the scope gets an explicit decision). Every phase
   in exactly this shape:

   ```
   #### Phase N — <名前>
   Command: /modernize-transform | /modernize-uplift | /modernize-reimagine   (exactly one)
   Modules: <module ids exactly as in topology.json, comma separated>
   Scale: S | M | L | XL
   Risk: <level>; <top 2 risks and mitigations>
   Entry criteria:
   - [ ] <a checkable condition>
   Exit criteria:
   - [ ] <a checkable condition>
   ```

   Scale ranks phases; it is never a duration (no person-months, weeks or dates anywhere). Criteria are conditions, not
   claims. Phase 1 is a pilot: name its first unit, and say that what the pilot surfaces is expected to revise the
   brief. Draw the phases as a Mermaid `flowchart LR`, never a `gantt`. The approver steers execution by editing this
   file: the build commands may tick a box or add a `Proposed revision:` line, never reword a criterion.
4. **Business Walkthroughs** — per persona flow in `topology.json`: what happens in business language, the legacy
   modules, the phase that replaces each.
5. **Behavior Contract** — the P0 rules that must be proven equivalent before a phase ships (they become the
   regression suite). A P0 rule below High confidence is a blocker for its phase. A rule a person marked `wrong` or
   `discuss` may appear only on a line that says it is open or blocked.
6. **Validation Strategy** — per phase: characterization tests, contract tests, dual-execution diff, property tests,
   manual UAT.
7. **Open Questions** — every decision needed before Phase 1, as checkboxes.
8. **Approval Block** —

   ```
   Approved by: ________________  Date: __________
   Approval covers: Phase 1 only | Full plan
   ```

Run `brief check <system>` and fix everything it reports until it passes.

## 4 — Present and stop

Run `report build <system>`. Summarize the brief in Japanese (objective, phases with their commands and modules, the
blockers and open questions) and **stop**: nothing else happens until a person approves. Tell them how: run this
command again with `--approve`, or sign in the dashboard (`/code-modernization:modernize-panel`), and that approving records the brief's
current text (editing it afterwards needs a new approval). 「異論なし」 is not approval.

## Approval (`--approve`)

Run `brief check <system>` first; if it fails, show the problems and stop. Then ask with the structured question tool:
the approver's name (typed), and the scope: 「フェーズ 1 のみ（推奨）」 or 「計画全体」. Never approve on the person's
behalf, and never without the tool's answer (in a non-interactive run, say approval needs a person and stop). Run
`brief sign <system> --name "<name>" --covers phase1|full`, then `status <system>`, and give the next command exactly as
it printed it.
