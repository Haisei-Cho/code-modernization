# Modernization Brief — mailreader

## 1. Objective
Struts 1 の MailReader を Spring Boot 4.2 + Java 21（Thymeleaf）へ段階的に書き換えます。

## 2. Target Architecture
```mermaid
C4Container
  title MailReader
```

| Legacy | Target |
|---|---|
| LogonAction | LogonController |

## 3. Phased Sequence
```mermaid
flowchart LR
  P1 --> P2
```

#### Phase 1 — ログオン（パイロット）
Command: /modernize-transform
Modules: LogonAction, Logon.jsp
Scale: S
Risk: 低; セッションの扱い
Entry criteria:
- [ ] RULE-001 が確定している
Exit criteria:
- [ ] ログオンの P0 ルールが新旧で同じ結果になる

#### Phase 2 — 購読の管理
Command: /code-modernization:modernize-transform
Modules: SubscriptionAction, MainMenuAction
Scale: M
Risk: 中; 永続化
Entry criteria:
- [ ] フェーズ 1 の出口条件を満たしている
Exit criteria:
- [ ] 購読の P0 ルールが新旧で同じ結果になる

## 4. Business Walkthroughs
| 利用者 | 流れ | モジュール | フェーズ |
|---|---|---|---|
| 購読者 | ログオン | LogonAction | 1 |

## 5. Behavior Contract
- RULE-001 パスワード一致

## 6. Validation Strategy
特性テストと新旧の比較。

## 7. Open Questions
- [ ] セッションの有効期限

## 8. Approval Block
```
Approved by: ________________  Date: __________
Approval covers: Phase 1 only | Full plan
```
