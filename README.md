# code-modernization

GitHub Copilot（VS Code の Copilot Chat / Copilot CLI）向けの、レガシーコードのモダナイゼーションを案内するプラグインです。
アセスメント、構造のマップ化、業務ルールの抽出、計画、移行、そして「新しいコードが古いコードと同じように動く」ことの証明までを、コマンドに沿って進められます。

> 開発中です。仕様は [#1](https://github.com/Haisei-Cho/code-modernization/issues/1)、作業はその sub-issue で管理しています。

## 必要なもの

- GitHub Copilot（VS Code の Copilot Chat、または Copilot CLI）
- Python 3.14 以上。`python`、`py -3`、`python3`、`python3.14` などのコマンド、または uv で管理している Python（`uv python install 3.14`）を自動で探します

## インストール

### Copilot CLI

```sh
copilot plugin marketplace add Haisei-Cho/code-modernization
copilot plugin install code-modernization@code-modernization
```

開発中のプラグインをインストールせずに試すとき:

```sh
copilot --plugin-dir <このリポジトリ>/plugin
```

### VS Code

設定（`settings.json`）に、このリポジトリの `plugin` ディレクトリを追加します（Experimental）:

```json
"chat.pluginLocations": { "<このリポジトリ>/plugin": true }
```

## 使い方

作業用のフォルダを開き、Copilot に次のように入力します（VS Code では `/code-modernization:modernize`）。

```
/modernize <システム名> --source <コードの場所>
```

やりたいことを短い質問で確認したうえで、道筋と最初のコマンドが日本語で表示されます。あとは各コマンドの最後に表示される「次のコマンド」に従って進めます。迷ったら `/modernize-status`。

詳しくは [利用ガイド](docs/USER_GUIDE.md) を、検証の手順は [e2e/mailreader/CHECKLIST.md](e2e/mailreader/CHECKLIST.md) を参照してください。

## リポジトリの構成

| パス | 内容 |
|---|---|
| `plugin/` | インストールされるプラグイン本体（Agent Plugin 1.0） |
| `plugin/skills/` | コマンド（`/modernize-…`）ごとの skill |
| `plugin/bin/` | Python ランタイムの起動スクリプト（PowerShell / sh） |
| `plugin/runtime/modernize/` | Python ランタイム（標準ライブラリのみ）。`python -m modernize <サブコマンド>` |
| `plugin/com.github.copilot/` | custom agents と hooks |
| `plugin/workflows/` | Copilot CLI の dynamic workflows |
| `tests/` | pytest |
| `docs/` | 開発用のドキュメント |

## 開発

```sh
uv sync
uv run pytest
```

## ライセンス

社内利用限定です（`LICENSE`）。一部は Apache License 2.0 のソフトウェアに由来します。由来と変更点は `NOTICE`、ライセンス本文は `LICENSES/Apache-2.0.txt` にあります。プラグインとして単独で配布されるため、同じものを `plugin/` にも置いています。
