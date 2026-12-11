---
name: modernize-review
description: Asks a person to confirm or correct the business rules that need judgement (P0 rules with a suspected defect, an SME question or less than High confidence) and records each verdict in RULE_REVIEWS.json, which the plan and the build honor. Use when the user types /modernize-review or wants to review extracted business rules.
---

# modernize-review

Agents mined the rules and a second agent checked every citation, but only someone who knows the business can say
whether a rule is **right**: whether a truncation is intended or a defect, whether a threshold is still the policy.
Ask, record each answer, and never edit `BUSINESS_RULES.md`. Talk to the person in Japanese.

## Arguments

`<system> [flagged|p0|all]` (default `flagged`).

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-review/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop.

## 1 — Choose the rules

Run `review list <system> --scope <scope> --json`. It returns the rules not decided yet, in RULE number order, with
their statement, Given/When/Then, citation, suspected defect and SME question, and how many are already decided. Say
how many rules will be asked (about a minute per ten). If none is left, say so and go to step 4.

Tell the person once that the same review works in the dashboard (`/code-modernization:modernize-panel`, then 「レビューを始める」), with
the keys 1–7 and the cited code shown beside each card; both write the same file.

## 2 — Ask

Use the structured question tool (VS Code `askQuestions`, Copilot CLI `ask_user`), never chat text, up to four rules per
call, in Japanese. One question per rule: the rule id as the header; the title, the plain-language statement, its
Given/When/Then on one line, the citation, and the suspected defect or SME question if it has one; three options:
「正しい」 (the rule is correct and wanted), 「誤り・不要」 (it misdescribes the code, or the code does this today but should
not), 「要相談」 (needs a discussion). The person can type a note instead: what is right, or the question to settle. Keep
it in their words. When they want to see the code, run `review lines <system> --rule <id>` and show it. Stop when they
say so.

Verdicts the person already typed in the request (「RULE-004 は誤り。意図的に切り捨てている」) are recorded as given,
without a question. Without the tool and without typed verdicts (a non-interactive run), do not guess: leave every
rule undecided and say so.

## 3 — Record

Write the answers to `.modernize/review-answers.json` as `[{"rule": "RULE-004", "verdict": "wrong", "note": "<their
words>"}]` (`confirmed` = 正しい, `wrong` = 誤り・不要, `discuss` = 要相談) and run
`review record <system> --file .modernize/review-answers.json`; delete the file afterwards. It merges into
`RULE_REVIEWS.json` under a lock (so the dashboard's verdicts are never lost), keeps an earlier note when a new verdict
has none, and rewrites `RULE_REVIEWS.md`. A verdict given by mistake is taken back with `review undo <system> --rule <id>`.

## 4 — What happens next

Run `report build <system>` and `status <system>`. Tell the person, in three lines: rules marked 誤り・不要 or 要相談 are
not settled; the brief lists them as open questions and never builds the behavior contract on them; the build commands
never use a wrong rule as a test oracle and stop while a P0 rule is still 要相談. Then give the next command exactly as
`status` printed it.
