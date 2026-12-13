# skill の起動テスト

`triggers.json` は、skill ごとの「起動すべき依頼」（`should_trigger: true`）と「起動すべきでない依頼」（`false`）の一覧である。説明文（`description`）を変えたら、この一覧で起動の当たり外れを確かめる。

- 否定例には、隣の skill が担当すべき依頼（例: 「再開」は `modernize` ではなく `modernize-status`）と、移行と無関係な一般的な依頼の両方を入れる。
- 実際の起動の確認は、skill-creator の説明文の評価の流れ、または Copilot CLI で各依頼を投げて、読み込まれた skill を見て行う。
- 形式の検査（各 skill に肯定例・否定例が 3 件以上あるか、すべての skill がそろっているか）は `uv run pytest tests/test_trigger_evals.py` で行う。
