---
name: modernize-preflight
description: Checks whether this environment can analyze and modernize a legacy system before anything else runs. Links the code into the workspace, asks the five questions only a person can answer, finds where builds run (Docker, else the local toolchain), proves the legacy build works on a copy, and writes PREFLIGHT.md. Use when the user types /modernize-preflight or asks whether the environment is ready.
---

# modernize-preflight

Check whether this environment can analyze, and later modernize, the system, and tell the person exactly what to fix
before the other commands run into it. Run every check even when an early one fails: the point is one complete
readiness report, not the first error. Talk to the person in Japanese.

## Arguments

`<system> [target-stack] [--source <path>]`. A `target-stack` that starts with `--` is a flag, not a stack. When no
target is given, take it from `analysis/<system>/intent.json` (`to`), if any.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-preflight/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop. Never write a command for the person yourself; copy the runtime's.

**Never modify anything under the legacy directory.** Builds run on a copy (the runtime does this).

## Where the code lives

- With `--source <path>`: run `source link <system> --source <path>`. It makes a link (a junction on Windows) and
  never copies or replaces anything; if it refuses, show its message and continue with what is there.
- Then run `source show <system>` and say in one line where the code is.

## Check 0 — Ask the person (answers that are not in the source)

Ask **only** these five questions, with the structured question tool (VS Code `askQuestions`, Copilot CLI `ask_user`),
never in chat text, in Japanese, each with a 「わからない」 option, and let the person type their own answer. While the
questions are open, run the other checks; none of them needs the answers.

1. `scope` 「このコードはシステム全体ですか、それとも大きなコードベースの一部ですか？ 一部なら、外のどこがこの中のコードに依存していて、それを壊してもよいですか？」
2. `build` 「この環境でビルドとテストができますか？ CI 全体はどのくらいかかりますか？」
3. `bespoke` 「社内のパッケージフィード、コード生成、標準ツールのラッパーなど、知らないと気づかない独自のビルドの仕組みはありますか？ どこに書かれていますか？」
4. `prior` 「以前にモダナイゼーションを試みたことはありますか？ 何がうまくいきませんでしたか？」
5. `offLimits` 「今回変更してはいけないもの（他チームの所有物、凍結ブランチ、生成コード）はありますか？」

Keep each answer **word for word**. Without the tool (a non-interactive run) or when skipped, leave it empty: the
report turns it into an open item for a person.

## Check 1 — Stack

Run `scan <legacy path>` and read the build files it points to. Report languages, build system, deployment and
config descriptors (for Java web apps: `web.xml`, `struts-config.xml`, Spring XML).

## Check 2 — Analysis tooling

Look for `scc` or `cloc` (optional: the runtime's `scan` already counts lines). Missing is ⚠️ with the install page,
never ❌.

## Check 3 — Build toolchain (prove it on THIS code)

1. Read the build definition first: the CI or pipeline files, the parent build file, `settings.xml` / `.mvn/`, private
   registries. Quote the pinned versions and where dependencies come from; flag anything bespoke.
2. Run `buildenv detect <system>`. It looks (never installs) for Docker first, then the local toolchain, and records
   the result in `.modernize/config.json`. If it finds nothing, show its list of what to install and **stop asking for
   builds**: do not install anything yourself.
3. Run `buildenv smoke <system>`. It builds and tests a copy of the legacy code (Docker: the code is mounted
   read-only) and records `BUILD_CHECK.json` and `BUILD_CHECK.log`. A failed build is the most valuable result of
   this command: read the log tail, diagnose the real cause (missing dependency, wrong JDK, private repository), and
   say it plainly.
4. **Target stack** (the `target` check), when one is known: prove it with a throwaway project, not a version string.
   In a new temporary directory **outside** the workspace's legacy directory, create the smallest project the stack
   allows (for Spring Boot: one application class, one passing test, the stack's build file), build it and run the
   test **in the same mode `buildenv detect` chose** (Docker: an official image for the target, for example
   `maven:3.9.9-eclipse-temurin-21` for Java 21; local: the local tools), then delete the directory. If the target names
   a version, check with web tools (never from memory) that it is still supported; out of support or unverified is ⚠️
   with the date or the page to check.

## Check 4 — Source completeness

Referenced-but-missing includes or imports, deployment and config descriptors, data definitions (DDL, schemas, ORM
mappings), binary-only artifacts (jars or DLLs with no source). Count and name the top ones.

## Check 5 — Optional context

Production logs or telemetry available? Is the legacy code under version control with real history?

## Check 6 — Scope boundary

Is the system the whole world or a slice? Resolve the link, look for a repository or build root above it and for
build files or includes inside that reach outside. Report **outbound** (inside depends on outside) and **inbound**
(outside depends on inside: the blast radius) as lists. A standalone repository is `"standalone": true`.

## Check 7 — Is the source protected from edits?

This plugin's commands never edit the legacy directory, but nothing enforces that yet in Copilot. Report ⚠️ and say
the hard guarantee is the operating system: a read-only copy or mount. Never change any settings yourself.

## Report

Write your findings to `.modernize/preflight-draft.json` with your file tool (UTF-8):

```json
{
  "answers": {"scope": "", "build": "", "bespoke": "", "prior": "", "offLimits": ""},
  "scopeBoundary": {"standalone": true, "outbound": [], "inbound": [], "note": ""},
  "checks": [
    {"id": "stack", "status": "ok", "found": "…", "fix": ""},
    {"id": "tooling", "status": "warn", "found": "…", "fix": "…"}
  ],
  "verdicts": {"assess": "ready", "map": "ready", "extract-rules": "ready", "brief": "ready",
               "transform": "gaps", "reimagine": "gaps", "uplift": "gaps", "harden": "ready"},
  "mostImportantFix": ""
}
```

- `checks[].id`: `stack`, `tooling`, `toolchain`, `target`, `completeness`, `context`, `scope`, `protection`;
  `status`: `ok`, `warn`, `fail`. Write `found` and `fix` in Japanese.
- `verdicts`: `ready`, `gaps` (can go ahead with gaps) or `not-ready`, per command:
  `assess`, `map`, `extract-rules` need checks 1–2 mostly green and few missing includes; `brief` needs only the
  discovery artifacts; `transform` and `reimagine` also need the **target** proven (a failed legacy build is `gaps`,
  not `not-ready`: the proof then falls back to recorded outputs); `uplift` needs the target version proven, says
  whether the source runtime is also here, and is `gaps` when check 6 found inbound consumers; `harden` needs check 2.

Then run `preflight write <system> --file .modernize/preflight-draft.json` (it renders `PREFLIGHT.md` with the five
answers, the scope boundary, the build check read from `BUILD_CHECK.json`, the checks and the readiness table) and
delete the draft. If it refuses the draft, fix what the message names and run it again.

Finally run `report build <system>`, then `status <system>`. Show the person the checks table from `PREFLIGHT.md`,
the single most important fix if anything is ❌, and the next command exactly as `status` printed it.
