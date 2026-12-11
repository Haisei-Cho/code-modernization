# code-modernization

GitHub Copilot（VS Code の Copilot Chat / Copilot CLI）で、レガシーコードのモダナイゼーションを最初から最後まで案内するプラグインです。

旧システムを理解し、計画を立てて人が承認し、モジュールごとに新しい技術へ移し、**新システムが旧システムと同じように動くことを証明**し、最後にセキュリティを固めます。

- レガシーのソースは一切変更しません。成果物は `analysis/<システム>/` と `modernized/` にだけ書きます
- 判定（業務ルールの引用、証明の結果、計画の承認）は、モデルではなくスクリプトがディスク上の証拠から計算します
- 人が判断するところ（質問への回答、ルールの判定、計画の承認、相違の受け入れ、パッチの適用）は人に残します
- 出力とダッシュボードは日本語です

## 流れ

```
/modernize（目的を確認）
  ① 理解    preflight → assess → map → extract-rules → review
  ② 計画    brief → brief --approve（人が承認）
  ③ 実施    transform（別の技術へ） / uplift（同じ技術の新バージョンへ） / reimagine（新しい設計で作り直し）
            モジュールごとに：移行 → verify（証明）→ 次のモジュール
  ④ 強化    harden（セキュリティの指摘と修正パッチ）
```

各コマンドの最後に「次のコマンド」が表示されます。迷ったら `/code-modernization:modernize-status`。

## 新旧の比べ方

旧システムを Docker でそのまま動かし（旧のコードから WAR を作って Tomcat で起動）、新システムも起動して、**同じリクエストを両方に送り、返ってきたページとステータスを比べます**。

- ページは HTML として比べます（要素・リンク・テキストは一致が必要。空白や改行の違いは数えません）
- セッション ID など毎回変わるものだけを、理由付きで隠します
- 違いはすべて「発見」です。直すか、人が理由を書いて受け入れるかのどちらかです
- 開発で使っていない新しい入力を 10 件以上使います

あわせて、新システムのテストがすべて通ること、わざと壊したコード（Canary）でテストが落ちること、重要な業務ルールがテストで固定されていることを確認し、スクリプトが **PROVEN / PARTLY PROVEN / NOT PROVEN** を判定します。最後に人が署名します。

## 必要なもの

| もの | |
|---|---|
| GitHub Copilot（VS Code の Copilot Chat、または Copilot CLI） | 必須 |
| Python 3.14 以上 | 必須（標準ライブラリのみ）。`python`、`py -3`、`python3`、uv の Python を自動で探します |
| Docker | 推奨。旧・新システムのビルド、テスト、起動に使います。なければローカルの JDK とビルドツールを使います（自動ではインストールしません） |

Windows / macOS / Linux で動きます。

## インストール

### Copilot CLI

```sh
copilot plugin marketplace add Haisei-Cho/code-modernization
copilot plugin install code-modernization@code-modernization
```

### VS Code

`settings.json` に、このリポジトリの `plugin` フォルダを追加します（Experimental）:

```json
"chat.pluginLocations": { "<このリポジトリ>/plugin": true }
```

## 使い方

作業用のフォルダを開き、Copilot に入力します（CLI・VS Code 共通）:

```
/code-modernization:modernize <システム名> --source <コードの場所>
```

`--source` はコードをコピーせず、`legacy/<システム名>` からリンクを張るだけです。

| コマンド | 内容 |
|---|---|
| `/code-modernization:modernize` | 入口。目的を聞き、道筋と最初のコマンドを示す |
| `/code-modernization:modernize-status` | 現在地と次のコマンド |
| `/code-modernization:modernize-preflight` | 環境の確認と旧システムのビルド |
| `/code-modernization:modernize-assess` | アセスメント（`--portfolio <dir>` で複数システムの比較） |
| `/code-modernization:modernize-map` | 構造のマップ（`TOPOLOGY.html`） |
| `/code-modernization:modernize-extract-rules` | 業務ルールの抽出 |
| `/code-modernization:modernize-review` | 疑わしいルールを人が判定 |
| `/code-modernization:modernize-brief` | 計画の作成と承認 |
| `/code-modernization:modernize-transform` / `-uplift` / `-reimagine` | 移行 |
| `/code-modernization:modernize-verify` | 新旧の比較と判定 |
| `/code-modernization:modernize-harden` | セキュリティの指摘と修正パッチ |
| `/code-modernization:modernize-panel` | 進捗ダッシュボード（ブラウザ。127.0.0.1 のみ） |

詳しくは [利用ガイド](docs/USER_GUIDE.md) を参照してください。

## 開発

```sh
uv sync
uv run pytest
```

開発中のプラグインをインストールせずに試すとき: `copilot --plugin-dir <このリポジトリ>/plugin --add-dir <このリポジトリ>/plugin`

| パス | 内容 |
|---|---|
| `plugin/` | プラグイン本体（Agent Plugin 1.0） |
| `plugin/skills/` | コマンドごとの skill |
| `plugin/com.github.copilot/` | custom agents と hooks |
| `plugin/workflows/` | Copilot CLI の dynamic workflows |
| `plugin/bin/` | ランタイムの起動スクリプト（PowerShell / sh） |
| `plugin/runtime/modernize/` | Python ランタイム（`python -m modernize <サブコマンド>`） |
| `.github/plugin/marketplace.json` | Copilot CLI のマーケットプレイス定義 |
| `tests/` | pytest |
| `docs/` | 利用ガイドと開発用のドキュメント |
