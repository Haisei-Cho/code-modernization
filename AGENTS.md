# AGENTS.md

GitHub Copilot CLI 用のプラグイン。レガシーシステムを機能単位で移し、動いている旧システムと比べて検収する。設計は `docs/ARCHITECTURE.md`、パックの契約は `docs/PACKS.md`、用語は `GLOSSARY.md`、決定は `docs/adr/`。

## 守ること

- コアの skill とランタイムに、特定の技術名（Struts など）を書かない。技術の知識は `plugin/skills/pack-*/` に置く。
- 判定（被覆、証拠の位置、比較の合否）はスクリプトが計算する。モデルの報告をそのまま事実にしない。
- 人への確認は 3 つの関門（取り込み、機能一覧、差異）だけ。新しく確認を足すときは、なぜ省けないかを ADR に書く。
- ランタイムは Python 3.14 以上の標準ライブラリのみ。ユーザーに表示する文は日本語。
- 旧コードは変更しない。

## 開発

```sh
uv sync
uv run pytest
```

skill を作る・直すときは skill-creator の流れ（説明文は具体的に、本文は短く、詳細は `references/`）に従う。
