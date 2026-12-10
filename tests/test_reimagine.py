"""Reimagine: the spec and architecture gates, the approval bound to the text, and the services as built."""

from __future__ import annotations

import json

import pytest

from conftest import run_cli

SPEC = """# AI-native spec — billing

## Capabilities
- 利用者の登録

## Domain Model
```mermaid
erDiagram
  USER ||--o{ SUBSCRIPTION : has
```

## Interface Contracts
openapi: 3.1.0

## Non-functional requirements
夜間バッチ 30 分以内

## Behavior Contract
- RULE-001
"""

ARCH = """# Reimagined architecture — billing

## Container Diagram
C4Container

## Services

### Service: accounts
Responsibilities: 利用者の登録とログオン
Rules: RULE-001

### Service: subscriptions
Responsibilities: 購読の管理
Rules: RULE-002

## Technology
Spring Boot

## Target versions
| Spring Boot | 4.2.1 |

## Data migration
XML から PostgreSQL へ

## Critique
過剰な分割はしない
"""


@pytest.fixture
def specced(workspace):
    workspace.system("billing")
    workspace.file("legacy/billing/A.java", "class A {\n int a;\n int b;\n}\n")
    rules = {"confirmedRules": [
        {"name": n, "category": "Validation", "priority": "P0", "source": f"A.java:{i + 2}", "given": "g", "when": "w",
         "then": "t", "confidence": "High", "shard": "s"} for i, n in enumerate(("登録", "購読"))], "stats": {}}
    workspace.file("r.json", json.dumps(rules, ensure_ascii=False))
    run_cli("rules", "save", "billing", "--file", "r.json", cwd=workspace.root)
    workspace.file("analysis/billing/AI_NATIVE_SPEC.md", SPEC)
    workspace.file("analysis/billing/REIMAGINED_ARCHITECTURE.md", ARCH)
    return workspace


def test_a_complete_spec_passes(specced):
    assert run_cli("reimagine", "spec-check", "billing", cwd=specced.root).code == 0


@pytest.mark.parametrize("old, new, message", [
    ("## Interface Contracts", "## APIs", "Interface Contracts"),
    ("erDiagram", "graph TD", "erDiagram"),
    ("openapi: 3.1.0", "url: postgres://app:S3cretPw@db/app", "認証情報"),
])
def test_bad_specs_are_refused(specced, old, new, message):
    specced.file("analysis/billing/AI_NATIVE_SPEC.md", SPEC.replace(old, new))

    result = run_cli("reimagine", "spec-check", "billing", cwd=specced.root)

    assert result.code == 2 and message in result.err


def test_a_complete_architecture_passes(specced):
    result = run_cli("reimagine", "architecture-check", "billing", cwd=specced.root)

    assert result.code == 0 and "サービス 2 件" in result.out


@pytest.mark.parametrize("old, new, message", [
    ("Rules: RULE-002", "Rules: none", "RULE-002"),
    ("### Service: subscriptions", "### Service: accounts", "重複"),
    ("Responsibilities: 購読の管理", "", "Responsibilities"),
    ("## Critique", "## Review", "Critique"),
])
def test_bad_architectures_are_refused(specced, old, new, message):
    specced.file("analysis/billing/REIMAGINED_ARCHITECTURE.md", ARCH.replace(old, new))

    result = run_cli("reimagine", "architecture-check", "billing", cwd=specced.root)

    assert result.code == 2 and message in result.err


def test_the_approval_is_bound_to_the_architecture_text(specced):
    assert run_cli("reimagine", "services", "billing", "--json", cwd=specced.root).json()["approval"] == "unsigned"

    result = run_cli("reimagine", "approve", "billing", "--name", "山田", cwd=specced.root)
    assert result.code == 0 and "山田" in result.out
    assert run_cli("reimagine", "services", "billing", "--json", cwd=specced.root).json()["approval"] == "signed"

    path = specced.root / "analysis/billing/REIMAGINED_ARCHITECTURE.md"
    path.write_text(ARCH.replace("Spring Boot\n", "Quarkus\n"), encoding="utf-8")
    assert run_cli("reimagine", "services", "billing", "--json", cwd=specced.root).json()["approval"] == "changed"


def test_an_architecture_that_fails_the_check_cannot_be_approved(specced):
    specced.file("analysis/billing/REIMAGINED_ARCHITECTURE.md", ARCH.replace("Rules: RULE-002", ""))

    assert run_cli("reimagine", "approve", "billing", "--name", "山田", cwd=specced.root).code == 2


def test_services_show_their_state_tests_and_pending_rules(specced):
    specced.file("modernized/billing-reimagined/accounts/src/test/java/AccountsTest.java",
                 'class AccountsTest {\n  @Disabled("pending RULE-001")\n  void rule001() {}\n}\n')
    specced.file("modernized/billing-reimagined/accounts/target/surefire-reports/TEST-a.xml",
                 '<testsuite><testcase name="x"/><testcase name="y"><skipped/></testcase></testsuite>')

    data = run_cli("reimagine", "services", "billing", "--json", cwd=specced.root).json()

    accounts = next(s for s in data["status"] if s["name"] == "accounts")
    subs = next(s for s in data["status"] if s["name"] == "subscriptions")
    assert accounts["state"] == "scaffolded" and accounts["tests"]["total"] == 2 and accounts["pending"] == ["RULE-001"]
    assert subs["state"] == "not-started"
    assert data["services"][0] == {"name": "accounts", "responsibilities": "利用者の登録とログオン", "rules": ["RULE-001"]}
