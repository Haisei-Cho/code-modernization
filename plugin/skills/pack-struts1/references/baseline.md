## Struts 1: 旧システムのベースラインを取る

### 必ず用意するシナリオ

機能ごとに、次の場面のうち**当てはまるものはすべて**シナリオにする。正常系だけのベースラインでは、移行で壊れやすい箇所を通らない。

| 場面 | 必要な理由 | 操作 |
|---|---|---|
| 初期表示 | 初期値、選択肢の並び順、権限による表示の違い | GET |
| 入力エラー（未入力・型の誤り・桁数超過） | **エラーメッセージの文言と表示順**、再表示時に残る入力値。`validation.xml` の `depends` とメッセージキーで決まる | POST |
| 正常な送信 | リダイレクトの有無、完了画面、データの変化 | POST（更新あり） |
| **同じ内容を 2 回送信** | 二重送信対策（`saveToken` / `isTokenValid`）がある画面では 2 回目が拒否され、ない画面では二重に登録される。どちらの場合も「現行の仕様」としてベースラインに含める | POST ×2（更新あり） |
| キャンセル | `html:cancel` は入力チェックを飛ばす。Action 内に `isCancelled` による分岐がある | POST（cancel パラメータ付き） |
| 権限不足 | `roles` 属性、基底 Action のログイン判定、セッションタイムアウト時の遷移先 | 未ログイン、または別ロールで GET |
| 戻って再表示 | **session スコープの ActionForm は前回の値を保持する**。挙動は `reset()` の実装次第 | 画面 A → B → A |
| 言語の違い | `LookupDispatchAction` のボタンの値、メッセージの言語 | `Accept-Language` を固定 |

### 記録するときの注意

- **リダイレクトは自動で追わない。** `<forward redirect="true">` は 302 を返し、`redirect` なしの forward は同じ URL のまま 200 を返す。この違いは、更新後にページを再読み込みしたとき再送信されるかどうかに直結する。`cm` は既定でリダイレクトを追わず、各ステップの `status` と `Location` を記録する。確認画面のように、あえて追う場合だけ `follow: true` を指定する。
- **セッションをまたぐ操作は、1 つのシナリオの中で行う。** `cm` はシナリオごとに Cookie を分けるため、前の画面の状態に依存する操作（確認 → 完了など）は 1 つのシナリオにまとめる。
- **データを更新するシナリオは `writes: true` にする。** テスト環境（`testOnly`）で `reset` コマンドが使えることが前提。本番相当のデータには触れない。
- `jsessionid` と Struts のトークンは、`pack.json` の `normalize` で除去済み。それ以外の揺れ（日時、連番、採番された ID など）は、シナリオの `normalize` に、何を消すのかが分かる名前で追加する。**揺れを消しすぎると本当の差異も消える**ため、正規表現は対象を絞って書く。
- 文字コード: Shift_JIS / Windows-31J の画面は、ステップの `encoding` に指定する。`〜`（波ダッシュ）や `①` などの機種依存文字は移行で文字化けしやすいので、入力値に含めておく。

### 例

```json
{
  "id": "order-cancel-double-submit",
  "entries": ["S-1a2b3c4d5e"],
  "writes": true,
  "steps": [
    {"id": "open",   "method": "GET",  "path": "/order.do?method=cancelForm&id=100", "expect": 200},
    {"id": "submit", "method": "POST", "path": "/order.do", "form": {"method": "cancel", "id": "100"}, "expect": 302},
    {"id": "again",  "method": "POST", "path": "/order.do", "form": {"method": "cancel", "id": "100"}}
  ]
}
```

2 回目（`again`）には `expect` を付けない。旧システムが何を返すか（拒否画面なのか、二重に更新されるのか）こそが、記録したい内容だからである。
