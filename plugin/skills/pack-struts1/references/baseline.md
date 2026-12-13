## Struts 1: 旧システムの基準を取る

### 必ず作るシナリオ

機能ごとに、次のうち**該当するものすべて**を 1 つのシナリオにする。正常系だけの基準は、移行で壊れやすい場所を通らない。

| 場面 | なぜ必要か | 操作 |
|---|---|---|
| 初回表示 | 初期値、選択肢の並び、権限による表示の違い | GET |
| 入力エラー（空・型違い・桁超過） | **エラーメッセージの文言と順序**、再表示時に残る入力値。`validation.xml` の `depends` とメッセージキーに依存する | POST |
| 正常な送信 | リダイレクトの有無、完了画面、データの変化 | POST（更新あり） |
| **同じ送信を 2 回** | 二重送信対策（`saveToken` / `isTokenValid`）がある画面では、2 回目は拒否される。ない画面では 2 重登録される。どちらも「仕様」として基準に入れる | POST ×2（更新あり） |
| キャンセル | `html:cancel` は検証を飛ばす。Action 内で `isCancelled` の分岐がある | POST（cancel パラメータ付き） |
| 権限不足 | `roles` 属性、基底 Action のログイン判定、タイムアウト時の遷移先 | ログイン前・別ロールで GET |
| 戻って再表示 | **session スコープの ActionForm は前回の値を保持**する。`reset()` の実装に依存する | 画面 A → B → A |
| 言語の違い | `LookupDispatchAction` のボタン値、メッセージの言語 | `Accept-Language` を固定 |

### 記録するときの注意

- **リダイレクトは自動で追わない。** `<forward redirect="true">` は 302 を返し、`redirect` なしの forward は同じ URL で 200 を返す。この差は、更新後のリロード（再送されるか）に直結する。`cm` は既定で追わず、各ステップの `status` と `Location` を記録する。確認画面のようにあえて追うときだけ `follow: true`。
- **セッションをまたぐ場面は、同じシナリオの中で行う。** `cm` はシナリオごとに Cookie を分けるので、前の画面の状態に依存する操作（確認 → 完了）は 1 つのシナリオにまとめる。
- **更新を伴うシナリオは `writes: true`。** テスト環境（`testOnly`）で、`reset` コマンドが使えることが前提。本番類似のデータに触れない。
- `jsessionid`、Struts のトークンは `pack.json` の `normalize` で消えている。それ以外の揺れ（日時、連番、採番された ID）は、シナリオの `normalize` に、理由の分かる名前で足す。**揺れを消し過ぎると、本物の差異も消える**ので、正規表現は狭く書く。
- 文字コード: Shift_JIS / Windows-31J の画面は、ステップの `encoding` に指定する。`〜`（波ダッシュ）や `①` などの機種依存文字は、移行で文字化けしやすい。入れておく。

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

2 回目（`again`）には `expect` を付けない。旧システムが何を返すか（拒否ページか、2 重の更新か）が、記録したいことだからである。
