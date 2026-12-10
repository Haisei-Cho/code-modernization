---
name: modernize-assess
description: What am I dealing with? Assesses a legacy system — inventory, complexity, architecture, technical debt, security findings, documentation gaps and a recommended modernization pattern — and writes a shareable ASSESSMENT.md in Japanese. Use when the user types /modernize-assess or asks for an assessment of legacy code.
---

# modernize-assess

Assess the system so an engineering lead could take a fact-grounded brief into a budget meeting. Talk to the person in
Japanese; write `ASSESSMENT.md` in Japanese with the fixed English section headings below.

## Arguments

`<system> [--show-secrets]`, or `--portfolio <dir>` for **Portfolio mode** (below).

## Portfolio mode (`--portfolio <dir>`)

Sweep every immediate subfolder of `<dir>` into a heat-map a steering committee can sequence a program from.

1. Run `portfolio scan <dir> --json`. It measures every system the same way (size, complexity per KSLOC, the most
   complex file, documentation coverage, the relative scale index) and writes `analysis/portfolio.json` and
   `analysis/portfolio.html`. Tell the person the system count: the next step starts one agent per system.
2. Judgment per system (dependency freshness, a risk grade with a one-sentence reason):
   - **Method A** (Copilot CLI with experimental features on; `workflows install` with the person's yes if needed):
     run the dynamic workflow `modernize-portfolio-assess` with `{"parentDir": "<absolute dir>", "systems": <the rows
     from step 1>, "maxAgents": <system count>, "language": "Japanese"}`.
   - **Method B:** one **legacy-analyst** subagent per system, in batches of about 8, with the same question.
   Write the notes to `.modernize/portfolio-notes.json` as `[{"system", "dependencyFreshness", "risk", "riskReason"}]`
   (`risk`: low, medium, high or critical).
3. Run `portfolio render --notes .modernize/portfolio-notes.json --recommendation "<2–3 sentences in Japanese: which
   system goes first and why>"` and delete the notes file. Never write a duration, a cost or person-months: the index
   ranks, it does not estimate. Tell the person to open `analysis/portfolio.html`, then stop.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-assess/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop. Never write a command for the person yourself; copy the runtime's.

**Never modify anything under the legacy directory.**

## Step 1 — Where the code is

Run `source show <system>` and say in one line where the code is. If it reports that the code is missing, stop: the
fix is the front door with `--source` (run `road <system>` or `status <system>` to get the exact command).

## Step 2 — Inventory (measured, not estimated)

Run `metrics <system>`. It counts files, non-blank lines and decision points per language the same way for every
system, lists the most complex files, records `analysis/<system>/metrics.json`, and prints the relative scale index.
Use these numbers as they are. **The index ranks systems by size; it is never a timeline or a cost**: never print
person-months, schedules, costs or dates.

## Step 3 — Technology fingerprint

From the files, with evidence: languages, frameworks and runtime versions; build system and manifests; data stores
(schemas, DDL, ORM configs, XML stores); integration points (queues, APIs, batch interfaces, screens); tests present
and a rough coverage signal. `PREFLIGHT.md` already has the stack check: build on it, do not repeat it.

## Step 4 — Deep analysis (three subagents, in parallel)

Start these three custom agents as subagents at the same time and wait for all of them (never end your turn while one
is running). Give each the absolute path of the legacy directory and ask for Japanese prose:

1. **legacy-analyst** — 「<path> の構造マップを作ってください。主要な機能ドメイン（5〜12 個。付随的なサブシステムは 1 つにまとめる）、各ドメインに属するファイル、ドメイン間の依存関係（制御の流れと共有データ）。Markdown の表と、`subgraph` でまとめた Mermaid の `graph TD`（辺は 40 本程度まで）で返してください。パスはリポジトリ相対で引用し、参照先のない参照も指摘してください。」
2. **legacy-analyst** — 「<path> の技術的負債を挙げてください。デッドコード、非推奨 API、重複、神クラス、エラー処理の欠如、ハードコードされた設定。改善の価値が高い順に上位 10 件、それぞれ file:line 付きで。認証情報の値はマスクしてください。」
3. **security-auditor** — 「<path> の脆弱性を調べてください。インジェクション、認証の弱さ、ハードコードされた秘密情報、脆弱な依存関係、入力検証の欠如。CWE 付きの表（file:line と深刻度）で返してください。認証情報はすべてマスクしてください（file:line と 2〜4 文字のプレビューだけ）。」

If subagents are not available, do the three analyses yourself, one after another, with the same instructions.

## Step 5 — Production runtime overlay (optional)

If telemetry exists (logs, monitoring exports the person can supply), tag the key routes or jobs with their p50/p95/
p99 and call out the highest-variance domain. Otherwise write 「テレメトリなし」 in that section.

## Step 6 — Documentation gaps

Compare what the code does with what README, docs and comments say: the top 5 behaviors or subsystems a new engineer
would need explained.

## Step 7 — Secrets first, then the assessment

If any credential was found: run `secrets guard <system>`. It prepares `analysis/.gitignore` and prints where
`SECRETS.local.md` may be written (inside the workspace only when git is confirmed to ignore it; otherwise in the
person's home folder). Write the credential inventory there: per credential a masked preview, `file:line`, type, what
it grants, production or test guess, rotation advice. Only with `--show-secrets`, and only when the guard chose the
workspace, add a raw-value column, in that file alone. Tell the person where the file is and why.

Masking applies to every section of `ASSESSMENT.md`, whichever agent produced the finding. Security Findings points to
「認証情報の一覧は SECRETS.local.md（共有しないこと）」.

Write `analysis/<system>/ASSESSMENT.md` with exactly these `##` headings, in this order, the prose in Japanese:

`## Executive Summary` (3–4 sentences: what it is, how big, how risky, the headline recommendation) ·
`## System Inventory` (the metrics tables) · `## Architecture at a Glance` (the domain table; refer to the diagram) ·
`## Production Runtime Profile` · `## Technical Debt` (top 10) · `## Security Findings` (CWE table) ·
`## Documentation Gaps` (top 5) · `## Relative Scale` (the index and KSLOC, and the sentence that it is not a
timeline or a cost) · `## Recommended Modernization Pattern`.

The last section starts with these two lines, then a one-paragraph rationale in Japanese:

```markdown
- **Pattern:** Refactor
- **Route:** transform
```

- Pattern: one of `Rehost`, `Replatform`, `Refactor`, `Rearchitect`, `Rebuild`, `Replace`.
- Route: `uplift` (a newer version of the same technology), `transform` (another technology, piece by piece),
  `reimagine` (a new architecture), or `none` for Rehost and Replace, which change no code: then say what the analysis
  is still good for (Rehost: map, harden and the preflight build check show what the move must carry; Replace:
  extract-rules turns what the system does into acceptance criteria for the replacement).
- If the recommendation names a target version, look it up with web tools, never from memory.
- If `intent.json` records a goal, say whether the recommendation agrees with it and why.

Also write `analysis/<system>/ARCHITECTURE.mmd`: the domain diagram (Mermaid only, no fences).

## Step 8 — Check and finish

Run `assess check <system>`. It verifies the headings, the Pattern and Route lines, that no credential value and no
person-month estimate slipped in. Fix everything it reports and run it again until it passes.

Then run `report build <system>` and `status <system>`. Tell the person the assessment is ready
(`analysis/<system>/ASSESSMENT.md`, and the report path), summarize the Executive Summary in two lines, and give the
next command exactly as `status` printed it.
