---
name: modernize-harden
description: Security hardening pass on a legacy system — finds vulnerabilities (OWASP, CWE, dependency CVEs, secrets, injection), refutes false positives with independent judges, writes SECURITY_FINDINGS.md in Japanese and a reviewable remediation patch that a person applies. Use when the user types /modernize-harden or asks for a security review of legacy code.
---

# modernize-harden

Find the vulnerabilities, rank them, and produce a reviewable patch for the critical ones. This never edits the legacy
code: it writes findings and a proposed patch to `analysis/<system>/`, and a person decides whether to apply it. Talk to
the person in Japanese; write `SECURITY_FINDINGS.md` in Japanese with the fixed English headings below.

## Arguments

`<system> [--show-secrets]`.

## The runtime

Run the plugin runtime launcher from the `bin` directory two levels above this SKILL.md (this skill's directory is
`skills/modernize-harden/`), with the workspace as the working directory: the current working directory, which may be a subfolder of a git
repository (never switch to the repository root). Every relative path in this skill (`analysis/`, `legacy/`,
`modernized/`, `.modernize/`) is under it:

- Windows: `pwsh -NoProfile -File "<plugin>/bin/modernize.ps1" --host <host> <subcommand> ...` (`powershell` if no `pwsh`)
- macOS / Linux: `sh "<plugin>/bin/modernize" --host <host> <subcommand> ...`

`<host>` is `vscode` in VS Code (Copilot Chat), otherwise `cli`. Exit code 3: Python 3.14+ is missing; show the
message and stop. Run `source show <system>` and say where the code is; if missing, stop with the command `status`
prints.

## Step 0 — Secrets quarantine

Run `secrets guard <system>`: it prepares `analysis/.gitignore` and prints where `SECRETS.local.md` and any
`.local.patch` must go (beside the analysis only when git confirms they are ignored, otherwise in the home folder).
Credential values appear in exactly two such places: the `.local.patch` hunks (a diff that removes a secret contains
it) and, only with `--show-secrets` and only beside the analysis, `SECRETS.local.md`. Never anywhere else.

## Scan

**Method A — the dynamic workflow** (Copilot CLI with experimental features on; `workflows status`, then
`workflows install` with the person's yes if it is missing). Tell the person the agent count as a formula, **5 + N + M**:
five class finders, N refuters (one per distinct finding), M second judges (one per finding still Critical or High);
approve a number (for example 5 + 2 × the findings expected, at least 25) and run the dynamic workflow
`modernize-harden-scan` with `{"system": "<system>", "legacyRoot": "<absolute legacy path>", "maxAgents": <approved>,
"language": "Japanese"}`. Resume a stopped run from `/workflows`; never restart it. It returns `findings`,
`credentialFindings`, `refuted` (report the count: the precision verification bought), `unverified`, `deadFinders`,
`toolOutputs` and `injectionFlags` (show these prominently: someone tried to steer automated analysis).

**Method B — subagents** (VS Code, or without the workflow): start the **security-auditor** custom agent five times in
parallel, one class each (injection; authentication, session and CSRF; secrets and crypto; dependency versions and
CVEs; input validation, XSS, path traversal), then one **security-auditor** refuter per distinct finding, then a second
one per finding still Critical or High. A finding stays only when every judge it met calls it real.

## Triage

Write `analysis/<system>/SECURITY_FINDINGS.md` with these `##` headings: `## Scorecard` (counts by severity, top CWE
categories); `## Coverage gaps` (always: either 「5 つの観点すべてで結果が返り、すべての指摘を判定しました」, or each dead
class as **not scanned** and each unverified finding as **not judged**, with an offer to re-run just those — Method A:
the same workflow with `"classes": <deadFinders>, "findings": <unverified>`); `## Findings` (the table by severity: ID
SEC-NNN, CWE, severity, `file:line`, exploit scenario, fix; then dependency CVEs: package, version, CVE, fixed version);
`## Remediation Log`; `## Patch Review`. If credentials were found, write `SECRETS.local.md` where the guard said (masked
preview, `file:line`, type, what it grants, production or test guess, rotate) and put one line in the findings pointing
to it.

## Remediate

For each **Critical** and **High** finding, draft a minimal fix as unified diff hunks with `a/` and `b/` paths
**relative to the legacy tree**, each with a comment line above citing its finding (`# SEC-001: …`). Credential fixes
go in `security_remediation.local.patch` (where the guard said); everything else in
`analysis/<system>/security_remediation.patch`, with a comment-only placeholder for each credential hunk. Fill
`## Remediation Log`: finding id, one-line fix, which patch.

## Verify the patch

Start **security-auditor** on both patches against the legacy code: per hunk RESOLVES, PARTIAL or INTRODUCES-RISK with a
reason. While a hunk is PARTIAL or INTRODUCES-RISK, revise and re-review it, up to 3 rounds; a hunk still not clean is
removed and logged as 「手作業での対応が必要」 with the reason. Record the verdicts under `## Patch Review`.

Then run `security check <system>`: it checks the headings, that no credential value is in the shared files, and that
every hunk of the shareable patch applies to the legacy code as it is (a dry run; nothing is written). Fix what it
reports and run it again.

## Finish

Run `report build <system>` and `status <system>`. Tell the person: the findings and coverage gaps; the patch to review
and apply **themselves** (`patch -p1 -d <legacy path> < analysis/<system>/security_remediation.patch`, or `git apply`
in the legacy repository), the local patch the same way, and to rotate every exposed credential regardless; then
re-run this command to confirm. Give the next command exactly as `status` printed it.
