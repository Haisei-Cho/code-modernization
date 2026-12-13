---
name: pack-spring-boot
description: 新側が Spring Boot（Spring MVC、Thymeleaf、Spring Security、Bean Validation、Maven / Gradle）の場合に、新側の実装・テスト・比較・セキュリティ強化で使う知識。旧システムの挙動（URL、ステータス、リダイレクト、Cookie、入力チェックのメッセージ、セッションの状態）を、新側で明示的に再現する方法をまとめている。新側が Spring Boot の機能を実装するとき、「Spring Boot で作り直したい」「移行先は Spring Boot」「新側は Spring」と言われたときは、modernize-migrate の前に必ず使う。
---

# Spring Boot パック（新側）

新側が Spring Boot の場合、旧システムの挙動は「フレームワークの既定動作」の違いによって、気付かないうちにずれていく。このパックは、ずれやすい既定動作を先に洗い出すためのものである。

| 段階 | ファイル | 概要 |
|---|---|---|
| baseline | `references/baseline.md` | 新側を比較できる状態にしておくための準備（テスト用の設定、リセット、起動） |
| migrate | `references/migrate.md` | 旧システムの挙動を、Spring のどの仕組みで明示的に書くか |
| verify | `references/verify.md` | 比較で誤判定しやすい点と、見落としやすい差異 |
| harden | `references/harden.md` | 新側で作り込まないようにすべき弱点 |

`cm guide <段階>` を実行すると、有効なパックの該当ファイルが出力される。起動コマンドは `commands.start` に、テストは `commands.test` と `testReports`（JUnit XML）に登録する。
