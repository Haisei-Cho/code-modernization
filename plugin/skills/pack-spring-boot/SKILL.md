---
name: pack-spring-boot
description: 移行先が Spring Boot（Spring MVC、Thymeleaf、Spring Security、Bean Validation、Maven / Gradle）のときの、新側の実装・試験・比較・強化の知識。旧システムの挙動（URL、ステータス、リダイレクト、Cookie、検証メッセージ、セッションの状態）を新側で明示的に再現する流儀を持つ。移行先が Spring Boot の機能を実装するとき、「Spring Boot で作り直したい」「新側は Spring」と言われたときは、modernize-migrate の前に必ず使う。
---

# Spring Boot パック（新側）

新側が Spring Boot のとき、旧システムの挙動は「フレームワークの既定動作」の違いで静かにずれる。このパックは、ずれやすい既定動作を先に洗い出す。

| 段階 | ファイル | 一言で |
|---|---|---|
| baseline | `references/baseline.md` | 新側で観測できるようにしておくこと（試験用の設定、リセット、起動） |
| migrate | `references/migrate.md` | 旧の挙動を、Spring の何で明示的に書くか |
| verify | `references/verify.md` | 比較で誤判定しやすい点、見落としやすい差異 |
| harden | `references/harden.md` | 新側で作り込まない弱点の系統 |

`cm guide <段階>` が、有効なパックの該当ファイルを出力する。起動は `commands.start`、試験は `commands.test` と `testReports`（JUnit XML）に登録する。
