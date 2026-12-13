# code-modernization

GitHub Copilot CLI で、レガシーシステムを**機能単位**で新しい技術へ移し、機能ごとに**動いている旧システム**と比べて検収するプラグインです。

- 旧システムを実際に動かして観測した結果を正解にします（コードや設計書の読みは正解にしません）
- 技術ごとの知識は**パック**（`pack-<id>` という skill）として差し込みます。最初のパックは Struts 1
- 人の確認は 3 か所だけ（取り込み・機能一覧・差異）
- 判定はスクリプトが計算します

設計: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · パック: [docs/PACKS.md](docs/PACKS.md) · 用語: [GLOSSARY.md](GLOSSARY.md)

## 流れ

```
/code-modernization:modernize            取り込み（旧コード・設計書・旧 URL・新コード・制約）→ AGENTS.md
/code-modernization:modernize-discover   機能一覧（資料・コード・実動作の突き合わせ）
  機能ごとに:
  /code-modernization:modernize-baseline   旧システムで基準を固定
  /code-modernization:modernize-migrate    実装
  /code-modernization:modernize-verify     新旧の比較と証明（PROVEN / PARTLY / NOT PROVEN）
  /code-modernization:modernize-harden     新コードの強化（再登録・再比較で挙動不変を確認）
/code-modernization:modernize-status     現在地と次の操作（`cm serve --open` でライブ画面）
/code-modernization:create-pack             新しい技術のパックを作る
```

## 開発

```sh
uv sync
uv run pytest
copilot --plugin-dir <このリポジトリ>/plugin
```
