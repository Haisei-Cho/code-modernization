---
name: modernize
description: レガシーシステムのモダナイゼーション（移行・刷新・作り直し）を始める、または再開するときの入口。旧コード・設計書・動作確認できる旧システムの URL・新コードの場所を聞き、作業用リポジトリの AGENTS.md と設定を作る。「このシステムを移行したい」「古いフレームワークや言語から新しい技術へ」「旧システムと同じ動きにしたい」「モダナイゼーションを始めたい」と言われたら、他の作業より先に必ずこの skill を使う。
---

# modernize — 取り込み（関門 G1）

人に確認するのは、ここと機能一覧（`modernize-discover`）と差異（`modernize-verify`）の 3 か所だけ。**ここで聞き漏らすと後で何度も止まる**ので、1 回でまとめて聞く。`cm` の呼び出し方は [references/cm.md](references/cm.md)。

## 手順

1. `cm status --json` を実行する。設定が既にあれば、取り込みは済み。`next` を伝えて終わり（再開）。
2. 次を**1 つの質問にまとめて**聞く（構造化された質問の道具があれば使う。無ければ 1 通のメッセージで）。分かる範囲で足りる。
   - システム名と、移行の目的（例:「旧技術から新技術へ。画面の挙動は変えない」）
   - **旧コード**の場所、技術名とバージョン（例:「Java 8、独自フレームワーク」）、画面の文字コード
   - **設計書・資料**の場所（無ければ「無し」で構わない。後でコードと実動作から機能を推定する）
   - **動いている旧システム**の URL（ベース URL のみ）と、それが**テスト環境か**（更新してよいか）、データのリセット方法（コマンド）
   - ログインが要るなら、ID とパスワードを入れた**環境変数の名前**（値は聞かない・書かない）
   - **新コード**の場所と技術、試験コマンド、起動コマンド（新システムを動かして比較するため）
   - 制約（触ってはいけない範囲、期限、使えないツールなど）
3. 見つからない場所は探してから聞く（資料は `*.xlsx` `*.docx` `*.pdf` `docs/` など）。**聞けば分かることを推測で埋めない。**
4. 回答を JSON にして `cm init --file` を実行する。形は下の例。出力の `activePacks` が、技術に合うパック。
5. `cm packs check`。旧・新の技術に**パックが無い**ときは、そう伝え、`create-pack` で作れることを案内する（パック無しでも進められる）。
6. 有効なパックに `questions` があれば、その追加の質問だけを聞き、回答を `constraints` に足して `cm init` を再実行する。
7. `cm report` を実行し、次の操作（`modernize-discover`）を伝える。

## 回答 JSON の例

```json
{
  "system": "orders",
  "goal": "旧技術から新技術へ。画面の挙動は変えない。",
  "components": [
    {"id": "old-web", "side": "legacy", "path": "legacy/orders", "stack": "Java 8 / 独自フレームワーク", "kind": "web",
     "url": "http://localhost:8080/orders", "testOnly": true, "commands": {"reset": ["sh", "tools/reset-db.sh"]}},
    {"id": "new-web", "side": "target", "path": "modernized/orders", "stack": "新技術の名前と版",
     "url": "http://localhost:9090", "testOnly": true, "commands": {"test": ["mvn", "-q", "test"], "reset": ["sh", "tools/reset-db.sh"], "start": ["<起動コマンド>"]},
     "testReports": ["target/surefire-reports/*.xml"], "startTimeout": 120}
  ],
  "documents": ["docs/設計書"],
  "constraints": ["ログインの ID とパスワードは環境変数 TEST_USER / TEST_PASS"]
}
```

`legacy/orders` は旧コードへのリンク（ジャンクション）やコピーを置く場所。**旧コードは変更しない。** 認証情報の値が JSON に入っていると `cm` が拒否する。`commands.start`（止まっているときだけ `cm` が起動し、終わったら止める）、`testReports`（試験の JUnit XML の glob。件数の確認に使う）、`commands.canary`（わざと壊して試験が落ちるかの確認）、`commands.batch`（バッチの観測）は分かる範囲で聞いて登録する。

## なぜ 3 か所だけか

確認が多いと、人は読まずに承認し始め、確認の意味がなくなる。機能と共有モジュールの対応、実施順序、シナリオ、実装計画は、証拠を残して**確認なしで進め**、`REPORT.html` から事後に覆せるようにしてある。
