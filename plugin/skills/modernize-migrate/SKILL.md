---
name: modernize-migrate
description: 確定済みのベースラインをもとに、1 つの機能を新しい技術で実装し、変更したファイルを登録する。必要なモジュールのうち未作成のものだけを作り、共有モジュールは再利用する。モダナイゼーションの作業中（作業フォルダに .modernize/config.json がある）に「この機能を移植して」「次の機能を新しい技術で実装して」「旧システムと同じ動きで書き直して」と言われたとき、または cm status の次の操作が modernize-migrate のときに使う。移行と関係のない一般的な実装の依頼には使わない。
---

# modernize-migrate — 機能の実装

1 回に扱うのは 1 機能だけ。`cm` の呼び出し方は [../modernize/references/cm.md](../modernize/references/cm.md) を参照する。

## 手順

1. 対象の機能を決める（`cm status --json` の `next`）。ベースラインがなければ、先に `modernize-baseline` を行う。
2. `cm guide migrate` で、パックの置き換えガイドを読む。`cm features show --id <ID> --json` で、必要なモジュール（`modules`）と共有モジュール（`shared`）を確認する。**作成済みのモジュールは再利用し、作り直さない。**
3. ベースライン（`migration/<ID>/baseline.json` と `observed/`）を読み、旧システムが返したもの（ステータス、リダイレクト、本文）を実装の目標にする。
4. 新側のプロジェクトがまだなければ作り、**起動・テストのコマンドを登録する**（初期設定では聞いていない）。`cm init --file 新側.json` は同じ `id` のコンポーネントを更新するので、新側の項目だけを書けばよい。
   ```json
   {"components": [{"id": "new-web", "url": "http://localhost:9090", "testOnly": true, "startTimeout": 120,
     "testReports": ["<JUnit XML の出力先の glob>"],
     "commands": {"start": ["<起動コマンド>"], "test": ["<テストコマンド>"], "reset": ["<データを元に戻すコマンド>"]}}]}
   ```
   コマンドはパックの migrate ガイドに従う。`testReports` があるとテストの件数を確認でき、canary の判定も正確になる。`testOnly` と `reset` は旧側と合わせる（データを変更するシナリオは、新旧両方で `testOnly` が必要）。登録後に出る `doctor` の結果を確認する。
5. 実装する。作業量が多い場合は `migrator` agent に、**重複しない担当ファイル**を指定して任せる。共通処理は 1 つの agent にまとめて担当させる。コードは新しい技術の流儀で書き、旧コードの構造を 1 対 1 で写さない。ただし、**振る舞いは旧システムに合わせる**。
6. 新側のテストを書き、`commands.test` で通す。テストはベースラインのシナリオをもとに作り、**実装の誤り（比較や条件の取り違え）で失敗する**ようにする。`cm verify` は、実装を一時的に変えてもテストが失敗しない箇所を、証明の不足として示す（canary）。
7. 変更したファイルを登録する: `cm migrate <ID> --file 実装.json`。
   ```json
   {"summary": "実装の要約",
    "files": ["modernized/orders/src/orders/<注文取消のハンドラー>", "modernized/orders/src/orders/<注文のリポジトリ>"],
    "mapping": {"S-1a2b3c4d5e": ["modernized/orders/src/orders/<注文取消のハンドラー>"]}}
   ```
   `mapping` には**機能のすべての入口**が必要。出力の `sharesFilesWith` は、同じファイルを変更したほかの機能で、それらの機能は自動で再比較の対象になる（人には確認しない）。
   終了コード 1 のときは、出力の `unlisted`（直前の登録以降に変更されたのに `files` にないファイル）を確認する。この機能のために変更したファイルは `files` に加えて登録し直す。登録漏れがあると、そのファイルを後で別の機能が変えても、この機能は再比較の対象にならない。
8. 次は `modernize-verify` に進む。

## ファイルを登録する理由

ある機能の比較が通ったあとで、別の機能が共有コードを書き換えることがある。**どの機能が影響を受けるかは、新コード側のファイルの重なりで決まり**、旧コードで同じファイルにあったかどうかでは決まらない。ファイルを登録しておけば、影響を受ける機能の再比較を `cm status` が自動で促す。
