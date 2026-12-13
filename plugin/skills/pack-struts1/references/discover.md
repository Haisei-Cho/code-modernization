## Struts 1: 機能の洗い出し

### 入口はどこから来るか

1. `web.xml` の `ActionServlet` の `servlet-mapping`（`*.do` や `/do/*`）。ここが外から見える URL の形を決める。
2. 同じ servlet の `init-param` の `config`。**複数あることがある**（`config/admin` のように `config/<名前>` がモジュールで、その名前が URL の接頭辞になる）。見落とすと、機能が丸ごと一覧から抜ける。
3. 各 `struts-config.xml` の `action-mappings/action`。`path` が URL、`type` が Action、`name` が ActionForm、`input` が検証エラー時の戻り先。

`detect.py` はここまでを拾う。`gaps` の「ワイルドカード」「ソースが見つかりません」「parameter があるが標準の DispatchAction ではない」は、**人に聞く質問**として G2 に回す。

### 1 つの action が複数の機能になる

`DispatchAction` 系は、1 つの `path` が `parameter` の値で複数の操作に分かれる。例: `/order.do?method=cancel` と `?method=confirm`。**利用者の成果が違えば別の機能**として数える。`path` 単位で数えると、機能が少なく見積もられ、シナリオが足りなくなる。

| 種類 | 分岐の仕方 | 注意 |
|---|---|---|
| `DispatchAction` | リクエストパラメータ（`parameter` 属性の名前）の値がメソッド名 | 公開メソッドがすべて操作とは限らない。画面から実際に呼ばれるものだけを機能にする |
| `LookupDispatchAction` | 値は**ボタンの表示名のリソースキー**。`getKeyMethodMap()` でメソッドに逆引き | 表示言語を変えると送信される値が変わる。シナリオは言語を固定する |
| `MappingDispatchAction` | action ごとに固定のメソッド（`parameter` がメソッド名） | action の数だけ操作がある |
| 標準以外の基底クラス | 独自 | `execute` の中を読む。`detect.py` は gaps に出す |

`unspecified()`（パラメータ無しのとき）と `cancelled()` も、利用者が到達できる操作である。

### 機能を束ねる

- 画面遷移（一覧 → 入力 → 確認 → 完了）は、利用者の成果が 1 つなら 1 つの機能。`forward` / `input` の辺を手掛かりに、成果で束ねる。
- 検索と、検索結果のダウンロード、のように**独立に検証できる目的は分ける**。
- ログイン・ログアウト・言語切り替え・メニューのような共通の入口は、他の機能から呼ばれるだけの部品として、独立の機能にするか、共有モジュールとして扱うかを決める（独立の成果があるなら機能）。

### 設定に隠れた挙動（見落とすと基準に入らない）

| どこ | 何が隠れているか |
|---|---|
| `action` の `scope`（**既定は session**） | ActionForm がリクエストをまたいで残る。前回の入力が次の画面に出る、複数タブで混ざる |
| `action` の `validate`（既定 true）と `input` | 検証エラーでどこに戻るか。`validate="false"` の action は検証されない |
| `action` の `roles` | コンテナの認証（`isUserInRole`）。アプリ側のログイン判定とは別 |
| `global-forwards` / `global-exceptions` | action に書かれていない遷移とエラー画面 |
| `plug-in`（Validator、Tiles、独自） | 起動時の初期化、データ読み込み |
| `controller`・`message-resources` | 文字コード、ロケール、メッセージの束 |
| `validation.xml` / `validator-rules.xml` | 入力検証の中身。`depends`、`page`、`indexedListProperty`。サーバー側とクライアント側（`html:javascript`）の両方がある |
| Tiles の `definition`（`extends`） | 画面のレイアウトの継承。部品ごとの JSP |

### 機能一覧の証拠の等級

資料（機能一覧・画面一覧）、コード（`detect.py` の入口）、実動作（旧システムを巡回したメニューとリンク）の三つを突き合わせる。**「コードにあるが実動作で到達できない」action は、廃止済みの可能性が高い**ので G2 で聞く。逆に実動作にあって `detect.py` に無い URL は、ワイルドカードや動的なマッピングを疑う。
