# code-modernization 利用ガイド

GitHub Copilot（VS Code の Copilot Chat / Copilot CLI）で、レガシーコードのモダナイゼーションを最初から最後まで案内するプラグインです。現状の把握 → 構造のマップ → 業務ルールの抽出 → 計画と承認 → 移行 → 「新しいコードが古いコードと同じように動く」ことの証明 → セキュリティの強化、までをコマンドに沿って進めます。

- レガシーのソースは**一切変更しません**。成果物は `analysis/<システム>/` と `modernized/` にだけ書きます。
- 判定（業務ルールの引用、証明の結果、計画の承認状態）は、モデルではなく**スクリプトがディスク上の証拠から計算**します。
- 人が判断するところ（質問への回答、疑わしいルールの判定、計画の承認、相違の受け入れ、証明への署名、パッチの適用）は、必ず人に残します。

---

## 1. 必要なもの

| もの | 必須か | 用途 |
|---|---|---|
| GitHub Copilot（VS Code の Copilot Chat、または Copilot CLI） | 必須 | プラグインを動かす |
| Python 3.14 以上 | 必須 | プラグインのランタイム（標準ライブラリのみ。追加インストールは不要） |
| Docker | 推奨 | 旧システムと新システムのビルド・テスト。なければローカルの JDK とビルドツールを使います |
| Node.js | 不要 | （ワークフローは Copilot CLI が実行します） |

**Python の見つけ方：** プラグインは `python` → `py -3` → `python3` → `python3.14`〜`python3.20` → uv で管理している Python（`uv python find`）の順に探します。どれもなければ、日本語で入れ方を案内して止まります。uv を使っている場合は `uv python install 3.14` だけで使えるようになります。

---

## 2. インストール

### Copilot CLI

```sh
copilot plugin marketplace add Haisei-Cho/code-modernization
copilot plugin install code-modernization@code-modernization
```

開発中のものをインストールせずに試すとき：`copilot --plugin-dir <このリポジトリ>/plugin`

### VS Code

`settings.json` に追加します（Experimental の設定です）：

```json
"chat.pluginLocations": { "<このリポジトリ>/plugin": true }
```

コマンドは CLI・VS Code とも、プラグイン名付きで入力します（例：`/code-modernization:modernize-status`）。プラグインが出す「次のコマンド」も、この書き方でそのまま貼り付けられます。

---

## 3. はじめかた

1. 作業用のフォルダを開きます（ここがワークスペースです）。
2. Copilot に次のように入力します：

   ```
   /code-modernization:modernize <システム名> --source <コードの場所>
   ```

3. 「このコードをどうしたいですか？」などの質問に答えると、目的が `analysis/<システム>/INTENT.md` に記録され、全体の道筋と最初のコマンドが表示されます。
4. あとは、各コマンドの最後に表示される「次のコマンド」に従って進めます。迷ったら `/code-modernization:modernize-status` でいつでも現在地と次のコマンドがわかります。

`--source` はコードを**コピーしません**。`legacy/<システム>` から本当の場所へリンク（Windows ではジャンクション）を張るだけなので、巨大なリポジトリでもそのままです。

---

## 4. コマンド一覧

| コマンド | 何をするか | 主な成果物 |
|---|---|---|
| `/code-modernization:modernize` | 入口。目的を聞き、道筋と最初のコマンドを示す | `INTENT.md`、`.modernize/config.json` |
| `/code-modernization:modernize-status` | 現在地と次のコマンド（いつでも） | `REPORT.html` を更新 |
| `/code-modernization:modernize-preflight` | 環境の確認。5 つの質問、ビルド環境の判定、旧システムのビルド証明 | `PREFLIGHT.md`、`BUILD_CHECK.json` |
| `/code-modernization:modernize-assess` | アセスメント（規模・複雑度・負債・セキュリティ・推奨パターン）。`--portfolio <dir>` で複数システムの比較 | `ASSESSMENT.md`、`metrics.json`、`portfolio.html` |
| `/code-modernization:modernize-map` | 構造のマップ（依存関係・データフロー・入口・業務フロー） | `topology.json`、`TOPOLOGY.html`、`*.mmd` |
| `/code-modernization:modernize-extract-rules` | 業務ルールの抽出（Given/When/Then と根拠のコード行。別の agent が再確認） | `BUSINESS_RULES.md`、`DATA_OBJECTS.md` |
| `/code-modernization:modernize-review` | 疑わしい業務ルールを人が判定 | `RULE_REVIEWS.json` / `.md` |
| `/code-modernization:modernize-brief` | 計画（brief）の作成と承認（`--approve`） | `MODERNIZATION_BRIEF.md`、`BRIEF_APPROVAL.json` |
| `/code-modernization:modernize-transform` | 別の技術への書き換え（モジュール単位、パイロットから） | `modernized/<システム>/<モジュール>/` |
| `/code-modernization:modernize-uplift` | 同じ技術の新バージョンへの移行（ベースラインとの比較で証明） | `DELTA_CATALOG.md`、`BASELINE.md`、`modernized/<システム>-uplifted/` |
| `/code-modernization:modernize-reimagine` | 新しいアーキテクチャで作り直し（仕様とアーキテクチャの 2 つの承認） | `AI_NATIVE_SPEC.md`、`REIMAGINED_ARCHITECTURE.md`、`modernized/<システム>-reimagined/` |
| `/code-modernization:modernize-verify` | 独立した証明（テストの再実行、Canary、新旧比較）。判定はスクリプトが計算 | `VERIFICATION.md` / `.json` |
| `/code-modernization:modernize-harden` | セキュリティの洗い出しと修正パッチ（適用は人が判断） | `SECURITY_FINDINGS.md`、`security_remediation.patch` |
| `/code-modernization:modernize-panel` | 進捗ダッシュボードを開く | — |

### 典型的な流れ（書き換えの場合）

```
modernize → preflight → assess → map → extract-rules → (review) → brief → brief --approve
  → transform（パイロット）→ verify → transform（次のモジュール）→ verify → … → harden
```

- 「まずは理解したい」を選ぶと、brief で止まり、コードは書き換えません。
- 「最初にセキュリティレビュー」を選ぶと、assess の直後に harden が入ります。

---

## 5. 人が判断するところ

| どこで | 何を | どうやって |
|---|---|---|
| preflight | 5 つの質問（範囲、ビルド、独自の仕組み、過去の試み、変更禁止） | 質問 UI |
| review | 疑わしい業務ルールが「正しい / 誤り・不要 / 要相談」か | 質問 UI か、ダッシュボードのカード |
| brief | 移行方針（例：JSP → Thymeleaf）と計画の承認 | 質問 UI、`--approve`、ダッシュボード |
| reimagine | P0 の機能、アーキテクチャの承認 | 質問 UI |
| verify | 相違の受け入れ（`approvedDifference`）、`VERIFICATION.md` への署名 | ファイルに記入 |
| harden | パッチを当てるかどうか | 自分で `patch` / `git apply` |

**承認は文面に対して記録されます。** 計画やアーキテクチャを承認後に書き換えると、承認は無効になり、ビルド系のコマンドは止まります（「承認し直してください」と表示されます）。計画の Entry / Exit 条件を書き換えると、ビルド系のコマンドはそれに従います。

**ゲート：** 次の場合、ビルド系のコマンドは理由を示して止まります。
- 計画が未承認、または承認後に変更された
- モジュールが承認された範囲（例：フェーズ 1 のみ）の外にある
- そのモジュールの P0 ルールに「要相談」が残っている

「誤り」と判定したルールは、テストの拠り所として使われません。

---

## 6. ダッシュボード

`/code-modernization:modernize-panel` で、ブラウザに日本語のダッシュボードが開きます（127.0.0.1 だけで動き、外からは見えません）。

- 次のコマンド（**コピー**ボタン付き。CLI / VS Code の書き方を切り替えられます）
- ステップの進み具合、モジュールごとの状態・テスト結果・**検証の判定**（PROVEN / PARTLY PROVEN / NOT PROVEN、「検証後に変更あり」）
- **コードのマップ**：Copilot やエージェントがファイルを読むと青、書くと黄色にタイルが光ります
- **いまの作業**：最近読み書きされたファイル（x-ray が添えられた読み取りには印）
- **業務ルールのレビュー**（キー 1〜7）と、**計画の承認**

設定の `panel` が `auto`（既定）なら、分析フォルダのあるワークスペースでセッションを始めたときに自動で起動し、セッションごとに 1 回だけブラウザが開きます。`command` なら `/code-modernization:modernize-panel` のときだけ、`off` なら起動しません。30 分見ていないと自動で止まります。

---

## 7. 設定（`.modernize/config.json`）

`/code-modernization:modernize` の初回実行で作られます。手で編集しても、`config set <項目> <値>` でも変えられます。

| 項目 | 既定値 | 意味 |
|---|---|---|
| `system` | （初回のシステム） | 対象のシステム |
| `track` | `auto` | `auto` / `transform` / `uplift` / `reimagine` |
| `panel` | `auto` | ダッシュボードの起動：`auto` / `command` / `off` |
| `xray` | `true` | レガシーファイルを読んだとき、分析済みの情報を添えるか |
| `legacyDir` | `legacy` | レガシーのシステムを置くフォルダ |
| `language` | `ja` | 人が読む出力の言語 |
| `build` | （自動） | preflight が判定したビルド環境（Docker / ローカル） |

---

## 8. 並行処理（dynamic workflows）

Copilot CLI で experimental 機能を有効にすると（`--experimental` または `/experimental on`）、業務ルールの抽出、セキュリティの調査、uplift の差分分析と移行、reimagine の雛形作成、ポートフォリオの調査を、ワークフローで並行して実行できます。

- 初回は、コマンドがインストール（リポジトリのルートの `.github/extensions/code-modernization/`。git の外ではワークスペース）を確認します。Copilot が拡張機能の起動を確認したら承認してください。
- `-p`（非対話）で使う場合は、環境変数 `GITHUB_COPILOT_PROMPT_MODE_EXTENSIONS=true` と、起動の承認（以前のセッションで「常に許可」したもの、または `--allow-all-tools`）が必要です。
- 使う agent の数は、実行前に示され、人が上限を承認します。上限に達すると止まり、残りは追加の実行で続けられます。
- 中断したら `/workflows` から再開できます（完了した agent はやり直しません）。
- VS Code や experimental なしの CLI では、同じ手順を subagent で実行します（結果の形は同じです）。

---

## 9. トラブルシューティング

| 症状 | 対処 |
|---|---|
| 「Python 3.14 以上が見つかりません」 | Python 3.14 以上を入れて PATH に追加するか、`uv python install 3.14` |
| ダッシュボードが自動で開かない | hook が動いていない可能性があります。`/code-modernization:modernize-panel` で開けます。VS Code では hooks が Preview です |
| x-ray が添えられない | 設定の `xray` が `true` か、hook が動いているかを確認してください。x-ray がなくても他の機能は動きます |
| 「ビルドできる環境がありません」 | Docker Desktop を起動するか、表示された JDK / ビルドツールを入れてから preflight をやり直します（自動ではインストールしません） |
| VS Code で表示されたコマンドが使えない | ダッシュボードで「Copilot CLI / VS Code」を切り替えるか、`/` を入力して一覧から選んでください |
| ワークフローが使えない | Copilot CLI で experimental を有効にし、`workflows status` を確認。使えない場合は subagent の手順で同じ結果になります |
| 判定が PARTLY / NOT PROVEN | `VERIFICATION.md` の理由を上から順に対応します。`/code-modernization:modernize-status` が次のコマンドを示します |

---

## 10. 共有とセキュリティ

- `analysis/` と `modernized/` は共有・コミットする前提です。認証情報の値はマスクされ、ゲートが混入を検査します。
- 認証情報の一覧（`SECRETS.local.md`）と認証情報を含むパッチ（`*.local.patch`）は、git で除外されていると確認できたときだけワークスペースに置き、そうでなければホームフォルダに置きます。
- `REPORT.html`、`TOPOLOGY.html`、`portfolio.html` は 1 ファイルで完結し、外部への通信をしません（CSP で禁止）。

---

## 11. 開発者向け

```sh
uv sync
uv run pytest          # Python のテスト（node があればワークフローのテストも実行）
```

- プラグイン本体：`plugin/`（skills、`com.github.copilot/agents`、`com.github.copilot/hooks`、`workflows`、`runtime/modernize`）
- ランタイム：`python -m modernize <サブコマンド>`（`--help` で一覧）
