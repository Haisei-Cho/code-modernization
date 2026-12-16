# シナリオの形式（`scenarios.json` / `probe.json`）

`cm baseline`（`migration/<機能ID>/scenarios.json`）と `cm probe`（スクラッチ用フォルダの `probe.json`）は、同じ形式のファイルを読む。`cm` が形式を検査し、不正なものは理由を表示して受け付けない。

## シナリオ

```json
{"scenarios": [{"id": "...", "entries": ["S-..."], "writes": false, "kind": "http", "steps": [...], "normalize": [], "rules": []}]}
```

| 項目 | 必須 | 意味 |
|---|---|---|
| `id` | ○ | シナリオ ID。ファイル内で重複させない（probe ではベースラインの ID とも重複させない） |
| `entries` | ○ | このシナリオが通る入口（機能の入口の部分集合）。ベースラインでは、機能のすべての入口がいずれかのシナリオに含まれている必要がある |
| `writes` | ○ | データを更新するかどうか（`true` / `false`）。`true` の場合、旧・新どちらのコンポーネントにも `testOnly: true` と `commands.reset` が必要 |
| `kind` | | `http`（既定）/ `browser` / `batch` |
| `steps` | ○ | 操作の配列（下記）。同じシナリオ内では Cookie が引き継がれる |
| `normalize` | | このシナリオだけに適用する正規化ルール（下記） |
| `rules` | | このシナリオで確認する業務ルールの ID。証拠にない ID は受け付けない。どのシナリオにも挙がっていない業務ルールは、証明で「不足」になる |
| `encoding` | | 全ステップに共通の文字コード（下記。ステップ側で上書きできる） |
| `headers` | | 全ステップに付けるリクエストヘッダー（下記。`browser` ではシナリオ単位でだけ指定できる） |
| `legacy` / `target` | | 使うコンポーネントの ID。同じ側にコンポーネントが複数ある場合だけ指定する |

## ステップ（`http`）

| 項目 | 意味 |
|---|---|
| `id` | ステップ ID（シナリオ内で重複させない） |
| `method` | `GET`（既定）/ `HEAD` / `POST` / `PUT` / `PATCH` / `DELETE`。GET・HEAD 以外は `writes: true` のシナリオにだけ置ける |
| `path` | `/` で始まるパス（クエリを含めてよい） |
| `targetPath` | 新システムでパスが異なる場合だけ指定する |
| `form` / `json` | 送信する内容。値は文字列。認証情報は `{"env": "環境変数名"}` で指定する |
| `expect` | 旧システムが返すはずのステータス。分かるものだけ書く。違っていれば `cm` が止まる |
| `follow` | `true` にすると、リダイレクトをたどる（既定ではたどらず、各ホップを記録する） |
| `encoding` | 画面の文字コード（例: `Shift_JIS`、`Windows-31J`。既定は UTF-8）。`form` の値と、`path` のクエリに含まれる日本語を、この文字コードで送る（ブラウザと同じ）。応答の `Content-Type` に charset がない、または Python が知らない charset の場合は、応答の読み取りにも使う。`json` の本文は常に UTF-8 |
| `headers` | このステップだけに付けるリクエストヘッダー（シナリオの `headers` と同じ名前なら上書きする） |
| `as` | 本文の扱いを `json` / `html` / `text` に固定する（既定は `Content-Type` から判断） |

### 文字コードとヘッダーの注意

- 文字コードで表せない文字（例: Shift_JIS の画面に `①` や絵文字）を `form` に入れると、`cm` は送信せずに止まる。旧システムの画面でも入力できない文字なので、シナリオから外す。`①` のような機種依存文字を試すなら、`Windows-31J` を指定する。
- `headers` の値は文字列か `{"env": "環境変数名"}`。`Authorization` や `Cookie` のような認証情報のヘッダーは、必ず環境変数名で指定する（値を直接書くと受け付けない）。`Host` と `Content-Length` は指定できない。
- 表示言語を固定する場合は、シナリオの `headers` に `{"Accept-Language": "ja"}` のように書く。旧と新に同じヘッダーが送られ、リダイレクトをたどった先にも付く。

## ステップ（`browser`）

`http` の `id`・`path`・`targetPath` に加えて、次を書く。操作（`actions`）を含む場合は `writes: true` にする。利用者の Python 環境に Playwright が必要。シナリオの `headers` は、ブラウザが送るすべてのリクエストに付く。文字コードはブラウザが画面に合わせて扱うので、`encoding` は不要。

| 項目 | 意味 |
|---|---|
| `actions` | `{"fill": セレクタ, "value": 値}` / `{"click": セレクタ}` / `{"select": セレクタ, "value": 値}` / `{"check": セレクタ}` / `{"wait": セレクタ}` の配列 |
| `capture` | 表示内容を記録する要素のセレクタの配列 |
| `wait` | 操作後に待つ時間（ミリ秒。既定 200） |

最終 URL、ステータス、タイトル、`capture` の表示内容、ダイアログ、ダウンロード、コンソールエラーが記録される。

## ステップ（`batch`）

登録済みの `commands.batch` に `args` を足して実行する。`batch` のシナリオは常に `writes: true` にする。

| 項目 | 意味 |
|---|---|
| `args` | コマンドに追加する引数（`{"env": ...}` も使える） |
| `outputs` | 内容を記録するファイル（コンポーネントからの相対パス） |
| `expect` | 旧システムの終了コード |
| `timeout` | 秒（既定 600） |

終了コード、標準出力、`outputs` のファイルの内容を比較する。

## データの変化の記録（`commands.observe`）

コンポーネントに `commands.observe`（データの状態を JSON で標準出力に出すコマンド）が登録されていれば、`writes: true` のシナリオの実行前と実行後にそれを実行し、データの変化も比較する。画面の表示だけでは分からない更新の違い（登録件数、更新された列など）を捉えるため、旧側と新側の両方に登録する。登録していないと、証明の「ベースラインと同じ振る舞い」が不足になる（片側だけに登録すると、`data` の差異として表示される）。

## 正規化ルール

```json
{"name": "受付番号", "pattern": "UK-\\d{8}", "replace": "UK-<NO>", "applies": ["body"], "side": "legacy"}
```

- `applies`: `url` / `location` / `body` / `header:<名前>` のいずれか（複数可）。
- `side`（任意）: `legacy` / `target` のどちらかにだけ適用する。
- `name` には、何の揺れを消すのかが分かる名前を付ける。`pattern` は揺れる文字列にだけ一致するように絞る。広すぎると本当の差異まで消える。
- 有効なパックの `normalize` は自動で適用される。シナリオに書くのは、それ以外の揺れだけ。

## 例

```json
{"scenarios": [
  {"id": "cancel-normal", "entries": ["S-1a2b3c4d5e"], "writes": true, "rules": ["R-1"],
   "normalize": [{"name": "取消日時", "pattern": "\\d{4}/\\d{2}/\\d{2} \\d{2}:\\d{2}", "replace": "<DATETIME>", "applies": ["body"]}],
   "steps": [
     {"id": "login",  "method": "POST", "path": "/login", "form": {"user": {"env": "TEST_USER"}, "pass": {"env": "TEST_PASS"}}, "expect": 302},
     {"id": "open",   "method": "GET",  "path": "/orders/100/cancel", "expect": 200},
     {"id": "submit", "method": "POST", "path": "/orders/100/cancel", "form": {"reason": "顧客都合"}, "expect": 302},
     {"id": "again",  "method": "POST", "path": "/orders/100/cancel", "form": {"reason": "顧客都合"}}
   ]},
  {"id": "cancel-required-check", "kind": "browser", "entries": ["S-1a2b3c4d5e"], "writes": true,
   "steps": [
     {"id": "empty", "path": "/orders/100/cancel", "actions": [{"fill": "#reason", "value": ""}, {"click": "#submit"}], "capture": [".error"]}
   ]},
  {"id": "nightly-summary", "kind": "batch", "entries": ["B-9f8e7d6c5b"], "writes": true,
   "steps": [{"id": "run", "args": ["--date", "2024-01-31"], "outputs": ["out/summary.csv"], "expect": 0}]}
]}
```

2 回目の送信（`again`）に `expect` を付けていないのは、旧システムが何を返すか（拒否するのか、二重に更新するのか）こそが記録したい内容だからである。
