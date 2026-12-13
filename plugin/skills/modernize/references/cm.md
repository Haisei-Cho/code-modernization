# `cm` の呼び出し方

`cm` はこのプラグインのランタイム（判定と検査を行うスクリプト）。**作業フォルダ（Home Repo）をカレントディレクトリにして**実行する。SKILL.md のあるフォルダの 2 つ上が `plugin/` で、起動スクリプトは `plugin/bin/` にある。

- Windows: `pwsh -NoProfile -File "<plugin>/bin/cm.ps1" <サブコマンド>`（`pwsh` が無ければ `powershell`）
- macOS / Linux / Git Bash: `sh "<plugin>/bin/cm" <サブコマンド>`

終了コード: 0 完了 / 1 まだ先に進めない（理由を表示）/ 2 入力が不正（理由を表示。回避せず、直して再実行）/ 3 Python 3.14 以上がない（表示された案内を伝えて止まる）。

| サブコマンド | 役割 |
|---|---|
| `doctor [--run] [--reseal]` | 事前の点検（起動・リセット・試験・canary・権限）と、旧コードの内容の記録。`--run` は起動と reset を実際に試す。`--reseal` は「旧コードの変更は意図したもの」と人が決めたときだけ |
| `init --file 回答.json` | 取り込みの回答から config・AGENTS.md・.gitignore を作る |
| `packs list / active / check` | パックの一覧、有効なパック、パックの検査 |
| `guide <段階>` | 有効なパックの、その段階の指針を出す（discover / baseline / migrate / verify / harden） |
| `detect` | パックの検出スクリプトで入口と依存を取る |
| `evidence add --component C --file F` | agent の調査結果を、実ファイルと突き合わせて証拠にする |
| `features derive / check / show / confirm / order` | 機能一覧 |
| `sources documents / crawl / all` | 資料の候補の抽出、動いている旧システムの GET 巡回（`analysis/sources/` に保存。`features derive` が突き合わせる） |
| `baseline <ID> [--restart]` | 旧システムでシナリオを 2 回実行し、基準を固定 |
| `migrate <ID> --file 実装.json` | 新コードの変更ファイルを登録 |
| `probe <ID> --file probe.json` | 基準に無い入力で、旧（正解）と新を直接比べる（10 操作以上で証明の条件を満たす） |
| `proof <ID>` | 証明（PROVEN / PARTLY PROVEN / NOT PROVEN）を、7 つの確認から計算する |
| `assess` | 規模・入口・モジュール・多くから使われる箇所の概況（`analysis/assessment.json`） |
| `serve [--port 8765] [--open]` | ライブ画面（2 秒ごとに更新）。「取り込み・設定」タブで、会話の代わりにフォームから取り込める。機能ごとのコマンドのコピーボタンもある。バックグラウンドで実行する |
| `verify <ID>` | 新システムで実行し、基準と比較、判定を計算 |
| `accept <ID> --file 判断.json` | 差異を、理由付きで受け入れる（人の判断） |
| `harden <ID> --file 指摘.json` | 強化の指摘を、登録済みの実装ファイルと行に結び付けて記録（0: すべて解消、1: 未解決あり） |
| `hook subagent-stop` | 宿主の hook が呼ぶ。agent の調査報告を検査して証拠に保存する（手で呼ぶ必要はない） |
| `status [--json]` / `report` | 現在地と次の操作 / REPORT.html |

一時的な JSON はスクラッチ用のフォルダに置き、Home Repo には置かない（`migration/<ID>/scenarios.json` と `analysis/features.json` を除く）。
