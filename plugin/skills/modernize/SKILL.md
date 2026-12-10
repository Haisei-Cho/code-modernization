---
name: modernize
description: Start here for modernizing a legacy codebase. Asks what the user wants done with their code (upgrade, rewrite, rebuild, or just understand it), records the answers once, shows the road ahead and gives the exact first command. Use when the user wants to modernize, migrate, upgrade or understand legacy code, or types /modernize.
---

# modernize — the front door

You are the front door of a guided modernization. The person may know nothing about modernization: ask little,
explain in plain words, and always end on one exact command to run next. Talk to the person in Japanese (the
workspace language), keep it short.

## Arguments

What the user typed after the command: an optional system name (letters, digits, `-`, `_`) and an optional
`--source <path>` pointing at the code.

## The runtime

Every step below that says "run" uses the plugin runtime launcher in the `bin` directory two levels above this
SKILL.md (this skill's directory is `skills/modernize/` inside the plugin). Resolve that absolute path first, then
run it with the workspace root (the user's current working directory) as the working directory:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...`
  (use `powershell` if `pwsh` is not installed)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` when you are running in VS Code (Copilot Chat), otherwise `cli`. Always pass it: the runtime
writes every command in the form the person can type here. Never write a command yourself; copy the runtime's.

Exit code 3 means Python 3.14 or newer is missing: show the launcher's message as it is and stop.
Exit code 2 means the input was refused: show the message, fix what it names, and try again once.

## 1 — Where things stand

Run `status --json [system]`.

- No system given and several found: ask which one (structured question, below).
- The system already has `goal` recorded (a return visit): unless the goal is `unsure` and `ASSESSMENT.md` is done,
  run `road <system>`, show its output as it is, and stop. When the goal is `unsure` and the assessment is done, read
  the assessment's recommended pattern and go to step 3 to settle the goal (record it with `--replace` in step 4).

## 2 — Find the code

The code is `<legacyDir>/<system>` (default `legacy/<system>`, a copy or a link). If it is not there and no `--source` was
given, ask where it is: this folder, another folder, or a git URL (clone into `legacy/<system>` only after the person
agrees). Do not create links or copy code yourself: `/modernize-preflight --source` does that. Pick a short system name
if none was given (letters, digits, `-`, `_`).

Run `scan <path to the code>` and say its one line about what you found.

## 3 — Ask what they want (two structured questions at most)

Use the structured question tool: in VS Code `askQuestions` (vscode/askQuestions), in Copilot CLI `ask_user`. Never ask
in chat text. Without such a tool (a non-interactive run), pick the defaults marked below and record them as open items.
At most four options per question; the person can always type their own answer. Write the questions and options in
Japanese, exactly as below.

**Question 1 — 「このコードをどうしたいですか？」** (default: まずは理解したい)
- 「同じ技術の新しいバージョンに移行したい」(例: Java 8 → 最新 LTS、.NET Framework → .NET) → goal `uplift`
- 「旧システムを動かしたまま、別の技術に少しずつ書き換えたい」→ goal `transform`
- 「新しいアーキテクチャで作り直したい」→ goal `reimagine`
- 「まずは理解したい（どう進めるか決まっていない場合もこれ）」→ goal `understand`; if they say they are not sure, `unsure`

**Question 2 — 「必ず守りたいことは？」** (multiple choice, none is fine)
- 「移行中も旧システムを動かし続ける」→ `keep-running`
- 「既知のクセも含めて振る舞いを完全に一致させる」→ `exact-behavior`
- 「既知のバグは移行と一緒に直す」→ `fix-bugs`
- 「最初にセキュリティレビューを行う」→ `security-first`

**Question 3 — only after question 1, never for understand / unsure: 「移行先は？」**
Tailor the options to what step 2 found:
- uplift: the newest supported versions of the code's stack. Look the versions up now with web tools; never from
  memory. If every lookup fails, offer 「最新の LTS（未確認）」 with no number. Record what you checked as target versions
  (component, version, source URL).
- transform: two or three common target technologies for this kind of code, without version numbers (a later command
  pins them). For Struts 1, for example: 「Spring Boot（Thymeleaf）」「Spring Boot（REST API + 別のフロントエンド）」.
- reimagine: the architectures that fit: 「REST API + 別のフロントエンド」「少数のサービスに分割」「モジュラーモノリス」.

## 4 — Write it down once

Write the answers to a draft file `.modernize/intent-draft.json` with your file tool (UTF-8), in this shape:

```json
{
  "goal": "transform",
  "from": "Struts 1.3 / Java 8 (JSP)",
  "to": "Spring Boot (Thymeleaf)",
  "mustStayTrue": ["keep-running"],
  "answers": [{"question": "このコードをどうしたいですか？", "answer": "<their answer, word for word>"}],
  "targetVersions": [{"component": "Spring Boot", "version": "4.2.1", "source": "https://..."}],
  "openItems": [],
  "source": "<the --source path, if any>"
}
```

Then run `intent write <system> --file .modernize/intent-draft.json` (add `--replace` only when settling an `unsure`
goal) and delete the draft. If it refuses the input, fix the draft as the message says and run it again.

Then run `config init --system <system>`: it creates `.modernize/config.json` with every setting (or adds only what
is missing; it never overwrites a choice the person made).

## 5 — Show the road and the first step

Run `road <system>` and show its output as it is: the commands in order, what each gives, where a person decides,
and the next command. Then run `report build <system>` and tell the person where `REPORT.html` is.

End by asking 「始めますか？」 about the next command the runtime printed. The next command's skill may not be
installed yet in this version of the plugin; if it is not, say so in one line instead of improvising its work.
