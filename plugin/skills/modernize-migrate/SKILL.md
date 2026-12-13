---
name: modernize-migrate
description: 固定済みの基準をもとに、1 つの機能を新しい技術のコードへ実装し、変更したファイルを登録する。必要なモジュールのうち、まだ作っていないものだけを作り、共有モジュールは再利用する。「この機能を移植して」「新しいコードを書いて」「次の機能を実装して」と言われたとき、または cm status の次の操作が modernize-migrate のときに使う。
---

# modernize-migrate — 機能の実装

1 回に 1 機能。`cm` の呼び出し方は [../modernize/references/cm.md](../modernize/references/cm.md)。

## 手順

1. 対象の機能を決める（`cm status --json` の `next`）。基準が無ければ、先に `modernize-baseline`。
2. `cm guide migrate` で、パックの置き換えの指針を読む。`cm features show --json` で、必要なモジュール（`modules`）と共有のもの（`shared`）を確認する。**既に作ったモジュールは再利用し、書き直さない。**
3. 基準（`migration/<ID>/baseline.json` と `observed/`）を読み、旧システムが返したもの（ステータス、リダイレクト、本文）を、実装の目標にする。
4. 実装する。作業が大きいときは `migrator` agent に、**重ならない担当ファイル**を指定して委任する。共通の処理は 1 人が持つ。新しい技術の流儀で書く（旧の構造を 1 対 1 で写さない）。ただし**振る舞いは旧に合わせる**。
5. 新側の試験を書き、`commands.test` で通す。試験は、基準のシナリオから起こす。
6. 変更したファイルを登録する: `cm migrate <ID> --file 実装.json`。
   ```json
   {"summary": "実装の要約",
    "files": ["modernized/orders/src/main/java/.../OrderController.java"],
    "mapping": {"S-1a2b3c4d5e": ["modernized/orders/src/main/java/.../OrderController.java"]}}
   ```
   **機能の全入口**が `mapping` に要る。出力の `sharesFilesWith` は、同じファイルを変更した他の機能で、その機能は自動で再比較の対象になる（人には聞かない）。
7. 次は `modernize-verify`。

## なぜファイルを登録するか

新旧の比較が通った後に、別の機能が共有のコードを書き換えたとき、**どの機能が影響を受けるかは、新コード側のファイルの重なりで決まる**。旧コードで同じファイルにあったかどうかでは決まらない。登録しておけば、`cm status` が自動で再比較を促す。
