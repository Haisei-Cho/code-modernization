# `cm` の呼び出し方

`cm` はこのプラグインのランタイム（判定と検査を行うスクリプト）。**作業フォルダ（Home Repo）をカレントディレクトリにして**実行する。SKILL.md のあるフォルダの 2 つ上が `plugin/` で、起動スクリプトは `plugin/bin/` にある。

- Windows: `pwsh -NoProfile -File "<plugin>/bin/cm.ps1" <サブコマンド>`（`pwsh` が無ければ `powershell`）
- macOS / Linux / Git Bash: `sh "<plugin>/bin/cm" <サブコマンド>`

終了コード: 0 完了 / 1 まだ先に進めない（理由を表示）/ 2 入力が不正（理由を表示。回避せず、直して再実行）/ 3 Python 3.14 以上がない（表示された案内を伝えて止まる）。

| サブコマンド | 役割 |
|---|---|
| `init --file 回答.json` | 取り込みの回答から config・AGENTS.md・.gitignore を作る |
| `packs list / active / check` | パックの一覧、有効なパック、パックの検査 |
| `guide <段階>` | 有効なパックの、その段階の指針を出す（discover / baseline / migrate / verify / harden） |
| `detect` | パックの検出スクリプトで入口と依存を取る |
| `evidence add --component C --file F` | agent の調査結果を、実ファイルと突き合わせて証拠にする |
| `features derive / check / show / confirm / order` | 機能一覧 |
| `baseline <ID> [--restart]` | 旧システムでシナリオを 2 回実行し、基準を固定 |
| `migrate <ID> --file 実装.json` | 新コードの変更ファイルを登録 |
| `verify <ID>` | 新システムで実行し、基準と比較、判定を計算 |
| `accept <ID> --file 判断.json` | 差異を、理由付きで受け入れる（人の判断） |
| `status [--json]` / `report` | 現在地と次の操作 / REPORT.html |

一時的な JSON はスクラッチ用のフォルダに置き、Home Repo には置かない（`migration/<ID>/scenarios.json` と `analysis/features.json` を除く）。
