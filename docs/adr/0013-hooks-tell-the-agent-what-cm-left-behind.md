# 0013 hook は、`cm` が残したものを agent に伝えるだけにする

agent は、次に何をするかを知るために `cm status --json` を実行し、長いコマンドの終わりを知るためにシェルの出力を何度も読んでいた。どちらも文脈を使い、待ち時間を増やす。Copilot CLI の hook（`postToolUse` の `additionalContext`、`notification`）を使えば、`cm` が知っていることを、agent が尋ねる前に渡せる。

## 決めたこと

- **`postToolUse`**（シェルのツール）: コマンドが `cm` の呼び出しなら、「次: <コマンド>（<理由>）」を追加する。実行中の処理があれば、代わりに「実行中: … `cm wait <ID>` で待ってください」とする。`cm status`・`cm wait`・`--background` での開始など、出力そのものが次を示すコマンドには追加しない。
- **`notification`**（`shell_completed` / `shell_detached_completed`）: `--background` で始めた実行のうち、終わっていて `cm wait` がまだ結果を出していないものを 1 回だけ伝える。前面で実行したコマンドの結果は、agent のシェルにすでに出ている。
- **hook は計算しない。** 状態を変えたコマンドの終わりに、`cm` が次の操作を `.modernize/state/next.json` に書く（多くのコマンドは `REPORT.html` のためにすでにモデルを計算している）。hook はそのファイルと実行の記録を読むだけで、`run.py` はコマンドラインを読み込まずに `cm.hooks` に入る（Python の起動を含めて約 0.1 秒。コマンドラインの読み込みだけで約 0.13 秒かかる）。
- **hook は失敗しない。** どんな入力でも終了コード 0 で、言うことがなければ何も出力しない。

## Windows で見つかったこと

- PowerShell 7（`pwsh`）がない環境では、hook の `pwsh` の呼び出しが失敗し、`subagentStop` の hook が何もしていなかった。hook も agent も、Windows に必ずある Windows PowerShell（`powershell`）だけで `cm.ps1` を呼ぶ（既定の実行ポリシーではスクリプトファイルを実行できないため、そのプロセスだけ `-ExecutionPolicy Bypass` にする）。`pwsh` があれば使う形にはしない。`cm` の説明で `pwsh` を先に書いていたときは、agent が `pwsh` を試して失敗し、呼び直していた。
- Windows PowerShell 5.1 は、`-File` に続く引数のうち、二重引用符と空の値を失い、単独の `-` を受け付けない。agent が書く文章は引数にせず、JSON ファイルにして `--file` で渡す（標準入力から読むときは `--file=-` と書く）。
- Windows PowerShell 5.1 は BOM のないスクリプトをシステムのコードページで読む。`cm.ps1` の日本語のメッセージで構文が壊れ、`cm` 自体が起動しなかった。`cm.ps1` は BOM 付きの UTF-8 にする。
- `$input | ...` でイベントの JSON を渡すと、PowerShell がコンソールのコードページで読み、出力時に ASCII などへ変換するため、日本語（agent の報告やフォルダ名）が壊れる。パイプを使わず、標準入力をそのまま子プロセスに引き継ぐ。

## 選ばなかった案

- **hook で `cm status` を計算する**: 2,000 機能で 1 秒近くかかり、`cm` のコマンドのたびに agent を待たせる。
- **`preToolUse` で `cm` の呼び出しを止める・書き換える**: 判断は `cm` が終了コードで示す。hook が agent の操作を拒否すると、理由の分からない失敗になる。
- **`"type": "http"` の hook でライブ画面に送る**: ライブ画面が起動していないときに失敗し、待ち時間が読めない。
