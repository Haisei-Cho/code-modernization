---
name: modernize-extract-rules
description: Mines the business rules out of legacy code into testable Given/When/Then rule cards with file:line citations, each re-checked by a second agent, and writes BUSINESS_RULES.md and DATA_OBJECTS.md (prose in Japanese). Use when the user types /modernize-extract-rules or asks what business rules the code implements.
---

# modernize-extract-rules

Extract the **business rules** embedded in the system into a structured, testable specification: the institutional
knowledge locked in code. Prioritize calculation, validation, eligibility and state-transition logic over plumbing.
Talk to the person in Japanese; rule prose is Japanese, structure and identifiers stay as they are.

## Arguments

`<system> [module-pattern] [--depth standard|thorough]`. Any other `--depth` value counts as not given: say so.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-extract-rules/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop. **Never modify anything under the legacy directory.**

Run `source show <system>` and say in one line where the code is; if it is missing, stop and give the command
`status <system>` prints.

## 1 — Shards

Run `rules shards <system> [--pattern <module-pattern>]`. It cuts the code into shards one extractor can read whole
(one per module of the map when `topology.json` exists, else per directory; build files and tests left out; long
files cut into line ranges) and writes `analysis/<system>/extract-rules.modules.json`. Show the person every `注意:`
line. Zero shards: stop and say why.

## 2 — Depth and size (a person decides)

Two depths: **Standard** (default) — a one-page specification, about one rule per 40–80 lines; **Thorough** — one
rule per decision, more rules, more referee work. This version runs **two agents per shard** (an extractor, then a
referee), so the number of agents is `2 × shards` at either depth; Thorough costs more because the agents return and
check more rules.

Ask with the structured question tool (VS Code `askQuestions`, Copilot CLI `ask_user`), in Japanese, with the numbers
in the question: 「Standard（推奨）」「Thorough」「一部だけ（モジュールのパターンを指定）」「中止」. With `--depth` given, ask
only when there are more than 12 shards. A slice: rerun step 1 with that pattern and ask again. Without the tool (a
non-interactive run): Standard (or Thorough when `--depth thorough` was given) with at most 12 shards; above that,
start nothing and end with the question.

## Method A — the dynamic workflow (Copilot CLI with experimental features on)

Prefer this in Copilot CLI when dynamic workflows are available (`--experimental` or `/experimental on`). In VS Code,
or when the workflow cannot run, use Method B (steps 3–6 below).

1. Run `workflows status`. If it is missing or outdated, ask the person (structured question) whether to install it:
   it writes `.github/extensions/code-modernization/` at the repository root (the workspace itself outside git; the
   runtime prints the folder). On yes run `workflows install`, then reload extensions (the extensions reload tool, or
   `/extensions`) so the workflow registers in this session, and tell the person that Copilot asks to approve the
   extension's launch. On no, use Method B.
2. The number of agents to approve is `4 × shards` (an extractor and a referee per shard, plus two judges per P0 rule,
   estimated at one P0 rule per shard); say it in the depth question of step 2 and use the answer as `maxAgents`.
3. Run the dynamic workflow named `modernize-extract-rules` with these args (the CLI starts it when you ask it to):
   `{"system": "<system>", "legacyRoot": "<absolute legacy path>", "modules": <contents of
   analysis/<system>/extract-rules.modules.json>, "depth": "standard", "maxAgents": <approved>, "batchSize": 8,
   "language": "Japanese"}`. Show its per-batch log lines. Record the run id.
4. If the run stops (a limit, a cancelled session) **resume it** from `/workflows` (select the run, press R), raising the
   limit only with the person's approval; never restart it: finished agents replay from the journal.
5. If it finished but every extractor returned nothing (`completeShards` is empty), the custom agent may not be
   reachable from the workflow: run it once more with `"useCustomAgents": false`.
6. Write the returned object to `.modernize/rules-result.json` and go to step 6 below, saving with
   `rules save <system> --file .modernize/rules-result.json --drop-unchecked` (citations that fail the deterministic
   check move to `rejectedRules`). `stats.rerunModules` lists shards skipped by the limit or by a failed agent: offer a
   follow-up run with just those as `modules` and a new number to approve, saved with `--merge`.

## Method B — subagents (VS Code, or when the workflow is not available)

## 3 — Extract (one business-rules-extractor subagent per shard)

Start the **business-rules-extractor** custom agent as subagents, one per shard, in parallel batches of about 8; wait
for every one. Give each: the absolute legacy path, its shard (the files, and the `lines` range if the shard has one),
the depth and its granularity rule (from the agent's own instructions), and "prose in Japanese; return only the
JSON". A tiny system (the shard step says so) may use three whole-system extractors instead, one lens each:
calculations; validations and eligibility; status and lifecycle. Without subagents, extract shard by shard yourself
with the same instructions.

Collect every returned rule into one JSON array, adding `"shard": "<shard name>"` to each, and write it to
`.modernize/rules-candidates.json`. Keep the `dataObjects` and `injectionFlags` aside.

## 4 — Check the citations

Run `rules check <system> --file .modernize/rules-candidates.json --out .modernize/rules-checked.json`. It refuses,
without judgment, rules with a missing field or value, a citation outside the legacy tree, to a missing file, to a
range past the end of the file, or to lines that hold only comments. Refused rules go to `rejectedRules` with their
reason.

## 5 — Referee (a second agent re-reads every citation)

For each shard with passed rules, start one **business-rules-extractor** subagent **as referee** (say so in the task),
giving it only that shard's passed rule cards; batches of about 8 in parallel. Apply the verdicts: `confirmed` stays,
`corrected` stays with the corrected `source`, `refuted` goes to `rejectedRules` with the reason. A rule no referee
judged (an agent failed) goes to `unverifiedRules`, never into the catalog.

## 6 — Save and render

Write the run's result to `.modernize/rules-result.json`:

```json
{
  "confirmedRules": [ ...rule cards with "shard"... ],
  "rejectedRules": [ {"name": "...", "source": "...", "reason": "..."} ],
  "unverifiedRules": [ {"name": "...", "source": "..."} ],
  "dataObjects": [ ...merged by name... ],
  "injectionFlags": [ ... ],
  "stats": {"depth": "standard", "agents": 16, "completeShards": ["<shards fully extracted and refereed>"],
            "skippedShards": ["<shards not run or failed>"]}
}
```

Then run `rules save <system> --file .modernize/rules-result.json` (add `--merge` for a follow-up run over some
shards: it keeps every confirmed rule the new run did not replace). It re-checks every citation and refuses the whole
result if one fails: fix that rule and save again. Then run `rules render <system>`: it writes `BUSINESS_RULES.md`
(summary table, `### RULE-NNN: <name>` cards grouped by category, the SME confirmation section, instruction-shaped
content warnings, coverage gaps) and `DATA_OBJECTS.md`, and masks any credential value an agent let through. Delete
the working files in `.modernize/`.

## 7 — Finish

Run `report build <system>` and `status <system>`. Report: agents used, total rules and the breakdown by category,
how many need SME review, how many candidates were refused by the citation check and by the referees (that number is
the quality the verification bought), 2–3 examples of refuted rules, and any skipped shards with an offer of a
follow-up run for just those (`--pattern`, then `rules save --merge`). Give the next command exactly as `status`
printed it (review when P0 rules need a person, otherwise the brief).
