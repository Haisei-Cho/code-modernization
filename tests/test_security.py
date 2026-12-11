"""Hardening: the SECURITY_FINDINGS.md gate, the patch dry run, and where hardening sits in the walk."""

from __future__ import annotations

import json

import pytest

from conftest import run_cli

FINDINGS = """# Security findings — billing

## Scorecard
Critical 1 / High 0

## Coverage gaps
All 5 finder classes returned and every finding was judged.

## Findings
| ID | CWE | Severity | Location |
|---|---|---|---|
| SEC-001 | CWE-89 | Critical | src/Dao.java:3 |

認証情報 1 件 — 一覧は SECRETS.local.md（共有しないこと）。password=****

## Remediation Log
- SEC-001: パラメーター化 → security_remediation.patch

## Patch Review
- SEC-001: RESOLVES
"""

DAO = 'class Dao {\n  String q(String id) {\n    return "select * from t where id=" + id;\n  }\n}\n'

PATCH = """# SEC-001: parameterize the query
--- a/src/Dao.java
+++ b/src/Dao.java
@@ -2,3 +2,3 @@
   String q(String id) {
-    return "select * from t where id=" + id;
+    return "select * from t where id=?";
   }
"""


@pytest.fixture
def scanned(workspace):
    workspace.file("legacy/billing/src/Dao.java", DAO)
    workspace.system("billing")
    workspace.file("analysis/billing/SECURITY_FINDINGS.md", FINDINGS)
    workspace.file("analysis/billing/security_remediation.patch", PATCH)
    return workspace


def check(workspace):
    return run_cli("security", "check", cwd=workspace.root)


def test_a_good_report_and_an_applicable_patch_pass(scanned):
    result = check(scanned)

    assert result.code == 0, result.err
    assert (scanned.root / "legacy/billing/src/Dao.java").read_text(encoding="utf-8") == DAO, "a dry run writes nothing"


@pytest.mark.parametrize("old, new, message", [
    ("## Coverage gaps", "## Gaps", "Coverage gaps"),
    ("password=****", "password=Hunter2024", "SECURITY_FINDINGS.md の 14 行目"),
])
def test_the_report_must_be_complete_and_masked(scanned, old, new, message):
    scanned.file("analysis/billing/SECURITY_FINDINGS.md", FINDINGS.replace(old, new))

    result = check(scanned)

    assert result.code == 2 and message in result.err


@pytest.mark.parametrize("patch, message", [
    (PATCH.replace('id=" + id;\n+', 'ID=" + id;\n+'), "当たりません"),
    (PATCH.replace("src/Dao.java", "src/Gone.java"), "ないファイル"),
    (PATCH.replace("+    return", "+    // jdbc:postgresql://app:S3cretPw@db/x\n+    return"), "認証情報"),
    ("no hunks here\n", "差分"),
])
def test_the_shareable_patch_must_apply_and_hold_no_secret(scanned, patch, message):
    scanned.file("analysis/billing/security_remediation.patch", patch)

    result = check(scanned)

    assert result.code == 2 and message in result.err


def test_a_hunk_a_few_lines_off_still_applies(scanned):
    scanned.file("legacy/billing/src/Dao.java", "// header\n// header\n" + DAO)

    assert check(scanned).code == 0


def test_no_report_yet(workspace):
    workspace.system("billing")

    assert check(workspace).code == 1


def test_security_first_puts_hardening_before_the_map(workspace):
    workspace.file("analysis/billing/intent.json", json.dumps({"goal": "transform", "mustStayTrue": ["security-first"]}))
    workspace.system("billing", "INTENT.md", "PREFLIGHT.md", "ASSESSMENT.md")
    workspace.file("legacy/billing/A.java", "class A {}\n")

    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-harden billing"

    workspace.file("analysis/billing/SECURITY_FINDINGS.md", FINDINGS)
    assert run_cli("status", "--json", cwd=workspace.root).json()["next"]["command"] == "/code-modernization:modernize-map billing"
