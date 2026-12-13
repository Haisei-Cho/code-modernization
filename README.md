# code-modernization

GitHub Copilot CLI を使って、レガシーシステムを**機能単位**で新しい技術へ移行し、機能ごとに**稼働中の旧システム**と比較して検収するためのプラグインです。

- 旧システムを実際に動かして観測した結果を正解とします（コードや設計書を読んだ結果は正解として扱いません）
- 技術ごとの知識は**パック**（`pack-<id>` という名前の skill）として追加します。最初のパックは Struts 1 です
- 人が確認するのは 3 か所だけです（初期設定・機能一覧・差異）
- 判定はスクリプトが計算します

設計: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · パック: [docs/PACKS.md](docs/PACKS.md) · 用語: [GLOSSARY.md](GLOSSARY.md)

## 作業の流れ

```
/code-modernization:modernize            初期設定（旧コード・設計書・旧 URL・新コード・制約）→ AGENTS.md
/code-modernization:modernize-discover   機能一覧（資料・コード・実際の動作の照合）
  機能ごとに:
  /code-modernization:modernize-baseline   旧システムでベースラインを確定
  /code-modernization:modernize-migrate    実装
  /code-modernization:modernize-verify     新旧の比較と証明（PROVEN / PARTLY PROVEN / NOT PROVEN）
  /code-modernization:modernize-harden     新コードのセキュリティ強化（再登録・再比較で挙動が変わらないことを確認）
/code-modernization:modernize-status     現在の状況と次の操作（`cm serve --open` でライブ画面を表示）
/code-modernization:create-pack          新しい技術のパックを作成
```

## 開発

```sh
uv sync
uv run pytest
copilot --plugin-dir <このリポジトリ>/plugin
```
