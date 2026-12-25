# `cm` の呼び出し方

`cm` はこのプラグインのランタイム（判定とチェックを行うスクリプト）である。**作業フォルダ（Home Repo）をカレントディレクトリにして**実行する。SKILL.md があるフォルダの 2 つ上が `plugin/` で、起動スクリプトは `plugin/bin/` にある。

- Windows: `powershell -NoProfile -ExecutionPolicy Bypass -File "<plugin>/bin/cm.ps1" <サブコマンド>`（JSON はパイプで渡さず、ファイルに書いて `--file` で渡す。パイプでは日本語が壊れる）
- macOS / Linux / Git Bash: `sh "<plugin>/bin/cm" <サブコマンド>`

終了コード:

- 0: 完了
- 1: コマンドは正常に動いたが、結果がまだ求める状態に達していない（意味はコマンドごとに下の表のとおり。エラーではないので、同じコマンドをそのまま再実行しない）
- 2: 入力が不正、または前提が満たされていない（理由が表示される。回避策を探さず、表示に従って直してから再実行する）
- 3: Python 3.14 以上が見つからない（表示された案内をそのまま伝えて止まる）
- 4 / 5: `cm wait` だけが使う（まだ実行中 / 中断）

`cm` のコマンドを実行すると、hook が出力のあとに「次: …」（実行中の処理があれば「実行中: … `cm wait <ID>` で待ってください」）を追加する。これが表示されていれば、次の操作を知るためだけに `cm status` を実行しない。表示されない環境（hook が動いていない）では `cm status --json` の `next` を使う。

時間のかかるコマンド（`baseline`・`verify`・`probe`）は `--background` を付けて開始し、続けて `cm wait <ID>` を 1 回だけ実行する。待っている間に出力を繰り返し読まない。実行中は、ほかの `baseline`・`verify`・`probe`・`migrate`・`harden` は受け付けられない（終了コード 2）。新コードも編集しない。

| サブコマンド | 役割 | 終了コード 1 の意味 |
|---|---|---|
| `doctor [--run] [--reseal]` | 事前チェック（起動・リセット・テストの登録、環境変数の値の有無、権限、`artifacts` の有無、パックが使うツールの有無）と、旧コードの内容の記録。新コードの場所がまだ空なのは問題にしない。`--run` を付けると起動とリセットを実際に試す。`--reseal` は「旧コードの変更は意図したもの」と人が判断したときだけ使う | `fail` の項目がある |
| `init --draft [--file 回答.json]` | 何も書き込まずに、作業フォルダから推定した答え（`form`）と、まだ分からない項目（`missing`）を出す。`--file` を付けると、その回答で有効になるパック（`detected`）と、まだ答えていないパックの質問（`questions`）も出す | — |
| `init --file 回答.json` | 初期設定の回答から、config・AGENTS.md・.gitignore・.env.example を作成し、続けて事前チェック（旧コードの記録はしない）の結果を `doctor` に出す。同じ `id` のコンポーネントは置き換えずに更新し、`commands` は名前ごとに更新する（`null` を指定した名前は削除する） | — |
| `packs list / active / check` | パックの一覧、有効なパックの表示、パックのチェック | — |
| `guide <段階>` | 有効なパックの、その段階のガイドを出力する（discover / baseline / migrate / verify / harden） | — |
| `detect` | パックの検出スクリプトで、入口と依存関係を抽出する。`stats` には、パックごとに何をどの方法で読んだかが出る | — |
| `evidence add --component C --file F` | agent の調査結果を実際のファイルと照合し、証拠として保存する（確認できない依存関係、呼び出し元のファイルに呼び出し先の名前が書かれていない依存関係は除外し、理由を `rejected` に出す） | — |
| `features derive / check / show / confirm / order` | 機能一覧の作成・チェック・表示・確定・実施順序。`derive` は、だれが開くかから入口を機能にまとめ（`parts` に種類と理由）、使われていない画面の候補（`unused`）を最後に分ける。`confirm` は `--auto`（根拠がそろった案）、`--ids`、`--all`（未使用の候補を除くすべて）のどれかを付ける。`show` は機能ごとのモジュール、agent の報告だけでつながるもの（`agentOnly`）、遷移先の入口と機能（`transitions`）を示す（`--id <ID>` で 1 件、既定は先頭 20 件、`--all` ですべて）。`order` は機能ごとの新規・再利用のモジュール数（既定は先頭 20 件） | — |
| `features brief [--id ID]` | ID なしで、説明（agent の `summary`）のない確認待ちの案の一覧。`--id` で、その案を説明するための材料（名前とその出典、確認してほしいこと、画面、操作と CRUD、テーブル、コメント、近いファイル）。`legacy-analyst` に渡す | — |
| `features areas [--file F]` | 業務（大分類）と中分類。`--file` なしで、手がかりから決め直す（人が決めたものと機能一覧の列から決めたものは変えない）。`--file` には `{"rename": {"<業務>": "<名前>"}, "move": [{"ids": [...], "area": "<業務>", "sub": "<中分類>"}]}` を書く（ADR 0022） | — |
| `features export [--file F]` / `features import [--file F]` | 機能一覧を xlsx に書き出す（既定 `analysis/inventory.xlsx`）/ 人が記入した回答（大分類・中分類、機能名、確定・除外と理由、入口の移し先）を取り込む。取り込みは `features group` と `features confirm` と同じ確認を通り、書き出した後に機能一覧（業務・中分類を含む）が変わっていれば拒否する。拒否したときは何も取り込まない。記入済みのブックがある所へ書き出すと、そのブックは `<名前>-answered-<日時>.xlsx`（出力の `kept`）に残る。`cm` が書き出したものでないファイルには上書きしない | — |
| `features groups [--by folder\|url] [--key K]` / `features group --file F` | 入口をコード上のフォルダ（または URL の先頭）ごとにまとめた一覧（agent の担当を分ける手がかり。`--key` でそのまとまりの入口）/ 入口を機能にまとめる・除外する（`analysis/features.json` を直接編集しない。evidence は `cm` が計算する。確定済みの機能は変えられない） | — |
| `gaps [--kind K] [--path P] [--feature ID] [--limit 50]` | 検出スクリプトと agent が決められなかった箇所。条件なしでは種類ごとの件数と例、条件付きではその gaps | — |
| `features roots [--folder F]` | どの入口からも届かないコードの起点（ほかから呼ばれていないところ）を、フォルダごとにその先の依存関係の多い順に示す（`--folder` でファイルごとの起点）。漏れた入口を探す手がかり。直接開けるのにどの入口からも届かないページ（views）は `viewFolders` に先に出る（依存関係が少なくても漏れた画面の可能性がある）。evidence の `entries` / `edges` / `interceptors` / `explained` で減る。機能一覧がなくても使える | — |
| `sources documents / crawl / all` | 資料からの候補の抽出と、稼働中の旧システムの GET による巡回（結果は `analysis/sources/` に保存され、`features derive` が照合に使う） | — |
| `baseline <ID> [--restart] [--background]` | 旧システムでシナリオを 2 回実行し、ベースラインを確定する | 旧システムの出力に揺れがある（正規化を追加して `--restart`） |
| `migrate <ID> --file 実装.json` | 新コードの変更ファイルを登録する | 直前の登録以降に変更されたのに `files` にないファイルがある（`unlisted`） |
| `probe <ID> --file probe.json [--background]` | ベースラインにない入力で、旧（正解）と新を直接比較する（10 ステップ以上で証明の条件を満たす） | 旧と新に差異がある |
| `proof <ID>` | 7 つのチェック項目から、証明（PROVEN / PARTLY PROVEN / NOT PROVEN）を計算する | PROVEN ではない（不足または失敗がある） |
| `assess` | 規模・入口・モジュール・多くの機能から使われている箇所の概要と、証拠のつながり（`map`）（`analysis/assessment.json`） | — |
| `serve [--port 8765] [--open]` | ライブ画面をバックグラウンドで起動する。2 秒ごとに更新。起動時に表示された URL と、画面左下の「サーバーを停止」で終了できることを伝える | — |
| `serve --stop [--port 番号]` | 同じ作業フォルダのライブ画面だけを停止する。ポートを省略すると最後に起動したポートを使う | — |
| `verify <ID> [--background] [--no-canary]` | 新システムでシナリオを実行してベースラインと比較し、判定を計算する。差異がなければ（またはすべて受け入れ済みの差異と同じなら）、続けて新側のテストと canary（機能の実装を 1 行ずつ一時的に変えてテストが失敗するかを確かめ、元に戻す）を行う。差異があるうちはテストと canary を実行しない。canary は新側のコンポーネントの `canary: "off"` か `--no-canary` で止められる | 判断していない差異がある（`DIFFERENCES`） |
| `wait <ID> [--run R] [--timeout 540]` | `--background` で開始した実行を待つ。進捗を stderr に出し、終わったらそのコマンドの出力と終了コードをそのまま返す | 待っていたコマンドの終了コード 1 と同じ。ほかに 4: まだ実行中（もう一度 `cm wait`）、5: 中断（やり直す） |
| `accept <ID> --file 判断.json` | 差異を理由付きで受け入れる（人の判断） | — |
| `harden <ID> --file 指摘.json` | セキュリティ強化の指摘を、登録済みの実装ファイルの行と結び付けて記録する | 未解決（`open`）の指摘がある |
| `hook subagent-stop` | ホストの hook から呼ばれ、agent の調査報告をチェックして証拠として保存する（手動で呼ぶ必要はない） | — |
| `status [--json] [--full]` / `report` | 現在の状況と次の操作（`--json` は次の操作・件数・その機能の `current`・実行中のものだけ。機能ごとの一覧は `--full`）/ REPORT.html の更新 | — |
| `report --features` | 業務機能構成表・CRUD図・業務関連図・共通部品一覧と、機能ごとのページ（画面遷移図、プログラム構成図、CRUD、テストケース）を `report/` に HTML で書き出す。保存済みのファイルだけから作る（数百機能で 1 分ほど）。開くのは `report/index.html` | — |
| `e2e [--ids <ID> ...]` | 有効なベースラインを、プラグインなしで動く新システムの E2E テストとして `e2e/` に書き出す。実行は `python e2e/test_baseline.py`（使い方は `e2e/README.md`） | 2: 使えるベースラインがない |

出力は 8 KB までに抑えられる。長い場合は省略され、`truncated.full` に全体の保存先（`.modernize/state/out/`）が示される。必要な部分だけをそのファイルから読む。

作業中に作る一時的な JSON はスクラッチ用のフォルダに置き、作業フォルダには置かない（`migration/<ID>/scenarios.json` と `analysis/features.json` は除く）。

認証情報の値は、作業フォルダの `.env`（`名前=値`）か環境変数に置く。`cm` は起動のたびに `.env` を読み込む（同じ名前の環境変数がすでにあれば、そちらを使う）。登録したコマンドに渡すのは、システムの基本的な環境変数と、`.env` にある名前と、設定で使っている名前だけである。
