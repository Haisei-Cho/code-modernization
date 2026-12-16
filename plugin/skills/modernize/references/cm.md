# `cm` の呼び出し方

`cm` はこのプラグインのランタイム（判定とチェックを行うスクリプト）である。**作業フォルダ（Home Repo）をカレントディレクトリにして**実行する。SKILL.md があるフォルダの 2 つ上が `plugin/` で、起動スクリプトは `plugin/bin/` にある。

- Windows: `pwsh -NoProfile -File "<plugin>/bin/cm.ps1" <サブコマンド>`（`pwsh` がなければ `powershell`）
- macOS / Linux / Git Bash: `sh "<plugin>/bin/cm" <サブコマンド>`

終了コード:

- 0: 完了
- 1: コマンドは正常に動いたが、結果がまだ求める状態に達していない（意味はコマンドごとに下の表のとおり。エラーではないので、同じコマンドをそのまま再実行しない）
- 2: 入力が不正、または前提が満たされていない（理由が表示される。回避策を探さず、表示に従って直してから再実行する）
- 3: Python 3.14 以上が見つからない（表示された案内をそのまま伝えて止まる）

| サブコマンド | 役割 | 終了コード 1 の意味 |
|---|---|---|
| `doctor [--run] [--reseal]` | 事前チェック（起動・リセット・テスト・canary・権限、`artifacts` の有無、パックが使うツールの有無）と、旧コードの内容の記録。`--run` を付けると起動とリセットを実際に試す。`--reseal` は「旧コードの変更は意図したもの」と人が判断したときだけ使う | `fail` の項目がある |
| `init --file 回答.json` | 初期設定の回答から、config・AGENTS.md・.gitignore を作成する | — |
| `packs list / active / check` | パックの一覧、有効なパックの表示、パックのチェック | — |
| `guide <段階>` | 有効なパックの、その段階のガイドを出力する（discover / baseline / migrate / verify / harden） | — |
| `detect` | パックの検出スクリプトで、入口と依存関係を抽出する。`stats` には、パックごとに何をどの方法で読んだかが出る | — |
| `evidence add --component C --file F` | agent の調査結果を実際のファイルと照合し、証拠として保存する（確認できない依存関係、呼び出し元のファイルに呼び出し先の名前が書かれていない依存関係は除外し、理由を `rejected` に出す） | — |
| `features derive / check / show / confirm / order` | 機能一覧の作成・チェック・表示・確定・実施順序。`show` は機能ごとのモジュールと、agent の報告だけでつながるもの（`agentOnly`）を示す | — |
| `sources documents / crawl / all` | 資料からの候補の抽出と、稼働中の旧システムの GET による巡回（結果は `analysis/sources/` に保存され、`features derive` が照合に使う） | — |
| `baseline <ID> [--restart]` | 旧システムでシナリオを 2 回実行し、ベースラインを確定する | 旧システムの出力に揺れがある（正規化を追加して `--restart`） |
| `migrate <ID> --file 実装.json` | 新コードの変更ファイルを登録する | 直前の登録以降に変更されたのに `files` にないファイルがある（`unlisted`） |
| `probe <ID> --file probe.json` | ベースラインにない入力で、旧（正解）と新を直接比較する（10 ステップ以上で証明の条件を満たす） | 旧と新に差異がある |
| `proof <ID>` | 7 つのチェック項目から、証明（PROVEN / PARTLY PROVEN / NOT PROVEN）を計算する | PROVEN ではない（不足または失敗がある） |
| `assess` | 規模・入口・モジュール・多くの機能から使われている箇所の概要と、証拠のつながり（`map`）（`analysis/assessment.json`） | — |
| `serve [--port 8765] [--open]` | ライブ画面をバックグラウンドで起動する。2 秒ごとに更新。起動時に表示された URL と、画面左下の「サーバーを停止」で終了できることを伝える | — |
| `serve --stop [--port 番号]` | 同じ作業フォルダのライブ画面だけを停止する。ポートを省略すると最後に起動したポートを使う | — |
| `verify <ID>` | 新システムでシナリオを実行してベースラインと比較し、判定を計算する | 差異がある（`DIFFERENCES`） |
| `accept <ID> --file 判断.json` | 差異を理由付きで受け入れる（人の判断） | — |
| `harden <ID> --file 指摘.json` | セキュリティ強化の指摘を、登録済みの実装ファイルの行と結び付けて記録する | 未解決（`open`）の指摘がある |
| `hook subagent-stop` | ホストの hook から呼ばれ、agent の調査報告をチェックして証拠として保存する（手動で呼ぶ必要はない） | — |
| `status [--json]` / `report` | 現在の状況と次の操作の表示 / REPORT.html の更新 | — |

作業中に作る一時的な JSON はスクラッチ用のフォルダに置き、作業フォルダには置かない（`migration/<ID>/scenarios.json` と `analysis/features.json` は除く）。
